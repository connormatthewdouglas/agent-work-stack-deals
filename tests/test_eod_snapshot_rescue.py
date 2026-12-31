"""P127 #1: automatic end-of-day rescue of yesterday's (UTC) quarantined daily snapshot.

Clock-independent: every CLI call pins --now. Temp dirs only; never touches live ops or quarantine.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
from tests._scheduler_pins import staged_scheduler_hashes  # noqa: E402
SCRIPT = ROOT / "scripts" / "rescue_eod_quarantined_snapshot.py"
RESTORE = ROOT / "scripts" / "restore_quarantined_snapshots.py"
DOCS = ROOT / "docs" / "eod-snapshot-rescue"
LIVE_SCHEDULER = Path("/workspace/lanternworks/ops/scheduler.py")

_spec = importlib.util.spec_from_file_location("restore_quarantined_snapshots_for_eod", RESTORE)
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)

NOW = "2026-12-24T00:15:00Z"  # yesterday UTC = 2026-12-23
DAY = "2026-12-23"
PREV = "2026-12-22"


def snap_bytes(day: str, rows: list[dict]) -> bytes:
    doc = {"schema": "lantern-works-gpu-snapshot/1", "date": day, "rows": rows}
    return (json.dumps(doc, indent=2) + "\n").encode("utf-8")


def row(key: str, price: float, checked: str) -> dict:
    return {"key": key, "vendor": key.split("|")[0], "gpu": "H100", "price_usd": price, "status": "live",
            "checked_at": checked, "verified_at": checked.replace("Z", "+00:00")}


def write_snapshot(d: Path, day: str, rows: list[dict]) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{day}.json"
    p.write_bytes(snap_bytes(day, rows))
    return p


def quarantine(qroot: Path, run: str, files: dict[str, bytes]) -> Path:
    run_dir = qroot / "snapshots" / run
    sd = run_dir / "data" / "gpu_pricing" / "snapshots"
    sd.mkdir(parents=True, exist_ok=True)
    entries = []
    for name, data in files.items():
        (sd / name).write_bytes(data)
        entries.append({"source": f"data/gpu_pricing/snapshots/{name}", "sha256": hashlib.sha256(data).hexdigest(),
                        "bytes": len(data), "quarantine_rel": f"data/gpu_pricing/snapshots/{name}"})
    (run_dir / "manifest.json").write_text(json.dumps({
        "schema": "lantern-gate-failed-snapshot-quarantine/1",
        "quarantined_at": f"{run[:4]}-{run[4:6]}-{run[6:8]}T{run[9:11]}:{run[11:13]}:{run[13:15]}Z",
        "job": "scout-import", "gate_result": "failed", "publish": False, "files": entries,
    }, indent=2))
    return run_dir


def cli(snaps: Path, qroot: Path, *extra: str, now: str = NOW) -> tuple[int, dict]:
    cp = subprocess.run([sys.executable, str(SCRIPT), "--snapshots-dir", str(snaps), "--quarantine-dir", str(qroot),
                         "--now", now, "--json", *extra], capture_output=True, text=True, cwd=ROOT)
    assert cp.stdout.strip(), cp.stderr
    return cp.returncode, json.loads(cp.stdout)


PREV_ROWS = [row("A|H100", 2.0, "2026-12-22T10:00:00Z"), row("B|H100", 3.0, "2026-12-22T11:00:00Z")]
DAY_ROWS = [row("A|H100", 2.1, "2026-12-23T10:00:00Z"), row("B|H100", 3.1, "2026-12-23T20:00:00Z")]


def base(tmp_path: Path) -> tuple[Path, Path]:
    snaps = tmp_path / "snaps"
    write_snapshot(snaps, PREV, PREV_ROWS)
    q = tmp_path / "quarantine"
    (q / "snapshots").mkdir(parents=True)
    return snaps, q


def tree(p: Path) -> dict[str, str]:
    return {str(f.relative_to(p)): hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(p.rglob("*")) if f.is_file()}


def test_reuses_restore_module_functions():
    spec = importlib.util.spec_from_file_location("eod", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.R.restore.__module__ == "restore_quarantined_snapshots"
    src = SCRIPT.read_text()
    assert "def scan_quarantine" not in src and "def evaluate_candidates" not in src


def test_already_present_is_noop_and_never_overwrites(tmp_path):
    snaps, q = base(tmp_path)
    existing = write_snapshot(snaps, DAY, [row("Z|H100", 9.0, "2026-12-23T01:00:00Z")])
    quarantine(q, "20261223T200000Z-scout-import", {f"{DAY}.json": snap_bytes(DAY, DAY_ROWS)})
    before = existing.read_bytes()
    rc, rep = cli(snaps, q)
    assert rc == 0 and rep["status"] == "ALREADY_PRESENT" and rep["written"] is False
    assert existing.read_bytes() == before


def test_missing_yesterday_with_valid_quarantined_copy_is_rescued_byte_for_byte(tmp_path):
    snaps, q = base(tmp_path)
    data = snap_bytes(DAY, DAY_ROWS)
    run = quarantine(q, "20261223T200000Z-scout-import", {f"{DAY}.json": data})
    rc, rep = cli(snaps, q)
    assert rc == 0 and rep["status"] == "RESCUED" and rep["day"] == DAY and rep["written"] is True
    target = snaps / f"{DAY}.json"
    assert target.read_bytes() == data
    e = rep["restore_entry"]
    assert e["source_sha256"] == hashlib.sha256(data).hexdigest() == e["target_sha256"]
    assert e["quarantine_run"] == run.name
    assert rep["touches_live_feed"] is False and rep["history_only"] is True
    # second run is a no-op
    rc2, rep2 = cli(snaps, q)
    assert rc2 == 0 and rep2["status"] == "ALREADY_PRESENT"


def test_latest_valid_candidate_is_selected(tmp_path):
    snaps, q = base(tmp_path)
    early = snap_bytes(DAY, DAY_ROWS[:1])
    late = snap_bytes(DAY, DAY_ROWS)
    quarantine(q, "20261223T100000Z-scout-import", {f"{DAY}.json": early})
    quarantine(q, "20261223T220000Z-lium-collect", {f"{DAY}.json": late})
    rc, rep = cli(snaps, q)
    assert rc == 0 and rep["status"] == "RESCUED"
    assert (snaps / f"{DAY}.json").read_bytes() == late


def test_duplicate_carry_forward_is_rejected(tmp_path):
    snaps, q = base(tmp_path)
    quarantine(q, "20261223T200000Z-scout-import", {f"{DAY}.json": snap_bytes(DAY, PREV_ROWS)})
    rc, rep = cli(snaps, q)
    assert rc == 0 and rep["status"] == "REJECTED" and rep["written"] is False
    assert not (snaps / f"{DAY}.json").exists()
    reasons = rep["restore_entry"]["rejected_candidates"][0]["rejected_reasons"]
    assert any("duplicate_carry_forward" in r for r in reasons)


def test_later_day_contamination_is_rejected(tmp_path):
    snaps, q = base(tmp_path)
    bad = DAY_ROWS + [row("C|H100", 4.0, "2026-12-24T00:05:00Z")]
    quarantine(q, "20261224T001000Z-scout-import", {f"{DAY}.json": snap_bytes(DAY, bad)})
    rc, rep = cli(snaps, q)
    assert rc == 0 and rep["status"] == "REJECTED"
    assert not (snaps / f"{DAY}.json").exists()


def test_sha256_mismatch_is_rejected(tmp_path):
    snaps, q = base(tmp_path)
    run = quarantine(q, "20261223T200000Z-scout-import", {f"{DAY}.json": snap_bytes(DAY, DAY_ROWS)})
    (run / "data" / "gpu_pricing" / "snapshots" / f"{DAY}.json").write_bytes(snap_bytes(DAY, DAY_ROWS[:1]))
    rc, rep = cli(snaps, q)
    assert rc == 0 and rep["status"] == "REJECTED"
    assert not (snaps / f"{DAY}.json").exists()


def test_no_quarantined_copy_is_clean_no_candidate(tmp_path):
    snaps, q = base(tmp_path)
    quarantine(q, "20261222T200000Z-scout-import", {f"{PREV}.json": snap_bytes(PREV, PREV_ROWS)})
    rc, rep = cli(snaps, q)
    assert rc == 0 and rep["status"] == "NO_CANDIDATE" and rep["written"] is False
    assert not (snaps / f"{DAY}.json").exists()


def test_missing_quarantine_dir_is_clean_no_candidate(tmp_path):
    snaps, _ = base(tmp_path)
    rc, rep = cli(snaps, tmp_path / "does-not-exist")
    assert rc == 0 and rep["status"] == "NO_CANDIDATE"


def test_quarantine_snapshots_subdir_accepted_directly(tmp_path):
    snaps, q = base(tmp_path)
    quarantine(q, "20261223T200000Z-scout-import", {f"{DAY}.json": snap_bytes(DAY, DAY_ROWS)})
    rc, rep = cli(snaps, q / "snapshots")
    assert rc == 0 and rep["status"] == "RESCUED"


def test_dry_run_writes_nothing(tmp_path):
    snaps, q = base(tmp_path)
    quarantine(q, "20261223T200000Z-scout-import", {f"{DAY}.json": snap_bytes(DAY, DAY_ROWS)})
    b1, b2 = tree(tmp_path), None
    rc, rep = cli(snaps, q, "--dry-run")
    b2 = tree(tmp_path)
    assert rc == 0 and rep["status"] == "WOULD_RESCUE" and rep["written"] is False and rep["dry_run"] is True
    assert b1 == b2 and not (snaps / f"{DAY}.json").exists()


def test_default_day_is_yesterday_utc_from_pinned_now(tmp_path):
    snaps, q = base(tmp_path)
    _, rep = cli(snaps, q, now="2026-12-24T23:59:59Z")
    assert rep["day"] == DAY
    _, rep = cli(snaps, q, now="2026-12-25T00:00:00Z")
    assert rep["day"] == "2026-12-24"
    _, rep = cli(snaps, q, "--date", "2026-12-22")
    assert rep["day"] == PREV and rep["status"] == "ALREADY_PRESENT"


def test_explicit_date_rescues_that_day(tmp_path):
    snaps, q = base(tmp_path)
    quarantine(q, "20261223T200000Z-scout-import", {f"{DAY}.json": snap_bytes(DAY, DAY_ROWS)})
    rc, rep = cli(snaps, q, "--date", DAY, now="2027-06-01T12:00:00Z")
    assert rc == 0 and rep["status"] == "RESCUED"


def test_usage_errors_exit_2(tmp_path):
    snaps, q = base(tmp_path)
    cp = subprocess.run([sys.executable, str(SCRIPT), "--snapshots-dir", str(snaps), "--quarantine-dir", str(q),
                         "--now", NOW, "--date", "2026-13-40"], capture_output=True, text=True)
    assert cp.returncode == 2
    cp = subprocess.run([sys.executable, str(SCRIPT), "--snapshots-dir", str(snaps), "--quarantine-dir", str(q),
                         "--now", "not-a-time"], capture_output=True, text=True)
    assert cp.returncode == 2
    cp = subprocess.run([sys.executable, str(SCRIPT), "--snapshots-dir", str(tmp_path / "nope"),
                         "--quarantine-dir", str(q), "--now", NOW], capture_output=True, text=True)
    assert cp.returncode == 2


def test_staged_scheduler_orig_matches_live_and_patch_applies(tmp_path):
    sums = (DOCS / "SHA256SUMS.orig").read_text().split()
    assert sums[1] == "scheduler.py"
    assert hashlib.sha256((DOCS / "scheduler.py.orig").read_bytes()).hexdigest() == sums[0]
    if LIVE_SCHEDULER.is_file():
        # Live is either the staged pre-patch file (SHA256SUMS.orig) or this package's own applied result
        # (scheduler.py.patched, P127 #1 installed by Mart). Any other content is still drift and fails.
        allowed = {sums[0], hashlib.sha256((DOCS / "scheduler.py.patched").read_bytes()).hexdigest()} | staged_scheduler_hashes()
        assert hashlib.sha256(LIVE_SCHEDULER.read_bytes()).hexdigest() in allowed
    work = tmp_path / "a"
    work.mkdir()
    shutil.copy(DOCS / "scheduler.py.orig", work / "scheduler.py")
    cp = subprocess.run(["patch", "--dry-run", "-p0", "-i", str(DOCS / "scheduler.py.patch")], cwd=tmp_path,
                        capture_output=True, text=True)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    cp = subprocess.run(["patch", "-p0", "-i", str(DOCS / "scheduler.py.patch")], cwd=tmp_path,
                        capture_output=True, text=True)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert (work / "scheduler.py").read_bytes() == (DOCS / "scheduler.py.patched").read_bytes()
    patched = (work / "scheduler.py").read_text()
    assert '("eod-snapshot-rescue", ["bash", f"{OPS}/eod-snapshot-rescue.sh"], 15, 0, "*")' in patched
    compile(patched, "scheduler.py", "exec")


def test_staged_wrapper_syntax_and_isolation():
    w = DOCS / "eod-snapshot-rescue.sh"
    cp = subprocess.run(["bash", "-n", str(w)], capture_output=True, text=True)
    assert cp.returncode == 0, cp.stderr
    src = w.read_text()
    assert "flock -n 9" in src and "$JOB.lock" in src and "JOB=eod-snapshot-rescue" in src and "pipeline.lock" not in "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    assert "timeout -k 10" in src
    assert "git push" not in src
    assert 'git commit -q -m "data: P127 EOD rescue of quarantined snapshot $DAY" -- "$REL"' in src
