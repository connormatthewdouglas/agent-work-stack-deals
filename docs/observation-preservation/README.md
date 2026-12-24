# Observation preservation, per-vendor staging, and feed coverage watch

Implements Recovery steps 1, 3 and 5 of the Dec 24 QA handoff
(`second-opinion-qa-handoff-20261224.md`). No gate, the 135 integrity floor,
`check_gpu_changes`, the pytest suite or T41 is changed.

| Step | Repo files (land with the PR) |
|---|---|
| 1. Preserve observations before rollback | `scripts/quarantine_gate_failed_observations.py` |
| 3. Per-vendor staging + single-vendor quarantine | `scripts/stage_vendor_observations.py` |
| 5. Publication age + eligible coverage forecast | `scripts/check_feed_coverage_forecast.py`, `.github/workflows/feed-coverage-watch.yml` |

`scripts/quarantine_gate_failed_snapshots.py` (PR #408) is unchanged.

## Box ops patches (for Mart, after Gauge GO and landing)

The box job runner and box watchdog live outside the repo. Nothing here is applied
to `/workspace/lanternworks/ops/` by this PR.

`.orig` copies of the live scripts, taken Dec 24 2026 ~7:00 AM ET:

```
6e92c73fd6a49bd58690177c96e7c6a893bb1d0e94b30b9053aa959e03ad0859  lw_job.sh.orig   (/workspace/lanternworks/ops/lw_job.sh)
d54e6c06e7011dd066a3773d8ed79397fbb16f7455db1155914c7222823468f6  watchdog.py.orig (/workspace/lanternworks/ops/watchdog.py)
```

What the patches do:

- `lw_job.sh.patch`
  - `fail()`: after the existing snapshot quarantine and before `git reset --hard` /
    `git clean -fdq`, runs `scripts/quarantine_gate_failed_observations.py` (non-fatal).
    It copies the last published feed from `$PRE` (`last_published_feed.json`, mode 0444)
    and every new/modified `data/gpu_pricing/*.json`, `data/gpu_availability/*.json` and
    daily snapshot to `/workspace/lanternworks/quarantine/observations/<stamp>-<job>/`
    with `manifest.json` (`publish: false`). `last_ok` is untouched on failure.
  - Adds `hydrate_vendors` and `stage_vendors` (both non-fatal).
  - `hydrate_vendors` runs at the start of `gpu-refresh`, `lium-collect`, `scout-import`
    and `verda-recite`, and again just before `stage_vendors`, because a refused Scout
    import checks out `data/gpu_pricing` and would otherwise drop hydrated files.
  - `stage_vendors` runs after collection/import and before the candidate feed is built.
    A failing vendor is quarantined and only that file is restored from `$PRE`; the
    unchanged whole-feed gates still decide the run.
- `watchdog.py.patch`: adds the live-feed coverage/forecast check to the box watchdog's
  problem list (alert only).

Apply (only if the live files still match the `.orig` hashes):

```bash
sha256sum /workspace/lanternworks/ops/lw_job.sh /workspace/lanternworks/ops/watchdog.py
# must equal the two hashes above; otherwise rebase the patch and re-review
D=/workspace/lanternworks/repo/docs/observation-preservation   # after landing
cp /workspace/lanternworks/ops/lw_job.sh /workspace/lanternworks/ops/lw_job.sh.bak-observation-preservation
cp /workspace/lanternworks/ops/watchdog.py /workspace/lanternworks/ops/watchdog.py.bak-observation-preservation
cd /workspace/lanternworks/ops
patch -p0 --dry-run < $D/lw_job.sh.patch
patch -p0 --dry-run < $D/watchdog.py.patch
patch -p0 < $D/lw_job.sh.patch
patch -p0 < $D/watchdog.py.patch
bash -n lw_job.sh && python3 -m py_compile watchdog.py
cmp lw_job.sh $D/lw_job.sh.patched && cmp watchdog.py $D/watchdog.py.patched && echo matches-reviewed-patched-files
```

The scripts are read from the box checkout `$REPO/scripts/`, so the PR must be on box
main before the ops patches are applied. Before that, the patched runner logs
"script missing" and behaves as before.

Verify after applying:

```bash
ls -la /workspace/lanternworks/staging/vendors/        # ledger.json + staged vendor files after the next data job
ls -la /workspace/lanternworks/quarantine/observations/ # preserved runs (publish: false)
python3 /workspace/lanternworks/repo/scripts/check_feed_coverage_forecast.py --from-url https://thelanternworks.com/api/v1/gpu-prices.json; echo exit=$?
python3 /workspace/lanternworks/repo/scripts/stage_vendor_observations.py quarantine-check
```

Rollback: restore the two `.bak-observation-preservation` files. Staged and quarantined
copies are outside the worktree and are never published automatically.

## Coverage check semantics

- Eligible coverage counts published `rates` still inside their hold window at the clock,
  using exact raw age: 48 h for daily and batch rows (from `verified_at`, else `checked_at`),
  7 days for `price_check == "manual snapshot"`.
- Forecast at +6 h, +12 h and +24 h assumes no new refresh lands.
- `PAGE` (exit 2): eligible coverage < 135, zero eligible offers, publication age >= 24 h,
  or unreadable feed. `WARN` (exit 1): publication age > 12 h, or a forecast below 135.
  Otherwise `OK` (exit 0).
- On the frozen live feed (Dec 24) it returns PAGE: 271 published rows, 0 eligible.
  Evaluated at Dec 16 00:00 ET it returns WARN, because the +12 h forecast is 59.
