"""P109 (a)-(c): freshness guard beside stock_age_hours on find_available_gpus rows, plus an optional caller cutoff.

(a) stock_guard_hours is the effective stock-claim guard the call-time stale guard enforces for that row:
    the claim's own recorded lifetime (max_age_hours, or the last firm claim's last_known_max_age_hours) when the
    row records one, otherwise the default 8 h (AVAIL_MAX_AGE_H). stock_guard_basis says which.
(b) last_seen_hours_ago is the age of the last stock read: the same value as stock_age_hours. It is null with
    last_seen_hours_ago_null_reason when the row has no stock read timestamp (never 0).
(c) max_stock_age_hours (optional) only narrows: a confirmed-available row whose last stock read is strictly older
    than the cutoff moves to unknown with reason caller_cutoff. A cutoff larger than the guard never promotes a
    stale, sold-out or unknown row. Omitted, nothing changes.

Per-vendor cadence guards and in-stock decay estimates are not part of this module.
Display fields (a)/(b) never change ranking or the stale guard.
"""
from __future__ import annotations

import math
from datetime import datetime

from .gpu_availability import AVAIL_MAX_AGE_H
from .stock_age import _parse_ts, stock_timestamp

BASIS_DEFAULT = "default_8h_guard"
BASIS_SHORTER = "shorter_claim_lifetime"
BASIS_LONGER = "longer_claim_lifetime"
NEVER_READ_REASON = "never_read"
CALLER_CUTOFF = "caller_cutoff"


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0 else None


def stock_guard(av: dict | None) -> tuple[float, str]:
    """(effective guard hours, basis) for one availability object."""
    recorded = None
    if isinstance(av, dict):
        recorded = _num(av.get("max_age_hours"))
        if recorded is None:
            recorded = _num(av.get("last_known_max_age_hours"))
    if recorded is None or recorded == float(AVAIL_MAX_AGE_H):
        return float(AVAIL_MAX_AGE_H), BASIS_DEFAULT
    return recorded, (BASIS_SHORTER if recorded < AVAIL_MAX_AGE_H else BASIS_LONGER)


def guard_fields(av: dict | None, age_fields: dict) -> dict:
    """Additive P109 (a)/(b) fields. age_fields is stock_age.stock_age_fields(av, now)."""
    guard, basis = stock_guard(av)
    age = age_fields.get("stock_age_hours")
    out = {"stock_guard_hours": guard, "stock_guard_basis": basis, "last_seen_hours_ago": age}
    if age is None:
        out["last_seen_hours_ago_null_reason"] = NEVER_READ_REASON
    return out


def validate_max_stock_age(value) -> float | None:
    if value is None:
        return None
    from .deals import DealError
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise DealError("invalid_argument", "max_stock_age_hours must be a number > 0 (hours)")
    return float(value)


def exact_age_hours(av: dict | None, now: datetime) -> float | None:
    """Unrounded age of the last stock read (stock_age_hours is this value rounded to 0.1 h)."""
    ts, _basis = stock_timestamp(av if isinstance(av, dict) else None)
    if ts is None:
        return None
    return max(0.0, (now - ts).total_seconds() / 3600.0)


def split_caller_cutoff(available_all: list, av_by_item: dict, cutoff: float, now: datetime) -> tuple[list, list]:
    """(kept, moved): confirmed-available rows whose last stock read is strictly older than cutoff move."""
    kept, moved = [], []
    for item in available_all:
        age = exact_age_hours(av_by_item.get(id(item)), now)
        if age is not None and age > cutoff:
            item["reason"] = CALLER_CUTOFF
            item["in_stock"] = None  # unknown bucket never claims a live in_stock bool
            item["caller_cutoff_hours"] = cutoff
            moved.append(item)
        else:
            kept.append(item)
    return kept, moved


def cutoff_note(cutoff: float, moved: int, kept: int) -> str:
    note = (f"max_stock_age_hours={cutoff:g}: {moved} confirmed in-stock row(s) whose last stock read is older "
            f"than {cutoff:g} h moved from available to unknown with reason caller_cutoff. The cutoff only narrows; "
            "it never widens the stock guard, so stale, sold-out and unknown rows are never promoted.")
    if moved and not kept:
        note += (" No confirmed in-stock row is within max_stock_age_hours; available is empty because of the "
                 "caller's cutoff, not because every provider is sold out.")
    return note
