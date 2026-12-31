#!/usr/bin/env python3
"""QA check re21 P1: raw repo data (data/, snapshots/) is not published. Only allowlisted public files stay,
with any availability fields stripped. With --check, nothing is changed; the run fails if raw data is in the site dir."""
import json, os, sys, shutil
import publish_snapshots
AVAIL_KEYS = {"in_stock", "availability", "available_regions", "available_regions_detail", "available_regions_label",
              "stock_level", "checked_at", "availability_expires_at", "regions_expires_at", "derived_from_regions",
              "feed_status", "feed_min_offers", "availability_source"}
ALLOW = {"data/deal_gotchas.json"}  # linked from /changelog/; curated notes, no stock fields
RAW_DIRS = ("data", "snapshots")
# Published daily GPU snapshots (copies of data/gpu_pricing/snapshots/). New dated
# files are allowlisted by pattern so a new day needs no edit here. Served as-is
# (like api/v1 feeds); do not strip historical fields. Paths use fullmatch plus a
# real calendar date (impossible dates and a trailing newline are rejected).
# Dated files must also carry schema lantern-works-gpu-snapshot/1.


def _norm(rel: str) -> str:
    return rel.replace("\\", "/")


def is_snapshot_pub(rel: str) -> bool:
    return publish_snapshots.published_rel_kind(_norm(rel)) is not None


def is_allowed(rel: str) -> bool:
    rel = _norm(rel)
    return rel in ALLOW or publish_snapshots.published_rel_kind(rel) is not None


def _dated_snapshot_schema_ok(path: str) -> bool:
    try:
        doc = json.load(open(path, encoding="utf-8"))
    except Exception:
        return False
    return isinstance(doc, dict) and doc.get("schema") == publish_snapshots.SNAPSHOT_SCHEMA


def strip(o):
    if isinstance(o, dict): return {k: strip(v) for k, v in o.items() if k not in AVAIL_KEYS}
    if isinstance(o, list): return [strip(v) for v in o]
    return o

def has_avail(o):
    if isinstance(o, dict): return any(k in AVAIL_KEYS for k in o) or any(has_avail(v) for v in o.values())
    if isinstance(o, list): return any(has_avail(v) for v in o)
    return False

def files(site):
    for d in RAW_DIRS:
        for root, _, fs in os.walk(os.path.join(site, d)):
            for f in fs: yield os.path.relpath(os.path.join(root, f), site)

SKIP_TOP = ("api/v1/",)  # guarded feeds: availability fields are allowed there (they are expiry-checked)

def served_json(site):
    """re23 Q2: every .json the site serves outside api/v1 (any folder)."""
    for root, dirs, fs in os.walk(site):
        dirs[:] = [d for d in dirs if not d.startswith((".", "_")) and d != "node_modules"]
        for f in fs:
            rel = os.path.relpath(os.path.join(root, f), site).replace(os.sep, "/")
            if f.endswith(".json") and not rel.startswith(SKIP_TOP):
                yield rel


# Internal operational files remain in git but are removed from the separate site output before upload.
# The repo-root deployment copies dotfiles out, so a root .assetsignore would not reach the upload.
INTERNAL_DIRS = (
    "core/",
    "hosted/",
    "collector/",
    "mcp_server/",
    "docs/eod-snapshot-rescue/",
    "docs/gate-failed-snapshots/",
    "docs/observation-preservation/",
    "docs/scheduler-keepalive/",
    "docs/scout-multi-refresh/",
    "docs/scout-scheduler/",
    "docs/vendor-isolation/",
    "cron-dispatch/",
)
INTERNAL_ARTIFACT_ROOTS = ("docs/", "scripts/")
INTERNAL_ARTIFACT_SUFFIXES = (".orig", ".patched", ".patch", ".bak", ".log")
INTERNAL_FILES = frozenset({
    # Build and collection scripts containing internal operational details.
    "scripts/availability_rate_7d.py",
    "scripts/build_clore.py",
    "scripts/check_default_ua_access.py",
    "scripts/check_gpu_sources.py",
    "scripts/check_latest_scout_import.sh",
    "scripts/check_public_raw_data.py",
    "scripts/check_scout_snapshot_rows.py",
    "scripts/checked_dates.py",
    "scripts/ci_status.py",
    "scripts/civo_probe.py",
    "scripts/collect_lium.py",
    "scripts/compare_pages.py",
    "scripts/cost_pages.py",
    "scripts/coverage_page.py",
    "scripts/gpu_calculator.py",
    "scripts/gpu_display_notes.py",
    "scripts/gpu_index.py",
    "scripts/gpu_pages.py",
    "scripts/guard_site_raw_data.py",
    "scripts/import_scout_availability.py",
    "scripts/import_scout_wider.py",
    "scripts/install_page.py",
    "scripts/methodology_page.py",
    "scripts/privacy_page.py",
    "scripts/publish_snapshots.py",
    "scripts/read_public_sitemap.py",
    "scripts/refresh_gpu_prices.py",
    "scripts/refresh_stack_quotes.py",
    "scripts/relaunch_pages.py",
    "scripts/reports_page.py",
    "scripts/seo_batch1_pages.py",
    "scripts/seo_batch3_pages.py",
    "scripts/seo_batch4_pages.py",
    "scripts/site_stats.py",
    "scripts/spec_pages.py",
    "scripts/stale_feed_banner.py",
    "scripts/stale_js.py",
    "scripts/test_pypi_install.py",
    "scripts/true_cost.py",
    "scripts/validate_feed.py",
    "scripts/vendor_sample_reports.py",
    "LICENSE",
    "README.md",
    "docs/BACKUP.md",
    "docs/RELEASE-0.3.33.md",
    "docs/RELEASE-GATE-T41-21-24.md",
    "roadmap/LOG.md",
    "hosted/demand-storage-design.md",
    "scripts/append_private_availability_history.py",
    "scripts/backup_price_history.py",
    "scripts/check_publication_monitor.py",
    "scripts/click_report.py",
    "scripts/dispatch_deploy_after_push.sh",
    "scripts/pipeline_issue.sh",
    "scripts/push_scout_snapshot.sh",
    "scripts/quarantine_gate_failed_observations.py",
    "scripts/quarantine_gate_failed_snapshots.py",
    "scripts/rebase_push_main.sh",
    "scripts/rescue_eod_quarantined_snapshot.py",
    "scripts/restore_price_history.py",
    "scripts/restore_quarantined_snapshots.py",
    "scripts/stage_vendor_observations.py",
})


def is_internal(rel: str) -> bool:
    rel = _norm(rel).casefold()
    return (
        rel.endswith((".orig", ".patched", ".patch"))
        or rel in {p.casefold() for p in INTERNAL_FILES}
        or rel.startswith(tuple(p.casefold() for p in INTERNAL_DIRS))
        or (rel.startswith(tuple(p.casefold() for p in INTERNAL_ARTIFACT_ROOTS))
            and rel.endswith(tuple(p.casefold() for p in INTERNAL_ARTIFACT_SUFFIXES)))
    )


def internal_files(site):
    for root, dirs, fs in os.walk(site):
        # Do not follow directory symlinks; remove internal symlinks themselves.
        for name in list(dirs):
            full = os.path.join(root, name)
            rel = _norm(os.path.relpath(full, site))
            if os.path.islink(full) and (is_internal(rel) or is_internal(rel + "/")):
                yield rel
        for name in fs:
            rel = _norm(os.path.relpath(os.path.join(root, name), site))
            if is_internal(rel):
                yield rel


def main():
    check = "--check" in sys.argv
    site = [a for a in sys.argv[1:] if not a.startswith("-")][0] if len(sys.argv) > 1 else "_site"
    bad = []
    internal = sorted(internal_files(site))
    if not check and internal:
        source = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
        target = os.path.realpath(site)
        if target == source or os.path.commonpath([target, source]) == target:
            sys.exit("Refusing to filter the source repository; pass a separate site output directory.")
    for rel in internal:
        if check:
            bad.append(rel + " (internal file published)")
        else:
            os.remove(os.path.join(site, rel))
    if not check:
        for root, dirs, fs in sorted(os.walk(site, topdown=False), key=lambda x: x[0].count(os.sep), reverse=True):
            rel = _norm(os.path.relpath(root, site)).casefold() + "/"
            if any(rel.startswith(d.casefold()) for d in INTERNAL_DIRS):
                if os.path.isdir(root) and not os.path.islink(root) and not os.listdir(root):
                    os.rmdir(root)
    for rel in sorted(files(site)):
        p = os.path.join(site, rel)
        if not is_allowed(rel):
            if check: bad.append(rel + " (raw data published)")
            else: os.remove(p)
            continue
        if is_snapshot_pub(rel):
            kind = publish_snapshots.published_rel_kind(_norm(rel))
            if kind == "date" and not _dated_snapshot_schema_ok(p):
                if check: bad.append(rel + " (published snapshot missing schema lantern-works-gpu-snapshot/1)")
                else: os.remove(p)
                continue
            continue  # historical snapshots are published as stored
        o = json.load(open(p))
        if has_avail(o):
            if check: bad.append(rel + " (availability fields)")
            else: json.dump(strip(o), open(p, "w"), indent=1)
    if not check:
        for d in RAW_DIRS:
            for root, dirs, fs in sorted(os.walk(os.path.join(site, d)), reverse=True):
                if not os.listdir(root): os.rmdir(root)
    for rel in sorted(served_json(site)):  # any other served JSON must carry no stock claim / availability fields
        if is_snapshot_pub(rel):
            continue
        try: o = json.load(open(os.path.join(site, rel)))
        except Exception: continue
        if has_avail(o): bad.append(rel + " (served JSON with availability fields)")
    if bad:
        print("RAW_DATA_FAIL"); [print(" ", b) for b in bad]; sys.exit(1)
    print("RAW_DATA_OK", "checked" if check else "cleaned", site)
if __name__ == "__main__": main()
