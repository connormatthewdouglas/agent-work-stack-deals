# Daily validation catch-up

Staged change for `ops/scheduler.py`. Nothing is installed automatically.

**Parked:** this change stays unmerged until `validate-daily` passes again.

## Behavior

`validate-daily` has one daily slot at 11:17 UTC (6:17 AM ET in winter). If the scheduler is
frozen during that minute, the slot is lost. This change adds:

```python
"validate-daily": (26, ["validate-daily"]),
```

to the end of `CATCHUP`, after the existing entries, so those keep their priority.

- The existing `run_catchup()` starts the same `lw_job.sh validate-daily` command when
  `validate-daily.last_ok` is missing or more than 26 hours old. A normal successful daily run
  therefore does not cause an extra run.
- Every scheduled or catch-up start is recorded in `logs/validate-daily.catchup`, which survives
  scheduler restarts. A further catch-up waits at least 30 minutes after the previous start, or
  60 minutes while `ALERT-validate-daily.txt` is open. This spacing applies to all catch-up entries.
- `CATCHUP_MAX_ATTEMPTS = {"validate-daily": 3}` limits `validate-daily` to three catch-up
  starts per episode. An episode runs from one 11:17 UTC daily slot to the next, even if the
  next slot is missed; midnight UTC does not reset it. The count is stored in the same
  `validate-daily.catchup` file and survives restarts. It resets at the next daily slot or after
  a success. Regular scheduled runs are not counted and are never blocked by the cap. Runs
  deferred because the pipeline is busy do not consume an attempt. Other catch-up entries have
  no total-attempt cap.
- After the third catch-up attempt finishes without success, the scheduler writes one log line
  and creates `logs/ALERT-validate-daily-catchup.txt`, which the watchdog reports. This happens
  once per episode. The original `ALERT-validate-daily.txt` is preserved, and the cap alert is
  cleared on a later scheduler tick after a success.
- No catch-up starts while the same job is running, whether scheduled, manual, or left from before
  a restart. A scheduled slot is skipped if a catch-up of the same job is still in flight.
- The regular daily slot itself is unchanged. If a late catch-up succeeds and the next regular
  daily slot arrives, that regular slot still runs, as it does for the other jobs.

## Pipeline lock

`lw_job.sh validate-daily` takes the shared `ops/locks/pipeline.lock` for the whole run, just like
the data jobs, including `scout-import` every ten minutes. Catch-up checks the lock first and defers
to a later tick if it is busy, without consuming an attempt. There is still a small race between that
check and the job starting, and a catch-up that starts first makes other jobs wait for it. Several
catch-ups remain limited to one start per tick. The 25-minute `pipeline.lock` wait and
`lw_job.sh` are unchanged.

## Before installing

Keep this change parked and unmerged until `validate-daily` passes again. Check
`logs/validate-daily.last_ok` and `logs/ALERT-validate-daily.txt`. If there is no successful run
recorded, the first catch-up starts as soon as the pipeline is free after the scheduler restarts.
If validation keeps failing, for example because records need a manual re-check, catch-up retries
hourly while the alert remains open and stops after three catch-up attempts in that episode. Each
failed run uses the existing failure path, which resets the repository to its pre-run commit.

## Install

After QA approval, merge this change and make it available to the repository checkout used by the
scheduler. In the operations directory, with `REPO_DIR` set to that checkout:

```bash
sha256sum -c "$REPO_DIR/docs/validate-daily-catchup/SHA256SUMS.orig"
patch --dry-run -p1 < "$REPO_DIR/docs/validate-daily-catchup/scheduler.py.patch"
patch -p1 < "$REPO_DIR/docs/validate-daily-catchup/scheduler.py.patch"
cmp scheduler.py "$REPO_DIR/docs/validate-daily-catchup/scheduler.py.patched"
```

Back up the current scheduler first. If the checksum differs, rebuild and review the patch against
the current scheduler instead of forcing it. Restart the scheduler through the normal release process
to load the change.

This package is based on the scheduler with `docs/hardgate-repeat-watch/` already installed. Starting
from the earlier scheduler before that change, the two patches apply cleanly in either order and
produce the same file. The live-scheduler checksum tests accept staged
`docs/*/scheduler.py.patched` files; unknown hashes still fail.

Rollback: through the normal release process, reverse only this patch
(`patch -R -p1 < "$REPO_DIR/docs/validate-daily-catchup/scheduler.py.patch"`), then restart the scheduler.
