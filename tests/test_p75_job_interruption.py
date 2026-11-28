"""P75 (Brain #1143): estimate_job_cost checkpoint / restart worst-case and cost cap.

Deterministic: fixtures and a frozen clock only. No live feed, no wall clock.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import jsonschema
import pytest

from core.contract import finalize, output_schema
from core.cost_per_job import JobCostError, estimate_job_cost

NOW = datetime(2026, 11, 28, 17, 0, 0, tzinfo=timezone.utc)
FRESH = "2026-11-28T16:00:00Z"


def _row(vendor, price, *, tier_class="on-demand", interruptible=False, gpu="B200", per=1, min_gpus=1):
    return {
        "advertiser": vendor, "gpu": gpu, "vram_gb": 80, "price_usd": price,
        "gpu_count": per, "min_gpus": min_gpus, "unit": "hour", "tier": "Spot" if interruptible else "On-demand",
        "tier_class": tier_class, "interruptible": interruptible, "billing_unit": "hourly",
        "price_status": "listed", "verified_at": FRESH, "checked_at": FRESH,
        "source_url": f"https://{vendor.lower().replace(' ', '-')}.example/pricing",
        "deal_id": None,
    }


def _feed(*rows):
    return {"rates": list(rows)}


SPOT = _row("Verda", 4.802, tier_class="interruptible", interruptible=True)
OD = _row("Lambda", 7.99)


def test_without_interruption_inputs_subtotal_is_unchanged_floor():
    out = estimate_job_cost(_feed(SPOT, OD), "B200", 1, job_hours=200, allow_interruptible=True, now=NOW)
    by = {r["vendor"]: r for r in out["results"]}
    assert by["Verda"]["compute_subtotal_usd"] == pytest.approx(960.40, abs=0.01)
    assert by["Lambda"]["compute_subtotal_usd"] == pytest.approx(1598.00, abs=0.01)
    assert "worst_case_compute_usd" not in by["Verda"]
    assert "checkpoint_interval_hours" not in out
    assert out["quotes_comparable"] is False
    assert out["non_comparable_costs"] == out["missing_costs"]
    assert "storage" in out["non_comparable_costs"] and "egress" in out["non_comparable_costs"]
    assert out["budget_verdict"] == "unresolved"
    # ranking still follows the zero-interruption floor
    assert [r["vendor"] for r in out["results"]] == ["Verda", "Lambda"]


def test_spot_worst_case_adds_lost_checkpoint_time():
    # 200 h job, 1 h checkpoints, 10 restarts: lost = 10 h; worst = 210 * 4.802 = 1008.42
    out = estimate_job_cost(
        _feed(SPOT, OD), "B200", 1, job_hours=200, allow_interruptible=True, now=NOW,
        checkpoint_interval_hours=1, acceptable_restarts=10,
    )
    by = {r["vendor"]: r for r in out["results"]}
    assert by["Verda"]["compute_subtotal_usd"] == pytest.approx(960.40, abs=0.01)
    assert by["Verda"]["worst_case_extra_hours"] == 10
    assert by["Verda"]["worst_case_job_hours"] == 210
    assert by["Verda"]["worst_case_compute_usd"] == pytest.approx(1008.42, abs=0.01)
    # on-demand is not interruptible: worst case equals the floor
    assert by["Lambda"]["worst_case_extra_hours"] == 0
    assert by["Lambda"]["worst_case_compute_usd"] == pytest.approx(1598.00, abs=0.01)
    assert out["checkpoint_interval_hours"] == 1
    assert out["acceptable_restarts"] == 10
    assert out["cheapest_by_worst_case"]["vendor"] == "Verda"
    # ranking still uses the floor, not the worst case
    assert [r["vendor"] for r in out["results"]] == ["Verda", "Lambda"]


def test_lost_progress_cannot_exceed_the_job():
    # 2 h job, 8 h interval, 3 restarts: each restart loses at most 2 h, not 8.
    data = _feed(_row("SpotCo", 2.0, tier_class="interruptible", interruptible=True, gpu="H100"))
    out = estimate_job_cost(
        data, "H100", 1, job_hours=2, allow_interruptible=True, now=NOW,
        checkpoint_interval_hours=8, acceptable_restarts=3,
    )
    r = out["results"][0]
    assert r["compute_subtotal_usd"] == 4.0
    assert r["worst_case_extra_hours"] == 6
    assert r["worst_case_compute_usd"] == 16.0  # 8 billed hours at $2


def test_worst_case_can_make_spot_more_expensive_than_on_demand():
    # 200 h, 20 h interval, 20 restarts: lost = 400 h; spot worst = 600 * 4.802 = 2881.20 > Lambda 1598
    out = estimate_job_cost(
        _feed(SPOT, OD), "B200", 1, job_hours=200, allow_interruptible=True, now=NOW,
        checkpoint_interval_hours=20, acceptable_restarts=20,
    )
    by = {r["vendor"]: r for r in out["results"]}
    assert by["Verda"]["compute_subtotal_usd"] == pytest.approx(960.40, abs=0.01)
    assert by["Verda"]["worst_case_compute_usd"] == pytest.approx(2881.20, abs=0.01)
    assert out["cheapest_by_worst_case"]["vendor"] == "Lambda"
    assert [r["vendor"] for r in out["results"]] == ["Verda", "Lambda"]


def test_cheapest_by_worst_case_skips_sold_out_that_would_otherwise_win():
    # Sold-out spot is cheaper even after one restart ($9 vs $24). The named
    # cheapest already uses out_of_stock / lead_key; cheapest_by_worst_case
    # must reuse that predicate, not pick the sold-out row on worst-case alone.
    sold = _row("SoldSpot", 1.0, tier_class="interruptible", interruptible=True)
    sold["availability"] = {
        "status": "out of stock when checked",
        "in_stock": False,
        "checked_at": FRESH,
        "origin": "scout",
    }
    live = _row("FreshOd", 3.0)
    out = estimate_job_cost(
        _feed(sold, live), "B200", 1, job_hours=8, allow_interruptible=True, now=NOW,
        checkpoint_interval_hours=1, acceptable_restarts=1,
    )
    by = {r["vendor"]: r for r in out["results"]}
    assert by["SoldSpot"]["in_stock"] is False
    assert by["SoldSpot"]["worst_case_compute_usd"] == pytest.approx(9.0)
    assert by["FreshOd"]["worst_case_compute_usd"] == pytest.approx(24.0)
    assert by["SoldSpot"]["worst_case_compute_usd"] < by["FreshOd"]["worst_case_compute_usd"]
    assert out["results"][0]["vendor"] == "FreshOd"
    assert out["cheapest_by_worst_case"]["vendor"] == "FreshOd"
    assert out["cheapest_by_worst_case"]["worst_case_compute_usd"] == pytest.approx(24.0)


def test_zero_restarts_worst_case_equals_floor_without_interval():
    out = estimate_job_cost(
        _feed(SPOT, OD), "B200", 1, job_hours=200, allow_interruptible=True, now=NOW,
        acceptable_restarts=0,
    )
    by = {r["vendor"]: r for r in out["results"]}
    assert by["Verda"]["worst_case_compute_usd"] == by["Verda"]["compute_subtotal_usd"]
    assert by["Verda"]["worst_case_extra_hours"] == 0
    assert "checkpoint_interval_hours" not in out


def test_cost_cap_flags_worst_case_not_the_floor():
    # Floor 960.40 is under $1100; worst 1008.42 is also under. Raise restarts so worst exceeds.
    under = estimate_job_cost(
        _feed(SPOT, OD), "B200", 1, job_hours=200, allow_interruptible=True, now=NOW,
        checkpoint_interval_hours=1, acceptable_restarts=10, cost_cap_usd=1100,
    )
    by = {r["vendor"]: r for r in under["results"]}
    assert by["Verda"]["within_cost_cap"] is True
    assert by["Lambda"]["within_cost_cap"] is False
    assert under["over_cost_cap_count"] == 1
    assert by["Verda"]["cost_cap_basis"] == "worst_case"
    over = estimate_job_cost(
        _feed(SPOT), "B200", 1, job_hours=200, allow_interruptible=True, now=NOW,
        checkpoint_interval_hours=1, acceptable_restarts=40, cost_cap_usd=1100,
    )
    # floor 960.40 under cap, worst = 240 * 4.802 = 1152.48 over cap
    r = over["results"][0]
    assert r["compute_subtotal_usd"] == pytest.approx(960.40, abs=0.01)
    assert r["worst_case_compute_usd"] == pytest.approx(1152.48, abs=0.01)
    assert r["within_cost_cap"] is False
    assert over["budget_verdict"] == "unresolved"  # missing extras still unknown


def test_cap_without_worst_case_model_uses_the_floor():
    out = estimate_job_cost(
        _feed(SPOT, OD), "B200", 1, job_hours=200, allow_interruptible=True, now=NOW,
        cost_cap_usd=1000,
    )
    by = {r["vendor"]: r for r in out["results"]}
    assert by["Verda"]["within_cost_cap"] is True
    assert by["Verda"]["cost_cap_basis"] == "zero_interruption_floor"
    assert by["Lambda"]["within_cost_cap"] is False
    assert "worst_case_compute_usd" not in by["Verda"]


def test_partial_interruption_pair_is_invalid_argument():
    data = _feed(SPOT)
    with pytest.raises(JobCostError) as ei:
        estimate_job_cost(data, "B200", 1, job_hours=8, allow_interruptible=True, now=NOW,
                          checkpoint_interval_hours=1)
    assert ei.value.code == "invalid_argument"
    assert "together" in ei.value.message
    assert "Example:" in ei.value.message
    with pytest.raises(JobCostError) as ei:
        estimate_job_cost(data, "B200", 1, job_hours=8, allow_interruptible=True, now=NOW,
                          acceptable_restarts=3)
    assert ei.value.code == "invalid_argument"


def test_bad_numbers_are_invalid_argument():
    data = _feed(SPOT)
    with pytest.raises(JobCostError) as ei:
        estimate_job_cost(data, "B200", 1, job_hours=8, now=NOW, checkpoint_interval_hours=0,
                          acceptable_restarts=1)
    assert ei.value.code == "invalid_argument"
    with pytest.raises(JobCostError) as ei:
        estimate_job_cost(data, "B200", 1, job_hours=8, now=NOW, cost_cap_usd=-5)
    assert ei.value.code == "invalid_argument" and "cost_cap_usd" in ei.value.message
    with pytest.raises(JobCostError) as ei:
        estimate_job_cost(data, "B200", 1, job_hours=8, now=NOW, acceptable_restarts=-1,
                          checkpoint_interval_hours=1)
    assert ei.value.code == "invalid_argument"


def test_brief_and_full_keep_new_fields():
    raw = estimate_job_cost(
        _feed(SPOT, OD), "B200", 1, job_hours=200, allow_interruptible=True, now=NOW,
        checkpoint_interval_hours=1, acceptable_restarts=10, cost_cap_usd=1100,
    )
    for mode in ("full", "brief"):
        body = copy.deepcopy(raw)
        # quote_id / issued_at are added by the server wrapper; pin them so the output schema validates.
        body.setdefault("quote_id", "q_aaaaaaaaaaaaaaaaaaaa")
        body.setdefault("issued_at", "2026-11-28T17:00:00Z")
        wrapped = finalize("estimate_job_cost", body, mode)
        assert wrapped["ok"] is True
        assert wrapped["quotes_comparable"] is False
        assert wrapped["acceptable_restarts"] == 10
        assert wrapped["results"][0]["worst_case_compute_usd"]
        if mode == "full":
            jsonschema.validate(json.loads(json.dumps(wrapped)), output_schema("estimate_job_cost"))
