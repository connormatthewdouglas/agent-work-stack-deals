"""Append-only private availability + region history store (P128).

Captures observed GPU availability, per-region stock detail, and derived
stockout/recovery transitions strictly OUTSIDE any git repository so datasets
#2 (observed availability), #3 (regional capacity patterns), and #5 (stockout
frequency) accumulate cleanly without leaking into the public GitHub repo.

Data honesty rules:
- Never invent or restamp 'verified_at', 'checked_at', 'collected_at',
  'availability_checked_at', 'check_attempted_at', or 'availability_expires_at'.
- Unknown stays unknown ('unknown' / None never fabricates a stockout or recovery).
- Idempotent deduplication on (record_key, check_attempted_at, check_request_id).
- Hard repo-leak guardrail: refuses any --store-dir or --backup-dir that
  resolves inside /workspace/lanternworks/repo or any directory with a .git
  ancestor.

Post-import hook command (for Relay/Mart after import_scout_availability.py):
    python3 /workspace/lanternworks/repo/scripts/append_private_availability_history.py \
      --input /workspace/lanternworks/repo/data/gpu_availability/latest.json \
      --store-dir /workspace/lanternworks/private-history/availability \
      --backup-dir /cursor/stores/store-27ac4174-8cf6-4e5d-8062-c71db0183bdd/private-history/availability
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

OBSERVATION_SCHEMA = "lantern-works-private-availability-observation/1"
STOCKOUT_EVENT_SCHEMA = "lantern-works-private-stockout-event/1"
STATE_SCHEMA = "lantern-works-private-availability-state/1"
MANIFEST_SCHEMA = "lantern-works-private-availability-manifest/1"

DEFAULT_INPUT = Path("/workspace/lanternworks/repo/data/gpu_availability/latest.json")
DEFAULT_STORE_DIR = Path("/workspace/lanternworks/private-history/availability")
FORBIDDEN_REPO_ROOT = Path("/workspace/lanternworks/repo")

IN_STOCK_STATES = frozenset({"in_stock"})
OUT_OF_STOCK_STATES = frozenset({"out_of_stock", "unavailable"})


class RepoLeakError(ValueError):
    """Raised when a private history target resolves inside a git repository."""


def assert_outside_git_repo(path: Path, *, label: str = "path") -> Path:
    """Resolve path and refuse if it is inside the public repo or any git repo."""
    resolved = path.expanduser().resolve()
    forbidden = FORBIDDEN_REPO_ROOT.resolve()
    if resolved == forbidden or forbidden in resolved.parents:
        raise RepoLeakError(
            f"Refusing {label} inside public repo ({forbidden}): {resolved}"
        )
    for candidate in (resolved, *resolved.parents):
        if (candidate / ".git").exists():
            raise RepoLeakError(
                f"Refusing {label} inside git repository ({candidate}): {resolved}"
            )
    return resolved


def parse_utc_iso(value: Any) -> dt.datetime | None:
    """Parse an ISO-8601 UTC timestamp string without inventing defaults."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def build_record_key(row: dict[str, Any]) -> str:
    """Build a deterministic canonical key for an availability row."""
    vendor = str(row.get("vendor") or row.get("advertiser") or "").strip()
    gpu = str(row.get("gpu") or "").strip()
    sku = row.get("sku")
    rate_id = row.get("rate_id")
    sku_part = ""
    if sku is not None and str(sku).strip():
        sku_part = str(sku).strip()
    elif rate_id is not None and str(rate_id).strip():
        sku_part = str(rate_id).strip()
    vram_gb = "" if row.get("vram_gb") is None else str(row.get("vram_gb")).strip()
    tier = "" if row.get("tier") is None else str(row.get("tier")).strip()
    region = "" if row.get("region") is None else str(row.get("region")).strip()
    return f"{vendor}|{gpu}|{sku_part}|{vram_gb}|{tier}|{region}"


def build_dedup_key(
    record_key: str,
    row: dict[str, Any],
    snapshot: dict[str, Any],
) -> list[str | None]:
    """Return canonical dedup tuple [record_key, check_attempted_at, check_request_id].

    When both check_attempted_at and check_request_id are absent on a row,
    falls back to availability_checked_at / snapshot.generation_id as a
    4th/5th element solely for idempotent deduplication without altering row fields.
    """
    check_attempted_at = row.get("check_attempted_at")
    check_request_id = row.get("check_request_id")
    if check_attempted_at is not None or check_request_id is not None:
        return [record_key, check_attempted_at, check_request_id]
    return [
        record_key,
        None,
        None,
        row.get("availability_checked_at"),
        snapshot.get("generation_id"),
    ]


def partition_date_for_row(row: dict[str, Any], snapshot: dict[str, Any]) -> str:
    """Choose the UTC YYYY-MM-DD partition strictly from observed timestamps."""
    for candidate in (
        row.get("check_attempted_at"),
        row.get("availability_checked_at"),
        row.get("probe_attempted_at"),
        row.get("collected_at"),
        snapshot.get("collected_at"),
    ):
        parsed = parse_utc_iso(candidate)
        if parsed is not None:
            return parsed.strftime("%Y-%m-%d")
    return "unknown-date"


def canonical_observation(row: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    """Extract canonical observation fields without restamping or inventing values."""
    record_key = build_record_key(row)
    dedup_key = build_dedup_key(record_key, row, snapshot)
    source_url = row.get("availability_source") or row.get("source_url")
    return {
        "schema": OBSERVATION_SCHEMA,
        "record_key": record_key,
        "dedup_key": dedup_key,
        "vendor": row.get("vendor") or row.get("advertiser"),
        "gpu": row.get("gpu"),
        "vram_gb": row.get("vram_gb"),
        "tier": row.get("tier"),
        "sku": row.get("sku"),
        "rate_id": row.get("rate_id"),
        "region": row.get("region"),
        "available_regions": row.get("available_regions"),
        "available_regions_normalized": row.get("available_regions_normalized"),
        "available_regions_detail": row.get("available_regions_detail"),
        "available_regions_label": row.get("available_regions_label"),
        "in_stock": row.get("in_stock"),
        "offer_count": row.get("offer_count"),
        "unrented_servers": row.get("unrented_servers"),
        "stock_level": row.get("stock_level"),
        "availability_status": row.get("availability_status"),
        "availability_reason": row.get("availability_reason"),
        "availability_reason_detail": row.get("availability_reason_detail"),
        "availability_checked_at": row.get("availability_checked_at"),
        "availability_expires_at": row.get("availability_expires_at"),
        "check_attempted_at": row.get("check_attempted_at"),
        "check_attempt_outcome": row.get("check_attempt_outcome"),
        "check_request_id": row.get("check_request_id"),
        "collected_at": row.get("collected_at"),
        "probe_attempted_at": row.get("probe_attempted_at"),
        "probe_error": row.get("probe_error"),
        "last_known_in_stock": row.get("last_known_in_stock"),
        "last_known_at": row.get("last_known_at"),
        "first_read_at": row.get("first_read_at"),
        "second_read_at": row.get("second_read_at"),
        "second_read_gap_s": row.get("second_read_gap_s"),
        "source": source_url,
        "source_provenance": {
            "availability_source_type": row.get("availability_source_type"),
            "availability_note": row.get("availability_note"),
            "snapshot_schema": snapshot.get("schema"),
            "snapshot_source": snapshot.get("source"),
            "snapshot_generation_id": snapshot.get("generation_id"),
            "snapshot_collected_at": snapshot.get("collected_at"),
        },
    }


def _dedup_token(dedup_key: list[Any]) -> str:
    return json.dumps(dedup_key, separators=(",", ":"), ensure_ascii=False)


def _load_existing_dedup_tokens(jsonl_path: Path) -> set[str]:
    tokens: set[str] = set()
    if not jsonl_path.is_file():
        return tokens
    with jsonl_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            dk = obj.get("dedup_key")
            if isinstance(dk, list):
                tokens.add(_dedup_token(dk))
    return tokens


def _atomic_write_bytes(target: Path, payload: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _atomic_write_json(target: Path, data: dict[str, Any]) -> None:
    payload = (json.dumps(data, indent=2, sort_keys=False, ensure_ascii=False) + "\n").encode("utf-8")
    _atomic_write_bytes(target, payload)


def _append_jsonl_lines(target: Path, records: list[dict[str, Any]]) -> None:
    if not records:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, separators=(",", ":"), ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _load_state(state_path: Path) -> dict[str, Any]:
    if state_path.is_file():
        loaded = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict) and isinstance(loaded.get("by_key"), dict):
            return loaded
    return {"schema": STATE_SCHEMA, "by_key": {}}


def _maybe_build_stockout_event(
    prev: dict[str, Any] | None,
    obs: dict[str, Any],
) -> tuple[dict[str, Any] | None, bool]:
    """Return (event_or_none, should_advance_state) for a new observation.

    Transitions are emitted strictly between in_stock and
    out_of_stock/unavailable. unknown/None never triggers a fabricated
    stockout or recovery. Out-of-order replays (older timestamp than
    current state) do not overwrite state or emit backwards transitions.
    """
    new_status = obs.get("availability_status")
    new_ts = parse_utc_iso(obs.get("check_attempted_at"))

    if prev is None:
        return None, True

    prev_ts = parse_utc_iso(prev.get("last_check_attempted_at"))
    if prev_ts is not None and new_ts is not None and new_ts < prev_ts:
        return None, False

    prev_status = prev.get("last_status")
    event_type: str | None = None
    if prev_status in IN_STOCK_STATES and new_status in OUT_OF_STOCK_STATES:
        event_type = "stockout"
    elif prev_status in OUT_OF_STOCK_STATES and new_status in IN_STOCK_STATES:
        event_type = "recovery"

    if event_type is None:
        return None, True

    duration_seconds: float | None = None
    if prev_ts is not None and new_ts is not None and new_ts >= prev_ts:
        duration_seconds = round((new_ts - prev_ts).total_seconds(), 3)

    event = {
        "schema": STOCKOUT_EVENT_SCHEMA,
        "event_type": event_type,
        "record_key": obs["record_key"],
        "vendor": obs["vendor"],
        "gpu": obs["gpu"],
        "vram_gb": obs["vram_gb"],
        "tier": obs["tier"],
        "sku": obs["sku"],
        "rate_id": obs["rate_id"],
        "prev_status": prev_status,
        "new_status": new_status,
        "prev_check_attempted_at": prev.get("last_check_attempted_at"),
        "check_attempted_at": obs.get("check_attempted_at"),
        "prev_check_request_id": prev.get("last_check_request_id"),
        "check_request_id": obs.get("check_request_id"),
        "region": obs.get("region"),
        "available_regions": obs.get("available_regions"),
        "duration_seconds": duration_seconds,
        "availability_reason": obs.get("availability_reason"),
        "source": obs.get("source"),
    }
    return event, True


def _count_jsonl_dir(directory: Path) -> tuple[int, list[str]]:
    if not directory.is_dir():
        return 0, []
    total = 0
    dates: list[str] = []
    for path in sorted(directory.glob("*.jsonl")):
        dates.append(path.stem)
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    total += 1
    return total, dates


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sync_backup(store_dir: Path, backup_dir: Path) -> int:
    """Atomically mirror store JSONL, state, and manifest files into backup_dir."""
    resolved_store = assert_outside_git_repo(store_dir, label="store_dir")
    resolved_backup = assert_outside_git_repo(backup_dir, label="backup_dir")
    if resolved_store == resolved_backup:
        raise ValueError("backup_dir must be distinct from store_dir")

    rel_paths: list[Path] = []
    for sub in ("observations", "stockout_events"):
        sub_dir = resolved_store / sub
        if sub_dir.is_dir():
            for p in sorted(sub_dir.glob("*.jsonl")):
                rel_paths.append(p.relative_to(resolved_store))
    for single in (Path("state") / "latest_by_key.json", Path("manifest.json")):
        if (resolved_store / single).is_file():
            rel_paths.append(single)

    synced = 0
    for rel in rel_paths:
        src = resolved_store / rel
        dst = resolved_backup / rel
        if dst.is_file() and dst.stat().st_size == src.stat().st_size:
            if _file_sha256(src) == _file_sha256(dst):
                continue
        _atomic_write_bytes(dst, src.read_bytes())
        synced += 1
    return synced


def append_snapshot(
    input_path: Path,
    store_dir: Path,
    backup_dir: Path | None = None,
) -> dict[str, Any]:
    """Ingest a read-only availability snapshot into the private append-only store."""
    resolved_store = assert_outside_git_repo(store_dir, label="store_dir")
    resolved_backup: Path | None = None
    if backup_dir is not None:
        resolved_backup = assert_outside_git_repo(backup_dir, label="backup_dir")
        if resolved_backup == resolved_store:
            raise ValueError("backup_dir must be distinct from store_dir")

    snapshot = json.loads(input_path.read_text(encoding="utf-8"))
    rows = snapshot.get("rows")
    if not isinstance(rows, list):
        raise ValueError(f"Expected 'rows' list in {input_path}")

    obs_dir = resolved_store / "observations"
    events_dir = resolved_store / "stockout_events"
    state_path = resolved_store / "state" / "latest_by_key.json"
    manifest_path = resolved_store / "manifest.json"

    obs_dir.mkdir(parents=True, exist_ok=True)
    events_dir.mkdir(parents=True, exist_ok=True)
    state_path.parent.mkdir(parents=True, exist_ok=True)

    state = _load_state(state_path)
    by_key: dict[str, dict[str, Any]] = state["by_key"]

    dedup_cache: dict[str, set[str]] = {}
    new_obs_by_date: dict[str, list[dict[str, Any]]] = {}
    new_events_by_date: dict[str, list[dict[str, Any]]] = {}

    added_obs = 0
    skipped_dup = 0
    added_events = 0

    for row in rows:
        if not isinstance(row, dict):
            continue
        obs = canonical_observation(row, snapshot)
        date_part = partition_date_for_row(row, snapshot)
        if date_part not in dedup_cache:
            dedup_cache[date_part] = _load_existing_dedup_tokens(obs_dir / f"{date_part}.jsonl")

        token = _dedup_token(obs["dedup_key"])
        if token in dedup_cache[date_part]:
            skipped_dup += 1
            continue

        dedup_cache[date_part].add(token)
        new_obs_by_date.setdefault(date_part, []).append(obs)
        added_obs += 1

        rk = obs["record_key"]
        prev = by_key.get(rk)
        event, should_advance = _maybe_build_stockout_event(prev, obs)
        if event is not None:
            new_events_by_date.setdefault(date_part, []).append(event)
            added_events += 1

        if should_advance:
            by_key[rk] = {
                "last_status": obs.get("availability_status"),
                "last_check_attempted_at": obs.get("check_attempted_at"),
                "last_check_request_id": obs.get("check_request_id"),
                "last_availability_checked_at": obs.get("availability_checked_at"),
                "last_dedup_key": obs["dedup_key"],
            }

    for date_part, recs in sorted(new_obs_by_date.items()):
        _append_jsonl_lines(obs_dir / f"{date_part}.jsonl", recs)

    for date_part, evs in sorted(new_events_by_date.items()):
        _append_jsonl_lines(events_dir / f"{date_part}.jsonl", evs)

    if added_obs > 0 or not state_path.is_file():
        _atomic_write_json(state_path, state)

    total_obs, obs_dates = _count_jsonl_dir(obs_dir)
    total_events, event_dates = _count_jsonl_dir(events_dir)
    valid_dates = [d for d in obs_dates if d != "unknown-date"]
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    manifest: dict[str, Any] = {
        "schema": MANIFEST_SCHEMA,
        "store_dir": str(resolved_store),
        "total_observations": total_obs,
        "total_stockout_events": total_events,
        "tracked_keys": len(by_key),
        "observation_dates": obs_dates,
        "stockout_event_dates": event_dates,
        "date_range": {
            "first": valid_dates[0] if valid_dates else None,
            "last": valid_dates[-1] if valid_dates else None,
        },
        "last_append_utc": now_utc,
        "last_run_summary": {
            "input_path": str(input_path),
            "rows_seen": len(rows),
            "observations_added": added_obs,
            "observations_skipped_duplicate": skipped_dup,
            "stockout_events_added": added_events,
        },
        "backup_sync": {
            "enabled": resolved_backup is not None,
            "backup_dir": str(resolved_backup) if resolved_backup is not None else None,
            "synced_files": 0,
            "status": "skipped",
        },
    }
    _atomic_write_json(manifest_path, manifest)

    if resolved_backup is not None:
        synced = sync_backup(resolved_store, resolved_backup)
        manifest["backup_sync"] = {
            "enabled": True,
            "backup_dir": str(resolved_backup),
            "synced_files": synced,
            "status": "ok",
        }
        _atomic_write_json(manifest_path, manifest)
        sync_backup(resolved_store, resolved_backup)

    return manifest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Append observed GPU availability & region history to a private store outside git."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
        help=f"Read-only availability JSON input (default: {DEFAULT_INPUT})",
    )
    parser.add_argument(
        "--store-dir",
        type=Path,
        default=DEFAULT_STORE_DIR,
        help=f"Private append-only store directory outside git (default: {DEFAULT_STORE_DIR})",
    )
    parser.add_argument(
        "--backup-dir",
        type=Path,
        default=None,
        help="Optional private backup directory outside git to mirror store files atomically.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print full manifest JSON to stdout.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        manifest = append_snapshot(args.input, args.store_dir, args.backup_dir)
    except RepoLeakError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if args.as_json:
        print(json.dumps(manifest, indent=2, ensure_ascii=False))
    else:
        summary = manifest["last_run_summary"]
        print(
            f"private-availability-history: +{summary['observations_added']} obs "
            f"(skipped {summary['observations_skipped_duplicate']} dup), "
            f"+{summary['stockout_events_added']} stockout_events, "
            f"total_obs={manifest['total_observations']}, "
            f"backup={manifest['backup_sync']['status']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
