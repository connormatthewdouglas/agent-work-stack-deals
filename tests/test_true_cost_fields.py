"""Offline unit and importer tests for SDPE-66 verified GPU true-cost fields and Vast.ai per-offer costs."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import pytest

from core.gpu import build_rates, load_vendor_files, record_problems
from scripts import import_scout_wider as imp
from scripts import true_cost as tc

ROOT = Path(__file__).resolve().parents[1]
PRICING_DIR = ROOT / "data" / "gpu_pricing"

EXPECTED_11 = {
    "Runcrate": (0, 0.06, 1, 0, 0),
    "RunPod": (0, 0.1, 1, 0, 0),
    "Hyperstack": (0, 0.0706, 60, 60, 0),
    "Lambda": (0, 0.2, 60, 60, 0),
    "Massed Compute": (0, 0.085, 60, 60, 0),
    "Civo": (0, 0.1088, 3600, 3600, 0),
    "Modal": (0.04, 0.09, 1, 0, 0),
    "DigitalOcean GPU Droplets": (0.01, 0.1, 1, 60, 0.01),
    "Thunder Compute": (0, 0.219, 60, 60, 0),
    "Nebius": (0, 0.071, 1, 1, 0),
    "Amazon Web Services": (0.09, 0.08, 1, 60, 0),
}

UNVERIFIED_PROVIDERS = [
    "CoreWeave",
    "CloudRift",
    "Lium",
    "Lyceum",
    "Novita AI",
    "Verda (formerly DataCrunch)",
    "Vast.ai",
    "SaladCloud",
    "Oblivus",
    "Nonexistent Cloud",
]


def test_config_has_exact_11_verified_providers_and_provenance():
    cfg = tc.load_config()
    assert cfg["schema_version"] == "1.0.0"
    assert cfg["checked_at"] == "2026-12-24T12:15:00Z"
    assert cfg["monthly_hours_convention"] == 730
    providers = cfg["providers"]
    assert set(providers.keys()) == set(EXPECTED_11.keys())

    for vendor, (egress, storage, inc_s, min_s, min_usd) in EXPECTED_11.items():
        spec = providers[vendor]
        assert spec["egress_usd_per_gb"] == egress
        assert spec["storage_usd_per_gb_month"] == storage
        assert spec["billing_increment_seconds"] == inc_s
        assert spec["min_billing_seconds"] == min_s
        assert spec["min_billing_usd"] == min_usd
        assert spec["checked_at"] == "2026-12-24T12:15:00Z"
        assert isinstance(spec["source_url"], str) and spec["source_url"].startswith("https://")
        assert isinstance(spec["evidence"], list) and len(spec["evidence"]) >= 3
        for ev in spec["evidence"]:
            assert ev["url"].startswith("https://")
            assert isinstance(ev["quote"], str) and ev["quote"].strip()
            assert ev["checked_at"] == "2026-12-24T12:15:00Z"


def test_unverified_providers_stay_unknown():
    for vendor in UNVERIFIED_PROVIDERS:
        assert tc.provider_spec(vendor) is None
        assert tc.provider_extras_true_cost(vendor) is None
        assert tc.record_true_cost_fields(vendor) == {}
        doc = {
            "vendor": vendor,
            "deal_id": None,
            "source_url": "https://example.com/pricing",
            "checked_at": "2026-12-01T00:00:00Z",
            "extras": {},
            "records": [{"vendor": vendor, "gpu": "H100"}],
        }
        out, changed = tc.apply_to_doc(doc)
        assert changed is False
        assert out is doc
        assert "true_cost" not in out["extras"]
        assert "egress_usd_per_gb" not in out["records"][0]


def test_vendor_pricing_files_have_zero_record_problems_and_exact_true_cost():
    docs = load_vendor_files(PRICING_DIR)
    by_vendor = {d["vendor"]: d for d in docs}
    for vendor, (egress, storage, inc_s, min_s, min_usd) in EXPECTED_11.items():
        doc = by_vendor[vendor]
        assert record_problems(doc) == []
        extra_tc = doc["extras"]["true_cost"]
        assert extra_tc["egress_usd_per_gb"] == egress
        assert extra_tc["storage_usd_per_gb_month"] == storage
        assert extra_tc["billing_increment_seconds"] == inc_s
        assert extra_tc["min_billing_seconds"] == min_s
        assert extra_tc["min_billing_usd"] == min_usd
        assert extra_tc["checked_at"] == "2026-12-24T12:15:00Z"
        assert len(doc["records"]) >= 1
        for r in doc["records"]:
            assert r["egress_usd_per_gb"] == egress
            assert r["storage_usd_per_gb_month"] == storage
            assert r["billing_increment_seconds"] == inc_s

    # Unverified vendor files must not have fabricated true_cost
    for vendor in UNVERIFIED_PROVIDERS:
        if vendor in by_vendor:
            doc = by_vendor[vendor]
            assert "true_cost" not in (doc.get("extras") or {})
            for r in doc["records"]:
                assert "billing_increment_seconds" not in r


def test_apply_to_doc_preserves_existing_timestamps_and_is_idempotent():
    doc = json.loads((PRICING_DIR / "runcrate.json").read_text(encoding="utf-8"))
    orig_checked = doc["checked_at"]
    orig_rec_checked = [r["checked_at"] for r in doc["records"]]
    orig_rec_verified = [r.get("verified_at") for r in doc["records"]]
    orig_bg = doc.get("billing_granularity")

    # Idempotent on already-applied doc
    out, changed = tc.apply_to_doc(doc)
    assert changed is False
    assert out["checked_at"] == orig_checked
    assert [r["checked_at"] for r in out["records"]] == orig_rec_checked
    assert [r.get("verified_at") for r in out["records"]] == orig_rec_verified
    assert out.get("billing_granularity") == orig_bg

    # Strip true_cost and re-apply: timestamps still untouched
    stripped = copy.deepcopy(doc)
    stripped["extras"].pop("true_cost", None)
    for r in stripped["records"]:
        for k in tc.NUMERIC_RECORD_KEYS:
            r.pop(k, None)
    reapplied, changed2 = tc.apply_to_doc(stripped)
    assert changed2 is True
    assert reapplied == doc


def test_build_rates_passes_extras_true_cost_through_without_core_edits():
    deals = json.loads((ROOT / "api" / "v1" / "deals.json").read_text(encoding="utf-8"))["deals"]
    docs = load_vendor_files(PRICING_DIR)
    feed = build_rates(deals, vendor_docs=docs)
    vendors_by_name = {v["vendor"]: v for v in feed["vendors"]}
    for vendor, (egress, storage, inc_s, _min_s, _min_usd) in EXPECTED_11.items():
        if vendor in vendors_by_name:
            v_tc = vendors_by_name[vendor]["extras"]["true_cost"]
            assert v_tc["egress_usd_per_gb"] == egress
            assert v_tc["storage_usd_per_gb_month"] == storage
            assert v_tc["billing_increment_seconds"] == inc_s


def test_importer_attaches_true_cost_for_verified_and_leaves_unverified_unset():
    ts = "2026-12-24T12:15:00Z"
    rp_row = {
        "vendor": "RunPod",
        "gpu_model": "H100 SXM",
        "vram_gb": 80,
        "tier": "On-demand (Secure Cloud)",
        "price_usd_hr": 2.99,
        "price_unit": "hourly",
        "price_basis": "gpuTypes.securePrice (list price, 1 GPU)",
        "source_url": "https://www.runpod.io/pricing",
        "source_detail": "https://api.runpod.io/graphql gpuTypes.securePrice id=NVIDIA H100 80GB HBM3",
        "verified_at": ts,
        "batch": "wider-gpu",
    }
    rec, err = imp.normalize_ex(rp_row)
    assert err is None and rec is not None
    assert rec["egress_usd_per_gb"] == 0
    assert rec["storage_usd_per_gb_month"] == 0.1
    assert rec["billing_increment_seconds"] == 1

    # Unverified vendor (Verda): no fabricated true-cost keys
    verda_row = {
        "vendor": "Verda",
        "gpu_model": "RTX PRO 4500",
        "vram_gb": 32,
        "tier": "On-demand instance (1x GPU)",
        "price_usd_hr": 0.45,
        "price_unit": "hourly",
        "gpu_count": 1,
        "min_gpus": 1,
        "price_basis": "Verda /v1/instance-types price_per_hour",
        "source_url": "https://verda.com/pricing",
        "source_detail": "https://api.verda.com/v1/instance-types 1RTXPRO4500.14V",
        "verified_at": ts,
        "batch": "wider-gpu",
    }
    vrec, verr = imp.normalize_ex(verda_row)
    assert verr is None and vrec is not None
    for k in tc.NUMERIC_RECORD_KEYS:
        assert k not in vrec


def test_importer_preserves_vast_per_offer_costs_and_ignores_invalid():
    ts = "2026-12-24T12:15:00Z"
    base_vast = {
        "vendor": "Vast.ai",
        "gpu_model": "H100 SXM",
        "vram_gb": 80,
        "tier": "Marketplace on-demand (verified)",
        "price_usd_hr": 2.15,
        "price_unit": "hourly",
        "gpu_count": 1,
        "min_gpus": 1,
        "offer_count": 12,
        "distinct_machines": 8,
        "lowest_offer_usd": 1.85,
        "price_basis": "median per-GPU dph_total, same snapshot as offer_count",
        "source_url": "https://vast.ai/pricing",
        "source_detail": "https://console.vast.ai/api/v0/bundles/?q=%7B%7D",
        "verified_at": ts,
        "batch": "wider-gpu",
    }
    with_costs = {**base_vast, "storage_cost": 0.15, "inet_up_cost": 0.00390625, "inet_down_cost": 0.0}
    rec, err = imp.normalize_ex(with_costs)
    assert err is None and rec is not None
    assert rec["storage_cost"] == 0.15
    assert rec["storage_usd_per_gb_month"] == 0.15
    assert rec["inet_up_cost"] == 0.003906
    assert rec["egress_usd_per_gb"] == 0.003906
    assert rec["inet_down_cost"] == 0.0
    assert "billing_increment_seconds" not in rec  # Vast.ai is not in 11-provider 3/3 config

    # Missing / null / invalid values stay absent
    bad_costs = {**base_vast, "storage_cost": None, "inet_up_cost": -1.0, "inet_down_cost": True}
    rec2, err2 = imp.normalize_ex(bad_costs)
    assert err2 is None and rec2 is not None
    for k in ("storage_cost", "storage_usd_per_gb_month", "inet_up_cost", "egress_usd_per_gb", "inet_down_cost"):
        assert k not in rec2

    nan_costs = {**base_vast, "storage_cost": float("nan"), "inet_up_cost": float("inf")}
    rec3, err3 = imp.normalize_ex(nan_costs)
    assert err3 is None and rec3 is not None
    for k in ("storage_cost", "storage_usd_per_gb_month", "inet_up_cost", "egress_usd_per_gb"):
        assert k not in rec3
