#!/usr/bin/env python3
"""Per-vendor quarantine and whole-feed integrity helpers.

A vendor-health failure restores that vendor's last-good pricing file from PRE,
sets vendor-level stale (held_stale via build_rates) without restamping
checked_at/verified_at/quotes/evidence, restores that vendor's availability
rows in latest.json, and leaves every other vendor untouched.

Whole-feed integrity failures (unparseable gpu-prices.json, missing required
keys, rates collapse) are hard-gate and must abort the job.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

PRICING_DIR = Path("data/gpu_pricing")
AVAIL_PATH = Path("data/gpu_availability/latest.json")
FEED_PATH = Path("api/v1/gpu-prices.json")
REQUIRED_FEED_KEYS = ("schema", "rates", "held_stale", "feed_updated_at")
DEFAULT_MIN_RATIO = 0.5
DEFAULT_MIN_RATES = 25
REASON_PREFIX = "vendor-health check failed:"
REASON_SUFFIX = "last-good retained, not re-stamped"
# Stable reason: do not include a test nodeid (that churns between runs and defeats "No data changes").
# Test ids belong in the vendor-health ALERT/report, not in stale.reason.
STABLE_REASON = "vendor-health check failed; last-good retained, not re-stamped"


def iter_vendor_files(root: Path) -> list[Path]:
    d = root / PRICING_DIR
    if not d.is_dir():
        return []
    return sorted(p for p in d.glob("*.json") if p.is_file())


def find_vendor_file(root: Path, vendor: str) -> Path | None:
    for p in iter_vendor_files(root):
        try:
            if json.loads(p.read_text(encoding="utf-8")).get("vendor") == vendor:
                return p
        except (OSError, json.JSONDecodeError):
            continue
    return None


def _is_commit(pre: str | Path | None) -> bool:
    if pre is None:
        return False
    s = str(pre)
    if Path(s).is_dir():
        return False
    return bool(s) and not s.startswith("/")


def git_show(repo: Path, commit: str, relpath: str) -> bytes | None:
    p = subprocess.run(
        ["git", "-C", str(repo), "show", f"{commit}:{relpath}"],
        capture_output=True,
    )
    if p.returncode != 0 or not p.stdout:
        return None
    return p.stdout


def git_pricing_relpaths(repo: Path, commit: str) -> list[str]:
    p = subprocess.run(
        ["git", "-C", str(repo), "ls-tree", "-r", "--name-only", commit, "--", "data/gpu_pricing"],
        capture_output=True, text=True,
    )
    if p.returncode != 0:
        return []
    return [ln.strip() for ln in p.stdout.splitlines() if ln.strip().endswith(".json") and "/snapshots/" not in ln]


def load_pre_vendor_bytes(root: Path, vendor: str, pre: str | Path | None) -> tuple[bytes | None, str | None]:
    """Return (bytes, suggested relative path) for vendor's last-good file."""
    if pre is None:
        return None, None
    if Path(str(pre)).is_dir():
        p = find_vendor_file(Path(pre), vendor)
        if p is None:
            return None, None
        return p.read_bytes(), str(p.relative_to(Path(pre))) if _is_relative(p, Path(pre)) else f"{PRICING_DIR}/{p.name}"
    # git commit
    for rel in git_pricing_relpaths(root, str(pre)):
        blob = git_show(root, str(pre), rel)
        if not blob:
            continue
        try:
            if json.loads(blob.decode("utf-8")).get("vendor") == vendor:
                return blob, rel
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
    return None, None


def _is_relative(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def load_pre_json(root: Path, relpath: str, pre: str | Path | None) -> dict | None:
    raw = load_pre_bytes(root, relpath, pre)
    if raw is None:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def load_pre_bytes(root: Path, relpath: str, pre: str | Path | None) -> bytes | None:
    if pre is None:
        return None
    if Path(str(pre)).is_dir():
        p = Path(pre) / relpath
        return p.read_bytes() if p.is_file() else None
    return git_show(root, str(pre), relpath)


def quarantine_reason(detail: str | None = None) -> str:
    """Stable vendor-level stale.reason. `detail` is ignored (kept for call-site compat)."""
    return STABLE_REASON


def _dump(doc: dict) -> str:
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def restore_availability_vendor(root: Path, vendor: str, pre: str | Path | None) -> dict:
    """Replace this vendor's rows in latest.json with last-good rows. No fresh stamps."""
    cur_path = root / AVAIL_PATH
    if not cur_path.is_file():
        return {"changed": False, "reason": "no current latest.json"}
    cur = json.loads(cur_path.read_text(encoding="utf-8"))
    rows = list(cur.get("rows") or [])
    pre_doc = load_pre_json(root, str(AVAIL_PATH), pre)
    pre_rows = list((pre_doc or {}).get("rows") or []) if pre_doc else []
    kept = [r for r in rows if r.get("vendor") != vendor]
    restored = [r for r in pre_rows if r.get("vendor") == vendor]
    new_rows = kept + restored
    if new_rows == rows:
        return {"changed": False, "restored": len(restored), "dropped": 0}
    dropped = len(rows) - len(kept)
    cur["rows"] = new_rows
    cur["imported_rows"] = len(new_rows)
    # collected_at / generation_id stay as the import's; restored rows keep their own stamps.
    cur_path.write_text(_dump(cur), encoding="utf-8")
    return {"changed": True, "restored": len(restored), "dropped": dropped}


def quarantine_vendor(root: Path, vendor: str, reason: str, pre: str | Path | None) -> dict:
    """Restore last-good vendor file, flag vendor-level stale, restore availability rows.

    If there is no last-good file, the new scrape is removed (not published).
    Timestamps, quotes, and evidence on last-good records are not rewritten.
    """
    root = Path(root)
    detail = quarantine_reason(reason)
    pre_bytes, pre_rel = load_pre_vendor_bytes(root, vendor, pre)
    cur = find_vendor_file(root, vendor)
    avail = restore_availability_vendor(root, vendor, pre)
    if pre_bytes is None:
        removed = None
        if cur is not None and cur.exists():
            removed = str(cur.relative_to(root)) if _is_relative(cur, root) else str(cur)
            cur.unlink()
        return {
            "vendor": vendor,
            "action": "dropped_new_vendor",
            "reason": detail,
            "removed": removed,
            "availability": avail,
        }
    doc = json.loads(pre_bytes.decode("utf-8"))
    # Only add/replace the vendor-level stale flag. Do not touch records or stamps.
    doc["stale"] = {"reason": detail, "auto": False}
    dest = root / (pre_rel or (str(cur.relative_to(root)) if cur and _is_relative(cur, root) else f"{PRICING_DIR}/{vendor.lower().replace(' ', '-')}.json"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    text = _dump(doc)
    if dest.is_file() and dest.read_text(encoding="utf-8") == text:
        # Already last-good + stable reason: do not churn the file.
        pass
    else:
        dest.write_text(text, encoding="utf-8")
    stamps = {
        "checked_at": doc.get("checked_at"),
        "record_verified_at": [r.get("verified_at") for r in (doc.get("records") or [])],
        "record_checked_at": [r.get("checked_at") for r in (doc.get("records") or [])],
    }
    return {
        "vendor": vendor,
        "action": "last_good_held",
        "reason": detail,
        "path": str(dest.relative_to(root)) if _is_relative(dest, root) else str(dest),
        "stamps": stamps,
        "availability": avail,
    }


def load_feed(path: Path) -> tuple[dict | None, str | None]:
    if not path.is_file():
        return None, f"missing feed file: {path}"
    try:
        text = path.read_text(encoding="utf-8")
        doc = json.loads(text)
    except (OSError, UnicodeDecodeError) as e:
        return None, f"unreadable feed: {e}"
    except json.JSONDecodeError as e:
        return None, f"invalid JSON in {path}: {e}"
    if not isinstance(doc, dict):
        return None, f"feed is not an object: {path}"
    return doc, None


def check_feed_integrity(
    root: Path,
    pre: str | Path | None,
    min_ratio: float = DEFAULT_MIN_RATIO,
    min_rates: int = DEFAULT_MIN_RATES,
    feed_rel: str = str(FEED_PATH),
) -> list[str]:
    """Return a list of hard-gate problems (empty means pass)."""
    root = Path(root)
    cur, err = load_feed(root / feed_rel)
    problems = []
    if err:
        return [err]
    for k in REQUIRED_FEED_KEYS:
        if k not in cur:
            problems.append(f"feed missing required key {k!r}")
    if "rates" in cur and not isinstance(cur.get("rates"), list):
        problems.append("feed.rates is not a list")
    if "held_stale" in cur and not isinstance(cur.get("held_stale"), list):
        problems.append("feed.held_stale is not a list")
    n = len(cur.get("rates") or []) if isinstance(cur.get("rates"), list) else 0
    pre_doc = load_pre_json(root, feed_rel, pre)
    pre_n = None
    if pre_doc is not None and isinstance(pre_doc.get("rates"), list):
        pre_n = len(pre_doc["rates"])
        floor = max(int(min_rates), int(pre_n * min_ratio))
        if n < floor:
            problems.append(
                f"row-count collapse: rates {n} < floor {floor} "
                f"(pre={pre_n}, min_ratio={min_ratio}, min_rates={min_rates})"
            )
    else:
        # No PRE feed to compare; still refuse a vanishing feed.
        if n < int(min_rates):
            problems.append(f"row-count collapse: rates {n} < min_rates {min_rates} (no PRE baseline)")
    return problems


def resync_derived_stores(root: Path, day: str | None = None) -> dict:
    """Rewrite today's snapshot from current (post-quarantine) vendor files, then history.json.

    Official generate rebuilds history/changes from snapshots; this must run after quarantine
    and before regenerate so a bad scrape never remains in public history.
    """
    from datetime import datetime, timezone
    from core import gpu_history

    root = Path(root)
    files = iter_vendor_files(root)
    docs = [json.loads(p.read_text(encoding="utf-8")) for p in files]
    day = day or datetime.now(timezone.utc).date().isoformat()
    snap_dir = root / "data" / "gpu_pricing" / "snapshots"
    snap_path = gpu_history.write_snapshot(docs, day, directory=snap_dir)
    hist = gpu_history.build_history(gpu_history.load_snapshots(directory=snap_dir))
    hist_path = root / "api" / "v1" / "gpu-prices" / "history.json"
    hist_path.parent.mkdir(parents=True, exist_ok=True)
    from core.history_build import apply_build_stamp
    apply_build_stamp(hist, hist_path)  # P101
    hist_path.write_text(json.dumps(hist, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"day": day, "snapshot": str(snap_path), "history": str(hist_path), "docs": len(docs)}


def apply_failures(
    root: Path,
    failures: list[dict],
    pre: str | Path | None,
) -> dict:
    """failures: [{nodeid, vendors}] from job_test_classes.classify.

    Attributed vendors are quarantined once. Unattributed failures are alert-only.
    """
    quarantined = []
    unattributed = []
    seen = set()
    for f in failures:
        vendors = list(f.get("vendors") or [])
        nodeid = f.get("nodeid") or ""
        if not vendors:
            unattributed.append({"nodeid": nodeid, "outcome": "alert_only"})
            continue
        for v in vendors:
            if v in seen:
                continue
            seen.add(v)
            q = quarantine_vendor(root, v, nodeid, pre)
            q["nodeid"] = nodeid
            quarantined.append(q)
    derived = None
    if quarantined:
        derived = resync_derived_stores(root)
    return {"quarantined": quarantined, "unattributed_failures": unattributed, "derived": derived}
