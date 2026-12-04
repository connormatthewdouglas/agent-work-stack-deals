"""P87 (marxsignal, Colony 2e258e4b): last good stock value and last attempt time, beside an unusable read.

Additive display fields. Ranking, TTLs and stale_guard do not read them. Availability objects are not modified,
and checked_at keeps its existing meaning (the time of the current stock read or attempt).

  last_attempt_at             newest stock attempt on the row: availability checked_at, last_check_at or
                              probe_attempted_at (else the 7-day window's last_check_at). Null when no attempt is recorded.
  last_usable_read_at         time of the newest usable stock read (in_stock true/false): the current read when
                              it is usable, otherwise last_known_at. Null when no usable read was ever recorded.
                              last_attempt_at newer than last_usable_read_at means the newest attempt was unusable.
  last_known_stock            "in_stock" / "out_of_stock" from the last usable read, only while the current read is
                              not usable. Never taken from a type-wide hint, a failure, or a guess.
  last_known_stock_read_at    when that value was read (availability.last_known_at).
  last_known_stock_age_hours  clock minus last_known_stock_read_at (feed: at feed_updated_at; tools: at call time).
  last_known_stock_stale      True when that age exceeds the row's max age (availability max_age_hours, default 8 h).
                              A stale last_known_stock is history, not a current stock claim. It is never current.
  last_known_stock_reason     null when a value is given; otherwise current_read_usable,
                              no_prior_usable_read_recorded or no_stock_attempt_recorded.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .data_age import _clock
from .stock_age import _parse_ts

FEED_KEYS = (
    "last_attempt_at",
    "last_usable_read_at",
    "last_known_stock",
    "last_known_stock_read_at",
    "last_known_stock_age_hours",
    "last_known_stock_stale",
    "last_known_stock_reason",
)

_DEFAULT_MAX_AGE_H = 8.0
_ATTEMPT_KEYS = ("checked_at", "last_check_at", "probe_attempted_at")


def _z(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clock_utc(now) -> datetime:
    if isinstance(now, str) and now.strip():
        ts = _parse_ts(now)
        if ts is not None:
            return ts
    clock = _clock(now if not isinstance(now, str) else None)
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=timezone.utc)
    return clock.astimezone(timezone.utc)


def _av(src: dict | None) -> dict:
    from .stock_read_state import _availability
    return _availability(src)


def _max_age_h(av: dict) -> float:
    for k in ("last_known_max_age_hours", "max_age_hours"):
        v = av.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            return float(v)
    return _DEFAULT_MAX_AGE_H


def last_known_stock_fields(src: dict | None, now: datetime | str | None = None) -> dict:
    """Safe to call with None. Never invents a value or a time."""
    av = _av(src)
    clock = _clock_utc(now)
    attempts = [t for t in (_parse_ts(av.get(k)) for k in _ATTEMPT_KEYS) if t is not None]
    if not attempts:
        # Scout's 7-day window records the newest check even when the row carries no stock object time.
        from .stock_read_state import _availability_rate_7d
        win = _availability_rate_7d(src) or {}
        attempts = [t for t in (_parse_ts(win.get("last_check_at")),) if t is not None]
    last_attempt = _z(max(attempts)) if attempts else None

    out = {
        "last_attempt_at": last_attempt,
        "last_usable_read_at": None,
        "last_known_stock": None,
        "last_known_stock_read_at": None,
        "last_known_stock_age_hours": None,
        "last_known_stock_stale": None,
        "last_known_stock_reason": None,
    }
    cur = av.get("in_stock")
    if isinstance(cur, bool):
        ts = _parse_ts(av.get("stock_read_at")) or _parse_ts(av.get("checked_at"))
        out["last_usable_read_at"] = _z(ts) if ts else None
        out["last_known_stock_reason"] = "current_read_usable"
        return out

    v, t = av.get("last_known_in_stock"), _parse_ts(av.get("last_known_at"))
    if isinstance(v, bool) and t is not None:
        age = round(max(0.0, (clock - t).total_seconds() / 3600.0), 1)
        out.update({
            "last_usable_read_at": _z(t),
            "last_known_stock": "in_stock" if v else "out_of_stock",
            "last_known_stock_read_at": _z(t),
            "last_known_stock_age_hours": age,
            "last_known_stock_stale": age > _max_age_h(av),
        })
        return out
    out["last_known_stock_reason"] = (
        "no_prior_usable_read_recorded" if last_attempt else "no_stock_attempt_recorded"
    )
    return out
