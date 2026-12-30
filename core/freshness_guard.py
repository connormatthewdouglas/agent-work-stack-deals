"""Freshness guard and stock-guard receipts beside stock_age_hours on find_available_gpus rows, plus caller cutoff.

(a) stock_guard_hours is the effective stock-claim guard the call-time stale guard enforces for that row:
    the claim's own recorded lifetime (max_age_hours, or the last firm claim's last_known_max_age_hours) when the
    row records one, otherwise the default 8 h (AVAIL_MAX_AGE_H). stock_guard_basis says which, and
    stock_guard_basis_source records whether the guard comes from vendor_claim, observed_recheck_gap, or default.
    Rows using the default 8 h guard carry guard_unproven_until with the last observed recheck gap (null with
    reason when none is recorded) and n_rechecks. Rows whose bound comes from recheck history carry
    stock_guard_sample_window (or null with reason when absent).
(b) last_seen_hours_ago is the age of the last stock read: the same value as stock_age_hours. It is null with
    last_seen_hours_ago_null_reason when the row has no stock read timestamp (never 0).
(c) max_stock_age_hours (optional) only narrows: a confirmed-available row whose last stock read is strictly older
    than the cutoff moves to unknown with reason caller_cutoff. A cutoff larger than the guard never promotes a
    stale, sold-out or unknown row. Omitted, nothing changes.
(d) Unknown-stock rows carry unknown_since (UTC Z timestamp or null with reason) and held_stale rows carry
    last_probe_failed_at and held_stale_until (event-driven until re-verified, or scheduled expiry when recorded).

Display fields never change ranking or the stale guard. No timestamp or recheck count is invented.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from .gpu_availability import AVAIL_MAX_AGE_H
from .stock_age import _parse_ts, stock_timestamp

BASIS_DEFAULT = "default_8h_guard"
BASIS_SHORTER = "shorter_claim_lifetime"
BASIS_LONGER = "longer_claim_lifetime"
BASIS_SOURCE_VENDOR = "vendor_claim"
BASIS_SOURCE_RECHECK = "observed_recheck_gap"
BASIS_SOURCE_DEFAULT = "default"
STOCK_GUARD_BASIS_SOURCES = (BASIS_SOURCE_VENDOR, BASIS_SOURCE_RECHECK, BASIS_SOURCE_DEFAULT, "policy")
NEVER_READ_REASON = "never_read"
CALLER_CUTOFF = "caller_cutoff"


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0 else None


def _iso_z(val) -> str | None:
    dt = _parse_ts(val)
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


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


def stock_guard_basis_source(av: dict | None, basis: str) -> str | None:
    """Provenance of stock_guard_hours. A recorded expiry whose origin is not stated stays unknown."""
    if isinstance(av, dict):
        raw_src = av.get("max_age_source")
        has_recorded = _num(av.get("max_age_hours")) is not None or _num(av.get("last_known_max_age_hours")) is not None
        if has_recorded:
            if raw_src in ("observed_recheck_gap", "recheck_history"):
                return BASIS_SOURCE_RECHECK
            if raw_src in ("provider", "vendor_claim"):
                return BASIS_SOURCE_VENDOR
            if raw_src == "policy" and basis != BASIS_DEFAULT:
                return "policy"
    if basis != BASIS_DEFAULT:
        return None
    return BASIS_SOURCE_DEFAULT


def _n_rechecks(av: dict | None, gap_s: float | None) -> int | None:
    if isinstance(av, dict):
        raw_n = av.get("n_rechecks")
        if isinstance(raw_n, int) and not isinstance(raw_n, bool) and raw_n >= 0:
            return raw_n
        if gap_s is not None and av.get("second_read_at"):
            return 1
    return None


def _sample_window(av: dict | None, source: str | None, n_rechecks: int | None) -> tuple[dict | None, str | None]:
    if source != BASIS_SOURCE_RECHECK:
        return None, None
    if isinstance(av, dict):
        win = av.get("recheck_sample_window")
        if isinstance(win, dict):
            frm, to = _iso_z(win.get("from")), _iso_z(win.get("to"))
            if frm and to:
                w_n = win.get("n_rechecks")
                count = w_n if isinstance(w_n, int) and not isinstance(w_n, bool) and w_n >= 0 else n_rechecks
                return {"from": frm, "to": to, "n_rechecks": count}, None
        frm, to = _iso_z(av.get("first_read_at")), _iso_z(av.get("second_read_at"))
        if frm and to:
            return {"from": frm, "to": to, "n_rechecks": n_rechecks}, None
    return None, "no_sample_window_recorded"


def guard_fields(av: dict | None, age_fields: dict) -> dict:
    """Additive stock-guard receipt fields. age_fields is stock_age.stock_age_fields(av, now)."""
    guard, basis = stock_guard(av)
    source = stock_guard_basis_source(av, basis)
    gap_s = _num(av.get("second_read_gap_s")) if isinstance(av, dict) else None
    n_rec = _n_rechecks(av, gap_s)
    age = age_fields.get("stock_age_hours")
    out: dict = {
        "stock_guard_hours": guard,
        "stock_guard_basis": basis,
        "stock_guard_basis_source": source,
        "last_seen_hours_ago": age,
    }
    if source is None:
        out["stock_guard_basis_source_null_reason"] = "claim_lifetime_source_not_recorded"
    if basis == BASIS_DEFAULT and source == BASIS_SOURCE_DEFAULT:
        unproven = {
            "last_observed_recheck_gap_seconds": gap_s,
            "last_observed_recheck_gap_null_reason": None if gap_s is not None else "no_recheck_gap_recorded",
            "n_rechecks": n_rec,
            "reason": "default_8h_guard_unproven_by_recheck_history",
        }
        if n_rec is None:
            unproven["n_rechecks_null_reason"] = "no_recheck_count_recorded"
        out["guard_unproven_until"] = unproven
    else:
        out["guard_unproven_until"] = None
    win, win_null_reason = _sample_window(av, source, n_rec)
    out["stock_guard_sample_window"] = win
    if win_null_reason is not None:
        out["stock_guard_sample_window_null_reason"] = win_null_reason
    if age is None:
        out["last_seen_hours_ago_null_reason"] = NEVER_READ_REASON
    return out


def held_stale_timing(held_entry: dict | None, av: dict | None) -> dict:
    """Receipt fields for held_stale rows: last_probe_failed_at and held_stale_until."""
    failed_at = None
    for container in (held_entry, av):
        if isinstance(container, dict):
            for key in ("last_probe_failed_at", "probe_failed_at"):
                ts = _iso_z(container.get(key))
                if ts:
                    failed_at = ts
                    break
        if failed_at:
            break
    until = None
    if isinstance(held_entry, dict):
        for key in ("held_stale_until", "hold_until"):
            ts = _iso_z(held_entry.get(key))
            if ts:
                until = ts
                break

    out: dict = {
        "last_probe_failed_at": failed_at,
        "held_stale_until": until,
        "held_stale_end_condition": "scheduled_expiry" if until else "reverified_price_check",
    }
    if failed_at is None:
        out["last_probe_failed_at_null_reason"] = "no_probe_failure_timestamp_recorded"
    if until is None:
        out["held_stale_until_null_reason"] = "event_driven_until_reverified"
    if isinstance(held_entry, dict) and "expired" in held_entry:
        out["held_stale_expired"] = bool(held_entry.get("expired"))
    return out


def unknown_timing_fields(item: dict, av: dict | None, *, held_entry: dict | None = None,
                          cutoff: float | None = None) -> dict:
    """Since when an unknown-stock row has been unknown (and held_stale timing when applicable)."""
    reason = item.get("reason")
    out: dict = {}
    since: str | None = None
    basis: str | None = None
    null_reason: str | None = None

    if reason == "held_stale":
        hs = held_stale_timing(held_entry, av)
        out.update(hs)
        if isinstance(held_entry, dict) and _iso_z(held_entry.get("held_since")):
            since, basis = _iso_z(held_entry.get("held_since")), "held_since"
        elif isinstance(av, dict) and _iso_z(av.get("unknown_since")):
            since, basis = _iso_z(av.get("unknown_since")), "recorded"
        else:
            null_reason = "held_stale_start_not_recorded"
    elif reason == "stale":
        exp = None
        if isinstance(av, dict):
            exp = _iso_z(av.get("availability_expires_at")) or _iso_z(av.get("last_known_expires_at"))
        if exp:
            since, basis = exp, "stock_claim_expired_at"
        else:
            ts, _ = stock_timestamp(av if isinstance(av, dict) else None)
            if ts is not None:
                guard_h, _ = stock_guard(av)
                since = (ts + timedelta(hours=guard_h)).astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
                basis = "stock_read_plus_guard_hours"
            else:
                null_reason = "no_stock_expiry_recorded"
    elif reason == CALLER_CUTOFF:
        ts, _ = stock_timestamp(av if isinstance(av, dict) else None)
        if ts is not None and cutoff is not None:
            since = (ts + timedelta(hours=cutoff)).astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
            basis = "caller_cutoff_elapsed_at"
        else:
            null_reason = "no_stock_read_timestamp_recorded"
    else:
        rec_since = _iso_z(av.get("unknown_since")) if isinstance(av, dict) else None
        if rec_since:
            since, basis = rec_since, "recorded"
        elif item.get("stock_read_state") == NEVER_READ_REASON or reason in ("no_signal", "no_source", "static_label"):
            null_reason = "never_had_firm_stock_read"
        else:
            null_reason = "unknown_start_not_recorded"

    out["unknown_since"] = since
    if since is not None:
        out["unknown_since_basis"] = basis
    else:
        out["unknown_since_null_reason"] = null_reason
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
        av = av_by_item.get(id(item))
        age = exact_age_hours(av, now)
        if age is not None and age > cutoff:
            item["reason"] = CALLER_CUTOFF
            item["in_stock"] = None  # unknown bucket never claims a live in_stock bool
            item["caller_cutoff_hours"] = cutoff
            item.update(unknown_timing_fields(item, av, cutoff=cutoff))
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
