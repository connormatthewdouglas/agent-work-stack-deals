"""Per-row data-age flags (T37): data_age_hours, degraded, stale, plus an optional max_data_age_hours filter.

Age is measured from the row's verified_at (when its price was last parsed from the vendor page), falling back to
checked_at. degraded = older than DEGRADED_HOURS (the daily refresh missed at least one run); stale = older than
gpu.STALE_DAYS (such rows are normally held out at build time, so a stale row here means the published data is old).
A row with no parseable timestamp is flagged stale with data_age_hours null and never passes a max-age filter.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

from .gpu import STALE_DAYS

DEGRADED_HOURS = 48
STALE_HOURS = STALE_DAYS * 24


def _ts(row: dict) -> datetime | None:
    for k in ("verified_at", "checked_at"):
        v = row.get(k)
        if isinstance(v, str) and v:
            try:
                dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
            except ValueError:
                continue
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


def _clock(now: datetime | None = None) -> datetime:
    """Wall clock, or LW_AVAIL_NOW when a test or a rebuild pins the feed's build time. Always UTC."""
    if now is not None:
        return now
    v = os.environ.get("LW_AVAIL_NOW")
    if v:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def exact_age_hours(row: dict, now: datetime | None = None) -> float | None:
    """Unrounded age in hours (None when the row has no parseable timestamp). Every threshold comparison
    (degraded > 48 h, stale > 7 d, max_data_age_hours, the 168 h cut) uses this, matching the page JavaScript,
    which compares (now - verified_at) / 3600000 directly. Comparing the 0.1 h rounded display value instead
    moved each cutoff by up to 0.05 h (3 min)."""
    now = _clock(now)
    ts = _ts(row)
    if ts is None:
        return None
    return max(0.0, (now - ts).total_seconds() / 3600)


def age_fields(row: dict, now: datetime | None = None) -> dict:
    exact = exact_age_hours(row, now)
    if exact is None:
        return {"data_age_hours": None, "degraded": True, "stale": True}
    h = round(exact, 1)  # display only
    return {"data_age_hours": h, "degraded": exact > DEGRADED_HOURS, "stale": exact > STALE_HOURS}


def validate_max_age(max_data_age_hours) -> float | None:
    if max_data_age_hours is None:
        return None
    if isinstance(max_data_age_hours, bool) or not isinstance(max_data_age_hours, (int, float)) or max_data_age_hours <= 0:
        raise ValueError("max_data_age_hours must be a number > 0")
    return float(max_data_age_hours)


def too_old(row: dict, max_h: float | None, now: datetime | None = None) -> bool:
    if max_h is None:
        return False
    a = exact_age_hours(row, now)
    return a is None or a > max_h


# Gauge re28: current recommendations never rank a price older than this unless max_data_age_hours says otherwise.
CURRENT_MAX_HOURS = STALE_HOURS


def stale_label(row: dict, now: datetime | None = None) -> str:
    h = age_fields(row, now)["data_age_hours"]
    return "stale price (check time unknown)" if h is None else f"stale price ({h / 24:.0f} days old)"


def split_current(rows: list, max_h: float | None, now: datetime | None = None, get=lambda r: r) -> tuple[list, list]:
    """(current, stale). Default limit CURRENT_MAX_HOURS (168 h); an explicit max_data_age_hours replaces it."""
    lim = CURRENT_MAX_HOURS if max_h is None else max_h
    cur, old = [], []
    for r in rows:
        (old if too_old(get(r), lim, now) else cur).append(r)
    return cur, old


def stale_view(row: dict, now: datetime | None = None, price_key: str = "hourly_equiv_usd") -> dict:
    from .ids import rate_id
    return {"rate_id": rate_id(row), "vendor": row.get("advertiser") or row.get("vendor"), "gpu": row.get("gpu"),
            "vram_gb": row.get("vram_gb"), "tier": row.get("tier"), "price": row.get(price_key),
            "source_url": row.get("source_url"), "verified_at": row.get("verified_at"),
            **age_fields(row, now), "label": stale_label(row, now)}


def stale_option(o: dict, now: datetime | None = None) -> dict:
    keys = ("rate_id", "vendor", "plan", "monthly_cost_usd", "calc", "source_url", "checked_at", "verified_at")
    return {**{k: o.get(k) for k in keys if k in o}, **age_fields(o, now), "label": stale_label(o, now)}


def all_stale_note(n: int) -> str:
    return (f"All {n} tracked GPU prices that match are older than {CURRENT_MAX_HOURS} h (stale), so no current cheapest is "
            "named; see stale_prices, or pass max_data_age_hours to rank them anyway.")


def lead_key(row: dict, now: datetime | None = None, prefer_on_demand: bool = False, max_h: float | None = None) -> tuple:
    """Shared ranking rule (compare_gpu_prices, estimate_job_cost, stack GPU options): by default a degraded
    (> DEGRADED_HOURS), stale or undated row sorts after every fresh row, so it is shown and flagged but never ranked
    first while a fresh row exists. An explicit max_data_age_hours (max_h) is the caller's documented "rank them
    anyway" override, so age is then not a lead criterion. With prefer_on_demand, fresh on-demand rows lead the fresh
    rows (compare_gpu_prices' MCP default on_demand_only=true)."""
    deg = age_fields(row, now)["degraded"] and max_h is None
    if not prefer_on_demand:
        return (deg,)
    from .deals import tier_class
    return (deg, tier_class(row) != "on-demand")


def degraded_note(rows: list, now: datetime | None = None, get=lambda r: r, max_h: float | None = None) -> tuple[bool, str]:
    """(stale_fallback, summary note) for a ranked list sorted with lead_key. stale_fallback is True only when no fresh
    row exists, so the top row is itself degraded; the note says so instead of presenting it as a current price."""
    if not rows or max_h is not None:
        return False, ""
    flags = [age_fields(get(r), now)["degraded"] for r in rows]
    n = sum(flags)
    if not n:
        return False, ""
    if n == len(rows):
        return True, (f" STALE FALLBACK: no fresh price; all {n} ranked rate(s) are degraded (price older than "
                      f"{DEGRADED_HOURS} h), so the top row is not a current price. Confirm on the vendor page.")
    return False, (f" {n} degraded rate(s) (price older than {DEGRADED_HOURS} h) are shown after fresh rates and never "
                   "ranked first.")
