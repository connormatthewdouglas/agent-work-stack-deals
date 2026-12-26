"""Astra Phase 2 MCP engine fixes.

Fix 1: estimate_job_cost with budget_verdict "over" is never actionable=true (brief and full). The verdict stays
"over" (the earlier fail-closed rule is not re-run), and actionable_reason says why and what to do next.
Within-budget, unresolved and no-budget answers keep actionable as before.

Fix 2: opt-in compact=true on find_available_gpus and compare_gpu_prices returns a small decision view, omits
unknown rows while disclosing their counts, and leaves omitted compact=false responses unchanged.
"""
from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import contract  # noqa: E402
from core import compact_response  # noqa: E402

FEED = ROOT / "api" / "v1" / "gpu-prices.json"
MODES = ["brief", "full"]


def _srv():
    from mcp_server import server as S
    return S


@pytest.fixture(autouse=True)
def _local_feed(monkeypatch):
    S = _srv()
    monkeypatch.setattr(S.gpu_loader, "file", str(FEED))
    monkeypatch.setattr(S.gpu_loader, "_cache", None)
    monkeypatch.setattr(S.history_loader, "file", str(ROOT / "api" / "v1" / "gpu-prices" / "history.json"))
    monkeypatch.setattr(S.history_loader, "_cache", None)


def _size(o) -> int:
    return len(json.dumps(o, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _valid(tool, out):
    errs = [e.message for e in jsonschema.Draft202012Validator(contract.output_schema(tool)).iter_errors(
        json.loads(json.dumps(out)))]
    assert errs == [], errs


# ---------------------------------------------------------------- Fix 1

OVER = dict(gpu_family="H100", gpus_per_job=4, job_hours=72, cost_cap_usd=800)


OVER_BUDGET_FEED = ROOT / "tests" / "fixtures" / "astra_phase2_over_budget_feed.json"
OVER_BUDGET_NOW = "2026-12-25T22:00:00Z"


@pytest.fixture
def _over_budget_fixture(monkeypatch):
    """Self-contained synthetic feed and fixed clock, so the over-budget case does not depend on which live rows
    happen to be rentable_now (a live rebuild can leave only a cheaper row whose true cost is unpublished, and the
    verdict is then legitimately null)."""
    S = _srv()
    monkeypatch.setattr(S.gpu_loader, "file", str(OVER_BUDGET_FEED))
    monkeypatch.setattr(S.gpu_loader, "_cache", None)
    monkeypatch.setenv("LW_AVAIL_NOW", OVER_BUDGET_NOW)
    yield
    S.gpu_loader._cache = None


@pytest.mark.parametrize("mode", MODES)
def test_over_budget_is_not_actionable_and_verdict_stays_over(mode, _over_budget_fixture):
    out = _srv().estimate_job_cost(mode=mode, **OVER)
    assert out["ok"] is True and out["mode"] == mode
    assert out["budget_verdict"] == "over"
    assert out["actionable"] is False
    reason = out["actionable_reason"]
    assert isinstance(reason, str) and "budget_verdict is over" in reason
    assert "cost_cap_usd 800" in reason
    assert "Next step:" in reason and "Raise cost_cap_usd" in reason
    assert "budget_verdict_null_reason" not in out or out["budget_verdict_null_reason"] is None
    _valid("estimate_job_cost", out)


WITHIN_BUDGET_NOW = OVER_BUDGET_NOW


@pytest.fixture
def _within_budget_fixture(monkeypatch, tmp_path):
    """Self-contained synthetic feed and fixed clock, so the within-budget case does not depend on live A100 prices
    or on which live rows happen to be rentable_now. One rentable A100 SXM 80 GB row at $0.87/GPU-h: 8 h = $6.96,
    within cost_cap_usd 10. When the live recommended A100 row costs more than the cap, the answer is legitimately
    over budget and carries a "Next step:" reason, which made this test fail on live price drift."""
    feed = json.loads(OVER_BUDGET_FEED.read_text(encoding="utf-8"))
    feed["_fixture_note"] = ("Self-contained synthetic GPU feed for the Astra Phase 2 within-budget contract test: "
                             "one A100 SXM 80 GB on-demand row at $0.87/GPU-h, checked 2026-12-25T22:00:00Z. "
                             "1 GPU x 8 h = $6.96, within cost_cap_usd 10. Not live data.")
    row = feed["rates"][0]
    row.update(gpu="A100 SXM", canonical_model="A100", vram_gb=80, price_usd=0.87, hourly_equiv_usd=0.87,
               basis="A100 SXM 80 GB synthetic")
    row["availability"]["price_at_claim_usd"] = 0.87
    path = tmp_path / "within_budget_feed.json"
    path.write_text(json.dumps(feed), encoding="utf-8")
    S = _srv()
    monkeypatch.setattr(S.gpu_loader, "file", str(path))
    monkeypatch.setattr(S.gpu_loader, "_cache", None)
    monkeypatch.setenv("LW_AVAIL_NOW", WITHIN_BUDGET_NOW)
    yield
    S.gpu_loader._cache = None


@pytest.mark.parametrize("mode", MODES)
def test_within_budget_stays_actionable(mode, _within_budget_fixture):
    out = _srv().estimate_job_cost(gpu_family="A100", job_hours=8, min_vram_gb=80, cost_cap_usd=10, mode=mode)
    assert out["budget_verdict"] == "within"
    assert out.get("rentable_now_count"), out.get("rentable_now_count")
    assert out["ok"] is True
    if out["budget_verdict"] == "within" and out.get("rentable_now_count"):
        assert out["actionable"] is True
        assert out["actionable_reason"] is None
    assert "Next step:" not in (out.get("actionable_reason") or "")
    _valid("estimate_job_cost", out)


@pytest.mark.parametrize("mode", MODES)
def test_no_budget_unchanged_and_unresolved(mode):
    out = _srv().estimate_job_cost(gpu_family="A100", job_hours=8, mode=mode)
    assert out["budget_verdict"] == "unresolved"
    assert "Next step:" not in (out.get("actionable_reason") or "")
    if out.get("rentable_now_count") and out["results"] and out["recommended_rate"] == out["results"][0]["rate_id"]:
        assert out["actionable"] is True
    _valid("estimate_job_cost", out)


@pytest.mark.parametrize("mode", MODES)
def test_live_feed_never_actionable_when_over(mode):
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    fams = sorted({r.get("canonical_model") for r in feed["rates"] if r.get("canonical_model")})
    seen_over = 0
    for fam in fams:
        for hours in (1, 8, 72):
            for cap in (5, 50, 800):
                out = _srv().estimate_job_cost(gpu_family=fam, job_hours=hours, cost_cap_usd=cap, mode=mode)
                if not out.get("ok"):
                    continue
                if out.get("budget_verdict") == "over":
                    seen_over += 1
                    assert out["actionable"] is False, (fam, hours, cap)
                    assert "Next step:" in (out.get("actionable_reason") or ""), (fam, hours, cap)
    assert seen_over > 0


def test_over_budget_rule_runs_after_fail_closed_and_keeps_over():
    from core import stale_planning as sp
    out = {"cost_cap_usd": 100.0, "budget_verdict": "over", "actionable": True, "actionable_reason": None,
           "recommended_rate": "r_a", "results": [
               {"rate_id": "r_a", "vendor": "A", "gpu": "X", "compute_subtotal_usd": 150.0},
               {"rate_id": "r_b", "vendor": "B", "gpu": "X", "compute_subtotal_usd": 20.0}]}
    sp._over_budget_not_go_ahead(out, out["results"])
    assert out["actionable"] is False
    assert out["budget_verdict"] == "over"
    assert out["recommended_rate"] == "r_a"
    assert "50 over the cap" in out["actionable_reason"]
    assert "B X at 20" in out["actionable_reason"]


def test_not_over_verdicts_are_untouched_by_rule():
    from core import stale_planning as sp
    for verdict in ("within", "unresolved", None):
        out = {"cost_cap_usd": 100.0, "budget_verdict": verdict, "actionable": True, "actionable_reason": None,
               "results": [{"rate_id": "r_a", "compute_subtotal_usd": 10.0}]}
        before = json.loads(json.dumps(out))
        sp._over_budget_not_go_ahead(out, out["results"])
        assert out == before


# ---------------------------------------------------------------- Fix 2

def test_compact_default_false_and_omitted_is_identical():
    S = _srv()
    assert inspect.signature(S.find_available_gpus).parameters["compact"].default is False
    assert inspect.signature(S.compare_gpu_prices).parameters["compact"].default is False
    for mode in MODES:
        a = S.find_available_gpus("H100", gpus=4, mode=mode)
        b = S.find_available_gpus("H100", gpus=4, mode=mode, compact=False)
        assert a.keys() == b.keys()
        assert "compact" not in a
        c = S.compare_gpu_prices("H100", mode=mode)
        assert "compact" not in c


@pytest.mark.parametrize("mode", MODES)
def test_find_compact_is_much_smaller_and_discloses_unknowns(mode):
    S = _srv()
    base = S.find_available_gpus("H100", gpus=4, mode=mode)
    comp = S.find_available_gpus("H100", gpus=4, mode=mode, compact=True)
    assert comp["ok"] is True and comp["compact"] is True
    assert _size(comp) < _size(base) * 0.25
    assert _size(comp) < 12000
    assert comp["unknown"] == []
    assert comp["unknown_total"] == base["unknown_total"]
    assert comp["unknown_rows_omitted"] == len(base["unknown"]) + (base.get("unknown_rows_omitted") or 0)
    assert comp["unknown_by_reason"] == base["unknown_by_reason"]
    assert comp["unknown_cursor"]["list_with"] == {"compact": False, "include_unknown": True}
    assert [r["rate_id"] for r in comp["available"]] == [r["rate_id"] for r in base["available"]]
    assert comp["available_total"] == base["available_total"]
    for r in comp["available"]:
        assert {"rate_id", "advertiser", "gpu", "hourly_usd", "source_url"} <= set(r)
        assert None not in r.values()
    assert "compact_omitted" in comp
    _valid("find_available_gpus", comp)


@pytest.mark.parametrize("mode", MODES)
def test_compare_compact_is_smaller_and_keeps_ranking(mode):
    S = _srv()
    base = S.compare_gpu_prices("H100", mode=mode)
    comp = S.compare_gpu_prices("H100", mode=mode, compact=True)
    assert comp["compact"] is True
    assert _size(comp) < _size(base) * 0.5
    assert [r["rate_id"] for r in comp["results"]] == [r["rate_id"] for r in base["results"]]
    assert comp["count"] == base["count"] and comp["summary"] == base["summary"]
    for r in comp["results"]:
        assert {"rank", "rate_id", "advertiser", "gpu", "hourly_usd", "source_url"} <= set(r)
        assert "trend" not in r and "availability_rate_7d" not in r
    _valid("compare_gpu_prices", comp)


def test_compact_with_include_unknown_false_counts_all_omitted_unknowns():
    S = _srv()
    base = S.find_available_gpus("H100", gpus=4, mode="brief", include_unknown=False)
    comp = S.find_available_gpus("H100", gpus=4, mode="brief", include_unknown=False, compact=True)
    assert comp["unknown"] == []
    assert comp["unknown_rows_omitted"] == base["unknown_total"]
    assert comp["unknown_total"] == base["unknown_total"]


@pytest.mark.parametrize("bad", ["yes", 1, 0, None, "true"])
def test_compact_rejects_non_boolean(bad):
    S = _srv()
    for out in (S.find_available_gpus("H100", compact=bad), S.compare_gpu_prices("H100", compact=bad)):
        assert out["ok"] is False
        assert out["error"]["code"] == "invalid_argument"


def test_compact_does_not_hide_errors():
    out = _srv().find_available_gpus("not-a-real-gpu-zzz", compact=True)
    assert out["ok"] is False and "error" in out
    assert "compact" not in out


def test_compact_keeps_staleness_clocks():
    comp = _srv().find_available_gpus("H100", gpus=4, mode="full", compact=True)
    assert "as_of" in comp and "served_at" in comp
    assert "retrieval" in comp and "status" in comp["retrieval"]


def test_compact_module_lists_only_lookup_tools():
    assert compact_response.COMPACT_TOOLS == ("find_available_gpus", "compare_gpu_prices")
