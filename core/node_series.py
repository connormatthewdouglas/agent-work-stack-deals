"""P94 (vina, Colony 82d45513, Brain #1767; builds on P81r): node-id series start, and a cause split for missing
old-side node ids.

Everything here is derived from the committed daily snapshots (data/gpu_pricing/snapshots/). Nothing reads a clock,
a URL, the other side of a change, or a price or count. A node id is only ever a value a snapshot row itself recorded.

1. Series start. For each published series the first snapshot whose row recorded a node_id is the series' explicit
   node-id start. History before that snapshot is "unlabeled": its points carry node_id null with the reason
   before_node_id_series_start, so a reader does not stitch a node-level series across it by price or GPU count.

2. Old-side cause. A change whose old row exists but recorded no node_id (P81 old_node_id_null_reason
   node_id_not_recorded_in_snapshot) is classed by why the old snapshot has no id:
     structural     the old snapshot never recorded node ids for that offer or provider:
                      aggregate_row_no_single_node   the old row is a marketplace aggregate (price_status marketplace
                                                     or an integer offer_count): there is no single node behind it.
                      provider_never_recorded_node_id  no snapshot in the committed history has a node_id on any row
                                                     of this provider.
                      before_provider_node_id_start  the old snapshot is dated before the first snapshot in which this
                                                     provider recorded any node_id: there was no id yet to record.
     collector_gap  the provider records ids, but this old snapshot missed them on this row:
                      snapshot_has_ids_on_other_rows the same snapshot recorded a node_id on another row of this provider.
                      provider_recorded_ids_before_and_after  no row of this provider has an id in the old snapshot, but
                                                     an earlier and a later snapshot do (a hole between two recordings).
     null           unknowable from committed history:
                      provider_recorded_ids_earlier_not_later  the provider recorded ids in an earlier snapshot, not in
                                                     the old snapshot or any later one, so a stopped collector and a
                                                     one-off miss cannot be told apart. Cause is null; never guessed.
   An event with no old row (no_previous_side) or an old row that has an id gets null cause and null basis (not
   applicable), which is different from the unknowable case (null cause, non-null basis).
"""
from __future__ import annotations

from collections import defaultdict

from .node_identity import normalize_node_id

SCHEMA = "lantern-works-gpu-price-changes-node-ids/1"
NOT_RECORDED = "node_id_not_recorded_in_snapshot"  # P81 reason this split explains

STRUCTURAL = "structural"
COLLECTOR_GAP = "collector_gap"
CAUSES = (STRUCTURAL, COLLECTOR_GAP)

B_AGGREGATE = "aggregate_row_no_single_node"
B_NEVER = "provider_never_recorded_node_id"
B_BEFORE_START = "before_provider_node_id_start"
B_SAME_SNAPSHOT = "snapshot_has_ids_on_other_rows"
B_BRACKETED = "provider_recorded_ids_before_and_after"
B_UNKNOWABLE = "provider_recorded_ids_earlier_not_later"
B_NODE_EARLIER = "new_side_node_labeled_before_event"  # P102
BASES = {
    B_AGGREGATE: STRUCTURAL, B_NEVER: STRUCTURAL, B_BEFORE_START: STRUCTURAL,
    B_SAME_SNAPSHOT: COLLECTOR_GAP, B_BRACKETED: COLLECTOR_GAP,
    B_UNKNOWABLE: None,
    B_NODE_EARLIER: COLLECTOR_GAP,
}

# Point-level reasons on history.json series[].points[].node_id
P_BEFORE_START = "before_node_id_series_start"
P_NOT_RECORDED = NOT_RECORDED
P_REMOVED = "removed_no_snapshot_row"
S_NEVER = "node_id_never_recorded_for_series"

DEFINITIONS = {
    "structural": ("The old snapshot never recorded node ids for that offer or provider: the old row is a marketplace "
                   "aggregate with no single node, or no snapshot in the committed history has a node_id on any row of "
                   "this provider, or the old snapshot is dated before the first snapshot in which this provider "
                   "recorded any node_id."),
    "collector_gap": ("The provider records node ids, but the old snapshot missed them on this row: the same snapshot "
                      "recorded a node_id on another row of this provider, or the provider has ids in an earlier and in "
                      "a later snapshot with none in the old snapshot."),
    "unknowable": ("Cause is null: the provider recorded ids earlier but not in the old snapshot or any later snapshot, "
                   "so committed history cannot tell a stopped collector from a one-off miss. Never guessed."),
    "bases": {
        B_AGGREGATE: "structural: the old row is a marketplace aggregate (price_status marketplace or an integer offer_count); no single node.",
        B_NEVER: "structural: no snapshot in the committed history has a node_id on any row of this provider.",
        B_BEFORE_START: "structural: the old snapshot is dated before the provider's first snapshot with a recorded node_id.",
        B_SAME_SNAPSHOT: "collector_gap: the old snapshot recorded a node_id on another row of this provider.",
        B_BRACKETED: "collector_gap: no row of this provider has an id in the old snapshot, but an earlier and a later snapshot do.",
        B_UNKNOWABLE: "cause null: the provider recorded ids earlier, none in the old snapshot or later; a stop and a miss cannot be told apart.",
        B_NODE_EARLIER: ("collector_gap (P102): the old snapshot is dated before the provider's first recorded node_id, but the node "
                         "on the new side of the event appears labeled in an earlier snapshot of any series of this provider, so "
                         "that node's id existed in history; same_node stays null, the old row is not asserted to be that node."),
    },
}


def has_node_id(row: dict | None) -> bool:
    return isinstance(row, dict) and normalize_node_id(row.get("node_id")) is not None


def is_aggregate(row: dict | None) -> bool:
    """A marketplace median / offer_count row has no single node (same test as P89 offer_of)."""
    if not isinstance(row, dict):
        return False
    oc = row.get("offer_count")
    return row.get("price_status") == "marketplace" or (isinstance(oc, int) and not isinstance(oc, bool))


def provider_profiles(snapshots: list[dict]) -> dict[str, dict]:
    """vendor -> {"id_dates": sorted dates with a node_id on >=1 row, "snapshot_dates": sorted dates with >=1 row}."""
    ids: dict[str, set] = defaultdict(set)
    seen: dict[str, set] = defaultdict(set)
    node_first: dict[str, dict[str, str]] = defaultdict(dict)  # P102: vendor -> node_id -> first labeled date, any series
    for snap in sorted(snapshots, key=lambda s: s.get("date") or ""):
        day = snap.get("date")
        for r in snap.get("rows") or []:
            v = r.get("vendor")
            seen[v].add(day)
            if has_node_id(r):
                ids[v].add(day)
                node_first[v].setdefault(normalize_node_id(r.get("node_id")), day)
    return {v: {"id_dates": sorted(ids.get(v, ())), "snapshot_dates": sorted(seen[v]),
                "node_first_labeled": dict(node_first.get(v, {}))} for v in seen}


def classify_old_side(row: dict | None, day: str | None, profiles: dict[str, dict], new: dict | None = None,
                      event_day: str | None = None) -> tuple[str | None, str | None]:
    """(cause, basis) for an old row that recorded no node_id; (None, None) when not applicable (no row, or an id).

    P102: new and event_day are optional. When the old snapshot is before the provider's first recorded id (which would
    be structural) but the node on the new side was labeled in an earlier snapshot of any series of this provider, the
    id existed in history: collector_gap, basis new_side_node_labeled_before_event. Without new/event_day nothing changes."""
    if row is None or has_node_id(row):
        return None, None
    if is_aggregate(row):
        return STRUCTURAL, B_AGGREGATE
    id_dates = (profiles.get(row.get("vendor")) or {}).get("id_dates") or []
    if not id_dates:
        return STRUCTURAL, B_NEVER
    if day is None or day < id_dates[0]:
        nid = normalize_node_id((new or {}).get("node_id")) if isinstance(new, dict) else None
        first = ((profiles.get(row.get("vendor")) or {}).get("node_first_labeled") or {}).get(nid) if nid else None
        if first is not None and event_day is not None and first < event_day:
            return COLLECTOR_GAP, B_NODE_EARLIER
        return STRUCTURAL, B_BEFORE_START
    if day in id_dates:
        return COLLECTOR_GAP, B_SAME_SNAPSHOT
    if any(d < day for d in id_dates) and any(d > day for d in id_dates):
        return COLLECTOR_GAP, B_BRACKETED
    return None, B_UNKNOWABLE


def old_side_cause_fields(old: dict | None, day: str | None, profiles: dict[str, dict], new: dict | None = None,
                          event_day: str | None = None) -> dict:
    """Additive change-row fields; both always present. See the module docstring."""
    cause, basis = classify_old_side(old, day, profiles, new, event_day)
    return {"old_node_id_null_cause": cause, "old_node_id_null_cause_basis": basis}


# ---- series start (history.json series[]) -------------------------------------------------------------------

def apply_series_labels(series: dict[str, dict], observed: dict[str, dict[str, str | None]],
                        snap_ids: dict[str, str]) -> None:
    """Add node_id_start* fields to each series and node_id / node_id_null_reason to each point, in place.

    observed[key][day] is the normalized node_id on that series' snapshot row for that day (None when the row recorded none).
    A point's node_id is the id on the row of the point's own date (the first snapshot at that price), not for its whole span.
    """
    # P102: first snapshot on which each node_id was recorded by ANY series (node_id_start stays per series)
    first_any: dict[str, tuple[str, str]] = {}
    for key in sorted(observed):
        for d, nid in observed[key].items():
            if nid and (nid not in first_any or (d, key) < first_any[nid]):
                first_any[nid] = (d, key)
    for key, s in series.items():
        obs = observed.get(key, {})
        days = sorted(obs)
        start_day = next((d for d in days if obs[d]), None)
        own_first: dict[str, str] = {}
        for d in days:
            if obs[d]:
                own_first.setdefault(obs[d], d)
        s["node_id_start_per_node"] = [
            {"node_id": nid, "start_date": first_any[nid][0], "start_snapshot_id": snap_ids.get(first_any[nid][0]),
             "start_series_key": first_any[nid][1], "series_first_date": own_first[nid],
             "first_labeled_in_other_series": first_any[nid][0] < own_first[nid]}
            for nid in sorted(own_first, key=lambda n: (own_first[n], n))]
        s["node_id_start_per_node_null_reason"] = None if own_first else S_NEVER
        if start_day is None:
            s["node_id_start"] = None
            s["node_id_start_null_reason"] = S_NEVER
            s["node_id_unlabeled_before"] = None
            s["node_id_unlabeled_snapshots"] = len(days)
        else:
            s["node_id_start"] = {"date": start_day, "snapshot_id": snap_ids.get(start_day), "node_id": obs[start_day]}
            s["node_id_start_null_reason"] = None
            before = [d for d in days if d < start_day]
            s["node_id_unlabeled_before"] = start_day if before else None
            s["node_id_unlabeled_snapshots"] = len(before)
        for p in s["points"]:
            if p.get("status") == "removed":
                p["node_id"], p["node_id_null_reason"] = None, P_REMOVED
                continue
            nid = obs.get(p["date"])
            p["node_id"] = nid
            if nid:
                p["node_id_null_reason"] = None
            elif start_day is not None and p["date"] < start_day:
                p["node_id_null_reason"] = P_BEFORE_START
            else:
                p["node_id_null_reason"] = P_NOT_RECORDED


def series_node_block(series: dict | None) -> dict | None:
    """The series-level node-id start fields as one block for MCP output, or None when there is no series."""
    if not isinstance(series, dict):
        return None
    return {k: series.get(k) for k in ("node_id_start", "node_id_start_null_reason", "node_id_unlabeled_before",
                                       "node_id_unlabeled_snapshots")}


# ---- split document (api/v1/gpu-price-changes-node-ids.json) ----------------------------------------------------

def _empty_counts() -> dict:
    return {STRUCTURAL: 0, COLLECTOR_GAP: 0, "unknowable": 0}


def _kind(c: dict) -> str:
    return "unknowable" if c.get("old_node_id_null_cause") is None else c["old_node_id_null_cause"]


def summarize(events: list[dict], *, type_of=None) -> dict:
    """Counts over events: total, the not-applicable split, and the missing old-side ids by cause, basis and vendor."""
    total = len(events)
    missing = [c for c in events if c.get("old_node_id_null_reason") == NOT_RECORDED]
    by_cause, by_basis, by_vendor = _empty_counts(), defaultdict(int), defaultdict(_empty_counts)
    for c in missing:
        k = _kind(c)
        by_cause[k] += 1
        by_basis[c.get("old_node_id_null_cause_basis")] += 1
        by_vendor[c.get("vendor")][k] += 1
    out = {
        "events_total": total,
        "old_node_id_missing_total": len(missing),
        "old_node_id_missing_by_cause": by_cause,
        "old_node_id_missing_by_basis": {b: by_basis[b] for b in sorted(by_basis, key=str)},
        "old_node_id_missing_by_vendor": {v: dict(by_vendor[v]) for v in sorted(by_vendor, key=str)},
        "old_node_id_recorded": sum(1 for c in events if c.get("old_node_id") is not None),
        "no_previous_side": sum(1 for c in events if c.get("old_node_id_null_reason") == "no_previous_side"),
    }
    if type_of:
        t: dict[str, int] = defaultdict(int)
        for c in missing:
            t[type_of(c)] += 1
        out["old_node_id_missing_by_event_type"] = {k: t[k] for k in sorted(t)}
    return out


def provider_table(snapshots: list[dict]) -> list[dict]:
    prof = provider_profiles(snapshots)
    out = []
    for v in sorted(prof, key=str):
        ids, seen = prof[v]["id_dates"], prof[v]["snapshot_dates"]
        out.append({"vendor": v, "first_recorded_date": ids[0] if ids else None,
                    "last_recorded_date": ids[-1] if ids else None,
                    "first_recorded_null_reason": None if ids else B_NEVER,
                    "snapshots_with_node_ids": len(ids), "snapshots_total": len(seen)})
    return out


def build_split_doc(snapshots: list[dict] | None = None, changes_doc: dict | None = None,
                    history: dict | None = None) -> dict:
    """The published split. Deterministic: no clock, no network; a function of the committed snapshots only."""
    from . import gpu_changes, gpu_history
    from .data_license import DATA_LICENSE
    snaps = sorted(snapshots if snapshots is not None else gpu_history.load_snapshots(), key=lambda s: s["date"])
    cdoc = changes_doc if changes_doc is not None else gpu_changes.build_changes(snaps)
    hist = history if history is not None else gpu_history.build_history(snaps)
    latest = summarize(cdoc.get("changes") or [])
    latest["rows"] = [
        {"key": c.get("key"), "change": c.get("change"), "vendor": c.get("vendor"), "gpu": c.get("gpu"),
         "tier": c.get("tier"), "old_snapshot_date": cdoc.get("previous_date"),
         "old_node_id_null_reason": c.get("old_node_id_null_reason"),
         "cause": c.get("old_node_id_null_cause"), "cause_basis": c.get("old_node_id_null_cause_basis")}
        for c in cdoc.get("changes") or [] if c.get("old_node_id_null_reason") == NOT_RECORDED]
    by_day = {}
    for i in range(1, len(snaps)):  # the change file as it would have read on each day (two latest snapshots then)
        d = gpu_changes.build_changes(snaps[: i + 1])
        s = summarize(d["changes"])
        by_day[d["date"]] = {"previous_date": d["previous_date"], "events_total": s["events_total"],
                             "old_node_id_missing_total": s["old_node_id_missing_total"],
                             "old_node_id_missing_by_cause": s["old_node_id_missing_by_cause"],
                             "old_node_id_missing_by_basis": s["old_node_id_missing_by_basis"]}
    hs = summarize([c for c in hist.get("changes") or []],
                   type_of=lambda c: "rekey" if c.get("event_type") == "rekey" else "price_move")
    return {
        "schema": SCHEMA,
        "license": DATA_LICENSE,
        "description": ("Why the old-side node_id is missing on changes. For every change in gpu-price-changes.json (the two "
                        "latest daily snapshots) and in history.json changes[] whose old row exists but recorded no node_id "
                        "(old_node_id_null_reason node_id_not_recorded_in_snapshot), the cause is structural, collector_gap, "
                        "or null when committed history cannot tell. Computed by the engine from the committed daily snapshots "
                        "only; never estimated."),
        "date": cdoc.get("date"), "previous_date": cdoc.get("previous_date"),
        "definitions": DEFINITIONS,
        "latest": latest,
        "change_file_by_day": by_day,
        "history": {"scope": "history.json changes[]: price moves and rekey events",
                    "first_snapshot": hist.get("first_snapshot"), "last_snapshot": hist.get("last_snapshot"), **hs},
        "providers": provider_table(snaps),
    }
