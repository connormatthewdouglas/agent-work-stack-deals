#!/usr/bin/env python3
"""Scheduler keep-alive (P127 #2, staged). Bot-independent: runs as a detached OS loop, no Grok Bot needed.

Each check looks at BOTH (a) whether a scheduler.py process is alive (ops/logs/scheduler.pid verified against /proc cmdline,
plus a /proc scan so a lost pid file never causes a duplicate) and (b) whether ops/logs/scheduler.heartbeat is fresh.

  alive + fresh heartbeat                      -> healthy, no-op (an open keep-alive alert is archived)
  alive + heartbeat stale <= STALE_S (15 min)  -> healthy (tolerates VM freeze/resume; sched_guard handles 90 s..15 min)
  dead                                         -> restart via ops/start-scheduler.sh (idempotent sched_guard)
  alive + heartbeat stale > STALE_S (wedged)   -> SIGTERM, wait, SIGKILL, wait; only if gone, ops/start-scheduler.sh

Every restart/failure writes ops/logs/ALERT-scheduler-keepalive.txt (timestamp, reason, action, restart count). Restarts are
bounded: exponential backoff (BACKOFF_BASE_S doubling to BACKOFF_MAX_S) and at most MAX_RESTARTS per WINDOW_S; beyond that it
only alerts (rate-limited) until the window frees up. The loop holds ops/locks/scheduler-keepalive.lock so only one runs.
Never edits scheduler.py, sched_guard.py, start-scheduler.sh or watchdog.py."""
import argparse, fcntl, json, os, signal, subprocess, sys, time
from datetime import datetime, timezone

OPS = os.environ.get("LW_KEEPALIVE_OPS") or "/workspace/lanternworks/ops"
STALE_S = 15 * 60          # heartbeat older than this while the process is alive = wedged
RESUME_GRACE_S = 45        # >2 heartbeat periods (20s): tolerate >15 min VM freeze/resume before killing
RESUME_POLL_S = 5
TERM_WAIT_S = 15           # bounded grace after SIGTERM
KILL_WAIT_S = 5            # bounded grace after SIGKILL
BACKOFF_BASE_S = 60        # wait after the 1st restart before another is allowed; doubles each consecutive restart
BACKOFF_MAX_S = 30 * 60
MAX_RESTARTS = 5           # per rolling WINDOW_S
WINDOW_S = 60 * 60
HEALTHY_RESET_S = 30 * 60  # healthy this long -> consecutive counter and restart history reset
INTERVAL_S = 60            # loop period
REALERT_S = 60 * 60        # while capped/failing, rewrite the alert at most this often


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cmdline_is_scheduler(raw, ops=None):
    """True only for the main scheduler.py daemon, never its --run-* job-runner subprocesses."""
    if not raw:
        return False
    parts = raw.split(b"\0")
    if parts and parts[-1] == b"":
        parts = parts[:-1]
    if not parts or not os.path.basename(parts[0].decode("utf-8", "replace")).startswith("python"):
        return False
    decoded = [p.decode("utf-8", "replace") for p in parts[1:]]
    for i, a in enumerate(decoded):
        if os.path.basename(a) != "scheduler.py":
            continue
        # Exclude child job-runner subcommands (--run-scout-collect, --run-scout-multi-refresh, etc.)
        if any(arg.startswith("--run-") for arg in decoded[i + 1:]):
            return False
        d = os.path.dirname(a)
        if not d or ops is None:
            return True   # relative start (cwd unknown): count it, never risk a duplicate
        return os.path.realpath(d) == os.path.realpath(ops)
    return False


class System:
    """Real OS access. Tests substitute a fake."""
    def __init__(self, ops):
        self.ops = ops

    def clock(self):
        return time.time()

    def sleep(self, s):
        time.sleep(s)

    def hb_age(self):
        try:
            return self.clock() - os.stat(f"{self.ops}/logs/scheduler.heartbeat").st_mtime
        except OSError:
            return None

    def _is_sched(self, pid):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                return cmdline_is_scheduler(f.read(), self.ops)
        except OSError:
            return False

    def scheduler_pids(self):
        pids = set()
        try:
            pid = int(open(f"{self.ops}/logs/scheduler.pid").read().strip())
            if self._is_sched(pid):
                pids.add(pid)
        except (OSError, ValueError):
            pass
        for name in os.listdir("/proc"):
            if name.isdigit() and int(name) != os.getpid() and self._is_sched(int(name)):
                pids.add(int(name))
        return sorted(pids)

    def alive(self, pid):
        try:
            os.stat(f"/proc/{pid}")
            # a zombie has exited
            st = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0]
            return st != "Z"
        except (OSError, IndexError):
            return False

    def signal(self, pid, sig):
        try:
            os.kill(pid, sig)
        except OSError:
            pass

    def start_scheduler(self):
        p = subprocess.run(["bash", f"{self.ops}/start-scheduler.sh"], capture_output=True, text=True, timeout=180)
        return p.returncode, (p.stdout + p.stderr).strip()[-400:]


def _wait_gone(sys_, pids, timeout):
    waited = 0.0
    while True:
        if not any(sys_.alive(p) for p in pids):
            return True
        if waited >= timeout:
            return False
        sys_.sleep(0.5)
        waited += 0.5


def terminate(sys_, pids, term_wait=TERM_WAIT_S, kill_wait=KILL_WAIT_S):
    """SIGTERM then (if needed) SIGKILL, each with bounded grace. True only if every pid is gone."""
    for p in pids:
        sys_.signal(p, signal.SIGTERM)
    if _wait_gone(sys_, pids, term_wait):
        return True
    for p in pids:
        if sys_.alive(p):
            sys_.signal(p, signal.SIGKILL)
    return _wait_gone(sys_, pids, kill_wait)


def load_state(path):
    try:
        d = json.loads(open(path).read())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(path, d):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, sort_keys=True)
    os.replace(tmp, path)


def backoff_s(consecutive):
    if consecutive <= 0:
        return 0
    return min(BACKOFF_BASE_S * (2 ** (consecutive - 1)), BACKOFF_MAX_S)


def write_alert(ops, now, reason, action, restarts_in_window, detail):
    path = f"{ops}/logs/ALERT-scheduler-keepalive.txt"
    with open(path, "w") as f:
        f.write(f"{iso(now)} scheduler-keepalive: {action}\n")
        f.write(f"reason: {reason}\naction: {action}\nrestarts_in_window: {restarts_in_window}/{MAX_RESTARTS}\n")
        if detail:
            f.write(f"detail: {detail}\n")


def archive_alert(ops, now):
    path = f"{ops}/logs/ALERT-scheduler-keepalive.txt"
    if os.path.exists(path):
        os.replace(path, f"{ops}/logs/scheduler-keepalive.last_alert")
        return True
    return False


def log(ops, line):
    with open(f"{ops}/logs/scheduler-keepalive.log", "a") as f:
        f.write(line + "\n")


def check(sys_, ops=None, stale=STALE_S, grace=RESUME_GRACE_S):
    """One keep-alive check. Returns (status, detail). status in healthy | backoff | capped | restarted | restart-failed."""
    ops = ops or sys_.ops
    os.makedirs(f"{ops}/logs", exist_ok=True)
    os.makedirs(f"{ops}/locks", exist_ok=True)
    cfd = os.open(f"{ops}/locks/scheduler-keepalive-check.lock", os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(cfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(cfd)
        return "busy", "another keep-alive check is running"
    try:
        return _check(sys_, ops, stale, grace)
    finally:
        os.close(cfd)


def _check(sys_, ops, stale=STALE_S, grace=RESUME_GRACE_S):
    spath = f"{ops}/logs/scheduler-keepalive.state.json"
    st = load_state(spath)
    now = sys_.clock()
    pids = sys_.scheduler_pids()
    age = sys_.hb_age()
    fresh = age is not None and age <= stale

    # VM-resume grace: a >15 min sandbox VM freeze jumps wall-clock hb_age across the threshold
    # while scheduler.py is still alive and about to write its 20 s heartbeat. Wait up to
    # RESUME_GRACE_S of awake time before declaring the daemon wedged and killing it.
    if pids and not fresh and grace > 0:
        waited = 0.0
        while waited < grace:
            step = min(RESUME_POLL_S, grace - waited)
            sys_.sleep(step)
            waited += step
            now = sys_.clock()
            age = sys_.hb_age()
            if age is not None and age <= stale:
                fresh = True
                break
            if not any(sys_.alive(p) for p in pids):
                pids = sys_.scheduler_pids()
                break

    if pids and fresh:
        since = st.get("healthy_since")
        if since is None:
            st["healthy_since"] = now
        elif now - since >= HEALTHY_RESET_S:
            st["consecutive"] = 0
            st["restarts"] = []
        archived = archive_alert(ops, now)
        save_state(spath, st)
        if archived:
            log(ops, f"{iso(now)} healthy again; archived ALERT-scheduler-keepalive.txt")
        return "healthy", f"scheduler alive pid {pids[0]}, heartbeat age {age:.0f}s"

    st["healthy_since"] = None
    reason = "dead" if not pids else f"stale-heartbeat ({age:.0f}s > {stale}s, wedged)" if age is not None \
        else "stale-heartbeat (missing, wedged)"
    restarts = [t for t in st.get("restarts", []) if now - t < WINDOW_S]
    consecutive = int(st.get("consecutive", 0) or 0)
    last = st.get("last_restart")

    def limited(status, detail):
        last_alert = st.get("last_alert")
        if last_alert is None or now - last_alert >= REALERT_S or st.get("last_alert_status") != status:
            write_alert(ops, now, reason, status, len(restarts), detail)
            log(ops, f"{iso(now)} {status}: {reason}; {detail}")
            st["last_alert"] = now
            st["last_alert_status"] = status
        st.setdefault("restarts", restarts)
        save_state(spath, st)
        return status, detail

    if len(restarts) >= MAX_RESTARTS:
        return limited("capped", f"{len(restarts)} restarts in the last {WINDOW_S // 60} min; not restarting (needs a human)")
    wait = backoff_s(consecutive)
    if last is not None and consecutive > 0 and now - last < wait:
        return limited("backoff", f"last restart {now - last:.0f}s ago; next allowed after {wait}s")

    detail = ""
    if pids:
        if not terminate(sys_, pids):
            st["last_restart"] = now
            st["consecutive"] = consecutive + 1
            st["restarts"] = restarts + [now]
            return limited("restart-failed", f"wedged pid(s) {pids} still alive after SIGTERM/SIGKILL; no second scheduler started")
        detail = f"terminated wedged pid(s) {pids}; "
    try:
        rc, out = sys_.start_scheduler()
    except Exception as e:  # timeout or missing script
        rc, out = 1, f"{type(e).__name__}: {e}"
    st["last_restart"] = now
    st["consecutive"] = consecutive + 1
    st["restarts"] = restarts + [now]
    n = len(st["restarts"])
    if rc == 0:
        action = "restarted"
        write_alert(ops, now, reason, action, n, detail + f"start-scheduler.sh exit 0: {out}")
        log(ops, f"{iso(now)} restarted: {reason}; {detail}start-scheduler.sh exit 0 ({n}/{MAX_RESTARTS} in window)")
        st["last_alert"] = now
        st["last_alert_status"] = action
        save_state(spath, st)
        return action, detail + out
    st["restarts"] = st["restarts"]
    return limited("restart-failed", detail + f"start-scheduler.sh exit {rc}: {out}")


def acquire_loop_lock(ops):
    os.makedirs(f"{ops}/locks", exist_ok=True)
    fd = os.open(f"{ops}/locks/scheduler-keepalive.lock", os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def loop(sys_, ops, interval=INTERVAL_S, max_ticks=None):
    fd = acquire_loop_lock(ops)
    if fd is None:
        print("scheduler-keepalive loop already running (lock held)")
        return 0
    with open(f"{ops}/logs/scheduler-keepalive.pid", "w") as f:
        f.write(str(os.getpid()))
    log(ops, f"{iso(sys_.clock())} keep-alive loop started pid {os.getpid()} interval {interval}s")
    ticks = 0
    try:
        while max_ticks is None or ticks < max_ticks:
            try:
                status, detail = check(sys_, ops)
                if status != "healthy":
                    print(f"{iso(sys_.clock())} {status}: {detail}", flush=True)
            except Exception as e:
                log(ops, f"{iso(sys_.clock())} check error: {type(e).__name__}: {e}")
            ticks += 1
            if max_ticks is None or ticks < max_ticks:
                sys_.sleep(interval)
    finally:
        os.close(fd)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--loop", action="store_true", help="run forever (detached keep-alive)")
    ap.add_argument("--interval", type=int, default=INTERVAL_S)
    ap.add_argument("--ops", default=OPS)
    a = ap.parse_args(argv)
    s = System(a.ops)
    if a.loop:
        return loop(s, a.ops, a.interval)
    status, detail = check(s, a.ops)
    print(f"{status}: {detail}")
    return 0 if status in ("healthy", "restarted", "busy") else 1


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    sys.exit(main())
