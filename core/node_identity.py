"""P81 (Brain #1442): node identity and collection presence on each GPU price row.

Pass through only values the collector or vendor record actually supplied. Never invent a
node id (including from rent_url), a minimum rental size (including from min_gpus), or a
present/absent flag. Null means the provider did not supply the field.
"""
from __future__ import annotations

COLLECTION_PRESENCE_VALUES = ("present", "absent")
IDENTITY_KEYS = ("node_id", "min_rentable_gpu_count", "min_rentable_read_at", "collection_presence")

_IDENTITY_SCHEMA = {
    "node_id": {"type": ["string", "null"],
                "description": "Stable vendor-native identifier of the node or offer this row was priced from. Null when the provider does not supply one."},
    "min_rentable_gpu_count": {"type": ["integer", "null"], "minimum": 1,
                               "description": "Configured minimum rental size in GPUs, copied from the provider. Null when the provider does not supply one. Not inferred from min_gpus."},
    "min_rentable_read_at": {"type": ["string", "null"], "format": "date-time",
                             "description": "When min_rentable_gpu_count was read. Null when the minimum is null or untimed."},
    "collection_presence": {"type": ["string", "null"], "enum": ["present", "absent", None],
                            "description": "present: this row's node/offer was in the latest collection. absent: not in the latest collection (carried or withdrawn). Null when the collector does not say."},
}


def normalize_node_id(value):
    """Vendor-native node/offer id, or None. Whitespace-only becomes null; never invented."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, int):
        return None
    return str(value).strip() or None


def _node_id(row: dict):
    return normalize_node_id(row.get("node_id"))


def _min_rentable(row: dict):
    v = row.get("min_rentable_gpu_count")
    if v is None or isinstance(v, bool):
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n >= 1 else None


def _read_at(row: dict, min_rentable):
    if min_rentable is None:
        return None
    v = row.get("min_rentable_read_at")
    if not v or not isinstance(v, str):
        return None
    return v.strip() or None


def _presence(row: dict):
    v = row.get("collection_presence")
    return v if v in COLLECTION_PRESENCE_VALUES else None


def identity_fields(row: dict | None) -> dict:
    """The four P81 fields, always present, with explicit nulls. Never invented."""
    src = row if isinstance(row, dict) else {}
    mg = _min_rentable(src)
    return {
        "node_id": _node_id(src),
        "min_rentable_gpu_count": mg,
        "min_rentable_read_at": _read_at(src, mg),
        "collection_presence": _presence(src),
    }


_NULL_NO_OLD = "no_previous_side"
_NULL_NO_NEW = "no_new_side"
_NULL_NOT_RECORDED = "node_id_not_recorded_in_snapshot"


def _node_id_side(row: dict | None, missing_reason: str) -> tuple[str | None, str | None]:
    """(node_id, null_reason). Reads only node_id on this snapshot row; never from the other side or a URL."""
    if row is None:
        return None, missing_reason
    nid = normalize_node_id(row.get("node_id"))
    return (nid, None) if nid else (None, _NULL_NOT_RECORDED)


def node_change_fields(old: dict | None, new: dict | None) -> dict:
    """old_node_id / new_node_id / same_node plus per-side null reasons on a change event.

    node_id is read only from the snapshot row on that side. Null with a reason when the side is
    missing or the snapshot did not record one; never inferred. same_node is True only when both
    ids are known and equal, False when both are known and differ, and null when either id is
    missing. Feed events keep the old_/new_ prefix (P83); MCP remaps to from_node_id / to_node_id
    and from_node_id_null_reason / to_node_id_null_reason.
    """
    o, oreason = _node_id_side(old, _NULL_NO_OLD)
    n, nreason = _node_id_side(new, _NULL_NO_NEW)
    return {
        "old_node_id": o, "new_node_id": n,
        "old_node_id_null_reason": oreason, "new_node_id_null_reason": nreason,
        "same_node": None if o is None or n is None else o == n,
    }


# P98 (vina, Colony 9ad832ac, Brain #1799): the departed node's last price, frozen on the change event.
DEPARTED_KEYS = ("departed_node_id", "departed_node_last_hourly_usd", "departed_node_last_hourly_usd_null_reason")
_DEP_NO_OLD = "no_old_side"
_DEP_NO_NODE = "old_node_id_not_recorded"
_DEP_SAME = "same_node_no_departure"
_DEP_UNKNOWN = "node_change_unknown"
_DEP_NO_PRICE = "departed_node_price_not_recorded"


def departed_node_fields(old: dict | None, new: dict | None) -> dict:
    """P98: on an event where the old-side node left the row (same_node false, or the row was removed), freeze that
    node's last price, which is the old snapshot row's own hourly price. Null with a reason otherwise, and null with
    a reason when the old row has no price; never 0 and never taken from another node or a later snapshot."""
    o, _ = _node_id_side(old, _DEP_NO_OLD)
    n, _ = _node_id_side(new, "no_new_side")

    def res(nid, price, reason):
        return {"departed_node_id": nid, "departed_node_last_hourly_usd": price,
                "departed_node_last_hourly_usd_null_reason": reason}

    if old is None:
        return res(None, None, _DEP_NO_OLD)
    if o is None:
        return res(None, None, _DEP_NO_NODE)
    if new is None:
        departed = True  # the row left the feed: the old node departed with it
    elif n is None:
        return res(None, None, _DEP_UNKNOWN)
    elif o == n:
        return res(None, None, _DEP_SAME)
    else:
        departed = True
    price = old.get("hourly_usd")
    if not isinstance(price, (int, float)) or isinstance(price, bool):
        return res(o, None, _DEP_NO_PRICE)
    return res(o, round(price, 4), None)


def schema() -> dict:
    return {k: dict(v) for k, v in _IDENTITY_SCHEMA.items()}
