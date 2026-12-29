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


AVAILABLE_DEFINITION = (
    "available means a passing live stock probe returned in_stock=true within the offer's claim freshness window "
    "(max_age_hours) with no active provider outage; never-probed offers have stock_probe_state='not_checked' "
    "(not failed and not usable), and expired or failed probes are unverified."
)


def availability_state(row: dict) -> str:
    """'available' / 'sold_out' only from a current claim; anything unknown reads 'unverified'."""
    av = row.get("availability")
    v = av.get("in_stock") if isinstance(av, dict) else row.get("in_stock")
    if v is True:
        return "available"
    if v is False:
        return "sold_out"
    return "unverified"


def stock_probe_state(row: dict) -> str:
    """P113 (Brain #2003): distinct state separating never-probed ('not_checked') from failed, stale, and usable.

    Values: 'available' | 'sold_out' | 'probe_failed' | 'stale' | 'not_checked'.
    """
    av = row.get("availability") if isinstance(row.get("availability"), dict) else {}
    in_stock = av.get("in_stock") if av else row.get("in_stock")
    if in_stock is False:
        return "sold_out"
    if row.get("provider_outage_ref"):
        return "probe_failed"
    fr = row.get("failure_reason") if row.get("failure_reason") is not None else av.get("failure_reason")
    ar = av.get("availability_reason")
    if fr == "sold_out":
        return "sold_out"
    if (isinstance(fr, str) and fr.strip()) or (isinstance(ar, str) and ar.startswith("check_failed")):
        return "probe_failed"
    if in_stock is True:
        return "available"
    if av.get("last_known_in_stock") is False:
        return "sold_out"
    if (av.get("availability_stale") is True
            or av.get("last_known_outside_window") is True
            or row.get("stock_read_state") == "read_expired"
            or av.get("stock_read_at")
            or av.get("checked_at")
            or av.get("last_known_at")):
        return "stale"
    return "not_checked"


def _is_rentable_now(row: dict) -> bool:
    """P112 (Brain #2002, #2123): fresh price + confirmed live in_stock=True + no active provider outage."""
    return (
        _fresh(row)
        and availability_state(row) == "available"
        and not row.get("provider_outage_ref")
        and not _known_sold_out(row)
    )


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


NO_CONFIRMED_RENTABLE = "no_confirmed_rentable_option"
NO_CONFIRMED_RENTABLE_WITHIN = "no_confirmed_rentable_option_within_budget"


def _budget_verdict_actionable(out: dict, results: list) -> None:
    """budget_verdict must not say "within" unless a confirmed rentable_now option backs it.

    With cost_cap_usd given and actionable False (no confirmed rentable_now row is ranked first), a "within" or
    legacy "unresolved" top-level verdict becomes null with budget_verdict_null_reason
    "no_confirmed_rentable_option": unverified rows are price references only. "over" is kept only when every
    returned option's compute subtotal alone strictly exceeds the cap (the lower bound holds for unverified rows
    too); any other "over" also becomes null. With actionable True the verdict is judged on the rank-1 row, which
    is rentable_now; a "within" is kept only if some rentable_now row's own judged total is within the cap,
    otherwise it becomes null with "no_confirmed_rentable_option_within_budget". Without a budget, with no
    returned rows, or when the verdict is already null, nothing changes. Ranking, rows and quote math are untouched.
    """
    from . import true_cost as TC
    budget = out.get("cost_cap_usd")
    if not _num(budget) or not results or "actionable" not in out:
        return
    verdict = out.get("budget_verdict")
    if verdict is None:
        return
    if out.get("actionable") is False:
        if verdict == "over" and TC.compute_lower_bound_over(results, budget):
            return
        if verdict not in ("within", "unresolved", "over"):
            return
        reason = NO_CONFIRMED_RENTABLE
    elif out.get("actionable") is True and verdict == "within":
        rentable = [r for r in results if _is_rentable_now(r)]
        if any(r.get("budget_verdict") == "within" for r in rentable):
            return
        if not rentable or not any("budget_verdict" in r for r in rentable):
            # True-cost fields were not attached (legacy path judges the compute floor of the rank-1 rentable row).
            lead = results[0]
            floor = lead.get("compute_subtotal_usd")
            if _is_rentable_now(lead) and _num(floor) and TC.verdict(floor, budget) == "within":
                return
        reason = NO_CONFIRMED_RENTABLE_WITHIN
    else:
        return
    out["budget_verdict"] = None
    out["budget_verdict_null_reason"] = reason
    out.pop("budget_verdict_missing_fields", None)


OVER_BUDGET_REASON = "budget_verdict_over"
JUDGED_OVER_OPTION_WITHIN = "judged_option_over_cap_other_returned_option_within_cap"


def _over_budget_not_go_ahead(out: dict, results: list) -> None:
    """Astra Phase 2 (Review.md, "Three decisions an agent can get wrong: Budget").

    A hard cap must not be presented as a go-ahead: when the top-level budget_verdict is "over", actionable is
    False, with actionable_reason naming the cap, the judged total and the gap, and next_step saying what to do.
    budget_verdict itself stays "over". recommended_rate is kept as the price reference it already was (the
    rank-1 row), and ranking, rows, quote_id and receipts are untouched. Without a budget, or when the verdict is
    "within", "unresolved", "partial" or null, nothing changes. When actionable was already False for a stock
    reason, that reason is kept and the over-budget sentence is appended.
    """
    if out.get("budget_verdict") != "over" or "actionable" not in out:
        return
    budget = out.get("cost_cap_usd")
    if not _num(budget):
        budget = out.get("budget_usd")
    lead = None
    rid = out.get("budget_verdict_rate_id") or out.get("recommended_rate")
    for r in results:
        if rid is not None and r.get("rate_id") == rid:
            lead = r
            break
    if lead is None and results:
        lead = results[0]
    total = out.get("budget_judged_total_usd")
    basis = out.get("budget_judged_basis")
    if not _num(total) and isinstance(lead, dict):
        total = lead.get("budget_judged_total_usd")
        basis = lead.get("budget_judged_basis")
    if not _num(total) and isinstance(lead, dict):
        wc = lead.get("worst_case_compute_usd")
        if _num(wc) and _num(budget) and wc > budget:
            total, basis = wc, "worst_case_compute_usd"
        elif _num(lead.get("compute_subtotal_usd")):
            total, basis = lead.get("compute_subtotal_usd"), "compute_subtotal_usd"
    who = ""
    if isinstance(lead, dict):
        who = " ".join(str(x) for x in (lead.get("vendor") or lead.get("advertiser"), lead.get("gpu")) if x)
    parts = ["budget_verdict is over"]
    if _num(budget):
        parts[0] += f": cost_cap_usd {budget:g}"
    if _num(total):
        parts.append(f"the judged option{(' ' + who) if who else ''} costs {total:g}"
                     + (f" ({basis})" if isinstance(basis, str) and basis else ""))
    sentence = "; ".join(parts)
    gap = None
    if _num(total) and _num(budget) and total > budget:
        gap = round(total - budget, 4)
        sentence += f", {gap:g} over the cap"
    sentence += ". Not a go-ahead: an over-budget option is not an actionable recommendation under a hard cap."
    if out.get("actionable") is True:
        out["actionable"] = False
        out["actionable_reason"] = sentence + " Not a purchase quote; re-check the vendor page before committing funds."
    elif out.get("actionable") is False:
        prev = out.get("actionable_reason")
        if isinstance(prev, str) and "budget_verdict is over" not in prev:
            out["actionable_reason"] = prev.rstrip() + " Also " + sentence
        elif not prev:
            out["actionable_reason"] = sentence
    else:
        return
    step = "Do not treat this as within budget."
    if gap is not None:
        step += f" Raise cost_cap_usd by at least {gap:g}"
    else:
        step += " Raise cost_cap_usd"
    cheaper = []
    if _num(budget):
        for r in results:
            c = r.get("compute_subtotal_usd")
            if _num(c) and c <= budget and r is not lead:
                cheaper.append(r)
    if cheaper:
        c0 = min(cheaper, key=lambda r: r["compute_subtotal_usd"])
        name = " ".join(str(x) for x in (c0.get("vendor") or c0.get("advertiser"), c0.get("gpu")) if x)
        step += (f", or check the cheaper listed option {name} at {c0['compute_subtotal_usd']:g}"
                 " (compute subtotal; its stock may be unverified, so confirm stock before relying on it)")
    else:
        step += ", or shorten the job or reduce the GPU count"
    out["actionable_reason"] = (out.get("actionable_reason") or "").rstrip() + " Next step: " + step + "."


def _over_without_lower_bound_fails_closed(out: dict, results: list) -> None:
    """Re-apply the lower-bound rule to an "over" verdict once the over-budget rule has made the answer not actionable.

    _budget_verdict_actionable runs while actionable can still be True (a confirmed rentable_now rank-1 row judged
    over its all-in total), so it leaves "over" in place. _over_budget_not_go_ahead then sets actionable False.
    If a returned option's compute subtotal alone does not strictly exceed the cap (for example a confirmed,
    cheaper Lium secure row ranked below the on-demand lead), "over" is not a lower bound for the returned
    options, so the final verdict becomes null. The reason is
    "judged_option_over_cap_other_returned_option_within_cap" when a returned option within the cap is confirmed
    rentable_now, otherwise "no_confirmed_rentable_option". The actionable_reason lead sentence is reworded to
    match the null verdict. When every
    returned option's compute alone exceeds the cap, "over" stays. Ranking, rows and recommended_rate are untouched.
    """
    from . import true_cost as TC
    if out.get("budget_verdict") != "over" or out.get("actionable") is not False or not results:
        return
    budget = out.get("cost_cap_usd")
    if not _num(budget):
        budget = out.get("budget_usd")
    if not _num(budget) or TC.compute_lower_bound_over(results, budget):
        return
    within = [r for r in results if _num(r.get("compute_subtotal_usd"))
              and not TC.compute_lower_bound_over([r], budget)]
    confirmed_within = any(_is_rentable_now(r) and r.get("serves_requested_gpus") is not False for r in within)
    out["budget_verdict"] = None
    out["budget_verdict_null_reason"] = (JUDGED_OVER_OPTION_WITHIN if confirmed_within
                                        else NO_CONFIRMED_RENTABLE)
    out.pop("budget_verdict_missing_fields", None)
    reason = out.get("actionable_reason")
    if isinstance(reason, str) and reason.startswith("budget_verdict is over"):
        out["actionable_reason"] = ("budget_verdict is null (" + out["budget_verdict_null_reason"] + ")"
                                   + reason[len("budget_verdict is over"):])


def _block_over_cap_recommendation(out: dict, results: list) -> None:
    """Guard the selected rate independently of cheaper, unverified alternates.

    The all-in verdict can be null when the vendor omits billing data. Keep
    that uncertainty and the quote intact. A known compute floor exceeding
    the cap still disqualifies the recommendation, for every result limit.
    """
    if out.get("actionable") is not True or not results:
        return
    from . import true_cost as TC
    cap = out.get("cost_cap_usd")
    rid = out.get("recommended_rate") or out.get("budget_verdict_rate_id")
    lead = next((row for row in results if row.get("rate_id") == rid), None) if rid else results[0]
    if lead is None or not TC.compute_lower_bound_over([lead], cap):
        return
    out["actionable"] = False
    out["actionable_reason"] = (
        f"The recommended rate costs at least ${lead['compute_subtotal_usd']:.2f} for compute alone, "
        f"above the ${cap:.2f} cap. Confirm another option within budget or reduce the workload."
    )


def annotate_estimate(out: dict, *, job_hours, gpus: int = 1, feed: dict | None = None) -> dict:
    """Add P117/P118 fields to an estimate_job_cost result (full, pre-brief). Mutates and returns out."""
    if not isinstance(out, dict) or out.get("error"):
        return out
    results = [r for r in (out.get("results") or []) if isinstance(r, dict)]
    stale = [r for r in (out.get("stale_prices") or []) if isinstance(r, dict)]
    jh = out.get("job_hours", job_hours)

    from .stock_age import stock_age_fields as _stock_age_fields
    for r in results:
        r["price_age_hours"] = r.get("data_age_hours")
        r["availability_state"] = availability_state(r)
        if "stock_age_hours" not in r:
            r.update(_stock_age_fields(r.get("availability")))
        r["stock_probe_state"] = stock_probe_state(r)
        r.update(_job_end(r.get("data_age_hours"), jh))
    for s in stale:
        s["price_age_hours"] = s.get("data_age_hours")

    fresh = [r for r in results if _fresh(r)]
    rentable = [r for r in results if _is_rentable_now(r)]
    unverified_rows = [r for r in results if not _is_rentable_now(r) and r.get("availability_state") != "sold_out"]
    out["fresh_count"] = len(fresh)
    out["rentable_now"] = rentable
    out["unverified"] = unverified_rows
    out["rentable_now_count"] = len(rentable)
    out["unverified_count"] = len(unverified_rows)
    out["available_definition"] = AVAILABLE_DEFINITION

    top = results[0] if results else None
    if rentable and top is not None and _is_rentable_now(top):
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
        elif top is not None and _known_sold_out(top):
            why = "the rank-1 row is known sold out"
        elif top is not None and top.get("provider_outage_ref"):
            why = f"no rentable_now option: rank-1 row is under active provider outage ({top['provider_outage_ref']})"
        else:
            n_out = sum(1 for r in results if r.get("provider_outage_ref"))
            n_nc = sum(1 for r in results if r.get("stock_probe_state") == "not_checked")
            n_st = sum(1 for r in results if r.get("stock_probe_state") == "stale")
            n_pf = sum(1 for r in results if r.get("stock_probe_state") == "probe_failed" and not r.get("provider_outage_ref"))
            parts = []
            if n_out:
                parts.append(f"{n_out} active outage")
            if n_pf:
                parts.append(f"{n_pf} probe failed")
            if n_st:
                parts.append(f"{n_st} expired stock check")
            if n_nc:
                parts.append(f"{n_nc} not_checked")
            detail = f" ({', '.join(parts)})" if parts else ""
            why = (f"no rentable_now option: 0 of {len(results)} ranked row(s) have a fresh confirmed in-stock check"
                   f"{detail}; unverified rows are price references only")
        unver = sum(1 for r in results if r.get("availability_state") == "unverified")
        if unver and "unverified" not in why:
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
    _budget_verdict_actionable(out, results)
    # Astra Phase 2: runs AFTER the fail-closed verdict rule above, so an "over" verdict is never re-judged
    # into null just because the over-budget answer is no longer actionable.
    _over_budget_not_go_ahead(out, results)
    _over_without_lower_bound_fails_closed(out, results)
    _block_over_cap_recommendation(out, results)
    out.update(feed_clock_fields(feed, out.get("served_at")))
    out["price_age_basis"] = "price_age_hours = hours since that row's price was verified; feed_age_hours = hours since feed_updated_at"
    return out


BRIEF_RANGE_KEYS = ("ordered", "basis", "min_usd", "max_usd", "median_usd", "count",
                    "oldest_price_age_hours", "newest_price_age_hours", "note")


# Brief keeps every cheaper-ranked-lower / cheaper-excluded entry (same rate_id, compute_subtotal_usd and reason, same
# order) but only rate_id, compute_subtotal_usd and reason: on a wide feed the full entries (vendor, gpu, tier, tier_class, tracked_url) pushed
# the brief growth from these fields past its bound. The dropped fields are declared in brief_trimmed, never silent.
BRIEF_MARKER_ENTRY_KEYS = ("rate_id", "compute_subtotal_usd", "reason")


def _brief_marker_entry(e):
    if not isinstance(e, dict):
        return e, []
    return {k: e[k] for k in BRIEF_MARKER_ENTRY_KEYS if k in e}, [k for k in e if k not in BRIEF_MARKER_ENTRY_KEYS]


def _brief_ranking_markers(brief: dict) -> None:
    dropped: list = []
    trimmed = 0

    def _condense(lst):
        nonlocal trimmed
        out = []
        for e in lst:
            m, extra = _brief_marker_entry(e)
            if extra:
                trimmed += 1
                dropped.extend(k for k in extra if k not in dropped)
            out.append(m)
        return out

    rb = brief.get("ranking_basis")
    if isinstance(rb, dict) and isinstance(rb.get("cheaper_ranked_lower"), list):
        rb["cheaper_ranked_lower"] = _condense(rb["cheaper_ranked_lower"])
    if isinstance(brief.get("cheaper_excluded"), list):
        brief["cheaper_excluded"] = _condense(brief["cheaper_excluded"])
    if trimmed:
        info = brief.get("brief_trimmed") if isinstance(brief.get("brief_trimmed"), dict) else {}
        info["ranking_marker_fields_omitted"] = {
            "entries": trimmed, "fields": dropped, "kept_fields": list(BRIEF_MARKER_ENTRY_KEYS),
            "see": "mode=full (same arguments)",
        }
        brief["brief_trimmed"] = info


def brief_estimate(brief: dict, full: dict) -> dict:
    """Brief keeps the decision fields and the compact band (no per-row band list)."""
    for k in ("actionable", "actionable_reason", "recommended_rate", "fresh_count",
              "rentable_now_count", "unverified_count", "available_definition",
              "feed_updated_at", "feed_age_hours", "feed_age_hours_null_reason"):
        if k in full:
            brief[k] = full[k]
    # The null reason travels with a null budget_verdict in brief only when no confirmed rentable_now option backs
    # the verdict; other null reasons stay full-mode only, as before.
    if full.get("budget_verdict_null_reason") in (NO_CONFIRMED_RENTABLE, NO_CONFIRMED_RENTABLE_WITHIN,
                                                 JUDGED_OVER_OPTION_WITHIN):
        brief["budget_verdict_null_reason"] = full["budget_verdict_null_reason"]
    for k in ("unknown_count", "unknown_recoverable_count", "unknown_unrecoverable_count",
              "ranking_basis", "cheaper_excluded"):
        if k in full:
            brief[k] = full[k]
    _brief_ranking_markers(brief)
    pr = full.get("planning_range")
    brief["planning_range"] = ({k: pr[k] for k in BRIEF_RANGE_KEYS if k != "note"} if isinstance(pr, dict) else None)
    if isinstance(pr, dict):
        brief["planning_range"]["note"] = "Unordered last-known band for budgeting only; not a quote."
    # Brief rows are unchanged: existing brief-contract tests pin the estimate brief row key set, and the row's
    # verified_at stays in brief. Per-row price_age_hours is added to full-mode rows only.
    return brief
