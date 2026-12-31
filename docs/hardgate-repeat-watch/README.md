# Repeated hard-gate failure notes

Additive, advisory checker: `scripts/check_hardgate_repeat_failures.py`.
This directory documents and stages an hourly job for the existing `ops/scheduler.py`.
Nothing in this change is installed automatically.

## Behavior

`lw_job.sh` writes one `<logs-dir>/<job>-<YYYYMMDDTHHMMSSZ>.log`
per run. The checker reads pytest's `FAILED tests/...::...` and `ERROR tests/...::...`
lines from logs with a completed pytest summary. Several hard-gate invocations in one
job count as one run. Tests classified as vendor-health by `scripts/job_test_classes.py`
are excluded.

Runs without a pytest result (pipeline lock timeouts, feed-integrity failures, or runs
still in progress) are ignored. A completed pytest run in which the test did not fail
breaks the sequence. Jobs are evaluated independently, ordered by the UTC start time in
their filenames.

The default lookback is 72 hours, so a repeated failure that recovered before the next
watchdog check is still reported. Each note says whether that failure streak is still
failing or no longer failing. One note is produced per continuous streak, when the test
fails for the second consecutive time. `--latest-only` instead compares each job's two
latest runs with pytest results, including ongoing streaks longer than two runs.

Notes use the watchdog log layout: a timestamped `watchdog:` line followed by indented
`  - ` details. Run timestamps are shown in UTC and America/New_York. Likely owners come
from the ordered `OWNER_MAP` in the script: scheduler and watchdog tests go to reliability;
MCP, server, and other engine tests go to engine; collection and import tests go to data
pipeline. Unmapped tests go to engine for triage.

## Usage

Set `LW_HARDGATE_LOGS_DIR` to the directory containing job logs, or pass `--logs-dir`.
An explicit `--logs-dir` overrides the environment variable.

Read-only:

```bash
python3 -B scripts/check_hardgate_repeat_failures.py --now 2026-12-31T14:05:00Z
python3 -B scripts/check_hardgate_repeat_failures.py --latest-only
```

With persistence and deduplication (`OPS_DIR` is the operations directory):

```bash
python3 -B scripts/check_hardgate_repeat_failures.py \
  --logs-dir "$OPS_DIR/logs" \
  --notes-file "$OPS_DIR/logs/watchdog.log" \
  --state-file "$OPS_DIR/logs/hardgate-repeat-state.json"
```

Deduplication is by (job, test, latest run of the reported pair). Without `--notes-file`
or `--state-file`, every invocation prints a read-only report. `--dry-run` reads existing
deduplication records but writes nothing. The standalone checker exits 0 for normal checks,
including when repeats are found; usage and I/O errors exit 2. Malformed log contents are
tolerated. The scheduled runner contains these errors.

## Enabling automatic checks

The scheduler runs `hardgate-repeat-watch` every hour at minute 35 UTC.
`scripts/run_hardgate_repeat_watch.py` starts in a separate process, takes only its own
nonblocking lock `ops/locks/hardgate-repeat-watch.lock`, and kills the checker after
60 seconds. It never takes `pipeline.lock`. Errors, timeouts, and missing input directories
are recorded as diagnostics; the scheduled command exits successfully and creates no
`ALERT-*.txt` files. A missing state or notes file is treated as a first run.

Hourly checks surface repeated failures sooner than the watchdog, which runs every four
hours, without hooking into each data job. The 72-hour lookback covers missed hourly slots.

Staged files: `scheduler.py.orig`, `scheduler.py.patch`, `scheduler.py.patched`, and
`SHA256SUMS.orig`. The full scheduler copies necessarily retain the existing scheduler's
environment-specific settings so that their checksums remain verifiable.

After QA approval, merge the repository change and make it available to the scheduler's
repository checkout. This patch must not be installed until the existing live-scheduler
checksum tests also accept the new `docs/hardgate-repeat-watch/scheduler.py.patched` hash.

From the operations directory:

```bash
sha256sum -c "$REPO_DIR/docs/hardgate-repeat-watch/SHA256SUMS.orig"
patch --dry-run -p1 < "$REPO_DIR/docs/hardgate-repeat-watch/scheduler.py.patch"
patch -p1 < "$REPO_DIR/docs/hardgate-repeat-watch/scheduler.py.patch"
cmp scheduler.py "$REPO_DIR/docs/hardgate-repeat-watch/scheduler.py.patched"
```

If the checksum differs, rebuild and review the patch against the current scheduler instead
of forcing it. The running scheduler must be restarted through the normal release process
to load the new entry. The patch changes only one entry at the start of the job list and
does not touch catch-up configuration.

Rollback: through the normal release process, restore `scheduler.py.orig` if no later
scheduler changes were installed (otherwise reverse only this patch), then restart the
scheduler. Retained notes and state can be removed separately.
