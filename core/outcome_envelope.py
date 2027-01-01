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

import json
import re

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
    "last_known_stock_stale",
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
    if tool == "get_price_changes" and _count_rows(tool, out) == 0 and out.get("has_more") is not True:
        # An empty change list cut nothing. Its next_cursor is the watcher's resume point (kept for the next poll),
        # not a sign that rows were left off.
        bt = out.get("brief_trimmed")
        return isinstance(bt, dict) and isinstance(bt.get("rows_omitted"), dict) \
            and (bt["rows_omitted"].get("count") or 0) > 0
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
        # Unknown rows left out by include_unknown=false or by the compact view are caller/view omissions,
        # not rows cut by a limit or cap.
        return False
    t = out.get("total")
    if isinstance(t, int) and not isinstance(t, bool):
        if tool == "compare_gpu_prices" and t > len(_rows(out, "results")):
            return True
        if tool == "get_price_changes" and t > len(_rows(out, "changes")):
            return True
    return False


ECHO_LIMIT = 64


def _short_echo(value: str) -> str:
    return value[:ECHO_LIMIT] + "…" if len(value) > ECHO_LIMIT else value


def _query(tool: str, out: dict, full: dict) -> dict:
    q = {}
    for k in _QUERY_KEYS:
        v = out.get(k, full.get(k))
        if v is not None and isinstance(v, (str, int, float, bool)):
            q[k] = _short_echo(v) if isinstance(v, str) else v
    return q


def _server():
    import sys
    for name in ("mcp_server.server", "lantern_works_deals_mcp.mcp_server.server"):
        mod = sys.modules.get(name)
        if mod is not None:
            return mod
    return None


def _positive_control(tool: str) -> dict:
    """Real check: sentinel_n is the count in the tool's own feed that this query already loaded.

    passed is true only when that count is above zero. This never loads a feed. When the count cannot be read,
    sentinel_n and passed are null and reason says why; never a constant true.
    """
    check = "unfiltered tracked price list from the same feed"
    from . import deals
    recorded = deals._QUERY_FEEDS.get()
    srv = _server()
    if srv is None:
        return {"check": check, "sentinel_n": None, "passed": None, "reason": "feed_loader_unavailable"}
    if tool == "get_price_changes":
        keys = ("changes", "series")
    elif tool in ("get_price_moves", "get_price_trend"):
        keys = ("series",)
    else:
        keys = ("rates",)

    if recorded is None:
        # Direct annotation outside a tool call: inspect only caches that already exist.
        data = {}
        for attr, key in (("gpu_loader", "rates"), ("history_loader", "series"), ("changes_loader", "changes")):
            loader = getattr(srv, attr, None)
            cache = getattr(loader, "_cache", None) if loader is not None else None
            if cache:
                data[key] = cache[1]
    else:
        data = recorded

    for key in keys:
        if key not in data:
            continue
        feed = data[key]
        rows = feed.get(key) if isinstance(feed, dict) else None
        if not isinstance(rows, list):
            return {"check": check, "sentinel_n": None, "passed": None, "reason": "feed_unreadable"}
        n = len(rows)
        return {"check": check, "sentinel_n": n, "passed": n > 0}
    return {"check": check, "sentinel_n": None, "passed": None, "reason": "feed_not_loaded_by_query"}


def build_outcome(tool: str, out: dict, full: dict, sentinel_n: int | None) -> dict:
    n = _count_rows(tool, out)
    reason = None
    control = None
    if _truncated(tool, out):
        reason = "truncated"
    elif n == 0:
        retrieval = out.get("retrieval")
        degraded = isinstance(retrieval, dict) and retrieval.get("status") == "degraded"
        control = _positive_control(tool) if sentinel_n is None else {
            "check": "unfiltered tracked price list from the same feed", "sentinel_n": sentinel_n,
            "passed": sentinel_n > 0}
        # complete_empty only when the positive control really passed.
        reason = "complete_empty" if (control.get("passed") is True and not degraded) else "unknown_cause"
    outcome = {"ok": True, "source": {"tool": tool, "feed": _FEED.get(tool), "query": _query(tool, out, full)},
               "n": n, "reason": reason}
    if n == 0:
        outcome["positive_control"] = control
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
    stale_last = row.get("last_known_stock_stale")
    if stale_last is None and isinstance(row.get("availability"), dict):
        stale_last = row["availability"].get("last_known_stock_stale")
    if stale_last is True and stock is True:
        # A stale last-known stock value is history, not a current stock claim, even if in_stock reads true.
        return False, "last_known_stock_stale"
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


from contextvars import ContextVar as _AnnotationContextVar

_PRESERVE_COMPACT_ANNOTATION = _AnnotationContextVar("preserve_compact_annotation", default=False)
_BRIEF_OMITTED_ROW_FIELDS = ("row_key", "can_use_now", "can_use_now_reason")

# Non-compact brief tools that leave out fields their full-mode rows carry.
# find_available_gpus and estimate_job_cost full rows carry all three; changes and moves full rows carry row_key.
_BRIEF_DECLARATIONS = {
    "find_available_gpus": ("row_key", "can_use_now", "can_use_now_reason"),
    "estimate_job_cost": ("row_key", "can_use_now", "can_use_now_reason"),
    "get_price_changes": ("row_key",),
    "get_price_moves": ("row_key",),
}


def annotate(tool: str, out: dict, full: dict | None = None, sentinel_n: int | None = None) -> dict:
    """Add the requested fields; non-compact brief responses leave per-row detail to full mode."""
    brief = tool in PRICE_TOOLS and isinstance(out, dict) and out.get("ok") is not False \
        and not isinstance(out.get("error"), dict) and out.get("mode") == "brief" \
        and not _PRESERVE_COMPACT_ANNOTATION.get()
    if brief:
        # Successful non-compact brief responses stay byte-identical to the previous response.
        return out
    if not brief:
        out = _annotate(tool, out, full, sentinel_n)
        if tool in _BRIEF_DECLARATIONS and not _PRESERVE_COMPACT_ANNOTATION.get() \
                and isinstance(out, dict) and out.get("ok") is not False \
                and not isinstance(out.get("error"), dict) and out.get("mode") == "full" \
                and "outcome" in out:
            # Full mode keeps the per-row fields; null marks that nothing is omitted and keeps brief keys a subset.
            outcome = out.pop("outcome")
            out["brief_fields_omitted"] = None
            out["outcome"] = outcome
        return out

    existing = {}
    row_keys = _ROW_LISTS.get(tool, ())
    for k in row_keys:
        for r in _rows(out, k):
            if isinstance(r, dict):
                existing.setdefault(id(r), {f for f in _BRIEF_OMITTED_ROW_FIELDS if f in r})

    out = _annotate(tool, out, full, sentinel_n)
    for k in row_keys:
        for r in _rows(out, k):
            if isinstance(r, dict):
                for f in _BRIEF_OMITTED_ROW_FIELDS:
                    if f not in existing.get(id(r), set()):
                        r.pop(f, None)
    if tool in _BRIEF_DECLARATIONS and "brief_fields_omitted" not in out:
        outcome = out.pop("outcome")
        out["brief_fields_omitted"] = {
            "row_fields": list(_BRIEF_DECLARATIONS[tool]),
            "rows": ", ".join(row_keys),
            "see": "mode=full (same arguments); a brief row's rate_id is its row_key",
        }
        out["outcome"] = outcome
    return out


def _annotate(tool: str, out: dict, full: dict | None = None, sentinel_n: int | None = None) -> dict:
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
            if tool != "get_price_moves":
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
    _dedupe_row_keys(tool, out, full)
    if tool == "find_available_gpus":
        unk = full.get("unknown")
        if isinstance(unk, list):
            tiers: dict = {}
            for r in list(unk) + [x for k in _ROW_LISTS["find_available_gpus"] for x in _rows(out, k)]:
                if isinstance(r, dict) and isinstance(r.get("rate_id"), str):
                    tiers.setdefault(r["rate_id"], set()).add(str(r.get("tier")))
            keys = []
            for r in unk:
                if not (isinstance(r, dict) and isinstance(r.get("rate_id"), str)):
                    continue
                rid = r["rate_id"]
                keys.append(f"{rid}:{_tier_suffix(r.get('tier'))}" if len(tiers.get(rid, ())) > 1 else rid)
            out["unknown_row_keys"] = keys
    if tool == "get_price_trend" and isinstance(out.get("rate_id"), str):
        out["row_key"] = _short_echo(out["rate_id"])
    out["outcome"] = build_outcome(tool, out, full, sentinel_n)
    return out


from contextvars import ContextVar as _ContextVar
from contextlib import contextmanager as _contextmanager

_ERROR_INPUTS: _ContextVar = _ContextVar("price_tool_error_inputs", default=())


def _long_inputs(value, found: list, depth: int = 0) -> None:
    if depth > 20:
        return
    if isinstance(value, str):
        if len(value) > ECHO_LIMIT:
            found.append(value)
    elif isinstance(value, dict):
        for k, v in value.items():
            _long_inputs(k, found, depth + 1)
            _long_inputs(v, found, depth + 1)
    elif isinstance(value, (list, tuple, set)):
        for v in value:
            _long_inputs(v, found, depth + 1)


@_contextmanager
def error_inputs(tool: str, *args, **kwargs):
    """Remember long caller inputs of a price-tool call so an error can shorten what it echoes."""
    if tool not in PRICE_TOOLS:
        yield
        return
    found = list(_ERROR_INPUTS.get())
    _long_inputs(list(args), found)
    _long_inputs(kwargs, found)
    token = _ERROR_INPUTS.set(tuple(dict.fromkeys(found)))
    try:
        yield
    finally:
        _ERROR_INPUTS.reset(token)


def _cap_echo(value, inputs):
    if isinstance(value, str):
        return _short_echo(value)
    return value


def _shorten_error(out: dict) -> dict:
    err = out.get("error")
    if isinstance(err, dict) and isinstance(err.get("message"), str):
        msg = err["message"]
        changed = msg
        inputs = _ERROR_INPUTS.get()
        variants = {}
        for v in inputs:
            short = _short_echo(v)
            # The message may echo the value itself or as Python/JSON repr inside quotes.
            for form, cut in (
                (v, short),
                (repr(v)[1:-1], repr(short)[1:-1]),
                (json.dumps(v)[1:-1], json.dumps(short)[1:-1]),
                (json.dumps(v, ensure_ascii=False)[1:-1], json.dumps(short, ensure_ascii=False)[1:-1]),
                (v.strip(), _short_echo(v.strip())),
                (v.strip().lower(), _short_echo(v.strip().lower())),
                (v.strip().upper(), _short_echo(v.strip().upper())),
            ):
                if len(form) > ECHO_LIMIT:
                    variants[form] = cut
        if variants:
            pattern = re.compile("|".join(re.escape(x) for x in sorted(variants, key=len, reverse=True)))
            changed = pattern.sub(lambda m: variants[m.group(0)], msg)
        if changed != msg:
            out = {**out, "error": {**err, "message": changed}}
    oc = out.get("outcome")
    if isinstance(oc, dict) and isinstance(oc.get("source"), dict) and isinstance(oc["source"].get("query"), dict):
        q = oc["source"]["query"]
        if any(isinstance(v, str) and len(v) > ECHO_LIMIT for v in q.values()):
            out = {**out, "outcome": {**oc, "source": {**oc["source"], "query": {k: _cap_echo(v, ()) for k, v in q.items()}}}}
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
    if not isinstance(err, dict):
        return out
    if "outcome" in out:
        return _shorten_error(out)
    oc = error_outcome(tool, err.get("code"))
    if oc["reason"] == "auth_error":
        oc["reason"] = "unknown_cause"
    return _shorten_error({**out, "outcome": oc})


def _tier_suffix(tier) -> str:
    s = "".join(c if c.isalnum() else "_" for c in str(tier or "").lower()).strip("_")
    while "__" in s:
        s = s.replace("__", "_")
    return s or "tier"


def _dedupe_row_keys(tool: str, out: dict, full: dict) -> None:
    """row_key stays the rate_id unless two different offers in this response share it (e.g. B200 8x and 1x tiers
    that hash to one rate_id). Then each gets rate_id plus a tier suffix. The same offer repeated in two lists
    (estimate results and unverified) keeps one key."""
    rows = []
    for k in _ROW_LISTS.get(tool, ()):
        rows += [r for r in _rows(out, k) if isinstance(r, dict) and isinstance(r.get("row_key"), str)]
    if tool == "find_available_gpus":
        for r in _rows(full, "unknown"):
            if isinstance(r, dict) and isinstance(r.get("rate_id"), str):
                rows.append(r)
    by_id: dict = {}
    for r in rows:
        rid = r.get("rate_id")
        if isinstance(rid, str):
            by_id.setdefault(rid, set()).add(str(r.get("tier")))
    for r in rows:
        rid = r.get("rate_id")
        if isinstance(rid, str) and len(by_id.get(rid, ())) > 1 and isinstance(r.get("row_key"), str):
            r["row_key"] = f"{rid}:{_tier_suffix(r.get('tier'))}"


from contextlib import contextmanager as _guard_contextmanager
from contextvars import ContextVar as _GuardContextVar

_BEFORE_ANNOTATION = _GuardContextVar("price_response_before_annotation", default=None)


def _slim_outcome(candidate: dict) -> dict:
    oc = candidate["outcome"]
    slim = {"ok": oc.get("ok", True), "n": oc.get("n", 0), "reason": oc.get("reason")}
    if oc.get("reason") == "truncated":
        source = oc.get("source") if isinstance(oc.get("source"), dict) else {}
        tool = source.get("tool")
        omitted = 0
        if tool == "find_available_gpus":
            for total_k, list_k in (("available_total", "available"), ("sold_out_total", "sold_out")):
                t = candidate.get(total_k)
                if isinstance(t, int) and not isinstance(t, bool):
                    omitted += max(0, t - len(_rows(candidate, list_k)))
        elif tool in ("compare_gpu_prices", "get_price_changes"):
            t = candidate.get("total")
            if isinstance(t, int) and not isinstance(t, bool):
                key = "changes" if tool == "get_price_changes" else "results"
                omitted += max(0, t - len(_rows(candidate, key)))
        bt = candidate.get("brief_trimmed")
        if isinstance(bt, dict) and isinstance(bt.get("rows_omitted"), dict):
            cut = bt["rows_omitted"].get("count") or 0
            if isinstance(cut, int):
                omitted = max(omitted, cut)
        if omitted:
            slim["n_omitted"] = omitted
    return slim


def guard_added_fields(candidate: dict, base, *, compact: bool = False) -> dict:
    """Fit additive fields under the byte cap. Non-compact responses shrink their contents and keep every key.

    Sizes are measured on the compact UTF-8 JSON used for the server's byte caps. Compact responses keep their
    existing behavior and drop an additive outcome when it would not fit.
    """
    from .compact_response import _bytes
    if not compact and _bytes(candidate) <= 12000:
        return candidate
    original = base() if callable(base) else base
    if not isinstance(original, dict):
        return candidate
    if compact:
        return original if _bytes(candidate) > 12000 else candidate
    if not isinstance(candidate.get("outcome"), dict):
        return candidate
    if _bytes(original) > 12000:
        # Already over before annotation: do not grow past the unannotated response.
        if _bytes(candidate) > _bytes(original):
            fallback = dict(original)
            return fallback
        return candidate

    slim = dict(candidate)
    slim["outcome"] = _slim_outcome(candidate)
    omitted = candidate.get("brief_fields_omitted")
    if "brief_fields_omitted" not in original and isinstance(omitted, dict) and "row_fields" in omitted:
        slim["brief_fields_omitted"] = {"row_fields": list(omitted["row_fields"])}
    if _bytes(slim) <= 12000:
        return slim

    minimal = dict(slim)
    minimal["outcome"] = {"ok": candidate["outcome"].get("ok", True),
                          "reason": candidate["outcome"].get("reason")}
    if _bytes(minimal) <= 12000:
        return minimal

    last = dict(minimal)
    last["outcome"] = {"ok": candidate["outcome"].get("ok", True)}
    if _bytes(last) <= 12000:
        return last

    # Backstop: row-level annotations can keep the smallest outcome tier over the cap.
    # Fall back to the unannotated response, adding the largest outcome that still fits.
    fallback = dict(original)
    if _bytes(fallback) > 12000:
        return last
    outcomes = []
    full_outcome = candidate.get("outcome")
    if isinstance(full_outcome, dict):
        outcomes.append(full_outcome)
    outcomes.append(_slim_outcome(candidate))
    outcomes.append({"ok": candidate["outcome"].get("ok", True),
                     "reason": candidate["outcome"].get("reason")})
    outcomes.append({"ok": candidate["outcome"].get("ok", True)})
    for outcome in outcomes:
        trial = dict(fallback)
        trial["outcome"] = outcome
        if _bytes(trial) <= 12000:
            return trial
    return fallback


@_guard_contextmanager
def capture_before_annotation(enabled: bool, compact: bool = False):
    holder = {} if enabled else None
    token = _BEFORE_ANNOTATION.set(holder)
    compact_token = _PRESERVE_COMPACT_ANNOTATION.set(bool(compact))
    try:
        yield holder
    finally:
        _PRESERVE_COMPACT_ANNOTATION.reset(compact_token)
        _BEFORE_ANNOTATION.reset(token)


def save_before_annotation(result: dict) -> None:
    holder = _BEFORE_ANNOTATION.get()
    if holder is not None:
        import copy
        from .compact_response import _bytes
        # Keep the unannotated response even when it is already above the cap, so annotations
        # cannot make an already-over response larger than it was before annotation.
        holder["original"] = copy.deepcopy(result)


def finish_size_guard(result, holder):
    if not isinstance(result, dict) or not holder or "original" not in holder or "outcome" not in result:
        return result

    def original():
        base = holder["original"]
        if "retrieval" in result:
            base["retrieval"] = result["retrieval"]
        return base

    return guard_added_fields(result, original)


def strip_for_compact(tool: str, out: dict) -> dict:
    """Copy of a price-tool response without the additive annotations, so the compact view is built as before."""
    base = {k: v for k, v in out.items() if k not in ("outcome", "unknown_row_keys")}
    for k in _ROW_LISTS.get(tool, ()):
        rows = base.get(k)
        if isinstance(rows, list):
            base[k] = [
                {kk: vv for kk, vv in r.items()
                 if kk not in ("row_key", "can_use_now", "can_use_now_reason", "unknown_class")}
                if isinstance(r, dict) and isinstance(r.get("rate_id"), str) and r.get("rate_id") else r
                for r in rows
            ]
    return base


def slim_compact(tool: str, res: dict, out: dict) -> dict:
    """Compact view carries an outcome only when the result is empty or really truncated.

    Rows that compact omits on purpose (unknown rows) are not truncation. n counts the rows this compact response
    lists; n_omitted counts rows that were really cut.
    """
    oc = out.get("outcome")
    if not isinstance(oc, dict):
        return res
    truncated = oc.get("reason") == "truncated"
    if not truncated and oc.get("n") != 0:
        return res
    n = _count_rows(tool, res)
    omitted = 0
    if tool == "find_available_gpus":
        for total_k, list_k in (("available_total", "available"), ("sold_out_total", "sold_out")):
            t = out.get(total_k)
            listed = len(_rows(out, list_k))
            if isinstance(t, int) and not isinstance(t, bool):
                omitted += max(0, t - listed)
    else:
        t = out.get("total")
        if isinstance(t, int) and not isinstance(t, bool):
            omitted += max(0, t - len(_rows(out, "results")))
    if truncated:
        bt = out.get("brief_trimmed")
        if isinstance(bt, dict) and isinstance(bt.get("rows_omitted"), dict):
            cut = bt["rows_omitted"].get("count") or 0
            if isinstance(cut, int):
                omitted = max(omitted, cut)
    small = {"ok": oc.get("ok", True), "n": n, "reason": oc.get("reason") or "unknown_cause"}
    if omitted:
        small["n_omitted"] = omitted
    if oc.get("n") == 0:
        pc = oc.get("positive_control")
        if not isinstance(pc, dict):
            pc = _positive_control(tool)
        small["positive_control"] = {"sentinel_n": pc.get("sentinel_n"), "passed": pc.get("passed")}
        if pc.get("sentinel_n") is None and pc.get("reason"):
            small["positive_control"]["reason"] = pc["reason"]

    # Keep the outcome where the original response had it, before the compact metadata.
    from .compact_response import _bytes
    if _bytes(res) > 12000:
        return res
    pos = list(res).index("compact") if "compact" in res else len(res)
    items = list(res.items())
    candidate = dict(items[:pos])
    candidate["outcome"] = small
    candidate.update(items[pos:])
    if "compact_bytes" in candidate:
        candidate["compact_bytes"] = 0
        for _ in range(3):
            b = _bytes(candidate)
            if b == candidate["compact_bytes"]:
                break
            candidate["compact_bytes"] = b
    # Leave the original compact response untouched when the outcome would exceed the cap.
    return guard_added_fields(candidate, res, compact=True)
