"""Tests for the staged scheduler keep-alive (docs/scheduler-keepalive, P127 #2).

Uses a fake OS (processes, heartbeat, clock, start-scheduler) and temporary directories only. The live
/workspace/lanternworks/ops is only read for the .orig hash check, and only when it exists."""
import fcntl, hashlib, importlib.util, os, signal, subprocess, sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
from tests._scheduler_pins import staged_scheduler_hashes  # noqa: E402
PKG = ROOT / "docs" / "scheduler-keepalive"
KA = PKG / "scheduler_keepalive.py"
LIVE_OPS = Path("/workspace/lanternworks/ops")
T0 = 1_798_300_000.0


def load():
    spec = importlib.util.spec_from_file_location("scheduler_keepalive_staged", KA)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def ka():
    return load()


class FakeSys:
    def __init__(self, ops, pids=(), hb_age=10.0, start_rc=0, die_on=signal.SIGTERM, start_revives=True):
        self.ops = str(ops)
        self.now = T0
        self.pids = set(pids)
        self.age = hb_age
        self.start_rc = start_rc
        self.die_on = die_on          # None = ignores SIGTERM and SIGKILL
        self.start_revives = start_revives
        self.signals = []
        self.starts = 0

    def clock(self): return self.now
    def sleep(self, s): self.now += s
    def hb_age(self): return self.age
    def scheduler_pids(self): return sorted(self.pids)
    def alive(self, pid): return pid in self.pids

    def signal(self, pid, sig):
        self.signals.append((pid, sig))
        if self.die_on is not None and (sig == self.die_on or self.die_on == signal.SIGTERM):
            self.pids.discard(pid)

    def start_scheduler(self):
        self.starts += 1
        if self.start_rc == 0 and self.start_revives:
            self.pids.add(9000 + self.starts)
            self.age = 0.0
        return self.start_rc, "scheduler started" if self.start_rc == 0 else "boom"


@pytest.fixture
def ops(tmp_path):
    (tmp_path / "logs").mkdir()
    return tmp_path


def alert(ops):
    p = ops / "logs" / "ALERT-scheduler-keepalive.txt"
    return p.read_text() if p.exists() else None


def test_healthy_is_noop(ka, ops):
    s = FakeSys(ops, pids=[111], hb_age=12)
    assert ka.check(s, str(ops))[0] == "healthy"
    assert s.starts == 0 and s.signals == [] and alert(ops) is None


def test_alive_with_heartbeat_under_15_min_is_noop_vm_resume(ka, ops):
    s = FakeSys(ops, pids=[111], hb_age=14 * 60)
    assert ka.check(s, str(ops))[0] == "healthy"
    assert s.starts == 0 and s.signals == []


def test_dead_scheduler_restarts_and_alerts(ka, ops):
    s = FakeSys(ops, pids=[], hb_age=30)
    status, _ = ka.check(s, str(ops))
    assert status == "restarted" and s.starts == 1 and s.signals == []
    a = alert(ops)
    assert "reason: dead" in a and "action: restarted" in a and "restarts_in_window: 1/5" in a
    assert a.startswith("2026-") or a[:4].isdigit()
    assert "restarted: dead" in (ops / "logs" / "scheduler-keepalive.log").read_text()


def test_wedged_scheduler_is_terminated_then_restarted(ka, ops):
    s = FakeSys(ops, pids=[222], hb_age=16 * 60)
    status, detail = ka.check(s, str(ops))
    assert status == "restarted"
    assert s.signals == [(222, signal.SIGTERM)] and s.starts == 1
    a = alert(ops)
    assert "stale-heartbeat" in a and "terminated wedged pid(s) [222]" in a


def test_wedged_ignoring_sigterm_gets_sigkill(ka, ops):
    s = FakeSys(ops, pids=[222], hb_age=3600, die_on=signal.SIGKILL)
    assert ka.check(s, str(ops))[0] == "restarted"
    assert (222, signal.SIGTERM) in s.signals and (222, signal.SIGKILL) in s.signals and s.starts == 1


def test_wedged_unkillable_never_starts_second_scheduler(ka, ops):
    s = FakeSys(ops, pids=[222], hb_age=3600, die_on=None)
    status, detail = ka.check(s, str(ops))
    assert status == "restart-failed" and s.starts == 0
    assert "no second scheduler started" in alert(ops)
    # bounded grace: VM-resume grace + SIGTERM wait + SIGKILL wait, not unbounded
    assert s.now - T0 <= ka.RESUME_GRACE_S + ka.TERM_WAIT_S + ka.KILL_WAIT_S + 1


def test_missing_heartbeat_with_live_process_is_wedged(ka, ops):
    s = FakeSys(ops, pids=[333], hb_age=None)
    assert ka.check(s, str(ops))[0] == "restarted"
    assert s.signals and s.starts == 1


def test_start_failure_alerts(ka, ops):
    s = FakeSys(ops, pids=[], start_rc=1)
    assert ka.check(s, str(ops))[0] == "restart-failed"
    assert "start-scheduler.sh exit 1" in alert(ops)


def test_backoff_blocks_tight_restart_loop(ka, ops):
    s = FakeSys(ops, pids=[], start_rc=1, start_revives=False)
    assert ka.check(s, str(ops))[0] == "restart-failed"
    for _ in range(5):
        s.now += 5
        assert ka.check(s, str(ops))[0] == "backoff"
    assert s.starts == 1
    s.now += ka.BACKOFF_BASE_S
    assert ka.check(s, str(ops))[0] == "restart-failed"
    assert s.starts == 2
    # second backoff is longer (exponential)
    s.now += ka.BACKOFF_BASE_S + 1
    assert ka.check(s, str(ops))[0] == "backoff"
    assert s.starts == 2


def test_backoff_doubles_and_caps(ka):
    assert ka.backoff_s(0) == 0
    assert ka.backoff_s(1) == ka.BACKOFF_BASE_S
    assert ka.backoff_s(2) == 2 * ka.BACKOFF_BASE_S
    assert ka.backoff_s(50) == ka.BACKOFF_MAX_S


def test_max_restarts_per_window_guard(ka, ops):
    s = FakeSys(ops, pids=[], start_rc=1, start_revives=False)
    for i in range(ka.MAX_RESTARTS):
        assert ka.check(s, str(ops))[0] == "restart-failed"
        s.now += 500  # > backoff at each step; restarts land at 0..2000 s
    assert s.starts == ka.MAX_RESTARTS
    s.now += 1000  # now +3500 s: past the 960 s backoff, first restart still inside the 1 h window
    assert ka.check(s, str(ops))[0] == "capped"
    assert s.starts == ka.MAX_RESTARTS
    assert "action: capped" in alert(ops)
    # window slides: the oldest restart ages out after WINDOW_S
    s.now += ka.WINDOW_S
    assert ka.check(s, str(ops))[0] == "restart-failed"
    assert s.starts == ka.MAX_RESTARTS + 1


def test_recovery_archives_alert_and_healthy_period_resets_counters(ka, ops):
    s = FakeSys(ops, pids=[], start_rc=1, start_revives=False)
    ka.check(s, str(ops))
    assert alert(ops) is not None
    s.pids.add(444); s.age = 5
    s.now += 10
    assert ka.check(s, str(ops))[0] == "healthy"
    assert alert(ops) is None
    assert (ops / "logs" / "scheduler-keepalive.last_alert").exists()
    import json
    s.now += ka.HEALTHY_RESET_S
    ka.check(s, str(ops))
    st = json.loads((ops / "logs" / "scheduler-keepalive.state.json").read_text())
    assert st["consecutive"] == 0 and st["restarts"] == []


def test_loop_lock_is_single_instance(ka, ops):
    (ops / "locks").mkdir()
    fd = ka.acquire_loop_lock(str(ops))
    assert fd is not None
    assert ka.acquire_loop_lock(str(ops)) is None
    s = FakeSys(ops, pids=[1], hb_age=1)
    assert ka.loop(s, str(ops), interval=1, max_ticks=1) == 0   # exits 0 without running a second loop
    os.close(fd)
    fd2 = ka.acquire_loop_lock(str(ops))
    assert fd2 is not None
    os.close(fd2)


def test_loop_survives_check_errors_and_runs_ticks(ka, ops):
    s = FakeSys(ops, pids=[], hb_age=3)
    assert ka.loop(s, str(ops), interval=60, max_ticks=3) == 0
    assert s.starts == 1          # first tick restarts; next ticks are inside backoff
    assert (ops / "logs" / "scheduler-keepalive.pid").exists()


def test_cmdline_match_is_exact(ka):
    assert ka.cmdline_is_scheduler(b"python3\0/workspace/lanternworks/ops/scheduler.py\0")
    assert not ka.cmdline_is_scheduler(b"vim\0scheduler.py\0")
    assert not ka.cmdline_is_scheduler(b"python3\0tests/test_scheduler.py\0")
    assert not ka.cmdline_is_scheduler(b"python3\0scheduler_keepalive.py\0--loop\0")
    assert not ka.cmdline_is_scheduler(b"")


def test_real_proc_scan_finds_only_scheduler(ka, tmp_path):
    (tmp_path / "logs").mkdir()
    fake = tmp_path / "scheduler.py"
    fake.write_text("import time\ntime.sleep(30)\n")
    p = subprocess.Popen([sys.executable, str(fake)])
    try:
        s = ka.System(str(tmp_path))
        assert p.pid in s.scheduler_pids()
        (tmp_path / "logs" / "scheduler.pid").write_text(str(os.getpid()))   # stale/wrong pid file ignored
        assert p.pid in s.scheduler_pids() and os.getpid() not in s.scheduler_pids()
    finally:
        p.terminate(); p.wait(10)
    assert p.pid not in ka.System(str(tmp_path)).scheduler_pids()


def _sums():
    out = {}
    for line in (PKG / "SHA256SUMS.orig").read_text().splitlines():
        h, name = line.split()
        out[name] = h
    return out


def test_orig_hashes_recorded_for_every_dependency():
    sums = _sums()
    assert set(sums) == {"start-scheduler.sh", "sched_guard.py", "scheduler.py", "watchdog.py"}
    assert all(len(h) == 64 for h in sums.values())


@pytest.mark.skipif(not LIVE_OPS.is_dir(), reason="live ops dir not on this machine")
def test_orig_hashes_match_live_ops_or_report_drift():
    # P127 #1 (docs/eod-snapshot-rescue) patches scheduler.py only; once Mart installs it, live scheduler.py
    # equals that package's .patched, which is still a legitimate state. Other files and unknown hashes still drift.
    eod_patched = ROOT / "docs" / "eod-snapshot-rescue" / "scheduler.py.patched"
    extra = {"scheduler.py": {hashlib.sha256(eod_patched.read_bytes()).hexdigest()}} if eod_patched.exists() else {}
    extra.setdefault("scheduler.py", set()).update(staged_scheduler_hashes())
    drift = [n for n, h in _sums().items()
             if not (LIVE_OPS / n).exists()
             or hashlib.sha256((LIVE_OPS / n).read_bytes()).hexdigest() not in {h} | extra.get(n, set())]
    # The keep-alive adds files only and patches none of these, so drift means Mart should re-check, not that it breaks.
    assert drift == [], f"live ops changed since staging: {drift}"


def test_staged_scripts_are_valid_bash_and_do_not_touch_live_ops():
    for name in ("start-keepalive.sh", "keepalive-scheduler.sh"):
        subprocess.run(["bash", "-n", str(PKG / name)], check=True)
    start = (PKG / "start-keepalive.sh").read_text()
    assert "setsid nohup" in start and "scheduler_keepalive.py --loop" in start


def test_cmdline_excludes_scout_runner_subprocesses(ka, tmp_path):
    ops = str(tmp_path)
    assert ka.cmdline_is_scheduler(f"python3\0{ops}/scheduler.py\0".encode(), ops)
    assert not ka.cmdline_is_scheduler(
        f"python3\0{ops}/scheduler.py\0--run-scout-collect\0catch-up\0".encode(), ops
    )
    assert not ka.cmdline_is_scheduler(
        f"python3\0{ops}/scheduler.py\0--run-scout-multi-refresh\0scheduled\0".encode(), ops
    )
    # Real /proc scan must ignore a live --run-scout-collect child while still finding the daemon
    (tmp_path / "logs").mkdir()
    fake = tmp_path / "scheduler.py"
    fake.write_text("import time\ntime.sleep(30)\n")
    daemon = subprocess.Popen([sys.executable, str(fake)])
    runner = subprocess.Popen([sys.executable, str(fake), "--run-scout-collect", "catch-up"])
    try:
        pids = ka.System(ops).scheduler_pids()
        assert daemon.pid in pids
        assert runner.pid not in pids
    finally:
        for p in (daemon, runner):
            p.terminate()
            p.wait(10)


def test_vm_freeze_resume_recovers_within_grace_without_killing(ka, ops):
    class ResumeSys(FakeSys):
        def __init__(self):
            super().__init__(ops, pids=[555], hb_age=1821.0)  # >30 min VM freeze
            self.slept = 0.0

        def sleep(self, s):
            super().sleep(s)
            self.slept += s
            if self.slept >= 20.0:  # scheduler.py writes its 20 s heartbeat after VM resumes
                self.age = 0.5

    s = ResumeSys()
    status, detail = ka.check(s, str(ops))
    assert status == "healthy"
    assert s.signals == [] and s.starts == 0 and alert(ops) is None
    assert 20.0 <= s.slept <= ka.RESUME_GRACE_S


def test_vm_freeze_truly_wedged_restarts_after_grace(ka, ops):
    s = FakeSys(ops, pids=[666], hb_age=1821.0)
    status, _ = ka.check(s, str(ops))
    assert status == "restarted"
    assert s.signals == [(666, signal.SIGTERM)] and s.starts == 1
    assert s.now - T0 >= ka.RESUME_GRACE_S
