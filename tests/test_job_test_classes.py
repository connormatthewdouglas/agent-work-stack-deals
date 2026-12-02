"""Every collected nodeid is classified hard-gate or vendor-health; known freeze-risk tests are vendor-health."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

from scripts.job_test_classes import classify, classify_many, collect_nodeids  # noqa: E402

MUST_BE_VENDOR_HEALTH = [
    "tests/test_import_wider.py::test_modal_h100_per_second_never_ranked_in_any_pricing_mode",
    "tests/test_p41_failed_probes.py::test_live_feed_lapsed_no_is_sold_out_and_no_source_is_null",
    "tests/test_sdpe30_providers.py::test_massed_compute_rows_match_official_1x_quotes",
]

MUST_BE_HARD = [
    "tests/test_job_test_classes.py::test_every_collected_nodeid_is_classified",
    "tests/test_vendor_isolation.py::test_failing_modal_assertion_quarantines_modal_and_publishes_others",
    "tests/test_vendor_isolation.py::test_schema_invalid_feed_is_hard_gate",
    "tests/test_vendor_isolation.py::test_row_count_collapse_is_hard_gate",
]


def test_every_collected_nodeid_is_classified():
    nodeids = collect_nodeids(ROOT)
    assert len(nodeids) > 100, f"collection looked empty: {len(nodeids)}"
    rows = classify_many(nodeids)
    missing = [r["nodeid"] for r in rows if r["gate"] not in ("hard", "vendor_health")]
    assert not missing
    hard = [r for r in rows if r["gate"] == "hard"]
    health = [r for r in rows if r["gate"] == "vendor_health"]
    assert len(hard) + len(health) == len(rows)
    assert health, "vendor-health set must not be empty (Modal/p41 would stay on the hard gate)"
    # Default unclassified → hard; the known freeze-risk tests must not fall through.
    by = {r["nodeid"]: r for r in rows}
    for nid in MUST_BE_VENDOR_HEALTH:
        matches = [n for n in by if n.startswith(nid) or nid in n]
        assert matches, f"{nid} was not collected"
        for n in matches:
            assert by[n]["gate"] == "vendor_health", f"{n} classified {by[n]}"
    modal = [r for r in health if "Modal" in r["vendors"] and "test_modal_h100_per_second" in r["nodeid"]]
    assert modal, "Modal per-second test must be attributed to Modal"
    p41 = [r for r in health if "test_live_feed_lapsed_no_is_sold_out" in r["nodeid"]]
    assert p41 and p41[0]["vendors"] == [], "p41 live-feed is unattributed (alert only, never blocks import)"


def test_known_isolation_tests_stay_on_the_hard_gate():
    for nid in MUST_BE_HARD:
        assert classify(nid)["gate"] == "hard", nid


def test_unset_gate_keeps_full_suite_behavior():
    # The hook is a no-op when LW_JOB_GATE is unset; this test only documents the contract.
    assert not (os.environ.get("LW_JOB_GATE") or "").strip() or os.environ.get("LW_JOB_GATE") in ("hard", "vendor_health")
