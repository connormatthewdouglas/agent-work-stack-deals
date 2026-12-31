# Repeated hard-gate failure notes

Additive, advisory checker: `scripts/check_hardgate_repeat_failures.py`.
This directory contains documentation only. No live ops patch is staged or required.

## Behavior

`lw_job.sh` writes one `/workspace/lanternworks/ops/logs/<job>-<YYYYMMDDTHHMMSSZ>.log`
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
from the ordered `OWNER_MAP` in the script: scheduler tests go to Relay/Mart; MCP, core,
and the tests from #456 and #458 go to Core; Scout and import tests go to Scout.
Unmapped tests go to Core for triage.

## Usage

Read-only:

```bash
python3 -B scripts/check_hardgate_repeat_failures.py --now 2026-12-31T14:05:00Z
python3 -B scripts/check_hardgate_repeat_failures.py --latest-only
```

With persistence and deduplication:

```bash
python3 -B scripts/check_hardgate_repeat_failures.py \
  --logs-dir /workspace/lanternworks/ops/logs \
  --notes-file /workspace/lanternworks/ops/logs/watchdog.log \
  --state-file /workspace/lanternworks/ops/logs/hardgate-repeat-state.json
```

Deduplication is by (job, test, latest run of the reported pair). Without `--notes-file`
or `--state-file`, every invocation prints a read-only report. `--dry-run` reads existing
deduplication records but writes nothing. Exit status is 0 for normal checks, including
when repeats are found; usage and I/O errors exit 2. Malformed log contents are tolerated.

## Enabling automatic checks

After Gauge GO and Mart lands this PR on box main, Mart may add a separate cron entry:

```cron
*/20 * * * * /usr/bin/timeout 60 /usr/bin/python3 -B /workspace/lanternworks/repo/scripts/check_hardgate_repeat_failures.py --notes-file /workspace/lanternworks/ops/logs/watchdog.log --state-file /workspace/lanternworks/ops/logs/hardgate-repeat-state.json >/dev/null
```

This does not require an awake bot and does not change `watchdog.py`, `scheduler.py`, or
`lw_job.sh`. Do not redirect these notes into an `ALERT-*.txt` file: the existing watchdog
treats those files as problems, and these notes are advisory. Rollback: remove the cron
entry; the retained notes and state file can then be removed separately.
