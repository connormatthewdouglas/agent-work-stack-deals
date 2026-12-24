"""P98 follow-up: a departed-node fixture built inside the tests, so the P98 field checks stay exact when the
latest daily change feed happens to have no changes (e.g. the first import after the UTC day rolls over and the new
snapshot equals the previous one).

The fixture starts from the newest committed daily snapshot and derives a next-day snapshot in memory: one Lium row
changes node and price (a node swap), one Lium row is removed (its node departs with it), and one non-Lium row changes
price on the same node (no departure). The feed's own change-feed and history builders then derive the events, so no
departed-node field is hand-written. Nothing is written to disk.
"""
from __future__ import annotations

import copy

FIXTURE_NODE_ID = "fixture-departed-node-swap"
FIXTURE_BASE_DAY = "2026-12-15"


def build_departed_docs() -> tuple[dict, dict]:
    """Return (daily change feed doc, history doc) derived by the production builders from the fixture snapshots."""
    from core import gpu_changes, gpu_history

    snaps = sorted(gpu_history.load_snapshots(), key=lambda s: s["date"])
    # Base on the captured Dec 15 snapshot (Lium node rows ranked), not the newest daily snapshot: the Dec 24
    # snapshot holds every Lium row (manual snapshots > 7 days), and held rows produce no change events.
    base = copy.deepcopy(next(s for s in snaps if s["date"] == FIXTURE_BASE_DAY))
    nxt = copy.deepcopy(base)
    nxt["date"] = "2099-01-02"  # in-memory only; never written
    rows = nxt["rows"]
    lium = sorted((r for r in rows if r.get("vendor") == "Lium" and r.get("node_id")
                   and isinstance(r.get("hourly_usd"), (int, float))), key=lambda r: r["key"])
    other = sorted((r for r in rows if r.get("vendor") != "Lium" and r.get("status") == "ranked"
                    and isinstance(r.get("hourly_usd"), (int, float)) and r["hourly_usd"] > 0), key=lambda r: r["key"])
    assert len(lium) >= 2 and other, "fixture needs two Lium node rows and one ranked non-Lium row"
    swap = lium[0]
    swap["node_id"] = FIXTURE_NODE_ID
    swap["hourly_usd"] = round(swap["hourly_usd"] * 0.9, 4)
    if isinstance(swap.get("price_usd"), (int, float)):
        swap["price_usd"] = round(swap["price_usd"] * 0.9, 4)
    rows.remove(lium[1])
    o = other[0]
    o["hourly_usd"] = round(o["hourly_usd"] * 0.95, 4)
    if isinstance(o.get("price_usd"), (int, float)):
        o["price_usd"] = round(o["price_usd"] * 0.95, 4)
    feed = gpu_changes.build_changes([base, nxt])
    history = gpu_history.build_history([base, nxt])
    return feed, history
