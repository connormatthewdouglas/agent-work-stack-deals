# Scheduler keep-alive + stale-heartbeat restart/alert — staged ops add-on (P127 #2)

**Status: staged only.** Nothing here is installed. Relay did not edit, install, signal or restart anything in
/workspace/lanternworks/ops, cron, systemd or init. Mart installs after Gauge QA GO (Mart owns live box ops installation).
Approved by Bjorn (P127 #2, ask-kim7qi, Dec 26 2026).

## Why
The box scheduler (`ops/scheduler.py`, heartbeat every 20 s) is the only thing that runs the collectors/imports. If it dies
(OOM, kill, box restart) nothing restarts it unless a bot or a person runs `ops/start-scheduler.sh`. `start-scheduler.sh`
and `sched_guard.py` are idempotent restart helpers, but they only act when something calls them. `watchdog.py` only
reports a stale heartbeat, and it is itself run by the scheduler (minute 11 every 4 h), so it cannot report its own death.

## What this box actually has (read-only check, Dec 26 2026 ~10:45 AM ET)
- PID 1 is `/tini -- /pod-daemon` (container). `systemctl is-system-running` and `systemctl --user` both say **offline**.
- `crontab`, `cron`, `crond`, `anacron`, `at`, `supervisord`, `runit` are **not installed**; no /etc/rc.local.
- `setsid`, `nohup`, `flock` are present.
- `scheduler.py` runs detached (reparented to pid 70), started by hand via `start-scheduler.sh`.

So there is no OS timer to hang a periodic check on. The keep-alive is therefore a **detached supervisor loop**
(`setsid nohup`), independent of any awake bot or Grok Bot quota. Limit: if the whole box/container restarts, the loop dies
with the scheduler; after a box restart Mart (or whoever brings the box up) runs `start-keepalive.sh` once, which also
starts the scheduler on its first check if it is down. Nothing on this image can auto-start at boot.

## Files
| File | Installed as | Purpose |
|---|---|---|
| scheduler_keepalive.py | ops/scheduler_keepalive.py | check logic + `--loop` supervisor |
| start-keepalive.sh | ops/start-keepalive.sh | idempotent detached start of the loop |
| keepalive-scheduler.sh | ops/keepalive-scheduler.sh | one manual check (exit 0 healthy/restarted/busy, 1 otherwise) |
| SHA256SUMS.orig | — | sha256 of the live ops files this add-on depends on (none are modified) |
| ../../tests/test_scheduler_keepalive.py | — | unit tests, fake OS + temp dirs only |

This package **adds** files only. scheduler.py, sched_guard.py, start-scheduler.sh and watchdog.py are not patched.

Live dependency hashes (sha256, Dec 26 2026):

| Live file | sha256 |
|---|---|
| start-scheduler.sh | de23bd304333c894dbc489ed32c6b6ab98069181a32c8272b88f34c77dd696e9 |
| sched_guard.py | 789555e2d9bf00167f9cfe0fd7ed5f9b7d24b389afe783ddf2ec23d964fc15ed |
| scheduler.py | 2ea9c2220aba0b3a1329c9b847d1526b6627b9aaf3f3bfff871a67eda18495d0 |
| watchdog.py | 554e1b42458787c106f01580db0b6c466194ba7148b9b829942258c17c4ff8a0 |

## Behaviour (every 60 s)
Checks BOTH (a) a live scheduler.py process: `ops/logs/scheduler.pid` verified against /proc cmdline, plus a /proc scan for a
python running this ops dir's scheduler.py (same exact-basename rule as sched_guard.py), and (b) heartbeat freshness
(`ops/logs/scheduler.heartbeat` mtime).

| State | Action |
|---|---|
| alive + heartbeat <= 15 min | healthy, no-op. An open `ALERT-scheduler-keepalive.txt` is moved to `scheduler-keepalive.last_alert` |
| dead (no scheduler process) | run `ops/start-scheduler.sh`, write alert |
| alive + heartbeat > 15 min, or heartbeat missing (wedged) | SIGTERM, wait <= 15 s; SIGKILL, wait <= 5 s; only if gone run `start-scheduler.sh`; alert. If still alive: no second scheduler, alert `restart-failed` |

The 15 min threshold is deliberately far above sched_guard's 90 s + 45 s grace, so VM freeze/resume (heartbeat stale <= ~20 s
after resume) never triggers a keep-alive kill.

Bounded restarts: after a restart the next one waits 60 s, then 120, 240, ... capped at 30 min (exponential backoff), and at
most 5 restarts per rolling hour; beyond that it only writes `capped` and leaves it for a human. 30 min of continuous health
resets the counters. Repeated backoff/capped/failed alerts are rewritten at most hourly.

Alert file `ops/logs/ALERT-scheduler-keepalive.txt`:
```
<UTC timestamp> scheduler-keepalive: <restarted|restart-failed|backoff|capped>
reason: <dead|stale-heartbeat (...)>
action: ...
restarts_in_window: n/5
detail: ...
```
watchdog.py already reports every `ops/logs/ALERT-*.txt`, so a keep-alive restart shows up in the next watchdog run with no
watchdog change. Log: `ops/logs/scheduler-keepalive.log`; loop stdout: `ops/logs/scheduler-keepalive.out`;
state: `ops/logs/scheduler-keepalive.state.json`; loop pid: `ops/logs/scheduler-keepalive.pid`.

Locks: `ops/locks/scheduler-keepalive.lock` (one loop) and `ops/locks/scheduler-keepalive-check.lock` (one check at a time;
a concurrent manual check returns `busy`). The keep-alive never takes pipeline.lock or job locks.

## Install (Mart, after Gauge GO)
```bash
cd /workspace/lanternworks/ops
sha256sum -c <repo>/docs/scheduler-keepalive/SHA256SUMS.orig     # all OK; if not, stop and ask Relay to re-check
for f in scheduler_keepalive.py start-keepalive.sh keepalive-scheduler.sh; do
  [ -e "$f" ] && echo "exists: $f (stop and check)"; done
cp <repo>/docs/scheduler-keepalive/scheduler_keepalive.py .
cp <repo>/docs/scheduler-keepalive/start-keepalive.sh <repo>/docs/scheduler-keepalive/keepalive-scheduler.sh .
chmod +x scheduler_keepalive.py start-keepalive.sh keepalive-scheduler.sh
python3 -m py_compile scheduler_keepalive.py && bash -n start-keepalive.sh && bash -n keepalive-scheduler.sh
./keepalive-scheduler.sh          # expect: healthy: scheduler alive pid ..., heartbeat age Ns
./start-keepalive.sh              # starts the detached loop
./start-keepalive.sh              # expect: already running pid ...
```
Installing does not restart the scheduler. After a box/container restart, run `ops/start-keepalive.sh` once.

## Verify
- `ops/logs/scheduler-keepalive.pid` is alive; `scheduler-keepalive.log` has `keep-alive loop started`.
- `ops/logs/scheduler-keepalive.state.json` updates; no `ALERT-scheduler-keepalive.txt` while healthy.
- `python3 -m pytest tests/test_scheduler_keepalive.py`

## Rollback
```bash
cd /workspace/lanternworks/ops
kill "$(cat logs/scheduler-keepalive.pid)"          # stops only the keep-alive loop, not the scheduler
rm -f scheduler_keepalive.py start-keepalive.sh keepalive-scheduler.sh
mv logs/ALERT-scheduler-keepalive.txt logs/scheduler-keepalive.last_alert 2>/dev/null || true
```
Leftover state/log/lock files are inert. No existing ops file was changed, so nothing else to restore.
