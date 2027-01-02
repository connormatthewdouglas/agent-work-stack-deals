"""Identity checks and bounded replacement grace for the staged scheduler keep-alive."""
import builtins
import importlib.util
import io
import os
import signal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
KA = ROOT / "docs" / "scheduler-keepalive" / "scheduler_keepalive.py"
T0 = 1_798_300_000.0


class ProcWorld:
    """The real System implementation over a temporary /proc tree and a fake clock."""

    def __init__(self, ka, tmp_path, monkeypatch, initial=True):
        self.ka = ka
        self.ops = tmp_path / "ops"
        (self.ops / "logs").mkdir(parents=True)
        self.proc = tmp_path / "proc"
        self.proc.mkdir()
        self.elapsed = 0.0
        self.age = 1821.0
        self.timeline = {}
        self.on_signal = None
        self.signals = []
        self.signal_times = []
        self.starts = []
        self.sleeps = []

        real_open, real_stat, real_listdir = builtins.open, os.stat, os.listdir

        def mapped(path):
            try:
                p = os.fspath(path)
            except TypeError:
                return path
            if isinstance(p, str) and (p == "/proc" or p.startswith("/proc/")):
                return str(self.proc) + p[len("/proc"):]
            return path

        def fake_open(path, *args, **kwargs):
            return real_open(mapped(path), *args, **kwargs)

        monkeypatch.setattr(builtins, "open", fake_open)
        monkeypatch.setattr(io, "open", fake_open)
        monkeypatch.setattr(os, "stat", lambda path, *args, **kwargs: real_stat(mapped(path), *args, **kwargs))
        monkeypatch.setattr(os, "listdir", lambda path=".": real_listdir(mapped(path)))
        monkeypatch.setattr(os, "kill", self._kill)

        self.sys = ka.System(str(self.ops))
        monkeypatch.setattr(self.sys, "clock", lambda: T0 + self.elapsed)
        monkeypatch.setattr(self.sys, "sleep", self._sleep)
        monkeypatch.setattr(self.sys, "hb_age", lambda: self.age)
        monkeypatch.setattr(self.sys, "start_scheduler", self._start)
        if initial:
            self.scheduler(100, start=1000)

    def put(self, pid, args, start=2000, state="S", comm="python3"):
        d = self.proc / str(pid)
        d.mkdir(exist_ok=True)
        fields = [state] + ["0"] * 18 + [str(start)] + ["0"] * 10
        (d / "stat").write_text(f"{pid} ({comm}) " + " ".join(fields) + "\n")
        (d / "cmdline").write_bytes(b"".join(os.fsencode(a) + b"\0" for a in args))

    def scheduler(self, pid, start=2000, *extra):
        self.put(pid, ["python3", str(self.ops / "scheduler.py"), *extra], start=start)

    def remove(self, pid):
        d = self.proc / str(pid)
        if d.exists():
            for f in d.iterdir():
                f.unlink()
            d.rmdir()

    def at(self, seconds, action):
        self.timeline.setdefault(seconds, []).append(action)

    def _sleep(self, seconds):
        self.sleeps.append(seconds)
        target = self.elapsed + seconds
        while True:
            due = sorted(t for t in self.timeline if self.elapsed < t <= target)
            if not due:
                break
            t = due[0]
            self.elapsed = t
            for action in self.timeline.pop(t):
                action()
        self.elapsed = target
        if self.elapsed > 1000:
            raise AssertionError("keep-alive check did not finish within a bounded time")

    def _kill(self, pid, sig):
        self.signals.append((pid, sig))
        self.signal_times.append(self.elapsed)
        if self.on_signal is not None:
            self.on_signal(pid, sig)
        else:
            self.remove(pid)

    def _start(self):
        self.starts.append(self.elapsed)
        self.scheduler(9000 + len(self.starts), start=9000 + len(self.starts))
        self.age = 0.0
        return 0, "scheduler started"

    def check(self):
        return self.ka.check(self.sys, str(self.ops))


@pytest.fixture
def world(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("scheduler_keepalive_identity", KA)
    ka = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ka)
    return ProcWorld(ka, tmp_path, monkeypatch)


def reason(w):
    return (w.ops / "logs" / "ALERT-scheduler-keepalive.txt").read_text()


def test_identity_reads_starttime_and_cmdline(world):
    w = world
    w.put(100, ["python3", str(w.ops / "scheduler.py")], start=123456, comm="py thon) (x")
    assert w.sys.scheduler_identity(100) == (123456, True)
    w.put(100, ["sleep", "100"], start=123456)
    assert w.sys.scheduler_identity(100) is None
    w.put(100, ["python3", str(w.ops / "scheduler.py")], start=123456, state="Z")
    assert w.sys.scheduler_identity(100) is None
    w.remove(100)
    assert w.sys.scheduler_identity(100) is None


@pytest.mark.parametrize("fresh_heartbeat", [False, True])
def test_pid_reused_by_unrelated_process_during_grace_gets_no_signal(world, fresh_heartbeat):
    w = world

    def reuse():
        w.remove(100)
        w.put(100, ["/usr/bin/sleep", "300"], start=2000)

    w.at(10, reuse)
    if fresh_heartbeat:
        w.at(10, lambda: setattr(w, "age", 0.0))
    status, _ = w.check()
    assert w.signals == []
    assert status == "restarted"
    assert "reason: dead" in reason(w)
    assert w.starts == [10.0]
    assert (w.proc / "100" / "cmdline").read_bytes() == b"/usr/bin/sleep\0" + b"300\0"


@pytest.mark.parametrize("args", [
    ["python3", "/tmp/other-worker.py"],
    ["runner"],
])
def test_pid_reused_by_non_scheduler_gets_no_signal(world, args):
    w = world

    def reuse():
        if args == ["runner"]:
            w.scheduler(100, 1000 + 1, "--run-scout-collect", "catch-up")
        else:
            w.put(100, args, start=1000)   # same start time, different command line

    w.at(w.ka.RESUME_GRACE_S, reuse)
    assert w.check()[0] == "restarted"
    assert w.signals == []
    assert "reason: dead" in reason(w)
    assert (w.proc / "100").exists()


def test_same_pid_reused_by_new_scheduler_is_a_different_identity(world):
    w = world
    w.at(40, lambda: w.scheduler(100, 3000))
    w.at(60, lambda: setattr(w, "age", 0.0))
    assert w.check()[0] == "healthy"
    assert w.signals == [] and w.starts == []
    assert w.elapsed == 60


@pytest.mark.parametrize("kind", ["unrelated", "runner"])
def test_pid_reused_after_sigterm_gets_no_sigkill(world, kind):
    w = world

    def after_term(pid, sig):
        if sig == signal.SIGTERM:
            if kind == "unrelated":
                w.put(pid, ["sleep", "300"], start=3000)
            else:
                w.scheduler(pid, 3000, "--run-scout-multi-refresh", "scheduled")

    w.on_signal = after_term
    assert w.check()[0] == "restarted"
    assert w.signals == [(100, signal.SIGTERM)]
    assert (w.proc / "100").exists()


def test_replacement_scheduler_gets_own_window_without_extra_restart(world):
    w = world

    def replace():
        w.remove(100)
        w.scheduler(200, 3000)

    w.at(40, replace)
    # The original 45 s window has expired and the old heartbeat is still stale until 80 s.
    w.at(80, lambda: setattr(w, "age", 0.0))
    status, detail = w.check()
    assert status == "healthy", detail
    assert "200" in detail
    assert w.elapsed == 80
    assert w.signals == [] and w.starts == []
    assert not (w.ops / "logs" / "ALERT-scheduler-keepalive.txt").exists()


def test_wedged_replacement_restarts_only_after_its_own_full_window(world):
    w = world

    def replace():
        w.remove(100)
        w.scheduler(200, 3000)

    w.at(40, replace)
    assert w.check()[0] == "restarted"
    assert w.signals == [(200, signal.SIGTERM)]
    assert w.signal_times == [40 + w.ka.RESUME_GRACE_S]
    assert w.starts == [40 + w.ka.RESUME_GRACE_S]


def test_repeated_replacements_are_bounded_and_new_process_is_not_killed(world):
    w = world
    count = [0]

    def replace():
        current = 100 if count[0] == 0 else 200 + count[0] - 1
        w.remove(current)
        w.scheduler(200 + count[0], 3000 + count[0])
        count[0] += 1

    # Every new scheduler is replaced again before it writes a heartbeat.
    for t in range(5, 1000, 5):
        w.at(t, replace)

    status, _ = w.check()
    assert status == "deferred"
    assert w.signals == [] and w.starts == []
    assert w.elapsed <= w.ka.RESUME_GRACE_S * (1 + w.ka.MAX_REPLACEMENT_WINDOWS)
    assert w.elapsed == 5 * (w.ka.MAX_REPLACEMENT_WINDOWS + 1)


def test_replacement_during_termination_gets_own_window(world):
    w = world

    def on_signal(pid, sig):
        w.remove(pid)
        if pid == 100:
            w.scheduler(200, 3000)
            w.at(w.elapsed + 20, lambda: setattr(w, "age", 0.0))

    w.on_signal = on_signal
    assert w.check()[0] == "healthy"
    assert w.signals == [(100, signal.SIGTERM)]
    assert w.starts == []


def test_genuinely_wedged_original_restarts_after_grace(world):
    w = world
    status, _ = w.check()
    assert status == "restarted"
    assert w.signals == [(100, signal.SIGTERM)]
    assert w.signal_times == [w.ka.RESUME_GRACE_S]
    assert w.starts == [w.ka.RESUME_GRACE_S]
    assert "reason: stale-heartbeat" in reason(w)


def test_genuinely_wedged_original_escalates_to_sigkill(world):
    w = world
    w.on_signal = lambda pid, sig: w.remove(pid) if sig == signal.SIGKILL else None
    assert w.check()[0] == "restarted"
    assert w.signals == [(100, signal.SIGTERM), (100, signal.SIGKILL)]
    assert w.signal_times == [w.ka.RESUME_GRACE_S, w.ka.RESUME_GRACE_S + w.ka.TERM_WAIT_S]


def test_dead_scheduler_restarts_immediately(world):
    w = world
    w.remove(100)
    assert w.check()[0] == "restarted"
    assert w.signals == [] and w.starts == [0.0] and w.sleeps == []
    assert "reason: dead" in reason(w)


def test_scheduler_dying_during_grace_restarts_without_waiting_full_window(world):
    w = world
    w.at(10, lambda: w.remove(100))
    assert w.check()[0] == "restarted"
    assert w.signals == [] and w.starts == [10.0]
