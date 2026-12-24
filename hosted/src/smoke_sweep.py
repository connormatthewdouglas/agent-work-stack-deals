"""CMEE-66 (Delve caller audit, 2026-12-24): tag the untagged 26-call smoke sweep in /stats.json.

Delve found that 260 of 265 external tools/call hits in 2026-W51 were 10 identical 26-call sweeps across
all 19 hosted tools (ref=none, ua_class=other, src_class=other), sent as stateless tools/call requests.
hits stores only daily aggregates, so the sweep cannot be re-tagged at write time and no stored row is
changed or deleted. Instead /stats.json publishes an additive "smoke_sweep" block computed from the same
hits rows: for each UTC day, the number of whole sweep passes whose exact per-tool signature fits inside
that day's untagged (ref=none, ua_class=other, src_class=other) tool hits, the sweep calls that implies,
and the remaining untagged tool hits. The estimate is a lower bound on real usage only in the sense that
untagged calls matching the signature are attributed to the sweep; anything left over stays counted.
"""
from __future__ import annotations

# Per-pass tool counts observed identically on 2026-12-09, 12-13, 12-14, 12-15 and 12-16 (sum = 26).
SWEEP_SIGNATURE = {
    "check_alerts": 1, "compare_deals": 2, "compare_gpu_prices": 1, "create_alert": 1, "create_watch_key": 1,
    "delete_alert": 1, "delete_watch": 1, "estimate_job_cost": 3, "find_available_gpus": 1, "get_deal": 1,
    "get_price_changes": 1, "get_price_moves": 1, "get_price_trend": 1, "list_watches": 1,
    "optimize_agent_stack": 2, "optimize_stack": 2, "rebuild_quote": 3, "search_deals": 1, "watch_price": 1,
}
SWEEP_CALLS = sum(SWEEP_SIGNATURE.values())
TAG = "smoke-sweep-26"
NOTE = ("CMEE-66: additive estimate of the untagged 26-call smoke sweep (all 19 hosted tools in a fixed mix, "
        "ref=none, ua_class=other, src_class=other; Delve audit 2026-12-24). Per UTC day, sweep_passes is the "
        "largest k such that k times the signature fits inside that day's untagged tool hits; sweep_tool_calls "
        "= 26 x sweep_passes; untagged_tool_calls_excluding_sweep = untagged_tool_calls - sweep_tool_calls. "
        "Stored hits rows are unchanged; this is a read-time tag, labelled smoke-sweep-26.")


def _untagged(row) -> bool:
    return (row.get("kind") == "tool" and row.get("ref") == "none"
            and row.get("ua_class") == "other" and row.get("src_class") == "other")


def day_passes(counts: dict) -> int:
    return min(int(counts.get(t, 0)) // n for t, n in SWEEP_SIGNATURE.items())


def summarize(hits) -> dict:
    days = {}
    for row in hits or []:
        try:
            if _untagged(row):
                d = days.setdefault(row["day"], {})
                d[row["name"]] = d.get(row["name"], 0) + int(row.get("n") or 0)
        except Exception:
            continue
    out_days = []
    for day in sorted(days, reverse=True):
        counts = days[day]
        total = sum(counts.values())
        k = day_passes(counts)
        out_days.append({
            "day": day,
            "untagged_tool_calls": total,
            "sweep_passes": k,
            "sweep_tool_calls": k * SWEEP_CALLS,
            "untagged_tool_calls_excluding_sweep": total - k * SWEEP_CALLS,
            "sweep_tag": TAG if k else None,
        })
    return {"smoke_sweep_note": NOTE, "smoke_sweep": {"signature": dict(SWEEP_SIGNATURE),
                                                       "calls_per_pass": SWEEP_CALLS, "days": out_days}}
