import hashlib
import importlib.util
import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tests._scheduler_pins import staged_scheduler_hashes

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "validate-daily-catchup"
LIVE = Path("/workspace/lanternworks/ops/scheduler.py")
JOB = "validate-daily"
SLOT = datetime(2027, 1, 2, 11, 17, tzinfo=timezone.utc)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(tmp_path, monkeypatch, name="scheduler.py.patched"):
    path = tmp_path / ("loaded-" + name.replace(".", "-") + ".py")
    shutil.copyfile(DOCS / name, path)
    monkeypatch.setenv("LW_SCHED_OPS", str(tmp_path / "ops"))
    spec = importlib.util.spec_from_file_location("validate_daily_catchup_" + path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def apply(work, *extra):
    return subprocess.run(
        ["patch", "--batch", "-p1", *extra, "-i", str(DOCS / "scheduler.py.patch")],
        cwd=work, capture_output=True, text=True, timeout=30,
    )


def test_staged_orig_matches_live():
    sums = (DOCS / "SHA256SUMS.orig").read_text().split()
    assert sums == [sha(DOCS / "scheduler.py.orig"), "scheduler.py"]
    if LIVE.is_file():
        allowed = {sums[0], sha(DOCS / "scheduler.py.patched")} | staged_scheduler_hashes()
        assert sha(LIVE) in allowed


def test_patch_applies_cleanly(tmp_path):
    shutil.copyfile(DOCS / "scheduler.py.orig", tmp_path / "scheduler.py")
    cp = apply(tmp_path, "--dry-run")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert (tmp_path / "scheduler.py").read_bytes() == (DOCS / "scheduler.py.orig").read_bytes()
    cp = apply(tmp_path)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert (tmp_path / "scheduler.py").read_bytes() == (DOCS / "scheduler.py.patched").read_bytes()
    compile((tmp_path / "scheduler.py").read_text(), "scheduler.py", "exec")


@pytest.mark.parametrize("reverse", [False, True])
def test_stacks_with_hardgate_repeat_watch(tmp_path, reverse):
    other = ROOT / "docs" / "hardgate-repeat-watch"
    shutil.copyfile(other / "scheduler.py.orig", tmp_path / "scheduler.py")
    patches = [other / "scheduler.py.patch", DOCS / "scheduler.py.patch"]
    if reverse:
        patches.reverse()
    for p in patches:
        cp = subprocess.run(["patch", "--batch", "-p1", "-i", str(p)], cwd=tmp_path,
                            capture_output=True, text=True, timeout=30)
        assert cp.returncode == 0, cp.stdout + cp.stderr
    assert (tmp_path / "scheduler.py").read_bytes() == (DOCS / "scheduler.py.patched").read_bytes()


def test_catchup_entry_and_bounds(tmp_path, monkeypatch):
    orig = load(tmp_path, monkeypatch, "scheduler.py.orig")
    new = load(tmp_path, monkeypatch)
    assert JOB not in orig.CATCHUP
    assert new.CATCHUP[JOB] == (26, ["validate-daily"])
    assert {k: v for k, v in new.CATCHUP.items() if k != JOB} == orig.CATCHUP
    assert list(new.CATCHUP)[-1] == JOB
    assert new.RETRY_MIN == 30
    assert new.ALERT_RETRY_MIN == 60
    assert [j for j in new.J if j[0] == JOB] == [
        (JOB, [f"{new.OPS}/lw_job.sh", JOB], 17, 11, "*")
    ]


class Proc:
    def __init__(self):
        self.done = True

    def poll(self):
        return 0 if self.done else None


class Harness:
    def __init__(self, tmp_path, monkeypatch):
        self.tmp = tmp_path
        self.monkeypatch = monkeypatch
        self.ops = tmp_path / "ops"
        (self.ops / "logs").mkdir(parents=True)
        (self.ops / "locks").mkdir()
        self.mod = load(tmp_path, monkeypatch)
        self.running = {}
        self.started = []
        self.now = SLOT
        self.behavior = "success"
        self.busy = False
        self.scan = []
        self.key = None
        self.disable_scout()

    def disable_scout(self):
        self.mod.run_scout_catchup = lambda *a, **k: False
        self.mod.run_multi_catchup = lambda *a, **k: False

    def mark_ok(self, when):
        (self.ops / "logs" / f"{JOB}.last_ok").write_text(self.mod.iso(when))
        (self.ops / "logs" / f"ALERT-{JOB}.txt").unlink(missing_ok=True)

    def alert(self):
        (self.ops / "logs" / f"ALERT-{JOB}.txt").write_text("failure")

    def spawn(self, cmd):
        p = Proc()
        if self.mod.job_of(cmd) == JOB:
            self.started.append(self.now)
            if self.behavior == "success":
                self.mark_ok(self.now + timedelta(seconds=1))
            elif self.behavior == "fail":
                self.alert()
            elif self.behavior == "fail-no-alert":
                pass
            elif self.behavior == "hold":
                p.done = False
        return p

    def keep_others_fresh(self):
        for job in self.mod.CATCHUP:
            if job != JOB:
                (self.ops / "logs" / f"{job}.last_ok").write_text(self.mod.iso(self.now))

    def catchup(self, now):
        self.now = now
        self.keep_others_fresh()
        return self.mod.run_catchup(now, str(self.ops), self.running, self.spawn,
                                    scan=lambda: self.scan, lock_held=lambda _: self.busy)

    def tick(self, now):
        self.now = now
        self.keep_others_fresh()
        self.key = self.mod.tick(now, str(self.ops), self.running, self.spawn, self.key,
                                 scan=lambda: self.scan, lock_held=lambda _: self.busy)

    def restart(self):
        self.running = {}
        self.key = None
        self.mod = load(self.tmp, self.monkeypatch)
        self.disable_scout()


@pytest.fixture
def h(tmp_path, monkeypatch):
    return Harness(tmp_path, monkeypatch)


def test_missed_slot_triggers_one_catchup(h):
    previous = SLOT - timedelta(days=1)
    h.mark_ok(previous)
    # The scheduler was frozen across SLOT and resumes afterwards.
    assert h.catchup(SLOT + timedelta(hours=1)) == []
    assert h.catchup(previous + timedelta(hours=26)) == []  # exactly 26 h is still fresh
    due = previous + timedelta(hours=26, seconds=1)
    assert h.catchup(due) == [JOB]
    assert h.started == [due]
    state = json.loads((h.ops / "logs" / f"{JOB}.catchup").read_text())
    assert state["attempts"] == 1
    assert state["why"].startswith("catch-up:")
    for minutes in range(10, 24 * 60, 10):
        assert h.catchup(due + timedelta(minutes=minutes)) == []
    h.restart()
    assert h.catchup(due + timedelta(hours=24)) == []
    assert len(h.started) == 1


def test_fresh_last_ok_does_not_catch_up(h):
    h.mark_ok(SLOT)
    assert h.catchup(SLOT + timedelta(hours=1)) == []
    assert h.catchup(SLOT + timedelta(hours=26)) == []
    assert h.started == []
    assert not (h.ops / "logs" / f"{JOB}.catchup").exists()


def test_missing_last_ok_catches_up_once(h):
    assert h.catchup(SLOT + timedelta(minutes=5)) == [JOB]
    assert h.catchup(SLOT + timedelta(hours=3)) == []
    assert len(h.started) == 1


def test_normal_days_run_once_per_day(h):
    h.mark_ok(SLOT - timedelta(days=1))
    # Check every slot, the following minutes, and the 26-hour boundaries across several days.
    offsets = [0, 1, 29, 30, 60, 119, 120, 121, 180, 600, 1439]
    for day in range(4):
        for minute in offsets:
            t = SLOT + timedelta(days=day, minutes=minute)
            h.tick(t)
            h.tick(t + timedelta(seconds=20))
    assert h.started == [SLOT + timedelta(days=day) for day in range(4)]


@pytest.mark.parametrize("alert,gap", [(False, 30), (True, 60)])
def test_failed_retries_are_rate_limited_across_restarts(h, alert, gap):
    h.behavior = "fail" if alert else "fail-no-alert"
    h.mark_ok(SLOT - timedelta(days=3))
    start = SLOT + timedelta(minutes=10)
    for minute in range(0, 6 * 60, 5):
        if minute == 125:
            h.restart()
        h.catchup(start + timedelta(minutes=minute))
    assert h.started == [start + timedelta(minutes=m) for m in range(0, 6 * 60, gap)]
    state = json.loads((h.ops / "logs" / f"{JOB}.catchup").read_text())
    assert state["attempts"] == len(h.started)


def test_failed_scheduled_run_waits_before_catchup(h):
    h.behavior = "fail"
    h.mark_ok(SLOT - timedelta(days=3))
    h.tick(SLOT)
    assert h.started == [SLOT]
    h.tick(SLOT + timedelta(minutes=59))
    assert h.started == [SLOT]
    h.tick(SLOT + timedelta(minutes=60))
    assert h.started == [SLOT, SLOT + timedelta(minutes=60)]


def test_busy_pipeline_defers_without_consuming_attempt(h):
    h.busy = True
    t = SLOT + timedelta(minutes=10)
    assert h.catchup(t) == []
    assert not (h.ops / "logs" / f"{JOB}.catchup").exists()
    h.busy = False
    assert h.catchup(t + timedelta(minutes=1)) == [JOB]


def test_running_job_is_not_duplicated(h):
    h.scan = [["/bin/bash", f"{h.ops}/lw_job.sh", JOB]]
    t = SLOT + timedelta(minutes=10)
    assert h.catchup(t) == []
    h.scan = []
    h.behavior = "hold"
    assert h.catchup(t) == [JOB]
    # A live catch-up process is detected through the process scan.
    h.scan = [["/bin/bash", f"{h.ops}/lw_job.sh", JOB]]
    assert h.catchup(t + timedelta(hours=2)) == []
    # The next scheduled slot does not launch a duplicate while catch-up is still running.
    h.tick(SLOT + timedelta(days=1))
    assert h.started == [t]
