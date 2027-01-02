#!/bin/sh
# Pre-merge: import the LATEST scout-data snapshot into a throwaway worktree of HEAD, rebuild, and run the full
# test suite there, so a change in Scout's data or note text fails CI before the live import does (v34, 2026-10-30).
# Usage: sh scripts/check_latest_scout_import.sh   (needs: git fetch access to origin scout-data; python deps installed)
set -eu
ROOT=$(git rev-parse --show-toplevel)
W=$(mktemp -d)/wt
T=$(mktemp -d)
trap 'git -C "$ROOT" worktree remove --force "$W" >/dev/null 2>&1 || true; rm -rf "$T"' EXIT
# Always fetch scout-data, so the check judges the newest snapshot. With an origin remote, fetch it from origin.
# Without one (the box checkout fetches by URL), fetch from origin's URL if configured, else from LW_SCOUT_DATA_URL or
# the GitHub repo. The old no-origin path skipped the fetch and used whatever local origin/scout-data was there, which
# could be stale (Dec 13: it was). A failed fetch fails loudly; it never falls back to the local ref.
if git -C "$ROOT" remote get-url origin >/dev/null 2>&1; then
  SCOUT_SRC=origin
else
  SCOUT_SRC=$(git -C "$ROOT" config --get remote.origin.url || true)
  SCOUT_SRC=${SCOUT_SRC:-${LW_SCOUT_DATA_URL:-https://github.com/connormatthewdouglas/agent-work-stack-deals.git}}
fi
if ! git -C "$ROOT" fetch -q "$SCOUT_SRC" "+refs/heads/scout-data:refs/remotes/origin/scout-data"; then
  # Gauge N2 (1213b): never print credentials embedded in the source URL (scheme://user:pass@host -> scheme://***@host).
  SCOUT_SRC_SAFE=$(printf '%s' "$SCOUT_SRC" | sed -E 's#(://)[^/@]*@#\1***@#')
  echo "::error title=scout-data fetch failed::latest-scout-import: could not fetch scout-data from $SCOUT_SRC_SAFE; not using the local origin/scout-data ref, which may be stale" >&2
  exit 1
fi
git -C "$ROOT" worktree add -q --detach "$W" HEAD
for f in feed_enriched_v2_latest availability_v2_latest; do
  git -C "$ROOT" show "origin/scout-data:latest/$f.json" > "$T/$f.json"
done
git -C "$ROOT" show origin/scout-data:latest/manifest.json > "$T/manifest.json" 2>/dev/null || : > "$T/manifest.json"
git -C "$ROOT" show origin/scout-data:latest/latest_manifest.json > "$T/latest_manifest.json" 2>/dev/null || : > "$T/latest_manifest.json"
echo "scout-data $(git -C "$ROOT" rev-parse --short origin/scout-data): $(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("generation_id"))' "$T/manifest.json" 2>/dev/null || echo '?')"
cd "$W"
# One build clock for the whole rebuild and the tests, so they judge the tree as of the moment it was built
# (otherwise a claim expiring between the build and the test run flips the result).
LW_AVAIL_NOW=${LW_AVAIL_NOW:-$(date -u +%Y-%m-%dT%H:%M:%SZ)}; export LW_AVAIL_NOW
# Gauge B1 / Bjorn 2026-11-17: empty or zero-row = fail. Zero rows, no parseable checked_at, or a source with rows
# on main and none in the snapshot is missing data and hard-fails here, before the stale check below.
python3 scripts/check_scout_snapshot_rows.py "$T/feed_enriched_v2_latest.json" --avail "$T/availability_v2_latest.json" || exit 1
# Sturdiness pass (Relay, 2026-11-17): a snapshot that is merely too OLD to import is stale data, not a code
# failure. It warns, is written to $LW_STALE_NOTES (routed to the freshness-watchdog issue on main), and exits 0,
# so it never blocks a PR or a merge. Only a numeric age matches ("is ?h old" = unparseable = fail). Any other import refusal (manifest sha256, version, parse) or any test
# failure below still exits 1.
if ! LW_SCOUT_MANIFESTS="$T/manifest.json:$T/latest_manifest.json" LW_SCOUT_AVAIL="$T/availability_v2_latest.json" \
  python3 scripts/import_scout_availability.py "$T/feed_enriched_v2_latest.json" > "$T/import.log" 2>&1; then
  cat "$T/import.log"
  if grep -Eq '^Scout snapshot .* is [0-9.]+h old \(> [0-9.]+h\); refusing to import$' "$T/import.log"; then
    # Bjorn 2026-11-17: 7-day cap. A snapshot older than 168h is no longer "merely stale": hard fail.
    age=$(grep -E '^Scout snapshot ' "$T/import.log" | tail -1 | sed -n 's/.* is \([0-9.]*\)h old .*/\1/p')
    if awk -v a="$age" 'BEGIN{exit !(a+0 > 168)}'; then
      echo "::error title=Scout snapshot past 7-day cap::latest-scout-import: Scout snapshot is ${age}h old (> 168h hard cap)"
      exit 1
    fi
    msg="latest-scout-import: $(grep -E '^Scout snapshot ' "$T/import.log" | tail -1) (skipped, not a code failure)"
    echo "::warning title=Stale Scout snapshot::$msg"
    [ -n "${LW_STALE_NOTES:-}" ] && echo "$msg" >> "$LW_STALE_NOTES"
    echo LATEST_SCOUT_IMPORT_STALE_SKIPPED
    exit 0
  fi
  exit 1
fi
cat "$T/import.log"
# Same extras as .github/workflows/scout-import.yml: T112 rates + wider-GPU batch.
# Without the wider import, 48h batch holds drop V100 / rental pages and this gate
# would fail even when the live import (which does merge wider) would be green.
if git -C "$ROOT" show origin/scout-data:latest/t112_availability_rate_7d.json > "$T/t112.json" 2>/dev/null \
   && [ -s "$T/t112.json" ] \
   && python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d.get("kind")=="t112_availability_rate_inputs" else 1)' "$T/t112.json"; then
  cp "$T/t112.json" data/gpu_availability/scout_rate_7d.json
fi
if git -C "$ROOT" show origin/scout-data:latest/wider_gpu_prices_latest.json > "$T/wider.json" 2>/dev/null; then
  LW_WIDER_GEN="$(git -C "$ROOT" log -1 --format=%s origin/scout-data -- latest/wider_gpu_prices_latest.json | grep -o 'gen [^ ]*' | cut -c5- || true)" \
    python3 scripts/import_scout_wider.py "$T/wider.json" || {
      git checkout -q -- data/gpu_pricing
      echo "wider-gpu import refused, current records kept"
    }
  python3 scripts/sync_today_snapshot.py || exit 1
fi
python3 scripts/normalize_gpu_sources.py || exit 1
python3 scripts/generate_seo_pages.py > /dev/null
python3 scripts/gpu_index.py . api/v1 > /dev/null
python3 scripts/generate_seo_pages.py > /dev/null
# _finalize_feed_updated_at may have advanced the stamp past this script's start
# clock (a 1h claim crossing the 25-min build horizon). Re-pin and regenerate so
# the tree, and later pytest, share the written feed_updated_at — same as
# scout-import.yml and gpu-refresh.yml.
export LW_AVAIL_NOW="$(python3 -c "import json; print(json.load(open('api/v1/gpu-prices.json'))['feed_updated_at'])")"
python3 scripts/generate_seo_pages.py > /dev/null
if ! git diff --quiet -- deals.json api/v1/deals.json; then echo "deals.json changed during an availability rebuild"; exit 1; fi
# the index pins the commit that last changed gpu-prices.json; in a throwaway tree that is "uncommitted": commit locally
git -c user.name=ci -c user.email=ci@localhost commit -qam "ci: latest scout snapshot (throwaway)" || true
export LW_AVAIL_NOW="$(python3 -c "import json; print(json.load(open('api/v1/gpu-prices.json'))['feed_updated_at'])")"
python3 scripts/gpu_index.py . api/v1 > /dev/null && python3 scripts/generate_seo_pages.py > /dev/null
# Commit the index pin before pytest so dest pages-match tests (which worktree HEAD) see
# the same tree the generator just wrote. A dirty pin only was enough to mismatch dest.
if [ -n "$(git status --porcelain)" ]; then git add -A && git -c user.name=ci -c user.email=ci@localhost commit -qm "ci: pin GPU index to the feed commit"; fi
# Release-only opt-in. With LW_RELEASE_TEST_WORKERS unset, or LW_RELEASE_PARALLEL=0,
# the original serial command below runs unchanged.
if [ "${LW_RELEASE_PARALLEL:-}" != 0 ] && [ -n "${LW_RELEASE_TEST_WORKERS:-}" ]; then
  LANTERN_DEALS_FILE=api/v1/deals.json python3 scripts/run_release_pytest.py -q tests
else
  LANTERN_DEALS_FILE=api/v1/deals.json python3 -m pytest -q tests
fi
echo LATEST_SCOUT_IMPORT_OK
