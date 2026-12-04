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


def _node_id(row: dict):
    v = row.get("node_id")
    if v is None:
        return None
    if isinstance(v, bool) or isinstance(v, (int, float)) and not isinstance(v, int):
        return None
    s = str(v).strip()
    return s or None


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


def schema() -> dict:
    return {k: dict(v) for k, v in _IDENTITY_SCHEMA.items()}
