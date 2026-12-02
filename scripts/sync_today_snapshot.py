"""Re-write today's (UTC) price snapshot from the current pricing records, exactly as the daily refresh does, so
/api/v1/gpu-price-changes.json never disagrees with gpu-prices.json after an out-of-band price import (T73/T87:
release gate T41-15). Reads records only; never edits a vendor quote.

--root points at a repo tree (default: this script's repo). Used after vendor-health quarantine so today's
snapshot is rebuilt from restored last-good files before generate rewrites history/changes.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import gpu_history  # noqa: E402


def sync_today_snapshot(root: Path, day: str | None = None) -> tuple[str, int]:
    root = Path(root)
    files = sorted((root / "data" / "gpu_pricing").glob("*.json"))
    docs = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    day = day or datetime.now(timezone.utc).date().isoformat()
    gpu_history.write_snapshot(docs, day, directory=root / "data" / "gpu_pricing" / "snapshots")
    return day, len(docs)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=str(ROOT), help="Repo root whose data/gpu_pricing to snapshot")
    ap.add_argument("--day", default=None, help="UTC date YYYY-MM-DD (default: today)")
    args = ap.parse_args(argv)
    day, n = sync_today_snapshot(Path(args.root), args.day)
    print(f"snapshot {day} synced from {n} pricing files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
