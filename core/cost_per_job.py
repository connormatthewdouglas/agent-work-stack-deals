"""T20 Phase A/B: cost-per-job estimator (user-supplied duration/throughput; Phase B: published benchmark fallback via core.throughput).

Pricing is NOT reimplemented: every candidate is priced by gpu.estimate() (the shared T35 whole-instance
calculation: instances = ceil(max(gpus, min_gpus) / gpus_per_instance), all allocated GPUs billed).
No throughput/benchmark numbers ship with this module (spec t20-t24 §2: no cited throughput library exists yet),
so a request naming a workload/model without user throughput returns missing: throughput, never a guess.
Only hourly-billed, non-reserved rates from the published feed (held_stale is never in `rates`) are ranked; serverless /
per-second rates are held (core/serverless.py, same rule as compare_gpu_prices) and listed in held_serverless.
"""
from __future__ import annotations

import math

from . import arg_hints
from . import data_age
from .gpu import estimate
from .ids import rate_id
from . import throughput as _tp
from . import serverless as _sl
from . import golinks as _go
from .gpu_availability import with_request_availability

MAX_TOP = 25
LABEL = "compute subtotal only; excludes storage, egress, vCPU/RAM add-ons and tax"


def _job_days(hours: float) -> float:
    """Wall-clock days for a duration in hours; same 4-decimal rounding as job_hours."""
    return round(hours / 24.0, 4)


class JobCostError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _held_view(r: dict, why: str) -> dict:
    """Same fields compare_gpu_prices lists in held_serverless."""
    return {"vendor": r.get("advertiser"), "gpu": r.get("gpu"), "tier": r.get("tier"), "billing_unit": r.get("billing_unit"),
            "price_per_second_usd": r.get("price_per_second_usd"), "source_url": r.get("source_url"),
            "checked_at": r.get("verified_at") or r.get("checked_at"), "reason": why}


def _num(name, v, positive=True):
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or (v <= 0 if positive else v < 0):
        raise JobCostError("invalid_argument", f"{name} must be a number " + ("> 0" if positive else ">= 0"))
    return float(v)


def _tokens(s: str) -> set:
    from .gpu_names import tokens
    return set(tokens(s))


from .stack import MAX_GPU_HOURS_MONTH as MAX_JOB_HOURS  # Gauge re27: one hours cap everywhere



def _unknown_stock_counts(priced: list, cons: dict, now) -> dict:
    """Split the ranked candidate pool's unknown-stock rows the same way find_available_gpus does.

    Same bucket rule as find_available_gpus (owner hold, region unresolved, static label, firm in_stock
    true/false, otherwise unknown) and the same reason helper and recoverable/unrecoverable split
    (stale / held_stale are recoverable). The pool is this estimate's ranked candidates after every
    filter, before top_n; held_stale prices are never ranked here, so they are not counted.
    """
    from .deals import _is_static_label, _unknown_stock_reason, unknown_reason_counts
    from .gpu_availability import is_firm_observation
    from .owner_hold import is_held
    from . import eligibility as EL
    unknown = []
    for r in priced:
        av = r.get("availability") if isinstance(r.get("availability"), dict) else {}
        region_unresolved = bool(cons.get("region") and any(
            u["constraint"] == "region" for u in EL.evaluate(r, cons, now)["unknown"]))
        if is_held(r.get("advertiser")):
            unknown.append({"reason": "owner_hold"})
        elif region_unresolved or _is_static_label(av):
            unknown.append({"reason": _unknown_stock_reason(av, region_unresolved=region_unresolved)})
        elif is_firm_observation(av) and av.get("in_stock") in (True, False):
            continue
        else:
            unknown.append({"reason": _unknown_stock_reason(av)})
    c = unknown_reason_counts(unknown)
    return {
        "unknown_count": len(unknown),
        "unknown_recoverable_count": c["unknown_recoverable_count"],
        "unknown_unrecoverable_count": c["unknown_unrecoverable_count"],
    }


RANKING_BASIS_VERSION = "1.1"
RANKING_REASON_ENUM = (
    "cheaper_fresh_ranked_lower_by_tier",
    "active_outage",
    "stock_unverified",
    "sold_out",
    "cut_by_top_n",
)
_RANKING_RULE = ("cheaper_ranked_lower names the cheaper returned rows the summary calls ranked lower, "
                 "with the same reason; cheaper_excluded names cheaper ranked candidates not returned "
                 "because of top_n. Empty lists mean no such row.")


def _ranking_markers(priced, note_rows, now, lead_rentable, _avail_tier, _unres, tier_class,
                     sold_out_for_rank, _row_outage_id, od_note, unver_note, oos_msg,
                     active_outages: dict | None = None) -> dict:
    """Machine-readable form of the summary's cheaper-ranked-lower notes.

    cheaper_ranked_lower lists cheaper rows the response returns (priced[:top_n]) that the summary
    notes name, using the same predicates as those notes. cheaper_excluded lists cheaper ranked
    candidates that top_n cut from the response, so a field-only parser can tell a returned demotion
    from a row that is not shown.
    """
    from .deals import to_utc_z
    top = priced[0]
    top_cost = top["monthly_cost_usd"]
    outage_map = active_outages if isinstance(active_outages, dict) else {}

    def _entry(r, reason):
        cost = r["monthly_cost_usd"]
        delta_usd = round(cost - top_cost, 4) if isinstance(cost, (int, float)) and isinstance(top_cost, (int, float)) else None
        delta_pct = (round(((cost - top_cost) / top_cost) * 100.0, 2)
                     if delta_usd is not None and top_cost > 0 else None)
        e = {"rate_id": rate_id(r), "vendor": r.get("advertiser"), "gpu": r.get("gpu"),
             "tier": r.get("tier"), "tier_class": tier_class(r),
             "compute_subtotal_usd": cost, "delta_usd": delta_usd, "delta_pct": delta_pct,
             "reason": reason}
        if reason == "active_outage":
            oid = _row_outage_id(r)
            rec = outage_map.get(oid) if oid else None
            raw_until = None
            if isinstance(rec, dict):
                raw_until = rec.get("outage_until") or rec.get("expected_end_at") or rec.get("estimated_recovery_at")
            e["outage_until"] = to_utc_z(raw_until) if raw_until else None
            if e["outage_until"] is None:
                e["outage_until_null_reason"] = "no_end_time_published"
        return e

    ranked_lower = []
    if od_note:
        fresh_cheaper = [r for r in note_rows if not data_age.age_fields(r, now)["degraded"]
                         and _avail_tier(r) == _avail_tier(top) and not _unres(r)
                         and r["monthly_cost_usd"] < top_cost]
        if fresh_cheaper:
            ranked_lower.append(_entry(min(fresh_cheaper, key=lambda r: r["monthly_cost_usd"]),
                                       "cheaper_fresh_ranked_lower_by_tier"))
    if unver_note:
        cheaper_unver = [r for r in note_rows if not data_age.age_fields(r, now)["degraded"] and _avail_tier(r) == 1
                         and not _unres(r) and r["monthly_cost_usd"] < top_cost]
        if cheaper_unver:
            c = min(cheaper_unver, key=lambda r: r["monthly_cost_usd"])
            ranked_lower.append(_entry(c, "active_outage" if _row_outage_id(c) else "stock_unverified"))
    if oos_msg and not sold_out_for_rank(top):
        cheaper = [r for r in note_rows if sold_out_for_rank(r) and r["monthly_cost_usd"] < top_cost]
        if cheaper:
            ranked_lower.append(_entry(min(cheaper, key=lambda r: r["monthly_cost_usd"]), "sold_out"))

    excluded = [_entry(r, "cut_by_top_n") for r in priced[len(note_rows):]
                if r["monthly_cost_usd"] < top_cost]
    excluded.sort(key=lambda e: e["compute_subtotal_usd"])
    listed_ids = {e["rate_id"] for e in ranked_lower} | {e["rate_id"] for e in excluded}
    all_cheaper_ids = {rate_id(r) for r in priced[1:] if r["monthly_cost_usd"] < top_cost}
    coverage = "complete" if all_cheaper_ids <= listed_ids else "partial"
    return {
        "ranking_basis": {
            "ranking_basis_version": RANKING_BASIS_VERSION,
            "top_rate_id": rate_id(top),
            "top_is_rentable_now": bool(lead_rentable),
            "reason_enum": list(RANKING_REASON_ENUM),
            "basis_coverage": coverage,
            "cheaper_ranked_lower": ranked_lower,
            "rule": _RANKING_RULE,
        },
        "cheaper_excluded": excluded,
    }


def estimate_job_cost(data: dict, gpu_family: str | None = None, gpus_per_job: int = 1, job_hours: float | None = None,
                      work_units: float | None = None, throughput_units_per_gpu_hour: float | None = None,
                      workload: str | None = None, allow_interruptible: bool = False, min_vram_gb: int | None = None,
                      runs_per_month: float | None = None, top_n: int = 5, max_data_age_hours: float | None = None,
                      now=None, region: str | None = None, gpu: str | None = None,
                      job_days: float | None = None,
                      checkpoint_interval_hours: float | None = None,
                      acceptable_restarts: int | None = None,
                      cost_cap_usd: float | None = None,
                      egress_gb: float | None = None, storage_gb: float | None = None,
                      history: dict | None = None, term: str | None = None) -> dict:
    from . import quantity_pricing as _qp
    out = _estimate_job_cost(data, gpu_family, gpus_per_job, job_hours, work_units, throughput_units_per_gpu_hour,
                             workload, allow_interruptible, min_vram_gb, runs_per_month, top_n, max_data_age_hours, now,
                             region, gpu, job_days, checkpoint_interval_hours, acceptable_restarts, cost_cap_usd,
                             egress_gb, storage_gb, term=term)
    try:
        _qp.annotate_estimate(out, data, history, gpus_per_job)
    except Exception:  # noqa: BLE001  display-only fields never turn an answer into an error
        pass
    if isinstance(out, dict):
        out.pop("_p116_priced", None)
        if "results" in out and "unknown_count" not in out:
            out["unknown_count"] = 0
            out["unknown_recoverable_count"] = 0
            out["unknown_unrecoverable_count"] = 0
        if "results" in out and "ranking_basis" not in out:
            out["ranking_basis"] = {"ranking_basis_version": RANKING_BASIS_VERSION,
                                    "top_rate_id": None, "top_is_rentable_now": False,
                                    "reason_enum": list(RANKING_REASON_ENUM),
                                    "basis_coverage": "complete",
                                    "cheaper_ranked_lower": [], "rule": _RANKING_RULE}
            out["cheaper_excluded"] = []
    return out


def _estimate_job_cost(data: dict, gpu_family: str | None = None, gpus_per_job: int = 1, job_hours: float | None = None,
                      work_units: float | None = None, throughput_units_per_gpu_hour: float | None = None,
                      workload: str | None = None, allow_interruptible: bool = False, min_vram_gb: int | None = None,
                      runs_per_month: float | None = None, top_n: int = 5, max_data_age_hours: float | None = None,
                      now=None, region: str | None = None, gpu: str | None = None,
                      job_days: float | None = None,
                      checkpoint_interval_hours: float | None = None,
                      acceptable_restarts: int | None = None,
                      cost_cap_usd: float | None = None,
                      egress_gb: float | None = None, storage_gb: float | None = None,
                      term: str | None = None) -> dict:
    egress_gb = _num("egress_gb", egress_gb, positive=False)
    storage_gb = _num("storage_gb", storage_gb, positive=False)
    egress_gb = 0.0 if egress_gb is None else egress_gb
    storage_gb = 0.0 if storage_gb is None else storage_gb
    # `gpu` is an alias for gpu_family (same name compare_gpu_prices uses); both given must name the same GPU
    if gpu is not None and gpu_family is not None and " ".join(str(gpu).split()).lower() != " ".join(str(gpu_family).split()).lower():
        raise JobCostError("invalid_argument", f"gpu ('{gpu}') and gpu_family ('{gpu_family}') conflict; gpu is an alias "
                                               "for gpu_family, so pass one of them")
    gpu_family = gpu_family if gpu_family is not None else gpu
    if not isinstance(gpu_family, str) or not _tokens(gpu_family):
        raise JobCostError("invalid_argument", arg_hints.required_gpu("gpu (or gpu_family) is required, e.g. 'H100', 'A100 80GB', 'L40S'", "estimate_job_cost"))
    if isinstance(gpus_per_job, bool) or not isinstance(gpus_per_job, int) or gpus_per_job < 1:
        raise JobCostError("invalid_argument", "gpus_per_job must be an integer >= 1")
    if isinstance(top_n, bool) or not isinstance(top_n, int) or not 1 <= top_n <= MAX_TOP:
        raise JobCostError("invalid_argument", f"top_n must be an integer 1-{MAX_TOP}")
    job_hours = _num("job_hours", job_hours)
    job_days = _num("job_days", job_days)
    work_units = _num("work_units", work_units)
    tput = _num("throughput_units_per_gpu_hour", throughput_units_per_gpu_hour)
    runs = _num("runs_per_month", runs_per_month)
    if job_days is not None and job_hours is not None:
        raise JobCostError("invalid_argument", "give job_days OR job_hours, not both")
    if job_days is not None and (work_units is not None or tput is not None):
        raise JobCostError("invalid_argument", "give job_days OR (work_units + throughput_units_per_gpu_hour), not both")
    days_given = job_days is not None
    if days_given:
        job_hours = job_days * 24.0
    if job_hours is not None and job_hours > MAX_JOB_HOURS:
        raise JobCostError("invalid_argument", f"job_hours must be a number > 0 and <= {MAX_JOB_HOURS} (hours, not GPU-hours)"
                                             + (" (from job_days × 24)" if days_given else ""))
    try:
        max_h = data_age.validate_max_age(max_data_age_hours)
    except ValueError as e:
        raise JobCostError("invalid_argument", str(e))
    from .job_interruption import annotate_rows, comparable_fields, validate as validate_interruption
    interval, restarts, cap = validate_interruption(
        checkpoint_interval_hours, acceptable_restarts, cost_cap_usd,
    )
    gpu_l = gpu_family.strip()
    assumptions = []
    if job_hours is not None and (work_units is not None or tput is not None):
        raise JobCostError("invalid_argument", "give job_hours OR (work_units + throughput_units_per_gpu_hour), not both")
    basis, source = "user_supplied", None
    if job_hours is None:
        if work_units is None or tput is None:
            fig, why = (None, None)
            if tput is None and workload:
                try:
                    fig, why = _tp.lookup(gpu_l, workload, gpus=gpus_per_job)
                except _tp.AssetError as e:  # T43: a broken install is an internal error, never "unsupported workload"
                    raise JobCostError("internal_error", f"{e}. This is a packaging fault, not a missing benchmark: "
                                                         "reinstall the package, or pass job_hours or your own throughput.")
            miss = f"throughput for {gpu_l}" + (f" running {workload}" if workload else "")
            if fig is None:
                raise JobCostError("not_found", arg_hints.format_hint(
                    f"missing: {miss}. No directly applicable cited throughput"
                    + (f" ({why})" if why else "") + ", so no duration is estimated. Pass "
                    "job_hours, or work_units plus throughput_units_per_gpu_hour from your own benchmark.",
                    example=arg_hints.example_for("estimate_job_cost", gpu=gpu_family if isinstance(gpu_family, str) else None),
                ))
            if work_units is None:
                raise JobCostError("not_found", f"missing: work_units ({fig['unit']}) for {workload}. A published "
                                                f"throughput exists ({fig['throughput_source']['url']}); pass work_units "
                                                f"in {fig['unit']} to estimate a duration.")
            tput, basis, source = fig["value_per_gpu_hour"], "published_benchmark", fig["throughput_source"]
            job_hours = work_units / (tput * gpus_per_job)
            assumptions.append(f"{work_units:g} {fig['unit']} at {tput:.6g} {fig['unit']}/GPU-hour (published benchmark: "
                               f"{source['benchmark']}"
                               + f"; measured on the same {source['reported_gpu_count']}-GPU configuration"
                               + f") on {gpus_per_job} GPUs = {job_hours:.4g} h")
        else:
            job_hours = work_units / (tput * gpus_per_job)
            assumptions.append(f"{work_units:g} work units at {tput:g} units/GPU-hour (your benchmark) on {gpus_per_job} GPUs "
                               f"= {job_hours:.4g} h (your input; linear scaling across GPUs assumed)")
    if job_hours > MAX_JOB_HOURS:
        raise JobCostError("invalid_argument", f"the computed job duration {job_hours:.4g} h exceeds {MAX_JOB_HOURS} h (hours, not GPU-hours)")
    if days_given:
        assumptions.insert(0, f"Assumes {job_days:g} day(s) ({job_hours:.4g} h) on {gpus_per_job} GPUs (your input)")
    else:
        assumptions.insert(0, f"Assumes {job_hours:.4g} h on {gpus_per_job} GPUs"
                              + (" (from published benchmark)" if source else " (your input)"))
    if workload and not source:
        assumptions.append(f"workload '{workload}' is a label only; no throughput is inferred from it")

    import re
    vm = re.search(r"\b(\d{2,3})\s*gb\b", gpu_l, re.I)
    want_vram = int(vm.group(1)) if vm else None
    q = _tokens(re.sub(r"\b\d{2,3}\s*gb\b", " ", gpu_l, flags=re.I))
    rows, too_old, stale, held, matched = [], 0, [], [], 0
    from .stock_check_counts import (validate_term, term_selects_reserved, row_matches_term, term_months,
                                     term_disclosure, receipt_of, counts_for, cheapest_per_stock_check, RULE)
    from .deals import tier_class as _tc
    term = validate_term(term, JobCostError)
    term_reserved = term_selects_reserved(term)
    excluded_by_term = 0
    excluded_term_unknown = 0
    tier_class = _tc
    for r in data.get("rates") or []:
        if not isinstance(r, dict) or r.get("unit") != "hour" or not isinstance(r.get("price_usd"), (int, float)):
            continue
        if not q <= _tokens(r.get("gpu", "")) or (want_vram and r.get("vram_gb") != want_vram):
            continue
        matched += 1
        # Same rule as compare_gpu_prices (core/serverless.py): serverless / per-second prices are not dedicated
        # instance rates, so they are held out of cost ranking in every mode and listed with the reason.
        why = _sl.rate_reason(r)
        if why:
            held.append(_held_view(r, why))
            continue
        # P115 (rivetquill): optional term filter, applied before ranking and before the cheapest row per stock check.
        # A reserved/month term selects reserved rows, which the default skips (disclosed). term=None changes nothing.
        if term is not None and not row_matches_term(r, term):
            excluded_by_term += 1
            if term not in ("on_demand", "reserved") and tier_class(r) == "reserved" and term_months(r.get("tier")) is None:
                excluded_term_unknown += 1
            continue
        if not term_reserved and (r.get("tier_class") == "reserved" or (r.get("interruptible") and not allow_interruptible)):
            continue
        if term_reserved and r.get("interruptible") and not allow_interruptible:
            continue
        if data_age.too_old(r, max_h, now):
            too_old += 1
            continue
        if max_h is None and data_age.too_old(r, data_age.CURRENT_MAX_HOURS, now):
            stale.append(r)  # Gauge re28: > 168 h never ranks by default; listed separately
            continue
        rows.append(with_request_availability(r, now))
    # T47: shared eligibility contract; a region drops rows publishing other regions, keeps unresolved ones labelled
    from . import eligibility as EL
    try:
        cons = EL.normalize(gpu=gpu_l, region=region, max_price_age_hours=max_h,
                            tiers=[t for t in EL.TIER_CLASSES if t != "reserved" and (allow_interruptible or t != "interruptible")])
    except EL.EligibilityError as e:
        raise JobCostError("invalid_argument", str(e))
    elig = {id(r): EL.evaluate(r, cons, now) for r in rows}
    other_region = 0
    if cons.get("region"):
        keep = [r for r in rows if not any(u["constraint"] == "region" for u in elig[id(r)]["unmet"])]
        other_region = len(rows) - len(keep)
        rows = keep
    held_extra = {"excluded_serverless": len(held), "held_serverless": held}
    if matched and len(held) == matched:
        raise JobCostError("not_found", f"Only serverless/per-second prices are tracked for '{gpu_l}' ({len(held)}: "
                                        + ", ".join(sorted({f"{h['vendor']} {h['gpu']}" for h in held}))
                                        + "); they are held, never ranked as a dedicated hourly rate, so no job cost is estimated")
    held_note = (f" {len(held)} serverless/per-second rate(s) held, not ranked (see held_serverless)." if held else "")
    stale_view = sorted((data_age.stale_view(r, now, "price_usd") for r in stale), key=lambda x: (x["price"], x["vendor"] or ""))
    stale_extra = {"stale_prices": stale_view, "excluded_stale": len(stale_view),
                   "current_max_age_hours": data_age.CURRENT_MAX_HOURS if max_h is None else max_h}
    if term is not None and not rows and matched:
        # P115: the GPU is tracked but no rankable row matches the term. Say so; never substitute another term.
        out = {"gpu_family": gpu_l, "requested_gpus": gpus_per_job, "job_hours": round(job_hours, 4),
                "job_days": _job_days(job_hours), "count": 0,
                "results": [], "label": LABEL,
                "summary": (f"No rankable '{gpu_l}' rate matches term={term} ({excluded_by_term} row(s) left out by the term "
                            f"filter{f', {len(stale)} matching row(s) older than the current-price window' if stale else ''}). "
                            "No other term is substituted.") + held_note,
                "assumptions": assumptions, "citations": [source["url"]] if source else [],
                "throughput_basis": basis, "throughput_source": source,
                "budget_verdict": "unresolved", "excluded_too_old": too_old, **stale_extra, **held_extra,
                **comparable_fields()}
        _p115_attach(out, [], now, term, excluded_by_term, excluded_term_unknown, term_reserved, allow_interruptible)
        return out
    if not rows and stale:
        out = {"gpu_family": gpu_l, "requested_gpus": gpus_per_job, "job_hours": round(job_hours, 4),
                "job_days": _job_days(job_hours), "count": 0,
                "results": [], "label": LABEL, "ok_current": False,
                "summary": (f"No current price for '{gpu_l}': all {len(stale)} matching tracked rates are older than "
                            f"{data_age.CURRENT_MAX_HOURS} h (stale), so no current cheapest is named. See stale_prices, or pass "
                            "max_data_age_hours to rank them anyway.") + held_note,
                "assumptions": assumptions, "citations": [source["url"]] if source else [],
                "throughput_basis": basis, "throughput_source": source,
                "budget_verdict": "unresolved", "excluded_too_old": too_old, **stale_extra, **held_extra,
                **comparable_fields()}
        # P114: the all-stale answer (today's default for H100) carries the cleared provider-outage history in full
        # mode, so a caller can see why an outage record disappeared. Active outage lists are not added here (brief
        # keeps provider_outages, and brief output must stay byte-identical).
        try:
            from .outage_history import HISTORY_KEY, published_history
            out[HISTORY_KEY] = published_history(data)
        except Exception as e:  # noqa: BLE001
            out["provider_outage_history"] = {"available": False, "null_reason": "outage_history_unavailable: " + type(e).__name__,
                                              "cleared_count": None, "active_tracked_count": None,
                                              "cleared_provider_outages": None, "tracking_started_at": None}
        _p115_attach(out, [], now, term, excluded_by_term, excluded_term_unknown, term_reserved, allow_interruptible)
        return out
    if not rows:
        from .deals import gpu_models
        _msg = f"No rankable hourly rate tracked for '{gpu_l}'" + (f" ({too_old} older rates excluded by max_data_age_hours)" if too_old else "")
        raise JobCostError("not_found", arg_hints.unknown_gpu(_msg, gpu_l, gpu_models(data), "estimate_job_cost"))
    priced = estimate(rows, job_hours, gpus_per_job, min_vram_gb=min_vram_gb)
    _p116_priced = priced  # P116: every priced candidate before top_n
    from .deals import oos_note, sold_out_for_rank, tier_class
    from .stack import avail_fields
    _unres = lambda r: any(u["constraint"] == "region" for u in EL.evaluate(r, cons, now)["unknown"])
    # Shared lead rule (core.data_age.lead_key, same as compare_gpu_prices' default): degraded/stale rows never rank
    # first while a fresh row exists, and fresh on-demand rows lead. Then T47 region-unresolved, then F1 out-of-stock.
    # Stable sort, so the shared calculator's order (reserved last, min_gpus unmet last, cost ascending) holds within.
    from .gpu import min_gpus_unmet
    # allow_interruptible=true is the caller opting into non-on-demand capacity (compare's on_demand_only=false):
    # then the cheapest fresh row leads whatever its tier.
    from .provider_outage import ROW_REF_KEY as _OUTAGE_REF, outage_id as _outage_id, outages_for_rows as _outages_for_rows, rate_key as _rate_key
    from .stock_age import stock_age_fields as _stock_age_fields
    _active_outages = {o["id"]: o for o in _outages_for_rows(data, priced) if isinstance(o, dict) and o.get("id")}
    def _row_outage_id(r) -> str | None:
        oid = _outage_id((r.get("advertiser") or r.get("vendor") or "").strip(), (r.get("tier") or "").strip())
        o = _active_outages.get(oid)
        if not o:
            return None
        if (r.get(_OUTAGE_REF) == oid or _rate_key(r) in set(o.get("affected_keys") or [])
                or (r.get("stock_read_outcome") == "attempt_failed"
                    and (r.get("advertiser") or r.get("vendor")) == o.get("provider")
                    and (r.get("tier") or "") == o.get("tier"))):
            return oid
        return None
    def _avail_tier(r) -> int:
        # P112 (Brain #2002, #2123): separate confirmed rentable-now rows from unverified/outaged price references
        # and sold-out rows so programs picking rank 1 / recommended_rate are not routed to outaged or unverified offers.
        # 0 = rentable_now (confirmed in_stock=True inside freshness window, no active provider outage)
        # 1 = unverified (outage-tagged, probe-failed, expired/stale stock, or never-probed not_checked)
        # 2 = sold_out (sold_out_for_rank)
        if sold_out_for_rank(r):
            return 2
        if _row_outage_id(r) is not None:
            return 1
        av = r.get("availability") if isinstance(r.get("availability"), dict) else {}
        if av.get("in_stock") is True:
            return 0
        return 1
    prefer_od = not allow_interruptible
    _deg = lambda r: data_age.lead_key(r, now, max_h=max_h)[0]
    def _cheapest_rank(r):
        # Same lead tuple as the named cheapest / summary pick: degraded, region-unresolved,
        # unverified/outaged, sold-out, and min_gpus-unmet rows never win while a better lead exists.
        return (_deg(r), _unres(r), _avail_tier(r), min_gpus_unmet(r, gpus_per_job),
                prefer_od and tier_class(r) != "on-demand")
    priced.sort(key=_cheapest_rank)
    stale_fallback, deg_note = data_age.degraded_note(priced, now, max_h=max_h)
    out_rows = []
    for i, r in enumerate(priced[:top_n], 1):
        per = r.get("gpu_count") or 1
        inst = math.ceil(max(gpus_per_job, r.get("min_gpus") or 1) / per)
        from .rate_dates import min_bill as _min_bill
        from .node_identity import identity_fields
        mb, mb_basis = _min_bill(r)
        av_f = avail_fields(r, now)
        row = {"rank": i, "rate_id": rate_id(r), "vendor": r.get("advertiser"), "gpu": r.get("gpu"), "vram_gb": r.get("vram_gb"),
               "tier": r.get("tier"), "tier_class": r.get("tier_class"), "hourly_usd_per_gpu": r["price_usd"],
               "gpus_per_instance": per, "requested_gpus": gpus_per_job, "allocated_gpus": inst * per, "instances": inst,
               "job_hours": round(job_hours, 4), "job_days": _job_days(job_hours),
               "compute_subtotal_usd": r["monthly_cost_usd"], "calc": r["calc"],
               "deal_id": r.get("deal_id"), "source_url": r.get("source_url"), "verified_at": r.get("verified_at"),
               "checked_at": r.get("checked_at"), **data_age.age_fields(r, now), **av_f,
               **_stock_age_fields(av_f.get("availability"), now),
               "eligibility": EL.evaluate(r, cons, now),
               "min_bill_usd_per_hour": mb, "min_bill_basis": mb_basis, **identity_fields(r)}
        if t := _go.go_link({"deal_id": r.get("deal_id"), "vendor": r.get("advertiser")}):
            row["tracked_url"] = t
        if runs:
            row["monthly_subtotal_usd"] = round(r["monthly_cost_usd"] * runs, 2)
        if r.get("interruptible") is True:
            row["interruptible"] = True
        out_rows.append(row)
    priced_by_id = {rate_id(r): r for r in priced}
    interruption = annotate_rows(
        out_rows, job_hours=job_hours, interval=interval, restarts=restarts, cap=cap,
        cheapest_rank=lambda row, _by=priced_by_id: _cheapest_rank(_by[row["rate_id"]]),
    )
    best = out_rows[0]
    od_note = ""
    # P117 (Brain #2027): "fresh" is the row's own age, not the lead key. With an explicit max_data_age_hours the lead
    # key ignores age, so a degraded row used to be named a "fresh" rate in this note.
    # P112 (Brain #2002, #2123): distinguish cheaper fresh rentable-now rows (ranked lower by tier) from cheaper
    # unverified / outage-tagged price references (ranked lower because stock is unverified or outaged).
    lead_rentable = (not data_age.age_fields(priced[0], now)["degraded"] and _avail_tier(priced[0]) == 0)
    # A summary note may only cite a row the caller can see. Notes are chosen from the rows this
    # response returns (priced[:top_n]), never from candidates cut by top_n, so no note names a ghost row.
    note_rows = priced[:top_n]
    fresh_cheaper = [r for r in note_rows if not data_age.age_fields(r, now)["degraded"] and _avail_tier(r) == _avail_tier(priced[0])
                     and not _unres(r)
                     and r["monthly_cost_usd"] < priced[0]["monthly_cost_usd"]]
    if fresh_cheaper:  # never hide a cheaper current price: name it with its tier class
        c = min(fresh_cheaper, key=lambda r: r["monthly_cost_usd"])
        od_note = (f" Cheaper fresh rate ranked lower: {c.get('advertiser')} {c.get('gpu')} ({tier_class(c)}, {c.get('tier')}) at "
                   f"${c['monthly_cost_usd']:,.2f} (fresh on-demand rows rank first; pass allow_interruptible=true to rank all tiers by cost).")
    unver_note = ""
    if lead_rentable:
        cheaper_unver = [r for r in note_rows if not data_age.age_fields(r, now)["degraded"] and _avail_tier(r) == 1
                         and not _unres(r) and r["monthly_cost_usd"] < priced[0]["monthly_cost_usd"]]
        if cheaper_unver:
            c = min(cheaper_unver, key=lambda r: r["monthly_cost_usd"])
            c_oid = _row_outage_id(c)
            why_unver = f"active outage {c_oid}" if c_oid else "stock unverified"
            unver_note = (f" Cheaper price reference ranked lower ({why_unver}, not in rentable_now): "
                          f"{c.get('advertiser')} {c.get('gpu')} at ${c['monthly_cost_usd']:,.2f}.")
    oos_msg = ""
    if sold_out_for_rank(priced[0]):
        oos_msg = f" Note: this row was {oos_note(priced[0])}; no in-stock or unknown-availability row matched."
    else:
        cheaper = [r for r in note_rows if sold_out_for_rank(r) and r["monthly_cost_usd"] < priced[0]["monthly_cost_usd"]]
        if cheaper:
            c = min(cheaper, key=lambda r: r["monthly_cost_usd"])
            oos_msg = (f" Cheaper but {oos_note(c)}: {c.get('advertiser')} {c.get('gpu')} at ${c['monthly_cost_usd']:,.2f}; not picked.")
    region_note, best_ok = "", True
    if cons.get("region"):  # re30 c
        n_un = sum(1 for r in priced if _unres(r))
        n_ok = len(priced) - n_un
        best_ok = not _unres(priced[0])
        region_note = (f"Region {cons['region']}: {n_ok} rate(s) confirmed in {cons['region']}; {n_un} publish no region "
                       f"(unresolved, not eligible); {other_region} only other regions."
                       + (" Zero confirmed is not zero supply: most providers do not publish regions; check unresolved rows on the vendor page."
                          if n_ok == 0 and n_un else "") + " ")
    whole_days = abs(job_hours / 24.0 - round(job_hours / 24.0)) < 1e-9
    days_note = (f" ({_job_days(job_hours):g} days)" if days_given or (whole_days and job_hours >= 24) else "")
    if lead_rentable:
        headline = (f"Cheapest{'' if best_ok else ' regardless of region'} among tracked providers: "
                    f"{best['vendor']} {best['gpu']} at ${best['compute_subtotal_usd']:,.2f} "
                    f"({best['instances']} instance(s), {best['allocated_gpus']} GPUs billed) for {job_hours:.4g} h{days_note}; {LABEL}."
                    + f" Tier: {tier_class(priced[0])}.")
    elif sold_out_for_rank(priced[0]):
        headline = (f"No confirmed rentable-now option among tracked providers (all matching offers are sold out). "
                    f"Lowest sold-out reference{'' if best_ok else ' regardless of region'}: "
                    f"{best['vendor']} {best['gpu']} at ${best['compute_subtotal_usd']:,.2f} "
                    f"({best['instances']} instance(s), {best['allocated_gpus']} GPUs billed) for {job_hours:.4g} h{days_note}; {LABEL}."
                    + f" Tier: {tier_class(priced[0])}.")
    else:
        n_unver = sum(1 for r in out_rows if not sold_out_for_rank(priced_by_id[r["rate_id"]]))
        headline = (f"No confirmed rentable-now option among tracked providers (0 confirmed in-stock; {n_unver} unverified/outaged price reference(s)). "
                    f"Lowest unverified price reference{'' if best_ok else ' regardless of region'}: "
                    f"{best['vendor']} {best['gpu']} at ${best['compute_subtotal_usd']:,.2f} "
                    f"({best['instances']} instance(s), {best['allocated_gpus']} GPUs billed) for {job_hours:.4g} h{days_note}; {LABEL}."
                    + f" Tier: {tier_class(priced[0])}.")
    # Stock age of the top pick, printed beside its rate. Null stays unprinted: never shown as 0.
    _top_age = best.get("stock_age_hours")
    if isinstance(_top_age, (int, float)) and not isinstance(_top_age, bool):
        _amt = f"at ${best['compute_subtotal_usd']:,.2f}"
        if _amt in headline:
            headline = headline.replace(_amt, f"{_amt} (stock_age_hours {_top_age:g})", 1)
    out = {"gpu_family": gpu_l, "requested_gpus": gpus_per_job, "job_hours": round(job_hours, 4),
            "job_days": _job_days(job_hours), "count": len(out_rows),
            "results": out_rows, "label": LABEL,
            "summary": region_note + (headline + od_note + unver_note + oos_msg + deg_note
                        + (f" {len(stale)} rate(s) older than {data_age.CURRENT_MAX_HOURS} h are not ranked (see stale_prices)." if stale else "")
                        + held_note),
            "assumptions": assumptions, "citations": [source["url"]] if source else [],
            "throughput_basis": basis, "throughput_source": source,
            "budget_verdict": "unresolved", "excluded_too_old": too_old, **stale_extra, **held_extra,
            "stale_fallback": stale_fallback,
            "ranking": (("fresh rows first (degraded > %d h never ranked first); " % data_age.DEGRADED_HOURS if max_h is None else "")
                        + "confirmed available (rentable_now, no active outage) before unverified/outaged and sold-out; "
                        + ("on-demand before other tiers; " if prefer_od else "") + "then compute subtotal ascending"),
            "region": cons.get("region"), "excluded_other_region": other_region,
            "constraints": {"applied": cons, "eligible_rate_ids": sorted({rate_id(r) for r in priced if EL.evaluate(r, cons, now)["eligible"]})}}
    # P110/P113: attach top-level provider_outages / provider_partial_outages and copy provider_outage_ref + outage_marker
    # onto the estimate rows.
    from .deals import _attach_provider_outages
    views = [{**row, "advertiser": row.get("vendor"), "gpu_count": row.get("gpus_per_instance") or 1} for row in out_rows]
    _attach_provider_outages(out, data, views)
    for row, view in zip(out_rows, views):
        if "provider_outage_ref" in view:
            row["provider_outage_ref"] = view["provider_outage_ref"]
        if "outage_marker" in view:
            row["outage_marker"] = view["outage_marker"]
    out.update(interruption)
    if interruption.get("worst_case_note") and interruption.get("cheapest_by_worst_case"):
        c = interruption["cheapest_by_worst_case"]
        out["summary"] = (out["summary"] + f" Worst-case (after {restarts} restart(s)): cheapest is "
                          f"{c['vendor']} {c['gpu']} at ${c['worst_case_compute_usd']:,.2f}; "
                          "compute_subtotal_usd is still the zero-interruption floor.")
    out.update(_ranking_markers(priced, note_rows, now, lead_rentable, _avail_tier, _unres, tier_class,
                                sold_out_for_rank, _row_outage_id, od_note, unver_note, oos_msg,
                                active_outages=_active_outages))
    out.update(_unknown_stock_counts(priced, cons, now))
    _attach_true_cost(out, out_rows, priced, data, job_hours=job_hours, egress_gb=egress_gb, storage_gb=storage_gb,
                      budget=cap)
    _p115_attach(out, priced, now, term, excluded_by_term, excluded_term_unknown, term_reserved, allow_interruptible)
    out["_p116_priced"] = _p116_priced
    return out


def _attach_true_cost(out: dict, out_rows: list, priced: list, data: dict, *, job_hours: float, egress_gb: float,
                     storage_gb: float, budget) -> None:
    """Additive true-cost fields and deterministic budget_verdict (core/true_cost.py).

    Without a budget, requested egress/storage, or any verified true-cost data on the ranked rows, the response is
    left exactly as before (budget_verdict "unresolved").
    """
    from . import true_cost as TC
    index = TC.vendor_true_cost_index(data)
    by_id = {rate_id(r): r for r in priced}
    attached = []
    for row in out_rows:
        src = by_id.get(row["rate_id"]) or {}
        vtc = index.get(row.get("vendor"))
        has_row = any(k in src for k in ("storage_cost", "inet_up_cost", "storage_usd_per_gb_month",
                                         "egress_usd_per_gb", "billing_increment_seconds", "billing_increment_sec"))
        attached.append(vtc is not None or has_row)
    if egress_gb == 0 and storage_gb == 0 and not any(attached):
        # No verified true-cost data on any ranked row and no egress/storage requested: nothing can be verified,
        # so the response (including budget_verdict "unresolved") is left exactly as before, except that a budget
        # every returned option's compute alone already exceeds is "over" (see _lower_bound_over).
        _lower_bound_over(out, out_rows, budget)
        return
    monthly = data.get("hours_per_month")
    monthly = float(monthly) if isinstance(monthly, (int, float)) and not isinstance(monthly, bool) and monthly > 0 \
        else TC.MONTHLY_HOURS_DEFAULT
    for row in out_rows:
        src = by_id.get(row["rate_id"]) or {}
        row.update(TC.true_cost_row(row, src, index.get(row.get("vendor")), job_hours=job_hours,
                                    egress_gb=egress_gb, storage_gb=storage_gb, monthly_hours=monthly))
        if budget is not None:
            total, basis = TC.judged_total(row)
            row["budget_judged_total_usd"] = total
            row["budget_judged_basis"] = basis
            row["budget_verdict"] = TC.verdict(total, budget)
            if total is None:
                row["budget_verdict_null_reason"] = row["true_cost"]["all_in_total_null_reason"]
    out["true_cost_inputs"] = {"egress_gb": egress_gb, "storage_gb": storage_gb,
                               "monthly_hours_convention": monthly,
                               "egress_free_allowance_applied": False}
    if budget is None or not out_rows:
        return
    lead = out_rows[0]
    total, basis = TC.judged_total(lead)
    v = TC.verdict(total, budget)
    out["budget_usd"] = budget
    out["budget_verdict_rate_id"] = lead["rate_id"]
    out["budget_judged_total_usd"] = total
    out["budget_judged_basis"] = basis
    if v is None:
        out["budget_verdict"] = None
        out["budget_verdict_null_reason"] = lead["true_cost"]["all_in_total_null_reason"]
        out["budget_verdict_missing_fields"] = list(lead["true_cost"]["missing_fields"])
    else:
        out["budget_verdict"] = v
    if out["budget_verdict"] is None:
        # Fail closed to null only while the answer is unknown: if every returned option's compute alone already
        # exceeds the budget, the unknown extras (all >= 0) cannot bring any of them within it.
        _lower_bound_over(out, out_rows, budget)


def _lower_bound_over(out: dict, out_rows: list, budget) -> None:
    """Compute lower-bound rule: when the top-level budget_verdict is still "unresolved" or null (fail closed) and
    every returned option's compute subtotal alone strictly exceeds cost_cap_usd, the verdict is "over".
    A decided "within" / "over" is never changed, and with no budget or no returned rows nothing changes.
    Only the verdict value changes (no new keys), so brief output keeps its key set and size budget. missing_costs
    stays as published. When a null verdict becomes "over", its null reason and missing-field list no longer apply.
    """
    from . import true_cost as TC
    if budget is None or not out_rows or out.get("budget_verdict") not in ("unresolved", None):
        return
    if not TC.compute_lower_bound_over(out_rows, budget):
        return
    out["budget_verdict"] = "over"
    out.pop("budget_verdict_null_reason", None)
    out.pop("budget_verdict_missing_fields", None)


def _p115_attach(out, priced, now, term, excluded_by_term, excluded_term_unknown, term_reserved, allow_interruptible):
    """P115: distinct stock-check counts beside the ranked row count, cheapest row per stock check (after the term
    filter), and the term disclosure. priced is every ranked candidate after all filters, before top_n."""
    from .stock_check_counts import receipt_of, counts_for, cheapest_per_stock_check, term_disclosure, RULE
    receipts = [receipt_of(r, now) for r in priced]
    out["distinct_stock_check_counts"] = counts_for(receipts)
    out["distinct_stock_check_counts_rule"] = RULE
    out["cheapest_per_stock_check"], out["cheapest_per_stock_check_rows_without_request_id"] = cheapest_per_stock_check(
        priced, receipts, price_key="price_usd")
    out.update(term_disclosure(term, excluded_by_term, excluded_term_unknown, len(priced), term_reserved))
    if term is not None and not priced and out.get("results") == []:
        out["summary"] = (out.get("summary") or "") + (
            f" No tracked rate matches term={term} ({excluded_by_term} left out by the term filter); no other term is substituted.")
    return out
