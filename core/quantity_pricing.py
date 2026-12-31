"""P116 (Brain #2013, route-cedar-23584 on Colony 186b9d65 comment 2d81fba9): quantity-aware pricing, and a
flag when a node_id still matches but its tier changed (spot vs secure).

The requester asked for two fields beside same_node: "the hourly bill at the minimum quantity, and the lowest rate
that actually serves the customer's requested quantity". min_bill_usd_per_hour already gives the hourly bill at the
minimum quantity. This module adds, at read time, for the GPU count the caller asked for:

  * on each row (full mode), beside min_bill_usd_per_hour / min_rentable_gpu_count:
      requested_gpus                    the GPU count priced for (1 when the caller gave none, as the tools already assume)
      allocated_gpus_for_requested      GPUs billed for that count: whole instances only,
                                        ceil(max(requested, min_gpus) / gpus_per_instance) x gpus_per_instance
                                        (the same T35 rule estimate_job_cost uses; 9 GPUs on 8-GPU-only offers bill 16)
      instances_for_requested           instances / nodes billed
      bill_for_requested_gpus_usd_per_hour   allocated_gpus_for_requested x the per-GPU hourly price
      serves_requested_gpus             true when the row's minimum allocation (min_gpus) is <= requested_gpus
      serves_requested_gpus_reason      why it is false / null (min_gpus_exceeds_requested, price_missing)
      over_allocation                   allocated > requested (a larger minimum, or whole-instance rounding)
  * at the top level (brief and full): quantity_pricing, the lowest bill_for_requested_gpus_usd_per_hour among the rows
    this response considered that serve the requested count, as a price reference, plus the lowest among rows confirmed
    rentable now (in stock, fresh price, no active provider outage), or null with a reason. Rows sold only as larger
    allocations than requested (min_gpus > requested) never count as serving it. Ranking is not changed.

Node tier flag (full mode), from recorded history only (history.json series points carry node_id):
      node_tier_changed                 true when the same node_id was recorded under a different tier class
                                        (spot/interruptible vs secure/other) in the committed daily history
      node_previous_tier / node_previous_tier_snapshot   the most recent earlier record of that node under another class
      node_tier_changed_null_reason     no_node_id, node_not_in_recorded_history, history_unavailable
Never inferred from price. Display only.
"""
from __future__ import annotations

import math

DEFINITION = ("bill_for_requested_gpus_usd_per_hour = allocated GPUs x per-GPU hourly price, where allocated GPUs = "
              "ceil(max(requested_gpus, min_gpus) / gpus_per_instance) x gpus_per_instance (whole instances only). "
              "lowest_bill_for_requested_gpus_usd_per_hour is the lowest such bill among considered rows whose min_gpus "
              "<= requested_gpus; rows sold only as larger allocations do not serve a smaller request. "
              "min_bill_usd_per_hour stays the hourly bill at the row's own minimum quantity.")


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _int_or(x, default):
    return x if isinstance(x, int) and not isinstance(x, bool) and x >= 1 else default


def _price(row: dict):
    for k in ("hourly_usd", "hourly_usd_per_gpu", "hourly_equiv_usd", "price_usd"):
        if _num(row.get(k)):
            return row[k]
    return None


def row_fields(row: dict, requested: int, *, min_gpus=None) -> dict:
    """Quantity-aware fields for one row priced for the requested GPU count."""
    requested = _int_or(requested, 1)
    per = _int_or(row.get("gpu_count"), None) or _int_or(row.get("gpus_per_instance"), None) or 1
    mg = _int_or(min_gpus, None) or _int_or(row.get("min_gpus"), None) or 1
    instances = math.ceil(max(requested, mg) / per)
    allocated = instances * per
    price = _price(row)
    serves = mg <= requested
    if not serves:
        reason = "min_gpus_exceeds_requested"
    elif price is None:
        reason = "price_missing"
    else:
        reason = None
    return {
        "requested_gpus": requested,
        "allocated_gpus_for_requested": allocated,
        "instances_for_requested": instances,
        "bill_for_requested_gpus_usd_per_hour": None if price is None else round(allocated * price, 6),
        "serves_requested_gpus": serves,
        "serves_requested_gpus_reason": reason,
        "over_allocation": allocated > requested,
    }


def _vendor(row: dict):
    return row.get("vendor") or row.get("advertiser")


def _pick(cands: list) -> dict | None:
    if not cands:
        return None
    return min(cands, key=lambda c: (c["fields"]["bill_for_requested_gpus_usd_per_hour"],
                                     str(_vendor(c["row"]) or ""), str(c["row"].get("rate_id") or "")))


def _summary_pick(c: dict | None) -> dict | None:
    if c is None:
        return None
    r, f = c["row"], c["fields"]
    r = {k: v for k, v in r.items() if k != "tracked_url"}
    out = {
        "rate_id": r.get("rate_id"),
        "vendor": _vendor(r),
        "gpu": r.get("gpu"),
        "tier": r.get("tier"),
        "tier_class": r.get("tier_class"),
        "bill_for_requested_gpus_usd_per_hour": f["bill_for_requested_gpus_usd_per_hour"],
        "allocated_gpus_for_requested": f["allocated_gpus_for_requested"],
        "instances_for_requested": f["instances_for_requested"],
        "over_allocation": f["over_allocation"],
        "hourly_usd_per_gpu": _price(r),
        "min_bill_usd_per_hour": r.get("min_bill_usd_per_hour"),
        "min_rentable_gpu_count": r.get("min_rentable_gpu_count"),
        "node_id": r.get("node_id"),
    }
    for k in ("availability_state", "in_stock", "degraded", "stale", "provider_outage_ref", "rank"):
        if k in r:
            out[k] = r[k]
    if c.get("bucket"):
        out["bucket"] = c["bucket"]
    out.update(_pick_context(r, c.get("feed")))
    return out


# P124 (outside feedback, follow-up to P116): the form factor and the last stock check beside each quantity_pricing
# total, so a cheaper row of another form (PCIe vs SXM) is not read as a saving when one form is required.
NOT_STATED = "not stated"


def _form_factor(row: dict, feed: dict | None):
    """The row's published form_factor, else the feed rate's, else the form stated in the GPU name (T75 rule,
    which answers 'not stated' rather than guessing). Never inferred from the model alone."""
    from .gpu import form_factor_of
    for src in (row, feed or {}):
        v = src.get("form_factor")
        if isinstance(v, str) and v.strip():
            return v
    gpu = row.get("gpu") or (feed or {}).get("gpu")
    if not isinstance(gpu, str) or not gpu.strip():
        return NOT_STATED
    return form_factor_of(gpu)


def _pick_context(row: dict, feed: dict | None) -> dict:
    """form_factor + last stock check (timestamp, age, state) for one quantity_pricing pick. Never invented."""
    from .stock_age import stock_age_fields, stock_timestamp
    av = row.get("availability") if isinstance(row.get("availability"), dict) else None
    if av is None and isinstance(feed, dict) and isinstance(feed.get("availability"), dict):
        av = feed["availability"]
    ts, basis = stock_timestamp(av)
    age = stock_age_fields(av)
    out = {
        "form_factor": _form_factor(row, feed),
        "last_stock_check_at": None if ts is None else ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "last_stock_check_basis": basis,
        "last_stock_check_hours_ago": age["stock_age_hours"],
        "stock_read_state": age["stock_read_state"],
        "last_stock_check_null_reason": "never_read" if ts is None else None,
    }
    return out


def quantity_pricing(requested: int, requested_given: bool, candidates: list, *, basis: str,
                     rentable_now=None, larger_min_rows: int = 0) -> dict:
    """Top-level quantity_pricing block.

    candidates: dicts {"row": output row, "min_gpus": optional, "bucket": optional, "rentable_now": optional bool}.
    rentable_now(candidate) -> bool decides the confirmed-available pick; when None, the candidate's own
    "rentable_now" is used.
    """
    requested = _int_or(requested, 1)
    prepared = []
    for c in candidates:
        f = row_fields(c["row"], requested, min_gpus=c.get("min_gpus"))
        prepared.append({**c, "fields": f})
    serving = [c for c in prepared if c["fields"]["serves_requested_gpus"]
               and c["fields"]["bill_for_requested_gpus_usd_per_hour"] is not None]
    best = _pick(serving)
    if rentable_now is None:
        rent = [c for c in serving if c.get("rentable_now") is True]
    else:
        rent = [c for c in serving if rentable_now(c)]
    best_rent = _pick(rent)
    none_reason = "no_considered_row_serves_requested_gpus" if prepared or larger_min_rows else "no_considered_rows"
    return {
        "requested_gpus": requested,
        "requested_gpus_given": bool(requested_given),
        "lowest_bill_for_requested_gpus_usd_per_hour": (
            None if best is None else best["fields"]["bill_for_requested_gpus_usd_per_hour"]),
        "lowest_bill_for_requested_gpus": _summary_pick(best),
        "lowest_bill_for_requested_gpus_null_reason": None if best is not None else none_reason,
        "lowest_rentable_now_bill_for_requested_gpus_usd_per_hour": (
            None if best_rent is None else best_rent["fields"]["bill_for_requested_gpus_usd_per_hour"]),
        "lowest_rentable_now_bill_for_requested_gpus": _summary_pick(best_rent),
        "lowest_rentable_now_bill_for_requested_gpus_null_reason": None if best_rent is not None else (
            "no_serving_row_confirmed_rentable_now" if serving else none_reason),
        "serving_rows_considered": len(serving),
        "rows_not_serving_larger_minimum": larger_min_rows,
        "candidate_basis": basis,
        "definition": DEFINITION,
        "note": ("Price reference for the requested GPU count, computed at read time from this response's rows. "
                 "It does not change ranking, recommended_rate or availability; check the chosen row's availability, "
                 "price age and provider outage fields before acting."
                 + ("" if requested_given else " No GPU count given; treated as 1 GPU.")),
    }


def tier_spot_secure(tier) -> str | None:
    """'spot' for spot/interruptible/preemptible tiers, 'secure' for a secure tier, else None (class not stated)."""
    t = str(tier or "").lower()
    if "spot" in t or "interruptible" in t or "preempt" in t:
        return "spot"
    if "secure" in t:
        return "secure"
    return None


def node_tier_index(history: dict | None) -> dict | None:
    """node_id -> sorted [(date, tier)] from history series points. None when history is unavailable."""
    if not isinstance(history, dict) or not isinstance(history.get("series"), list):
        return None
    idx: dict = {}
    for s in history["series"]:
        if not isinstance(s, dict):
            continue
        parts = str(s.get("key") or "").split("|")
        tier = parts[2] if len(parts) >= 3 else None
        for p in s.get("points") or []:
            if not isinstance(p, dict):
                continue
            nid = p.get("node_id")
            if not nid or not isinstance(nid, str):
                continue
            idx.setdefault(nid.strip(), []).append((str(p.get("date") or ""), tier))
    for v in idx.values():
        v.sort(key=lambda x: x[0])
    return idx


def tier_flag(nid, current_tier, index, *, upto_date: str | None = None) -> dict:
    cur_cls = tier_spot_secure(current_tier)
    base = {"node_tier_changed": None, "node_tier_class": cur_cls, "node_previous_tier": None,
            "node_previous_tier_class": None, "node_previous_tier_snapshot": None, "node_tier_changed_null_reason": None}
    if not nid or not isinstance(nid, str):
        base["node_tier_changed_null_reason"] = "no_node_id"
        return base
    if index is None:
        base["node_tier_changed_null_reason"] = "history_unavailable"
        return base
    obs = [(d, t) for d, t in index.get(nid.strip(), []) if upto_date is None or d <= upto_date]
    if not obs:
        base["node_tier_changed_null_reason"] = "node_not_in_recorded_history"
        return base
    if cur_cls is None:
        base["node_tier_changed_null_reason"] = "tier_class_not_stated"
        return base
    diff = [(d, t) for d, t in obs if tier_spot_secure(t) is not None and tier_spot_secure(t) != cur_cls]
    base["node_tier_changed"] = bool(diff)
    if diff:
        d, t = diff[-1]
        base["node_previous_tier"] = t
        base["node_previous_tier_class"] = tier_spot_secure(t)
        base["node_previous_tier_snapshot"] = d
    return base


def attach_row_tier_flags(rows, index) -> None:
    for r in rows or []:
        if isinstance(r, dict):
            r.update(tier_flag(r.get("node_id"), r.get("tier"), index))


def change_tier_fields(ev: dict, index) -> dict:
    """Tier flag beside same_node on a change event. Only meaningful when the node id still matches (same_node true)."""
    if ev.get("same_node") is not True:
        return {"node_tier_changed": None, "node_tier_class": tier_spot_secure(ev.get("tier")), "node_previous_tier": None,
                "node_previous_tier_class": None, "node_previous_tier_snapshot": None,
                "node_tier_changed_null_reason": "node_id_unknown" if ev.get("same_node") is None else "node_id_changed"}
    nid = ev.get("to_node_id") or ev.get("new_node_id")
    return tier_flag(nid, ev.get("tier"), index, upto_date=str(ev.get("date") or "") or None)


# ---- response annotation ------------------------------------------------------------------------------------------

def _feed_index(data) -> dict:
    from .ids import rate_id
    idx = {}
    if isinstance(data, dict):
        for r in data.get("rates") or []:
            if isinstance(r, dict):
                idx.setdefault(rate_id(r), r)
    return idx


def _merged(row: dict, feed_idx: dict) -> dict:
    """Output row plus feed inputs (min_gpus, availability) looked up by rate_id; output values win."""
    src = feed_idx.get(row.get("rate_id")) or {}
    m = {k: src[k] for k in ("min_gpus", "gpu_count", "availability", "hourly_equiv_usd") if k in src}
    m.update(row)
    return m


def _views(feed_rows: list, data: dict) -> list:
    """compare_gpu_prices-shaped views of feed rows (age flags + provider outage refs), for candidate selection."""
    from . import data_age
    from .deals import _attach_provider_outages, tier_class
    from .ids import rate_id
    from .rate_dates import min_bill
    from .node_identity import identity_fields
    views = []
    for r in feed_rows:
        v = {"rate_id": rate_id(r), "advertiser": r.get("advertiser"), "gpu": r.get("gpu"), "tier": r.get("tier"),
             "tier_class": tier_class(r), "hourly_usd": r.get("hourly_equiv_usd"), "gpu_count": r.get("gpu_count"),
             "min_gpus": r.get("min_gpus"), "availability": r.get("availability"),
             "in_stock": (r.get("availability") or {}).get("in_stock") if isinstance(r.get("availability"), dict) else None,
             **data_age.age_fields(r, None)}
        mb, _ = min_bill(r)
        v["min_bill_usd_per_hour"] = mb
        v.update(identity_fields(r))
        for k in ("stock_read_state", "stock_read_outcome", "failure_reason"):
            if k in r:
                v[k] = r[k]
        views.append(v)
    _attach_provider_outages({}, data, views, include_history=False)
    return views


def _rentable(view: dict) -> bool:
    from .stale_planning import _is_rentable_now
    return _is_rentable_now(view)


def annotate_compare(out: dict, data: dict, history, gpus) -> None:
    if not isinstance(out, dict):
        return
    ranked = out.pop("_p116_rows", None)
    if out.get("error") or not isinstance(out.get("results"), list):
        return
    requested = gpus or 1
    feed_idx = _feed_index(data)
    results = [r for r in out["results"] if isinstance(r, dict)]
    excluded = [r for r in out.get("excluded_min_gpus") or [] if isinstance(r, dict)]
    if ranked is None:  # early answers (no current price etc.): only the returned rows exist
        views = [_merged(r, feed_idx) for r in results]
    else:
        views = _views(ranked, data)
        shown = {r.get("rate_id"): r for r in results}
        for i, v in enumerate(views):  # prefer the returned row (rank, outage refs) when it is in results
            if v["rate_id"] in shown:
                views[i] = {**v, **shown[v["rate_id"]], "min_gpus": v.get("min_gpus")}
    cands = [{"row": v, "min_gpus": v.get("min_gpus"), "rentable_now": _rentable(v),
              "feed": feed_idx.get(v.get("rate_id"))} for v in views]
    out["quantity_pricing"] = quantity_pricing(
        requested, gpus is not None, cands,
        basis="every row compare_gpu_prices ranked for this request (after its model, tier, region, age and memory "
              "filters), before limit",
        larger_min_rows=len(excluded))
    for r in results + excluded:
        m = _merged(r, feed_idx)
        r.update(row_fields(m, requested, min_gpus=m.get("min_gpus")))
    attach_row_tier_flags(results + excluded, node_tier_index(history))


def annotate_find(out: dict, data: dict, history, gpus) -> None:
    if not isinstance(out, dict):
        return
    full_avail = out.pop("_p116_available", None)
    if out.get("error"):
        return
    requested = gpus or 1
    feed_idx = _feed_index(data)
    avail = full_avail if isinstance(full_avail, list) else (out.get("available") or [])
    cands, lists = [], []
    for bucket, rows in (("available", avail), ("sold_out", out.get("sold_out") or []), ("unknown", out.get("unknown") or [])):
        for r in rows:
            if isinstance(r, dict):
                m = _merged(r, feed_idx)
                cands.append({"row": m, "min_gpus": m.get("min_gpus"), "bucket": bucket,
                              "rentable_now": bucket == "available", "feed": feed_idx.get(m.get("rate_id"))})
    for bucket in ("available", "sold_out", "unknown"):
        lists += [r for r in out.get(bucket) or [] if isinstance(r, dict)]
    excluded = [r for r in out.get("excluded_min_gpus") or [] if isinstance(r, dict)]
    out["quantity_pricing"] = quantity_pricing(
        requested, True, cands,
        basis="every row find_available_gpus listed in available (before limit), sold_out and unknown",
        larger_min_rows=len(excluded))
    for r in lists + excluded:
        m = _merged(r, feed_idx)
        r.update(row_fields(m, requested, min_gpus=m.get("min_gpus")))
    attach_row_tier_flags(lists + excluded, node_tier_index(history))


def annotate_changes(out: dict, history) -> None:
    if not isinstance(out, dict) or out.get("error") or not isinstance(out.get("changes"), list):
        return
    index = node_tier_index(history)
    for ev in out["changes"]:
        if isinstance(ev, dict):
            ev.update(change_tier_fields(ev, index))


def annotate_estimate(out: dict, data: dict, history, gpus_per_job) -> None:
    if not isinstance(out, dict):
        return
    priced = out.pop("_p116_priced", None)
    if out.get("error") or not isinstance(out.get("results"), list):
        return
    from .gpu import min_gpus_unmet
    from .ids import rate_id
    requested = gpus_per_job or 1
    results = [r for r in out["results"] if isinstance(r, dict)]
    shown = {r.get("rate_id"): r for r in results}
    cands, larger = [], 0
    if isinstance(priced, list):
        views = _views(priced, data)
        src_by_id = {rate_id(r): r for r in priced}
        for v in views:
            src = src_by_id.get(v["rate_id"]) or {}
            if min_gpus_unmet(src, requested):
                larger += 1
            row = shown.get(v["rate_id"])
            m = {**v, **row, "min_gpus": src.get("min_gpus")} if row else {**v, "min_gpus": src.get("min_gpus")}
            cands.append({"row": m, "min_gpus": src.get("min_gpus"), "rentable_now": _rentable(m), "feed": src})
    else:
        feed_idx = _feed_index(data)
        for r in results:
            m = _merged(r, feed_idx)
            if min_gpus_unmet(m, requested):
                larger += 1
            cands.append({"row": m, "min_gpus": m.get("min_gpus"), "rentable_now": _rentable(m),
                          "feed": feed_idx.get(m.get("rate_id"))})
    out["quantity_pricing"] = quantity_pricing(
        requested, True, cands,
        basis="every candidate estimate_job_cost priced for this job (after its model, tier, region and age filters), "
              "before top_n; rows whose min_gpus exceeds requested gpus_per_job do not serve it",
        larger_min_rows=larger)
    feed_idx = _feed_index(data)
    for r in results:
        m = _merged(r, feed_idx)
        r.update(row_fields(m, requested, min_gpus=m.get("min_gpus")))
        if "allocated_gpus" in r and r["allocated_gpus"] != r["allocated_gpus_for_requested"]:
            r["allocated_gpus_for_requested"] = r["allocated_gpus"]  # keep estimate's own allocation authoritative
            r["bill_for_requested_gpus_usd_per_hour"] = (
                None if _price(m) is None else round(r["allocated_gpus"] * _price(m), 6))
    attach_row_tier_flags(results, node_tier_index(history))
