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


def node_change_fields(old: dict | None, new: dict | None) -> dict:
    """old_node_id / new_node_id / same_node on a change event. Null when a side is unknown; never inferred.

    same_node is True only when both ids are known and equal, False when both are known and differ,
    and null when either id is missing. Feed events keep the old_/new_ prefix (P83); MCP remaps to
    from_node_id / to_node_id.
    """
    o = normalize_node_id((old or {}).get("node_id"))
    n = normalize_node_id((new or {}).get("node_id"))
    return {"old_node_id": o, "new_node_id": n,
            "same_node": None if o is None or n is None else o == n}


def schema() -> dict:
    return {k: dict(v) for k, v in _IDENTITY_SCHEMA.items()}
