"""Tests for the staged scout-collect scheduler patch (docs/scout-scheduler, Brain #2026).

Loads docs/scout-scheduler/scheduler.py.patched directly and exercises it only against temporary directories:
no live ops dir, no live Scout script and no live locks are touched."""
import fcntl, hashlib, os, shutil, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
from tests._scheduler_pins import staged_scheduler_hashes  # noqa: E402
PKG = ROOT / "docs" / "scout-scheduler"
PATCHED = PKG / "scheduler.py.patched"
ORIG = PKG / "scheduler.py.orig"
PATCH = PKG / "scheduler.py.patch"
LIVE = Path("/workspace/lanternworks/ops/scheduler.py")
ORIG_SHA256 = "762845808f2d094c6938c574910d2dca05a9d1550b5c9bab6cf77791dfd2b8cb"


def load(path=PATCHED, name="scheduler_patched"):
    import importlib.util
    spec = importlib.util.spec_from_loader(name, loader=None)
    mod = importlib.util.module_from_spec(spec)
    mod.__file__ = str(path)
    exec(compile(Path(path).read_text(), str(path), "exec"), mod.__dict__)
    return mod


class FakeProc:
    def __init__(self, alive=True): self.alive = alive
    def poll(self): return None if self.alive else 0


@pytest.fixture
def sched():
    return load()


@pytest.fixture
def env(tmp_path):
    ops = tmp_path / "ops"; (ops / "logs").mkdir(parents=True); (ops / "locks").mkdir()
    scout = tmp_path / "scout"; (scout / "logs").mkdir(parents=True)
    return {"ops": ops, "scout": scout, "wlog": scout / "logs" / "cron-run-cycle-test.log"}


def make_script(env, body):
    s = env["scout"] / "cron_run_cycle.sh"
    s.write_text("#!/bin/bash\n" + body + "\n")
    s.chmod(0o755)
    return s


def run(sched, env, script, **kw):
    return sched.run_scout_collect(ops=str(env["ops"]), script=str(script), log_dir=str(env["scout"] / "logs"), **kw)


def logs(env):
    return sorted(p for p in (env["ops"] / "logs").glob("scout-collect-*.log"))


def last_ok(env):
    return env["ops"] / "logs" / "scout-collect.last_ok"


def alert(env):
    return env["ops"] / "logs" / "ALERT-scout-collect.txt"


def ok_body(env):
    w = env["wlog"]
    return (f'echo "[x] START cron wrapper pid=$$ invoked_by=$1" >> "{w}"\n'
            f'echo "[x] END cron wrapper rc=0" >> "{w}"\nexit 0')


def utc(h, m):
    return datetime(2026, 12, 24, h, m, tzinfo=timezone.utc)


def fires(sched, prefix, t):
    return [n for n, cmd, mi, hr, dw in sched.J
            if n.startswith(prefix) and sched.match(mi, t.minute) and sched.match(hr, t.hour) and sched.match(dw, t.weekday())]


def mins(h, m): return h * 60 + m


# ---------------------------------------------------------------- schedule
def test_four_scout_slots_present_and_valid(sched):
    slots = sorted((hr, mi) for n, cmd, mi, hr, dw in sched.J if n.startswith("scout-collect"))
    assert slots == [(3, 45), (9, 15), (15, 45), (21, 15)]
    for n, cmd, mi, hr, dw in sched.J:
        if n.startswith("scout-collect"):
            assert isinstance(mi, int) and isinstance(hr, int) and dw == "*"
            assert "--run-scout-collect" in cmd and cmd[-1] == "scheduled"
    day = [utc(0, 0) + timedelta(minutes=i) for i in range(24 * 60)]
    assert sum(1 for t in day if fires(sched, "scout-collect", t)) == 4


def test_existing_jobs_unchanged(sched):
    orig = load(ORIG, "scheduler_orig")
    assert [j for j in sched.J if not j[0].startswith("scout-collect")] == orig.J
    assert sched.CATCHUP == orig.CATCHUP
    assert (sched.RETRY_MIN, sched.ALERT_RETRY_MIN) == (orig.RETRY_MIN, orig.ALERT_RETRY_MIN)


def test_slots_staggered_before_gpu_refresh(sched):
    scout = sorted(mins(hr, mi) for n, cmd, mi, hr, dw in sched.J if n.startswith("scout-collect"))
    gpu = sorted(mins(hr, mi) for n, cmd, mi, hr, dw in sched.J if n.startswith("gpu-refresh"))
    assert gpu == [mins(10, 23), mins(14, 47)]
    # morning slot 09:15 UTC is 68 min before gpu-refresh-primary 10:23 UTC (longest observed cycle 58 min)
    assert mins(10, 23) - mins(9, 15) == 68
    # scout-import runs every 10 min, so fresh Scout output is imported within 10 min of a cycle finishing
    imp = [j for j in sched.J if j[0] == "scout-import"][0]
    assert imp[2] == "*/10"
    gaps = [b - a for a, b in zip(scout, scout[1:])] + [scout[0] + 1440 - scout[-1]]
    assert all(330 <= g <= 390 for g in gaps), gaps


def test_slots_match_historical_crontab_in_est(sched):
    est = timezone(timedelta(hours=-5))
    got = sorted((utc(hr, mi).astimezone(est).hour, utc(hr, mi).astimezone(est).minute)
                 for n, cmd, mi, hr, dw in sched.J if n.startswith("scout-collect"))
    assert got == [(4, 15), (10, 45), (16, 15), (22, 45)]


def test_scheduled_slot_spawns_runner_even_when_pipeline_busy(sched, env):
    spawned = []
    sched.tick(utc(9, 15), str(env["ops"]), {}, lambda cmd: spawned.append(cmd) or FakeProc(), None,
               scan=lambda: [], lock_held=lambda ops: True)
    s = [c for c in spawned if "--run-scout-collect" in c]
    assert len(s) == 1 and s[0][-1] == "scheduled"


def test_no_scout_spawn_off_slot(sched, env):
    spawned = []
    last_ok(env).write_text(utc(9, 16).strftime("%Y-%m-%dT%H:%M:%SZ\n"))
    sched.tick(utc(9, 16), str(env["ops"]), {}, lambda cmd: spawned.append(cmd) or FakeProc(), None,
               scan=lambda: [], lock_held=lambda ops: False)
    assert not [c for c in spawned if "--run-scout-collect" in c]


def test_scheduled_slot_skipped_while_previous_scout_run_active(sched, env):
    spawned = []
    sched.tick(utc(9, 15), str(env["ops"]), {"scout-collect-0345": FakeProc(alive=True)},
               lambda cmd: spawned.append(cmd) or FakeProc(), None,
               scan=lambda: [], lock_held=lambda ops: False)
    assert not [c for c in spawned if "--run-scout-collect" in c]


def test_scheduled_slot_unaffected_by_other_running_jobs(sched, env):
    spawned = []
    sched.tick(utc(9, 15), str(env["ops"]), {"lium-collect": FakeProc(alive=True)},
               lambda cmd: spawned.append(cmd) or FakeProc(), None,
               scan=lambda: [], lock_held=lambda ops: False)
    assert len([c for c in spawned if "--run-scout-collect" in c]) == 1


# ---------------------------------------------------------------- lock isolation
def hold(path):
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def test_concurrent_scout_collect_skips_when_its_lock_held(sched, env):
    marker = env["scout"] / "ran"
    script = make_script(env, f"touch {marker}\n" + ok_body(env))
    fd = hold(env["ops"] / "locks" / "scout-collect.lock")
    try:
        rc = run(sched, env, script)
    finally:
        os.close(fd)
    assert rc == 75
    assert not marker.exists()
    assert not last_ok(env).exists() and not alert(env).exists()
    assert any("SKIP" in p.read_text() for p in logs(env))
    assert run(sched, env, script) == 0 and marker.exists() and last_ok(env).exists()


def test_scout_collect_runs_while_pipeline_lock_held_and_leaves_it_held(sched, env):
    script = make_script(env, ok_body(env))
    pipeline = env["ops"] / "locks" / "pipeline.lock"
    fd = hold(pipeline)
    try:
        assert run(sched, env, script) == 0
        probe = os.open(str(pipeline), os.O_RDWR)
        with pytest.raises(BlockingIOError):
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.close(probe)
    finally:
        os.close(fd)
    assert last_ok(env).exists()


def test_scout_collect_never_creates_pipeline_lock(sched, env):
    run(sched, env, make_script(env, "exit 3"))
    assert not (env["ops"] / "locks" / "pipeline.lock").exists()
    assert (env["ops"] / "locks" / "scout-collect.lock").exists()


def test_lock_released_after_failure_and_timeout(sched, env):
    run(sched, env, make_script(env, "exit 2"))
    assert not sched.scout_lock_held(str(env["ops"]))
    run(sched, env, make_script(env, "sleep 60"), timeout_s=1)
    assert not sched.scout_lock_held(str(env["ops"]))


# ---------------------------------------------------------------- catch-up
def test_scout_catchup_backoff_and_independence(sched, env):
    spawned, ops, now = [], str(env["ops"]), utc(12, 0)
    sp = lambda c: spawned.append(c) or FakeProc()
    fd = hold(env["ops"] / "locks" / "pipeline.lock")   # pipeline busy must not block scout catch-up
    try:
        assert sched.run_scout_catchup(now, ops, {}, sp, scan=lambda: []) is True
    finally:
        os.close(fd)
    assert len(spawned) == 1 and spawned[0][-1] == "catch-up"
    assert sched.run_scout_catchup(now + timedelta(minutes=5), ops, {}, sp, scan=lambda: []) is False
    assert sched.run_scout_catchup(now + timedelta(minutes=31), ops, {}, sp, scan=lambda: []) is True
    last_ok(env).write_text((now + timedelta(minutes=40)).strftime("%Y-%m-%dT%H:%M:%SZ\n"))
    assert sched.run_scout_catchup(now + timedelta(hours=2), ops, {}, sp, scan=lambda: []) is False
    last_ok(env).write_text("2026-12-23T00:00:00Z\n")
    alert(env).write_text("x\n")
    assert sched.run_scout_catchup(now + timedelta(minutes=70), ops, {}, sp, scan=lambda: []) is False
    assert sched.run_scout_catchup(now + timedelta(minutes=95), ops, {}, sp, scan=lambda: []) is True
    assert len(spawned) == 3


def test_scout_catchup_skips_when_scout_lock_held_or_runner_in_proc_list(sched, env):
    spawned, ops = [], str(env["ops"])
    sp = lambda c: spawned.append(c) or FakeProc()
    fd = hold(env["ops"] / "locks" / "scout-collect.lock")
    try:
        assert sched.run_scout_catchup(utc(12, 0), ops, {}, sp, scan=lambda: []) is False
    finally:
        os.close(fd)
    assert sched.run_scout_catchup(utc(12, 0), ops, {}, sp,
                                   scan=lambda: [["python3", "/x/scheduler.py", "--run-scout-collect", "manual"]]) is False
    assert spawned == []


def test_tick_survives_scout_catchup_errors(sched, env, monkeypatch):
    def boom(*a, **k): raise RuntimeError("boom")
    monkeypatch.setattr(sched, "run_scout_catchup", boom)
    lines = []
    assert sched.tick(utc(12, 3), str(env["ops"]), {}, lambda c: FakeProc(), None, scan=lambda: [],
                      lock_held=lambda ops: False, log=lines.append) is not None
    assert any("scout-collect catch-up error" in l for l in lines)


# ---------------------------------------------------------------- success
def test_success_writes_log_updates_last_ok_clears_alert(sched, env):
    script = make_script(env, "echo hello-from-scout\n" + ok_body(env))
    alert(env).write_text("old failure\n")
    last_ok(env).write_text("2026-12-20T00:00:00Z\n")
    assert run(sched, env, script) == 0
    ls = logs(env)
    assert len(ls) == 1 and ls[0].name.endswith("Z.log")
    txt = ls[0].read_text()
    assert "START" in txt and "hello-from-scout" in txt and "END rc=0 OK" in txt
    assert sched.parse_ts(last_ok(env).read_text()) > datetime(2026, 12, 20, tzinfo=timezone.utc)
    assert not alert(env).exists()


def test_success_passes_invoked_by_scheduler(sched, env):
    out = env["scout"] / "arg"
    script = make_script(env, f'echo "$1" > {out}\n' + ok_body(env))
    assert run(sched, env, script) == 0
    assert out.read_text().strip() == "scheduler"


def test_wrapper_skip_exit0_does_not_advance_last_ok(sched, env):
    w = env["wlog"]
    script = make_script(env, f'echo "[x] START cron wrapper pid=$$ invoked_by=$1" >> "{w}"\n'
                              f'echo "[x] SKIP: out/.scout.lock is held; exit 0" >> "{w}"\nexit 0')
    alert(env).write_text("previous failure\n")
    assert run(sched, env, script) == 0
    assert not last_ok(env).exists()
    assert alert(env).read_text() == "previous failure\n"
    assert any("SKIPPED by wrapper" in p.read_text() for p in logs(env))


def test_wrapper_lock_skip_without_start_does_not_advance_last_ok(sched, env):
    w = env["wlog"]
    w.write_text("[a] START cron wrapper pid=1 invoked_by=cron\n[a] END cron wrapper rc=0\n")
    script = make_script(env, f'echo "[x] SKIP: another cron wrapper run holds logs/.cron_run_cycle.lock (exit 0)" >> "{w}"\nexit 0')
    assert run(sched, env, script) == 0
    assert not last_ok(env).exists()


def test_earlier_skip_in_wrapper_log_does_not_mask_later_success(sched, env):
    w = env["wlog"]
    w.write_text("[a] START cron wrapper pid=1 invoked_by=cron\n[a] SKIP: out/.scout.lock is held; exit 0\n")
    assert run(sched, env, make_script(env, ok_body(env))) == 0
    assert last_ok(env).exists()


# ---------------------------------------------------------------- failure
def test_failure_nonzero_does_not_advance_last_ok_and_writes_alert(sched, env):
    script = make_script(env, "echo boom-detail\nexit 7")
    last_ok(env).write_text("2026-12-20T00:00:00Z\n")
    assert run(sched, env, script) == 7
    assert last_ok(env).read_text() == "2026-12-20T00:00:00Z\n"
    a = alert(env).read_text()
    assert "exit_code=7" in a and str(logs(env)[0]) in a and "boom-detail" in a


def test_failure_then_success_clears_alert(sched, env):
    assert run(sched, env, make_script(env, "exit 4")) == 4
    assert alert(env).exists()
    assert run(sched, env, make_script(env, ok_body(env))) == 0
    assert not alert(env).exists() and last_ok(env).exists()


# ---------------------------------------------------------------- timeout
def pid_alive(pid):
    try:
        st = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    return st.split(")")[-1].split()[0] != "Z"


def wait_dead(pid, secs=5):
    end = time.monotonic() + secs
    while pid_alive(pid) and time.monotonic() < end:
        time.sleep(0.1)
    return not pid_alive(pid)


def test_timeout_kills_process_group_and_alerts(sched, env):
    cpf = env["scout"] / "child.pid"
    script = make_script(env, f"sleep 300 &\necho $! > {cpf}\nwait")
    last_ok(env).write_text("2026-12-20T00:00:00Z\n")
    t0 = time.monotonic()
    assert run(sched, env, script, timeout_s=2) == 124
    assert time.monotonic() - t0 < 60
    assert last_ok(env).read_text() == "2026-12-20T00:00:00Z\n"
    a = alert(env).read_text()
    assert "timeout" in a and "exit_code=124" in a and str(logs(env)[0]) in a
    assert wait_dead(int(cpf.read_text())), "grandchild survived the process-group kill"


def test_timeout_kills_sigterm_ignoring_children(sched, env):
    cpf = env["scout"] / "child2.pid"
    script = make_script(env, f"(trap '' TERM; exec sleep 300) &\necho $! > {cpf}\ntrap '' TERM\nwait")
    old = sched.SCOUT_KILL_GRACE_S
    sched.SCOUT_KILL_GRACE_S = 2
    try:
        assert run(sched, env, script, timeout_s=2) == 124
    finally:
        sched.SCOUT_KILL_GRACE_S = old
    assert wait_dead(int(cpf.read_text()))
    assert alert(env).exists() and not last_ok(env).exists()


def test_default_timeout_is_bounded_and_above_observed_max(sched):
    assert 60 * 60 <= sched.SCOUT_TIMEOUT_S <= 120 * 60   # observed cycles 7-58 min


# ---------------------------------------------------------------- missing / not executable
@pytest.mark.parametrize("kind", ["missing", "not executable"])
def test_missing_or_nonexec_script_alerts_without_raising(sched, env, kind):
    script = env["scout"] / "cron_run_cycle.sh"
    if kind == "not executable":
        script.write_text("#!/bin/bash\nexit 0\n"); script.chmod(0o644)
    assert run(sched, env, script) == 1
    assert not last_ok(env).exists()
    a = alert(env).read_text()
    assert kind in a and "exit_code=n/a" in a


def test_cli_runner_mode_missing_script_exits_cleanly(env):
    e = dict(os.environ, LW_SCHED_OPS=str(env["ops"]), LW_SCOUT_CYCLE=str(env["scout"] / "nope.sh"),
             LW_SCOUT_LOG_DIR=str(env["scout"] / "logs"))
    p = subprocess.run([sys.executable, str(PATCHED), "--run-scout-collect", "test"], env=e, capture_output=True, timeout=60)
    assert p.returncode == 1
    assert alert(env).exists()


def test_cli_runner_mode_success(env):
    s = make_script(env, ok_body(env))
    e = dict(os.environ, LW_SCHED_OPS=str(env["ops"]), LW_SCOUT_CYCLE=str(s), LW_SCOUT_LOG_DIR=str(env["scout"] / "logs"))
    p = subprocess.run([sys.executable, str(PATCHED), "--run-scout-collect", "test"], env=e, capture_output=True, timeout=60)
    assert p.returncode == 0 and last_ok(env).exists()


def test_runner_exception_does_not_escape(sched, env, monkeypatch):
    script = make_script(env, ok_body(env))
    def boom(*a, **k): raise OSError("spawn failed")
    monkeypatch.setattr(sched.subprocess, "Popen", boom)
    assert run(sched, env, script) == 1
    assert alert(env).exists() and not last_ok(env).exists()


# ---------------------------------------------------------------- patch integrity
def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def test_orig_matches_recorded_hash():
    assert sha(ORIG) == ORIG_SHA256


def test_patch_applies_to_orig_and_reproduces_patched(tmp_path):
    work = tmp_path / "scheduler.py.orig"
    shutil.copy(ORIG, work)
    with open(PATCH) as f:
        r = subprocess.run(["patch", "-p0", "--dry-run", str(work)], stdin=f, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    with open(PATCH) as f:
        r = subprocess.run(["patch", "-p0", str(work)], stdin=f, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert work.read_bytes() == PATCHED.read_bytes()


@pytest.mark.skipif(not LIVE.exists(), reason="live scheduler.py not on this machine")
def test_live_scheduler_matches_orig_or_patched():
    # docs/scout-multi-refresh stages a further scheduler.py patch on top of this one (Trial Session 5 bug #2);
    # once Mart applies it the live file equals that package's .patched, which is still a legitimate state.
    allowed = {sha(ORIG), sha(PATCHED)}
    nxt = ROOT / "docs" / "scout-multi-refresh" / "scheduler.py.patched"
    if nxt.exists(): allowed.add(sha(nxt))
    # docs/eod-snapshot-rescue (P127 #1) stages a further scheduler.py patch on top of that one; same reasoning.
    eod = ROOT / "docs" / "eod-snapshot-rescue" / "scheduler.py.patched"
    if eod.exists(): allowed.add(sha(eod))
    allowed.update(staged_scheduler_hashes())
    assert sha(LIVE) in allowed
