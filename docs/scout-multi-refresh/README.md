# Scout multi-refresh every 20 min + scout-import gate dedupe — staged ops patch

**Status: staged only.** Nothing here has been applied. Live /workspace/lanternworks/ops/scheduler.py and
/workspace/lanternworks/ops/lw_job.sh were not edited, restarted or signalled by Relay. Mart applies after Gauge QA GO.
Approved by Bjorn (Trial Session 5 bug #2, both #1 and #2).

## Why
- availability_collected_at stuck / live stock fell to 22/267: the fast multi-vendor refresh
  /workspace/lantern-scout/run_multi_refresh.sh (rows marked availability_refresh "20m") was not scheduled anywhere, and cron is
  not installed. Only the 4x/day full Scout cycle ran, so 1h region-derived stock claims (Verda spot 15m) expired about 1h after
  each cycle.
- scout-import churn: the gate compared inbox manifest.json collected_at (publish time, e.g. 17:57:58Z) with
  data/gpu_availability/latest.json collected_at (max row check time, e.g. 17:56:55Z). They never match, so every 10-min
  scout-import logged "gate open: new snapshot" and rebuilt.

## Files
| File | Purpose |
|---|---|
| scheduler.py.orig / scheduler.py.patched / scheduler.py.patch | live copy, patched scheduler, diff -u |
| lw_job.sh.orig / lw_job.sh.patched / lw_job.sh.patch | live copy, patched runner, diff -u |
| ../../tests/test_scheduler_scout_multi_refresh.py | scheduler tests (temp dirs + stub scripts only) |
| ../../tests/test_scout_import_gate_dedupe.py | gate tests (gate + recorder extracted verbatim, temp dirs only) |
| ../../tests/test_scheduler_scout_collect.py | one line widened: live scheduler hash may also equal this package's scheduler.py.patched after apply |

Hashes (sha256):

| File | sha256 |
|---|---|
| scheduler.py.orig (live) | d062b36f59159d8a174cabdfe72b95717db51e06ceb8335c1924c76290f21580 |
| scheduler.py.patched | 2ea9c2220aba0b3a1329c9b847d1526b6627b9aaf3f3bfff871a67eda18495d0 |
| scheduler.py.patch | 66c12b34aee6d0ef46be1f596cf9c2c7749f0cc758ec802fbeb6e2b134f60024 |
| lw_job.sh.orig (live) | ce14cebf86bf4569eff61764047d43fd5e53356a569b2fa5cd797782b8e7bcf0 |
| lw_job.sh.patched | c4c7d80942921124909e6cb1f6899ae710fc1ccba95c9a672c76e8fb0f65d597 |
| lw_job.sh.patch | eed55005daba2cf956c2f27316a9a0360bf5cc2c190eaf8294bbfc9ee997d584 |

Verified: patch -p0 --dry-run and apply on /tmp copies of both live files reproduce the .patched files byte for byte; the patched
scheduler compiles and the patched lw_job.sh passes bash -n.

## #1 scheduler: scout-multi-refresh (same pattern as PR #421 scout-collect)
- **Schedule.** One J entry scout-multi-refresh at minutes [5, 25, 45] every hour (UTC). scout-import runs at :00/:10/:20/:30/:40/:50,
  so each refresh is imported about 5 min later. Existing jobs, the 4 scout-collect slots, CATCHUP and retry constants are unchanged (tested).
- **Isolation.** The slot is spawned in the background as python3 scheduler.py --run-scout-multi-refresh scheduled (own session), so it
  never blocks the loop. The runner takes ops/locks/scout-multi-refresh.lock non-blocking; it never opens pipeline.lock or
  scout-collect.lock. If its lock is held it logs SKIP and exits 75. A scheduled slot is skipped (logged) if a multi-refresh runner is
  still active (slot, catch-up or manual, including across a scheduler restart via /proc scan).
- **Scout's internal lock.** run_multi_refresh.sh takes out/.scout.lock with flock -w LOCK_WAIT (default 900 s) and exits 75 if busy.
  The runner sets LOCK_WAIT=60 in the child env, so a refresh never sits 15 min behind a 40-min full cycle. Exit 75 from the script is a
  clean skip: logged, no ALERT, last_ok not advanced. The next slot (20 min later) tries again.
- **Timeout.** 900 s (15 min). On timeout the whole process group gets SIGTERM, then SIGKILL after 20 s, so no child workers leak.
  Result: exit 124, alert written, last_ok not advanced. Note: the script's own MULTI_TIMEOUT is also 900 s for refresh_multi.py, and it
  may then spend up to 120 s on t112 plus the push hook; the outer 900 s bound can therefore kill a refresh that runs right up to its own
  internal limit. That is recorded as a timeout failure (alert), never as success.
- **Logging.** ops/logs/scout-multi-refresh-<YYYYmmddTHHMMSSZ>.log per run (runner START/END/SKIP/TIMEOUT lines plus script stdout/stderr;
  the script itself writes its detail to /workspace/lantern-scout/out/cron.log). Slot starts also appear in scheduler.log.
- **last_ok / alert.** ops/logs/scout-multi-refresh.last_ok is written only on a real exit-0 completion. Non-zero exit (incl. the script's
  own timeout exit 124), outer timeout, missing/non-executable script, or runner error writes ops/logs/ALERT-scout-multi-refresh.txt
  (time, reason, exit code, log path, last 25 log lines); the next real success clears it. watchdog.py already reports every ALERT-*.txt.
- **Catch-up.** If scout-multi-refresh.last_ok is missing or older than 50 min, one catch-up run starts, with persisted backoff in
  ops/logs/scout-multi-refresh.catchup: 30 min between attempts, 60 min while the alert is open. Every runner start records an attempt, so
  catch-up never double-fires right after a slot. Skipped if the lock is held or a runner is active. Independent of pipeline.lock.
  First activation: no last_ok exists yet, so the first loop after restart starts one catch-up run (intended).
- No TTL lengthening or restamping anywhere; Scout scripts are unchanged.

## #2 lw_job.sh: scout-import gate dedupe
- After a successful scout-import, ok() (only for JOB=scout-import) records the inbox manifest it used (/tmp/lw_manifest.json, copied at
  gate time) to ops/logs/scout-import.last_manifest as {generation_id, collected_at, files}. fail() never writes it, and the gate-closed
  exit does not either.
- The gate compares the current manifest identity with that state:
  - same generation_id, collected_at and file sha256s: not new, so the gate stays closed unless claims expire within 20 min, it is a
    4-hourly slot (hour % 4 == 0 and minute 10-24) or a manual run. Those three rules are byte-identical to before.
  - new generation_id or collected_at: "new snapshot".
  - **File sha256s are part of the identity on purpose.** refresh_multi.py keeps the snapshot's generation_id and collected_at and only
    rewrites rows, so scout_publish_local.sh republishes the refreshed snapshot with the same generation_id/collected_at and different
    file hashes. With only (generation_id, collected_at), the 20-min refreshes would be ignored by scout-import until something expired.
    pushed_at is excluded (it changes on every publish).
  - no state file yet (first run after apply) or unreadable/corrupt state: falls back to the old comparison, so the first run behaves
    exactly as today, succeeds, and records the state.
  - an import that fails leaves the old state, so the next run sees the new manifest again and retries.
- Known edge: if the importer refuses a snapshot ("Import refused, current availability kept") but the run still ends OK, that manifest is
  recorded and not retried until it changes or an expiry/4-hourly/manual trigger opens the gate. The refusal is logged as before.
- gpu-refresh's import_scout_latest helper is unchanged (out of scope).

## Apply (Mart, after Gauge GO)
    cd /workspace/lanternworks/ops
    sha256sum scheduler.py   # must be d062b36f59159d8a174cabdfe72b95717db51e06ceb8335c1924c76290f21580; if not, stop and re-base
    sha256sum lw_job.sh      # must be ce14cebf86bf4569eff61764047d43fd5e53356a569b2fa5cd797782b8e7bcf0; if not, stop and re-base
    cp -p scheduler.py scheduler.py.bak-pre-multi-refresh-$(date -u +%Y%m%dT%H%MZ)
    cp -p lw_job.sh lw_job.sh.bak-pre-gate-dedupe-$(date -u +%Y%m%dT%H%MZ)
    patch -p0 --dry-run scheduler.py < <repo>/docs/scout-multi-refresh/scheduler.py.patch
    patch -p0 --dry-run lw_job.sh < <repo>/docs/scout-multi-refresh/lw_job.sh.patch
    patch -p0 scheduler.py < <repo>/docs/scout-multi-refresh/scheduler.py.patch
    patch -p0 lw_job.sh < <repo>/docs/scout-multi-refresh/lw_job.sh.patch
    sha256sum scheduler.py   # 2ea9c2220aba0b3a1329c9b847d1526b6627b9aaf3f3bfff871a67eda18495d0
    sha256sum lw_job.sh      # c4c7d80942921124909e6cb1f6899ae710fc1ccba95c9a672c76e8fb0f65d597
    python3 -m py_compile scheduler.py && bash -n lw_job.sh

lw_job.sh is read fresh on every job start, so the gate fix takes effect on the next scout-import with no restart.
The running scheduler keeps the old code until restarted (stop the pid in ops/logs/scheduler.pid, then ops/start-scheduler.sh),
only when Mart decides.

## Verify after apply
- lw_job: two consecutive scout-import runs with an unchanged inbox; the second logs "gate closed: nothing new, nothing expiring"
  (outside expiry/4-hourly triggers). ops/logs/scout-import.last_manifest exists after the first successful import.
- scheduler: scheduler.heartbeat fresh; scheduler.log shows started catch-up scout-multi-refresh, then started scout-multi-refresh at
  :05/:25/:45; ops/logs/scout-multi-refresh-<stamp>.log exists; scout-multi-refresh.last_ok advances; no ALERT-scout-multi-refresh.txt
  (a SKIP exit 75 while the full cycle runs is expected and not an alert).
- Live availability: Lambda/Oblivus/Thunder/Vast/Verda stock claims stay live between full cycles.
- python3 -m pytest tests/test_scheduler_scout_multi_refresh.py tests/test_scout_import_gate_dedupe.py tests/test_scheduler_scout_collect.py

## Rollback
    cd /workspace/lanternworks/ops
    cp -p scheduler.py.bak-pre-multi-refresh-<stamp> scheduler.py   # or: patch -p0 -R scheduler.py < .../scheduler.py.patch
    cp -p lw_job.sh.bak-pre-gate-dedupe-<stamp> lw_job.sh           # or: patch -p0 -R lw_job.sh < .../lw_job.sh.patch
    sha256sum scheduler.py   # d062b36f59159d8a174cabdfe72b95717db51e06ceb8335c1924c76290f21580
    sha256sum lw_job.sh      # ce14cebf86bf4569eff61764047d43fd5e53356a569b2fa5cd797782b8e7bcf0
Restart the scheduler when convenient. Leftover scout-multi-refresh.* state/logs and scout-import.last_manifest are inert.
