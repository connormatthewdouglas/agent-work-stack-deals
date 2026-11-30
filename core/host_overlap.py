"""P77 / P44: unique-host overlap vs the previous id-bearing availability snapshot.

Core (MCP/feed) fields from Brain #646 / #1340: host_id_basis, hosts_shared_with_previous,
hosts_added, hosts_removed, previous_snapshot_at.

Counts are unique vendor-native host ids (Vast machine_id, Clore listing_id, Lium
node_id). Offers missing an id are uncounted (they are not in the recorded list).
Null until both the current and previous rows carry an id list; no historical
overlap is invented. This module does not emit id lists.
"""
from __future__ import annotations

# vendor -> (row field, host_id_basis)
ID_FIELD = {
    "Vast.ai": ("machine_ids", "vast_machine_id"),
    "Clore.ai": ("listing_ids", "clore_listing_id"),
    "Lium": ("node_ids", "lium_node_id"),
}

FIELDS = (
    "host_id_basis",
    "hosts_shared_with_previous",
    "hosts_added",
    "hosts_removed",
    "previous_snapshot_at",
)


def basis_for(vendor: str | None) -> str | None:
    hit = ID_FIELD.get(vendor or "")
    return hit[1] if hit else None


def id_field_for(vendor: str | None) -> str | None:
    hit = ID_FIELD.get(vendor or "")
    return hit[0] if hit else None


def recorded_ids(row: dict | None, field: str) -> set | None:
    """Set of recorded ids when the row is id-bearing (a list, possibly empty). None if ids were not recorded."""
    if not row:
        return None
    ids = row.get(field)
    if ids is None or not isinstance(ids, (list, tuple, set)):
        return None
    return {i for i in ids if i is not None}


def row_key(row: dict) -> tuple:
    """Match a current availability row to its predecessor, including region."""
    return (row.get("vendor"), row.get("gpu"), row.get("vram_gb"), row.get("tier"), row.get("region"))


def annotate(row: dict, previous: dict | None, previous_snapshot_at: str | None) -> dict:
    """Write shared-host fields onto an availability row (in place). Unknown vendors are left unchanged."""
    vendor = row.get("vendor")
    info = ID_FIELD.get(vendor or "")
    if not info:
        return row
    field, basis = info
    curr = recorded_ids(row, field)
    prev = recorded_ids(previous, field)
    row["host_id_basis"] = basis
    if curr is None or prev is None or not previous_snapshot_at:
        row["hosts_shared_with_previous"] = None
        row["hosts_added"] = None
        row["hosts_removed"] = None
        row["previous_snapshot_at"] = None
        return row
    row["previous_snapshot_at"] = previous_snapshot_at
    row["hosts_shared_with_previous"] = len(curr & prev)
    row["hosts_added"] = len(curr - prev)
    row["hosts_removed"] = len(prev - curr)
    return row


def annotate_rows(rows: list[dict], previous_rows: list[dict] | None, previous_snapshot_at: str | None) -> list[dict]:
    prev_by = {row_key(r): r for r in (previous_rows or [])}
    for r in rows:
        annotate(r, prev_by.get(row_key(r)), previous_snapshot_at)
    return rows
