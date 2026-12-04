"""P89 (gigawatt, Colony 3ddecd3e): offer identity and check time on each side of a change event,
and the lag between feed_updated_at and the newest price-row checked_at.

Offer ids are copied only from a real identifier already on that snapshot or price row
(offer_id, listing_id, node_id, or machine_id). Never synthesized, never taken from a URL,
the series key, or the other side. A marketplace-median / offer_count row with no single id
is null with a reason, not a picked listing. same_offer is True only when both ids are known
and equal, False when both are known and differ, and null when either is unknown.

Feed lag is display only. Ranking and content_build_id do not read it.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .node_identity import normalize_node_id

# Vendor-native single-offer fields, most specific first. The basis is the field name, not a guessed vendor.
_ID_FIELDS = ("offer_id", "listing_id", "node_id", "machine_id")

FEED_CHANGE_KEYS = (
    "old_offer_id", "new_offer_id",
    "old_offer_id_basis", "new_offer_id_basis",
    "old_offer_id_null_reason", "new_offer_id_null_reason",
    "old_checked_at", "new_checked_at",
    "same_offer",
)
MCP_CHANGE_KEYS = (
    "from_offer_id", "to_offer_id",
    "from_offer_id_basis", "to_offer_id_basis",
    "from_offer_id_null_reason", "to_offer_id_null_reason",
    "from_checked_at", "to_checked_at",
    "same_offer",
)
FEED_TO_MCP = {
    "old_offer_id": "from_offer_id", "new_offer_id": "to_offer_id",
    "old_offer_id_basis": "from_offer_id_basis", "new_offer_id_basis": "to_offer_id_basis",
    "old_offer_id_null_reason": "from_offer_id_null_reason", "new_offer_id_null_reason": "to_offer_id_null_reason",
    "old_checked_at": "from_checked_at", "new_checked_at": "to_checked_at",
    "same_offer": "same_offer",
}

LAG_KEYS = ("newest_row_checked_at", "feed_lag_minutes", "feed_lag_null_reason")

_NULL_NO_OLD = "no_previous_side"
_NULL_NO_NEW = "no_new_side"
_NULL_AGGREGATE = "aggregate_row_no_single_offer_id"
_NULL_NOT_RECORDED = "offer_id_not_recorded_in_snapshot"


def _parse(raw) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        ts = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def _z(raw) -> str | None:
    ts = _parse(raw)
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ") if ts else None


def snapshot_offer_fields(record: dict) -> dict:
    """Ids and checked_at to persist on a new daily snapshot row, only when the record already has them."""
    if not isinstance(record, dict):
        return {}
    out = {}
    for k in _ID_FIELDS:
        v = normalize_node_id(record.get(k))
        if v:
            out[k] = v
    ts = record.get("checked_at") or (record.get("evidence") or {}).get("checked_at")
    z = _z(ts)
    if z:
        out["checked_at"] = z
    return out


def offer_of(row: dict | None) -> tuple[str | None, str | None, str | None]:
    """(id, basis, null_reason). basis is the source field name when an id is present."""
    if not isinstance(row, dict):
        return None, None, None
    for k in _ID_FIELDS:
        v = normalize_node_id(row.get(k))
        if v:
            return v, k, None
    if row.get("price_status") == "marketplace" or (
        isinstance(row.get("offer_count"), int) and not isinstance(row.get("offer_count"), bool)
    ):
        return None, None, _NULL_AGGREGATE
    return None, None, _NULL_NOT_RECORDED


def checked_at_of(row: dict | None) -> str | None:
    """The side's own check time. Prefer checked_at; fall back to verified_at (what current snapshots store)."""
    if not isinstance(row, dict):
        return None
    return _z(row.get("checked_at")) or _z(row.get("verified_at"))


def offer_change_fields(old: dict | None, new: dict | None) -> dict:
    """old_/new_ offer id, basis, null reason, checked_at, and same_offer. Always all keys; never inferred."""
    if old is None and new is None:
        oid = nid = ob = nb = None
        oreason, nreason = _NULL_NO_OLD, _NULL_NO_NEW
    else:
        if old is None:
            oid, ob, oreason = None, None, _NULL_NO_OLD
        else:
            oid, ob, oreason = offer_of(old)
        if new is None:
            nid, nb, nreason = None, None, _NULL_NO_NEW
        else:
            nid, nb, nreason = offer_of(new)
    return {
        "old_offer_id": oid, "new_offer_id": nid,
        "old_offer_id_basis": ob, "new_offer_id_basis": nb,
        "old_offer_id_null_reason": oreason, "new_offer_id_null_reason": nreason,
        "old_checked_at": checked_at_of(old), "new_checked_at": checked_at_of(new),
        "same_offer": None if oid is None or nid is None else oid == nid,
    }


def feed_lag_fields(payload: dict | None) -> dict:
    """newest_row_checked_at (price-row checked_at only) and feed_lag_minutes vs feed_updated_at.

    Lag is (feed_updated_at - newest_row_checked_at) in minutes, signed, one decimal. Null with a
    reason when either stamp is missing. Availability checked_at is not used.
    """
    empty = {"newest_row_checked_at": None, "feed_lag_minutes": None, "feed_lag_null_reason": None}
    if not isinstance(payload, dict):
        return {**empty, "feed_lag_null_reason": "no_feed_updated_at"}
    feed_ts = _parse(payload.get("feed_updated_at"))
    newest = None
    for r in payload.get("rates") or []:
        if not isinstance(r, dict):
            continue
        ts = _parse(r.get("checked_at"))
        if ts and (newest is None or ts > newest):
            newest = ts
    if feed_ts is None and newest is None:
        return {**empty, "feed_lag_null_reason": "no_feed_updated_at"}
    if feed_ts is None:
        return {**empty, "newest_row_checked_at": newest.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "feed_lag_null_reason": "no_feed_updated_at"}
    if newest is None:
        return {**empty, "feed_lag_null_reason": "no_row_checked_at"}
    lag = round((feed_ts - newest).total_seconds() / 60.0, 1)
    return {
        "newest_row_checked_at": newest.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "feed_lag_minutes": lag,
        "feed_lag_null_reason": None,
    }
