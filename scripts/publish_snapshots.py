#!/usr/bin/env python3
"""Copy daily GPU price snapshots to the public /data/snapshots/ path.

Source of truth remains data/gpu_pricing/snapshots/*.json (Scout writes new days
there). This writes dest/data/snapshots/YYYY-MM-DD.json (byte-identical copies)
and dest/data/snapshots/index.json listing the dates on file. Do not commit the
copies; they are generated at site-build time so new days are picked up with no
manual path edits.

  python3 scripts/publish_snapshots.py            # write into the repo root
  python3 scripts/publish_snapshots.py /path      # write into a site dist dir
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "gpu_pricing" / "snapshots"
DEST_REL = Path("data") / "snapshots"
SNAPSHOT_SCHEMA = "lantern-works-gpu-snapshot/1"
BASE = "https://thelanternworks.com/data/snapshots"


def snapshot_date(name: str) -> str | None:
    """Return YYYY-MM-DD for a calendar-valid dated snapshot filename, else None."""
    if not name.endswith(".json"):
        return None
    stem = name[:-5]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", stem) is None:
        return None
    try:
        date.fromisoformat(stem)
    except ValueError:
        return None
    return stem


def published_rel_kind(rel: str) -> str | None:
    """'index' or 'date' for a public /data/snapshots/ path; None if not allowlisted.

    Uses fullmatch plus calendar validation so impossible dates and a trailing
    newline on the path are rejected.
    """
    rel = rel.replace("\\", "/")
    m = re.fullmatch(r"data/snapshots/(index|\d{4}-\d{2}-\d{2})\.json", rel)
    if not m:
        return None
    token = m.group(1)
    if token == "index":
        return "index"
    if snapshot_date(token + ".json") is None:
        return None
    return "date"


def is_source_snapshot(path: Path) -> bool:
    """True for a regular (non-symlink) file with a valid date name and the snapshot schema."""
    if path.is_symlink() or not path.is_file():
        return False
    if snapshot_date(path.name) is None:
        return False
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return False
    return isinstance(doc, dict) and doc.get("schema") == SNAPSHOT_SCHEMA


def list_dates(src: Path | None = None) -> list[str]:
    src = src or SRC
    dates = []
    for path in sorted(src.glob("*.json")):
        if is_source_snapshot(path):
            day = snapshot_date(path.name)
            if day:
                dates.append(day)
    return dates


def index_doc(dates: list[str]) -> dict:
    return {
        "schema": "lantern-works-gpu-snapshots-index/1",
        "description": "Dated daily snapshots of tracked GPU rental prices.",
        "license": "CC BY 4.0",
        "attribution": "Lantern Works",
        "base": BASE,
        "url_template": BASE + "/{date}.json",
        "count": len(dates),
        "dates": dates,
    }


def write_all(dest_root: Path | None = None, src: Path | None = None) -> list[str]:
    dest_root = Path(dest_root) if dest_root is not None else ROOT
    src = Path(src) if src is not None else SRC
    if not src.is_dir():
        raise FileNotFoundError(f"snapshot source missing: {src}")
    dates = list_dates(src)
    dest = dest_root / DEST_REL
    dest.mkdir(parents=True, exist_ok=True)
    wanted = {f"{d}.json" for d in dates} | {"index.json"}
    for day in dates:
        src_path = src / f"{day}.json"
        if not is_source_snapshot(src_path):
            continue
        shutil.copyfile(src_path, dest / f"{day}.json", follow_symlinks=False)
    (dest / "index.json").write_text(json.dumps(index_doc(dates), indent=2) + "\n", encoding="utf-8")
    for path in dest.glob("*.json"):
        if path.name not in wanted:
            path.unlink()
    print(f"published_snapshots={len(dates)}")
    return dates


def main() -> int:
    dest = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT
    write_all(dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
