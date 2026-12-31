"""Additive response annotations for the GPU price tools (outside-feedback batch).

Applied once to the finalized response of a price tool, in brief and full mode:

1. Typed empty-outcome envelope. `outcome` = {ok, source, n, reason, ...}:
   - ok: the response's own ok.
   - source: {tool, feed, query}: the tool, the published feed it read, and what was queried (echoed from the
     response, so it names the query the server actually ran).
   - n: rows returned by this response.
   - reason: null when rows were returned and nothing was cut; otherwise one of
     complete_empty | not_found | truncated | transport_error | auth_error | unknown_cause.
     An empty result is never reported as absence without a reason: if the cause cannot be told, the reason is
     unknown_cause, which a caller should treat as "stop", not as "nothing exists".
   - positive_control (only when n == 0 on a success): a server-side check that the same feed answers a query whose
     answer must exist (the unfiltered tracked price list). passed true means the emptiness comes from the query or
     its filters, not from a missing feed. sentinel_n is the tracked rate count.
   Error responses keep their published envelope exactly ({ok: false, error: {code, message}}). The typed outcome of
   an error is derived from its error.code by `error_outcome` (same classification, same reason enum).
2. Per-row `can_use_now` (true | false | null) with `can_use_now_reason` from a closed enum. true only when the
   row is eligible and confirmed in stock by a fresh read. false only on a firm no (sold out, ineligible, does not
   serve the requested GPU count, active provider outage, stale price). Anything undetermined is null with a reason;
   unknown is never reported as false and never defaults to true.
3. `row_key`: the row's stable `rate_id` (vendor + GPU name including form factor + VRAM + GPU count + tier class
   + billing unit), so one offer reconciles across tools. `unknown_class`: an alias label beside the existing
   unknown reason / recoverability, naming the gap as a gap in our observations. Existing values are unchanged.

Every step is O(1) per row and reads only fields already on the response. Nothing here changes ranking, counts,
quote math, receipts or any existing field.
"""
from __future__ import annotations

OUTCOME_REASONS = ("complete_empty", "not_found", "truncated", "transport_error", "auth_error", "unknown_cause")

PRICE_TOOLS = ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost", "get_price_changes",
               "get_price_moves", "get_price_trend", "rebuild_quote")

_FEED = {
    "compare_gpu_prices": "/api/v1/gpu-prices.json",
    "find_available_gpus": "/api/v1/gpu-prices.json",
    "estimate_job_cost": "/api/v1/gpu-prices.json",
    "get_price_changes": "/api/v1/gpu-price-changes.json",
    "get_price_moves": "/api/v1/gpu-prices/history.json",
    "get_price_trend": "/api/v1/gpu-prices/history.json",
    "rebuild_quote": "/api/v1/gpu-prices.json",
}

_ROW_LISTS = {
    "compare_gpu_prices": ("results", "stale_prices", "excluded_min_gpus"),
    "find_available_gpus": ("available", "sold_out", "unknown", "excluded_min_gpus"),
    "estimate_job_cost": ("results", "rentable_now", "unverified", "fresh_results", "stale_reference", "stale_prices"),
    "get_price_changes": ("changes",),
    "get_price_moves": ("results",),
    "rebuild_quote": (),
}
_STOCK_LISTS = {
    "compare_gpu_prices": ("results",),
    "find_available_gpus": ("available", "sold_out", "unknown"),
    "estimate_job_cost": ("results", "rentable_now", "unverified", "fresh_results"),
}
_BUCKET = {"available": "available", "sold_out": "sold_out", "unknown": "unknown"}

CAN_USE_NOW_REASONS = (
    "confirmed_fresh_in_stock",
    "confirmed_sold_out",
    "not_eligible",
    "does_not_serve_requested_gpus",
    "provider_outage",
    "price_stale",
    "stock_unknown",
    "stock_read_expired",
    "stock_never_read",
    "stock_state_not_in_response",
)

UNKNOWN_CLASS = {
    "recoverable": "observation_gap_recoverable",
    "unrecoverable": "observation_gap_unrecoverable",
}
UNKNOWN_CLASS_NO_SIGNAL = "observation_gap_no_signal"

_QUERY_KEYS = ("gpu", "gpu_family", "gpus", "region", "vendor", "term", "on_demand_only",
               "since", "period", "rate_id", "quote_id")

_ERROR_REASON = {
    "not_found": "not_found",
    "feed_unavailable": "transport_error",
    "upstream_unavailable": "transport_error",
    "feed_invalid": "unknown_cause",
    "internal_error": "unknown_cause",
    "unauthorized": "auth_error",
    "auth_error": "auth_error",
    "forbidden": "auth_error",
}


def error_outcome(tool: str, code: str | None, query: dict | None = None) -> dict:
    """Typed outcome for an error response, derived from its machine-readable error.code."""
    return {"ok": False, "source": {"tool": tool, "feed": _FEED.get(tool), "query": dict(query or {})},
            "n": 0, "reason": _ERROR_REASON.get(code or "", "unknown_cause"), "error_code": code}


def _rows(out: dict, key: str) -> list:
    v = out.get(key)
    return v if isinstance(v, list) else []


def _count_rows(tool: str, out: dict) -> int:
    if tool == "find_available_gpus":
        return sum(len(_rows(out, k)) for k in ("available", "sold_out", "unknown"))
    if tool == "get_price_changes":
        return len(_rows(out, "changes"))
    if tool == "get_price_trend":
        return len(_rows(out, "windows"))
    if tool == "rebuild_quote":
        return len(_rows(out, "lines"))
    return len(_rows(out, "results"))


def _truncated(tool: str, out: dict) -> bool:
    bt = out.get("brief_trimmed")
    if isinstance(bt, dict) and isinstance(bt.get("rows_omitted"), dict) and (bt["rows_omitted"].get("count") or 0) > 0:
        return True
    if out.get("has_more") is True or out.get("next_cursor"):
        return True
    if tool == "find_available_gpus":
        for total_k, list_k in (("available_total", "available"), ("sold_out_total", "sold_out")):
            t = out.get(total_k)
            if isinstance(t, int) and not isinstance(t, bool) and t > len(_rows(out, list_k)):
                return True
        return (out.get("unknown_rows_omitted") or 0) > 0
    t = out.get("total")
    if isinstance(t, int) and not isinstance(t, bool):
        if tool == "compare_gpu_prices" and t > len(_rows(out, "results")):
            return True
        if tool == "get_price_changes" and t > len(_rows(out, "changes")):
            return True
    return False


def _query(tool: str, out: dict, full: dict) -> dict:
    q = {}
    for k in _QUERY_KEYS:
        v = out.get(k, full.get(k))
        if v is not None and isinstance(v, (str, int, float, bool)):
            q[k] = v
    return q


def build_outcome(tool: str, out: dict, full: dict, sentinel_n: int | None) -> dict:
    n = _count_rows(tool, out)
    reason = None
    if _truncated(tool, out):
        reason = "truncated"
    elif n == 0:
        retrieval = out.get("retrieval")
        degraded = isinstance(retrieval, dict) and retrieval.get("status") == "degraded"
        # A successful answer was computed from a loaded feed, so the unfiltered tracked list is the positive control.
        reason = "unknown_cause" if (degraded or sentinel_n == 0) else "complete_empty"
    outcome = {"ok": True, "source": {"tool": tool, "feed": _FEED.get(tool), "query": _query(tool, out, full)},
               "n": n, "reason": reason}
    if n == 0:
        outcome["positive_control"] = {
            "check": "unfiltered tracked price list from the same feed",
            "sentinel_n": sentinel_n,
            "passed": sentinel_n != 0,
        }
    return outcome


def can_use_now(row: dict, bucket: str | None = None) -> tuple:
    """(value, reason). See module docstring for the rules."""
    el = row.get("eligibility")
    if isinstance(el, dict):
        # A "tiers" unmet only says the row is outside the default on-demand tier filter (e.g. a Lium secure
        # marketplace node, which on_demand_only still keeps); it does not say the offer cannot be used.
        unmet = [u for u in (el.get("unmet") or []) if not (isinstance(u, dict) and u.get("constraint") == "tiers")]
        if unmet or (el.get("eligible") is False and not (el.get("unmet") or [])):
            return False, "not_eligible"
    if row.get("serves_requested_gpus") is False:
        return False, "does_not_serve_requested_gpus"
    if row.get("provider_outage_ref"):
        return False, "provider_outage"
    stock = row.get("in_stock")
    if stock is False or bucket == "sold_out":
        return False, "confirmed_sold_out"
    if row.get("stale") is True:
        return False, "price_stale"
    av = row.get("availability")
    state = row.get("stock_read_state")
    if state is None and isinstance(av, dict):
        state = av.get("stock_read_state")
    if stock is True and bucket != "unknown":
        if state == "read" or (state is None and bucket == "available"):
            return True, "confirmed_fresh_in_stock"
        if state == "read_expired":
            return None, "stock_read_expired"
        if state == "never_read":
            return None, "stock_never_read"
        return None, "stock_unknown"
    if state == "never_read":
        return None, "stock_never_read"
    if state == "read_expired":
        return None, "stock_read_expired"
    if state is None and "in_stock" not in row:
        return None, "stock_state_not_in_response"
    return None, "stock_unknown"


def unknown_class(row: dict) -> str | None:
    reason = row.get("reason")
    rec = row.get("unknown_recoverability")
    if reason is None and rec is None:
        return None
    if reason == "no_signal":
        return UNKNOWN_CLASS_NO_SIGNAL
    if rec in UNKNOWN_CLASS:
        return UNKNOWN_CLASS[rec]
    if reason in ("stale", "held_stale"):
        return UNKNOWN_CLASS["recoverable"]
    return UNKNOWN_CLASS["unrecoverable"]


def _index_full(tool: str, full: dict) -> dict:
    idx: dict = {}
    for k in _STOCK_LISTS.get(tool, ()):
        for r in _rows(full, k):
            if isinstance(r, dict) and isinstance(r.get("rate_id"), str):
                idx.setdefault((k, r["rate_id"]), r)
                idx.setdefault(("*", r["rate_id"]), r)
    return idx


def annotate(tool: str, out: dict, full: dict | None = None, sentinel_n: int | None = None) -> dict:
    """Add outcome, row_key, can_use_now and unknown_class to a finalized successful price-tool response."""
    if tool not in PRICE_TOOLS or not isinstance(out, dict) or out.get("ok") is False \
            or isinstance(out.get("error"), dict):
        return out
    full = full if isinstance(full, dict) else out
    if tool == "estimate_job_cost" and out.get("mode") == "brief":
        # Brief estimate rows and ranking-marker entries have a fixed published key set, so the per-row
        # row_key / can_use_now fields stay in full mode; the omission is declared here.
        out["brief_fields_omitted"] = {
            "row_fields": ["row_key", "can_use_now", "can_use_now_reason"],
            "rows": "results",
            "see": "mode=full (same arguments); a brief row's rate_id is its row_key",
        }
        out["outcome"] = build_outcome(tool, out, full, sentinel_n)
        return out
    idx = _index_full(tool, full)
    for k in _ROW_LISTS.get(tool, ()):
        rows = out.get(k)
        if not isinstance(rows, list):
            continue
        stock = k in _STOCK_LISTS.get(tool, ())
        bucket = _BUCKET.get(k) if tool == "find_available_gpus" else None
        for r in rows:
            if not isinstance(r, dict):
                continue
            rid = r.get("rate_id")
            if not (isinstance(rid, str) and rid):
                continue
            r["row_key"] = rid
            src = r
            if stock:
                base = idx.get((k, rid)) or idx.get(("*", rid))
                if isinstance(base, dict):
                    src = base
                v, why = can_use_now(src, bucket)
                r["can_use_now"] = v
                r["can_use_now_reason"] = why
            uc = unknown_class(src)
            if uc is not None and bucket in (None, "unknown"):
                r["unknown_class"] = uc
    if tool == "find_available_gpus":
        unk = full.get("unknown")
        if isinstance(unk, list):
            out["unknown_row_keys"] = [r["rate_id"] for r in unk
                                       if isinstance(r, dict) and isinstance(r.get("rate_id"), str)]
    if tool == "get_price_trend" and isinstance(out.get("rate_id"), str):
        out["row_key"] = out["rate_id"]
    out["outcome"] = build_outcome(tool, out, full, sentinel_n)
    return out


def attach_error_outcome(tool: str, out):
    """Add the typed outcome to a failed public price-tool response. Successes and other tools are unchanged.

    Documented mapping table: not_found -> not_found; feed_unavailable, upstream_unavailable -> transport_error;
    unauthorized, forbidden (hosted credential endpoints only) -> auth_error; everything else -> unknown_cause.
    Public price tools need no credentials, so they never emit auth_error: any code other than not_found and the
    transport codes is reported as unknown_cause.
    """
    if tool not in PRICE_TOOLS or not isinstance(out, dict) or out.get("ok") is not False:
        return out
    err = out.get("error")
    if not isinstance(err, dict) or "outcome" in out:
        return out
    oc = error_outcome(tool, err.get("code"))
    if oc["reason"] == "auth_error":
        oc["reason"] = "unknown_cause"
    return {**out, "outcome": oc}
