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


# ---- P130: strip the automated 19-tool (26-call) synthetic sweep from external demand, read time only ----------
# The sweep is untagged (ref=none, ua_class=other, src_class=other), so demand.traffic_class() files its
# compare_gpu_prices / estimate_job_cost / optimize_agent_stack calls as "external". Stored demand rows are not
# changed (no D1 write, no schema change). Instead /stats.json gets additive blocks that, per UTC day and demand
# tool, attribute min(sweep_passes x signature count, that day's untagged hits for the tool, that day's external
# demand for the tool) to the sweep and publish the remainder. demand_daily itself is unchanged.
DEMAND_TOOLS = ("compare_gpu_prices", "estimate_job_cost", "optimize_agent_stack")
DEMAND_CALLS_PER_PASS = sum(SWEEP_SIGNATURE[t] for t in DEMAND_TOOLS)
EXCLUDED_CLASS = "synthetic-sweep"

P130_NOTE = (
    "P130: additive read-time exclusion of the automated 19-tool synthetic test traffic (the untagged 26-call "
    "smoke sweep, see smoke_sweep) from external demand. demand_daily and demand_daily_by_class are unchanged. "
    "Per UTC day and demand tool, synthetic_sweep_excluded = min(sweep_passes x signature count for that tool, "
    "that day's untagged (ref=none, ua_class=other, src_class=other) hits for that tool, that day's "
    "traffic_class=external demand for that tool); external_excluding_synthetic_sweep = external - "
    "synthetic_sweep_excluded. Only whole sweep passes count, so untagged calls left over after the whole passes "
    "stay counted as external. Excluded calls are disclosed, not hidden: synthetic_sweep_excluded_demand lists "
    "them per day and tool, and traffic_class synthetic-sweep appears only in this additive block. Days whose "
    "demand rows are all pre-migration legacy are not split (external 0 there). weekly_returning_users repeats "
    "weekly_callers unchanged: the sweep sends stateless tools/call requests without initialize, and "
    "weekly_callers records a caller only from an initialize handshake, so no sweep caller is in "
    "weekly_callers and none is removed; the block adds that week's external demand calls excluding the sweep."
)


def _int(v) -> int:
    try:
        return int(v or 0)
    except Exception:
        return 0


def _untagged_demand_hits(hits) -> dict:
    out = {}
    for row in hits or []:
        try:
            if _untagged(row) and row.get("name") in DEMAND_TOOLS:
                d = out.setdefault(row["day"], {})
                d[row["name"]] = d.get(row["name"], 0) + _int(row.get("n"))
        except Exception:
            continue
    return out


def _external_demand(demand_daily) -> dict:
    out = {}
    for row in demand_daily or []:
        try:
            tool = row.get("tool")
            if tool in DEMAND_TOOLS:
                d = out.setdefault(row["day"], {})
                d[tool] = d.get(tool, 0) + _int(row.get("n"))
        except Exception:
            continue
    return out


def _iso_week_of(day: str) -> str:
    from datetime import date
    y, w, _ = date.fromisoformat(str(day)).isocalendar()
    return f"{y}-W{w:02d}"


def synthetic_filter(hits, demand_daily, weekly=None) -> dict:
    """Additive P130 blocks. Never raises; never changes stored rows or existing stats keys."""
    try:
        passes = {d["day"]: _int(d.get("sweep_passes")) for d in summarize(hits)["smoke_sweep"]["days"]}
        unt = _untagged_demand_hits(hits)
        ext = _external_demand(demand_daily)
        days = sorted(set(ext) | {d for d, k in passes.items() if k and d in unt}, reverse=True)
        by_day, excluded_rows, clean_rows = [], [], []
        weeks = {}
        tot = {"external": 0, "excluded": 0, "clean": 0}
        for day in days:
            k = passes.get(day, 0)
            e_by, x_by, c_by = {}, {}, {}
            for tool in DEMAND_TOOLS:
                e = ext.get(day, {}).get(tool, 0)
                u = unt.get(day, {}).get(tool, 0)
                x = min(k * SWEEP_SIGNATURE[tool], u, e) if k else 0
                e_by[tool], x_by[tool], c_by[tool] = e, x, e - x
                if x:
                    excluded_rows.append({"day": day, "tool": tool, "traffic_class": EXCLUDED_CLASS, "n": x})
                if e - x:
                    clean_rows.append({"day": day, "tool": tool, "n": e - x})
            e_n, x_n = sum(e_by.values()), sum(x_by.values())
            by_day.append({
                "day": day,
                "sweep_passes": k,
                "external": e_n,
                "synthetic_sweep_excluded": x_n,
                "external_excluding_synthetic_sweep": e_n - x_n,
                "external_by_tool": e_by,
                "synthetic_sweep_excluded_by_tool": x_by,
                "external_excluding_synthetic_sweep_by_tool": c_by,
            })
            tot["external"] += e_n
            tot["excluded"] += x_n
            tot["clean"] += e_n - x_n
            try:
                wk = _iso_week_of(day)
            except Exception:
                continue
            b = weeks.setdefault(wk, {"external": 0, "excluded": 0, "clean": 0, "sweep_passes": 0})
            b["external"] += e_n
            b["excluded"] += x_n
            b["clean"] += e_n - x_n
            b["sweep_passes"] += k
        wk_rows = []
        seen = set()
        for w in (weekly or []):
            try:
                wk = w.get("iso_week")
            except Exception:
                continue
            seen.add(wk)
            b = weeks.get(wk, {"external": 0, "excluded": 0, "clean": 0, "sweep_passes": 0})
            wk_rows.append({
                "iso_week": wk,
                "distinct_callers": w.get("distinct_callers"),
                "callers_3plus_days": w.get("callers_3plus_days"),
                "null_reason": w.get("null_reason"),
                "synthetic_sweep_callers_removed": 0,
                "sweep_passes": b["sweep_passes"],
                "external_demand_calls": b["external"],
                "synthetic_sweep_excluded_demand_calls": b["excluded"],
                "external_demand_calls_excluding_synthetic_sweep": b["clean"],
            })
        for wk in sorted(set(weeks) - seen, reverse=True):
            b = weeks[wk]
            wk_rows.append({
                "iso_week": wk,
                "distinct_callers": None,
                "callers_3plus_days": None,
                "null_reason": "weekly_callers_row_not_published",
                "synthetic_sweep_callers_removed": 0,
                "sweep_passes": b["sweep_passes"],
                "external_demand_calls": b["external"],
                "synthetic_sweep_excluded_demand_calls": b["excluded"],
                "external_demand_calls_excluding_synthetic_sweep": b["clean"],
            })
        return {
            "synthetic_telemetry_note": P130_NOTE,
            "demand_excluding_synthetic_sweep": {
                "sweep_tag": TAG,
                "demand_calls_per_pass": DEMAND_CALLS_PER_PASS,
                "totals": {
                    "external": tot["external"],
                    "synthetic_sweep_excluded": tot["excluded"],
                    "external_excluding_synthetic_sweep": tot["clean"],
                },
                "days": by_day,
                "by_day_tool": clean_rows,
            },
            "synthetic_sweep_excluded_demand": excluded_rows,
            "weekly_returning_users": wk_rows,
        }
    except Exception:
        return {
            "synthetic_telemetry_note": P130_NOTE,
            "demand_excluding_synthetic_sweep": {"sweep_tag": TAG, "demand_calls_per_pass": DEMAND_CALLS_PER_PASS,
                                                 "totals": None, "days": [], "by_day_tool": [],
                                                 "null_reason": "synthetic_filter_unavailable"},
            "synthetic_sweep_excluded_demand": [],
            "weekly_returning_users": [],
        }

