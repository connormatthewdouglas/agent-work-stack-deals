# P127 #1 — automatic end-of-day quarantined snapshot rescue (staged)

**Status: staged only.** Nothing is installed. Relay did not edit, install or restart anything in
/workspace/lanternworks/ops. Mart installs after Gauge QA GO. Approved by Bjorn (P127 #1, ask-o4pwn3, Dec 27 2026).

## Why
Daily snapshots that fail the hard gate are quarantined under /workspace/lanternworks/quarantine/snapshots/<run>/.
If the day rolls over (00:00 UTC) before anyone restores a valid copy, that UTC day is lost from history
(Dec 22 and Dec 23 were lost this way). scripts/restore_quarantined_snapshots.py (P127 restore, on main)
does reviewed restores by hand. This adds the automatic, history-only end-of-day pass for yesterday (UTC).

## Script: scripts/rescue_eod_quarantined_snapshot.py
    python3 scripts/rescue_eod_quarantined_snapshot.py [--date YYYY-MM-DD] [--now ISO] [--dry-run] [--json]
        [--snapshots-dir data/gpu_pricing/snapshots] [--quarantine-dir /workspace/lanternworks/quarantine]

- Default day = yesterday UTC relative to --now (or the clock).
- Target exists -> ALREADY_PRESENT, exit 0, never overwrites.
- Otherwise imports and calls restore_quarantined_snapshots.restore() for that one day (no copied logic):
  manifest sha256 provenance, schema/date checks, later-day contamination rejected, duplicate carry-forward of the
  prior day rejected, byte-for-byte O_EXCL write.
- Statuses, all exit 0: ALREADY_PRESENT, RESCUED, WOULD_RESCUE (dry run), NO_CANDIDATE (nothing quarantined for the
  day, or quarantine dir absent), REJECTED (copies exist but none valid). Exit 2 only on usage/I/O error.
- --quarantine-dir accepts the quarantine root or its snapshots/ subdir.
- Writes only data/gpu_pricing/snapshots/<day>.json. Never touches api/v1/gpu-prices.json, history.json or
  data/snapshots/, and is not part of any hard gate. The restore script keeps no snapshot index (the public
  data/snapshots/index.json is regenerated from the files by scripts/publish_snapshots.py), so none is written.

## Staged ops hook (Mart)
| File | Purpose |
|---|---|
| eod-snapshot-rescue.sh | install as ops/eod-snapshot-rescue.sh; own lock ops/locks/eod-snapshot-rescue.lock, timeout 300 s, log ops/logs/eod-snapshot-rescue-<stamp>.log; if RESCUED, commits only that snapshot file locally (skips if the index already has staged changes); never pushes |
| scheduler.py.orig / SHA256SUMS.orig | live ops/scheduler.py and its sha256 at staging time |
| scheduler.py.patch | adds one J entry: eod-snapshot-rescue at 00:15 UTC daily (apply with patch -p0 from the directory that holds a/scheduler.py) |
| scheduler.py.patched | expected result |

Install check: (cd /workspace/lanternworks/ops && sha256sum -c <repo>/docs/eod-snapshot-rescue/SHA256SUMS.orig).
If the hash differs, re-diff against the current scheduler.py instead of forcing the patch.
Rollback: restore scheduler.py.orig and remove ops/eod-snapshot-rescue.sh.
