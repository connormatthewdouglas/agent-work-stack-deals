"""P127 #3: advisory/presentation tests stay off the hard gate, and clock-candidate hard-gate tests
do not change result when the wall clock moves."""
from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.job_test_classes import classify  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "check_hard_gate_clock_invariance", ROOT / "scripts" / "check_hard_gate_clock_invariance.py"
)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

# Moved off the hard-gate default (unattributed vendor-health = alert only, never resets the tree).
OFF_HARD_GATE = [
    "tests/test_publication_monitor.py::test_cli_live_default_uses_public_url_and_ci_user_agent",
    "tests/test_publication_monitor.py::test_healthy_match_is_ok",
    "tests/test_homepage_lead_key.py::test_homepage_and_rental_price_titles_fit_search_limits",
    "tests/test_relaunch_6_pages_scaffold.py::test_freshness_section_follows_build_clock_without_stale_banner",
    "tests/test_relaunch_6_pages_scaffold.py::test_template_pages_use_48h_wording[p05]",
]

# Real integrity / pricing / freshness checks that must stay hard.
STAY_HARD = [
    "tests/test_homepage_lead_key.py::test_homepage_h100_cheapest_is_fresh_on_demand_not_community",
    "tests/test_relaunch_6_pages_scaffold.py::test_stale_threshold_is_48h_degraded_hours",
    "tests/test_relaunch_6_pages_scaffold.py::test_committed_everxcloud_pages_match_committed_feed",
    "tests/test_generated_pages_match.py::test_committed_pages_match_pinned_generator",
    "tests/test_vendor_isolation.py::test_schema_invalid_feed_is_hard_gate",
    "tests/test_vendor_isolation.py::test_row_count_collapse_is_hard_gate",
]


def test_advisory_and_presentation_tests_are_alert_only_vendor_health():
    for nid in OFF_HARD_GATE:
        meta = classify(nid)
        assert meta["gate"] == "vendor_health", (nid, meta)
        assert meta["vendors"] == [], (nid, meta)  # unattributed: alert only, never quarantines a vendor


def test_integrity_tests_stay_on_the_hard_gate():
    for nid in STAY_HARD:
        assert classify(nid)["gate"] == "hard", nid


def test_hard_gate_deselects_advisory_tests_and_vendor_health_runs_them():
    # conftest keeps a test under LW_JOB_GATE=hard only when its class is hard, and under
    # LW_JOB_GATE=vendor_health only when its class is vendor_health.
    for nid in OFF_HARD_GATE:
        assert classify(nid)["gate"] != "hard"


def test_guard_never_selects_its_own_test_file():
    candidates, skipped = guard.select_candidates(ROOT)
    own = "tests/test_hard_gate_clock_isolation.py"
    assert not any(c.startswith(own) for c in candidates)
    assert own not in skipped


def test_nested_guard_run_is_skipped(monkeypatch):
    monkeypatch.setenv("LW_CLOCK_GUARD_ACTIVE", "1")
    assert guard.main(["--root", str(ROOT)]) == 0


def _mini_repo(tmp_path: Path, body: str) -> Path:
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "scripts" / "__init__.py").write_text("")
    shutil.copy(ROOT / "scripts" / "job_test_classes.py", root / "scripts" / "job_test_classes.py")
    (root / "tests" / "test_clock_case.py").write_text(body)
    return root


UNPINNED = '''from datetime import datetime, timezone

FIXED_EXPIRY = datetime(2099, 1, 1, tzinfo=timezone.utc)


def test_fixed_fixture_still_unexpired():
    assert datetime.now(timezone.utc) < FIXED_EXPIRY
'''

PINNED = '''from datetime import datetime, timezone

FIXED_EXPIRY = datetime(2099, 1, 1, tzinfo=timezone.utc)
NOW = datetime(2026, 12, 26, 2, 0, tzinfo=timezone.utc)


def test_fixed_fixture_still_unexpired():
    assert NOW < FIXED_EXPIRY
'''


def test_guard_flags_unpinned_wall_clock_hard_gate_test(tmp_path):
    root = _mini_repo(tmp_path, UNPINNED)
    candidates, skipped = guard.select_candidates(root)
    assert candidates == ["tests/test_clock_case.py::test_fixed_fixture_still_unexpired"]
    assert skipped == []
    assert guard.main(["--root", str(root), "--shift-days", "40000"]) == 1


def test_guard_passes_pinned_clock_hard_gate_test(tmp_path):
    root = _mini_repo(tmp_path, PINNED)
    assert guard.main(["--root", str(root), "--shift-days", "40000"]) == 0


def test_guard_does_not_judge_tests_moved_off_the_hard_gate(tmp_path):
    root = _mini_repo(tmp_path, UNPINNED.replace("test_clock_case", "x"))
    (root / "tests" / "test_clock_case.py").unlink()
    (root / "tests" / "test_publication_monitor.py").write_text(UNPINNED)
    candidates, _ = guard.select_candidates(root)
    assert candidates == []


def test_repository_clock_candidates_are_invariant():
    candidates, _ = guard.select_candidates(ROOT)
    assert candidates, "expected some clock-candidate hard-gate tests"
    assert not any(c.startswith("tests/test_publication_monitor.py") for c in candidates)
    assert guard.main(["--root", str(ROOT)]) == 0
