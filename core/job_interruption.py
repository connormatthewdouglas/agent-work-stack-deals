"""P75: worst-case interruptible cost for estimate_job_cost.

compute_subtotal_usd stays the zero-interruption floor. When a checkpoint
interval and an acceptable restart count are given, interruptible rows also
get a worst-case cost: each restart loses at most min(interval, job_hours)
of billed GPU time. A typo is never accepted as a number. Missing inputs
are not invented.
"""
from __future__ import annotations

import math

from . import arg_hints

EXAMPLE = (
    'estimate_job_cost(gpu_family="A100", job_hours=8, allow_interruptible=True, '
    "checkpoint_interval_hours=1, acceptable_restarts=3, cost_cap_usd=100)"
)

MISSING_COSTS = [
    "storage",
    "egress",
    "vCPU/RAM add-ons",
    "tax",
    "billing minimums/commitments not in feed",
]
NON_COMPARABLE_NOTE = (
    "These missing_costs items are not in the compute subtotal and can differ by "
    "provider, so compute subtotals are not a complete comparable total."
)


def _err(message: str):
    from .cost_per_job import JobCostError
    raise JobCostError(
        "invalid_argument",
        arg_hints.format_hint(message, example=EXAMPLE),
    )


def _optional_positive(name, value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        _err(f"{name} must be a number > 0")
    return float(value)


def _optional_restarts(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        _err("acceptable_restarts must be an integer >= 0")
    return value


def validate(checkpoint_interval_hours, acceptable_restarts, cost_cap_usd):
    """Parse optional interruption and cap inputs. Does not invent a model from a partial pair."""
    interval = _optional_positive("checkpoint_interval_hours", checkpoint_interval_hours)
    restarts = _optional_restarts(acceptable_restarts)
    cap = _optional_positive("cost_cap_usd", cost_cap_usd)
    # Worst-case needs both ends of the model. restarts=0 is a complete "no extra time" model.
    if interval is None and restarts is None:
        return interval, restarts, cap
    if restarts == 0 and interval is None:
        return interval, restarts, cap
    if interval is None or restarts is None:
        _err("checkpoint_interval_hours and acceptable_restarts must be given together "
             "(or pass acceptable_restarts=0 for a zero-interruption worst case)")
    return interval, restarts, cap


def is_interruptible(row: dict) -> bool:
    return row.get("interruptible") is True or row.get("tier_class") == "interruptible"


def lost_hours(job_hours: float, interval: float | None, restarts: int | None) -> float | None:
    """Extra billed hours in the worst case, or None when the model was not given."""
    if restarts is None:
        return None
    if restarts == 0:
        return 0.0
    if interval is None:
        return None
    return restarts * min(interval, job_hours)


def worst_case_usd(floor_usd: float, job_hours: float, lost: float) -> float:
    if job_hours <= 0:
        return round(floor_usd, 2)
    return round(floor_usd * (job_hours + lost) / job_hours, 2)


def comparable_fields() -> dict:
    """Additive flags that say which missing_costs items make quotes non-comparable."""
    return {
        "missing_costs": list(MISSING_COSTS),
        "non_comparable_costs": list(MISSING_COSTS),
        "quotes_comparable": False,
        "quotes_comparable_note": NON_COMPARABLE_NOTE,
    }


def annotate_rows(rows: list[dict], *, job_hours: float, interval, restarts, cap,
                  cheapest_rank=None) -> dict:
    """Mutate result rows with worst-case / cap fields. Returns top-level echo fields.

    cheapest_rank, when given, is the same lead tuple estimate_job_cost uses to pick
    the named cheapest (degraded / sold-out / unresolved / min_gpus). It is applied
    before worst-case cost so a degraded or sold-out row cannot win while a better
    lead exists. No new eligibility rule.
    """
    lost = lost_hours(job_hours, interval, restarts)
    extra = comparable_fields()
    if interval is not None:
        extra["checkpoint_interval_hours"] = interval
    if restarts is not None:
        extra["acceptable_restarts"] = restarts
    if cap is not None:
        extra["cost_cap_usd"] = cap
    if lost is not None:
        extra["worst_case_extra_hours"] = round(lost, 4)
        extra["worst_case_job_hours"] = round(job_hours + lost, 4)
        extra["worst_case_note"] = (
            "compute_subtotal_usd is the zero-interruption floor. "
            "worst_case_compute_usd bills job_hours plus at most "
            "min(checkpoint_interval_hours, job_hours) for each acceptable restart "
            "(progress lost since the last checkpoint). On-demand rows have no extra time."
        )
    cheapest = None
    over = 0
    for row in rows:
        floor = row.get("compute_subtotal_usd")
        if not isinstance(floor, (int, float)):
            continue
        interruptible = is_interruptible(row)
        judged = floor
        basis = "zero_interruption_floor"
        if lost is not None:
            extra_h = lost if interruptible else 0.0
            worst = worst_case_usd(floor, job_hours, extra_h)
            row["worst_case_compute_usd"] = worst
            row["worst_case_job_hours"] = round(job_hours + extra_h, 4)
            row["worst_case_extra_hours"] = round(extra_h, 4)
            judged = worst
            basis = "worst_case" if interruptible else "not_interruptible"
            rank = cheapest_rank(row) if cheapest_rank is not None else ()
            cand = (rank, worst, row.get("vendor") or "", row.get("rate_id") or "")
            if cheapest is None or cand < cheapest[0]:
                cheapest = (cand, row)
        if cap is not None:
            row["within_cost_cap"] = judged <= cap
            row["cost_cap_basis"] = basis
            if not row["within_cost_cap"]:
                over += 1
    if cap is not None:
        extra["over_cost_cap_count"] = over
        extra["cost_cap_basis"] = "worst_case" if lost is not None else "zero_interruption_floor"
    if cheapest is not None:
        r = cheapest[1]
        extra["cheapest_by_worst_case"] = {
            "vendor": r.get("vendor"),
            "gpu": r.get("gpu"),
            "rate_id": r.get("rate_id"),
            "tier_class": r.get("tier_class"),
            "worst_case_compute_usd": r.get("worst_case_compute_usd"),
            "compute_subtotal_usd": r.get("compute_subtotal_usd"),
        }
    return extra
