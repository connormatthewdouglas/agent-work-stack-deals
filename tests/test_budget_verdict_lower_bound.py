"""budget_verdict compute lower-bound rule in estimate_job_cost.

Storage, egress, tax, add-ons and billing minimums are never negative, so when a budget (cost_cap_usd) is given and
EVERY returned option's compute-only subtotal is strictly above it, the job is "over" budget even when the true-cost
extras are unknown. Otherwise the existing behaviour is kept: "unresolved" (or null, fail closed) while extras are
unknown, and never "under"/"within" without verified true-cost data.
"""
import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core import contract
from core import true_cost as TC
from core.cost_per_job import estimate_job_cost

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"
NOW = datetime(2026, 12, 15, 23, 55, tzinfo=timezone.utc)
BIG_AGE = 100000
MISSING = ["storage", "egress", "vCPU/RAM add-ons", "tax", "billing minimums/commitments not in feed"]


def _tc(**kw):
    base = {"egress_usd_per_gb": 0, "egress_free_gb": None, "egress_unit_note": "unlimited_free",
            "storage_usd_per_gb_month": 0.1, "ephemeral_storage_included": False,
            "billing_increment_seconds": 1, "min_billing_seconds": 0, "min_billing_usd": 0,
            "source_url": "https://example.invalid/pricing", "checked_at": "2026-12-24T12:15:00Z", "evidence": []}
    base.update(kw)
    return base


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


def _feed(rows, vendors=None):
    vendors = vendors or {}
    names = list(dict.fromkeys([r["advertiser"] for r in rows] + list(vendors)))
    return {"feed_updated_at": "2026-12-15T23:53:03Z", "hours_per_month": 730, "rates": rows,
            "vendors": [{"vendor": v, "extras": ({"true_cost": vendors[v]} if vendors.get(v) is not None else {})}
                        for v in names]}


def _est(data, **kw):
    kw.setdefault("now", NOW)
    kw.setdefault("max_data_age_hours", BIG_AGE)
    kw.setdefault("top_n", 25)
    return estimate_job_cost(data, kw.pop("gpu", "H100"), **kw)


def _call(**kw):
    from mcp_server import server
    fn = getattr(server.estimate_job_cost, "fn", server.estimate_job_cost)
    return fn(**kw)


def _floors(out):
    return [r["compute_subtotal_usd"] for r in out["results"]]


# ---------------------------------------------------------------- helper

def test_helper_requires_budget_rows_and_strictly_above_in_cents():
    rows = [{"compute_subtotal_usd": 10.0}, {"compute_subtotal_usd": 12.0}]
    assert TC.compute_lower_bound_over(rows, 9.99) is True
    assert TC.compute_lower_bound_over(rows, 10.0) is False  # equal is not strictly over
    assert TC.compute_lower_bound_over(rows, 10.004) is False  # equal once rounded to cents
    assert TC.compute_lower_bound_over(rows, 5) is True
    assert TC.compute_lower_bound_over(rows, None) is False
    assert TC.compute_lower_bound_over([], 1) is False
    assert TC.compute_lower_bound_over([{"compute_subtotal_usd": None}], 1) is False
    assert TC.compute_lower_bound_over([{"compute_subtotal_usd": True}], 1) is False
    assert TC.compute_lower_bound_over([{"compute_subtotal_usd": float("nan")}], 1) is False
    assert TC.compute_lower_bound_over([{}], 1) is False


# ---------------------------------------------------------------- all returned options above the cap

@pytest.mark.parametrize("extras", [{}, {"egress_gb": 0, "storage_gb": 0}])
def test_all_returned_compute_above_cap_with_missing_true_cost_is_over(extras):
    data = _feed([_row("UnknownA", 3.0), _row("UnknownB", 4.0)])
    out = _est(data, job_hours=8, cost_cap_usd=10, **extras)
    assert out["count"] == 2 and all(f > 10 for f in _floors(out))
    assert out["budget_verdict"] == "over"
    # legacy shape kept: no true-cost fields are added on this path, and missing costs are still disclosed
    assert "true_cost_inputs" not in out and all("true_cost" not in r for r in out["results"])
    assert out["missing_costs"]


def test_all_above_cap_with_requested_egress_that_cannot_be_verified_is_over():
    # egress requested but unverified: the lead's all-in total is unknown (was null, fail closed), yet every
    # returned compute subtotal alone is above the cap, so the verdict is "over" and the null reason is dropped.
    data = _feed([_row("UnknownA", 3.0), _row("UnknownB", 4.0)])
    out = _est(data, job_hours=8, cost_cap_usd=10, egress_gb=10)
    assert all(f > 10 for f in _floors(out))
    assert out["budget_verdict"] == "over"
    assert "budget_verdict_null_reason" not in out and "budget_verdict_missing_fields" not in out
    assert out["results"][0]["true_cost"]["egress_cost_usd"] is None  # still never treated as 0
    assert out["missing_costs"]


@pytest.mark.parametrize("mode", ["brief", "full"])
@pytest.mark.parametrize("extras", [{}, {"egress_gb": 0, "storage_gb": 0}])
def test_mcp_all_above_cap_is_over_in_brief_and_full(mode, extras):
    import jsonschema
    out = _call(gpu_family="H100", gpus_per_job=1, job_hours=8, cost_cap_usd=1, mode=mode, **extras)
    assert out["ok"] is True and out["count"] >= 1
    assert all(f > 1 for f in _floors(out))
    assert out["budget_verdict"] == "over"
    assert out["missing_costs"]
    if mode == "full":
        jsonschema.validate(out, contract.output_schema("estimate_job_cost"))


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_live_feed_h100_8gpu_8h_cap_75_is_over(mode):
    out = _call(gpu_family="H100", gpus_per_job=8, job_hours=8, cost_cap_usd=75, mode=mode)
    assert out["ok"] is True
    if out["count"] == 0 or not all(f > 75 for f in _floors(out)):
        pytest.skip("live feed no longer has every returned H100 option's compute above $75")
    assert out["budget_verdict"] == "over"
    assert out["missing_costs"]


# ---------------------------------------------------------------- honesty guards

def test_compute_exactly_equal_to_cap_stays_unresolved():
    data = _feed([_row("UnknownA", 2.5), _row("UnknownB", 4.0)])
    out = _est(data, job_hours=4, cost_cap_usd=10)
    assert _floors(out)[0] == pytest.approx(10.0)
    assert out["budget_verdict"] == "unresolved"


def test_compute_exactly_equal_to_cap_with_requested_egress_stays_null_fail_closed():
    data = _feed([_row("UnknownA", 2.5), _row("UnknownB", 4.0)])
    out = _est(data, job_hours=4, cost_cap_usd=10, egress_gb=5)
    assert _floors(out)[0] == pytest.approx(10.0)
    assert out["budget_verdict"] is None and out["budget_verdict_null_reason"]


def test_mixed_some_above_one_at_or_below_cap_stays_unresolved():
    data = _feed([_row("UnknownA", 1.0), _row("UnknownB", 4.0)])
    out = _est(data, job_hours=8, cost_cap_usd=10)
    floors = _floors(out)
    assert any(f <= 10 for f in floors) and any(f > 10 for f in floors)
    assert out["budget_verdict"] == "unresolved"
    out = _est(data, job_hours=8, cost_cap_usd=10, egress_gb=5)
    assert out["budget_verdict"] is None


def test_all_below_cap_with_missing_true_cost_stays_unresolved_never_within():
    data = _feed([_row("UnknownA", 1.0), _row("UnknownB", 1.5)])
    out = _est(data, job_hours=8, cost_cap_usd=100)
    assert all(f < 100 for f in _floors(out))
    assert out["budget_verdict"] == "unresolved"
    out = _est(data, job_hours=8, cost_cap_usd=100, egress_gb=5, storage_gb=5)
    assert out["budget_verdict"] is None


def test_worst_case_floor_below_cap_stays_unresolved_even_if_worst_case_above():
    # floor is the lower bound; a worst case above the cap does not make the compute lower bound exceed it
    rows = [_row("SpotCo", 4.802, gpu="B200", tier_class="interruptible", interruptible=True)]
    out = _est(_feed(rows), gpu="B200", job_hours=200, allow_interruptible=True,
               checkpoint_interval_hours=1, acceptable_restarts=40, cost_cap_usd=1100)
    r = out["results"][0]
    assert r["compute_subtotal_usd"] < 1100 < r["worst_case_compute_usd"]
    assert out["budget_verdict"] == "unresolved"


# ---------------------------------------------------------------- mixed verified + unverified

def test_mixed_verified_lead_decides_and_lower_bound_never_overrides_within():
    # lead verified and within the cap: stays "within"
    data = _feed([_row("Hyperstack", 1.0), _row("UnknownB", 4.0)], {"Hyperstack": HYPER})
    out = _est(data, job_hours=1, cost_cap_usd=5)
    assert out["results"][0]["vendor"] == "Hyperstack"
    assert out["budget_verdict"] == "within"


def test_mixed_unverified_lead_below_cap_fails_closed_even_if_others_above():
    data = _feed([_row("UnknownA", 1.0), _row("Hyperstack", 20.0)], {"Hyperstack": HYPER})
    out = _est(data, job_hours=1, cost_cap_usd=5)
    assert out["results"][0]["vendor"] == "UnknownA"
    assert out["budget_verdict"] is None


def test_mixed_unverified_lead_above_cap_and_every_option_above_cap_is_over():
    data = _feed([_row("UnknownA", 10.0), _row("Hyperstack", 20.0)], {"Hyperstack": HYPER})
    out = _est(data, job_hours=1, cost_cap_usd=5)
    assert out["results"][0]["vendor"] == "UnknownA"
    assert all(f > 5 for f in _floors(out))
    assert out["budget_verdict"] == "over"
    # the verified row keeps its own decided verdict
    by = {r["vendor"]: r for r in out["results"]}
    assert by["Hyperstack"]["budget_verdict"] == "over"


def test_mixed_verified_lead_over_stays_over():
    data = _feed([_row("Hyperstack", 20.0), _row("UnknownB", 30.0)], {"Hyperstack": HYPER})
    out = _est(data, job_hours=1, cost_cap_usd=5)
    assert out["budget_verdict"] == "over"


# ---------------------------------------------------------------- empty results and no cap

def test_all_stale_empty_results_with_cap_keeps_existing_behavior():
    old = "2026-01-01T00:00:00Z"
    data = _feed([_row("UnknownA", 50.0, verified_at=old, checked_at=old)])
    out = estimate_job_cost(data, "H100", job_hours=8, cost_cap_usd=1, now=NOW)
    assert out["count"] == 0 and out["results"] == []
    assert out["budget_verdict"] == "unresolved"
    assert not TC.compute_lower_bound_over(out["results"], 1)


def test_no_cap_preserves_existing_behavior():
    data = _feed([_row("UnknownA", 50.0), _row("UnknownB", 60.0)])
    out = _est(data, job_hours=8)
    assert out["budget_verdict"] == "unresolved"
    out = _est(data, job_hours=8, egress_gb=5)
    assert out["budget_verdict"] == "unresolved"
    for mode in ("brief", "full"):
        live = _call(gpu_family="H100", gpus_per_job=8, job_hours=8, mode=mode)
        assert live["budget_verdict"] == "unresolved"


# ---------------------------------------------------------------- brief key set and size

def test_brief_key_set_unchanged_when_verdict_becomes_over():
    over = _call(gpu_family="H100", gpus_per_job=1, job_hours=8, cost_cap_usd=1, mode="brief")
    plain = _call(gpu_family="H100", gpus_per_job=1, job_hours=8, cost_cap_usd=10**6, mode="brief")
    assert over["budget_verdict"] == "over"
    assert set(over) == set(plain) - ({"budget_verdict_null_reason"} if plain.get("budget_verdict") is None else set())
    assert "budget_verdict_null_reason" not in over
