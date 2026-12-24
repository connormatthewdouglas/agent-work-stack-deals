"""Dated replacement for "today" in titles, H1s and meta descriptions (Pulse SEO audit 2026-12-24, section 6.1).

A static page can freeze, so "today" in <title>/<h1>/<meta description> can become false. Use the UTC dates on which
the listed prices were checked instead, e.g. "prices checked Dec 14-15, 2026" (en dash between days).
"""
from __future__ import annotations

from datetime import datetime, timezone


def _day(raw) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        t = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def checked_range(rows, fallback: str | None = None) -> str:
    """'Dec 14\u201315, 2026' from the rows' verified_at (or checked_at); falls back to one stamp, else ''."""
    days = sorted({d.date() for r in rows if isinstance(r, dict)
                   for d in [_day(r.get("verified_at") or r.get("checked_at"))] if d is not None})
    if not days:
        d = _day(fallback)
        days = [d.date()] if d else []
    if not days:
        return ""
    a, b = days[0], days[-1]
    mon = lambda d: d.strftime("%b")
    if a == b:
        return f"{mon(a)} {a.day}, {a.year}"
    if (a.year, a.month) == (b.year, b.month):
        return f"{mon(a)} {a.day}\u2013{b.day}, {b.year}"
    if a.year == b.year:
        return f"{mon(a)} {a.day} \u2013 {mon(b)} {b.day}, {b.year}"
    return f"{mon(a)} {a.day}, {a.year} \u2013 {mon(b)} {b.day}, {b.year}"


def checked_phrase(rows, fallback: str | None = None) -> str:
    r = checked_range(rows, fallback)
    return f"prices checked {r}" if r else "prices checked on the dates shown"


def checked_range_short(rows, fallback: str | None = None) -> str:
    """Same range without the year, for <title> tags that must stay within 60 characters."""
    days = sorted({d.date() for r in rows if isinstance(r, dict)
                   for d in [_day(r.get("verified_at") or r.get("checked_at"))] if d is not None})
    if not days:
        d = _day(fallback)
        days = [d.date()] if d else []
    if not days:
        return ""
    a, b = days[0], days[-1]
    mon = lambda d: d.strftime("%b")
    if a == b:
        return f"{mon(a)} {a.day}"
    if (a.year, a.month) == (b.year, b.month):
        return f"{mon(a)} {a.day}\u2013{b.day}"
    return f"{mon(a)} {a.day} \u2013 {mon(b)} {b.day}"
