"""CMEE-66 (Delve caller audit, 2026-12-24): compact create_alert follow-up hint on hosted answers.

Hosted only. After a successful estimate_job_cost, compare_gpu_prices or find_available_gpus call, the
hosted worker adds a top-level "monitor_hint" object with the exact create_alert arguments for the
top-ranked row (its stable rate_id and its current hourly price as threshold_usd, direction "below"),
plus how to poll check_alerts. It never creates an alert, never invents a price: when the answer has no
ranked row with a numeric hourly price, monitor_hint is null and monitor_hint_null_reason says why.
The stdio package is unchanged (create_alert is a hosted-only tool).
"""
from __future__ import annotations

import math

TOOLS = ("estimate_job_cost", "compare_gpu_prices", "find_available_gpus")
_LIST_KEYS = {"estimate_job_cost": ("results",), "compare_gpu_prices": ("results",),
              "find_available_gpus": ("available",)}
_PRICE_KEYS = ("hourly_usd", "hourly_usd_per_gpu", "price_usd")
NOTE = ("Hosted only, opt-in, poll-only: call create_alert with these arguments to get an alert_token "
        "(shown once), then poll check_alerts after the daily feed refresh (~10:23 UTC). threshold_usd is "
        "the top-ranked hourly price in this answer; direction 'below' fires at or below it. Alerts never "
        "fire on rows older than 48 hours (those are listed in skipped_stale). Nothing is created unless "
        "you call create_alert.")


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return v if math.isfinite(v) and v >= 0 else None


def _top_row(tool, out):
    for key in _LIST_KEYS[tool]:
        rows = out.get(key)
        if isinstance(rows, list):
            for r in rows:
                if isinstance(r, dict):
                    return r
    return None


def build(tool, out):
    """Return (hint, null_reason)."""
    row = _top_row(tool, out)
    if row is None:
        return None, "no_ranked_row"
    rid = row.get("rate_id")
    if not (isinstance(rid, str) and rid.startswith("r_")):
        return None, "top_row_has_no_rate_id"
    price = None
    for k in _PRICE_KEYS:
        price = _num(row.get(k))
        if price is not None:
            break
    if price is None:
        return None, "top_row_has_no_hourly_price"
    return {
        "tool": "create_alert",
        "arguments": {"rate_id": rid, "threshold_usd": price, "direction": "below"},
        "poll_with": "check_alerts",
        "basis": {"rate_id": rid, "vendor": row.get("vendor") or row.get("advertiser"), "gpu": row.get("gpu"),
                  "hourly_usd": price},
        "note": NOTE,
    }, None


def add(body, result):
    """Add monitor_hint to a hosted tools/call result in place. Never raises; never touches errors."""
    try:
        if not isinstance(body, dict) or body.get("method") != "tools/call":
            return result
        params = body.get("params") if isinstance(body.get("params"), dict) else {}
        tool = params.get("name")
        if tool not in TOOLS:
            return result
        out = result.get("structuredContent")
        if not isinstance(out, dict) or out.get("ok") is not True or "monitor_hint" in out:
            return result
        hint, reason = build(tool, out)
        out["monitor_hint"] = hint
        if hint is None:
            out["monitor_hint_null_reason"] = reason
        content = result.get("content")
        if isinstance(content, list) and content and isinstance(content[0], dict) and content[0].get("type") == "text":
            import json
            content[0]["text"] = json.dumps(out)
        return result
    except Exception:
        return result
