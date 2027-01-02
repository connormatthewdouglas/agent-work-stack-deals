"""Tests for the opt-in release pytest runner. Uses tiny temporary suites only."""
from __future__ import annotations

import json
import pytest
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "run_release_pytest.py"
SCRIPT = ROOT / "scripts" / "check_latest_scout_import.sh"
sys.path.insert(0, str(ROOT / "scripts"))
import run_release_pytest as rrp  # noqa: E402


def _stable(text: str) -> str:
    import re
    return re.sub(r"in [0-9.]+s", "in Xs", text)


def _suite(tmp: Path) -> Path:
    d = tmp / "suite"
    (d / "tests").mkdir(parents=True)
    (d / "tests" / "test_alpha.py").write_text(
        "def test_a():\n    assert True\n\ndef test_b():\n    assert True\n",
        encoding="utf-8",
    )
    (d / "tests" / "test_beta.py").write_text(
        "def test_c():\n    assert True\n",
        encoding="utf-8",
    )
    (d / "tests" / "test_import_manifest.py").write_text(
        "def test_serial_one():\n    assert True\n",
        encoding="utf-8",
    )
    return d


def _env(**extra):
    env = os.environ.copy()
    for k in ("LW_RELEASE_PARALLEL", "LW_RELEASE_TEST_WORKERS", "LW_RELEASE_SERIAL_LIST", "PYTEST_ADDOPTS"):
        env.pop(k, None)
    env.update(extra)
    return env



def _xdist_here() -> bool:
    return subprocess.run(
        [sys.executable, "-c", "import xdist, execnet"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ).returncode == 0


def _runner_python() -> str:
    return sys.executable


def _run(cwd: Path, args, env, python: str | None = None):
    return subprocess.run(
        [python or sys.executable, str(RUNNER), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )


def test_completeness_catches_missing_and_duplicate_ids():
    collected = ["tests/test_a.py::test_one", "tests/test_a.py::test_two"]
    missing = rrp.completeness(collected, ["tests/test_a.py::test_one"])
    assert any(p.startswith("missing ") for p in missing)
    dup = rrp.completeness(collected, collected + ["tests/test_a.py::test_two"])
    assert any(p.startswith("duplicate ") for p in dup)
    assert rrp.completeness(collected, list(collected)) == []


def test_parallel_unset_matches_plain_pytest(tmp_path):
    suite = _suite(tmp_path)
    direct = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests", "-p", "no:cacheprovider"],
        cwd=suite, env=_env(), capture_output=True, text=True,
    )
    via = _run(suite, ["-q", "tests", "-p", "no:cacheprovider"], _env())
    assert via.returncode == direct.returncode == 0
    assert _stable(via.stdout) == _stable(direct.stdout)
    assert "release-pytest:" not in via.stderr


def test_parallel_zero_matches_plain_pytest_even_if_workers_set(tmp_path):
    suite = _suite(tmp_path)
    direct = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests", "-p", "no:cacheprovider"],
        cwd=suite, env=_env(), capture_output=True, text=True,
    )
    via = _run(
        suite,
        ["-q", "tests", "-p", "no:cacheprovider"],
        _env(LW_RELEASE_PARALLEL="0", LW_RELEASE_TEST_WORKERS="2"),
    )
    assert via.returncode == direct.returncode == 0
    assert _stable(via.stdout) == _stable(direct.stdout)
    assert "release-pytest:" not in via.stderr


def test_serial_list_files_run_in_the_serial_phase(tmp_path):
    if not _xdist_here():
        pytest.skip("pytest-xdist is not installed in this interpreter")
    suite = _suite(tmp_path)
    r = _run(
        suite,
        ["-q", "tests", "-p", "no:cacheprovider"],
        _env(LW_RELEASE_TEST_WORKERS="2"),
        python=_runner_python(),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "serial phase: tests/test_import_manifest.py" in r.stderr
    assert "parallel phase: -n 2 --dist loadfile" in r.stderr
    assert "complete " in r.stderr
    assert "3 passed" in r.stdout or "passed" in r.stdout


def test_worker_crash_fails_the_run(tmp_path):
    if not _xdist_here():
        pytest.skip("pytest-xdist is not installed in this interpreter")
    suite = _suite(tmp_path)
    (suite / "tests" / "test_beta.py").write_text(
        "import os\ndef test_c():\n    os._exit(1)\n",
        encoding="utf-8",
    )
    r = _run(
        suite,
        ["-q", "tests", "-p", "no:cacheprovider"],
        _env(LW_RELEASE_TEST_WORKERS="2"),
        python=_runner_python(),
    )
    assert r.returncode != 0, r.stdout + r.stderr
    assert "release-pytest: FAIL" in r.stderr


def test_latest_import_script_keeps_serial_command_and_success_marker():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "LANTERN_DEALS_FILE=api/v1/deals.json python3 -m pytest -q tests" in text
    assert text.rstrip().endswith("echo LATEST_SCOUT_IMPORT_OK")
    assert 'LW_RELEASE_PARALLEL:-' in text
    assert "LW_RELEASE_TEST_WORKERS" in text


def _decision_block() -> str:
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("# Release-only opt-in.")
    end = text.index("echo LATEST_SCOUT_IMPORT_OK")
    return "set -eu\n" + text[start:end] + "echo LATEST_SCOUT_IMPORT_OK\n"


def _run_decision(tmp: Path, env_extra: dict) -> tuple[subprocess.CompletedProcess, str]:
    block = tmp / "block.sh"
    block.write_text(_decision_block(), encoding="utf-8")
    bindir = tmp / "bin"
    bindir.mkdir()
    log = tmp / "argv.log"
    fake = bindir / "python3"
    fake.write_text(
        "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$ARGV_LOG\"\necho '3 passed in 0.01s'\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    env = _env(**env_extra)
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    env["ARGV_LOG"] = str(log)
    p = subprocess.run(["sh", str(block)], cwd=tmp, env=env, capture_output=True, text=True)
    recorded = log.read_text(encoding="utf-8") if log.exists() else ""
    return p, recorded


def test_unset_flag_runs_original_serial_command(tmp_path):
    p, recorded = _run_decision(tmp_path, {})
    assert p.returncode == 0, p.stderr
    assert recorded.strip() == "-m pytest -q tests"
    assert "LATEST_SCOUT_IMPORT_OK" in p.stdout


def test_parallel_zero_runs_original_serial_command(tmp_path):
    p, recorded = _run_decision(tmp_path, {"LW_RELEASE_PARALLEL": "0", "LW_RELEASE_TEST_WORKERS": "3"})
    assert p.returncode == 0, p.stderr
    assert recorded.strip() == "-m pytest -q tests"
    assert "LATEST_SCOUT_IMPORT_OK" in p.stdout


def test_opt_in_calls_runner_and_keeps_success_marker(tmp_path):
    p, recorded = _run_decision(tmp_path, {"LW_RELEASE_TEST_WORKERS": "2"})
    assert p.returncode == 0, p.stderr
    assert recorded.strip() == "scripts/run_release_pytest.py -q tests"
    assert "LATEST_SCOUT_IMPORT_OK" in p.stdout


def test_missing_xdist_falls_back_to_serial(tmp_path):
    if _xdist_here():
        pytest.skip("pytest-xdist is installed in this interpreter")
    suite = _suite(tmp_path)
    r = _run(suite, ["-q", "tests", "-p", "no:cacheprovider"], _env(LW_RELEASE_TEST_WORKERS="2"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "pytest-xdist is not available; running the original serial command" in r.stderr
    assert "4 passed" in r.stdout
