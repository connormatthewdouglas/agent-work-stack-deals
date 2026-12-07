# Gate-failed snapshot quarantine and 36h GitHub data-push alert

When a box data job's hard gate fails, `ops/lw_job.sh` resets the working tree
(`git reset --hard` and `git clean -fdq`). That deleted newly collected
`data/gpu_pricing/snapshots/YYYY-MM-DD.json` files (2026-12-06 Lium). A
gitignored public copy under `data/snapshots/` can survive `git clean` (no
`-x`) but is later pruned by `scripts/publish_snapshots.py` once the source
file is gone.

The repo side of this change (scripts, tests, and a scheduled GitHub
workflow) lands with the PR. The box job runner and box watchdog live
**outside** the repo. This directory has the ops patch for Mart to land:

- `lw_job.sh.orig` / `watchdog.py.orig` — live scripts as of the pack
- `lw_job.sh.patched` / `watchdog.py.patched` — proposed scripts
- `lw_job.sh.patch` / `watchdog.py.patch` — unified diffs (`patch -p0` in `/workspace/lanternworks/ops`)
- `quarantine_gate_failed_snapshots.py` — copy into `/workspace/lanternworks/ops/` (same file as `scripts/`)
- `check_github_data_push.py` — copy into `/workspace/lanternworks/ops/` so the box watchdog can import it if the local repo checkout does not have the script yet

**Do not install on the live ops scripts until Mart/Gauge approve.** Do not
auto-publish quarantined snapshots.

Apply (after approval), from a comparison of the live scripts to `*.orig`:

```bash
# 1. Land this PR on the box checkout (or at least copy the two scripts below).
cp docs/gate-failed-snapshots/quarantine_gate_failed_snapshots.py /workspace/lanternworks/ops/
cp docs/gate-failed-snapshots/check_github_data_push.py /workspace/lanternworks/ops/

# 2. Patch the live runners (only if they still match orig).
cp /workspace/lanternworks/ops/lw_job.sh /workspace/lanternworks/ops/lw_job.sh.bak-gate-failed-snapshots
cp /workspace/lanternworks/ops/watchdog.py /workspace/lanternworks/ops/watchdog.py.bak-gate-failed-snapshots
cd /workspace/lanternworks/ops
patch -p0 < /path/to/docs/gate-failed-snapshots/lw_job.sh.patch
patch -p0 < /path/to/docs/gate-failed-snapshots/watchdog.py.patch
```

Quarantine destination: `/workspace/lanternworks/quarantine/snapshots/<UTC-stamp>-<job>/`,
with `manifest.json` (`publish: false`, run time, job, gate reason, sha256 per
file). Override with `LW_SNAPSHOT_QUARANTINE`. Restore is a later review step;
this hook never writes the files back onto main or into the public history.

The 36-hour GitHub alert: `scripts/check_github_data_push.py` plus
`.github/workflows/github-data-push-watch.yml` (every 6 hours, plus
`workflow_dispatch`). It opens or updates one issue labeled `github-data-push`
when the last commit on main that touches `data/gpu_pricing/snapshots/` is
older than 36 hours, and closes it when a newer snapshot lands. The box
watchdog runs the same check against the GitHub API and writes
`ops/logs/ALERT-watchdog.txt`. This is an early warning before the
price-history backup restore-test 2-day freshness gate.
