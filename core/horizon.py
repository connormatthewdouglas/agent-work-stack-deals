"""P69: classify call-time-available rows against a consumer job window.

The call-time stale guard is unchanged. This only compares a row's
availability_expires_at to optional needed_from / needed_until instants.
A typo is never accepted as a time. Missing expiry is not invented and is
not evidence past the horizon.
"""
from __future__ import annotations

from datetime import datetime, timezone

from . import arg_hints

VALID_PAST = "valid_past_horizon"
EXPIRES_BEFORE = "expires_before_horizon"
NO_EXPIRY = "no_expiry"

EXAMPLE = 'find_available_gpus(gpu="H100", needed_until="2026-11-25T21:00:00Z")'


def parse_needed(name: str, value) -> datetime | None:
    """Parse an optional ISO-8601 datetime. None/blank stays unset; a typo or non-string is invalid_argument."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    if isinstance(value, str) and not value.strip():
        return None
    if not isinstance(value, str):
        _bad(name)
    text = value.strip()
    if "T" not in text:
        _bad(name)
    from .deals import _parse_dt
    dt = _parse_dt(text)
    if dt is None:
        _bad(name)
    return dt.astimezone(timezone.utc)


def _bad(name: str) -> None:
    from .deals import DealError
    raise DealError(
        "invalid_argument",
        arg_hints.format_hint(
            f"{name} must be an ISO-8601 datetime in UTC (e.g. 2026-11-25T21:00:00Z)",
            example=EXAMPLE,
        ),
    )


def validate_window(needed_from, needed_until):
    start = parse_needed("needed_from", needed_from)
    finish = parse_needed("needed_until", needed_until)
    if start is not None and finish is not None and start > finish:
        from .deals import DealError
        raise DealError(
            "invalid_argument",
            arg_hints.format_hint(
                "needed_from must be at or before needed_until",
                example=EXAMPLE,
            ),
        )
    return start, finish


def _expires(row: dict):
    from .deals import _parse_dt
    return _parse_dt(row.get("availability_expires_at") or "")


def classify(row: dict, *, needed_from: datetime | None, needed_until: datetime | None) -> dict:
    """Flags and a mutually exclusive bucket for one call-time-available row.

    The bucket is read against needed_until when that is set, otherwise against
    needed_from. valid_past_horizon is the only bucket that is evidence for the
    job window without a mid-flight re-check.
    """
    exp = _expires(row)
    horizon = needed_until if needed_until is not None else needed_from
    out = {"valid_at_call": True}
    if needed_from is not None:
        out["valid_past_start"] = bool(exp is not None and exp >= needed_from)
    if needed_until is not None:
        out["valid_past_finish"] = bool(exp is not None and exp >= needed_until)
    if horizon is None:
        return out
    if exp is None:
        out["horizon_bucket"] = NO_EXPIRY
    elif exp >= horizon:
        out["horizon_bucket"] = VALID_PAST
    else:
        out["horizon_bucket"] = EXPIRES_BEFORE
    return out


def annotate_available(available: list[dict], *, needed_from, needed_until, limit: int) -> dict:
    """Return horizon echo fields and split lists. Mutates each available row in place."""
    start, finish = needed_from, needed_until
    if start is None and finish is None:
        return {}
    from .deals import to_utc_z
    past, shorter, none = [], [], []
    for row in available:
        flags = classify(row, needed_from=start, needed_until=finish)
        row.update(flags)
        bucket = flags.get("horizon_bucket")
        if bucket == VALID_PAST:
            past.append(row)
        elif bucket == EXPIRES_BEFORE:
            shorter.append(row)
        else:
            none.append(row)
    extra = {
        "available_past_horizon": past[:limit],
        "available_expires_before_horizon": shorter[:limit],
        "available_no_expiry": none[:limit],
        "available_past_horizon_total": len(past),
        "available_expires_before_horizon_total": len(shorter),
        "available_no_expiry_total": len(none),
        "horizon_note": (
            "available is still the call-time stale-guard list. "
            "Only available_past_horizon is evidence for a job that needs the GPU "
            "through needed_until (or through needed_from, if no needed_until was given). "
            "available_expires_before_horizon is valid at call time but shorter than that horizon. "
            "A row with no availability_expires_at is not evidence past the horizon."
        ),
    }
    if start is not None:
        extra["needed_from"] = to_utc_z(start)
    if finish is not None:
        extra["needed_until"] = to_utc_z(finish)
    return extra
