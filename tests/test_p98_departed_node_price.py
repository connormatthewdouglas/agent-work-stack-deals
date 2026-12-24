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


def _ranked_terms(snapshot):
    """Independent event inputs. Ignore verification-only changes, retain size and status transitions."""
    terms = {}
    seen = set()
    for row in snapshot["rows"]:
        key = row["key"]
        assert key and key not in seen, ("missing or duplicate snapshot key", key)
        seen.add(key)
        assert row["status"] in ("ranked", "held"), row
        if row["status"] != "ranked":
            continue
        assert row["hourly_usd"] is not None, key
        minimum = row.get("min_gpus")
        if minimum is None:
            minimum = row.get("min_rentable_gpu_count")
        terms[key] = (round(row["hourly_usd"], 4), row.get("gpu_count") or 1, minimum,
                      row.get("min_rentable_gpu_count"), row.get("min_bill_usd_per_hour"))
    assert terms, "empty ranked snapshot cannot establish an unchanged market"
    return terms


def _check_daily_coverage(previous, current, daily):
    assert previous["date"] < current["date"]
    assert (daily["previous_date"], daily["date"]) == (previous["date"], current["date"])
    a, b = _ranked_terms(previous), _ranked_terms(current)
    changed = {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
    actual = []
    for event in daily["changes"]:
        actual.append(event["key"])
        if event.get("previous_key") and event["previous_key"] != event["key"]:
            actual.append(event["previous_key"])
    assert len(actual) == len(set(actual)), "duplicate change or re-key"
    assert set(actual) == changed, ("missing or unexpected event keys", changed ^ set(actual))
    return not changed


def _no_daily_changes():
    from core import gpu_history
    snaps = sorted(gpu_history.load_snapshots(), key=lambda s: s["date"])
    assert len(snaps) >= 2, "daily feed requires two snapshots"
    daily = json.loads((ROOT / "api/v1/gpu-price-changes.json").read_text(encoding="utf-8"))
    return _check_daily_coverage(snaps[-2], snaps[-1], daily)


def test_daily_events_match_snapshot_transitions():
    _no_daily_changes()  # also catch partial drops and fabricated events in nonempty output


def test_reverification_is_not_an_event_but_missing_changes_still_fail():
    import pytest
    row = dict(key="example", status="ranked", hourly_usd=1.1, min_gpus=1, verified_at="2026-12-14T12:00:00Z")
    later = dict(row, verified_at="2026-12-15T12:00:00Z", checked_at="2026-12-15T12:00:00Z")
    stable = dict(row, key="other")
    yesterday = dict(date="2026-12-14", rows=[row, stable])
    today = dict(date="2026-12-15", rows=[stable, later])
    daily = dict(date=today["date"], previous_date=yesterday["date"], changes=[])
    assert _check_daily_coverage(yesterday, today, daily)
    for change in [dict(min_gpus=2), dict(hourly_usd=1.2), dict(status="held"), dict(key="re-key")]:
        with pytest.raises(AssertionError):
            _check_daily_coverage(yesterday, dict(today, rows=[stable, dict(later, **change)]), daily)
    with pytest.raises(AssertionError):
        _check_daily_coverage(yesterday, today, dict(daily, changes=[{"key": "example"}]))


def _assert_change_fields(changes, label):
    """The original per-event P98 assertions, unchanged."""
    assert changes
    for c in changes:
        assert all(k in c for k in KEYS), (label, c.get("key"))
        price, reason = c["departed_node_last_hourly_usd"], c["departed_node_last_hourly_usd_null_reason"]
        assert (price is None) != (reason is None)
        if price is not None:
            assert c["departed_node_id"] == c["old_node_id"]
            old_price = c["from_hourly_usd"] if "from_hourly_usd" in c else c["old_hourly_usd"]
            assert price == old_price  # the old side's own price, frozen
            assert c["same_node"] is False or c.get("change") == "removed"
        else:
            assert c["departed_node_id"] is None


def _assert_mcp_fields(latest, history):
    """The original MCP P98 assertions, unchanged, for the latest and history windows that have rows."""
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


def _fixture_docs():
    from tests.departed_node_fixture import build_departed_docs
    return build_departed_docs()


def test_fixture_history_and_change_feed_carry_the_fields_consistently():
    """Fixture path: events derived by the production builders from fixture snapshots, so this holds when the
    latest daily change feed has no changes."""
    feed, history = _fixture_docs()
    for label, doc in (("fixture history", history), ("fixture change feed", feed)):
        _assert_change_fields(doc["changes"], label)
    departed = [c for c in feed["changes"] if c["departed_node_last_hourly_usd"] is not None]
    assert len(departed) >= 2, "fixture must carry a node swap and a removed row with frozen prices"
    assert any(c.get("same_node") is False for c in departed) and any(c.get("change") == "removed" for c in departed)
    assert any(c["departed_node_last_hourly_usd"] is None for c in feed["changes"]), "fixture must carry a null case"


def test_published_history_and_change_feed_carry_the_fields_consistently():
    """Live path: the published files, asserted exactly as before; a file with no changes is skipped with a reason
    (the fixture path covers the field checks)."""
    import pytest
    checked, empty = [], []
    for rel in ("api/v1/gpu-prices/history.json", "api/v1/gpu-price-changes.json"):
        changes = json.loads((ROOT / rel).read_text(encoding="utf-8"))["changes"]
        if not changes and rel == "api/v1/gpu-price-changes.json" and _no_daily_changes():
            empty.append(rel)
            continue
        _assert_change_fields(changes, rel)
        checked.append(rel)
    if not checked:
        pytest.skip("published history and daily change feed have no changes; fixture path covered")
    if empty:
        print(f"P98 live check: no changes in {empty}; fixture path covered")


def test_published_lium_node_swaps_all_have_a_frozen_price():
    changes = json.loads((ROOT / "api/v1/gpu-prices/history.json").read_text(encoding="utf-8"))["changes"]
    swaps = [c for c in changes if c.get("vendor") == "Lium" and c.get("same_node") is False]
    assert swaps
    assert all(c["departed_node_last_hourly_usd"] is not None for c in swaps)


def test_fixture_mcp_rows_carry_the_same_fields_for_latest_and_history():
    """Fixture path for the MCP rows."""
    feed, history = _fixture_docs()
    _assert_mcp_fields(feed, history)
    a = deals.price_changes(feed, history)
    rows = a.get("changes") or a.get("results") or []
    assert any(r["departed_node_last_hourly_usd"] is not None for r in rows), "fixture MCP rows must include a departure"


def test_mcp_rows_carry_the_same_fields_for_latest_and_history():
    """Live path: asserted exactly as before when the latest daily change feed has changes; otherwise the history
    window is still asserted in full and the latest-window part is skipped with a stated reason."""
    import pytest
    latest = json.loads((ROOT / "api/v1/gpu-price-changes.json").read_text(encoding="utf-8"))
    history = json.loads((ROOT / "api/v1/gpu-prices/history.json").read_text(encoding="utf-8"))
    if latest["changes"] or not _no_daily_changes():
        _assert_mcp_fields(latest, history)
        return
    b = deals.price_changes(latest, history, since=history["first_snapshot"], limit=200)
    rows = b.get("changes") or b.get("results") or []
    assert rows, "history window has no MCP rows"
    for r in rows:
        assert all(k in r for k in KEYS)
    pytest.skip("latest daily change feed has no changes, so get_price_changes latest rows are empty; "
                "history-window rows asserted; fixture path covered")
