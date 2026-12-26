"""P127: audit + reviewed quarantine restore of daily GPU price snapshots.

Covers duplicate carry-forward detection, gap classification, and restore dry-run vs --apply
(byte preservation, no restamping, no overwrite, corrupt JSON rejection, provenance sha256).
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "restore_quarantined_snapshots.py"

_spec = importlib.util.spec_from_file_location("restore_quarantined_snapshots", SCRIPT)
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)


def snap_bytes(day: str, rows: list[dict]) -> bytes:
    doc = {
        "schema": "lantern-works-gpu-snapshot/1",
        "date": day,
        "note": "Daily snapshot of tracked GPU rental prices (per GPU). status 'held' rows are never ranked.",
        "rows": rows,
    }
    return (json.dumps(doc, indent=2) + "\n").encode("utf-8")


def row(key: str, price: float, checked: str | None) -> dict:
    r = {"key": key, "vendor": key.split("|")[0], "gpu": "H100", "price_usd": price, "status": "live"}
    if checked is not None:
        r["checked_at"] = checked
        r["verified_at"] = checked.replace("Z", "+00:00")
    return r


def write_snapshot(d: Path, day: str, rows: list[dict]) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{day}.json"
    p.write_bytes(snap_bytes(day, rows))
    return p


def quarantine(q: Path, run: str, files: dict[str, bytes], *, corrupt_manifest_sha: bool = False,
               quarantined_at: str | None = None) -> Path:
    run_dir = q / run
    sd = run_dir / "data" / "gpu_pricing" / "snapshots"
    sd.mkdir(parents=True, exist_ok=True)
    entries = []
    for name, data in files.items():
        (sd / name).write_bytes(data)
        sha = hashlib.sha256(data).hexdigest()
        if corrupt_manifest_sha:
            sha = "0" * 64
        entries.append({"source": f"data/gpu_pricing/snapshots/{name}", "sha256": sha, "bytes": len(data),
                        "quarantine_rel": f"data/gpu_pricing/snapshots/{name}"})
    stamp = quarantined_at or f"{run[:4]}-{run[4:6]}-{run[6:8]}T{run[9:11]}:{run[11:13]}:{run[13:15]}Z"
    (run_dir / "manifest.json").write_text(json.dumps({
        "schema": "lantern-gate-failed-snapshot-quarantine/1",
        "quarantined_at": stamp,
        "job": run.split("-", 1)[1] if "-" in run else "scout-import",
        "gate_result": "failed",
        "publish": False,
        "files": entries,
    }, indent=2))
    return run_dir


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, cwd=ROOT)


BASE_ROWS = [row("A|H100", 2.0, "2026-12-14T10:00:00Z"), row("B|H100", 3.0, "2026-12-14T11:00:00Z")]


@pytest.fixture
def tree(tmp_path: Path):
    snaps = tmp_path / "snapshots"
    quar = tmp_path / "quarantine"
    quar.mkdir()
    # 12-14 ok, 12-15 ok (fresh), 12-16 carry-forward of 12-15, 12-24 ok. Missing: 12-17..12-23.
    write_snapshot(snaps, "2026-12-14", BASE_ROWS)
    d15 = [row("A|H100", 2.1, "2026-12-15T21:22:28Z"), row("B|H100", 3.0, "2026-12-14T11:00:00Z")]
    write_snapshot(snaps, "2026-12-15", d15)
    d16 = [dict(r) for r in d15]  # identical rows, only top-level date differs
    write_snapshot(snaps, "2026-12-16", d16)
    write_snapshot(snaps, "2026-12-24", [row("A|H100", 2.5, "2026-12-24T20:00:00Z")])
    return snaps, quar


def by_date(rep: dict) -> dict:
    return {r["date"]: r for r in rep["days"]}


# ---------------------------------------------------------------- duplicate detection

def test_duplicate_carry_forward_detected_when_rows_identical_except_date(tree):
    snaps, quar = tree
    rep = R.audit(snaps, quar)
    d = by_date(rep)
    assert d["2026-12-16"]["status"] == "duplicate_carry_forward"
    assert any("identical to 2026-12-15" in x for x in d["2026-12-16"]["reasons"])
    assert d["2026-12-15"]["status"] == "ok"
    assert rep["duplicate_carry_forward_days"] == ["2026-12-16"]


def test_duplicate_when_newest_checked_at_precedes_snapshot_day(tmp_path):
    snaps = tmp_path / "s"
    write_snapshot(snaps, "2026-12-15", [row("A|H100", 2.0, "2026-12-15T20:00:00Z")])
    # rows differ (price changed) but no row was checked on 12-16
    write_snapshot(snaps, "2026-12-16", [row("A|H100", 2.9, "2026-12-15T20:00:00Z")])
    rep = R.audit(snaps, None)
    d = by_date(rep)
    assert d["2026-12-16"]["status"] == "duplicate_carry_forward"
    assert any("precedes 2026-12-16" in x for x in d["2026-12-16"]["reasons"])


def test_no_false_positive_when_price_or_checked_at_changes(tmp_path):
    snaps = tmp_path / "s"
    write_snapshot(snaps, "2026-12-15", [row("A|H100", 2.0, "2026-12-15T20:00:00Z")])
    write_snapshot(snaps, "2026-12-16", [row("A|H100", 2.4, "2026-12-16T09:00:00Z")])  # price + check changed
    write_snapshot(snaps, "2026-12-17", [row("A|H100", 2.4, "2026-12-17T09:00:00Z")])  # only checked_at changed
    # legacy snapshots without checked_at and differing rows stay ok
    write_snapshot(snaps, "2026-12-18", [row("A|H100", 2.6, None)])
    rep = R.audit(snaps, None)
    d = by_date(rep)
    assert [d[k]["status"] for k in ("2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18")] == ["ok"] * 4
    assert rep["duplicate_carry_forward_days"] == []


def test_row_order_does_not_matter_for_duplicate_detection(tmp_path):
    snaps = tmp_path / "s"
    rows = [row("A|H100", 2.0, "2026-12-15T20:00:00Z"), row("B|H100", 3.0, "2026-12-15T19:00:00Z")]
    write_snapshot(snaps, "2026-12-15", rows)
    write_snapshot(snaps, "2026-12-16", list(reversed(rows)))
    assert by_date(R.audit(snaps, None))["2026-12-16"]["status"] == "duplicate_carry_forward"


def test_fail_on_duplicate_flag_exit_code(tree):
    snaps, quar = tree
    ok = run_cli("--audit", "--snapshots-dir", str(snaps), "--quarantine-dir", str(quar))
    assert ok.returncode == 0, ok.stderr
    bad = run_cli("--audit", "--snapshots-dir", str(snaps), "--quarantine-dir", str(quar),
                  "--fail-on-duplicate-carry-forward", "--json")
    assert bad.returncode == 3
    assert json.loads(bad.stdout)["duplicate_carry_forward_days"] == ["2026-12-16"]


# ---------------------------------------------------------------- gap classification

def test_gap_classification_recoverable_vs_unrecoverable(tree):
    snaps, quar = tree
    quarantine(quar, "20261217T100000Z-scout-import",
               {"2026-12-17.json": snap_bytes("2026-12-17", [row("A|H100", 2.2, "2026-12-17T09:00:00Z")])})
    # 12-18 only has a stale carry-forward candidate -> not recoverable
    quarantine(quar, "20261218T010000Z-scout-import",
               {"2026-12-18.json": snap_bytes("2026-12-18", [row("A|H100", 2.1, "2026-12-15T21:22:28Z")])})
    rep = R.audit(snaps, quar)
    d = by_date(rep)
    assert d["2026-12-17"]["status"] == "missing"
    assert d["2026-12-17"]["missing_kind"] == "recoverable_from_quarantine"
    assert d["2026-12-18"]["missing_kind"] == "unrecoverable_gap"
    for day in ("2026-12-19", "2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23"):
        assert d[day]["missing_kind"] == "unrecoverable_gap"
    c = rep["coverage"]
    assert c["raw_file_coverage"] == "4/11"
    assert c["honest_unique_day_coverage"] == "3/11"
    assert c["projected_honest_coverage_after_restore"] == "4/11"


def test_audit_is_read_only(tree):
    snaps, quar = tree
    before = {p.name: p.read_bytes() for p in snaps.iterdir()}
    R.audit(snaps, quar)
    assert {p.name: p.read_bytes() for p in snaps.iterdir()} == before


# ---------------------------------------------------------------- restore

def _seed_quarantine(quar: Path) -> dict[str, bytes]:
    older = snap_bytes("2026-12-17", [row("A|H100", 2.2, "2026-12-17T05:00:00Z")])
    latest = snap_bytes("2026-12-17", [row("A|H100", 2.3, "2026-12-17T22:06:00Z"),
                                       row("B|H100", 3.1, "2026-12-14T11:00:00Z")])
    stale = snap_bytes("2026-12-17", [dict(r) for r in BASE_ROWS])
    quarantine(quar, "20261217T060000Z-gpu-refresh", {"2026-12-17.json": older})
    quarantine(quar, "20261217T230000Z-scout-import", {"2026-12-17.json": latest})
    # later in wall-clock but stale carry-forward and a next-day contaminated copy: both refused
    quarantine(quar, "20261217T233000Z-scout-import", {"2026-12-17.json": stale})
    quarantine(quar, "20261218T003000Z-gpu-refresh",
               {"2026-12-17.json": snap_bytes("2026-12-17", [row("A|H100", 2.7, "2026-12-18T00:02:17Z")])})
    return {"older": older, "latest": latest, "stale": stale}


def test_restore_dry_run_writes_nothing_and_reports_provenance(tree):
    snaps, quar = tree
    blobs = _seed_quarantine(quar)
    before = sorted(p.name for p in snaps.iterdir())
    rep = R.restore(["2026-12-17"], snaps, quar, apply=False)
    assert rep["dry_run"] is True and rep["refused"] is False
    e = rep["entries"][0]
    assert e["status"] == "would_restore"
    assert e["quarantine_run"] == "20261217T230000Z-scout-import"
    assert e["source_sha256"] == hashlib.sha256(blobs["latest"]).hexdigest()
    assert e["row_count"] == 2
    assert e["max_checked_at"] == "2026-12-17T22:06:00Z"
    assert e["min_checked_at"] == "2026-12-14T11:00:00Z"
    assert sorted(p.name for p in snaps.iterdir()) == before
    assert not (snaps / "2026-12-17.json").exists()
    reasons = [r for c in e["rejected_candidates"] for r in c["rejected_reasons"]]
    assert any(r.startswith("duplicate_carry_forward") for r in reasons)
    assert any(r.startswith("later_day_contamination") for r in reasons)


def test_cli_restore_defaults_to_dry_run(tree):
    snaps, quar = tree
    _seed_quarantine(quar)
    cp = run_cli("--restore", "--days", "2026-12-17", "--snapshots-dir", str(snaps), "--quarantine-dir", str(quar))
    assert cp.returncode == 0, cp.stderr
    assert "DRY RUN" in cp.stdout
    assert not (snaps / "2026-12-17.json").exists()


def test_apply_preserves_exact_bytes_and_timestamps(tree):
    snaps, quar = tree
    blobs = _seed_quarantine(quar)
    prov = snaps.parent / "prov.json"
    rep = R.restore(["2026-12-17"], snaps, quar, apply=True, provenance_out=prov)
    e = rep["entries"][0]
    assert e["status"] == "restored"
    target = snaps / "2026-12-17.json"
    assert target.read_bytes() == blobs["latest"]
    assert hashlib.sha256(target.read_bytes()).hexdigest() == e["source_sha256"]
    src_rows = json.loads(blobs["latest"])["rows"]
    assert json.loads(target.read_bytes())["rows"] == src_rows
    manifest = json.loads(prov.read_text())
    m = manifest["entries"][0]
    assert m["source_sha256"] == hashlib.sha256(blobs["latest"]).hexdigest()
    assert m["target_sha256"] == m["source_sha256"]
    assert m["source_quarantine_path"].endswith("20261217T230000Z-scout-import/data/gpu_pricing/snapshots/2026-12-17.json")
    assert m["timestamps_restamped"] is False
    # restored day now audits as ok
    assert by_date(R.audit(snaps, quar))["2026-12-17"]["status"] == "ok"


def test_restore_refuses_to_overwrite_existing_snapshot(tree):
    snaps, quar = tree
    quarantine(quar, "20261215T230000Z-scout-import",
               {"2026-12-15.json": snap_bytes("2026-12-15", [row("A|H100", 9.9, "2026-12-15T22:00:00Z")])})
    original = (snaps / "2026-12-15.json").read_bytes()
    rep = R.restore(["2026-12-15"], snaps, quar, apply=True)
    assert rep["refused"] is True
    assert rep["entries"][0]["status"] == "refused"
    assert "target_exists" in rep["entries"][0]["reason"]
    assert (snaps / "2026-12-15.json").read_bytes() == original
    cp = run_cli("--restore", "--days", "2026-12-15", "--apply", "--snapshots-dir", str(snaps),
                 "--quarantine-dir", str(quar))
    assert cp.returncode == 1


def test_batch_is_fail_closed_when_one_day_refused(tree):
    snaps, quar = tree
    _seed_quarantine(quar)
    rep = R.restore(["2026-12-17", "2026-12-22"], snaps, quar, apply=True)
    assert rep["refused"] is True
    assert not (snaps / "2026-12-17.json").exists()
    statuses = {e["day"]: e["status"] for e in rep["entries"]}
    assert statuses["2026-12-17"] == "not_written_batch_refused"
    assert statuses["2026-12-22"] == "refused"


def test_corrupt_json_candidate_rejected(tree):
    snaps, quar = tree
    quarantine(quar, "20261219T100000Z-scout-import", {"2026-12-19.json": b"{not json"})
    rep = R.restore(["2026-12-19"], snaps, quar, apply=True)
    assert rep["refused"] is True
    assert "unrecoverable_gap" in rep["entries"][0]["reason"]
    assert any("corrupt_json" in r for c in rep["entries"][0]["rejected_candidates"] for r in c["rejected_reasons"])
    assert not (snaps / "2026-12-19.json").exists()


def test_sha256_mismatch_with_manifest_rejected(tree):
    snaps, quar = tree
    quarantine(quar, "20261219T100000Z-scout-import",
               {"2026-12-19.json": snap_bytes("2026-12-19", [row("A|H100", 2.0, "2026-12-19T09:00:00Z")])},
               corrupt_manifest_sha=True)
    rep = R.restore(["2026-12-19"], snaps, quar, apply=True)
    assert rep["refused"] is True
    assert any("sha256_mismatch_manifest" in r for c in rep["entries"][0]["rejected_candidates"]
               for r in c["rejected_reasons"])
    assert not (snaps / "2026-12-19.json").exists()


def test_duplicate_candidate_refused_unless_explicitly_allowed(tree):
    snaps, quar = tree
    # 12-17 candidate identical to published 12-16 rows (which equal 12-15)
    dup = snap_bytes("2026-12-17", [row("A|H100", 2.1, "2026-12-15T21:22:28Z"),
                                    row("B|H100", 3.0, "2026-12-14T11:00:00Z")])
    quarantine(quar, "20261217T020000Z-scout-import", {"2026-12-17.json": dup})
    rep = R.restore(["2026-12-17"], snaps, quar, apply=False)
    assert rep["refused"] is True
    allowed = R.restore(["2026-12-17"], snaps, quar, apply=True, allow_duplicate=True)
    e = allowed["entries"][0]
    assert e["status"] == "restored"
    assert any("allowed explicitly" in n for n in e["notes"])
    assert (snaps / "2026-12-17.json").read_bytes() == dup


def test_consecutive_restores_compare_against_planned_prior_day(tree):
    snaps, quar = tree
    d17 = snap_bytes("2026-12-17", [row("A|H100", 2.2, "2026-12-17T09:00:00Z")])
    quarantine(quar, "20261217T100000Z-scout-import", {"2026-12-17.json": d17})
    # 12-18 candidate carries 12-17's rows forward unchanged
    quarantine(quar, "20261218T100000Z-scout-import",
               {"2026-12-18.json": snap_bytes("2026-12-18", [row("A|H100", 2.2, "2026-12-17T09:00:00Z")])})
    rep = R.restore(["2026-12-17", "2026-12-18"], snaps, quar, apply=False)
    statuses = {e["day"]: e["status"] for e in rep["entries"]}
    assert statuses["2026-12-17"] == "would_restore"
    assert statuses["2026-12-18"] == "refused"


def test_restore_never_writes_public_copies_or_history(tree, tmp_path):
    snaps, quar = tree
    _seed_quarantine(quar)
    public = tmp_path / "data" / "snapshots"
    public.mkdir(parents=True)
    with pytest.raises(R.RestoreError):
        R.restore(["2026-12-17"], public, quar, apply=True)
    assert list(public.iterdir()) == []
    with pytest.raises(R.RestoreError):
        R.restore(["2026-12-17"], snaps, quar, apply=False, provenance_out=tmp_path / "history.json")
    assert not (tmp_path / "history.json").exists()


def test_unrecoverable_day_reported_honestly(tree):
    snaps, quar = tree
    cp = run_cli("--restore", "--days", "2026-12-12,2026-12-22,2026-12-23", "--snapshots-dir", str(snaps),
                 "--quarantine-dir", str(quar), "--json")
    assert cp.returncode == 1
    rep = json.loads(cp.stdout)
    assert all(e["status"] == "refused" and "unrecoverable_gap" in e["reason"] for e in rep["entries"])
