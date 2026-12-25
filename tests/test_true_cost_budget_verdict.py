"""True-cost fields and deterministic budget_verdict in estimate_job_cost.

Fixtures use inline vendors[].extras.true_cost payloads copied from the verified true-cost data shape
(egress_usd_per_gb, egress_free_gb, egress_unit_note, storage_usd_per_gb_month, ephemeral_storage_included,
billing_increment_seconds, min_billing_seconds, min_billing_usd, source_url, checked_at, evidence).
When the verified data file is present in the checkout, the real payloads are checked too (read-only).
"""
import asyncio
import copy
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core import contract
from core.cost_per_job import JobCostError, estimate_job_cost

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"
NOW = datetime(2026, 12, 15, 23, 55, tzinfo=timezone.utc)
BIG_AGE = 100000


def _tc(**kw):
    base = {"egress_usd_per_gb": 0, "egress_free_gb": None, "egress_unit_note": "unlimited_free",
            "storage_usd_per_gb_month": 0.1, "ephemeral_storage_included": False,
            "billing_increment_seconds": 1, "min_billing_seconds": 0, "min_billing_usd": 0,
            "source_url": "https://example.invalid/pricing", "checked_at": "2026-12-24T12:15:00Z", "evidence": []}
    base.update(kw)
    return base


CIVO = _tc(storage_usd_per_gb_month=0.1088, billing_increment_seconds=3600, min_billing_seconds=3600)
DO = _tc(egress_usd_per_gb=0.01, egress_unit_note="GiB_overage_after_plan_pool", min_billing_seconds=60,
         min_billing_usd=0.01)
AWS = _tc(egress_usd_per_gb=0.09, egress_free_gb=100, egress_unit_note="GB_tiered_us_east_1",
          storage_usd_per_gb_month=0.08, min_billing_seconds=60)
HYPER = _tc(storage_usd_per_gb_month=0.0706, billing_increment_seconds=60, min_billing_seconds=60)


def _row(vendor, price, gpu="H100 SXM", **kw):
    r = {"deal_id": None, "advertiser": vendor, "gpu": gpu, "vram_gb": 80, "price_usd": price, "gpu_count": 1,
         "server_price_usd": None, "server_hourly_usd": None, "min_gpus": 1, "price_status": "listed",
         "price_basis": None, "unit": "hour", "tier": "On-demand", "hourly_equiv_usd": price,
         "billing": "per hour while running", "billing_unit": "hourly", "price_per_second_usd": None,
         "interruptible": False, "canonical_model": "H100", "form_factor": "SXM", "price_scope": "gpu_hour_only",
         "tier_class": "on-demand", "offer_type": None, "affiliate": False,
         "verified_at": "2026-12-15T23:00:00Z", "checked_at": "2026-12-15T23:00:00Z",
         "source_url": "https://example.invalid/" + vendor.lower().replace(" ", "-"), "quote_currency": "USD"}
    r.update(kw)
    return r


def _feed(rows, vendors):
    return {"feed_updated_at": "2026-12-15T23:53:03Z", "hours_per_month": 730, "rates": rows,
            "vendors": [{"vendor": v, "extras": ({"true_cost": tc} if tc is not None else {})}
                        for v, tc in vendors.items()]}


def _est(data, **kw):
    kw.setdefault("now", NOW)
    kw.setdefault("max_data_age_hours", BIG_AGE)
    kw.setdefault("top_n", 25)
    return estimate_job_cost(data, kw.pop("gpu", "H100"), **kw)


def _deals():
    d = json.loads((ROOT / "deals.json").read_text(encoding="utf-8"))
    return d if isinstance(d, list) else d.get("deals", [])


def _by(out):
    return {r["vendor"]: r for r in out["results"]}


# ---------------------------------------------------------------- billing-increment rounding

def test_civo_ten_minute_job_rounds_up_to_full_hour():
    out = _est(_feed([_row("Civo", 3.0)], {"Civo": CIVO}), job_hours=10 / 60)
    t = _by(out)["Civo"]["true_cost"]
    assert t["billing_increment_seconds"] == 3600
    assert t["billed_seconds"] == 3600
    assert t["compute_billed_usd"] == pytest.approx(3.0, abs=1e-6)
    assert _by(out)["Civo"]["compute_subtotal_usd"] == pytest.approx(0.5, abs=0.01)


def test_exact_increment_boundary_does_not_round_up():
    out = _est(_feed([_row("Civo", 3.0)], {"Civo": CIVO}), job_hours=2.0)
    assert _by(out)["Civo"]["true_cost"]["billed_seconds"] == 7200
    out = _est(_feed([_row("Hyperstack", 2.0)], {"Hyperstack": HYPER}), job_hours=0.5)
    assert _by(out)["Hyperstack"]["true_cost"]["billed_seconds"] == 1800


def test_one_second_past_boundary_rounds_up_one_increment():
    out = _est(_feed([_row("Civo", 3.0)], {"Civo": CIVO}), job_hours=(3600 + 1) / 3600)
    t = _by(out)["Civo"]["true_cost"]
    assert t["billed_seconds"] == 7200
    assert t["compute_billed_usd"] == pytest.approx(6.0, abs=1e-6)
    out = _est(_feed([_row("Hyperstack", 2.0)], {"Hyperstack": HYPER}), job_hours=61 / 3600)
    assert _by(out)["Hyperstack"]["true_cost"]["billed_seconds"] == 120


def test_billing_increment_sec_alias_is_accepted_at_vendor_and_rate_level():
    alias = _tc(billing_increment_seconds=None, min_billing_seconds=0)
    del alias["billing_increment_seconds"]
    alias["billing_increment_sec"] = 3600
    out = _est(_feed([_row("AliasCo", 3.0)], {"AliasCo": alias}), job_hours=10 / 60)
    t = _by(out)["AliasCo"]["true_cost"]
    assert t["billing_increment_seconds"] == 3600 and t["billed_seconds"] == 3600
    assert t["billing_increment_source"] == "vendor"
    # rate-level alias overrides the vendor value
    minute = _tc(billing_increment_seconds=3600, min_billing_seconds=0)
    out = _est(_feed([_row("MinuteCo", 3.0, billing_increment_sec=60)], {"MinuteCo": minute}), job_hours=10 / 60)
    t = _by(out)["MinuteCo"]["true_cost"]
    assert t["billing_increment_seconds"] == 60 and t["billed_seconds"] == 600
    assert t["billing_increment_source"] == "rate"


def test_digitalocean_minimum_seconds_and_minimum_usd():
    out = _est(_feed([_row("DigitalOcean GPU Droplets", 1.8)], {"DigitalOcean GPU Droplets": DO}), job_hours=10 / 3600)
    t = _by(out)["DigitalOcean GPU Droplets"]["true_cost"]
    assert t["billed_seconds"] == 60
    assert t["compute_billed_usd"] == pytest.approx(0.03, abs=1e-6)
    cheap = _tc(min_billing_seconds=0, min_billing_usd=0.01)
    out = _est(_feed([_row("TinyCo", 0.36)], {"TinyCo": cheap}), job_hours=10 / 3600)
    t = _by(out)["TinyCo"]["true_cost"]
    assert t["billed_seconds"] == 10
    assert t["compute_billed_usd"] == pytest.approx(0.01, abs=1e-9)


def test_whole_instance_allocation_is_billed_in_rounded_compute():
    out = _est(_feed([_row("Civo", 3.0, gpu_count=8)], {"Civo": CIVO}), gpus_per_job=9,
               job_hours=0.5)
    r = _by(out)["Civo"]
    assert r["allocated_gpus"] == 16
    assert r["true_cost"]["compute_billed_usd"] == pytest.approx(3.0 * 16 * 1.0, abs=1e-6)


# ---------------------------------------------------------------- egress and storage

def test_egress_and_storage_math_with_verified_rates():
    out = _est(_feed([_row("DigitalOcean GPU Droplets", 1.8)], {"DigitalOcean GPU Droplets": DO}),
               job_hours=73, egress_gb=200, storage_gb=100)
    t = _by(out)["DigitalOcean GPU Droplets"]["true_cost"]
    assert t["egress_cost_usd"] == pytest.approx(2.0)
    assert t["storage_cost_usd"] == pytest.approx(100 * 0.1 * 73 / 730)
    assert t["all_in_total_usd"] == pytest.approx(1.8 * 73 + 2.0 + 1.0, abs=1e-5)
    assert t["complete"] is True


def test_monthly_free_egress_allowance_is_not_subtracted():
    out = _est(_feed([_row("Amazon Web Services", 1.0)], {"Amazon Web Services": AWS}), job_hours=1, egress_gb=50)
    t = _by(out)["Amazon Web Services"]["true_cost"]
    assert t["egress_free_gb_monthly"] == 100
    assert t["egress_cost_usd"] == pytest.approx(4.5)
    assert out["true_cost_inputs"]["egress_free_allowance_applied"] is False


def test_verified_zero_egress_rate_is_zero_not_missing():
    out = _est(_feed([_row("Hyperstack", 2.0)], {"Hyperstack": HYPER}), job_hours=1, egress_gb=500)
    t = _by(out)["Hyperstack"]["true_cost"]
    assert t["egress_usd_per_gb"] == 0 and t["egress_cost_usd"] == 0 and t["complete"] is True


def test_requested_egress_or_storage_without_verified_rate_is_null_never_zero():
    out = _est(_feed([_row("UnknownCo", 1.0)], {"UnknownCo": None}), job_hours=1, egress_gb=10, storage_gb=10,
               cost_cap_usd=100)
    r = _by(out)["UnknownCo"]
    t = r["true_cost"]
    assert t["egress_cost_usd"] is None and t["egress_cost_null_reason"] == "true_cost_not_published_for_vendor"
    assert t["storage_cost_usd"] is None and t["storage_cost_null_reason"] == "true_cost_not_published_for_vendor"
    assert t["all_in_total_usd"] is None and t["complete"] is False
    assert set(t["missing_fields"]) == {"billing_increment_seconds", "egress_usd_per_gb", "storage_usd_per_gb_month"}
    assert out["budget_verdict"] is None
    assert out["budget_verdict_null_reason"] == "true_cost_not_published_for_vendor"


def test_partial_vendor_fields_null_only_requested_missing_component():
    partial = _tc(storage_usd_per_gb_month=None)  # storage unverified
    data = _feed([_row("PartialCo", 1.0)], {"PartialCo": partial})
    # storage not requested: fine
    out = _est(data, job_hours=1, egress_gb=10, cost_cap_usd=100)
    t = _by(out)["PartialCo"]["true_cost"]
    assert t["complete"] is True and t["storage_cost_usd"] == 0
    assert out["budget_verdict"] == "within"
    # storage requested: null + reason, verdict null
    out = _est(data, job_hours=1, storage_gb=10, cost_cap_usd=100)
    t = _by(out)["PartialCo"]["true_cost"]
    assert t["storage_cost_usd"] is None and t["missing_fields"] == ["storage_usd_per_gb_month"]
    assert t["missing_reasons"]["storage_usd_per_gb_month"] == "missing_true_cost_fields"
    assert t["all_in_total_usd"] is None and t["all_in_total_null_reason"] == "true_cost_incomplete"
    assert out["budget_verdict"] is None and out["budget_verdict_null_reason"] == "true_cost_incomplete"
    assert out["budget_verdict_missing_fields"] == ["storage_usd_per_gb_month"]


@pytest.mark.parametrize("bad", [-1, float("nan"), float("inf"), True, "5"])
def test_invalid_egress_or_storage_rejected(bad):
    data = _feed([_row("Civo", 3.0)], {"Civo": CIVO})
    for name in ("egress_gb", "storage_gb"):
        with pytest.raises(JobCostError) as e:
            _est(data, job_hours=1, **{name: bad})
        assert e.value.code == "invalid_argument"


def test_invalid_field_values_in_feed_are_not_trusted():
    bad = _tc(egress_usd_per_gb=-0.5, billing_increment_seconds=0)
    out = _est(_feed([_row("BadCo", 1.0)], {"BadCo": bad}), job_hours=1, egress_gb=5, cost_cap_usd=50)
    t = _by(out)["BadCo"]["true_cost"]
    assert t["egress_cost_usd"] is None and t["billed_seconds"] is None
    assert out["budget_verdict"] is None


def test_vast_rate_level_offer_costs_override_vendor_level():
    rows = [_row("Vast.ai", 0.5, gpu="RTX 4090", vram_gb=24, storage_cost=0.2, inet_up_cost=0.01, inet_down_cost=0.0,
                 storage_usd_per_gb_month=0.2, egress_usd_per_gb=0.01)]
    out = _est(_feed(rows, {"Vast.ai": None}), gpu="RTX 4090", job_hours=1, egress_gb=100, storage_gb=50,
               cost_cap_usd=10)
    t = out["results"][0]["true_cost"]
    assert t["egress_rate_source"] == "rate" and t["storage_rate_source"] == "rate"
    assert t["egress_cost_usd"] == pytest.approx(1.0)
    assert t["storage_cost_usd"] == pytest.approx(50 * 0.2 * 1 / 730, abs=1e-6)
    # billing increment still unknown for Vast.ai at vendor level -> compute billed null, verdict null
    assert t["billed_seconds"] is None and out["budget_verdict"] is None


def test_gpu_build_rates_projects_per_rate_true_cost_fields():
    from core import gpu as G
    docs = G.load_vendor_files()
    docs = copy.deepcopy(docs)
    target = next(d for d in docs if d.get("vendor") == "Vast.ai")
    rec = target["records"][0]
    rec.update(storage_cost=0.15, inet_up_cost=0.02, inet_down_cost=0.0)
    built = G.build_rates(_deals(), vendor_docs=docs, now=NOW)
    rates = built["rates"] if isinstance(built, dict) else built
    hit = [r for r in rates if r.get("advertiser") == "Vast.ai" and r.get("gpu") == rec.get("gpu")
           and r.get("vram_gb") == rec.get("vram_gb")]
    assert hit and hit[0]["storage_cost"] == 0.15 and hit[0]["inet_up_cost"] == 0.02 and hit[0]["inet_down_cost"] == 0.0
    # untouched records never gain the keys
    assert all("inet_up_cost" not in r for r in rates if r.get("advertiser") != "Vast.ai")
    # invalid values are not projected
    rec.update(storage_cost=-1, inet_up_cost=float("nan"), inet_down_cost=True)
    built = G.build_rates(_deals(), vendor_docs=docs, now=NOW)
    rates = built["rates"] if isinstance(built, dict) else built
    hit_bad = [r for r in rates if r.get("advertiser") == "Vast.ai" and r.get("gpu") == rec.get("gpu")
               and r.get("tier") == rec.get("tier") and r.get("vram_gb") == rec.get("vram_gb")]
    assert hit_bad and all(not ({"storage_cost", "inet_up_cost", "inet_down_cost"} & set(r)) for r in hit_bad)


# ---------------------------------------------------------------- budget_verdict

def test_budget_within_at_and_below_and_over_above():
    data = _feed([_row("Hyperstack", 2.0)], {"Hyperstack": HYPER})
    out = _est(data, job_hours=1, egress_gb=10, storage_gb=73)
    total = out["results"][0]["true_cost"]["all_in_total_usd"]
    assert total == pytest.approx(2.0 + 0.0 + 73 * 0.0706 / 730, abs=1e-6)
    assert "budget_verdict" in out and out["budget_verdict"] == "unresolved"  # no budget given
    at = _est(data, job_hours=1, egress_gb=10, storage_gb=73, cost_cap_usd=round(total, 2))
    assert at["budget_verdict"] == "within"
    below = _est(data, job_hours=1, cost_cap_usd=round(total, 2) + 1)
    assert below["budget_verdict"] == "within"
    over = _est(data, job_hours=1, egress_gb=10, storage_gb=73, cost_cap_usd=round(total, 2) - 0.01)
    assert over["budget_verdict"] == "over"
    assert over["budget_verdict_rate_id"] == over["results"][0]["rate_id"]
    assert over["budget_usd"] == pytest.approx(round(total, 2) - 0.01)


def test_budget_uses_all_in_total_not_compute_floor():
    # floor 0.5 fits a $1 budget, but Civo bills the full hour: $3 all-in -> over
    out = _est(_feed([_row("Civo", 3.0)], {"Civo": CIVO}), job_hours=10 / 60, cost_cap_usd=1.0)
    assert out["results"][0]["compute_subtotal_usd"] == pytest.approx(0.5, abs=0.01)
    assert out["budget_verdict"] == "over"


def test_budget_fails_closed_when_billing_increment_unknown():
    # A verified vendor is ranked lower, so true-cost fields are attached; the lead row itself is unverified.
    out = _est(_feed([_row("NoIncCo", 1.0), _row("Hyperstack", 2.0)], {"NoIncCo": None, "Hyperstack": HYPER}),
               job_hours=1, cost_cap_usd=1000)
    assert out["budget_verdict"] is None
    r = out["results"][0]
    assert r["vendor"] == "NoIncCo"
    assert r["budget_verdict"] is None and r["budget_verdict_null_reason"] == "true_cost_not_published_for_vendor"
    assert _by(out)["Hyperstack"]["budget_verdict"] == "within"
    assert r["true_cost"]["compute_billed_usd"] is None


def test_budget_judges_worst_case_when_interruption_model_given():
    rows = [_row("Hyperstack", 2.0, tier_class="interruptible", interruptible=True)]
    out = _est(_feed(rows, {"Hyperstack": HYPER}), job_hours=10, allow_interruptible=True,
               checkpoint_interval_hours=1, acceptable_restarts=2, cost_cap_usd=21.0)
    r = out["results"][0]
    assert r["worst_case_compute_usd"] == pytest.approx(24.0, abs=0.01)
    assert out["budget_judged_basis"] == "worst_case_all_in"
    assert out["budget_judged_total_usd"] == pytest.approx(24.0, abs=0.01)
    assert out["budget_verdict"] == "over"


def test_default_call_without_true_cost_data_is_unchanged():
    data = _feed([_row("UnknownCo", 1.0)], {"UnknownCo": None})
    out = _est(data, job_hours=1)
    assert out["budget_verdict"] == "unresolved"
    assert "true_cost_inputs" not in out and "true_cost" not in out["results"][0]
    out = _est(data, job_hours=1, cost_cap_usd=5)
    # No verified true-cost data anywhere and no egress/storage requested: unchanged legacy "unresolved".
    assert out["budget_verdict"] == "unresolved" and "true_cost" not in out["results"][0]
    # Once egress is requested, an unverifiable budget fails closed to null with a reason.
    out = _est(data, job_hours=1, cost_cap_usd=5, egress_gb=1)
    assert out["budget_verdict"] is None and out["budget_verdict_null_reason"]


def test_caveats_pass_through_only_when_published():
    with_c = _tc(caveats=["Stopped volumes cost double."])
    out = _est(_feed([_row("Civo", 3.0), _row("RunPod", 3.5)], {"Civo": CIVO, "RunPod": with_c}), job_hours=1)
    by = _by(out)
    assert by["RunPod"]["true_cost"]["caveats"] == ["Stopped volumes cost double."]
    assert by["Civo"]["true_cost"]["caveats"] == []


# ---------------------------------------------------------------- real feed + verified data (read-only)

def _feed_with_verified_true_cost():
    data = json.loads(FEED.read_text(encoding="utf-8"))
    src = ROOT / "data" / "gpu_true_cost.json"
    if src.exists():
        provs = json.loads(src.read_text(encoding="utf-8"))["providers"]
        keys = ("egress_usd_per_gb", "egress_free_gb", "egress_unit_note", "storage_usd_per_gb_month",
                "ephemeral_storage_included", "billing_increment_seconds", "min_billing_seconds", "min_billing_usd",
                "source_url", "checked_at", "evidence")
        for v in data["vendors"]:
            if v["vendor"] in provs and "true_cost" not in v.get("extras", {}):
                v.setdefault("extras", {})["true_cost"] = {k: provs[v["vendor"]][k] for k in keys if k in provs[v["vendor"]]}
    return data


def test_verified_payloads_resolve_budget_and_unknown_vendors_fail_closed():
    data = _feed_with_verified_true_cost()
    verified = {v["vendor"] for v in data["vendors"] if "true_cost" in (v.get("extras") or {})}
    if not verified:
        pytest.skip("no verified true-cost payloads in this checkout")
    out = _est(data, gpu="H100", job_hours=10 / 60, egress_gb=200, storage_gb=100, cost_cap_usd=5)
    seen_verified = seen_unknown = 0
    for r in out["results"]:
        t = r["true_cost"]
        if r["vendor"] in verified:
            seen_verified += 1
            assert t["complete"] is True and t["all_in_total_usd"] is not None
            assert r["budget_verdict"] in ("within", "over")
            if r["vendor"] == "Civo":
                assert t["billed_seconds"] == 3600
        else:
            seen_unknown += 1
            assert t["all_in_total_usd"] is None and r["budget_verdict"] is None
            if t.get("egress_rate_source") != "rate":
                assert t["egress_cost_usd"] is None
            if t.get("storage_rate_source") != "rate":
                assert t["storage_cost_usd"] is None
    assert seen_verified and seen_unknown
    lead = out["results"][0]
    assert out["budget_verdict"] == lead["budget_verdict"]


# ---------------------------------------------------------------- MCP contract and brief mode

def _call(**kw):
    from mcp_server import server
    fn = getattr(server.estimate_job_cost, "fn", server.estimate_job_cost)
    return fn(**kw)


def test_mcp_wrapper_accepts_egress_and_storage_and_schema_allows_null_verdict():
    import jsonschema
    full = _call(gpu_family="H100", job_hours=1, max_data_age_hours=BIG_AGE, egress_gb=10, storage_gb=10,
                 cost_cap_usd=5, mode="full")
    assert full["ok"] is True
    assert full["true_cost_inputs"]["egress_gb"] == 10 and full["true_cost_inputs"]["storage_gb"] == 10
    assert full["budget_verdict"] in ("within", "over", None)
    jsonschema.validate(full, contract.output_schema("estimate_job_cost"))
    bad = _call(gpu_family="H100", job_hours=1, egress_gb=-1, mode="full")
    assert bad["ok"] is False and bad["error"]["code"] == "invalid_argument"


def test_brief_mode_key_set_unchanged_and_under_cap():
    brief = _call(gpu_family="A100", job_hours=8, mode="brief")
    assert brief["mode"] == "brief"
    assert "true_cost_inputs" not in brief
    assert all("true_cost" not in r for r in brief["results"])
    assert brief["budget_verdict"] == "unresolved"
    capped = _call(gpu_family="A100", job_hours=8, cost_cap_usd=50, mode="brief")
    withnew = _call(gpu_family="A100", job_hours=8, egress_gb=5, storage_gb=5, cost_cap_usd=50, mode="brief")
    assert set(withnew) == set(capped)
    assert set(brief) <= set(withnew)
    for a, b in zip(withnew["results"], capped["results"]):
        assert set(a) == set(b)
