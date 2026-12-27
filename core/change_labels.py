"""Replacement vs same-node reprice labels, listing counts, departed-node hold and one-snapshot stats.

Additive, computed at read time on get_price_changes rows (full mode only; brief rows are allowlisted and unchanged).
Published change feeds and history files are not modified. Nothing is inferred: a value that the recorded data does
not establish is null with a *_null_reason.
"""
from __future__ import annotations

from datetime import date

REPLACEMENT_LABEL = "replacement (different node)"
SAME_NODE_LABEL = "same-node reprice"
NODE_UNKNOWN_LABEL = "node identity unknown"

_LISTING_NOT_RECORDED = "listing_count_not_recorded"
_NO_DEPARTURE = "no_departed_node"
_HIST_MISSING = "history_not_available"
_SERIES_MISSING = "series_not_in_history"
_PREV_UNKNOWN = "previous_snapshot_unknown"
_OLD_POINT_MISSING = "old_snapshot_not_in_series_history"
_OLD_NODE_UNCONFIRMED = "departed_node_not_confirmed_on_old_snapshot_history_point"
_SPAN_UNKNOWN = "node_id_recorded_only_at_history_change_points"
_NO_NODE_HISTORY = "node_id_history_not_recorded"
_RUNS_UNKNOWN = "node_id_not_recorded_on_some_snapshots"

_HOLD_BASIS = ("consecutive daily snapshots ending at the old snapshot on which the series history records the departed "
               "node_id at the departed price; a snapshot inside a multi-snapshot history span records no node_id")


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _fmt(x) -> str:
    return f"${x:g}" if _num(x) else "unknown"


def move_fields(r: dict) -> dict:
    """move_class from same_node only; price_move only for a same-node up/down that is not a marketplace composition change."""
    sn = r.get("same_node")
    if sn is True:
        cls, label = "same_node_reprice", SAME_NODE_LABEL
    elif sn is False:
        cls, label = "replacement", REPLACEMENT_LABEL
    else:
        cls, label = "node_unknown", NODE_UNKNOWN_LABEL
    gpu, vendor = r.get("gpu"), r.get("vendor")
    a, b, pct = r.get("from_hourly_usd"), r.get("to_hourly_usd"), r.get("change_pct")
    direction = r.get("direction")
    pair = f"{_fmt(a)} -> {_fmt(b)}/GPU-hr"
    pct_s = f" ({pct:+g}%)" if _num(pct) else ""
    flag = r.get("composition_flag")
    if direction in ("up", "down"):
        if flag in ("composition", "mixed", "unknown"):
            pm, why = False, f"marketplace_median_{flag}"
        elif sn is True:
            pm, why = True, None
        elif sn is False:
            pm, why = False, "different_node"
        else:
            pm, why = False, "node_identity_unknown"
        if cls == "same_node_reprice" and pm:
            head = f"{SAME_NODE_LABEL}: {gpu} at {vendor} {'rose' if direction == 'up' else 'dropped'}{pct_s}: {pair}"
        elif cls == "same_node_reprice":
            head = (f"{SAME_NODE_LABEL}, marketplace median {flag} (not a price move): {gpu} at {vendor}: {pair}{pct_s}")
        elif cls == "replacement":
            head = f"{REPLACEMENT_LABEL}, not a same-node reprice: {gpu} at {vendor} cheapest {pair}{pct_s}"
        else:
            head = f"{NODE_UNKNOWN_LABEL}, not classified as a same-node price move: {gpu} at {vendor} {pair}{pct_s}"
    else:
        pm, why = False, f"not_a_price_change:{direction}"
        head = f"{label}: {gpu} at {vendor} {direction}"
    if r.get("aggregate") is True:
        nb, na = r.get("offer_count_before"), r.get("offer_count_after")
        head += (f"; listings {nb} -> {na}" if _int(nb) and _int(na) else "; listings not recorded")
    return {"move_class": cls, "move_label": label, "price_move": pm, "price_move_false_reason": why,
            "change_headline": head}


def listing_fields(r: dict) -> dict:
    """Listing-count denominator beside a marketplace median: copies of offer_count_before/after, never invented."""
    out = {}
    for side in ("before", "after"):
        v = r.get(f"offer_count_{side}")
        if _int(v):
            out[f"listing_count_{side}"] = v
            out[f"listing_count_{side}_null_reason"] = None
        else:
            out[f"listing_count_{side}"] = None
            out[f"listing_count_{side}_null_reason"] = _LISTING_NOT_RECORDED
    return out


def _days(history: dict) -> list[str]:
    ids = history.get("snapshot_ids")
    if isinstance(ids, list) and ids:
        return [str(i).split(".")[0] for i in ids]
    days = set()
    for s in history.get("series") or []:
        for p in (s.get("points") or []) if isinstance(s, dict) else []:
            if isinstance(p, dict) and p.get("date"):
                days.add(p["date"])
                if p.get("span_end"):
                    days.add(p["span_end"])
    return sorted(days)


def _prev_day(days: list[str], day: str | None, previous_date: str | None) -> str | None:
    if previous_date:
        return previous_date
    if not day:
        return None
    earlier = [d for d in days if d < day]
    return earlier[-1] if earlier else None


def _cover(points: list, day: str):
    hit = None
    for p in points:
        if isinstance(p, dict) and p.get("date") and p["date"] <= day <= (p.get("span_end") or p["date"]):
            hit = p
    return hit


def _null_hold(reason: str) -> dict:
    return {"departed_node_held_snapshots": None, "departed_node_held_snapshots_min": None,
            "departed_node_held_days": None, "departed_node_held_since": None,
            "departed_node_held_null_reason": reason, "departed_node_held_basis": _HOLD_BASIS}


def hold_fields(r: dict, series: dict | None, days: list[str], prev: str | None, history_ok: bool) -> dict:
    if "departed_node_id" not in r and "departed_node_last_hourly_usd" not in r:
        return {}
    dep, price = r.get("departed_node_id"), r.get("departed_node_last_hourly_usd")
    if not dep:
        return _null_hold(r.get("departed_node_last_hourly_usd_null_reason") or _NO_DEPARTURE)
    if not history_ok:
        return _null_hold(_HIST_MISSING)
    if series is None:
        return _null_hold(_SERIES_MISSING)
    if not prev or prev not in days:
        return _null_hold(_PREV_UNKNOWN)
    pts = [p for p in series.get("points") or [] if isinstance(p, dict)]
    p = _cover(pts, prev)
    if p is None:
        return _null_hold(_OLD_POINT_MISSING)
    # the old snapshot must itself be a recorded history point carrying the departed node at the departed price
    if p.get("date") != prev or p.get("node_id") != dep or (_num(price) and p.get("hourly_usd") != price):
        return _null_hold(_OLD_NODE_UNCONFIRMED)
    j = days.index(prev)
    n, since, reason = 1, prev, None
    while True:
        if j - 1 < 0:
            reason = "history_start_reached"
            break
        d = days[j - 1]
        q = _cover(pts, d)
        if q is None:
            reason = "series_not_tracked_before"
            break
        if q.get("status") == "removed":
            break
        if _num(price) and q.get("hourly_usd") != price:
            break
        if q.get("date") != d:
            reason = _SPAN_UNKNOWN  # snapshot inside a span: its node_id is not recorded
            break
        if not q.get("node_id"):
            reason = "node_id_not_recorded_in_snapshot"
            break
        if q.get("node_id") != dep:
            break
        n += 1
        since = d
        j -= 1
    span_days = (date.fromisoformat(prev) - date.fromisoformat(since)).days
    if reason in (_SPAN_UNKNOWN, "node_id_not_recorded_in_snapshot", "series_not_tracked_before"):
        return {"departed_node_held_snapshots": None, "departed_node_held_snapshots_min": n,
                "departed_node_held_days": None, "departed_node_held_since": None,
                "departed_node_held_null_reason": reason, "departed_node_held_basis": _HOLD_BASIS}
    return {"departed_node_held_snapshots": n, "departed_node_held_snapshots_min": n,
            "departed_node_held_days": span_days, "departed_node_held_since": since,
            "departed_node_held_null_reason": reason, "departed_node_held_basis": _HOLD_BASIS}


def one_snapshot_fields(series: dict | None, history_ok: bool) -> dict:
    """How often the cheapest node of this series was a one-snapshot listing, from recorded history points."""
    keys = ("cheapest_node_runs", "cheapest_node_one_snapshot_runs", "cheapest_node_one_snapshot_share")
    def nulls(reason):
        return {**{k: None for k in keys}, "cheapest_node_one_snapshot_null_reason": reason}
    if not history_ok:
        return nulls(_HIST_MISSING)
    if series is None:
        return nulls(_SERIES_MISSING)
    runs: list[list] = []  # [node, snapshots]
    seen_node = False
    for p in series.get("points") or []:
        if not isinstance(p, dict):
            continue
        if p.get("status") == "removed":
            runs.append([None, 0])  # break
            continue
        nid = p.get("node_id")
        if not nid:
            if p.get("node_id_null_reason") == "before_node_id_series_start":
                continue
            return nulls(_RUNS_UNKNOWN)
        seen_node = True
        span = 1
        if p.get("span_end") and p.get("date"):
            span = (date.fromisoformat(p["span_end"]) - date.fromisoformat(p["date"])).days + 1
        if runs and runs[-1][0] == nid:
            runs[-1][1] += span
        else:
            runs.append([nid, span])
    real = [x for x in runs if x[0] is not None]
    if not seen_node or not real:
        return nulls(_NO_NODE_HISTORY)
    one = sum(1 for x in real if x[1] == 1)
    return {"cheapest_node_runs": len(real), "cheapest_node_one_snapshot_runs": one,
            "cheapest_node_one_snapshot_share": round(one / len(real), 4),
            "cheapest_node_one_snapshot_null_reason": None}


def annotate(out: dict, history, latest: dict | None = None) -> None:
    if not isinstance(out, dict) or out.get("error") or not isinstance(out.get("changes"), list):
        return
    history_ok = isinstance(history, dict) and isinstance(history.get("series"), list)
    series_by_key = {s.get("key"): s for s in history["series"] if isinstance(s, dict)} if history_ok else {}
    days = _days(history) if history_ok else []
    latest_prev = latest.get("previous_date") if isinstance(latest, dict) else None
    latest_day = latest.get("date") if isinstance(latest, dict) else None
    for r in out["changes"]:
        if not isinstance(r, dict):
            continue
        r.update(move_fields(r))
        r.update(listing_fields(r))
        s = series_by_key.get(r.get("key"))
        prev_hint = latest_prev if latest_prev and r.get("date") == latest_day else None
        prev = _prev_day(days, r.get("date"), prev_hint)
        r.update(hold_fields(r, s, days, prev, history_ok))
        r.update(one_snapshot_fields(s, history_ok))
