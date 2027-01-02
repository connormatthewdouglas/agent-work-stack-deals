# Prioritize overdue full collections over multi-refresh

Staged scheduler change only. Merging this directory does not install it.

Both `scout-collect` and `scout-multi-refresh` use the shared data-collection lock.
The full collection skips immediately if that lock is busy, so repeated multi-refresh
runs could previously prevent an overdue full collection from starting.

## Behavior

Before starting either a regular `scout-multi-refresh` slot or a multi-refresh catch-up,
the scheduler checks whether `scout-collect` is due. It is due when:

- its last successful run is missing or older than 8 hours, which is the existing
  full-collection catch-up condition, including while that catch-up is in backoff;
- it is currently running; or
- it started earlier in the same scheduler tick.

If both jobs are due, `scout-collect` starts first when its existing backoff and running
checks allow it. An overdue full-collection catch-up is started before a regular
multi-refresh slot. The multi-refresh is then skipped without recording a catch-up attempt,
so it remains eligible after the full collection finishes.

Each priority skip leaves multi-refresh state unchanged. The first skip writes one log line,
as does each later skipped regular slot. Repeated catch-up skips between those slots write
at most one line every 30 minutes, and a regular slot and a catch-up in the same minute do
not produce duplicate skip lines.

A multi-refresh that is already running is not interrupted. Schedules, timeouts, locks,
and directly invoked manual runner commands are unchanged.

## Anti-starvation bounds

1. **Consecutive failures:** after 3 consecutive `scout-collect` catch-up failures for
   reasons other than a busy lock, multi-refresh returns to its previous scheduling
   behavior until the next successful full collection resets the count. Failures include
   nonzero exits, timeouts, missing scripts, runner errors, and wrapper skips unrelated to
   locks. Skips caused by a busy lock neither increment nor reset the count.
2. **Maximum deferral:** if multi-refresh has been deferred for at least 120 minutes since
   the first skip in the current window, the next eligible multi-refresh is allowed. A new
   120-minute window begins at the following skip. This also covers repeated lock skips or
   a collection that never starts.

Priority state is stored in `ops/logs/scout-collect-priority.json` and survives scheduler
restarts. While the failure bound has released priority, the scheduler still starts an
available full collection before multi-refresh.

## Installation

Before installing, resolve the checksum check in
`tests/test_hardgate_repeat_scheduler.py::test_staged_original_matches_live_and_patch_applies`
(line 88). It currently passes, but it accepts only its own original and patched files and
will fail after this scheduler is installed. Any change to that test requires approval
from the chief of staff. The four generic scheduler checksum tests accept both the current
and the new scheduler automatically.

After QA approval and merging, make the repository change available to the scheduler's
repository checkout. Install between scheduled runs, when no collection is running.
From the operations directory, with `REPO_DIR` set to the repository checkout:

```bash
sha256sum -c "$REPO_DIR/docs/scout-collect-priority/SHA256SUMS.orig"
patch --dry-run -p1 < "$REPO_DIR/docs/scout-collect-priority/scheduler.py.patch"
cp -p scheduler.py scheduler.py.bak-pre-scout-collect-priority
install -m 755 "$REPO_DIR/docs/scout-collect-priority/scheduler.py.patched" scheduler.py.new
mv scheduler.py.new scheduler.py
cmp scheduler.py "$REPO_DIR/docs/scout-collect-priority/scheduler.py.patched"
```

If the checksum differs, do not force the patch; rebuild and review it against the current
scheduler. Restart only the main scheduler through the normal release process, without
stopping running jobs, and verify that its heartbeat advances and the checksum tests pass.

- Original scheduler SHA-256: `5a621e12b64d11825396bf3e0f3ce27d0a1c41e44ef8e5439d95e7ef7a7454ad`
- Patched scheduler SHA-256: `30bff1c42752a66fb3b3ff77c4690b6072a447375db45a7d58bb77ab630b866d`

Rollback: through the normal release process, restore the backup if no later scheduler
changes were installed; otherwise reverse only this patch. Restart the main scheduler.
The optional priority state file can then be removed.

## Combined installation with daily-validation catch-up (#477)

This patch and #477's patch apply cleanly in either order and produce the same file, with
SHA-256 `423a092aa3fb29e58761a5dfe47148a9bbcf484caf5ca61fc18495f8b2157294`.
That combined file is not itself a staged `scheduler.py.patched` file. If both are installed,
first add the reviewed combined file as `docs/<name>/scheduler.py.patched` through the
normal release process, or the checksum tests will reject it.
