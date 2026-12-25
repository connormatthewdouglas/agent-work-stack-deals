"""budget_verdict fails closed when no confirmed rentable_now option backs it.

Bug: estimate_job_cost(gpu_family="MI300X", job_hours=60, cost_cap_usd=200) returned actionable=false and
recommended_rate=null (0 confirmed rentable_now rows) yet budget_verdict="within", judged on the unverified
RunPod row r_63549b135818 ($143.40). With a budget and actionable=false, "within" (and legacy "unresolved") now
read null with budget_verdict_null_reason "no_confirmed_rentable_option"; "over" is kept only when every returned
option's compute subtotal alone strictly exceeds the cap. With actionable=true, "within" must be backed by a
confirmed rentable_now row.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jsonschema
import pytest

from core import contract
from tests.test_p112_p113_actionable_ranking import _clock, _load_custom_feed, _rate, _ts
from tests.test_p45_marketplace_query import _BRIEF_ALLOWLISTED_CAP

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"
REASON = "no_confirmed_rentable_option"
REASON_TRUE = "no_confirmed_rentable_option_within_budget"
MODES = ["full", "brief"]


def _schema():
    return contract.output_schema("estimate_job_cost")


def _validate(out):
    errs = [e.message for e in jsonschema.Draft202012Validator(_schema()).iter_errors(json.loads(json.dumps(out)))]
    assert errs == [], errs


def _in_stock(now):
    ts = _ts(now, 1.0)
    return {"status": "available when checked", "in_stock": True, "checked_at": ts, "stock_read_at": ts,
            "origin": "scout", "max_age_hours": 8.0, "availability_expires_at": _ts(now, -7.0),
            "failure_reason": None, "failure_reason_detail": None}


def _tc():
    return {"egress_usd_per_gb": 0, "egress_free_gb": None, "egress_unit_note": "unlimited_free",
            "storage_usd_per_gb_month": 0.0, "ephemeral_storage_included": True,
            "billing_increment_seconds": 1, "min_billing_seconds": 0, "min_billing_usd": 0,
            "source_url": "https://example.test/pricing", "checked_at": "2026-12-24T12:15:00Z", "evidence": []}


def _serve(tmp_path, monkeypatch, rates, *, true_cost_vendors=()):
    now = _clock()
    server, now = _load_custom_feed(tmp_path, monkeypatch, rates, now=now)
    if true_cost_vendors:
        p = Path(server.gpu_loader.file)
        doc = json.loads(p.read_text(encoding="utf-8"))
        doc["vendors"] = [{"vendor": v, "extras": {"true_cost": _tc()}} for v in true_cost_vendors]
        p.write_text(json.dumps(doc), encoding="utf-8")
        server.gpu_loader._cache = None
    monkeypatch.setenv("LW_AVAIL_NOW", now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return server, now


@pytest.fixture
def live(monkeypatch):
    from mcp_server import server
    monkeypatch.setattr(server.gpu_loader, "file", str(FEED))
    monkeypatch.setattr(server.gpu_loader, "_cache", None)
    return server


# ---------------------------------------------------------------- live repro (committed feed)

@pytest.mark.parametrize("mode", MODES)
def test_mi300x_60h_cap_200_is_not_within_without_confirmed_rentable_option(live, mode):
    out = live.estimate_job_cost(gpu_family="MI300X", job_hours=60, cost_cap_usd=200, mode=mode)
    assert out["ok"] is True and out["mode"] == mode
    assert out["actionable"] is False and out["recommended_rate"] is None
    assert out["rentable_now_count"] == 0
    assert out["budget_verdict"] is None
    assert out["budget_verdict_null_reason"] == REASON
    _validate(out)


def test_mi300x_full_rows_stay_visible_as_price_references(live):
    out = live.estimate_job_cost(gpu_family="MI300X", job_hours=60, cost_cap_usd=200, mode="full")
    assert out["results"], "unverified price references are never hidden"
    assert any(r["compute_subtotal_usd"] <= 200 for r in out["results"])


@pytest.mark.parametrize("mode", MODES)
def test_live_feed_never_says_within_when_not_actionable(live, mode):
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    fams = sorted({r.get("canonical_model") for r in feed["rates"] if r.get("canonical_model")})
    checked = 0
    for fam in fams:
        for hours in (1, 8, 60):
            for cap in (5, 50, 200, 1000):
                out = live.estimate_job_cost(gpu_family=fam, job_hours=hours, cost_cap_usd=cap, mode=mode)
                if not out.get("ok") or not out.get("results"):
                    continue
                checked += 1
                if out["actionable"] is False:
                    assert out["budget_verdict"] != "within", (fam, hours, cap)
                    assert out["budget_verdict"] != "unresolved", (fam, hours, cap)
                    if out["budget_verdict"] == "over":
                        assert all(r["compute_subtotal_usd"] > cap for r in out["results"]), (fam, hours, cap)
                    else:
                        assert out["budget_verdict"] is None
                        # Already-null verdicts keep their existing true-cost reason (full mode only, as before).
                        if out.get("budget_verdict_null_reason") is not None or mode == "full":
                            assert isinstance(out.get("budget_verdict_null_reason"), str)
                elif out["budget_verdict"] == "within":
                    assert out["recommended_rate"] == out["results"][0]["rate_id"]
    assert checked > 50


# ---------------------------------------------------------------- fixtures

@pytest.mark.parametrize("mode", MODES)
def test_actionable_false_every_option_compute_above_cap_stays_over(tmp_path, monkeypatch, mode):
    now = _clock()
    rates = [_rate("UnverifiedA", 5.0, now, gpu="MI300X"), _rate("UnverifiedB", 6.0, now, gpu="MI300X")]
    server, _ = _serve(tmp_path, monkeypatch, rates)
    out = server.estimate_job_cost(gpu_family="MI300X", job_hours=10, cost_cap_usd=40, mode=mode)
    assert out["actionable"] is False and out["recommended_rate"] is None
    assert all(r["compute_subtotal_usd"] > 40 for r in out["results"])
    assert out["budget_verdict"] == "over"
    assert "budget_verdict_null_reason" not in out or out["budget_verdict_null_reason"] != REASON
    _validate(out)


@pytest.mark.parametrize("mode", MODES)
def test_actionable_false_option_equal_to_cap_is_null_not_within_not_over(tmp_path, monkeypatch, mode):
    now = _clock()
    rates = [_rate("UnverifiedA", 4.0, now, gpu="MI300X"), _rate("UnverifiedB", 9.0, now, gpu="MI300X")]
    server, _ = _serve(tmp_path, monkeypatch, rates, true_cost_vendors=["UnverifiedA", "UnverifiedB"])
    out = server.estimate_job_cost(gpu_family="MI300X", job_hours=10, cost_cap_usd=40, mode=mode)
    assert out["actionable"] is False
    assert out["results"][0]["compute_subtotal_usd"] == pytest.approx(40.0)
    assert out["budget_verdict"] is None
    assert out["budget_verdict_null_reason"] == REASON
    _validate(out)


@pytest.mark.parametrize("mode", MODES)
def test_actionable_false_unverified_within_cap_is_null(tmp_path, monkeypatch, mode):
    now = _clock()
    rates = [_rate("UnverifiedA", 2.0, now, gpu="MI300X"), _rate("UnverifiedB", 3.0, now, gpu="MI300X")]
    server, _ = _serve(tmp_path, monkeypatch, rates, true_cost_vendors=["UnverifiedA", "UnverifiedB"])
    full = server.estimate_job_cost(gpu_family="MI300X", job_hours=10, cost_cap_usd=100, mode="full")
    assert full["results"][0]["budget_verdict"] == "within"  # the row itself is a price reference within the cap
    out = server.estimate_job_cost(gpu_family="MI300X", job_hours=10, cost_cap_usd=100, mode=mode)
    assert out["actionable"] is False
    assert out["budget_verdict"] is None and out["budget_verdict_null_reason"] == REASON
    _validate(out)


@pytest.mark.parametrize("mode", MODES)
def test_actionable_false_lead_over_but_cheaper_option_within_cap_is_null(tmp_path, monkeypatch, mode):
    # Lead row judged over, but not every returned option's compute exceeds the cap: not a lower-bound "over".
    now = _clock()
    rates = [_rate("UnverifiedA", 2.0, now, gpu="MI300X")]
    server, _ = _serve(tmp_path, monkeypatch, rates, true_cost_vendors=["UnverifiedA"])
    out = server.estimate_job_cost(gpu_family="MI300X", job_hours=10, cost_cap_usd=100, mode=mode)
    assert out["actionable"] is False
    assert out["budget_verdict"] is None


@pytest.mark.parametrize("mode", MODES)
def test_actionable_true_confirmed_rentable_within_cap_is_within(tmp_path, monkeypatch, mode):
    now = _clock()
    rates = [_rate("HealthyCloud", 2.0, now, gpu="MI300X", availability=_in_stock(now)),
             _rate("UnverifiedB", 1.0, now, gpu="MI300X")]
    server, _ = _serve(tmp_path, monkeypatch, rates, true_cost_vendors=["HealthyCloud", "UnverifiedB"])
    out = server.estimate_job_cost(gpu_family="MI300X", job_hours=10, cost_cap_usd=100, mode=mode)
    assert out["actionable"] is True
    assert out["results"][0]["vendor"] == "HealthyCloud"
    assert out["recommended_rate"] == out["results"][0]["rate_id"]
    assert out["budget_verdict"] == "within"
    assert out.get("budget_verdict_null_reason") not in (REASON, REASON_TRUE)
    _validate(out)


@pytest.mark.parametrize("mode", MODES)
def test_actionable_true_rentable_over_cap_is_not_within_because_of_cheaper_unverified(tmp_path, monkeypatch, mode):
    now = _clock()
    rates = [_rate("HealthyCloud", 20.0, now, gpu="MI300X", availability=_in_stock(now)),
             _rate("UnverifiedB", 1.0, now, gpu="MI300X")]
    server, _ = _serve(tmp_path, monkeypatch, rates, true_cost_vendors=["HealthyCloud", "UnverifiedB"])
    out = server.estimate_job_cost(gpu_family="MI300X", job_hours=10, cost_cap_usd=100, mode=mode)
    assert out["actionable"] is False
    assert out["results"][0]["vendor"] == "HealthyCloud"
    assert out["budget_verdict"] != "within"
    _validate(out)


@pytest.mark.parametrize("mode", MODES)
def test_no_budget_is_unchanged(live, mode):
    out = live.estimate_job_cost(gpu_family="MI300X", job_hours=60, mode=mode)
    assert out["budget_verdict"] == "unresolved"
    assert "budget_verdict_null_reason" not in out


def test_brief_rows_unchanged_and_structural_budget_holds(live):
    brief = live.estimate_job_cost(gpu_family="MI300X", job_hours=60, cost_cap_usd=200, mode="brief")
    # Only the top-level verdict and its reason change; brief rows keep the budgeted key set.
    assert brief["results"]
    for row in brief["results"][:contract.BRIEF_BUDGET_ROWS]:
        assert contract._brief_row_bytes(row) <= contract.BRIEF_BUDGET_BYTES
    assert contract.BRIEF_BUDGET_BYTES <= _BRIEF_ALLOWLISTED_CAP - 150
