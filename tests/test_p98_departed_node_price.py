"""P98 (vina, Colony 9ad832ac, Brain #1799): freeze the departed node's last price on the change event.

When the old-side node leaves the row (same_node false, or the row is removed), the event carries that node's own
last price, copied from the old snapshot row. Null with a reason otherwise; never 0 and never another node's price.
The same fields appear on the daily change feed, history.json changes[] and get_price_changes rows.
"""
from __future__ import annotations

import json
from pathlib import Path

from core import deals
from core.node_identity import departed_node_fields

ROOT = Path(__file__).resolve().parents[1]
KEYS = ("departed_node_id", "departed_node_last_hourly_usd", "departed_node_last_hourly_usd_null_reason")


def _row(node, price):
    r = {"hourly_usd": price}
    if node is not None:
        r["node_id"] = node
    return r


def test_node_swap_freezes_the_old_nodes_own_last_price():
    f = departed_node_fields(_row("node-a", 0.75), _row("node-b", 0.68))
    assert f == {"departed_node_id": "node-a", "departed_node_last_hourly_usd": 0.75,
                 "departed_node_last_hourly_usd_null_reason": None}


def test_removed_row_freezes_the_old_nodes_price():
    f = departed_node_fields(_row("node-a", 0.42), None)
    assert f["departed_node_id"] == "node-a" and f["departed_node_last_hourly_usd"] == 0.42


def test_null_with_reason_never_zero():
    cases = [
        (departed_node_fields(_row("node-a", 0.75), _row("node-a", 0.70)), "same_node_no_departure"),
        (departed_node_fields(_row(None, 0.75), _row("node-b", 0.70)), "old_node_id_not_recorded"),
        (departed_node_fields(_row("node-a", 0.75), _row(None, 0.70)), "node_change_unknown"),
        (departed_node_fields(None, _row("node-b", 0.70)), "no_old_side"),
        (departed_node_fields(_row("node-a", None), _row("node-b", 0.70)), "departed_node_price_not_recorded"),
    ]
    for f, reason in cases:
        assert f["departed_node_last_hourly_usd"] is None  # null, not 0
        assert f["departed_node_last_hourly_usd_null_reason"] == reason
        if reason == "departed_node_price_not_recorded":
            assert f["departed_node_id"] == "node-a"  # the node is known; only its price is missing
        else:
            assert f["departed_node_id"] is None


def test_published_history_and_change_feed_carry_the_fields_consistently():
    for rel in ("api/v1/gpu-prices/history.json", "api/v1/gpu-price-changes.json"):
        changes = json.loads((ROOT / rel).read_text(encoding="utf-8"))["changes"]
        assert changes
        for c in changes:
            assert all(k in c for k in KEYS), (rel, c.get("key"))
            price, reason = c["departed_node_last_hourly_usd"], c["departed_node_last_hourly_usd_null_reason"]
            assert (price is None) != (reason is None)
            if price is not None:
                assert c["departed_node_id"] == c["old_node_id"]
                old_price = c["from_hourly_usd"] if "from_hourly_usd" in c else c["old_hourly_usd"]
                assert price == old_price  # the old side's own price, frozen
                assert c["same_node"] is False or c.get("change") == "removed"
            else:
                assert c["departed_node_id"] is None


def test_published_lium_node_swaps_all_have_a_frozen_price():
    changes = json.loads((ROOT / "api/v1/gpu-prices/history.json").read_text(encoding="utf-8"))["changes"]
    swaps = [c for c in changes if c.get("vendor") == "Lium" and c.get("same_node") is False]
    assert swaps
    assert all(c["departed_node_last_hourly_usd"] is not None for c in swaps)


def test_mcp_rows_carry_the_same_fields_for_latest_and_history():
    latest = json.loads((ROOT / "api/v1/gpu-price-changes.json").read_text(encoding="utf-8"))
    history = json.loads((ROOT / "api/v1/gpu-prices/history.json").read_text(encoding="utf-8"))
    a = deals.price_changes(latest, history)
    b = deals.price_changes(latest, history, since=history["first_snapshot"], limit=200)
    for out in (a, b):
        rows = out.get("changes") or out.get("results") or []
        assert rows
        for r in rows:
            assert all(k in r for k in KEYS)
    by_key = {c["key"]: c for c in latest["changes"]}
    for r in a.get("changes") or a.get("results") or []:
        if r["key"] in by_key:
            assert r["departed_node_last_hourly_usd"] == by_key[r["key"]]["departed_node_last_hourly_usd"]
