# Scout collector in scheduler.py (Brain #2026) — staged ops patch

**Status: staged only.** Nothing here has been applied. Live `/workspace/lanternworks/ops/scheduler.py` was not edited,
restarted or signalled by Relay. Mart applies it after Gauge review, when the unfreeze work allows a scheduler restart.

## Why
`cron`/`crontab` is not installed on the Dec 24 box image, so Scout's 4x/day collector cycle
(`/workspace/lantern-scout/cron_run_cycle.sh`, formerly scheduled by `ops/crontab.paused.2026-12-21`) has no scheduler.
This patch runs it from the box scheduler (`ops/scheduler.py`), which is started idempotently by `start-scheduler.sh` /
`sched_guard.py` and survives box rebuilds as long as the scheduler itself is started.

## Files
| File | Purpose |
|---|---|
| `scheduler.py.orig` | exact copy of live `ops/scheduler.py` |
| `scheduler.py.patched` | full patched scheduler |
| `scheduler.py.patch` | `diff -u scheduler.py.orig scheduler.py.patched` |
| `../../tests/test_scheduler_scout_collect.py` | unit tests (load `scheduler.py.patched` directly; temp dirs only) |

- `.orig` sha256: `762845808f2d094c6938c574910d2dca05a9d1550b5c9bab6cf77791dfd2b8cb`
- `.patched` sha256: `d062b36f59159d8a174cabdfe72b95717db51e06ceb8335c1924c76290f21580`

## Schedule (4x/day, unchanged historical times)
Historical crontab (`CRON_TZ=America/New_York`): 04:15, 10:45, 16:15, 22:45 ET. The scheduler is UTC-only, so the slots are
the same instants in UTC (EST, UTC-5; in summer/EDT they would be one hour earlier in ET — revisit at the March DST change).

| scout-collect slot (UTC) | ET (EST) | Next related slot | Lead |
|---|---|---|---|
| 03:45 | 22:45 (prev. day) | scout-import every 10 min | imported within 10 min of cycle end |
| 09:15 | 04:15 | gpu-refresh-primary 10:23 UTC / 05:23 ET | **68 min before** primary (longest observed cycle 58 min, so it normally finishes by ~10:13 UTC) |
| 15:45 | 10:45 | gpu-refresh-fallback 14:47 UTC / 09:47 ET | 58 min **after** fallback (historical time kept) |
| 21:15 | 16:15 | scout-import every 10 min | imported within 10 min of cycle end |

Other existing slots (unchanged): lium-collect :40 every 2 h, verda-recite 10:30 UTC, backup 06:37 UTC, validate-daily 11:17 UTC,
watchdog :11 every 4 h, scout-import every 10 min. Because scout-collect has its own lock and its own process, overlap with
these jobs is harmless; the stagger matters only for data freshness. `scout-import` runs every 10 minutes, so there is no
single "scout-import slot" to precede; every cycle is imported by the next 10-minute import.

Note on the 15:45 UTC slot: it keeps Scout's approved historical cadence. Moving it before the 14:47 UTC fallback would be a
cadence change and is left to Bjorn/Scout.

## Design
- **Dispatch / isolation.** Each slot is a normal `J` entry that the existing `tick()` spawns with `_spawn` (Popen,
  `start_new_session=True`), i.e. asynchronous: a slow scout-collect never blocks the scheduler loop or other jobs, and other
  jobs never block it. The spawned command is `python3 <scheduler.py> --run-scout-collect <scheduled|catch-up>`, a runner mode
  in the same file (no extra installed script to lose on a rebuild).
- **Lock isolation.** The runner takes `ops/locks/scout-collect.lock` with non-blocking `flock`. It never opens
  `ops/locks/pipeline.lock` (the lw_job.sh repo lock). If its lock is held, it logs `SKIP`, exits 75, and leaves last_ok/alert
  unchanged. Scout's own wrapper lock (`/workspace/lantern-scout/logs/.cron_run_cycle.lock`) and `out/.scout.lock` are unchanged.
  A scheduled slot is also skipped (logged) if another scout-collect runner is still active.
- **Timeout.** Default 90 min (`LW_SCOUT_COLLECT_TIMEOUT_S`). Observed wrapper runtimes Dec 13–24: 7–58 min, so 15–20 min would
  kill normal runs. The script runs in its own session; on timeout the whole process group gets SIGTERM, then SIGKILL after a
  20 s grace, so child browser/python workers do not leak. Result: exit 124, alert written, last_ok not advanced.
- **Logging.** One log per run: `ops/logs/scout-collect-<YYYYmmddTHHMMSSZ>.log` (stdout/stderr of the wrapper, plus runner
  START/END/SKIP/TIMEOUT lines). Slot starts are also logged in `ops/logs/scheduler.log` ("started scout-collect-HHMM").
- **last_ok / alerts.** `ops/logs/scout-collect.last_ok` is written only when the wrapper exits 0 **and** actually ran a cycle.
  `cron_run_cycle.sh` exits 0 on a SKIP (its wrapper lock or `out/.scout.lock` held), so the runner reads the lines the wrapper
  appended to `/workspace/lantern-scout/logs/cron-run-cycle-*.log`; a SKIP leaves last_ok and the alert unchanged (a stale
  timestamp stays a failure signal). Non-zero exit, timeout, missing/non-executable script, or a runner error writes
  `ops/logs/ALERT-scout-collect.txt` (time, reason, exit code, log path, last 25 log lines). The next real success clears it.
  The existing `watchdog.py` already reports every open `ALERT-*.txt`, so this alert reaches the watchdog with no watchdog change.
- **Missing script.** If `/workspace/lantern-scout/cron_run_cycle.sh` is missing or not executable: log + alert, exit 1, no crash.
  All runner errors are caught; the scout catch-up call in `tick()` is wrapped in try/except like the existing catch-up.
- **Catch-up / startup.** If `scout-collect.last_ok` is missing or older than 8 h (slots are 6 h apart), one catch-up run is
  started, with the existing persisted backoff in `ops/logs/scout-collect.catchup`: 30 min between attempts, 60 min while the
  alert is open, so a deterministic failure is not hammered and a restart does not re-fire it. Independent of pipeline.lock.
  **First activation:** there is no `scout-collect.last_ok` yet, so the first loop after the patched scheduler starts runs one
  catch-up cycle (intended: it restores Scout promptly).
- Existing jobs, CATCHUP table and retry constants are unchanged (tested).

## Apply (Mart, after Gauge GO)
```bash
cd /workspace/lanternworks/ops
sha256sum scheduler.py      # must be 762845808f2d094c6938c574910d2dca05a9d1550b5c9bab6cf77791dfd2b8cb; if not, stop and re-base
cp -p scheduler.py scheduler.py.bak-pre-scout-collect-$(date -u +%Y%m%dT%H%MZ)
patch -p0 --dry-run scheduler.py < <repo>/docs/scout-scheduler/scheduler.py.patch
patch -p0 scheduler.py < <repo>/docs/scout-scheduler/scheduler.py.patch
sha256sum scheduler.py      # must be d062b36f59159d8a174cabdfe72b95717db51e06ceb8335c1924c76290f21580
python3 -m py_compile scheduler.py
```
The running scheduler keeps the old code until it is restarted. Restart only when Mart decides (e.g. stop the scheduler pid in
`ops/logs/scheduler.pid`, then `ops/start-scheduler.sh`). Do not install cron as well: two schedulers would double-run Scout
(the wrapper lock would make one skip, but it is unnecessary).

## Verify after restart
- `ops/logs/scheduler.heartbeat` fresh; `scheduler.log` shows `started catch-up scout-collect` (first start) and later
  `started scout-collect-HHMM` at the slots.
- `ops/logs/scout-collect-<stamp>.log` exists; `ops/logs/scout-collect.last_ok` updated after a successful cycle.
- `/workspace/lantern-scout/logs/cron-run-cycle-<ET date>.log` shows `invoked_by=scheduler`.
- No `ops/logs/ALERT-scout-collect.txt`.
- `python3 -m pytest tests/test_scheduler_scout_collect.py`

## Rollback
```bash
cd /workspace/lanternworks/ops
cp -p scheduler.py.bak-pre-scout-collect-<stamp> scheduler.py     # or: patch -p0 -R scheduler.py < .../scheduler.py.patch
sha256sum scheduler.py      # 762845808f2d094c6938c574910d2dca05a9d1550b5c9bab6cf77791dfd2b8cb
```
Then restart the scheduler when convenient. Leftover `scout-collect.*` state files and logs are inert and can stay.
