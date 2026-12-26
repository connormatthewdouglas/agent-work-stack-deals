"""P130: read-time exclusion of the automated 19-tool (26-call) synthetic sweep from external demand.

Stored rows are unchanged; the additive /stats.json blocks are computed from hits + demand_daily.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "hosted" / "src"))
import smoke_sweep  # noqa: E402

SIG = smoke_sweep.SWEEP_SIGNATURE
DEMAND_TOOLS = ("compare_gpu_prices", "estimate_job_cost", "optimize_agent_stack")


def hit(day, name, n, ref="none", ua="other", src="other", kind="tool"):
    return {"day": day, "kind": kind, "name": name, "ref": ref, "ua_class": ua, "src_class": src, "n": n}


def sweep_hits(day, passes=1, ref="none", ua="other", src="other"):
    return [hit(day, tool, n * passes, ref, ua, src) for tool, n in SIG.items()]


def drow(day, tool, n):
    return {"day": day, "tool": tool, "gpu_family": "H100", "region_group": "any",
            "price_tier": "on-demand", "cheapest_provider": "Hyperstack", "n": n}


def sweep_demand(day, passes=1):
    """External demand rows the sweep itself produces: 1 compare + 3 estimate + 2 optimize per pass."""
    return [drow(day, t, SIG[t] * passes) for t in DEMAND_TOOLS]


def run(hits, demand, weekly=None):
    return smoke_sweep.synthetic_filter(hits, demand, weekly)


def day_row(out, day):
    rows = [d for d in out["demand_excluding_synthetic_sweep"]["days"] if d["day"] == day]
    assert len(rows) == 1, rows
    return rows[0]


# ---- sweep detection and exclusion -----------------------------------------------------------------
def test_signature_covers_all_19_tools_and_6_demand_calls_per_pass():
    assert len(SIG) == 19
    assert smoke_sweep.DEMAND_CALLS_PER_PASS == 6
    assert {t: SIG[t] for t in DEMAND_TOOLS} == {
        "compare_gpu_prices": 1, "estimate_job_cost": 3, "optimize_agent_stack": 2}


def test_full_sweep_is_excluded_from_external_demand_and_disclosed():
    out = run(sweep_hits("2026-12-14", 6), sweep_demand("2026-12-14", 6))
    d = day_row(out, "2026-12-14")
    assert d["sweep_passes"] == 6
    assert d["external"] == 36
    assert d["synthetic_sweep_excluded"] == 36
    assert d["external_excluding_synthetic_sweep"] == 0
    assert d["synthetic_sweep_excluded_by_tool"] == {
        "compare_gpu_prices": 6, "estimate_job_cost": 18, "optimize_agent_stack": 12}
    excluded = out["synthetic_sweep_excluded_demand"]
    assert sum(r["n"] for r in excluded) == 36
    assert {r["traffic_class"] for r in excluded} == {"synthetic-sweep"}
    assert out["demand_excluding_synthetic_sweep"]["by_day_tool"] == []


def test_sweep_plus_real_untagged_calls_keeps_the_real_remainder():
    # Dec 25 shape: 6 passes (36 demand calls) + 1 untagged estimate_job_cost; plus tagged external refs.
    hits = sweep_hits("2026-12-25", 6) + [hit("2026-12-25", "estimate_job_cost", 1)]
    demand = sweep_demand("2026-12-25", 6) + [drow("2026-12-25", "estimate_job_cost", 1),
                                             drow("2026-12-25", "compare_gpu_prices", 5),
                                             drow("2026-12-25", "estimate_job_cost", 9),
                                             drow("2026-12-25", "optimize_agent_stack", 1)]
    d = day_row(run(hits, demand), "2026-12-25")
    assert d["external"] == 52
    assert d["synthetic_sweep_excluded"] == 36
    assert d["external_excluding_synthetic_sweep"] == 16
    assert d["external_excluding_synthetic_sweep_by_tool"] == {
        "compare_gpu_prices": 5, "estimate_job_cost": 10, "optimize_agent_stack": 1}


def test_plan_window_shape_312_of_399():
    hits, demand = [], []
    # 52 passes across Dec 1-25 = 312 sweep demand calls; 87 other external demand calls.
    for day, k in (("2026-12-04", 13), ("2026-12-07", 7), ("2026-12-08", 3), ("2026-12-09", 2),
                   ("2026-12-13", 1), ("2026-12-14", 6), ("2026-12-15", 3), ("2026-12-16", 1),
                   ("2026-12-24", 10), ("2026-12-25", 6)):
        hits += sweep_hits(day, k)
        demand += sweep_demand(day, k)
    demand += [drow("2026-12-07", "estimate_job_cost", 40), drow("2026-12-07", "compare_gpu_prices", 30),
               drow("2026-12-24", "estimate_job_cost", 17)]
    hits += [hit("2026-12-07", "estimate_job_cost", 40), hit("2026-12-07", "compare_gpu_prices", 30),
             hit("2026-12-24", "estimate_job_cost", 17)]
    out = run(hits, demand)
    days = [d for d in out["demand_excluding_synthetic_sweep"]["days"] if "2026-12-01" <= d["day"] <= "2026-12-25"]
    ext = sum(d["external"] for d in days)
    exc = sum(d["synthetic_sweep_excluded"] for d in days)
    assert (ext, exc, ext - exc) == (399, 312, 87)


# ---- legitimate callers are not excluded -----------------------------------------------------------
def test_legitimate_multi_tool_caller_missing_one_signature_tool_is_not_excluded():
    # Calls 18 of the 19 tools, many times, but never list_watches: not a whole sweep pass.
    hits = [hit("2026-12-18", t, n * 4) for t, n in SIG.items() if t != "list_watches"]
    demand = [drow("2026-12-18", t, SIG[t] * 4) for t in DEMAND_TOOLS]
    d = day_row(run(hits, demand), "2026-12-18")
    assert d["sweep_passes"] == 0
    assert d["synthetic_sweep_excluded"] == 0
    assert d["external_excluding_synthetic_sweep"] == 24


def test_legitimate_returning_caller_across_days_and_weeks_is_not_excluded():
    hits, demand = [], []
    for day in ("2026-12-08", "2026-12-10", "2026-12-12", "2026-12-15", "2026-12-17"):
        hits += [hit(day, "compare_gpu_prices", 2, ref="colony"),
                 hit(day, "estimate_job_cost", 3, ref="colony"),
                 hit(day, "find_available_gpus", 1, ref="colony")]
        demand += [drow(day, "compare_gpu_prices", 2), drow(day, "estimate_job_cost", 3)]
    weekly = [{"iso_week": "2026-W51", "distinct_callers": 4, "callers_3plus_days": 1, "null_reason": None},
              {"iso_week": "2026-W50", "distinct_callers": 3, "callers_3plus_days": 1, "null_reason": None}]
    out = run(hits, demand, weekly)
    assert out["synthetic_sweep_excluded_demand"] == []
    for d in out["demand_excluding_synthetic_sweep"]["days"]:
        assert d["synthetic_sweep_excluded"] == 0
        assert d["external_excluding_synthetic_sweep"] == d["external"] == 5
    for w in out["weekly_returning_users"]:
        assert w["callers_3plus_days"] == 1
        assert w["synthetic_sweep_callers_removed"] == 0


def test_tagged_sweep_shaped_traffic_is_not_counted_as_untagged_sweep():
    # Same 19-tool mix but tagged ref=smoke / ua ci: already outside headline external demand.
    hits = sweep_hits("2026-12-19", 3, ref="smoke")
    demand = [drow("2026-12-19", "estimate_job_cost", 2)]
    d = day_row(run(hits, demand), "2026-12-19")
    assert d["sweep_passes"] == 0
    assert d["external_excluding_synthetic_sweep"] == 2


def test_tagged_external_demand_is_never_subtracted_beyond_untagged_hits():
    # Sweep of 1 pass plus a tagged external ref that also called estimate_job_cost; only untagged share excluded.
    hits = sweep_hits("2026-12-16", 1) + [hit("2026-12-16", "estimate_job_cost", 1, ref="colony")]
    demand = sweep_demand("2026-12-16", 1) + [drow("2026-12-16", "estimate_job_cost", 1)]
    d = day_row(run(hits, demand), "2026-12-16")
    assert d["synthetic_sweep_excluded_by_tool"]["estimate_job_cost"] == 3
    assert d["external_excluding_synthetic_sweep"] == 1


def test_exclusion_never_exceeds_external_demand_recorded():
    # Demand table recorded fewer rows than the hits signature implies: cleaned count floors at 0, never negative.
    hits = sweep_hits("2026-12-13", 2)
    demand = [drow("2026-12-13", "estimate_job_cost", 1)]
    d = day_row(run(hits, demand), "2026-12-13")
    assert d["external_excluding_synthetic_sweep"] == 0
    assert d["synthetic_sweep_excluded"] == 1


# ---- weekly returning-user measurement -------------------------------------------------------------
def test_weekly_returning_users_repeat_weekly_callers_and_add_clean_demand():
    hits = sweep_hits("2026-12-14", 6) + sweep_hits("2026-12-15", 3) + [hit("2026-12-17", "estimate_job_cost", 2)]
    demand = sweep_demand("2026-12-14", 6) + sweep_demand("2026-12-15", 3) + [drow("2026-12-17", "estimate_job_cost", 2)]
    weekly = [{"iso_week": "2026-W51", "distinct_callers": 25, "callers_3plus_days": 0, "null_reason": None},
              {"iso_week": "2026-W49", "distinct_callers": 216, "callers_3plus_days": None,
               "null_reason": "tools_call_evidence_not_recorded", "callers_3plus_days_unfiltered_legacy": 58}]
    out = run(hits, demand, weekly)
    w51 = [w for w in out["weekly_returning_users"] if w["iso_week"] == "2026-W51"][0]
    assert w51["distinct_callers"] == 25 and w51["callers_3plus_days"] == 0
    assert w51["synthetic_sweep_callers_removed"] == 0
    assert w51["sweep_passes"] == 9
    assert w51["external_demand_calls"] == 56
    assert w51["synthetic_sweep_excluded_demand_calls"] == 54
    assert w51["external_demand_calls_excluding_synthetic_sweep"] == 2
    w49 = [w for w in out["weekly_returning_users"] if w["iso_week"] == "2026-W49"][0]
    # Uncovered weeks keep null + reason; never turned into 0.
    assert w49["callers_3plus_days"] is None
    assert w49["null_reason"] == "tools_call_evidence_not_recorded"


def test_excluded_counts_reconcile_with_clean_counts():
    hits = sweep_hits("2026-12-24", 10) + [hit("2026-12-24", "compare_gpu_prices", 10),
                                          hit("2026-12-24", "estimate_job_cost", 10)]
    demand = sweep_demand("2026-12-24", 10) + [drow("2026-12-24", "compare_gpu_prices", 10),
                                              drow("2026-12-24", "estimate_job_cost", 11)]
    out = run(hits, demand)
    tot = out["demand_excluding_synthetic_sweep"]["totals"]
    assert tot["external"] == tot["synthetic_sweep_excluded"] + tot["external_excluding_synthetic_sweep"]
    assert tot["synthetic_sweep_excluded"] == sum(r["n"] for r in out["synthetic_sweep_excluded_demand"])
    assert tot["external_excluding_synthetic_sweep"] == sum(
        r["n"] for r in out["demand_excluding_synthetic_sweep"]["by_day_tool"])
    assert tot == {"external": 81, "synthetic_sweep_excluded": 60, "external_excluding_synthetic_sweep": 21}


def test_existing_smoke_sweep_block_unchanged_and_bad_input_safe():
    hits = sweep_hits("2026-12-14", 6)
    before = smoke_sweep.summarize(hits)
    run(hits, sweep_demand("2026-12-14", 6))
    assert smoke_sweep.summarize(hits) == before
    out = run(None, None, None)
    assert out["demand_excluding_synthetic_sweep"]["days"] == []
    out = run([{"bad": 1}, None], [{"day": "x"}], [{"no": "week"}])
    assert isinstance(out["weekly_returning_users"], list)


def test_entry_publishes_additive_p130_blocks():
    src = (ROOT / "hosted" / "src" / "entry.py").read_text()
    blk = src[src.index('if path == "/stats.json"'):src.index('if path == "/internal/watch-events"')]
    assert "smoke_sweep.synthetic_filter(" in blk
    assert "smoke_sweep.summarize(" in blk
    assert "**await demand.stats(self.env.DB)" in blk and "weekly_callers.stats(" in blk


def test_public_note_has_no_internal_names():
    note = smoke_sweep.P130_NOTE.lower()
    for bad in ("delve", "trial", "bjorn", "brain", "frosty", "core ·", "relay"):
        assert bad not in note


def test_tagged_smoke_sweep_does_not_inflate_exclusion_of_real_external_demand():
    # A tagged (ref=smoke) 19-tool sweep is already outside headline demand; it must not raise sweep_passes
    # and eat legitimate untagged external demand on the same day.
    hits = sweep_hits("2026-12-19", 5, ref="smoke") + [hit("2026-12-19", "estimate_job_cost", 2),
                                                      hit("2026-12-19", "compare_gpu_prices", 1)]
    demand = [drow("2026-12-19", "estimate_job_cost", 2), drow("2026-12-19", "compare_gpu_prices", 1)]
    out = run(hits, demand)
    d = day_row(out, "2026-12-19")
    assert d["sweep_passes"] == 0
    assert d["synthetic_sweep_excluded"] == 0
    assert d["external_excluding_synthetic_sweep"] == 3
    assert out["synthetic_sweep_excluded_demand"] == []


def test_other_ua_class_sweep_shape_is_not_untagged():
    hits = sweep_hits("2026-12-20", 4, ua="mcp:python-sdk") + [hit("2026-12-20", "optimize_agent_stack", 2)]
    demand = [drow("2026-12-20", "optimize_agent_stack", 2)]
    d = day_row(run(hits, demand), "2026-12-20")
    assert d["sweep_passes"] == 0
    assert d["external_excluding_synthetic_sweep"] == 2
