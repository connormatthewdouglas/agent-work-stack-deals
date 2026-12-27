"""Replacement vs same-node reprice labels, listing counts beside medians, departed-node hold duration and
one-snapshot cheapest-node share on get_price_changes (outside feedback, additive, read time only)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from core import deals
from core import change_labels as cl

ROOT = Path(__file__).resolve().parents[1]
NEW_KEYS = ("move_class", "move_label", "price_move", "price_move_false_reason", "change_headline",
            "listing_count_before", "listing_count_after", "listing_count_before_null_reason",
            "listing_count_after_null_reason", "cheapest_node_runs", "cheapest_node_one_snapshot_runs",
            "cheapest_node_one_snapshot_share")
HOLD_KEYS = ("departed_node_held_snapshots", "departed_node_held_snapshots_min", "departed_node_held_days",
             "departed_node_held_since", "departed_node_held_null_reason")


def _published():
    latest = json.loads((ROOT / "api/v1/gpu-price-changes.json").read_text(encoding="utf-8"))
    history = json.loads((ROOT / "api/v1/gpu-prices/history.json").read_text(encoding="utf-8"))
    return latest, history


# ---- labels (replacement vs same-node) ----

def test_different_node_is_labeled_replacement_and_not_a_price_move():
    f = cl.move_fields({"same_node": False, "direction": "up", "gpu": "H200", "vendor": "V",
                        "from_hourly_usd": 3.2, "to_hourly_usd": 3.4, "change_pct": 6.2})
    assert f["move_class"] == "replacement"
    assert f["move_label"] == "replacement (different node)"
    assert f["change_headline"].startswith("replacement (different node)")
    assert "not a same-node reprice" in f["change_headline"]
    assert f["price_move"] is False and f["price_move_false_reason"] == "different_node"


def test_same_node_reprice_is_the_only_unqualified_price_move():
    f = cl.move_fields({"same_node": True, "direction": "up", "gpu": "H200", "vendor": "V",
                        "from_hourly_usd": 3.2, "to_hourly_usd": 3.4, "change_pct": 6.2})
    assert f["move_class"] == "same_node_reprice" and f["price_move"] is True
    assert f["price_move_false_reason"] is None
    assert f["change_headline"].startswith("same-node reprice:")
    assert "replacement" not in f["change_headline"]


def test_unknown_node_identity_is_never_called_a_price_move_or_a_replacement():
    for sn in (None, "missing"):
        row = {"direction": "down", "gpu": "A", "vendor": "V", "from_hourly_usd": 2, "to_hourly_usd": 1}
        if sn is None:
            row["same_node"] = None
        f = cl.move_fields(row)
        assert f["move_class"] == "node_unknown" and f["price_move"] is False
        assert f["price_move_false_reason"] == "node_identity_unknown"
        assert "replacement" not in f["change_headline"]
        assert "not classified as a same-node price move" in f["change_headline"]


def test_marketplace_composition_median_on_same_node_is_not_a_price_move():
    f = cl.move_fields({"same_node": True, "direction": "down", "composition_flag": "mixed", "gpu": "A", "vendor": "V",
                        "from_hourly_usd": 2, "to_hourly_usd": 1})
    assert f["price_move"] is False and f["price_move_false_reason"] == "marketplace_median_mixed"


def test_non_price_directions_are_not_price_moves():
    for d in ("new", "removed", "resize", "rekey", "same"):
        f = cl.move_fields({"same_node": True, "direction": d, "gpu": "A", "vendor": "V"})
        assert f["price_move"] is False and f["price_move_false_reason"] == f"not_a_price_change:{d}"


# ---- listing counts beside medians ----

def test_listing_counts_copied_from_recorded_offer_counts():
    f = cl.listing_fields({"aggregate": True, "offer_count_before": 36, "offer_count_after": 27})
    assert f == {"listing_count_before": 36, "listing_count_before_null_reason": None,
                 "listing_count_after": 27, "listing_count_after_null_reason": None}
    h = cl.move_fields({"aggregate": True, "same_node": None, "direction": "down", "gpu": "A", "vendor": "V",
                        "from_hourly_usd": 2, "to_hourly_usd": 1, "offer_count_before": 36, "offer_count_after": 27})
    assert h["change_headline"].endswith("; listings 36 -> 27")


def test_missing_listing_counts_are_null_with_reason():
    f = cl.listing_fields({"aggregate": False, "offer_count_before": None, "offer_count_after": None})
    assert f["listing_count_before"] is None and f["listing_count_before_null_reason"] == "listing_count_not_recorded"
    assert f["listing_count_after"] is None and f["listing_count_after_null_reason"] == "listing_count_not_recorded"
    g = cl.listing_fields({})
    assert g["listing_count_after"] is None and g["listing_count_after_null_reason"] == "listing_count_not_recorded"


# ---- departed node hold ----

DAYS = [f"2026-12-{d:02d}" for d in (10, 11, 12, 13, 14, 15)]


def _series(points):
    return {"key": "K", "points": points}


def _pt(day, price, node, status="ranked", span_end=None):
    return {"date": day, "span_end": span_end or day, "hourly_usd": price, "status": status, "node_id": node}


def _row(**kw):
    r = {"key": "K", "date": "2026-12-15", "departed_node_id": "N1", "departed_node_last_hourly_usd": 1.0,
         "departed_node_last_hourly_usd_null_reason": None}
    r.update(kw)
    return r


def test_hold_counts_consecutive_snapshots_of_departed_node_at_departed_price():
    s = _series([_pt("2026-12-10", 1.0, "N0"), _pt("2026-12-11", 1.0, "N1"), _pt("2026-12-12", 1.0, "N1"),
                 _pt("2026-12-13", 1.0, "N1"), _pt("2026-12-14", 1.0, "N1"), _pt("2026-12-15", 1.2, "N2")])
    f = cl.hold_fields(_row(), s, DAYS, "2026-12-14", True)
    assert f["departed_node_held_snapshots"] == 4 and f["departed_node_held_snapshots_min"] == 4
    assert f["departed_node_held_since"] == "2026-12-11" and f["departed_node_held_days"] == 3
    assert f["departed_node_held_null_reason"] is None


def test_hold_stops_at_price_change_removal_or_other_node():
    s = _series([_pt("2026-12-11", 0.9, "N1"), _pt("2026-12-12", 1.0, "N1"), _pt("2026-12-13", 1.0, "N1", "removed"),
                 _pt("2026-12-14", 1.0, "N1"), _pt("2026-12-15", 1.2, "N2")])
    f = cl.hold_fields(_row(), s, DAYS, "2026-12-14", True)
    assert f["departed_node_held_snapshots"] == 1 and f["departed_node_held_days"] == 0
    s2 = _series([_pt("2026-12-13", 1.0, "NX"), _pt("2026-12-14", 1.0, "N1"), _pt("2026-12-15", 1.2, "N2")])
    assert cl.hold_fields(_row(), s2, DAYS, "2026-12-14", True)["departed_node_held_snapshots"] == 1
    s3 = _series([_pt("2026-12-13", 0.8, "N1"), _pt("2026-12-14", 1.0, "N1"), _pt("2026-12-15", 1.2, "N2")])
    assert cl.hold_fields(_row(), s3, DAYS, "2026-12-14", True)["departed_node_held_snapshots"] == 1


def test_hold_is_null_with_lower_bound_when_earlier_snapshot_node_is_not_recorded():
    # 2026-12-12..13 sit inside a span that starts 2026-12-12: node on 2026-12-13 is not recorded
    s = _series([_pt("2026-12-12", 1.0, "N1", span_end="2026-12-13"), _pt("2026-12-14", 1.0, "N1"),
                 _pt("2026-12-15", 1.2, "N2")])
    f = cl.hold_fields(_row(), s, DAYS, "2026-12-14", True)
    assert f["departed_node_held_snapshots"] is None
    assert f["departed_node_held_snapshots_min"] == 1  # 2026-12-13 is inside a span: not counted
    assert f["departed_node_held_null_reason"] == "node_id_recorded_only_at_history_change_points"


def test_hold_null_reasons_when_facts_missing():
    s = _series([_pt("2026-12-14", 1.0, "OTHER"), _pt("2026-12-15", 1.2, "N2")])
    assert cl.hold_fields(_row(), s, DAYS, "2026-12-14", True)["departed_node_held_null_reason"] == \
        "departed_node_not_confirmed_on_old_snapshot_history_point"
    assert cl.hold_fields(_row(), None, DAYS, "2026-12-14", True)["departed_node_held_null_reason"] == "series_not_in_history"
    assert cl.hold_fields(_row(), s, [], None, False)["departed_node_held_null_reason"] == "history_not_available"
    same = cl.hold_fields(_row(departed_node_id=None, departed_node_last_hourly_usd=None,
                               departed_node_last_hourly_usd_null_reason="same_node_no_departure"), s, DAYS,
                          "2026-12-14", True)
    assert same["departed_node_held_snapshots"] is None
    assert same["departed_node_held_null_reason"] == "same_node_no_departure"
    assert cl.hold_fields({"key": "K"}, s, DAYS, "2026-12-14", True) == {}


# ---- one-snapshot cheapest node ----

def test_one_snapshot_share_counts_runs_of_one_snapshot():
    s = _series([_pt("2026-12-10", 1.0, "A"), _pt("2026-12-11", 1.1, "B"), _pt("2026-12-12", 1.1, "B"),
                 _pt("2026-12-13", 1.0, "C", "removed"), _pt("2026-12-14", 1.0, "D")])
    f = cl.one_snapshot_fields(s, True)
    assert f["cheapest_node_runs"] == 3 and f["cheapest_node_one_snapshot_runs"] == 2
    assert f["cheapest_node_one_snapshot_share"] == round(2 / 3, 4)


def test_one_snapshot_share_null_when_node_history_missing():
    s = _series([{"date": "2026-12-10", "span_end": "2026-12-10", "hourly_usd": 1, "status": "ranked", "node_id": None,
                  "node_id_null_reason": "node_id_not_recorded_in_snapshot"}])
    f = cl.one_snapshot_fields(s, True)
    assert f["cheapest_node_one_snapshot_share"] is None
    assert f["cheapest_node_one_snapshot_null_reason"] == "node_id_not_recorded_on_some_snapshots"
    g = cl.one_snapshot_fields(_series([{"date": "2026-12-10", "status": "ranked", "node_id": None,
                                         "node_id_null_reason": "before_node_id_series_start"}]), True)
    assert g["cheapest_node_one_snapshot_null_reason"] == "node_id_history_not_recorded"
    assert cl.one_snapshot_fields(None, False)["cheapest_node_one_snapshot_null_reason"] == "history_not_available"


# ---- get_price_changes rows ----

def _assert_rows(rows, label):
    assert rows, label
    for r in rows:
        for k in NEW_KEYS:
            assert k in r, (label, k, r.get("event_id"))
        if "departed_node_id" in r:
            for k in HOLD_KEYS:
                assert k in r, (label, k)
            if r["departed_node_held_snapshots"] is None:
                assert r["departed_node_held_null_reason"], (label, r)
        sn = r.get("same_node")
        if sn is False:
            assert r["move_class"] == "replacement" and "replacement (different node)" in r["change_headline"]
            assert r["price_move"] is False
        elif sn is True:
            assert r["move_class"] == "same_node_reprice"
        else:
            assert r["move_class"] == "node_unknown" and r["price_move"] is False
        if r["price_move"] is True:
            assert sn is True and r["direction"] in ("up", "down")
        for side in ("before", "after"):
            v = r.get(f"offer_count_{side}")
            if isinstance(v, int) and not isinstance(v, bool):
                assert r[f"listing_count_{side}"] == v
            else:
                assert r[f"listing_count_{side}"] is None and r[f"listing_count_{side}_null_reason"]


def test_latest_day_since_window_and_cursor_rows_carry_labels():
    latest, history = _published()
    if latest.get("changes"):
        _assert_rows(deals.price_changes(latest, None, limit=200, tier_history=history)["changes"], "latest")
    _assert_rows(deals.price_changes(None, history, since=history["first_snapshot"], limit=200)["changes"], "since")
    from core.ids import encode_cursor
    _assert_rows(deals.price_changes(None, history, cursor=encode_cursor(0, None), limit=200)["changes"], "cursor")


def test_latest_day_without_history_keeps_labels_and_nulls_history_fields():
    latest, _ = _published()
    if not latest.get("changes"):
        return
    rows = deals.price_changes(latest, None, limit=200)["changes"]
    for r in rows:
        assert r["move_class"] in ("replacement", "same_node_reprice", "node_unknown")
        if r.get("departed_node_id"):
            assert r["departed_node_held_snapshots"] is None
            assert r["departed_node_held_null_reason"] == "history_not_available"


def test_published_files_are_not_modified_by_read_time_fields():
    latest, history = _published()
    before = (json.dumps(latest, sort_keys=True), json.dumps(history, sort_keys=True))
    deals.price_changes(latest, None, limit=200, tier_history=history)
    deals.price_changes(None, history, since=history["first_snapshot"], limit=200)
    assert (json.dumps(latest, sort_keys=True), json.dumps(history, sort_keys=True)) == before
    for doc in (latest, history):
        for c in doc["changes"]:
            assert not any(k in c for k in NEW_KEYS)


def _call(args):
    from mcp_server import server
    res = asyncio.run(server.mcp.call_tool("get_price_changes", args))
    if isinstance(res, tuple):
        res = res[0]
    if isinstance(res, list):
        return json.loads(res[0].text)
    return res


def test_mcp_tool_full_and_brief_modes_and_brief_cap():
    full = _call({"limit": 200, "mode": "full"})
    body = full.get("data", full)
    if body.get("changes"):
        _assert_rows(body["changes"], "mcp full latest")
    since = _call({"since": "2026-12-01", "limit": 200, "mode": "full"})
    _assert_rows(since.get("data", since)["changes"], "mcp full since")
    brief = _call({"limit": 8, "mode": "brief"})
    bbody = brief.get("data", brief)
    assert brief.get("ok", True) is not False and full.get("ok", True) is not False
    for r in bbody.get("changes") or []:
        for k in NEW_KEYS + HOLD_KEYS:
            assert k not in r, ("brief row gained", k)
    assert len(json.dumps(brief, separators=(",", ":"), ensure_ascii=False).encode()) < 20000
