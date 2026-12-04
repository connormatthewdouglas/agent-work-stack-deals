"""B2: vendor_health fail-closed behavior and real pytest nodeids."""
from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from scripts.job_test_classes import classify
from scripts.vendor_health import parse_pytest_nodeids, runner_decision, main as vh_main

HARD_TEST = "tests/test_vendor_isolation.py::test_schema_invalid_feed_is_hard_gate"
HEALTH_TEST = "tests/test_sdpe30_providers.py::test_massed_compute_rows_match_official_1x_quotes"


def test_parses_class_based_nodeid_from_pytest_output(tmp_path: Path):
    testfile = tmp_path / "test_cls_probe.py"
    testfile.write_text(textwrap.dedent("""
        class TestX:
            def test_a(self):
                assert False, "class-based failure"
    """), encoding="utf-8")
    import subprocess, sys
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=short", str(testfile)],
                       cwd=tmp_path, capture_output=True, text=True)
    text = (p.stdout or "") + "\n" + (p.stderr or "")
    assert p.returncode == 1
    ids = parse_pytest_nodeids(text)
    assert any(i.endswith("test_cls_probe.py::TestX::test_a") or i.endswith("TestX::test_a") for i in ids), ids
    # Must not invent a path like test_civo_probe/TestX.py
    assert not any("/TestX.py" in i for i in ids)


def test_import_error_in_vendor_health_module_is_reset(tmp_path: Path):
    # Simulate pytest rc=2 (collection/import error) with no parsed '::' nodeids.
    d = runner_decision(2, [])
    assert d["action"] == "reset" and "rc=2" in d["reason"]
    reports = tmp_path / "reports"
    rc = vh_main(["--pre", str(tmp_path), "--root", str(tmp_path), "--job", "gpu-refresh",
                  "--report-dir", str(reports), "--skip-pytest", "--inject-returncode", "2"])
    assert rc == 3
    latest = (reports / "vendor-health-gpu-refresh-latest.json").read_text(encoding="utf-8")
    assert "rc=2" in latest or "not a handled test failure" in latest


def test_odd_pytest_rc_is_reset(tmp_path: Path):
    d = runner_decision(4, [])
    assert d["action"] == "reset"
    rc = vh_main(["--pre", str(tmp_path), "--root", str(tmp_path), "--job", "gpu-refresh",
                  "--report-dir", str(tmp_path / "r"), "--skip-pytest", "--inject-returncode", "4"])
    assert rc == 3


def test_rc1_with_no_parsed_failures_is_reset(tmp_path: Path):
    d = runner_decision(1, [])
    assert d["action"] == "reset" and "no parsed failures" in d["reason"]
    rc = vh_main(["--pre", str(tmp_path), "--root", str(tmp_path), "--job", "gpu-refresh",
                  "--report-dir", str(tmp_path / "r"), "--skip-pytest", "--inject-returncode", "1"])
    assert rc == 3


def test_hard_gate_failure_is_reset_not_alert_only(tmp_path: Path):
    assert classify(HARD_TEST)["gate"] == "hard"
    d = runner_decision(1, [HARD_TEST])
    assert d["action"] == "reset" and d["hard_failures"]
    rc = vh_main(["--pre", str(tmp_path), "--root", str(tmp_path), "--job", "gpu-refresh",
                  "--report-dir", str(tmp_path / "r"), "--skip-pytest",
                  "--inject-failures", HARD_TEST, "--inject-returncode", "1"])
    assert rc == 3
    # Must not have quarantined anyone
    import json
    payload = json.loads((tmp_path / "r" / "vendor-health-gpu-refresh-latest.json").read_text())
    assert payload["quarantined"] == []
    assert payload["reset_reason"]


def test_vendor_health_failure_is_handled():
    assert classify(HEALTH_TEST)["gate"] == "vendor_health"
    d = runner_decision(1, [HEALTH_TEST])
    assert d["action"] == "handled" and not d["hard_failures"]
