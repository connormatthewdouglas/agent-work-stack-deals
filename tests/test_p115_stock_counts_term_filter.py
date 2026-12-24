"""P115 (rivetquill): distinct stock-check counts beside row counts, a term filter applied before the cheapest
row per stock check, and the one-second stock-check expiry boundary (Dec 16 05:21:08 vs 05:21:09 UTC).

Rows sharing one stock_check_request_id are one observation. Rows without a request id are never counted as checks.
"""
from __future__ import annotations

import copy
import inspect
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import contract  # noqa: E402
from core import deals  # noqa: E402
from core import stock_check_counts as SC  # noqa: E402
from core.cost_per_job import estimate_job_cost, JobCostError  # noqa: E402

FEED = ROOT / "api" / "v1" / "gpu-prices.json"
SNAP = ROOT / "tests" / "fixtures" / "p115-gpu-prices-2026-12-16T043118Z.json"
CIVO_CHECK = "civo-20261215T212108Z-98d16495"
TOOLS = ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost")
OUTCOMES = ("ok", "failed", "stale", "never_checked", "unknown")
GPUS = ["H100", "A100", "RTX 4090", "L40S", "B200"]


def _feed():
    return json.loads(FEED.read_text(encoding="utf-8"))


def _snap():
    return json.loads(SNAP.read_text(encoding="utf-8"))


def _at(h, m, s):
    return datetime(2026, 12, 16, h, m, s, tzinfo=timezone.utc)


def _srv():
    from mcp_server import server as S
    return S


@pytest.fixture
def snap_server(monkeypatch):
    S = _srv()
    monkeypatch.setattr(S.gpu_loader, "file", str(SNAP))
    monkeypatch.setattr(S.gpu_loader, "_cache", None)
    monkeypatch.setenv("LW_AVAIL_NOW", "2026-12-16T04:31:18Z")
    return S


def _call(tool, mode="full", **kw):
    return getattr(_srv(), tool)(mode=mode, **kw)


def _args(tool, gpu="H100"):
    if tool == "estimate_job_cost":
        return {"gpu": gpu, "job_hours": 8}
    if tool == "find_available_gpus":
        return {"gpu": gpu, "limit": 25}
    return {"gpu": gpu, "limit": 25}


def _schema_errors(tool, out):
    return [e.message for e in jsonschema.Draft202012Validator(contract.output_schema(tool)).iter_errors(out)]


def _count_objects(tool, out):
    c = out["distinct_stock_check_counts"]
    return list(c.values()) if tool == "find_available_gpus" else [c]


def _check_invariants(c):
    assert c["rows_with_request_id"] + c["rows_without_request_id"] == c["row_count"]
    assert sum(c["rows_by_outcome"].values()) == c["row_count"]
    assert sum(c["rows_without_request_id_by_outcome"].values()) == c["rows_without_request_id"]
    assert set(c["rows_by_outcome"]) == set(OUTCOMES)
    d = c["distinct_stock_checks"]
    if c["row_count"] == 0:
        assert d == 0
    elif c["rows_with_request_id"] == 0:
        assert d is None and c["distinct_stock_checks_null_reason"] == SC.NULL_NONE_RECORDED
    else:
        assert isinstance(d, int) and 1 <= d <= c["rows_with_request_id"]
        assert c["distinct_stock_checks_null_reason"] is None
    assert c["distinct_stock_checks_complete"] == (c["rows_without_request_id"] == 0)
    for oc in OUTCOMES:
        rows_oc = c["rows_by_outcome"][oc]
        with_id = rows_oc - c["rows_without_request_id_by_outcome"][oc]
        v = c["distinct_stock_checks_by_outcome"][oc]
        if rows_oc == 0:
            assert v == 0
        elif with_id == 0:
            assert v is None, oc
            assert c["distinct_stock_checks_by_outcome_null_reason"][oc] == SC.NULL_NONE_RECORDED
        else:
            assert isinstance(v, int) and 1 <= v <= with_id
            if d is not None:
                assert v <= d


# ------------------------------------------------------------ distinct stock-check counts

def test_counts_unit_shared_request_id_is_one_observation():
    recs = [{"stock_check_request_id": "a", "stock_check_outcome": "ok"}] * 4
    c = SC.counts_for(recs)
    assert c["row_count"] == 4 and c["distinct_stock_checks"] == 1
    _check_invariants(c)


def test_counts_unit_rows_without_id_are_not_checks_and_null_not_zero():
    recs = [{"stock_check_request_id": None, "stock_check_outcome": "never_checked"}] * 3
    c = SC.counts_for(recs)
    assert c["distinct_stock_checks"] is None
    assert c["distinct_stock_checks_null_reason"] == SC.NULL_NONE_RECORDED
    assert c["rows_without_request_id"] == 3
    assert c["distinct_stock_checks_by_outcome"]["never_checked"] is None
    _check_invariants(c)
    empty = SC.counts_for([])
    assert empty["distinct_stock_checks"] == 0 and empty["row_count"] == 0


def test_counts_unit_outcomes_are_not_conflated():
    recs = [
        {"stock_check_request_id": "ok1", "stock_check_outcome": "ok"},
        {"stock_check_request_id": "f1", "stock_check_outcome": "failed"},
        {"stock_check_request_id": "f1", "stock_check_outcome": "failed"},
        {"stock_check_request_id": "s1", "stock_check_outcome": "stale"},
        {"stock_check_request_id": "mix", "stock_check_outcome": "ok"},
        {"stock_check_request_id": "mix", "stock_check_outcome": "stale"},
        {"stock_check_request_id": None, "stock_check_outcome": "unknown"},
    ]
    c = SC.counts_for(recs)
    by = c["distinct_stock_checks_by_outcome"]
    assert c["distinct_stock_checks"] == 4
    assert by["ok"] == 2 and by["failed"] == 1 and by["stale"] == 2
    assert by["unknown"] is None and by["never_checked"] == 0
    assert c["rows_by_outcome"]["failed"] == 2
    _check_invariants(c)


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("mode", ["brief", "full"])
@pytest.mark.parametrize("gpu", GPUS)
def test_counts_present_and_consistent_in_brief_and_full(tool, mode, gpu):
    out = _call(tool, mode, **_args(tool, gpu))
    if not out.get("ok"):
        pytest.skip("gpu not tracked")
    assert "distinct_stock_check_counts" in out, (tool, mode)
    for c in _count_objects(tool, out):
        _check_invariants(c)
    assert _schema_errors(tool, out) == []


@pytest.mark.parametrize("tool", TOOLS)
def test_brief_and_full_counts_agree(tool):
    b = _call(tool, "brief", **_args(tool))
    f = _call(tool, "full", **_args(tool))
    assert b["distinct_stock_check_counts"] == f["distinct_stock_check_counts"]
    assert "cheapest_per_stock_check" in f and "cheapest_per_stock_check" not in b


def test_find_bucket_counts_partition_rows():
    for gpu in GPUS:
        out = deals.find_available_gpus(_feed(), gpu, limit=25)
        c = out["distinct_stock_check_counts"]
        assert c["available"]["row_count"] == out["available_total"]
        assert c["sold_out"]["row_count"] == out["sold_out_total"]
        assert c["unknown"]["row_count"] == out["unknown_total"]
        assert c["all"]["row_count"] == out["available_total"] + out["sold_out_total"] + out["unknown_total"]
        ids = set()
        for bucket in ("available", "sold_out", "unknown"):
            ids |= {r["stock_check_request_id"] for r in out[bucket] if r.get("stock_check_request_id")}
        assert c["all"]["distinct_stock_checks"] == (len(ids) if ids else (None if c["all"]["row_count"] else 0))
        for bucket in ("available", "sold_out", "unknown"):
            bids = {r["stock_check_request_id"] for r in out[bucket] if r.get("stock_check_request_id")}
            assert c[bucket]["distinct_stock_checks"] == (len(bids) if bids else (None if c[bucket]["row_count"] else 0))


def test_compare_counts_match_filtered_rows_not_limited_page():
    feed = _feed()
    full = deals.compare_gpu_prices(feed, "H100", limit=25, on_demand_only=True)
    small = deals.compare_gpu_prices(feed, "H100", limit=2, on_demand_only=True)
    assert full["distinct_stock_check_counts"]["row_count"] == full["total"]
    assert small["distinct_stock_check_counts"] == full["distinct_stock_check_counts"]


def test_dec16_four_green_civo_h100_rows_are_one_stock_check(snap_server):
    snap = _snap()
    rows = [r for r in snap["rates"] if r["advertiser"] == "Civo" and r["gpu"] == "H100 SXM"]
    assert len(rows) == 4 and {r["stock_check_request_id"] for r in rows} == {CIVO_CHECK}
    # The feed rows themselves: four green Civo H100 rows, one shared check.
    c = SC.counts_for(rows)
    assert c["row_count"] == 4 and c["distinct_stock_checks"] == 1
    assert c["distinct_stock_checks_by_outcome"]["ok"] == 1
    # Tool rows that carry the check: on-demand by default (1 row), all four once term=reserved/on_demand are combined.
    res = deals.find_available_gpus(snap, "H100", limit=25, on_demand_only=False, now=_at(5, 21, 8), term="reserved")
    od = deals.find_available_gpus(snap, "H100", limit=25, on_demand_only=True, now=_at(5, 21, 8))
    listed = lambda o: [r for b in ("available", "sold_out", "unknown") for r in o[b]
                        if r.get("vendor") == "Civo" and r.get("stock_check_request_id") == CIVO_CHECK and "H100" in r["gpu"]]
    assert len(listed(res)) == 3 and SC.counts_for(listed(res))["distinct_stock_checks"] == 1
    assert len(listed(od)) == 1 and SC.counts_for(listed(od))["distinct_stock_checks"] == 1
    cmp_all = deals.compare_gpu_prices(snap, "H100", limit=25, on_demand_only=False, include_reserved=True, now=_at(5, 21, 8))
    pick = [x for x in cmp_all["cheapest_per_stock_check"] if x["stock_check_request_id"] == CIVO_CHECK]
    assert pick[0]["rows_in_check"] == 4


# ------------------------------------------------------------ cheapest per stock check, after the term filter

def test_cheapest_per_check_without_term_filter_would_pick_24_month_but_on_demand_term_does_not():
    snap = _snap()
    now = _at(5, 21, 8)
    unfiltered = deals.compare_gpu_prices(snap, "H100", limit=25, on_demand_only=False, include_reserved=True, now=now)
    civo = [x for x in unfiltered["cheapest_per_stock_check"] if x["stock_check_request_id"] == CIVO_CHECK]
    assert len(civo) == 1 and civo[0]["tier"] == "24-month commitment" and civo[0]["hourly_usd"] == 2.59
    assert civo[0]["rows_in_check"] == 4
    for tool_out in (
        deals.compare_gpu_prices(snap, "H100", limit=25, on_demand_only=False, include_reserved=True, now=now, term="on_demand"),
        estimate_job_cost(snap, gpu="H100", job_hours=8, now=now, term="on_demand"),
        deals.find_available_gpus(snap, "H100", limit=25, on_demand_only=False, now=now, term="on_demand"),
    ):
        civo = [x for x in tool_out["cheapest_per_stock_check"] if x["stock_check_request_id"] == CIVO_CHECK]
        assert len(civo) == 1
        assert civo[0]["tier_class"] == "on-demand" and civo[0]["hourly_usd"] == 2.99
        assert all(x["tier_class"] != "reserved" for x in tool_out["cheapest_per_stock_check"])


def test_default_estimate_quotes_on_demand_civo_not_commitment():
    out = estimate_job_cost(_snap(), gpu="H100", job_hours=8, now=_at(5, 21, 8))
    civo = [r for r in out["results"] if r["vendor"] == "Civo"]
    assert civo and civo[0]["tier"] == "On-demand" and civo[0]["compute_subtotal_usd"] == 23.92
    assert all(r["tier_class"] != "reserved" for r in out["results"])


@pytest.mark.parametrize("tool", TOOLS)
def test_cheapest_per_check_groups_only_rows_with_ids_and_picks_minimum(tool):
    feed = _feed()
    if tool == "compare_gpu_prices":
        out = deals.compare_gpu_prices(feed, "H100", limit=25, on_demand_only=False, include_reserved=True)
    elif tool == "find_available_gpus":
        out = deals.find_available_gpus(feed, "H100", limit=25, on_demand_only=False)
    else:
        out = estimate_job_cost(feed, gpu="H100", job_hours=8, allow_interruptible=True)
    picks = out["cheapest_per_stock_check"]
    ids = [p["stock_check_request_id"] for p in picks]
    assert len(ids) == len(set(ids)) and all(ids)
    counts = out["distinct_stock_check_counts"]
    if tool == "find_available_gpus":
        counts = counts["all"]
    assert len(picks) == (counts["distinct_stock_checks"] or 0)
    assert out["cheapest_per_stock_check_rows_without_request_id"] == counts["rows_without_request_id"]
    prices = [p["hourly_usd"] for p in picks]
    assert prices == sorted(prices)


# ------------------------------------------------------------ term filter

def test_supported_terms():
    assert SC.TERMS == ("on_demand", "reserved", "1_month", "3_month", "6_month", "12_month", "24_month")


@pytest.mark.parametrize("term", SC.TERMS)
def test_every_supported_term_on_dec16_snapshot(term):
    snap = _snap()
    now = _at(5, 21, 8)
    c = deals.compare_gpu_prices(snap, "H100", limit=25, on_demand_only=True, now=now, term=term)
    f = deals.find_available_gpus(snap, "H100", limit=25, now=now, term=term)
    e = estimate_job_cost(snap, gpu="H100", job_hours=8, now=now, term=term)
    for out in (c, f, e):
        assert out["term"] == term and out["term_filter_applied"] is True
    if term == "on_demand":
        assert all(r["tier_class"] == "on-demand" for r in c["results"])
        assert c["term_overrides_default_tier_filter"] is False
    elif term in ("1_month", "3_month"):
        # No 1- or 3-month H100 rate on Dec 16: disclosed empty, nothing substituted.
        for out in (c, e):
            assert out["count"] == 0 and out["results"] == [] and out["excluded_by_term"] > 0
            assert "No other term is substituted" in (out.get("term_filter_note") or "") + (out.get("summary") or "")
    else:
        assert c["results"], term
        assert all(r["tier_class"] == "reserved" for r in c["results"])
        assert all(r["tier_class"] == "reserved" for r in e["results"])
        assert c["term_overrides_default_tier_filter"] is True
        if term != "reserved":
            months = int(term.split("_")[0])
            assert all(SC.term_months(r["tier"]) == months for r in c["results"])
            assert all(SC.term_months(r["tier"]) == months for r in e["results"])
            listed = f["available"] + f["sold_out"] + f["unknown"]
            assert listed and all(SC.term_months(r["tier"]) == months for r in listed)


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("bad", ["weekly", "on-demand", "24mo", "", "ON_DEMAND", 24, True])
def test_invalid_term_is_invalid_argument(tool, bad):
    out = _call(tool, "full", term=bad, **_args(tool))
    assert out["ok"] is False and out["error"]["code"] == "invalid_argument", out
    assert "term" in out["error"]["message"]


def test_invalid_term_core_errors():
    with pytest.raises(deals.DealError) as e:
        deals.compare_gpu_prices(_feed(), "H100", term="yearly")
    assert e.value.code == "invalid_argument"
    with pytest.raises(deals.DealError):
        deals.find_available_gpus(_feed(), "H100", term="yearly")
    with pytest.raises(JobCostError) as e2:
        estimate_job_cost(_feed(), gpu="H100", job_hours=8, term="yearly")
    assert e2.value.code == "invalid_argument"


def test_term_omitted_keeps_defaults_and_existing_fields():
    for fn in (deals.compare_gpu_prices, deals.find_available_gpus, estimate_job_cost):
        assert inspect.signature(fn).parameters["term"].default is None
    S = _srv()
    for tool in TOOLS:
        assert inspect.signature(getattr(S, tool)).parameters["term"].default is None
    feed = _feed()
    c = deals.compare_gpu_prices(feed, "H100", limit=25, on_demand_only=True)
    assert c["term"] is None and c["term_filter_applied"] is False and c["excluded_by_term"] == 0
    assert all(r["tier_class"] != "reserved" for r in c["results"])
    f = deals.find_available_gpus(feed, "H100", limit=25)
    assert f["term"] is None and f["excluded_by_term"] == 0
    assert all(r.get("tier_class") != "reserved" for b in ("available", "sold_out") for r in f[b])


def test_on_demand_only_false_with_term_on_demand_still_excludes_other_tiers():
    snap = _snap()
    c = deals.compare_gpu_prices(snap, "H100", limit=25, on_demand_only=False, include_reserved=True,
                                 now=_at(5, 21, 8), term="on_demand")
    assert c["results"] and all(r["tier_class"] == "on-demand" for r in c["results"])
    base = deals.compare_gpu_prices(snap, "H100", limit=25, on_demand_only=False, include_reserved=True, now=_at(5, 21, 8))
    assert any(r["tier_class"] != "on-demand" for r in base["results"])
    assert c["excluded_by_term"] > 0


def test_reserved_term_with_include_reserved_false_and_on_demand_default():
    snap = _snap()
    c = deals.compare_gpu_prices(snap, "H100", limit=25, on_demand_only=True, include_reserved=False,
                                 now=_at(5, 21, 8), term="24_month")
    assert [(r["advertiser"], r["tier"]) for r in c["results"]] == [("Civo", "24-month commitment")]
    assert c["term_overrides_default_tier_filter"] is True


def test_month_term_with_no_match_is_disclosed_empty_not_substituted():
    feed = _feed()
    for out in (deals.compare_gpu_prices(feed, "L40S", limit=25, term="24_month"),
                estimate_job_cost(feed, gpu="L40S", job_hours=8, term="24_month")):
        assert out["count"] == 0 and out["results"] == []
        assert out["term"] == "24_month" and out["excluded_by_term"] > 0
        assert "No other term is substituted" in (out.get("term_filter_note") or "") + (out.get("summary") or "")
    one = deals.compare_gpu_prices(feed, "L40S", limit=25, term="1_month")
    assert one["results"] and all(SC.term_months(r["tier"]) == 1 for r in one["results"])


def test_month_term_counts_reserved_rows_with_unknown_length_separately():
    snap = _snap()
    f = deals.find_available_gpus(snap, "H100", limit=25, now=_at(5, 21, 8), term="24_month")
    assert f["excluded_term_length_unknown"] >= 1  # Hyperstack 'Reservation (starting from)' states no length
    r = deals.find_available_gpus(snap, "H100", limit=25, now=_at(5, 21, 8), term="reserved")
    assert r["excluded_term_length_unknown"] == 0


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("term", [None] + list(SC.TERMS))
@pytest.mark.parametrize("mode", ["brief", "full"])
def test_schema_valid_for_every_term(tool, term, mode):
    kw = _args(tool)
    if term is not None:
        kw["term"] = term
    out = _call(tool, mode, **kw)
    assert out.get("ok") is True, out
    assert _schema_errors(tool, out) == []
    assert out["term"] == term


# ------------------------------------------------------------ one-second expiry boundary

def test_expiry_boundary_one_second(snap_server):
    snap = _snap()
    assert snap["feed_updated_at"] == "2026-12-16T04:31:18Z"
    before = deals.find_available_gpus(snap, "H100", limit=25, on_demand_only=True, now=_at(5, 21, 8))
    after = deals.find_available_gpus(snap, "H100", limit=25, on_demand_only=True, now=_at(5, 21, 9))
    assert before["available_total"] == 1
    assert [(r["vendor"], r["hourly_usd"]) for r in before["available"]] == [("Civo", 2.99)]
    assert after["available_total"] == 0
    assert before["distinct_stock_check_counts"]["available"]["distinct_stock_checks"] == 1
    assert after["distinct_stock_check_counts"]["available"]["row_count"] == 0
    for out in (before, after):
        assert (out.get("provider_outages") or []) == [] and (out.get("provider_partial_outages") or []) == []
    est_before = estimate_job_cost(snap, gpu="H100", job_hours=8, now=_at(5, 21, 8))
    est_after = estimate_job_cost(snap, gpu="H100", job_hours=8, now=_at(5, 21, 9))
    top = est_before["results"][0]
    assert (top["vendor"], top["hourly_usd_per_gpu"], top["compute_subtotal_usd"], top["in_stock"]) == ("Civo", 2.99, 23.92, True)
    civo_after = [r for r in est_after["results"] if r["vendor"] == "Civo"]
    assert civo_after, "the expired price stays visible"
    assert civo_after[0]["compute_subtotal_usd"] == 23.92 and civo_after[0]["in_stock"] is None
    assert civo_after[0]["stock_read_state"] == "read_expired"
    assert est_after["results"][0]["vendor"] != "Civo"
    for out in (est_before, est_after):
        assert (out.get("provider_outages") or []) == [] and (out.get("provider_partial_outages") or []) == []


def test_expiry_boundary_moves_outcome_from_ok_to_stale(snap_server):
    snap = _snap()
    b = deals.find_available_gpus(snap, "H100", limit=25, on_demand_only=False, now=_at(5, 21, 8))
    a = deals.find_available_gpus(snap, "H100", limit=25, on_demand_only=False, now=_at(5, 21, 9))
    cb = [r for r in b["available"] if r["vendor"] == "Civo"]
    ca = [r for r in a["unknown"] if r["vendor"] == "Civo" and r.get("stock_check_request_id") == CIVO_CHECK]
    assert cb and all(r["stock_check_outcome"] == "ok" for r in cb)
    assert ca and all(r["stock_check_outcome"] == "stale" for r in ca)
    assert b["distinct_stock_check_counts"]["available"]["distinct_stock_checks_by_outcome"]["ok"] == 1
    assert a["distinct_stock_check_counts"]["unknown"]["distinct_stock_checks_by_outcome"]["stale"] >= 1


# ------------------------------------------------------------ defaults unchanged

def test_defaults_unchanged_except_additive_fields(tmp_path):
    """Existing keys keep their values: compare against the same call without the new argument."""
    feed = _feed()
    new_keys = set(SC_KEYS)
    for gpu in GPUS:
        a = deals.compare_gpu_prices(copy.deepcopy(feed), gpu, limit=25, on_demand_only=True)
        b = deals.compare_gpu_prices(copy.deepcopy(feed), gpu, limit=25, on_demand_only=True, term=None)
        assert a == b
        assert new_keys <= set(a)


SC_KEYS = ("distinct_stock_check_counts", "distinct_stock_check_counts_rule", "cheapest_per_stock_check",
           "cheapest_per_stock_check_rows_without_request_id", "term", "term_filter_applied", "excluded_by_term",
           "excluded_term_length_unknown", "term_overrides_default_tier_filter", "supported_terms", "term_filter_note")
