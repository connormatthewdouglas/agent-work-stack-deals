"""Departed price last-seen time on get_price_changes rows (outside feedback, additive).

Each MCP change row that carries departed_node_last_hourly_usd also carries departed_node_last_seen_at: the recorded
observation stamp of the old snapshot row whose price was frozen (old_checked_at, MCP from_checked_at), copied exactly.
Null with departed_node_last_seen_at_null_reason when there is no departed price or no recorded stamp; never invented.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from core import deals
from core import deals as _d  # _departed_last_seen looked up per test so a revert fails assertions

ROOT = Path(__file__).resolve().parents[1]
SEEN = ("departed_node_last_seen_at", "departed_node_last_seen_at_null_reason")


def _ev(**kw):
    base = {"departed_node_id": "node-a", "departed_node_last_hourly_usd": 0.75,
            "departed_node_last_hourly_usd_null_reason": None,
            "old_checked_at": "2026-12-15T10:00:00Z", "new_checked_at": "2026-12-16T10:00:00Z"}
    base.update(kw)
    return base


def test_departed_price_is_paired_with_its_recorded_old_side_stamp():
    f = _d._departed_last_seen(_ev())
    assert f == {"departed_node_last_seen_at": "2026-12-15T10:00:00Z", "departed_node_last_seen_at_null_reason": None}
    # never the new side's stamp
    assert f["departed_node_last_seen_at"] != "2026-12-16T10:00:00Z"


def test_missing_departed_stamp_is_null_with_reason_never_fabricated():
    for ev in (_ev(old_checked_at=None), _ev(old_checked_at="")):
        f = _d._departed_last_seen(ev)
        assert f["departed_node_last_seen_at"] is None
        assert f["departed_node_last_seen_at_null_reason"] == "departed_node_last_seen_not_recorded"
    ev = _ev()
    del ev["old_checked_at"]
    assert _d._departed_last_seen(ev)["departed_node_last_seen_at"] is None


def test_no_departure_keeps_null_with_the_departure_reason():
    for reason in ("same_node_no_departure", "old_node_id_not_recorded", "node_change_unknown", "no_old_side"):
        f = _d._departed_last_seen(_ev(departed_node_id=None, departed_node_last_hourly_usd=None,
                                    departed_node_last_hourly_usd_null_reason=reason))
        assert f == {"departed_node_last_seen_at": None, "departed_node_last_seen_at_null_reason": reason}


def test_event_without_departed_fields_gets_none_added():
    assert _d._departed_last_seen({"old_checked_at": "2026-12-15T10:00:00Z"}) == {}
    row = deals._delta_row({"old_checked_at": "2026-12-15T10:00:00Z"})
    assert not any(k in row for k in SEEN)


def _fixture():
    from tests.departed_node_fixture import build_departed_docs
    return build_departed_docs()


def _check_rows(rows, label, need_departure=True):
    assert rows, label
    dep = [r for r in rows if r.get("departed_node_last_hourly_usd") is not None]
    if need_departure:
        assert dep, f"{label}: expected a departure"
    for r in rows:
        assert all(k in r for k in SEEN), (label, r.get("event_id"))
        assert "from_checked_at" in r and "to_checked_at" in r, (label, r.get("event_id"))
        if r.get("departed_node_last_hourly_usd") is not None:
            assert r["departed_node_last_seen_at"] == r["from_checked_at"], (label, r)
            assert r["departed_node_last_seen_at"] is not None
            assert r["departed_node_last_seen_at_null_reason"] is None
        else:
            assert r["departed_node_last_seen_at"] is None
            assert r["departed_node_last_seen_at_null_reason"]
    return dep


def test_fixture_mcp_rows_latest_and_history_pair_departed_price_with_last_seen():
    feed, history = _fixture()
    latest = deals.price_changes(feed, history)
    _check_rows(latest["changes"], "fixture latest")
    hist = deals.price_changes(None, history, since=history["first_snapshot"], limit=200)
    _check_rows(hist["changes"], "fixture history")


def test_published_mcp_rows_pair_departed_price_with_last_seen():
    latest = json.loads((ROOT / "api/v1/gpu-price-changes.json").read_text(encoding="utf-8"))
    history = json.loads((ROOT / "api/v1/gpu-prices/history.json").read_text(encoding="utf-8"))
    if latest["changes"]:
        # Whether the latest window holds a departure depends on live data (Dec 29: 67 changes, none departed).
        # Every pairing assertion still runs on the latest rows; the must-contain-a-departure rule runs below on a
        # synthetic latest window that does contain a departure.
        _check_rows(deals.price_changes(latest, None)["changes"], "published latest", need_departure=False)
    synthetic_latest, _ = _fixture()
    _check_rows(deals.price_changes(synthetic_latest, None)["changes"], "synthetic latest")
    rows = deals.price_changes(None, history, since=history["first_snapshot"], limit=200)["changes"]
    _check_rows(rows, "published history")
    # cursor path (oldest first, lossless catch-up) returns the same paired rows
    from core.ids import encode_cursor
    cur = deals.price_changes(None, history, cursor=encode_cursor(0, None), limit=200)
    _check_rows(cur["changes"], "published cursor", need_departure=False)


def _call(args):
    from mcp_server import server
    res = asyncio.run(server.mcp.call_tool("get_price_changes", args))
    if isinstance(res, tuple):
        res = res[0]
    if isinstance(res, list):
        return json.loads(res[0].text)
    return res


def test_mcp_tool_full_and_brief_modes():
    full = _call({"since": "2026-12-01", "limit": 200, "mode": "full"})
    body = full.get("data", full)
    rows = body["changes"]
    _check_rows(rows, "mcp full")
    brief = _call({"since": "2026-12-01", "limit": 200, "mode": "brief"})
    bbody = brief.get("data", brief)
    assert bbody.get("changes") is not None
    # brief keeps its allowlisted row keys; the additive fields never change brief rows or break the contract
    for r in bbody["changes"]:
        for k in SEEN:
            assert k not in r or r[k] is None or isinstance(r[k], str)
    assert brief.get("ok", True) is not False and full.get("ok", True) is not False
