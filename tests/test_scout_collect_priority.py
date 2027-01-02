"""Overdue full collections take priority over multi-refresh; isolated temporary state only."""
import ast
import fcntl
import hashlib
import importlib.util
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests._scheduler_pins import staged_scheduler_hashes  # noqa: E402

DOCS = ROOT / "docs" / "scout-collect-priority"
COLLECT = "--run-scout-collect"
MULTI = "--run-scout-multi-refresh"
SLOT = datetime(2027, 1, 2, 12, 25, tzinfo=timezone.utc)
OFF_SLOT = datetime(2027, 1, 2, 12, 6, tzinfo=timezone.utc)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load():
    path = DOCS / "scheduler.py.patched"
    spec = importlib.util.spec_from_loader("scout_priority_scheduler", loader=None)
    mod = importlib.util.module_from_spec(spec)
    mod.__file__ = str(path)
    exec(compile(path.read_text(), str(path), "exec"), mod.__dict__)
    return mod


class Proc:
    def __init__(self, alive=True):
        self.alive = alive

    def poll(self):
        return None if self.alive else 0


class Env:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.ops = tmp_path / "ops"
        (self.ops / "logs").mkdir(parents=True)
        (self.ops / "locks").mkdir()
        (tmp_path / "wrapper").mkdir()
        self.s = load()
        self.running = {}
        self.logs = []
        self.spawned = []
        self.alive = True
        self.scan = []

    def set_ok(self, job, when):
        p = self.ops / "logs" / f"{job}.last_ok"
        if when is None:
            p.unlink(missing_ok=True)
        else:
            p.write_text(self.s.iso(when) + "\n")

    def prepare(self, t, collect="fresh", multi="fresh"):
        self.set_ok("scout-collect", {
            "fresh": t - timedelta(hours=1),
            "overdue": t - timedelta(hours=9),
            "missing": None,
        }[collect])
        self.set_ok("scout-multi-refresh", t - timedelta(minutes=5 if multi == "fresh" else 60))

    def spawn(self, cmd):
        if COLLECT in cmd:
            self.spawned.append(("collect", cmd[-1]))
        elif MULTI in cmd:
            self.spawned.append(("multi", cmd[-1]))
        return Proc(self.alive)

    def tick(self, t):
        self.spawned = []
        self.s.tick(t, str(self.ops), self.running, self.spawn, None,
                    scan=lambda: self.scan, lock_held=lambda ops: False, log=self.logs.append)
        return self.spawned

    def priority_logs(self):
        return [line for line in self.logs if "skipped scout-multi-refresh" in line and "giving priority" in line]

    def multi_state(self):
        return self.s.read_catchup(str(self.ops), "scout-multi-refresh")

    def collect(self, t, outcome, why="catch-up"):
        script = self.tmp / "collector.sh"
        w = self.tmp / "wrapper" / "cron-run-cycle-test.log"
        bodies = {
            "fail": "exit 1",
            "ok": "exit 0",
            "exception": None,
            "lock": f'echo "[x] START cron wrapper" >> "{w}"\n'
                    f'echo "[x] SKIP: out/.scout.lock is held; exit 0" >> "{w}"\nexit 0',
            "wrapper_lock": f'echo "[x] SKIP: another cron wrapper run holds logs/.cron_run_cycle.lock (exit 0)" >> "{w}"\nexit 0',
        }
        if outcome == "exception":
            original = self.s.subprocess.Popen

            def broken(*args, **kwargs):
                raise OSError("simulated launch failure")
            self.s.subprocess.Popen = broken
            script.write_text("#!/bin/bash\nexit 0\n")
        else:
            script.write_text("#!/bin/bash\n" + bodies[outcome] + "\n")
        script.chmod(0o755)
        try:
            return self.s.run_scout_collect(ops=str(self.ops), script=str(script), why=why,
                                            log_dir=str(self.tmp / "wrapper"), now_fn=lambda: t)
        finally:
            if outcome == "exception":
                self.s.subprocess.Popen = original


@pytest.fixture
def e(tmp_path):
    return Env(tmp_path)


@pytest.mark.parametrize("t,multi", [(SLOT, "fresh"), (OFF_SLOT, "stale"), (SLOT, "stale")])
@pytest.mark.parametrize("collect", ["overdue", "missing"])
def test_multi_refresh_skipped_when_collect_overdue_without_counting_attempt(e, t, multi, collect):
    e.prepare(t, collect=collect, multi=multi)
    previous = e.ops / "logs" / "scout-multi-refresh.catchup"
    previous.write_text('{"last_attempt": "2027-01-02T10:00:00Z", "attempts": 2, "why": "catch-up"}')
    before = previous.read_bytes()

    assert e.tick(t) == [("collect", "catch-up")]
    assert previous.read_bytes() == before
    assert len(e.priority_logs()) == 1


@pytest.mark.parametrize("t", [SLOT, OFF_SLOT])
def test_overdue_collect_in_backoff_still_defers_multi_refresh(e, t):
    e.prepare(t, collect="overdue", multi="stale")
    e.s.record_attempt(str(e.ops), "scout-collect", t - timedelta(minutes=5), "start catch-up")
    assert e.tick(t) == []
    assert e.multi_state() == {}
    assert len(e.priority_logs()) == 1

    # The deferred refresh is eligible as soon as the full collection succeeds.
    e.set_ok("scout-collect", t + timedelta(minutes=1))
    assert e.tick(t + timedelta(minutes=2)) == [("multi", "catch-up")]
    assert e.multi_state()["attempts"] == 1


@pytest.mark.parametrize("t,multi,expected", [
    (SLOT, "fresh", [("multi", "scheduled")]),
    (OFF_SLOT, "stale", [("multi", "catch-up")]),
    (OFF_SLOT, "fresh", []),
])
def test_multi_refresh_runs_normally_when_collect_is_fresh(e, t, multi, expected):
    e.prepare(t, multi=multi)
    assert e.tick(t) == expected
    assert not e.priority_logs()


@pytest.mark.parametrize("seconds,expected", [(0, [("multi", "scheduled")]), (1, [("collect", "catch-up")])])
def test_collect_eight_hour_threshold_is_unchanged(e, seconds, expected):
    e.prepare(SLOT)
    e.set_ok("scout-collect", SLOT - timedelta(hours=8, seconds=seconds))
    assert e.tick(SLOT) == expected


@pytest.mark.parametrize("t,collect", [
    (SLOT, "overdue"),
    (OFF_SLOT, "overdue"),
    (datetime(2027, 1, 2, 15, 45, tzinfo=timezone.utc), "fresh"),
    (datetime(2027, 1, 2, 15, 45, tzinfo=timezone.utc), "overdue"),
    (datetime(2027, 1, 2, 9, 15, tzinfo=timezone.utc), "fresh"),
])
def test_collect_starts_first_when_both_due_in_same_tick(e, t, collect):
    e.prepare(t, collect=collect, multi="stale")
    spawned = e.tick(t)
    assert len(spawned) == 1 and spawned[0][0] == "collect"
    assert e.multi_state() == {}
    assert len(e.priority_logs()) == 1


def test_collect_that_already_finished_in_same_tick_still_has_priority(e):
    t = datetime(2027, 1, 2, 15, 45, tzinfo=timezone.utc)
    e.prepare(t, multi="stale")
    e.alive = False
    assert e.tick(t) == [("collect", "scheduled")]
    assert e.multi_state() == {}


@pytest.mark.parametrize("active", ["scheduled", "catch-up", "external", "lock"])
@pytest.mark.parametrize("t", [SLOT, OFF_SLOT])
def test_running_collect_defers_multi_refresh_even_when_last_success_is_fresh(e, active, t):
    e.prepare(t, multi="stale")
    fd = None
    if active == "scheduled":
        e.running["scout-collect-0915"] = Proc()
    elif active == "catch-up":
        e.running["catchup:scout-collect"] = Proc()
    elif active == "external":
        e.scan = [["python3", "scheduler.py", COLLECT, "manual"]]
    else:
        fd = open(e.ops / "locks" / "scout-collect.lock", "w")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        assert e.tick(t) == []
        assert e.multi_state() == {}
        assert len(e.priority_logs()) == 1
    finally:
        if fd:
            fd.close()


def test_repeated_deferral_limits_log_volume_and_preserves_attempts(e):
    e.prepare(OFF_SLOT, collect="overdue", multi="stale")
    e.running["catchup:scout-collect"] = Proc()
    for seconds in range(0, 600, 20):
        t = OFF_SLOT + timedelta(seconds=seconds)
        e.spawned = []
        e.s.tick(t, str(e.ops), e.running, e.spawn, None, scan=lambda: [],
                 lock_held=lambda ops: False, log=e.logs.append)
        assert e.spawned == []
    assert len(e.priority_logs()) == 1
    assert e.multi_state() == {}


@pytest.mark.parametrize("failure", ["fail", "exception"])
def test_three_nonlock_catchup_failures_release_priority_until_success(e, failure):
    e.prepare(OFF_SLOT, collect="overdue", multi="stale")
    e.alive = False

    assert e.collect(OFF_SLOT, failure) == 1
    assert e.collect(OFF_SLOT, "lock") == 0
    # A leftover lock-skip entry must not affect the following failure run.
    (e.tmp / "wrapper" / "cron-run-cycle-test.log").unlink()
    assert e.collect(OFF_SLOT, failure) == 1
    assert e.collect(OFF_SLOT, "wrapper_lock") == 0
    (e.tmp / "wrapper" / "cron-run-cycle-test.log").unlink()
    assert e.s._read_priority(str(e.ops))["failures"] == 2

    assert not any(job == "multi" for job, _ in e.tick(OFF_SLOT))

    assert e.collect(OFF_SLOT, failure) == 1
    e.s = load()  # persisted across a scheduler restart
    e.running.clear()
    assert e.s._read_priority(str(e.ops))["failures"] == 3

    t = OFF_SLOT + timedelta(minutes=1)
    assert e.tick(t) == [("multi", "catch-up")]
    e.running.clear()
    t = SLOT
    e.set_ok("scout-multi-refresh", t - timedelta(minutes=1))
    e.s.record_attempt(str(e.ops), "scout-collect", t, "start catch-up")
    assert e.tick(t) == [("multi", "scheduled")]

    assert e.collect(t + timedelta(minutes=1), "ok") == 0
    assert e.s._read_priority(str(e.ops)) == {}
    e.running.clear()
    later = t + timedelta(hours=9)
    e.prepare(later, collect="overdue", multi="stale")
    assert e.tick(later) == [("collect", "catch-up")]


def test_lock_skips_preserve_priority_but_time_bound_allows_one_refresh(e):
    e.prepare(OFF_SLOT, collect="overdue", multi="stale")
    for _ in range(4):
        assert e.collect(OFF_SLOT, "lock") == 0
    assert e.s._read_priority(str(e.ops)).get("failures", 0) == 0

    def check(t):
        # Keep the collector in backoff so only multi-refresh is considered.
        e.running.clear()
        e.s.record_attempt(str(e.ops), "scout-collect", t, "start catch-up")
        return e.tick(t)

    assert check(OFF_SLOT) == []
    assert check(OFF_SLOT + timedelta(minutes=119)) == []
    assert e.multi_state() == {}
    assert check(OFF_SLOT + timedelta(minutes=120)) == [("multi", "catch-up")]
    assert check(OFF_SLOT + timedelta(minutes=151)) == []
    assert check(OFF_SLOT + timedelta(minutes=271)) == [("multi", "catch-up")]


def test_priority_state_is_not_changed_by_duplicate_collect_runner(e):
    e.prepare(OFF_SLOT, collect="overdue")
    with open(e.ops / "locks" / "scout-collect.lock", "w") as fd:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert e.collect(OFF_SLOT, "fail") == 75
    assert e.s._read_priority(str(e.ops)) == {}


def existing_test_module(name):
    spec = importlib.util.spec_from_file_location(name + "_priority", ROOT / "tests" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_staged_scheduler_orig_matches_live_and_patch_applies(tmp_path):
    original = DOCS / "scheduler.py.orig"
    patched = (DOCS / "scheduler.py.patched").read_bytes()
    assert (DOCS / "SHA256SUMS.orig").read_text().split() == [sha(original), "scheduler.py"]

    tree = ast.parse((ROOT / "tests" / "test_eod_snapshot_rescue.py").read_text())
    live = next(
        Path(ast.literal_eval(n.value.args[0]))
        for n in tree.body if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "LIVE_SCHEDULER" for t in n.targets)
    )
    if live.is_file():
        assert sha(live) in {sha(original), hashlib.sha256(patched).hexdigest()} | staged_scheduler_hashes()

    work = tmp_path / "a"
    work.mkdir()
    shutil.copyfile(original, work / "scheduler.py")
    for flags in (["--dry-run"], []):
        cp = subprocess.run(["patch", "--batch", *flags, "-p0", "-i", str(DOCS / "scheduler.py.patch")],
                            cwd=tmp_path, capture_output=True, text=True, timeout=30)
        assert cp.returncode == 0, cp.stdout + cp.stderr
    assert (work / "scheduler.py").read_bytes() == patched
    compile(patched, "scheduler.py", "exec")


@pytest.mark.parametrize("name,test_name,attr", [
    ("test_eod_snapshot_rescue", "test_staged_scheduler_orig_matches_live_and_patch_applies", "LIVE_SCHEDULER"),
    ("test_scheduler_keepalive", "test_orig_hashes_match_live_ops_or_report_drift", "LIVE_OPS"),
    ("test_scheduler_scout_collect", "test_live_scheduler_matches_orig_or_patched", "LIVE"),
    ("test_scheduler_scout_multi_refresh", "test_live_scheduler_matches_orig_or_patched", "LIVE"),
])
def test_existing_pin_tests_accept_simulated_install_and_reject_unknown(e, monkeypatch, name, test_name, attr):
    mod = existing_test_module(name)
    simulated = e.ops / "scheduler.py"
    if attr == "LIVE_OPS":
        monkeypatch.setattr(mod, "_sums", lambda: {"scheduler.py": sha(DOCS / "scheduler.py.orig")})
        monkeypatch.setattr(mod, attr, e.ops)
    else:
        monkeypatch.setattr(mod, attr, simulated)

    def check(content, suffix):
        simulated.write_bytes(content)
        fn = getattr(mod, test_name)
        if name == "test_eod_snapshot_rescue":
            work = e.tmp / suffix
            work.mkdir()
            fn(work)
        else:
            fn()

    check((DOCS / "scheduler.py.patched").read_bytes(), "accepted")
    assert sha(DOCS / "scheduler.py.patched") in staged_scheduler_hashes()
    check((DOCS / "scheduler.py.orig").read_bytes(), "original")
    with pytest.raises(AssertionError):
        check((DOCS / "scheduler.py.patched").read_bytes() + b"\n# unknown scheduler\n", "unknown")
