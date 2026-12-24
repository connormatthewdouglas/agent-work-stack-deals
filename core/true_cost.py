"""True-cost job math for estimate_job_cost: billing-increment rounding, egress, storage, budget verdict.

Reads only verified numeric fields published on the feed:
  * vendor level: data["vendors"][i]["extras"]["true_cost"] (keys egress_usd_per_gb, egress_free_gb,
    egress_unit_note, storage_usd_per_gb_month, ephemeral_storage_included, billing_increment_seconds,
    min_billing_seconds, min_billing_usd, source_url, checked_at, evidence; optional caveats / notes);
  * rate level (row override, e.g. marketplace per-offer medians): storage_usd_per_gb_month / storage_cost,
    egress_usd_per_gb / inet_up_cost, billing_increment_seconds (alias billing_increment_sec).

Honesty rules: a missing or invalid verified field is never treated as 0. A component the caller did not ask for
(egress_gb / storage_gb omitted or 0) costs 0 by construction. A requested component without a verified rate is
null with a reason, and the all-in total is then null. budget_verdict is only "within" / "over" when the judged
total is fully known; otherwise it stays "unresolved" (no budget given) or is null with a reason (fail closed).
Monthly free egress allowances are NOT subtracted: they are shared across the account and month, so the job may
not have any left. Not subtracting can only overstate the cost, so "within" stays safe.
"""
from __future__ import annotations

import math
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP

MONTHLY_HOURS_DEFAULT = 730
INCREMENT_KEYS = ("billing_increment_seconds", "billing_increment_sec")

REASON_NO_VENDOR = "true_cost_not_published_for_vendor"
REASON_MISSING = "missing_true_cost_fields"


def _finite(v, *, positive=False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    if v < 0 or (positive and v <= 0):
        return None
    return float(v)


def _pick(src: dict | None, keys) -> tuple[float | None, str | None]:
    if not isinstance(src, dict):
        return None, None
    for k in keys:
        if k in src and src[k] is not None:
            return _finite(src[k]), k
    return None, None


def _pick_positive(src, keys):
    val, key = _pick(src, keys)
    if val is not None and val <= 0:
        return None, None
    return val, key


def vendor_true_cost_index(data: dict) -> dict:
    """vendor name -> extras.true_cost dict (only dict payloads)."""
    out = {}
    for v in (data or {}).get("vendors") or []:
        if not isinstance(v, dict):
            continue
        tc = (v.get("extras") or {}).get("true_cost") if isinstance(v.get("extras"), dict) else None
        if isinstance(tc, dict) and isinstance(v.get("vendor"), str):
            out[v["vendor"]] = tc
    return out


def _snap(seconds: Decimal) -> Decimal:
    """Remove float round-trip noise (e.g. 10/3600 h -> 10.000000000000002 s) so an exact boundary is not
    rounded up to the next increment. Real sub-microsecond remainders are far below any billing increment."""
    q = seconds.quantize(Decimal("0.000001"))
    return q if abs(seconds - q) < Decimal("0.000001") else seconds


def _ceil_to_increment(seconds: Decimal, inc: Decimal) -> Decimal:
    n = (seconds / inc).to_integral_value(rounding=ROUND_CEILING)
    return n * inc


def _money(x: Decimal) -> float:
    return float(x.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))


def _cents(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def resolve_fields(rate: dict, vendor_tc: dict | None) -> dict:
    """Merge rate-level overrides over vendor-level verified fields. Unknown stays None."""
    rate = rate if isinstance(rate, dict) else {}
    v = vendor_tc if isinstance(vendor_tc, dict) else {}
    inc, inc_key = _pick_positive(rate, INCREMENT_KEYS)
    inc_src = "rate" if inc is not None else None
    if inc is None:
        inc, inc_key = _pick_positive(v, INCREMENT_KEYS)
        inc_src = "vendor" if inc is not None else None
    eg, eg_key = _pick(rate, ("egress_usd_per_gb", "inet_up_cost"))
    eg_src = "rate" if eg is not None else None
    if eg is None:
        eg, eg_key = _pick(v, ("egress_usd_per_gb",))
        eg_src = "vendor" if eg is not None else None
    st, st_key = _pick(rate, ("storage_usd_per_gb_month", "storage_cost"))
    st_src = "rate" if st is not None else None
    if st is None:
        st, st_key = _pick(v, ("storage_usd_per_gb_month",))
        st_src = "vendor" if st is not None else None
    min_s = _finite(v.get("min_billing_seconds"))
    min_usd = _finite(v.get("min_billing_usd"))
    return {
        "vendor_published": bool(v),
        "billing_increment_seconds": inc, "billing_increment_source": inc_src, "billing_increment_key": inc_key,
        "min_billing_seconds": min_s, "min_billing_usd": min_usd,
        "egress_usd_per_gb": eg, "egress_source": eg_src, "egress_key": eg_key,
        "egress_free_gb": _finite(v.get("egress_free_gb")),
        "egress_unit_note": v.get("egress_unit_note") if isinstance(v.get("egress_unit_note"), str) else None,
        "storage_usd_per_gb_month": st, "storage_source": st_src, "storage_key": st_key,
        "source_url": v.get("source_url") if isinstance(v.get("source_url"), str) else None,
        "checked_at": v.get("checked_at") if isinstance(v.get("checked_at"), str) else None,
        "caveats": [c for c in (v.get("caveats") or []) if isinstance(c, str)] if isinstance(v.get("caveats"), list) else [],
    }


def true_cost_row(row: dict, rate: dict, vendor_tc: dict | None, *, job_hours: float, egress_gb: float,
                  storage_gb: float, monthly_hours: float = MONTHLY_HOURS_DEFAULT) -> dict:
    """Additive true-cost fields for one estimate_job_cost result row."""
    f = resolve_fields(rate, vendor_tc)
    missing: list[str] = []
    reasons: dict[str, str] = {}
    base_reason = REASON_MISSING if f["vendor_published"] else REASON_NO_VENDOR

    # Compute with billing-increment rounding and minimums.
    job_sec = _snap(Decimal(str(job_hours)) * Decimal(3600))
    inc = f["billing_increment_seconds"]
    compute_floor = row.get("compute_subtotal_usd")
    billed_seconds = None
    compute_billed = None
    if inc is None:
        missing.append("billing_increment_seconds")
        reasons["billing_increment_seconds"] = base_reason
    else:
        b = _ceil_to_increment(job_sec, Decimal(str(inc)))
        if f["min_billing_seconds"] is not None:
            b = max(b, Decimal(str(f["min_billing_seconds"])))
        billed_seconds = b
        per_sec = (Decimal(str(row["hourly_usd_per_gpu"])) * Decimal(int(row.get("allocated_gpus") or 1))) / Decimal(3600)
        c = per_sec * b
        if f["min_billing_usd"] is not None:
            c = max(c, Decimal(str(f["min_billing_usd"])))
        # Never below the published (cent-rounded) floor: billed time is never shorter than the job.
        if isinstance(compute_floor, (int, float)) and not isinstance(compute_floor, bool):
            c = max(c, Decimal(str(compute_floor)))
        compute_billed = _money(c)

    # Egress (upload out), only priced when requested.
    egress_cost = 0.0
    if egress_gb > 0:
        if f["egress_usd_per_gb"] is None:
            egress_cost = None
            missing.append("egress_usd_per_gb")
            reasons["egress_usd_per_gb"] = base_reason
        else:
            egress_cost = _money(Decimal(str(egress_gb)) * Decimal(str(f["egress_usd_per_gb"])))

    # Persistent storage for the job duration (job hours, not billed hours), prorated at 730 h/month.
    storage_cost = 0.0
    if storage_gb > 0:
        if f["storage_usd_per_gb_month"] is None:
            storage_cost = None
            missing.append("storage_usd_per_gb_month")
            reasons["storage_usd_per_gb_month"] = base_reason
        else:
            storage_cost = _money(Decimal(str(storage_gb)) * Decimal(str(f["storage_usd_per_gb_month"]))
                                  * Decimal(str(job_hours)) / Decimal(str(monthly_hours)))

    complete = not missing
    total = None
    if complete:
        total = _money(Decimal(str(compute_billed)) + Decimal(str(egress_cost)) + Decimal(str(storage_cost)))

    return {
        "true_cost": {
            "complete": complete,
            "missing_fields": missing,
            "missing_reasons": reasons,
            "billing_increment_seconds": inc,
            "billing_increment_source": f["billing_increment_source"],
            "min_billing_seconds": f["min_billing_seconds"],
            "min_billing_usd": f["min_billing_usd"],
            "job_seconds": float(job_sec),
            "billed_seconds": float(billed_seconds) if billed_seconds is not None else None,
            "billed_seconds_null_reason": None if billed_seconds is not None else reasons.get("billing_increment_seconds"),
            "compute_floor_usd": compute_floor,
            "compute_billed_usd": compute_billed,
            "compute_billed_null_reason": None if compute_billed is not None else reasons.get("billing_increment_seconds"),
            "egress_gb": egress_gb,
            "egress_usd_per_gb": f["egress_usd_per_gb"],
            "egress_rate_source": f["egress_source"],
            "egress_free_gb_monthly": f["egress_free_gb"],
            "egress_unit_note": f["egress_unit_note"],
            "egress_cost_usd": egress_cost,
            "egress_cost_null_reason": reasons.get("egress_usd_per_gb"),
            "storage_gb": storage_gb,
            "storage_usd_per_gb_month": f["storage_usd_per_gb_month"],
            "storage_rate_source": f["storage_source"],
            "storage_cost_usd": storage_cost,
            "storage_cost_null_reason": reasons.get("storage_usd_per_gb_month"),
            "storage_hours_basis": "job_hours",
            "monthly_hours_convention": monthly_hours,
            "all_in_total_usd": total,
            "all_in_total_null_reason": None if complete else ("true_cost_incomplete" if f["vendor_published"] else REASON_NO_VENDOR),
            "source_url": f["source_url"],
            "checked_at": f["checked_at"],
            "caveats": f["caveats"],
        }
    }


def judged_total(row: dict) -> tuple[float | None, str]:
    """Total a budget is judged against: worst case (scaled for billed-time rounding) when the interruption
    model was given, else the all-in total."""
    tc = row.get("true_cost") or {}
    total = tc.get("all_in_total_usd")
    if total is None:
        return None, "all_in"
    wc = row.get("worst_case_compute_usd")
    floor = row.get("compute_subtotal_usd")
    if isinstance(wc, (int, float)) and isinstance(floor, (int, float)) and floor > 0:
        billed = tc.get("compute_billed_usd")
        scale = Decimal(str(wc)) / Decimal(str(floor))
        worst = Decimal(str(billed)) * scale + Decimal(str(tc["egress_cost_usd"])) + Decimal(str(tc["storage_cost_usd"]))
        return _money(worst), "worst_case_all_in"
    return total, "all_in"


def verdict(total: float | None, budget: float) -> str | None:
    if total is None:
        return None
    return "within" if _cents(total) <= _cents(budget) else "over"


def compute_lower_bound_over(rows: list, budget) -> bool:
    """True only when a budget is given, at least one option is returned, and EVERY returned option's compute-only
    subtotal (the zero-interruption floor, rounded to cents like verdict()) is strictly above the budget in cents.
    Storage, egress, tax, add-ons and billing minimums are never negative, and billed compute is never below the
    floor, so such a job is over budget whatever the missing costs turn out to be. Equal to the budget in cents is
    NOT over: missing costs above 0 could still push it over, or not, so it stays unresolved."""
    if budget is None or isinstance(budget, bool) or not isinstance(budget, (int, float)) or not math.isfinite(budget):
        return False
    if not rows:
        return False
    cap = _cents(budget)
    for row in rows:
        floor = row.get("compute_subtotal_usd") if isinstance(row, dict) else None
        if isinstance(floor, bool) or not isinstance(floor, (int, float)) or not math.isfinite(floor):
            return False
        if _cents(floor) <= cap:
            return False
    return True
