"""Recovery step 1: preserve per-vendor observations and the last published feed before a failed-gate reset."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "quarantine_gate_failed_observations.py"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.strip()


def vendor(name: str, checked: str, price: float = 1.0) -> str:
    return json.dumps({"vendor": name, "checked_at": checked, "records": [
        {"vendor": name, "gpu": "H100", "tier": "on-demand", "price_usd": price,
         "checked_at": checked, "verified_at": checked}]}) + "\n"


FEED = json.dumps({"feed_updated_at": "2026-12-16T04:31:18Z", "rates": [{}, {}]}) + "\n"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "work"
    (root / "data/gpu_pricing/snapshots").mkdir(parents=True)
    (root / "data/gpu_availability").mkdir(parents=True)
    (root / "api/v1").mkdir(parents=True)
    (root / "data/gpu_pricing/civo.json").write_text(vendor("Civo", "2026-12-15T10:00:00Z"))
    (root / "data/gpu_pricing/lambda.json").write_text(vendor("Lambda", "2026-12-15T10:00:00Z"))
    (root / "data/gpu_availability/latest.json").write_text(json.dumps({"collected_at": "2026-12-16T03:07:45Z"}))
    (root / "data/gpu_pricing/snapshots/2026-12-15.json").write_text(json.dumps({"date": "2026-12-15", "rows": []}))
    (root / "api/v1/gpu-prices.json").write_text(FEED)
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "relay@test")
    _git(root, "config", "user.name", "Relay Test")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    return root


def run(repo: Path, dest: Path, pre: str, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(repo), "--pre", pre, "--dest", str(dest),
                           "--job", "gpu-refresh", "--reason", "hard-gate pytest / feed integrity", "--stage", "data",
                           "--log", "/tmp/x.log", "--now", "2026-12-24T11:27:05Z", *extra],
                          text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def test_preserves_vendor_availability_snapshot_and_last_feed_across_reset(repo: Path, tmp_path: Path):
    pre = _git(repo, "rev-parse", "HEAD")
    fresh_civo = vendor("Civo", "2026-12-24T11:22:55Z", 1.2)
    (repo / "data/gpu_pricing/civo.json").write_text(fresh_civo)
    (repo / "data/gpu_pricing/newvendor.json").write_text(vendor("New", "2026-12-24T11:22:55Z"))
    (repo / "data/gpu_availability/latest.json").write_text(json.dumps({"collected_at": "2026-12-24T11:14:59Z"}))
    (repo / "data/gpu_pricing/snapshots/2026-12-24.json").write_text(json.dumps({"date": "2026-12-24", "rows": []}))
    (repo / "api/v1/gpu-prices.json").write_text(json.dumps({"feed_updated_at": "2026-12-24T11:27:00Z", "rates": []}))
    dest = tmp_path / "q"
    cp = run(repo, dest, pre)
    assert cp.returncode == 0, cp.stderr
    run_dir = dest / "20261224T112705Z-gpu-refresh"
    m = json.loads((run_dir / "manifest.json").read_text())
    assert m["publish"] is False and m["job"] == "gpu-refresh" and m["pre_commit"] == pre
    assert m["stage"] == "data" and m["reason"].startswith("hard-gate") and m["log"] == "/tmp/x.log"
    got = {f["source"]: f for f in m["files"]}
    assert set(got) == {"data/gpu_pricing/civo.json", "data/gpu_pricing/newvendor.json",
                        "data/gpu_availability/latest.json", "data/gpu_pricing/snapshots/2026-12-24.json"}
    assert got["data/gpu_pricing/newvendor.json"]["status"] == "untracked"
    assert got["data/gpu_pricing/civo.json"]["observation"]["checked_at"] == "2026-12-24T11:22:55Z"
    assert got["data/gpu_pricing/civo.json"]["observation"]["records_verified_at_max"] == "2026-12-24T11:22:55Z"
    assert (run_dir / "data/gpu_pricing/civo.json").read_text() == fresh_civo  # byte for byte, original timestamps
    feed = run_dir / "last_published_feed.json"
    assert feed.read_text() == FEED  # the committed last published feed, not the failed candidate
    assert stat.S_IMODE(feed.stat().st_mode) == 0o444
    assert m["last_published_feed"]["feed_updated_at"] == "2026-12-16T04:31:18Z"
    # the reset that follows destroys the worktree copies; the preserved copies survive
    _git(repo, "reset", "-q", "--hard", pre)
    _git(repo, "clean", "-fdq")
    assert (repo / "data/gpu_pricing/civo.json").read_text() != fresh_civo
    assert not (repo / "data/gpu_pricing/newvendor.json").exists()
    assert (run_dir / "data/gpu_pricing/civo.json").read_text() == fresh_civo
    assert (run_dir / "data/gpu_pricing/newvendor.json").exists()


def test_unchanged_tree_still_records_last_published_feed(repo: Path, tmp_path: Path):
    pre = _git(repo, "rev-parse", "HEAD")
    dest = tmp_path / "q"
    assert run(repo, dest, pre).returncode == 0
    m = json.loads((dest / "20261224T112705Z-gpu-refresh" / "manifest.json").read_text())
    assert m["files"] == [] and m["last_published_feed"]["sha256"]


def test_second_failure_same_second_does_not_overwrite(repo: Path, tmp_path: Path):
    pre = _git(repo, "rev-parse", "HEAD")
    dest = tmp_path / "q"
    run(repo, dest, pre)
    run(repo, dest, pre)
    assert (dest / "20261224T112705Z-gpu-refresh" / "manifest.json").exists()
    assert (dest / "20261224T112705Z-gpu-refresh-2" / "manifest.json").exists()


def test_env_override_and_refuses_destination_inside_worktree(repo: Path, tmp_path: Path):
    pre = _git(repo, "rev-parse", "HEAD")
    env = dict(os.environ, LW_OBSERVATION_QUARANTINE=str(tmp_path / "envq"))
    cp = subprocess.run([sys.executable, str(SCRIPT), "--root", str(repo), "--pre", pre], env=env,
                        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert cp.returncode == 0 and list((tmp_path / "envq").iterdir())
    cp = run(repo, repo / "inside", pre)
    assert cp.returncode == 1 and not (repo / "inside").exists()


def test_deleted_vendor_file_is_recorded(repo: Path, tmp_path: Path):
    pre = _git(repo, "rev-parse", "HEAD")
    (repo / "data/gpu_pricing/lambda.json").unlink()
    dest = tmp_path / "q"
    run(repo, dest, pre)
    m = json.loads((dest / "20261224T112705Z-gpu-refresh" / "manifest.json").read_text())
    assert m["deleted_in_failed_run"] == [{"source": "data/gpu_pricing/lambda.json", "status": "deleted"}]


def test_existing_snapshot_quarantine_unchanged():
    """PR #408 script stays backward compatible (still snapshots only)."""
    src = (ROOT / "scripts" / "quarantine_gate_failed_snapshots.py").read_text()
    assert 'SNAPSHOT_REL = Path("data/gpu_pricing/snapshots")' in src
