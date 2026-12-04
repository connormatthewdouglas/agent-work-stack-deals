"""P87: one-time seed of last_known_in_stock / last_known_at in data/gpu_availability/latest.json from real prior
reads in this repo's git history of that file.

Why: P64 added last_known_* carrying (import_scout_availability.carry_scout_row) but it only carries forward from
the first snapshot that has the keys. A row whose last usable read predates that (RunPod Community A100 SXM / PCIe
were read in-stock on 2026-10-29/30) has no last-known value, although the read is in git history.

Rules: only rows with no last_known_* and no current firm reading are touched. The value and time are copied from the
newest historical row that is a firm observation (core.gpu_availability.is_firm_observation: in_stock true/false with a
check time, not a quota/region/check failure). Nothing is invented; rows with no such read stay without a value.
Once seeded, the normal import carries the values forward. Dry run unless --write.

Usage: python3 scripts/backfill_last_known_stock.py [--write]
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.gpu_availability import is_firm_observation  # noqa: E402

REL = "data/gpu_availability/latest.json"


def _key(r: dict):
    return (r.get("vendor"), r.get("gpu"), r.get("vram_gb"), r.get("tier"))


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True, stderr=subprocess.DEVNULL)


def history_firm_reads() -> dict:
    """key -> (in_stock, checked_at, commit) for the newest firm read seen in history."""
    best: dict = {}
    commits = [c for c in _git("log", "--reverse", "--format=%h", "--", REL).split() if c]
    for c in commits:
        try:
            rows = json.loads(_git("show", f"{c}:{REL}")).get("rows") or []
        except (subprocess.CalledProcessError, ValueError):
            continue
        for r in rows:
            ts = r.get("availability_checked_at") or r.get("checked_at")
            if not is_firm_observation({**r, "checked_at": ts}):
                continue
            k = _key(r)
            if k not in best or ts >= best[k][1]:
                best[k] = (r["in_stock"], ts, c)
    return best


def seed(doc: dict, best: dict) -> list[dict]:
    changes = []
    for r in doc.get("rows") or []:
        ts = r.get("availability_checked_at") or r.get("checked_at")
        if isinstance(r.get("last_known_in_stock"), bool) and r.get("last_known_at"):
            continue
        if is_firm_observation({**r, "checked_at": ts}):
            continue
        hit = best.get(_key(r))
        if not hit:
            continue
        r["last_known_in_stock"], r["last_known_at"] = hit[0], hit[1]
        changes.append({"row": _key(r), "last_known_in_stock": hit[0], "last_known_at": hit[1], "commit": hit[2]})
    return changes


def main() -> int:
    path = ROOT / REL
    doc = json.loads(path.read_text(encoding="utf-8"))
    changes = seed(doc, history_firm_reads())
    for c in changes:
        print(c)
    print(f"{len(changes)} rows seeded", "(written)" if "--write" in sys.argv else "(dry run)")
    if changes and "--write" in sys.argv:
        path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
