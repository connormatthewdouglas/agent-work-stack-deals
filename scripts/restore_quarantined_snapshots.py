#!/usr/bin/env python3
"""P127: audit daily GPU price snapshots and restore reviewed quarantined snapshots, byte for byte.

Two read-mostly capabilities:

  Audit / coverage / duplicate-day detector
    python3 scripts/restore_quarantined_snapshots.py --audit \
        --snapshots-dir data/gpu_pricing/snapshots \
        --quarantine-dir /workspace/lanternworks/quarantine/snapshots [--json] \
        [--fail-on-duplicate-carry-forward]

    Walks every calendar date from the oldest to the newest snapshot file and labels it:
      ok                        a snapshot exists and carries its own day's observations
      duplicate_carry_forward   a snapshot exists but its rows are identical (ignoring the
                                top-level "date") to the previous existing snapshot, or its
                                newest row checked_at is before the snapshot's UTC day
      missing                   no snapshot file; sub-status recoverable_from_quarantine when a
                                valid quarantined candidate exists, otherwise unrecoverable_gap
    Reports raw file coverage (files / days) and honest unique-day coverage (ok days / days),
    plus projected coverage if every recoverable day were restored.

  Reviewed quarantine restore (dry-run by default)
    python3 scripts/restore_quarantined_snapshots.py --restore \
        --days 2026-12-13,2026-12-17,2026-12-18,2026-12-19,2026-12-20,2026-12-21 \
        --snapshots-dir data/gpu_pricing/snapshots \
        --quarantine-dir /workspace/lanternworks/quarantine/snapshots [--json] [--apply] \
        [--provenance-out FILE]

    For each requested day, picks the latest valid quarantined snapshot for that UTC day and
    copies its exact bytes to <snapshots-dir>/<day>.json only with --apply. Nothing is written
    without --apply. An existing target file is never overwritten (fail closed). The snapshot
    bytes are never modified: no timestamp, row, or field is rewritten or restamped.
    history.json and data/snapshots/ are never touched.

Candidate validity (all must hold):
  * listed in the run's manifest.json with a sha256 that matches the file bytes
  * parses as JSON; schema "lantern-works-gpu-snapshot/1"; "date" equals the file's day
  * non-empty "rows" list of objects
  * every checked_at / verified_at / collected_at present parses as a timestamp, and at least
    one row carries checked_at
  * newest checked_at is not before the snapshot's UTC day (otherwise duplicate carry-forward)
  * no checked_at / verified_at falls on a later UTC day (otherwise later-day contamination)
  * rows are not identical to the previous existing snapshot day (otherwise duplicate carry-forward)
Duplicate-of-prior-day candidates are refused unless --allow-duplicate-carry-forward is given,
and then they are restored only with an explicit note in the report.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SNAPSHOT_SCHEMA = "lantern-works-gpu-snapshot/1"
MANIFEST_SCHEMA = "lantern-gate-failed-snapshot-quarantine/1"
SNAPSHOT_REL = "data/gpu_pricing/snapshots"
DEFAULT_SNAPSHOTS = Path(SNAPSHOT_REL)
DEFAULT_QUARANTINE = Path("/workspace/lanternworks/quarantine/snapshots")
DAY_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.json$")
RUN_RE = re.compile(r"^(\d{8}T\d{6}Z)")
TIMESTAMP_FIELDS = ("checked_at", "verified_at", "collected_at")
REPORT_SCHEMA = "lantern-p127-quarantine-snapshot-restore/1"

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_DUPLICATE = 3
EXIT_USAGE = 2


class RestoreError(Exception):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_day(value: str) -> date:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise RestoreError(f"invalid day {value!r}: expected YYYY-MM-DD") from exc


def parse_ts(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iso_z(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical_rows(rows: list) -> str:
    """Order-independent canonical form of the pricing rows (top-level date excluded)."""
    return json.dumps(sorted(rows, key=lambda r: json.dumps(r, sort_keys=True)), sort_keys=True, separators=(",", ":"))


def rows_digest(rows: list) -> str:
    return sha256_bytes(canonical_rows(rows).encode("utf-8"))


class Snapshot:
    def __init__(self, path: Path, day: str, data: bytes):
        self.path = path
        self.day = day
        self.data = data
        self.sha256 = sha256_bytes(data)
        self.doc = None
        self.error: str | None = None
        try:
            self.doc = json.loads(data.decode("utf-8"))
        except Exception as exc:  # corrupt JSON
            self.error = f"corrupt_json: {exc.__class__.__name__}"
        self.rows: list = []
        self.checked: list[datetime] = []
        self.bad_timestamps: list[str] = []
        self.later_day_rows = 0
        if self.error is None:
            self._inspect()

    def _inspect(self) -> None:
        doc = self.doc
        if not isinstance(doc, dict):
            self.error = "not_an_object"
            return
        if doc.get("schema") != SNAPSHOT_SCHEMA:
            self.error = f"unexpected_schema: {doc.get('schema')!r}"
            return
        if doc.get("date") != self.day:
            self.error = f"date_mismatch: {doc.get('date')!r} != {self.day}"
            return
        rows = doc.get("rows")
        if not isinstance(rows, list) or not rows:
            self.error = "empty_rows"
            return
        if not all(isinstance(r, dict) for r in rows):
            self.error = "non_object_row"
            return
        self.rows = rows
        d0 = datetime.combine(parse_day(self.day), datetime.min.time(), tzinfo=timezone.utc)
        d1 = d0 + timedelta(days=1)
        for r in rows:
            for field in TIMESTAMP_FIELDS:
                if field in r and r[field] is not None:
                    ts = parse_ts(r[field])
                    if ts is None:
                        self.bad_timestamps.append(f"{field}={r[field]!r}")
                        continue
                    if field in ("checked_at", "verified_at") and ts >= d1:
                        self.later_day_rows += 1
            if r.get("checked_at") is not None:
                ts = parse_ts(r.get("checked_at"))
                if ts is not None:
                    self.checked.append(ts)

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def min_checked(self) -> datetime | None:
        return min(self.checked) if self.checked else None

    @property
    def max_checked(self) -> datetime | None:
        return max(self.checked) if self.checked else None

    @property
    def digest(self) -> str | None:
        return rows_digest(self.rows) if self.rows else None

    def stale_before_day(self) -> bool:
        if self.max_checked is None:
            return False
        d0 = datetime.combine(parse_day(self.day), datetime.min.time(), tzinfo=timezone.utc)
        return self.max_checked < d0


def list_snapshot_files(directory: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    if not directory.is_dir():
        raise RestoreError(f"snapshots dir not found: {directory}")
    for p in sorted(directory.iterdir()):
        m = DAY_RE.match(p.name)
        if m and p.is_file():
            parse_day(m.group(1))
            out[m.group(1)] = p
    return out


def load_snapshots(directory: Path) -> dict[str, Snapshot]:
    return {d: Snapshot(p, d, p.read_bytes()) for d, p in list_snapshot_files(directory).items()}


# ---------------------------------------------------------------- quarantine

class Candidate:
    def __init__(self, day: str, run: str, path: Path, manifest_entry: dict, manifest: dict):
        self.day = day
        self.run = run
        self.path = path
        self.entry = manifest_entry
        self.manifest = manifest
        self.snap: Snapshot | None = None
        self.reasons: list[str] = []
        self.notes: list[str] = []

    @property
    def quarantined_at(self) -> str | None:
        return self.manifest.get("quarantined_at")

    def sort_key(self) -> tuple:
        q = parse_ts(self.quarantined_at)
        m = RUN_RE.match(self.run)
        run_ts = m.group(1) if m else ""
        return (q or datetime.min.replace(tzinfo=timezone.utc), run_ts, self.run, str(self.path))

    def summary(self) -> dict:
        s = self.snap
        return {
            "day": self.day,
            "quarantine_run": self.run,
            "source_quarantine_path": str(self.path),
            "quarantined_at": self.quarantined_at,
            "job": self.manifest.get("job"),
            "manifest_sha256": self.entry.get("sha256"),
            "source_sha256": s.sha256 if s else None,
            "row_count": s.row_count if s else None,
            "min_checked_at": iso_z(s.min_checked) if s else None,
            "max_checked_at": iso_z(s.max_checked) if s else None,
            "valid": not self.reasons,
            "rejected_reasons": list(self.reasons),
            "notes": list(self.notes),
        }


def scan_quarantine(quarantine_dir: Path) -> dict[str, list[Candidate]]:
    by_day: dict[str, list[Candidate]] = {}
    if not quarantine_dir.is_dir():
        raise RestoreError(f"quarantine dir not found: {quarantine_dir}")
    for run_dir in sorted(p for p in quarantine_dir.iterdir() if p.is_dir()):
        mp = run_dir / "manifest.json"
        manifest: dict = {}
        manifest_error = None
        if mp.is_file():
            try:
                manifest = json.loads(mp.read_text(encoding="utf-8"))
                if not isinstance(manifest, dict):
                    manifest, manifest_error = {}, "manifest_not_object"
            except Exception:
                manifest_error = "manifest_corrupt_json"
        else:
            manifest_error = "manifest_missing"
        entries = {}
        for fe in manifest.get("files", []) if isinstance(manifest.get("files"), list) else []:
            if isinstance(fe, dict) and isinstance(fe.get("quarantine_rel"), str):
                entries[fe["quarantine_rel"]] = fe
        snap_dir = run_dir / SNAPSHOT_REL
        if not snap_dir.is_dir():
            continue
        for p in sorted(snap_dir.iterdir()):
            m = DAY_RE.match(p.name)
            if not m or not p.is_file():
                continue
            day = m.group(1)
            rel = f"{SNAPSHOT_REL}/{p.name}"
            entry = entries.get(rel, {})
            c = Candidate(day, run_dir.name, p, entry, manifest)
            if manifest_error:
                c.reasons.append(manifest_error)
            elif manifest.get("schema") != MANIFEST_SCHEMA:
                c.reasons.append(f"manifest_unexpected_schema: {manifest.get('schema')!r}")
            if not entry:
                c.reasons.append("not_listed_in_manifest")
            data = p.read_bytes()
            c.snap = Snapshot(p, day, data)
            if entry and entry.get("sha256") != c.snap.sha256:
                c.reasons.append("sha256_mismatch_manifest")
            if entry and isinstance(entry.get("bytes"), int) and entry["bytes"] != len(data):
                c.reasons.append("byte_count_mismatch_manifest")
            if c.snap.error:
                c.reasons.append(c.snap.error)
            else:
                if c.snap.bad_timestamps:
                    c.reasons.append("invalid_timestamp: " + ", ".join(c.snap.bad_timestamps[:3]))
                if not c.snap.checked:
                    c.reasons.append("no_checked_at")
                if c.snap.later_day_rows:
                    c.reasons.append(f"later_day_contamination: {c.snap.later_day_rows} timestamps after {day} UTC")
            by_day.setdefault(day, []).append(c)
    for lst in by_day.values():
        lst.sort(key=lambda c: c.sort_key())
    return by_day


def previous_existing(snaps: dict[str, Snapshot], day: str, extra: dict[str, Snapshot] | None = None) -> tuple[str, Snapshot] | None:
    pool = dict(snaps)
    if extra:
        pool.update(extra)
    earlier = sorted(d for d in pool if d < day)
    if not earlier:
        return None
    return earlier[-1], pool[earlier[-1]]


def evaluate_candidates(day: str, cands: list[Candidate], snaps: dict[str, Snapshot],
                        planned: dict[str, Snapshot] | None = None, allow_duplicate: bool = False) -> list[Candidate]:
    prev = previous_existing(snaps, day, planned)
    for c in cands:
        s = c.snap
        if s is None or s.error or not s.rows:
            continue
        dup_reasons = []
        if s.stale_before_day():
            dup_reasons.append(f"newest checked_at {iso_z(s.max_checked)} precedes {day} UTC")
        if prev and prev[1].digest and prev[1].digest == s.digest:
            dup_reasons.append(f"rows identical to {prev[0]}")
        if dup_reasons:
            if allow_duplicate:
                c.notes.append("duplicate_carry_forward allowed explicitly: " + "; ".join(dup_reasons))
            else:
                c.reasons.append("duplicate_carry_forward: " + "; ".join(dup_reasons))
    return cands


def select_candidate(cands: list[Candidate]) -> Candidate | None:
    valid = [c for c in cands if not c.reasons]
    return valid[-1] if valid else None  # sorted ascending by quarantine time


# ---------------------------------------------------------------- audit

def audit(snapshots_dir: Path, quarantine_dir: Path | None) -> dict:
    snaps = load_snapshots(snapshots_dir)
    if not snaps:
        raise RestoreError(f"no YYYY-MM-DD.json snapshots in {snapshots_dir}")
    quar = scan_quarantine(quarantine_dir) if quarantine_dir else {}
    days = sorted(snaps)
    start, end = parse_day(days[0]), parse_day(days[-1])
    results = []
    prev_day: str | None = None
    d = start
    while d <= end:
        key = d.isoformat()
        rec: dict = {"date": key}
        if key in snaps:
            s = snaps[key]
            rec.update({
                "file": str(s.path),
                "sha256": s.sha256,
                "row_count": s.row_count,
                "min_checked_at": iso_z(s.min_checked),
                "max_checked_at": iso_z(s.max_checked),
            })
            reasons = []
            if s.error:
                rec["status"] = "invalid"
                rec["reasons"] = [s.error]
            else:
                if prev_day and snaps[prev_day].digest and snaps[prev_day].digest == s.digest:
                    reasons.append(f"rows identical to {prev_day}")
                if s.stale_before_day():
                    reasons.append(f"newest checked_at {iso_z(s.max_checked)} precedes {key} UTC")
                if reasons:
                    rec["status"] = "duplicate_carry_forward"
                    rec["reasons"] = reasons
                    rec["compared_to"] = prev_day
                else:
                    rec["status"] = "ok"
            prev_day = key
        else:
            rec["status"] = "missing"
            cands = evaluate_candidates(key, quar.get(key, []), snaps)
            chosen = select_candidate(cands)
            rec["quarantine_candidates"] = len(cands)
            rec["valid_quarantine_candidates"] = sum(1 for c in cands if not c.reasons)
            if chosen:
                rec["missing_kind"] = "recoverable_from_quarantine"
                rec["restore_candidate"] = chosen.summary()
            else:
                rec["missing_kind"] = "unrecoverable_gap"
        results.append(rec)
        d += timedelta(days=1)

    total = len(results)
    present = sum(1 for r in results if r["status"] != "missing")
    ok = sum(1 for r in results if r["status"] == "ok")
    dups = [r["date"] for r in results if r["status"] == "duplicate_carry_forward"]
    recoverable = [r["date"] for r in results if r.get("missing_kind") == "recoverable_from_quarantine"]
    unrecoverable = [r["date"] for r in results if r.get("missing_kind") == "unrecoverable_gap"]
    invalid = [r["date"] for r in results if r["status"] == "invalid"]
    return {
        "schema": REPORT_SCHEMA,
        "mode": "audit",
        "snapshots_dir": str(snapshots_dir),
        "quarantine_dir": str(quarantine_dir) if quarantine_dir else None,
        "span": {"start": start.isoformat(), "end": end.isoformat(), "calendar_days": total},
        "coverage": {
            "files_present": present,
            "raw_file_coverage": f"{present}/{total}",
            "unique_ok_days": ok,
            "honest_unique_day_coverage": f"{ok}/{total}",
            "projected_unique_ok_days_after_restore": ok + len(recoverable),
            "projected_honest_coverage_after_restore": f"{ok + len(recoverable)}/{total}",
        },
        "duplicate_carry_forward_days": dups,
        "recoverable_from_quarantine_days": recoverable,
        "unrecoverable_gap_days": unrecoverable,
        "invalid_days": invalid,
        "days": results,
    }


def format_audit(rep: dict) -> str:
    lines = [f"P127 snapshot audit: {rep['snapshots_dir']}",
             f"span {rep['span']['start']}..{rep['span']['end']} ({rep['span']['calendar_days']} calendar days)"]
    for r in rep["days"]:
        if r["status"] == "ok":
            continue
        extra = ""
        if r["status"] == "missing":
            extra = f" {r['missing_kind']} (candidates {r['quarantine_candidates']}, valid {r['valid_quarantine_candidates']})"
            if r.get("restore_candidate"):
                c = r["restore_candidate"]
                extra += f" -> {c['quarantine_run']} sha256={c['source_sha256']} rows={c['row_count']} max_checked_at={c['max_checked_at']}"
        elif r.get("reasons"):
            extra = " (" + "; ".join(r["reasons"]) + ")"
        lines.append(f"  {r['date']}  {r['status']}{extra}")
    c = rep["coverage"]
    lines.append(f"raw file coverage: {c['raw_file_coverage']}")
    lines.append(f"honest unique-day coverage: {c['honest_unique_day_coverage']}")
    lines.append(f"projected honest coverage after restoring recoverable days: {c['projected_honest_coverage_after_restore']}")
    lines.append(f"duplicate_carry_forward: {', '.join(rep['duplicate_carry_forward_days']) or 'none'}")
    lines.append(f"recoverable_from_quarantine: {', '.join(rep['recoverable_from_quarantine_days']) or 'none'}")
    lines.append(f"unrecoverable_gap: {', '.join(rep['unrecoverable_gap_days']) or 'none'}")
    return "\n".join(lines)


# ---------------------------------------------------------------- restore

PROTECTED_NAMES = {"history.json", "provider_outage_history.json"}


def _is_public_copy_dir(path: Path) -> bool:
    parts = path.resolve().parts
    return len(parts) >= 2 and parts[-2:] == ("data", "snapshots")


def restore(days: list[str], snapshots_dir: Path, quarantine_dir: Path, apply: bool,
            allow_duplicate: bool = False, provenance_out: Path | None = None) -> dict:
    if not snapshots_dir.is_dir():
        raise RestoreError(f"snapshots dir not found: {snapshots_dir}")
    if apply and _is_public_copy_dir(snapshots_dir):
        raise RestoreError(f"refusing to write into public copy dir {snapshots_dir}; restore into {SNAPSHOT_REL}")
    snaps = load_snapshots(snapshots_dir)
    quar = scan_quarantine(quarantine_dir)
    planned: dict[str, Snapshot] = {}
    entries = []
    refused = False
    for day in sorted(set(days)):
        parse_day(day)
        target = snapshots_dir / f"{day}.json"
        ent: dict = {"day": day, "target_path": str(target)}
        if target.exists() or day in snaps:
            ent.update({"status": "refused", "reason": "target_exists: never overwrite an existing snapshot"})
            refused = True
            entries.append(ent)
            continue
        cands = evaluate_candidates(day, quar.get(day, []), snaps, planned, allow_duplicate)
        ent["candidates_considered"] = len(cands)
        ent["rejected_candidates"] = [c.summary() for c in cands if c.reasons]
        chosen = select_candidate(cands)
        if chosen is None:
            ent.update({"status": "refused",
                        "reason": "unrecoverable_gap: no valid quarantined snapshot" if cands
                        else "unrecoverable_gap: no quarantined snapshot for this day"})
            refused = True
            entries.append(ent)
            continue
        s = chosen.snap
        assert s is not None
        # Re-read and re-verify integrity right before planning the copy.
        data = chosen.path.read_bytes()
        digest = sha256_bytes(data)
        if digest != s.sha256 or digest != chosen.entry.get("sha256"):
            ent.update({"status": "refused", "reason": "sha256_changed_during_restore"})
            refused = True
            entries.append(ent)
            continue
        ent.update({
            "status": "would_restore" if not apply else "pending",
            "source_quarantine_path": str(chosen.path),
            "quarantine_run": chosen.run,
            "quarantined_at": chosen.quarantined_at,
            "job": chosen.manifest.get("job"),
            "source_sha256": digest,
            "bytes": len(data),
            "row_count": s.row_count,
            "min_checked_at": iso_z(s.min_checked),
            "max_checked_at": iso_z(s.max_checked),
            "rows_sha256": s.digest,
            "notes": list(chosen.notes),
            "bytes_preserved": True,
            "timestamps_restamped": False,
        })
        ent["_data"] = data
        planned[day] = s
        entries.append(ent)

    if apply and not refused:
        for ent in entries:
            data = ent["_data"]
            target = Path(ent["target_path"])
            # Exclusive create: fails if the file appeared meanwhile. Never overwrite.
            try:
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            except FileExistsError:
                ent.update({"status": "refused", "reason": "target_exists: never overwrite an existing snapshot"})
                refused = True
                continue
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            written = target.read_bytes()
            if sha256_bytes(written) != ent["source_sha256"]:
                ent.update({"status": "error", "reason": "written_bytes_differ_from_source"})
                refused = True
            else:
                ent["status"] = "restored"
                ent["target_sha256"] = sha256_bytes(written)
    elif apply and refused:
        for ent in entries:
            if ent["status"] == "pending":
                ent["status"] = "not_written_batch_refused"

    for ent in entries:
        ent.pop("_data", None)

    report = {
        "schema": REPORT_SCHEMA,
        "mode": "restore",
        "dry_run": not apply,
        "applied": bool(apply and not refused),
        "snapshots_dir": str(snapshots_dir),
        "quarantine_dir": str(quarantine_dir),
        "requested_days": sorted(set(days)),
        "allow_duplicate_carry_forward": allow_duplicate,
        "refused": refused,
        "touches_history_json": False,
        "touches_public_data_snapshots": False,
        "entries": entries,
    }
    if provenance_out is not None:
        if provenance_out.name in PROTECTED_NAMES or _is_public_copy_dir(provenance_out.parent):
            raise RestoreError(f"refusing to write provenance report to protected path {provenance_out}")
        provenance_out.parent.mkdir(parents=True, exist_ok=True)
        provenance_out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        report["provenance_out"] = str(provenance_out)
    return report


def format_restore(rep: dict) -> str:
    lines = [f"P127 quarantine restore ({'DRY RUN - nothing written' if rep['dry_run'] else 'APPLY'})",
             f"snapshots dir: {rep['snapshots_dir']}", f"quarantine dir: {rep['quarantine_dir']}"]
    for e in rep["entries"]:
        if e["status"] in ("refused", "error"):
            lines.append(f"  {e['day']}  {e['status']}: {e.get('reason')}")
            continue
        lines.append(
            f"  {e['day']}  {e['status']}: source={e['source_quarantine_path']} sha256={e['source_sha256']} "
            f"rows={e['row_count']} min_checked_at={e['min_checked_at']} max_checked_at={e['max_checked_at']} "
            f"target={e['target_path']}")
        for n in e.get("notes", []):
            lines.append(f"      note: {n}")
        rej = e.get("rejected_candidates") or []
        if rej:
            lines.append(f"      rejected candidates: {len(rej)}")
    if rep["refused"]:
        lines.append("result: REFUSED (fail closed; nothing written)" if not any(e["status"] == "restored" for e in rep["entries"])
                     else "result: PARTIAL/ERROR")
    else:
        lines.append("result: OK" + (" (dry run)" if rep["dry_run"] else ""))
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", action="store_true", help="coverage + duplicate carry-forward audit (read-only)")
    mode.add_argument("--restore", action="store_true", help="reviewed restore of quarantined snapshots (dry-run unless --apply)")
    ap.add_argument("--snapshots-dir", type=Path, default=DEFAULT_SNAPSHOTS)
    ap.add_argument("--quarantine-dir", type=Path, default=DEFAULT_QUARANTINE)
    ap.add_argument("--days", help="comma-separated YYYY-MM-DD days to restore")
    ap.add_argument("--dry-run", action="store_true", help="explicit dry run (default for --restore)")
    ap.add_argument("--apply", action="store_true", help="actually write restored snapshot files (never overwrites)")
    ap.add_argument("--allow-duplicate-carry-forward", action="store_true",
                    help="permit restoring a duplicate-of-prior-day candidate, recorded with an explicit note")
    ap.add_argument("--provenance-out", type=Path, help="write the JSON provenance report to this file")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    ap.add_argument("--fail-on-duplicate-carry-forward", action="store_true",
                    help="audit: exit 3 if any duplicate_carry_forward day is found")
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    try:
        if args.audit:
            if args.apply or args.days:
                ap.error("--apply/--days are only valid with --restore")
            qdir = args.quarantine_dir if args.quarantine_dir and Path(args.quarantine_dir).is_dir() else None
            if args.quarantine_dir and qdir is None and args.quarantine_dir != DEFAULT_QUARANTINE:
                raise RestoreError(f"quarantine dir not found: {args.quarantine_dir}")
            rep = audit(args.snapshots_dir, qdir)
            print(json.dumps(rep, indent=2, sort_keys=True) if args.json else format_audit(rep))
            if args.fail_on_duplicate_carry_forward and rep["duplicate_carry_forward_days"]:
                return EXIT_DUPLICATE
            return EXIT_OK
        if args.dry_run and args.apply:
            ap.error("--dry-run and --apply are mutually exclusive")
        if not args.days:
            ap.error("--restore requires --days")
        days = [d.strip() for d in args.days.split(",") if d.strip()]
        if not days:
            ap.error("--days is empty")
        rep = restore(days, args.snapshots_dir, args.quarantine_dir, apply=args.apply,
                      allow_duplicate=args.allow_duplicate_carry_forward, provenance_out=args.provenance_out)
        print(json.dumps(rep, indent=2, sort_keys=True) if args.json else format_restore(rep))
        return EXIT_REFUSED if rep["refused"] else EXIT_OK
    except RestoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
