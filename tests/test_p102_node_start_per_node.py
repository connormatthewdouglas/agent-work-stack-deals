"""P102 (vina, Colony 82d45513 comment b8226219, Brain #1855; extends P94): node_id_start per node across all series,
and a missing old-side id is collector_gap when the node on the new side was labeled in an earlier snapshot.

node_id_start (per series) is unchanged. New: series[].node_id_start_per_node and basis new_side_node_labeled_before_event.
"""
from __future__ import annotations

import json
from pathlib import Path

from core import gpu_history as H
from core import node_series as NS

ROOT = Path(__file__).resolve().parents[1]
BASIS = "new_side_node_labeled_before_event"


def _row(gpu="H100", price=1.0, node=None, vendor="Lium", tier="Marketplace secure node", n=1):
    r = {"key": f"{vendor}|{gpu}|{tier}|80|{n}", "vendor": vendor, "gpu": gpu, "tier": tier, "vram_gb": 80,
         "gpu_count": n, "billing_unit": "hourly", "price_usd": price, "hourly_usd": price, "status": "ranked",
         "verified_at": "2026-12-01T00:00:00Z", "source_url": "https://example.com/p"}
    if node:
        r["node_id"] = node
    return r


def _snap(day, *rows):
    return {"schema": "x", "date": day, "rows": list(rows)}


def _series(h, n):
    return next(s for s in h["series"] if s["gpu_count"] == n)


def test_start_per_node_is_computed_across_all_series_and_series_start_is_unchanged():
    # node X is first labeled on series n=4 (Dec 2), then drops out and returns on series n=1 (Dec 4)
    snaps = [_snap("2026-12-01", _row(n=4, price=2.0), _row(n=1, price=1.0)),
             _snap("2026-12-02", _row(n=4, price=2.0, node="X"), _row(n=1, price=1.0)),
             _snap("2026-12-03", _row(n=4, price=2.0, node="Y"), _row(n=1, price=1.0)),
             _snap("2026-12-04", _row(n=4, price=2.0, node="Y"), _row(n=1, price=1.2, node="X"))]
    h = H.build_history(snaps)
    s1, s4 = _series(h, 1), _series(h, 4)
    assert s1["node_id_start"]["date"] == "2026-12-04" and s1["node_id_start"]["node_id"] == "X"  # per series: unchanged
    (x,) = s1["node_id_start_per_node"]
    assert x["node_id"] == "X" and x["start_date"] == "2026-12-02"
    assert x["start_series_key"] == s4["key"] and x["start_snapshot_id"] == h["snapshot_ids"][1]
    assert x["series_first_date"] == "2026-12-04" and x["first_labeled_in_other_series"] is True
    assert s1["node_id_start_per_node_null_reason"] is None
    nodes = {p["node_id"]: p for p in s4["node_id_start_per_node"]}
    assert list(nodes) == ["X", "Y"]
    assert nodes["X"]["first_labeled_in_other_series"] is False and nodes["Y"]["start_date"] == "2026-12-03"


def test_series_without_any_id_is_an_empty_list_with_a_reason():
    h = H.build_history([_snap("2026-12-01", _row(n=1)), _snap("2026-12-02", _row(n=1, price=1.1))])
    s = _series(h, 1)
    assert s["node_id_start_per_node"] == []
    assert s["node_id_start_per_node_null_reason"] == "node_id_never_recorded_for_series"
    assert s["node_id_start"] is None


def test_each_node_is_listed_once_with_the_earliest_start_even_on_a_date_tie():
    snaps = [_snap("2026-12-01", _row(n=1, node="X"), _row(n=4, node="X"))]
    h = H.build_history(snaps + [_snap("2026-12-02", _row(n=1, node="X", price=2.0), _row(n=4, node="X"))])
    a, b = _series(h, 1)["node_id_start_per_node"][0], _series(h, 4)["node_id_start_per_node"][0]
    assert a["start_series_key"] == b["start_series_key"] == _series(h, 1)["key"]  # tie: lowest series key, deterministic
    assert a["first_labeled_in_other_series"] is False and b["first_labeled_in_other_series"] is False


def _profiles():
    return NS.provider_profiles([
        _snap("2026-12-01", _row(price=1.0)),                       # old snapshot: no ids on any Lium row
        _snap("2026-12-03", _row(n=4, node="X", price=2.0)),        # node X labeled on another series
        _snap("2026-12-05", _row(price=1.5, node="X"))])


def test_missing_old_side_id_is_collector_gap_when_the_new_side_node_was_labeled_earlier():
    p = _profiles()
    old, new = _row(price=1.0), _row(price=1.5, node="X")
    assert NS.classify_old_side(old, "2026-12-01", p) == (NS.STRUCTURAL, "before_provider_node_id_start")  # P94 alone
    assert NS.classify_old_side(old, "2026-12-01", p, new, "2026-12-05") == (NS.COLLECTOR_GAP, BASIS)
    f = NS.old_side_cause_fields(old, "2026-12-01", p, new, "2026-12-05")
    assert f == {"old_node_id_null_cause": "collector_gap", "old_node_id_null_cause_basis": BASIS}
    assert NS.BASES[BASIS] == NS.COLLECTOR_GAP and BASIS in NS.DEFINITIONS["bases"]


def test_stays_structural_when_the_node_is_not_known_or_not_labeled_before_the_event():
    p = _profiles()
    old = _row(price=1.0)
    keep = (NS.STRUCTURAL, "before_provider_node_id_start")
    assert NS.classify_old_side(old, "2026-12-01", p, _row(price=1.5), "2026-12-05") == keep        # new side has no id
    assert NS.classify_old_side(old, "2026-12-01", p, _row(node="Z"), "2026-12-05") == keep         # Z never labeled before
    assert NS.classify_old_side(old, "2026-12-01", p, _row(node="X"), "2026-12-03") == keep         # X first labeled AT the event
    verda = _row(vendor="Verda", price=1.0)  # X is Lium's node: a provider that never recorded ids stays structural
    assert NS.classify_old_side(verda, "2026-12-01", p, _row(vendor="Verda", node="X"), "2026-12-05") == (NS.STRUCTURAL, "provider_never_recorded_node_id")
    assert NS.classify_old_side(old, "2026-12-01", p, None, None) == keep                            # no new side: unchanged P94


def test_aggregate_and_recorded_old_rows_are_unaffected():
    p = _profiles()
    agg = _row(price=1.0)
    agg["offer_count"] = 3
    assert NS.classify_old_side(agg, "2026-12-01", p, _row(node="X"), "2026-12-05") == (NS.STRUCTURAL, "aggregate_row_no_single_node")
    assert NS.classify_old_side(_row(node="Q"), "2026-12-01", p, _row(node="X"), "2026-12-05") == (None, None)


def test_published_history_carries_per_node_start_consistently_with_the_series_start():
    h = json.loads((ROOT / "api/v1/gpu-prices/history.json").read_text(encoding="utf-8"))
    first = {}
    for s in h["series"]:
        for p in s["node_id_start_per_node"]:
            cur = first.setdefault(p["node_id"], (p["start_date"], p["start_series_key"]))
            assert cur == (p["start_date"], p["start_series_key"])  # one start per node, the same in every series
            assert p["series_first_date"] >= p["start_date"]
            assert p["first_labeled_in_other_series"] == (p["start_date"] < p["series_first_date"])
        if s["node_id_start"]:
            assert s["node_id_start_per_node"][0]["node_id"] == s["node_id_start"]["node_id"]
            assert s["node_id_start_per_node"][0]["series_first_date"] == s["node_id_start"]["date"]
            assert s["node_id_start_per_node_null_reason"] is None
        else:
            assert s["node_id_start_per_node"] == [] and s["node_id_start_per_node_null_reason"] == s["node_id_start_null_reason"]
    assert any(p["first_labeled_in_other_series"] for s in h["series"] for p in s["node_id_start_per_node"])
