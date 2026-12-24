"""P117 / P118 (Brain #2027, #2028): fail closed for buying, keep planning information, label the two clocks.

Additive display fields only. Ranking, quote math, quote_id and receipts are not read or changed here.

- actionable: False when no ranked (or stale) row is fresh (price <= data_age.DEGRADED_HOURS old and dated);
  actionable_reason says why. recommended_rate is the rank-1 rate_id only when that row is fresh and not known
  sold out; otherwise null.
- planning_range: an UNORDERED min-max band of the last-known prices (stale_prices plus any degraded ranked rows),
  with oldest/newest price age, so a planner can budget without reading a stale ranking as a quote.
- fresh_results / stale_reference: the ranked rows split into separate fields (fresh first), so fresh and stale rows
  are never interleaved in one price-sorted list for a caller that reads these fields.
- price_age_hours on rows: hours since THAT price was verified (same value as data_age_hours, distinctly named).
  feed_age_hours / feed_updated_at at top level: hours since the feed file was updated (the container's clock).
- price_age_at_job_end_hours = price_age_hours + job_hours, with the 48 h line comparison.
"""
from __future__ import annotations

from datetime import datetime

from . import data_age

FRESH_H = data_age.DEGRADED_HOURS


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _fresh(row: dict) -> bool:
    a = row.get("data_age_hours")
    return _num(a) and row.get("degraded") is False


def _known_sold_out(row: dict) -> bool:
    av = row.get("availability")
    if isinstance(av, dict) and av.get("in_stock") is False:
        return True
    return row.get("in_stock") is False


def availability_state(row: dict) -> str:
    """'available' / 'sold_out' only from a current claim; anything unknown reads 'unverified'."""
    av = row.get("availability")
    v = av.get("in_stock") if isinstance(av, dict) else row.get("in_stock")
    if v is True:
        return "available"
    if v is False:
        return "sold_out"
    return "unverified"


def _median(xs: list[float]):
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return None
    mid = n // 2
    return round(xs[mid] if n % 2 else (xs[mid - 1] + xs[mid]) / 2.0, 4)


def feed_clock_fields(feed: dict | None, served_at: str | None) -> dict:
    """feed_updated_at and feed_age_hours (served_at - feed_updated_at) on the reader's clock; null with a reason."""
    from .reader_clock_age import _parse
    raw = feed.get("feed_updated_at") if isinstance(feed, dict) else None
    out = {"feed_updated_at": raw if isinstance(raw, str) else None, "feed_age_hours": None,
           "feed_age_hours_null_reason": None}
    if not isinstance(raw, str) or not raw.strip():
        out["feed_age_hours_null_reason"] = "no_feed_updated_at"
        return out
    f = _parse(raw)
    s = _parse(served_at) if isinstance(served_at, str) else None
    if f is None:
        out["feed_age_hours_null_reason"] = "unparseable_feed_updated_at"
    elif s is None:
        out["feed_age_hours_null_reason"] = "no_served_at"
    elif (s - f).total_seconds() < 0:
        out["feed_age_hours_null_reason"] = "served_at_before_feed_updated_at"
    else:
        out["feed_age_hours"] = round((s - f).total_seconds() / 3600.0, 1)
    return out


def _job_end(age, job_hours):
    if not _num(age) or not _num(job_hours):
        return {"price_age_at_job_end_hours": None, "over_48h_by_job_end": None}
    end = round(age + job_hours, 1)
    return {"price_age_at_job_end_hours": end, "over_48h_by_job_end": (age + job_hours) > FRESH_H}


def annotate_estimate(out: dict, *, job_hours, gpus: int = 1, feed: dict | None = None) -> dict:
    """Add P117/P118 fields to an estimate_job_cost result (full, pre-brief). Mutates and returns out."""
    if not isinstance(out, dict) or out.get("error"):
        return out
    results = [r for r in (out.get("results") or []) if isinstance(r, dict)]
    stale = [r for r in (out.get("stale_prices") or []) if isinstance(r, dict)]
    jh = out.get("job_hours", job_hours)

    for r in results:
        r["price_age_hours"] = r.get("data_age_hours")
        r["availability_state"] = availability_state(r)
        r.update(_job_end(r.get("data_age_hours"), jh))
    for s in stale:
        s["price_age_hours"] = s.get("data_age_hours")

    fresh = [r for r in results if _fresh(r)]
    out["fresh_count"] = len(fresh)
    top = results[0] if results else None
    if fresh and top is not None and _fresh(top) and not _known_sold_out(top):
        out["actionable"] = True
        out["actionable_reason"] = None
        out["recommended_rate"] = top.get("rate_id")
    else:
        out["actionable"] = False
        if not results and stale:
            why = (f"no current price: all {len(stale)} matching tracked rate(s) are older than "
                   f"{data_age.CURRENT_MAX_HOURS} h (stale)")
        elif not results:
            why = "no ranked rate"
        elif not fresh:
            ages = [r.get("data_age_hours") for r in results if _num(r.get("data_age_hours"))]
            why = (f"no fresh price: all {len(results)} ranked rate(s) are degraded (price older than {FRESH_H} h"
                   + (f"; newest ranked price is {min(ages):.1f} h old" if ages else "") + ")")
        elif top is not None and not _fresh(top):
            why = "the rank-1 row is degraded; fresh rows are listed in fresh_results"
        else:
            why = "the rank-1 row is known sold out"
        unver = sum(1 for r in results if r.get("availability_state") == "unverified")
        if unver:
            why += f"; availability unverified on {unver} of {len(results)} ranked row(s)"
        out["actionable_reason"] = why + ". Not a purchase quote; re-check the vendor page before committing funds."
        out["recommended_rate"] = None

    out["fresh_results"] = [r.get("rate_id") for r in fresh]
    out["stale_reference"] = [r.get("rate_id") for r in results if not _fresh(r)] + [s.get("rate_id") for s in stale]

    band = []
    for r in results:
        if not _fresh(r) and _num(r.get("compute_subtotal_usd")):
            band.append((r, r["compute_subtotal_usd"], "compute_subtotal_usd"))
    for s in stale:
        if _num(s.get("price")) and _num(jh):
            band.append((s, round(s["price"] * jh * max(1, int(gpus or 1)), 4), "hourly_price_x_job_hours_x_gpus"))
    if band and not fresh:
        vals = [v for _, v, _ in band]
        ages = [x.get("data_age_hours") for x, _, _ in band if _num(x.get("data_age_hours"))]
        bases = sorted({b for _, _, b in band})
        out["planning_range"] = {
            "ordered": False,
            "basis": bases[0] if len(bases) == 1 else "mixed: " + ", ".join(bases),
            "min_usd": min(vals), "max_usd": max(vals), "median_usd": _median(vals),
            "count": len(band),
            "oldest_price_age_hours": max(ages) if ages else None,
            "newest_price_age_hours": min(ages) if ages else None,
            "rows": [{"rate_id": x.get("rate_id"), "vendor": x.get("vendor"), "gpu": x.get("gpu"),
                      "tier": x.get("tier"), "usd": v, "price_age_hours": x.get("data_age_hours"),
                      "degraded": x.get("degraded"), "stale": x.get("stale")} for x, v, _ in band],
            "note": ("Unordered last-known band for budgeting only; not ranked and not a quote. Stale prices may set a "
                     "budget ceiling, never authorize a purchase. Re-check live before committing funds."),
        }
    else:
        out["planning_range"] = None
    out.update(feed_clock_fields(feed, out.get("served_at")))
    out["price_age_basis"] = "price_age_hours = hours since that row's price was verified; feed_age_hours = hours since feed_updated_at"
    return out


BRIEF_RANGE_KEYS = ("ordered", "basis", "min_usd", "max_usd", "median_usd", "count",
                    "oldest_price_age_hours", "newest_price_age_hours", "note")


def brief_estimate(brief: dict, full: dict) -> dict:
    """Brief keeps the decision fields and the compact band (no per-row band list)."""
    for k in ("actionable", "actionable_reason", "recommended_rate", "fresh_count",
              "feed_updated_at", "feed_age_hours", "feed_age_hours_null_reason"):
        if k in full:
            brief[k] = full[k]
    pr = full.get("planning_range")
    brief["planning_range"] = ({k: pr[k] for k in BRIEF_RANGE_KEYS if k != "note"} if isinstance(pr, dict) else None)
    if isinstance(pr, dict):
        brief["planning_range"]["note"] = "Unordered last-known band for budgeting only; not a quote."
    # Brief rows are unchanged: existing brief-contract tests pin the estimate brief row key set, and the row's
    # verified_at stays in brief. Per-row price_age_hours is added to full-mode rows only.
    return brief
