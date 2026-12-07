#!/usr/bin/env python3
"""Copy newly collected price-history snapshots out of the worktree before a failed-gate reset/clean.

When a box data job's hard gate fails, ops/lw_job.sh used to run `git reset --hard` and
`git clean`, which deleted snapshots collected in that run (2026-12-06 Lium). A gitignored
public copy under data/snapshots/ can survive clean (no -x) but is later pruned by
scripts/publish_snapshots.py when the source file is gone.

This script copies new or modified files under data/gpu_pricing/snapshots/ to a directory
outside the git worktree (default: /workspace/lanternworks/quarantine/snapshots). It does
not publish, commit, or restore. A later review can copy a quarantined file back.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "lantern-gate-failed-snapshot-quarantine/1"
SNAPSHOT_REL = Path("data/gpu_pricing/snapshots")
DEFAULT_DEST = Path("/workspace/lanternworks/quarantine/snapshots")
ENV_DEST = "LW_SNAPSHOT_QUARANTINE"


def _parse_now(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def is_snapshot_name(name: str) -> bool:
    """Tracked collector output is YYYY-MM-DD.json (optionally .json.bak is ignored)."""
    if not name.endswith(".json"):
        return False
    stem = name[: -len(".json")]
    if len(stem) != 10 or stem[4] != "-" or stem[7] != "-":
        return False
    try:
        datetime.strptime(stem, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def new_snapshot_paths(root: Path, pre: str) -> list[Path]:
    """Snapshot files that are untracked or differ from the pre-run commit."""
    found: set[str] = set()
    diff = _git(root, "diff", "--name-only", "--diff-filter=ACMRT", pre, "--", str(SNAPSHOT_REL))
    for line in diff.splitlines():
        rel = line.strip()
        if rel:
            found.add(rel)
    # Untracked (and not ignored) files under the snapshot dir, including brand-new dates.
    others = _git(root, "ls-files", "--others", "--exclude-standard", "--", str(SNAPSHOT_REL))
    for line in others.splitlines():
        rel = line.strip()
        if rel:
            found.add(rel)
    paths: list[Path] = []
    for rel in sorted(found):
        name = Path(rel).name
        if Path(rel).parts[:3] != SNAPSHOT_REL.parts:
            continue
        if not is_snapshot_name(name):
            continue
        path = root / rel
        if path.is_file() and not path.is_symlink():
            paths.append(path)
    return paths


def quarantine(
    root: Path,
    dest_root: Path,
    *,
    pre: str,
    job: str,
    reason: str,
    log: str = "",
    now: datetime | None = None,
) -> Path | None:
    """Copy new snapshots to dest_root/<stamp>-<job>/ and write manifest.json.

    Returns the run directory, or None if there was nothing to quarantine.
    """
    now = now or datetime.now(timezone.utc)
    paths = new_snapshot_paths(root, pre)
    if not paths:
        print("QUARANTINED=")
        return None
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    safe_job = "".join(c if c.isalnum() or c in "-_" else "-" for c in (job or "unknown")) or "unknown"
    run_dir = dest_root / f"{stamp}-{safe_job}"
    snap_dest = run_dir / SNAPSHOT_REL
    snap_dest.mkdir(parents=True, exist_ok=False)
    files = []
    for path in paths:
        rel = path.relative_to(root).as_posix()
        target = run_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target, follow_symlinks=False)
        digest = sha256_file(target)
        if digest != sha256_file(path):
            raise RuntimeError(f"quarantine copy digest mismatch: {rel}")
        files.append({
            "source": rel,
            "sha256": digest,
            "bytes": target.stat().st_size,
            "quarantine_rel": rel,
        })
    try:
        pre_full = _git(root, "rev-parse", pre)
    except subprocess.CalledProcessError:
        pre_full = pre
    manifest = {
        "schema": SCHEMA,
        "quarantined_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "job": job,
        "gate_result": "failed",
        "reason": reason,
        "pre_commit": pre_full,
        "publish": False,
        "files": files,
        "log": log,
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"QUARANTINED={run_dir}")
    for item in files:
        print(f"  {item['source']} sha256={item['sha256']} bytes={item['bytes']}")
    return run_dir


def default_dest() -> Path:
    override = os.environ.get(ENV_DEST, "").strip()
    return Path(override) if override else DEFAULT_DEST


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=None, help="git worktree root (default: repo root)")
    ap.add_argument("--pre", required=True, help="pre-run commit (lw_job.sh PRE)")
    ap.add_argument("--job", default="unknown", help="box job name (lium-collect, gpu-refresh, ...)")
    ap.add_argument("--reason", default="", help="gate failure reason")
    ap.add_argument("--log", default="", help="path to the job log (recorded in the manifest only)")
    ap.add_argument("--dest", type=Path, default=None, help=f"quarantine root (default: ${ENV_DEST} or {DEFAULT_DEST})")
    ap.add_argument("--now", default=None, help="ISO UTC time for tests")
    a = ap.parse_args(argv)
    root = (a.root or Path(__file__).resolve().parents[1]).resolve()
    dest = (a.dest or default_dest()).resolve()
    try:
        quarantine(root, dest, pre=a.pre, job=a.job, reason=a.reason, log=a.log, now=_parse_now(a.now))
    except Exception as e:  # noqa: BLE001 — caller (fail handler) must still be able to reset
        print(f"WARN: snapshot quarantine failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
