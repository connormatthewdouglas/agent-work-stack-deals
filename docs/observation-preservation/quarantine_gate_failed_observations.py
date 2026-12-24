#!/usr/bin/env python3
"""Preserve observations from a failed box data run before lw_job.sh resets the worktree.

Recovery step 1 of the Dec 24 QA handoff: "Capture validated new observations, original
evidence and failure reasons outside the working tree that gets reset."

scripts/quarantine_gate_failed_snapshots.py (PR #408) keeps only the daily snapshot files
under data/gpu_pricing/snapshots/. The per-vendor source files (data/gpu_pricing/*.json) and
the availability files (data/gpu_availability/*.json) written by the failed run are still
discarded by `git reset --hard` + `git clean -fdq`. This script runs right before that reset
and copies, to a directory outside the worktree:

  * last_published_feed.json  - api/v1/gpu-prices.json as committed at the pre-run commit
                                (read-only, mode 0444)
  * every new or modified data/gpu_pricing/*.json, data/gpu_availability/*.json and
    data/gpu_pricing/snapshots/*.json, byte for byte, with relative paths preserved
  * manifest.json (publish: false) with job, time, pre_commit, stage, reason, job log, and per
    file sha256, git status vs the pre-run commit and the original observation timestamps
    (file checked_at and the newest/oldest record checked_at / verified_at, copied verbatim)

It never writes into the worktree, never publishes, never touches ops/logs/*.last_ok.
The snapshot quarantine keeps running unchanged; this adds the missing per-vendor copies.
Default destination: /workspace/lanternworks/quarantine/observations (override with
LW_OBSERVATION_QUARANTINE or --dest).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "lantern-gate-failed-observation-quarantine/1"
PRICING_REL = Path("data/gpu_pricing")
AVAIL_REL = Path("data/gpu_availability")
SNAPSHOT_REL = Path("data/gpu_pricing/snapshots")
FEED_REL = Path("api/v1/gpu-prices.json")
DEFAULT_DEST = Path("/workspace/lanternworks/quarantine/observations")
ENV_DEST = "LW_OBSERVATION_QUARANTINE"


def parse_now(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git(root: Path, *args: str, binary: bool = False):
    out = subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.DEVNULL)
    return out if binary else out.decode("utf-8", "replace").strip()


def _under_watched(rel: str) -> bool:
    parts = Path(rel).parts
    if not rel.endswith(".json"):
        return False
    if len(parts) == 3 and Path(*parts[:2]) in (PRICING_REL, AVAIL_REL):
        return True
    return len(parts) == 4 and Path(*parts[:3]) == SNAPSHOT_REL


def changed_paths(root: Path, pre: str) -> list[tuple[str, str]]:
    """[(rel, status)] for new/modified/deleted watched files vs the pre-run commit."""
    status: dict[str, str] = {}
    diff = git(root, "diff", "--name-status", "--no-renames", pre, "--", str(PRICING_REL), str(AVAIL_REL))
    for line in diff.splitlines():
        if "\t" not in line:
            continue
        st, rel = line.split("\t", 1)
        status[rel.strip()] = {"A": "added", "M": "modified", "D": "deleted"}.get(st[:1], st)
    others = git(root, "ls-files", "--others", "--exclude-standard", "--", str(PRICING_REL), str(AVAIL_REL))
    for line in others.splitlines():
        if line.strip():
            status[line.strip()] = "untracked"
    return sorted((rel, st) for rel, st in status.items() if _under_watched(rel))


def observation_meta(data: bytes) -> dict:
    """Original observation timestamps, copied verbatim from the file (never rewritten)."""
    try:
        doc = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {"parseable": False}
    if not isinstance(doc, dict):
        return {"parseable": False}
    meta: dict = {"parseable": True}
    for k in ("vendor", "checked_at", "date", "collected_at", "generated_at"):
        if k in doc and not isinstance(doc[k], (dict, list)):
            meta[k] = doc[k]
    recs = doc.get("records")
    if not isinstance(recs, list):
        recs = doc.get("rows") if isinstance(doc.get("rows"), list) else None
    if isinstance(recs, list):
        meta["records"] = len(recs)
        for key in ("checked_at", "verified_at"):
            vals = sorted(str(r[key]) for r in recs if isinstance(r, dict) and isinstance(r.get(key), str) and r.get(key))
            if vals:
                meta[f"records_{key}_min"] = vals[0]
                meta[f"records_{key}_max"] = vals[-1]
    return meta


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "-" for c in (name or "unknown")) or "unknown"


def preserve(root: Path, dest_root: Path, *, pre: str, job: str, reason: str, stage: str = "",
             log: str = "", now: datetime | None = None) -> Path:
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    run_dir, n = dest_root / f"{stamp}-{_safe(job)}", 1
    while run_dir.exists():
        n += 1
        run_dir = dest_root / f"{stamp}-{_safe(job)}-{n}"
    run_dir.mkdir(parents=True)
    try:
        pre_full = git(root, "rev-parse", pre)
    except subprocess.CalledProcessError:
        pre_full = pre

    feed_info: dict | None = None
    try:
        feed = git(root, "show", f"{pre}:{FEED_REL.as_posix()}", binary=True)
        target = run_dir / "last_published_feed.json"
        target.write_bytes(feed)
        os.chmod(target, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        feed_info = {"source": f"{pre_full}:{FEED_REL.as_posix()}", "sha256": sha256_bytes(feed),
                     "bytes": len(feed), "mode": "0444", "quarantine_rel": "last_published_feed.json"}
        try:
            feed_info["feed_updated_at"] = json.loads(feed.decode("utf-8")).get("feed_updated_at")
        except (ValueError, UnicodeDecodeError, AttributeError):
            pass
    except subprocess.CalledProcessError:
        feed_info = None

    files, deleted = [], []
    for rel, st in changed_paths(root, pre):
        src = root / rel
        if st == "deleted" or not src.exists():
            deleted.append({"source": rel, "status": "deleted"})
            continue
        if not src.is_file() or src.is_symlink():
            continue
        data = src.read_bytes()
        target = run_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if sha256_bytes(target.read_bytes()) != sha256_bytes(data):
            raise RuntimeError(f"preservation copy digest mismatch: {rel}")
        files.append({"source": rel, "status": st, "sha256": sha256_bytes(data), "bytes": len(data),
                      "quarantine_rel": rel, "observation": observation_meta(data)})

    manifest = {
        "schema": SCHEMA,
        "preserved_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "job": job,
        "stage": stage,
        "gate_result": "failed",
        "reason": reason,
        "pre_commit": pre_full,
        "publish": False,
        "last_published_feed": feed_info,
        "files": files,
        "deleted_in_failed_run": deleted,
        "log": log,
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"OBSERVATIONS_PRESERVED={run_dir}")
    for item in files:
        print(f"  {item['source']} ({item['status']}) sha256={item['sha256']} bytes={item['bytes']}")
    return run_dir


def default_dest() -> Path:
    override = os.environ.get(ENV_DEST, "").strip()
    return Path(override) if override else DEFAULT_DEST


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=None, help="git worktree root (default: repo root)")
    ap.add_argument("--pre", required=True, help="pre-run commit (lw_job.sh PRE)")
    ap.add_argument("--job", default="unknown")
    ap.add_argument("--reason", default="", help="failure reason (lw_job.sh fail reason)")
    ap.add_argument("--stage", default="", help="lw_job.sh STAGE at failure (data/deploy/post)")
    ap.add_argument("--log", default="", help="job log path (recorded only)")
    ap.add_argument("--dest", type=Path, default=None, help=f"default: ${ENV_DEST} or {DEFAULT_DEST}")
    ap.add_argument("--now", default=None, help="ISO UTC time for tests")
    a = ap.parse_args(argv)
    root = (a.root or Path(__file__).resolve().parents[1]).resolve()
    dest = (a.dest or default_dest()).resolve()
    try:
        if dest == root or root in dest.parents:
            raise RuntimeError(f"destination {dest} is inside the worktree {root}")
        preserve(root, dest, pre=a.pre, job=a.job, reason=a.reason, stage=a.stage, log=a.log, now=parse_now(a.now))
    except Exception as e:  # noqa: BLE001 - the fail handler must still be able to reset
        print(f"WARN: observation preservation failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
