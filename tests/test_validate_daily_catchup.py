import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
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
    assert h.started == [start + timedelta(minutes=m) for m in range(0, 6 * 60, gap)][:3]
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


def state(h):
    return json.loads((h.ops / "logs" / f"{JOB}.catchup").read_text())


def capped_tick(h, now, logs):
    h.now = now

    def log(line):
        if "catch-up stopped" in line:
            logs.append(line)
    h.keep_others_fresh()
    return h.mod.run_catchup(now, str(h.ops), h.running, h.spawn,
                             scan=lambda: h.scan, lock_held=lambda _: h.busy, log=log)


def test_cap_stops_after_three_and_notifies_once(h):
    assert h.mod.CATCHUP_MAX_ATTEMPTS == {JOB: 3}
    h.behavior = "fail"
    start = SLOT + timedelta(minutes=10)
    logs = []
    cap_alert = h.ops / "logs" / f"ALERT-{JOB}-catchup.txt"

    # Deferral on a busy pipeline does not consume an attempt.
    h.busy = True
    assert capped_tick(h, start - timedelta(minutes=1), logs) == []
    h.busy = False

    for hour in range(3):
        if hour == 2:
            h.behavior = "hold"
        assert capped_tick(h, start + timedelta(hours=hour), logs) == [JOB]
    assert state(h)["catchup_attempts"] == 3

    # Wait for the final attempt to finish before reporting exhaustion.
    third = h.running[f"catchup:{JOB}"]
    h.scan = [["/bin/bash", f"{h.ops}/lw_job.sh", JOB]]
    capped_tick(h, start + timedelta(hours=2, minutes=1), logs)
    assert logs == [] and not cap_alert.exists()
    third.done = True
    h.scan = []
    h.behavior = "fail"
    h.alert()

    for minute in range(2, 21 * 60, 10):
        t = start + timedelta(hours=2, minutes=minute)
        if t >= SLOT + timedelta(days=1):
            break
        if minute == 302:
            h.restart()
        assert capped_tick(h, t, logs) == []

    assert h.started == [start + timedelta(hours=i) for i in range(3)]
    assert len(logs) == 1 and "catch-up stopped after 3 attempts" in logs[0]
    assert cap_alert.read_text() == logs[0] + "\n"
    assert (h.ops / "logs" / f"ALERT-{JOB}.txt").read_text() == "failure"
    assert state(h)["cap_notified"] is True


@pytest.mark.parametrize("miss_next_slot", [False, True])
def test_cap_resets_at_next_daily_slot(h, miss_next_slot):
    h.behavior = "fail"
    logs = []
    start = SLOT + timedelta(hours=13)  # 00:17 UTC, after midnight but before the next slot
    for hour in range(4):
        capped_tick(h, start + timedelta(hours=hour), logs)
    assert len(h.started) == 3
    assert len(logs) == 1

    next_slot = SLOT + timedelta(days=1)
    assert capped_tick(h, next_slot - timedelta(seconds=1), logs) == []

    if miss_next_slot:
        first = next_slot + timedelta(minutes=5)
        assert capped_tick(h, first, logs) == [JOB]
        assert state(h)["catchup_attempts"] == 1
        for hour in range(1, 5):
            capped_tick(h, first + timedelta(hours=hour), logs)
        assert len(h.started) == 6
    else:
        h.tick(next_slot)
        assert h.started[-1] == next_slot
        # The regular run does not consume any of the three catch-up attempts.
        for hour in range(1, 6):
            capped_tick(h, next_slot + timedelta(hours=hour), logs)
        assert h.started[3:] == [next_slot + timedelta(hours=i) for i in range(4)]
    assert state(h)["catchup_attempts"] == 3
    assert len(logs) == 2


@pytest.mark.parametrize("prior_attempts", [2, 3])
def test_success_resets_cap_and_clears_alert(h, prior_attempts):
    h.behavior = "fail"
    logs = []
    start = SLOT + timedelta(minutes=10)
    for hour in range(prior_attempts):
        assert capped_tick(h, start + timedelta(hours=hour), logs) == [JOB]
    capped_tick(h, start + timedelta(hours=prior_attempts - 1, minutes=1), logs)
    cap_alert = h.ops / "logs" / f"ALERT-{JOB}-catchup.txt"
    assert cap_alert.exists() == (prior_attempts == 3)

    success = start + timedelta(hours=3)
    h.mark_ok(success)
    assert capped_tick(h, success + timedelta(minutes=1), logs) == []
    assert not cap_alert.exists()
    # Success resets the counter independently of the daily-slot boundary.
    assert h.mod.capped_catchup_count(state(h), success + timedelta(minutes=1), success) == 0

    # Shorten the freshness window in this test to observe a fresh allowance in the same episode.
    later = success + timedelta(hours=1)
    h.mod.CATCHUP = {**h.mod.CATCHUP, JOB: (0, [JOB])}
    assert capped_tick(h, later, logs) == [JOB]
    assert state(h)["catchup_attempts"] == 1
    assert not state(h).get("cap_notified")


@pytest.mark.parametrize("job", ["gpu-refresh", "lium-collect", "backup", "verda-recite"])
def test_other_catchup_entries_remain_unlimited(h, job):
    launched = []

    def spawn(cmd):
        launched.append(cmd)
        return Proc()

    for hour in range(8):
        now = SLOT + timedelta(hours=hour)
        for other in h.mod.CATCHUP:
            target = h.ops / "logs" / f"{other}.last_ok"
            if other == job:
                target.unlink(missing_ok=True)
            else:
                target.write_text(h.mod.iso(now))
        result = h.mod.run_catchup(now, str(h.ops), h.running, spawn,
                                   scan=lambda: [], lock_held=lambda _: False)
        assert result == [job]

    assert len(launched) == 8
    saved = json.loads((h.ops / "logs" / f"{job}.catchup").read_text())
    assert set(saved) == {"last_attempt", "attempts", "why"}
    assert saved["attempts"] == 8
    assert not list((h.ops / "logs").glob("ALERT-*-catchup.txt"))


@pytest.mark.parametrize("name,test_name,attr", [
    ("test_eod_snapshot_rescue", "test_staged_scheduler_orig_matches_live_and_patch_applies", "LIVE_SCHEDULER"),
    ("test_scheduler_keepalive", "test_orig_hashes_match_live_ops_or_report_drift", "LIVE_OPS"),
    ("test_scheduler_scout_collect", "test_live_scheduler_matches_orig_or_patched", "LIVE"),
    ("test_scheduler_scout_multi_refresh", "test_live_scheduler_matches_orig_or_patched", "LIVE"),
])
def test_simulated_installed_patch_passes_generic_pins(tmp_path, monkeypatch, name, test_name, attr):
    spec = importlib.util.spec_from_file_location(name + "_validate_pins", ROOT / "tests" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)
    spec.loader.exec_module(mod)

    ops = tmp_path / "simulated-ops"
    ops.mkdir()
    live = ops / "scheduler.py"
    live.write_bytes((DOCS / "scheduler.py.patched").read_bytes())
    if attr == "LIVE_OPS":
        original = mod._sums()["scheduler.py"]
        monkeypatch.setattr(mod, "_sums", lambda: {"scheduler.py": original})
        monkeypatch.setattr(mod, attr, ops)
    else:
        monkeypatch.setattr(mod, attr, live)

    def check(directory):
        directory.mkdir()
        fn = getattr(mod, test_name)
        if name == "test_eod_snapshot_rescue":
            fn(directory)
        else:
            fn()

    assert sha(live) in staged_scheduler_hashes()
    check(tmp_path / "accepted")
    monkeypatch.setattr(sys.modules[__name__], "LIVE", live)
    test_staged_orig_matches_live()

    live.write_bytes(live.read_bytes() + b"\n# unknown scheduler\n")
    with pytest.raises(AssertionError):
        check(tmp_path / "rejected")
    with pytest.raises(AssertionError):
        test_staged_orig_matches_live()
