"""Staged scheduler wiring for the advisory repeated-failure check; temporary directories only."""
import ast
import fcntl
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import run_hardgate_repeat_watch as runner  # noqa: E402
from tests._scheduler_pins import staged_scheduler_hashes  # noqa: E402

DOCS = ROOT / "docs" / "hardgate-repeat-watch"
def _live_scheduler():
    # Reuse the live location already defined by the existing scheduler tests.
    tree = ast.parse((ROOT / "tests" / "test_eod_snapshot_rescue.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "LIVE_SCHEDULER" for t in node.targets
        ):
            return Path(ast.literal_eval(node.value.args[0]))
    raise RuntimeError("existing scheduler test does not define LIVE_SCHEDULER")


LIVE = _live_scheduler()
NOW = "2026-12-30T12:35:00Z"
TEST = "tests/test_quote_receipts.py::test_ids_stable_across_sort_order"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_scheduler(tmp_path, monkeypatch):
    path = tmp_path / "scheduler_under_test.py"
    shutil.copy2(DOCS / "scheduler.py.patched", path)
    monkeypatch.setenv("LW_SCHED_OPS", str(tmp_path / "ops"))
    spec = importlib.util.spec_from_file_location("hardgate_scheduler_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def ops(tmp_path):
    base = tmp_path / "host"
    d = base / "ops"
    (d / "logs").mkdir(parents=True)
    (d / "locks").mkdir()
    (base / "repo").symlink_to(ROOT, target_is_directory=True)
    return d


def repeated(ops):
    for hour in (10, 11):
        (ops / "logs" / f"import-job-20261230T{hour:02d}0000Z.log").write_text(
            f"FAILED {TEST}\n1 failed, 10 passed in 1.00s\n"
        )


def job(mod):
    entries = [j for j in mod.J if j[0] == "hardgate-repeat-watch"]
    assert len(entries) == 1
    return entries[0]


def invoke(mod, ops, *extra):
    cmd = list(job(mod)[1])
    # Use this checkout for direct runner tests; scheduler path itself is checked separately.
    cmd[-2] = str(ROOT / "scripts" / "run_hardgate_repeat_watch.py")
    cmd[-1] = str(ops)
    cmd.extend(["--now", NOW, *extra])
    return subprocess.run(cmd, capture_output=True, text=True, timeout=30)


def test_staged_original_matches_live_and_patch_applies(tmp_path):
    original = DOCS / "scheduler.py.orig"
    sums = (DOCS / "SHA256SUMS.orig").read_text().split()
    assert sums == [sha(original), "scheduler.py"]
    if LIVE.is_file():
        # Before installation live equals .orig; afterward it equals .patched.
        assert sha(LIVE) in {sha(original), sha(DOCS / "scheduler.py.patched")} | staged_scheduler_hashes()
    work = tmp_path / "scheduler.py"
    shutil.copy2(original, work)
    for flags in (["--dry-run"], []):
        cp = subprocess.run(
            ["patch", *flags, "-p1", "-i", str(DOCS / "scheduler.py.patch")],
            cwd=tmp_path, capture_output=True, text=True, timeout=30,
        )
        assert cp.returncode == 0, cp.stdout + cp.stderr
    assert work.read_bytes() == (DOCS / "scheduler.py.patched").read_bytes()


def test_scheduler_entry_is_hourly_independent_and_bounded(tmp_path, monkeypatch):
    mod = load_scheduler(tmp_path, monkeypatch)
    name, cmd, minute, hour, dow = job(mod)
    assert (minute, hour, dow) == (35, "*", "*")
    assert sum(mod.match(minute, 35) and mod.match(hour, h) for h in range(24)) == 24
    assert cmd == [
        "/bin/sh", "-c", '"$@"; exit 0', name,
        sys.executable, "-B",
        f"{tmp_path / 'ops'}/../repo/scripts/run_hardgate_repeat_watch.py",
        str(tmp_path / "ops"),
    ]
    assert mod.job_of(cmd) is None
    assert name not in mod.CATCHUP
    assert all("lw_job.sh" not in part and "pipeline.lock" not in part for part in cmd)
    assert runner.TIMEOUT_S == 60
    patch = (DOCS / "scheduler.py.patch").read_text()
    assert patch.count("@@") == 2
    assert "CATCHUP" not in patch


def test_scheduled_command_uses_own_lock_and_ignores_pipeline_lock(tmp_path, monkeypatch, ops):
    mod = load_scheduler(tmp_path, monkeypatch)
    repeated(ops)
    cmd = list(job(mod)[1])
    cmd[-2] = f"{ops}/../repo/scripts/run_hardgate_repeat_watch.py"
    cmd[-1] = str(ops)
    cmd += ["--now", NOW]
    assert (ops / ".." / "repo" / "scripts" / "run_hardgate_repeat_watch.py").resolve() == (
        ROOT / "scripts" / "run_hardgate_repeat_watch.py"
    )
    pipeline = ops / "locks" / "pipeline.lock"
    with pipeline.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with (ops / "locks" / "hardgate-repeat-watch.lock").open("a") as own:
            fcntl.flock(own, fcntl.LOCK_EX | fcntl.LOCK_NB)
            cp = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            assert cp.returncode == 0, cp.stderr
            assert not (ops / "logs" / "watchdog.log").exists()

        # Initial run: neither the checker state nor the notes file exists.
        assert not (ops / "logs" / "hardgate-repeat-state.json").exists()
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        assert cp.returncode == 0, cp.stderr
        notes = (ops / "logs" / "watchdog.log").read_text()
        assert TEST in notes and "likely owner=engine" in notes
        assert len(json.loads((ops / "logs" / "hardgate-repeat-state.json").read_text())) == 1

        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        assert cp.returncode == 0, cp.stderr
        assert (ops / "logs" / "watchdog.log").read_text() == notes
    assert not list((ops / "logs").glob("ALERT-*"))


@pytest.mark.parametrize("failure", ["usage", "corrupt-state", "io-error"])
def test_checker_exit_two_is_contained(tmp_path, monkeypatch, ops, failure):
    mod = load_scheduler(tmp_path, monkeypatch)
    repeated(ops)
    extra = []
    if failure == "usage":
        extra = ["--lookback-hours", "0"]
    elif failure == "corrupt-state":
        (ops / "logs" / "hardgate-repeat-state.json").write_text("invalid")
    else:
        (ops / "logs" / "watchdog.log").mkdir()
    direct = subprocess.run(
        runner.build_command(ops, ["--now", NOW, *extra]),
        capture_output=True, text=True, timeout=30,
    )
    assert direct.returncode == 2
    cp = invoke(mod, ops, *extra)
    assert cp.returncode == 0, cp.stderr
    assert "advisory check exited 2" in (ops / "logs" / "hardgate-repeat-watch.status").read_text()
    assert not list((ops / "logs").glob("ALERT-*"))


def test_missing_files_do_not_block_scheduled_checker(tmp_path, monkeypatch, ops, capsys):
    mod = load_scheduler(tmp_path, monkeypatch)
    repeated(ops)
    removed = ops / "logs" / "import-job-20261230T090000Z.log"
    removed.write_text("10 passed in 1.00s\n")
    original_read = Path.read_bytes

    def disappearing(path):
        if path == removed:
            raise FileNotFoundError(str(path))
        return original_read(path)

    from scripts import check_hardgate_repeat_failures as chk
    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", disappearing)
        assert chk.main(["--logs-dir", str(ops / "logs"), "--now", NOW]) == 0
    assert TEST in capsys.readouterr().out
    removed.unlink()

    # A log already removed by rotation and absent state/notes files are harmless.
    cp = invoke(mod, ops)
    assert cp.returncode == 0, cp.stderr
    assert TEST in (ops / "logs" / "watchdog.log").read_text()

    shutil.rmtree(ops / "logs")
    cp = invoke(mod, ops)
    assert cp.returncode == 0, cp.stderr
    assert "advisory check exited 2" in cp.stderr

    shutil.rmtree(ops)
    cp = invoke(mod, ops)
    assert cp.returncode == 0, cp.stderr


def test_scheduler_tick_launches_advisory_job_without_waiting(tmp_path, monkeypatch):
    mod = load_scheduler(tmp_path, monkeypatch)
    launched = []

    class Running:
        def poll(self):
            return None

    def spawn(cmd):
        launched.append(cmd)
        return Running()

    running = {}
    now = datetime(2026, 12, 30, 12, 35, tzinfo=timezone.utc)
    mod.tick(now, str(tmp_path / "ops"), running, spawn, None,
             scan=lambda: [], lock_held=lambda _: True)
    assert job(mod)[1] in launched
    assert "hardgate-repeat-watch" in running


def test_missing_runner_is_nonfatal(tmp_path, monkeypatch, ops):
    mod = load_scheduler(tmp_path, monkeypatch)
    cmd = list(job(mod)[1])
    cmd[-2] = str(tmp_path / "missing.py")
    cp = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert cp.returncode == 0


def test_timeout_kills_checker_and_remains_advisory(tmp_path, monkeypatch, ops):
    slow = tmp_path / "slow.py"
    slow.write_text("import time\ntime.sleep(60)\n")
    monkeypatch.setattr(runner, "CHECKER", slow)
    monkeypatch.setattr(runner, "TIMEOUT_S", 0.2)
    assert runner.main([str(ops)]) == 0
    assert "timed out" in (ops / "logs" / "hardgate-repeat-watch.status").read_text()
