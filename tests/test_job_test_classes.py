"""Every collected nodeid is classified hard-gate or vendor-health; rules are enforceable (not tautological)."""
from __future__ import annotations

import json
import os
from pathlib import Path

from scripts.job_test_classes import (  # noqa: E402
    VENDOR_HEALTH_FILES,
    VENDOR_HEALTH_PREFIXES,
    classify,
    classify_many,
    collect_nodeids,
)

ROOT = Path(__file__).resolve().parents[1]

MUST_BE_VENDOR_HEALTH = [
    "tests/test_import_wider.py::test_modal_h100_per_second_never_ranked_in_any_pricing_mode",
    "tests/test_p41_failed_probes.py::test_live_feed_lapsed_no_is_sold_out_and_no_source_is_null",
    "tests/test_sdpe30_providers.py::test_massed_compute_rows_match_official_1x_quotes",
    "tests/test_cost_pages.py::test_0327_new_h100_a100_rows_live_and_sourced",
]

MUST_BE_HARD = [
    "tests/test_job_test_classes.py::test_every_collected_nodeid_is_classified",
    "tests/test_vendor_isolation.py::test_failing_modal_assertion_quarantines_modal_and_publishes_others",
    "tests/test_vendor_isolation.py::test_schema_invalid_feed_is_hard_gate",
    "tests/test_vendor_isolation.py::test_row_count_collapse_is_hard_gate",
    "tests/test_vendor_isolation.py::test_quarantined_price_absent_from_snapshot_and_history",
    # Structural cost-page tests stay on the hard gate (B3).
    "tests/test_cost_pages.py::test_pages_math_and_exclusions",
    "tests/test_cost_pages.py::test_eligibility_fails_closed",
    "tests/test_cost_pages.py::test_out_of_stock_ranked_last_and_excluded",
    "tests/test_cost_pages.py::test_j3_page_ties_match_mcp_rule",
    "tests/test_cost_pages.py::test_0330_stale_guard_unit",
    "tests/test_cost_pages.py::test_0330_import_refuses_old_snapshot",
]


def _matches_a_rule(nodeid: str) -> bool:
    fname = Path(nodeid.split("::", 1)[0]).name
    if fname in VENDOR_HEALTH_FILES:
        return True
    return any(nodeid.startswith(prefix) or prefix in nodeid for prefix, _, _ in VENDOR_HEALTH_PREFIXES)


def test_every_collected_nodeid_is_classified():
    nodeids = collect_nodeids(ROOT)
    assert len(nodeids) > 100, f"collection looked empty: {len(nodeids)}"
    rows = classify_many(nodeids)
    by = {r["nodeid"]: r for r in rows}

    # Enforceable: health == rule match, not "whatever classify returns".
    for n in nodeids:
        want = "vendor_health" if _matches_a_rule(n) else "hard"
        assert by[n]["gate"] == want, f"{n} classified {by[n]['gate']} expected {want}"

    hard = [r for r in rows if r["gate"] == "hard"]
    health = [r for r in rows if r["gate"] == "vendor_health"]
    assert len(hard) + len(health) == len(rows)
    assert health, "vendor-health set must not be empty (Modal/p41 would stay on the hard gate)"

    # Every rule must match at least one collected nodeid (a typo must fail this test).
    for fname in VENDOR_HEALTH_FILES:
        matches = [n for n in nodeids if Path(n.split("::", 1)[0]).name == fname]
        assert matches, f"VENDOR_HEALTH_FILES {fname!r} matched no collected tests"
    for prefix, vendors, rationale in VENDOR_HEALTH_PREFIXES:
        matches = [n for n in nodeids if n.startswith(prefix) or prefix in n]
        assert matches, f"VENDOR_HEALTH_PREFIXES {prefix!r} matched no collected tests"

    for nid in MUST_BE_VENDOR_HEALTH:
        matches = [n for n in by if n.startswith(nid) or nid in n]
        assert matches, f"{nid} was not collected"
        for n in matches:
            assert by[n]["gate"] == "vendor_health", f"{n} classified {by[n]}"
    modal = [r for r in health if "Modal" in r["vendors"] and "test_modal_h100_per_second" in r["nodeid"]]
    assert modal, "Modal per-second test must be attributed to Modal"
    p41 = [r for r in health if "test_live_feed_lapsed_no_is_sold_out" in r["nodeid"]]
    assert p41 and p41[0]["vendors"] == [], "p41 live-feed is unattributed (alert only, never blocks import)"


def test_known_isolation_and_structural_cost_page_tests_stay_on_the_hard_gate():
    for nid in MUST_BE_HARD:
        assert classify(nid)["gate"] == "hard", nid


def test_every_classified_vendor_matches_a_pricing_file():
    real = set()
    for p in (ROOT / "data/gpu_pricing").glob("*.json"):
        try:
            v = json.loads(p.read_text(encoding="utf-8")).get("vendor")
        except (OSError, json.JSONDecodeError):
            continue
        if v:
            real.add(v)
    missing = []
    for fname, meta in VENDOR_HEALTH_FILES.items():
        for v in meta.get("vendors") or []:
            if v not in real:
                missing.append((fname, v))
    for prefix, vendors, _ in VENDOR_HEALTH_PREFIXES:
        for v in vendors or []:
            if v not in real:
                missing.append((prefix, v))
    assert not missing, f"classification vendors with no data/gpu_pricing file: {missing}"


def test_unset_gate_keeps_full_suite_behavior():
    assert not (os.environ.get("LW_JOB_GATE") or "").strip() or os.environ.get("LW_JOB_GATE") in ("hard", "vendor_health")
