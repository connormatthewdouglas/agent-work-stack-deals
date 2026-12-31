"""Tests for the staged Scout multi-refresh scheduler patch (docs/scout-multi-refresh, Trial Session 5 bug #2).

Loads docs/scout-multi-refresh/scheduler.py.patched directly and exercises it only against temporary directories and stub
scripts: no live ops dir, no live Scout script, no live locks and no network are touched."""
import fcntl, hashlib, json, os, shutil, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
from tests._scheduler_pins import staged_scheduler_hashes  # noqa: E402
PKG = ROOT / "docs" / "scout-multi-refresh"
PATCHED = PKG / "scheduler.py.patched"
ORIG = PKG / "scheduler.py.orig"
PATCH = PKG / "scheduler.py.patch"
LIVE = Path("/workspace/lanternworks/ops/scheduler.py")
ORIG_SHA256 = "d062b36f59159d8a174cabdfe72b95717db51e06ceb8335c1924c76290f21580"
FLAG = "--run-scout-multi-refresh"


def load(path=PATCHED, name="scheduler_multi_patched"):
    import importlib.util
    spec = importlib.util.spec_from_loader(name, loader=None)
    mod = importlib.util.module_from_spec(spec)
    mod.__file__ = str(path)
    exec(compile(Path(path).read_text(), str(path), "exec"), mod.__dict__)
    return mod


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class FakeProc:
    def __init__(self, alive=True): self.alive = alive
    def poll(self): return None if self.alive else 0


@pytest.fixture
def sched():
    return load()


@pytest.fixture
def env(tmp_path):
    ops = tmp_path / "ops"; (ops / "logs").mkdir(parents=True); (ops / "locks").mkdir()
    scout = tmp_path / "scout"; scout.mkdir()
    return {"ops": ops, "scout": scout}


def make_script(env, body):
    s = env["scout"] / "run_multi_refresh.sh"
    s.write_text("#!/bin/bash\n" + body + "\n")
    s.chmod(0o755)
    return s


def run(sched, env, script, **kw):
    return sched.run_scout_multi_refresh(ops=str(env["ops"]), script=str(script), **kw)


def logs(env):
    return sorted(p for p in (env["ops"] / "logs").glob("scout-multi-refresh-*.log"))


def last_ok(env):
    return env["ops"] / "logs" / "scout-multi-refresh.last_ok"


def alert(env):
    return env["ops"] / "logs" / "ALERT-scout-multi-refresh.txt"


def utc(h, m):
    return datetime(2026, 12, 24, h, m, tzinfo=timezone.utc)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ\n")


def fired(sched, t, pred):
    return [n for n, cmd, mi, hr, dw in sched.J
            if pred(n, cmd) and sched.match(mi, t.minute) and sched.match(hr, t.hour) and sched.match(dw, t.weekday())]


def is_multi_name(n, cmd):
    return n == "scout-multi-refresh"


def hold(path):
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def tick(sched, env, t, running=None, scan=None):
    spawned = []
    sched.tick(t, str(env["ops"]), running if running is not None else {},
               lambda cmd: spawned.append(cmd) or FakeProc(), None,
               scan=scan or (lambda: []), lock_held=lambda ops: False)
    return spawned


def multi_spawns(spawned):
    return [c for c in spawned if FLAG in c]


# ---------------------------------------------------------------- schedule
def test_multi_refresh_runs_at_minutes_5_25_45_every_hour(sched):
    day = [utc(0, 0) + timedelta(minutes=i) for i in range(24 * 60)]
    mins = sorted({t.minute for t in day if fired(sched, t, is_multi_name)})
    assert mins == [5, 25, 45]
    assert sum(1 for t in day if fired(sched, t, is_multi_name)) == 72
    entry = [j for j in sched.J if j[0] == "scout-multi-refresh"]
    assert len(entry) == 1 and entry[0][3] == "*" and entry[0][4] == "*"
    assert entry[0][1][-2:] == [FLAG, "scheduled"]


def test_multi_refresh_staggered_five_minutes_before_scout_import(sched):
    imp = [j for j in sched.J if j[0] == "scout-import"][0]
    assert imp[2] == "*/10"
    imports = [m for m in range(60) if sched.match(imp[2], m)]
    for m in sched.MULTI_MINUTES:
        nxt = min(i for i in imports + [60] if i > m)
        assert nxt - m == 5


def test_existing_jobs_and_scout_collect_unchanged(sched):
    orig = load(ORIG, "scheduler_multi_orig")
    norm = lambda J, path: [tuple([n, [a.replace(str(path), "scheduler.py") for a in cmd], *rest]) for n, cmd, *rest in J]
    assert norm([j for j in sched.J if j[0] != "scout-multi-refresh"], PATCHED) == norm(orig.J, ORIG)
    assert sched.CATCHUP == orig.CATCHUP
    assert (sched.RETRY_MIN, sched.ALERT_RETRY_MIN) == (orig.RETRY_MIN, orig.ALERT_RETRY_MIN)
    assert sched.SCOUT_SLOTS == orig.SCOUT_SLOTS and sched.SCOUT_TIMEOUT_S == orig.SCOUT_TIMEOUT_S
    day = [utc(0, 0) + timedelta(minutes=i) for i in range(24 * 60)]
    for t in day:
        before = [n for n, cmd, mi, hr, dw in orig.J if orig.match(mi, t.minute) and orig.match(hr, t.hour) and orig.match(dw, t.weekday())]
        after = [n for n, cmd, mi, hr, dw in sched.J if n != "scout-multi-refresh" and sched.match(mi, t.minute) and sched.match(hr, t.hour) and sched.match(dw, t.weekday())]
        assert before == after


def test_scheduled_slot_spawns_runner_in_background(sched, env):
    last_ok(env).write_text(iso(utc(12, 0)))
    for m in (5, 25, 45):
        s = multi_spawns(tick(sched, env, utc(12, m)))
        assert len(s) == 1 and s[0][-1] == "scheduled"


def test_no_multi_spawn_off_slot(sched, env):
    for m in (0, 6, 10, 24, 46, 59):
        last_ok(env).write_text(iso(utc(12, m) - timedelta(minutes=10)))   # fresh: no catch-up
        assert not multi_spawns(tick(sched, env, utc(12, m)))


def test_scheduled_slot_skipped_while_previous_multi_run_active(sched, env):
    last_ok(env).write_text(iso(utc(12, 20)))
    assert not multi_spawns(tick(sched, env, utc(12, 25), {"scout-multi-refresh": FakeProc(alive=True)}))
    assert not multi_spawns(tick(sched, env, utc(12, 25), {"catchup:scout-multi-refresh": FakeProc(alive=True)}))
    assert not multi_spawns(tick(sched, env, utc(12, 25), scan=lambda: [["python3", "/x/scheduler.py", FLAG, "manual"]]))


def test_scheduled_slot_unaffected_by_scout_collect_or_pipeline_jobs(sched, env):
    last_ok(env).write_text(iso(utc(12, 20)))
    s = tick(sched, env, utc(12, 25), {"scout-collect-0345": FakeProc(True), "lium-collect": FakeProc(True)},
             scan=lambda: [["python3", "scheduler.py", "--run-scout-collect", "scheduled"]])
    assert len(multi_spawns(s)) == 1


def test_scout_collect_slot_still_fires_with_multi_refresh(sched, env):
    (env["ops"] / "logs" / "scout-collect.last_ok").write_text(iso(utc(9, 0)))
    last_ok(env).write_text(iso(utc(9, 0)))
    s = tick(sched, env, utc(9, 15))
    assert len([c for c in s if "--run-scout-collect" in c]) == 1


# ---------------------------------------------------------------- lock isolation
def test_concurrent_multi_refresh_skips_when_its_lock_held(sched, env):
    script = make_script(env, "echo ran > " + str(env["scout"] / "ran") + "\nexit 0")
    fd = hold(env["ops"] / "locks" / "scout-multi-refresh.lock")
    try:
        assert run(sched, env, script) == 75
    finally:
        os.close(fd)
    assert not (env["scout"] / "ran").exists()
    assert not last_ok(env).exists() and not alert(env).exists()
    assert "SKIP" in logs(env)[-1].read_text()


def test_runs_while_pipeline_and_scout_collect_locks_held_and_never_touches_them(sched, env):
    script = make_script(env, "exit 0")
    fds = [hold(env["ops"] / "locks" / "pipeline.lock"), hold(env["ops"] / "locks" / "scout-collect.lock")]
    try:
        assert run(sched, env, script) == 0
        for fd in fds:  # still held by us: the runner did not release or replace them
            probe = os.open(os.readlink(f"/proc/self/fd/{fd}"), os.O_RDWR)
            try:
                with pytest.raises(BlockingIOError):
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(probe)
    finally:
        for fd in fds: os.close(fd)
    assert last_ok(env).exists()


def test_never_creates_pipeline_lock(sched, env):
    script = make_script(env, "exit 0")
    assert run(sched, env, script) == 0
    assert not (env["ops"] / "locks" / "pipeline.lock").exists()
    assert (env["ops"] / "locks" / "scout-multi-refresh.lock").exists()


def test_lock_released_after_failure_timeout_and_skip(sched, env):
    assert run(sched, env, make_script(env, "exit 3")) == 3
    assert not sched.multi_lock_held(str(env["ops"]))
    assert run(sched, env, make_script(env, "sleep 30"), timeout_s=1) == 124
    assert not sched.multi_lock_held(str(env["ops"]))
    assert run(sched, env, make_script(env, "exit 75")) == 75
    assert not sched.multi_lock_held(str(env["ops"]))


def test_script_internal_scout_lock_busy_exit75_is_clean_skip(sched, env):
    """Mimic run_multi_refresh.sh: flock -w LOCK_WAIT on out/.scout.lock, exit 75 when busy."""
    scout_lock = env["scout"] / ".scout.lock"
    body = (f'exec 9>"{scout_lock}"\n'
            'echo "LOCK_WAIT=$LOCK_WAIT"\n'
            'if ! flock -w "${LOCK_WAIT:-900}" 9; then echo skip; exit 75; fi\n'
            'exit 0')
    script = make_script(env, body)
    fd = hold(scout_lock)
    t0 = time.monotonic()
    try:
        rc = run(sched, env, script, lock_wait_s=1)
    finally:
        os.close(fd)
    assert rc == 75
    assert time.monotonic() - t0 < 15
    assert not last_ok(env).exists() and not alert(env).exists()
    text = logs(env)[-1].read_text()
    assert "LOCK_WAIT=1" in text and "clean skip" in text


def test_default_lock_wait_is_bounded_well_below_script_default(sched, env):
    assert int(sched.MULTI_LOCK_WAIT_S) <= 60
    marker = env["scout"] / "lw"
    script = make_script(env, f'echo "$LOCK_WAIT" > "{marker}"\nexit 0')
    assert run(sched, env, script) == 0
    assert marker.read_text().strip() == "60"


def test_internal_lock_skip_does_not_clear_existing_alert_or_advance_last_ok(sched, env):
    alert(env).write_text("earlier failure\n")
    last_ok(env).write_text(iso(utc(10, 0)))
    assert run(sched, env, make_script(env, "exit 75")) == 75
    assert alert(env).read_text() == "earlier failure\n"
    assert last_ok(env).read_text() == iso(utc(10, 0))


# ---------------------------------------------------------------- outcomes
def test_success_writes_log_updates_last_ok_clears_alert(sched, env):
    alert(env).write_text("old\n")
    assert run(sched, env, make_script(env, "echo refreshed\nexit 0"), why="scheduled") == 0
    assert last_ok(env).exists()
    assert not alert(env).exists()
    text = logs(env)[-1].read_text()
    assert "START why=scheduled" in text and "refreshed" in text and "END rc=0 OK" in text


def test_failure_nonzero_does_not_advance_last_ok_and_writes_alert(sched, env):
    assert run(sched, env, make_script(env, "echo boom\nexit 2")) == 2
    assert not last_ok(env).exists()
    a = alert(env).read_text()
    assert "scout-multi-refresh FAILED" in a and "exit_code=2" in a and "boom" in a


def test_failure_then_success_clears_alert(sched, env):
    assert run(sched, env, make_script(env, "exit 1")) == 1
    assert alert(env).exists()
    assert run(sched, env, make_script(env, "exit 0")) == 0
    assert not alert(env).exists() and last_ok(env).exists()


def test_script_internal_timeout_exit124_alerts(sched, env):
    # run_multi_refresh.sh wraps python in timeout; GNU timeout exits 124
    assert run(sched, env, make_script(env, "exit 124")) == 124
    assert alert(env).exists() and not last_ok(env).exists()


def _alive(pid):
    try:
        st = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0]
        return st != "Z"
    except OSError:
        return False


def test_timeout_kills_process_group_and_alerts(sched, env):
    pidf = env["scout"] / "child.pid"
    script = make_script(env, f'sleep 60 &\necho $! > "{pidf}"\nwait')
    t0 = time.monotonic()
    assert run(sched, env, script, timeout_s=1) == 124
    assert time.monotonic() - t0 < 30
    child = int(pidf.read_text().strip())
    for _ in range(50):
        if not _alive(child): break
        time.sleep(0.1)
    assert not _alive(child)
    assert "timeout" in alert(env).read_text() and not last_ok(env).exists()


def test_timeout_kills_sigterm_ignoring_children(sched, env):
    pidf = env["scout"] / "child.pid"
    script = make_script(env, "bash -c 'trap \"\" TERM; echo $$ > \"" + str(pidf) + "\"; sleep 60' &\nwait")
    assert run(sched, env, script, timeout_s=1) == 124
    child = int(pidf.read_text().strip())
    for _ in range(50):
        if not _alive(child): break
        time.sleep(0.1)
    assert not _alive(child)


def test_default_timeout_is_15_minutes(sched):
    assert sched.MULTI_TIMEOUT_S == 900


@pytest.mark.parametrize("kind", ["missing", "nonexec"])
def test_missing_or_nonexec_script_alerts_without_raising(sched, env, kind):
    s = env["scout"] / "run_multi_refresh.sh"
    if kind == "nonexec":
        s.write_text("#!/bin/bash\nexit 0\n"); s.chmod(0o644)
    assert run(sched, env, s) == 1
    assert kind.replace("nonexec", "not executable") in alert(env).read_text()
    assert not last_ok(env).exists()


def test_runner_exception_does_not_escape(sched, env, monkeypatch):
    script = make_script(env, "exit 0")
    def boom(*a, **k): raise OSError("spawn failed")
    monkeypatch.setattr(sched.subprocess, "Popen", boom)
    assert run(sched, env, script) == 1
    assert alert(env).exists() and not last_ok(env).exists()


def test_cli_runner_mode(env):
    s = make_script(env, "exit 0")
    e = dict(os.environ, LW_SCHED_OPS=str(env["ops"]), LW_SCOUT_MULTI_REFRESH=str(s))
    p = subprocess.run([sys.executable, str(PATCHED), FLAG, "test"], env=e, capture_output=True, timeout=60)
    assert p.returncode == 0 and last_ok(env).exists()
    s2 = make_script(env, "exit 75")
    e["LW_SCOUT_MULTI_REFRESH"] = str(s2)
    p = subprocess.run([sys.executable, str(PATCHED), FLAG, "test"], env=e, capture_output=True, timeout=60)
    assert p.returncode == 75


def test_cli_runner_mode_missing_script_exits_cleanly(env):
    e = dict(os.environ, LW_SCHED_OPS=str(env["ops"]), LW_SCOUT_MULTI_REFRESH=str(env["scout"] / "nope.sh"))
    p = subprocess.run([sys.executable, str(PATCHED), FLAG, "test"], env=e, capture_output=True, timeout=60)
    assert p.returncode == 1 and alert(env).exists()


# ---------------------------------------------------------------- catch-up
def catchup(sched, env, t, running=None, scan=None):
    spawned = []
    started = sched.run_multi_catchup(t, str(env["ops"]), running if running is not None else {},
                                      lambda cmd: spawned.append(cmd) or FakeProc(), scan or (lambda: []))
    return started, spawned


def test_catchup_when_last_ok_missing_then_backoff(sched, env):
    started, spawned = catchup(sched, env, utc(12, 0))
    assert started and spawned[0][-2:] == [FLAG, "catch-up"]
    assert json.loads((env["ops"] / "logs" / "scout-multi-refresh.catchup").read_text())["last_attempt"]
    assert not catchup(sched, env, utc(12, 10))[0]      # within 30 min backoff: no spam
    assert not catchup(sched, env, utc(12, 29))[0]
    assert catchup(sched, env, utc(12, 31))[0]


def test_catchup_threshold_50_minutes(sched, env):
    assert sched.MULTI_CATCHUP_MIN == 50
    last_ok(env).write_text(iso(utc(12, 0)))
    assert not catchup(sched, env, utc(12, 45))[0]
    assert not catchup(sched, env, utc(12, 50))[0]
    assert catchup(sched, env, utc(12, 51))[0]


def test_catchup_alert_open_uses_60_minute_backoff(sched, env):
    alert(env).write_text("x\n")
    assert catchup(sched, env, utc(12, 0))[0]
    assert not catchup(sched, env, utc(12, 45))[0]
    assert catchup(sched, env, utc(13, 1))[0]


def test_catchup_skips_when_lock_held_or_runner_active(sched, env):
    fd = hold(env["ops"] / "locks" / "scout-multi-refresh.lock")
    try:
        assert not catchup(sched, env, utc(12, 0))[0]
    finally:
        os.close(fd)
    assert not catchup(sched, env, utc(12, 0), {"scout-multi-refresh": FakeProc(True)})[0]
    assert not catchup(sched, env, utc(12, 0), scan=lambda: [["python3", "s.py", FLAG, "scheduled"]])[0]
    assert not (env["ops"] / "logs" / "scout-multi-refresh.catchup").exists()   # attempt not consumed
    assert catchup(sched, env, utc(12, 0))[0]


def test_catchup_runs_while_pipeline_lock_held(sched, env):
    fd = hold(env["ops"] / "locks" / "pipeline.lock")
    try:
        assert catchup(sched, env, utc(12, 0))[0]
    finally:
        os.close(fd)


def test_tick_runs_catchup_and_survives_errors(sched, env, monkeypatch):
    s = tick(sched, env, utc(12, 7))       # off slot, no last_ok -> catch-up
    assert [c[-1] for c in multi_spawns(s)] == ["catch-up"]
    def boom(*a, **k): raise RuntimeError("x")
    monkeypatch.setattr(sched, "run_multi_catchup", boom)
    lines = []
    sched.tick(utc(12, 8), str(env["ops"]), {}, lambda cmd: FakeProc(), None, scan=lambda: [], lock_held=lambda o: False,
               log=lines.append)
    assert any("scout-multi-refresh catch-up error" in l for l in lines)


def test_scheduled_start_records_attempt_so_catchup_does_not_double_fire(sched, env):
    script = make_script(env, "exit 75")
    run(sched, env, script, why="scheduled")
    # skipped run recorded an attempt; catch-up within backoff does not start another
    assert not catchup(sched, env, datetime.now(timezone.utc) + timedelta(minutes=5))[0]


# ---------------------------------------------------------------- patch integrity
def test_orig_matches_recorded_hash():
    assert sha(ORIG) == ORIG_SHA256


def test_patch_applies_to_orig_and_reproduces_patched(tmp_path):
    work = tmp_path / "scheduler.py"
    shutil.copy(ORIG, work)
    for dry in (["--dry-run"], []):
        with open(PATCH) as f:
            r = subprocess.run(["patch", "-p0", *dry, str(work)], stdin=f, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
    assert work.read_bytes() == PATCHED.read_bytes()
    assert os.access(PATCHED, os.X_OK) == os.access(ORIG, os.X_OK)


@pytest.mark.skipif(not LIVE.exists(), reason="live scheduler.py not on this machine")
def test_live_scheduler_matches_orig_or_patched():
    # docs/eod-snapshot-rescue (P127 #1) stages a further scheduler.py patch on top of this one;
    # once Mart applies it the live file equals that package's .patched, which is still a legitimate state.
    allowed = {sha(ORIG), sha(PATCHED)}
    eod = ROOT / "docs" / "eod-snapshot-rescue" / "scheduler.py.patched"
    if eod.exists(): allowed.add(sha(eod))
    allowed.update(staged_scheduler_hashes())
    assert sha(LIVE) in allowed
