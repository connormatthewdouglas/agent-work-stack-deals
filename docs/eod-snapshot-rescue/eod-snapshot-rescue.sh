#!/usr/bin/env bash
# P127 #1: daily end-of-day rescue of yesterday's (UTC) quarantined snapshot. Staged; Mart installs.
# Runs scripts/rescue_eod_quarantined_snapshot.py from the repo checkout, history-only.
# Own lock (never pipeline.lock), bounded timeout, own log. Commits ONLY the rescued snapshot file,
# locally; it never pushes and never touches api/v1/gpu-prices.json.
# Test overrides: LW_EOD_REPO, LW_EOD_OPS, LW_EOD_QUARANTINE, LW_EOD_TIMEOUT_S, LW_EOD_NOW, LW_EOD_COMMIT=0.
set -u
REPO="${LW_EOD_REPO:-/workspace/lanternworks/repo}"
OPS="${LW_EOD_OPS:-/workspace/lanternworks/ops}"
QDIR="${LW_EOD_QUARANTINE:-/workspace/lanternworks/quarantine}"
TIMEOUT_S="${LW_EOD_TIMEOUT_S:-300}"
JOB=eod-snapshot-rescue
mkdir -p "$OPS/logs" "$OPS/locks"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
LOG="$OPS/logs/$JOB-$STAMP.log"
exec >>"$LOG" 2>&1
echo "$(date -u +%FT%TZ) $JOB: start"

exec 9>"$OPS/locks/$JOB.lock"
if ! flock -n 9; then echo "$(date -u +%FT%TZ) $JOB: another run holds the lock; skip"; exit 0; fi

SCRIPT="$REPO/scripts/rescue_eod_quarantined_snapshot.py"
if [ ! -f "$SCRIPT" ]; then echo "$(date -u +%FT%TZ) $JOB: missing $SCRIPT"; exit 2; fi

NOW_ARGS=()
[ -n "${LW_EOD_NOW:-}" ] && NOW_ARGS=(--now "$LW_EOD_NOW")
OUT=$(cd "$REPO" && timeout -k 10 "$TIMEOUT_S" python3 "$SCRIPT" --quarantine-dir "$QDIR" --json "${NOW_ARGS[@]}")
RC=$?
echo "$OUT"
if [ $RC -ne 0 ]; then echo "$(date -u +%FT%TZ) $JOB: rescue exited $RC"; exit $RC; fi

STATUS=$(printf '%s' "$OUT" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("status",""))' 2>/dev/null)
DAY=$(printf '%s' "$OUT" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("day",""))' 2>/dev/null)
echo "$(date -u +%FT%TZ) $JOB: status=$STATUS day=$DAY"

if [ "$STATUS" = "RESCUED" ] && [ "${LW_EOD_COMMIT:-1}" = "1" ] && [[ "$DAY" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
  REL="data/gpu_pricing/snapshots/$DAY.json"
  cd "$REPO" || exit 2
  if git diff --cached --quiet; then
    git add -- "$REL" && git commit -q -m "data: P127 EOD rescue of quarantined snapshot $DAY" -- "$REL" \
      && echo "$(date -u +%FT%TZ) $JOB: committed $REL locally (not pushed)" \
      || echo "$(date -u +%FT%TZ) $JOB: local commit failed; $REL left on disk for the next data commit"
  else
    echo "$(date -u +%FT%TZ) $JOB: index already has staged changes; not committing, $REL left for the next data commit"
  fi
fi
echo "$(date -u +%FT%TZ) $JOB: done"
exit 0
