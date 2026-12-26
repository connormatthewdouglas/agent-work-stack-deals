"""Astra recheck: an over-cap recommended rate is never actionable, for every top_n and mode.

Bug: estimate_job_cost(gpu_family="A100", min_vram_gb=80, job_hours=8, cost_cap_usd=10, top_n=2 or 5) recommended
the rentable Lium A100 SXM row (compute subtotal $92.80, above the $10 cap) with actionable=true, because cheaper
unverified alternates left budget_verdict null, so the "over" rule never fired. top_n=1 was already blocked.
The recommended rate's own compute floor above the cap now blocks the recommendation. budget_verdict, the quote
and the ordering are unchanged.

The end-to-end cases use a committed snapshot of the feed with every non-Lium A100 stock claim expired, and a
fixed clock, so the result does not depend on live stock or the wall clock.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import contract  # noqa: E402
from core import stale_planning as sp  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "astra_recheck_0610_over_cap_recommendation_feed.json"
FIXED_NOW = "2026-12-25T22:00:06Z"
MODES = ["brief", "full"]
LIMITS = [1, 2, 5]
CASE = dict(gpu_family="A100", min_vram_gb=80, job_hours=8, cost_cap_usd=10)
LEAD = "r_8fe06cffa0fe"


def _srv():
    from mcp_server import server as S
    return S


@pytest.fixture
def snapshot_feed(monkeypatch):
    S = _srv()
    monkeypatch.setattr(S.gpu_loader, "file", str(FIXTURE))
    monkeypatch.setattr(S.gpu_loader, "_cache", None)
    monkeypatch.setenv("LW_AVAIL_NOW", FIXED_NOW)
    yield S
    S.gpu_loader._cache = None


def _valid(out):
    errs = [e.message for e in jsonschema.Draft202012Validator(contract.output_schema("estimate_job_cost")).iter_errors(
        json.loads(json.dumps(out)))]
    assert errs == [], errs


# ---------------------------------------------------------------- end to end (snapshot feed, fixed clock)

@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("limit", LIMITS)
def test_over_cap_recommendation_is_blocked_for_every_limit_and_mode(snapshot_feed, mode, limit):
    out = snapshot_feed.estimate_job_cost(mode=mode, top_n=limit, **CASE)
    assert out["ok"] is True and out["mode"] == mode
    assert out["recommended_rate"] == LEAD
    lead = next(r for r in out["results"] if r["rate_id"] == LEAD)
    assert lead["compute_subtotal_usd"] == 92.8
    assert out["actionable"] is False
    if limit == 1:
        assert out["budget_verdict"] == "over"
    else:
        # Cheaper unverified alternates keep the all-in verdict unknown; it stays null.
        assert out["budget_verdict"] is None
        assert "92.80" in out["actionable_reason"] and "10.00" in out["actionable_reason"]
        assert any(r["compute_subtotal_usd"] < 10 for r in out["results"][1:])
    _valid(out)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("limit", LIMITS)
def test_within_cap_recommendation_stays_actionable(snapshot_feed, mode, limit):
    out = snapshot_feed.estimate_job_cost(mode=mode, top_n=limit, gpu_family="A100", min_vram_gb=80,
                                          job_hours=8, cost_cap_usd=1000)
    lead = next((r for r in out["results"] if r["rate_id"] == out["recommended_rate"]), None)
    if out["actionable"] is True:
        assert lead is not None and lead["compute_subtotal_usd"] <= 1000
    assert "for compute alone" not in (out.get("actionable_reason") or "")
    _valid(out)


# ---------------------------------------------------------------- unit: patch guard semantics

@pytest.mark.parametrize("limit", LIMITS)
def test_unknown_all_in_cannot_authorize_over_cap_compute(limit):
    rows = [{"rate_id": "lead", "compute_subtotal_usd": 92.80},
            {"rate_id": "other", "compute_subtotal_usd": 8.72}] + [
                {"rate_id": "alt" + str(i), "compute_subtotal_usd": 12.0} for i in range(3)]
    out = {"cost_cap_usd": 10, "budget_verdict": None, "actionable": True,
           "recommended_rate": "lead", "budget_verdict_null_reason": "true_cost_not_published_for_vendor"}
    sp._block_over_cap_recommendation(out, rows[:limit])
    assert out["actionable"] is False
    assert "92.80" in out["actionable_reason"] and "10.00" in out["actionable_reason"]
    assert out["budget_verdict"] is None
    assert out["budget_verdict_null_reason"] == "true_cost_not_published_for_vendor"


@pytest.mark.parametrize("cap,subtotal", [(None, 92.80), (10, 10), (10, 10.001), (10, 8.72)])
def test_recommendation_floor_guard_respects_cents_and_no_cap(cap, subtotal):
    out = {"cost_cap_usd": cap, "actionable": True, "recommended_rate": "lead"}
    sp._block_over_cap_recommendation(out, [{"rate_id": "lead", "compute_subtotal_usd": subtotal}])
    assert out["actionable"] is True


@pytest.mark.parametrize("actionable", [False, None])
def test_guard_never_turns_a_non_actionable_answer_into_something_else(actionable):
    out = {"cost_cap_usd": 10, "actionable": actionable, "actionable_reason": "kept", "recommended_rate": "lead"}
    sp._block_over_cap_recommendation(out, [{"rate_id": "lead", "compute_subtotal_usd": 92.80}])
    assert out["actionable"] is actionable and out["actionable_reason"] == "kept"


def test_guard_judges_the_recommended_rate_not_the_cheapest_row():
    rows = [{"rate_id": "cheap", "compute_subtotal_usd": 1.0}, {"rate_id": "lead", "compute_subtotal_usd": 92.80}]
    out = {"cost_cap_usd": 10, "actionable": True, "recommended_rate": "lead"}
    sp._block_over_cap_recommendation(out, rows)
    assert out["actionable"] is False
    rows = [{"rate_id": "lead", "compute_subtotal_usd": 1.0}, {"rate_id": "dear", "compute_subtotal_usd": 92.80}]
    out = {"cost_cap_usd": 10, "actionable": True, "recommended_rate": "lead"}
    sp._block_over_cap_recommendation(out, rows)
    assert out["actionable"] is True
