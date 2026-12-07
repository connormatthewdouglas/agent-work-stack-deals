"""Failed-gate snapshot quarantine: keep newly collected snapshots out of reset/clean/prune."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import quarantine_gate_failed_snapshots as Q  # noqa: E402
import publish_snapshots as PS  # noqa: E402

SNAP = Path("data/gpu_pricing/snapshots")
NOW = datetime(2026, 12, 6, 16, 21, tzinfo=timezone.utc)

def _snap(day: str, extra: dict | None = None) -> str:
    doc = {"schema": "lantern-works-gpu-snapshot/1", "date": day, "note": "test", "rows": []}
    if extra:
        doc.update(extra)
    return json.dumps(doc, indent=2) + "\n"


SAMPLE = _snap("2026-12-06")


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, check=check, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A tiny git repo with one committed snapshot, matching the box collector layout."""
    root = tmp_path / "work"
    root.mkdir()
    (root / SNAP).mkdir(parents=True)
    (root / SNAP / "2026-12-05.json").write_text(_snap("2026-12-05"), encoding="utf-8")
    _git(root, "init")
    _git(root, "config", "user.email", "relay@test")
    _git(root, "config", "user.name", "Relay Test")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "base")
    return root


def test_new_untracked_snapshot_is_copied_with_manifest_and_not_published(repo: Path, tmp_path: Path):
    src = repo / SNAP / "2026-12-06.json"
    src.write_text(SAMPLE, encoding="utf-8")
    pre = _git(repo, "rev-parse", "HEAD").stdout.strip()
    dest = tmp_path / "quarantine"
    run = Q.quarantine(repo, dest, pre=pre, job="lium-collect",
                       reason="hard-gate pytest / feed integrity", log="/tmp/lium.log", now=NOW)
    assert run is not None
    assert run == dest / "20261206T162100Z-lium-collect"
    kept = run / SNAP / "2026-12-06.json"
    assert kept.read_text(encoding="utf-8") == SAMPLE
    assert _sha(kept) == _sha(src)
    man = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    assert man["schema"] == Q.SCHEMA
    assert man["publish"] is False
    assert man["gate_result"] == "failed"
    assert man["job"] == "lium-collect"
    assert man["reason"] == "hard-gate pytest / feed integrity"
    assert man["pre_commit"] == pre
    assert man["quarantined_at"] == "2026-12-06T16:21:00Z"
    assert man["log"] == "/tmp/lium.log"
    assert man["files"] == [{
        "source": "data/gpu_pricing/snapshots/2026-12-06.json",
        "sha256": _sha(src),
        "bytes": src.stat().st_size,
        "quarantine_rel": "data/gpu_pricing/snapshots/2026-12-06.json",
    }]
    # Original is still in the worktree; this script does not publish or delete.
    assert src.is_file()


def test_nothing_to_quarantine_when_tree_matches_pre(repo: Path, tmp_path: Path):
    pre = _git(repo, "rev-parse", "HEAD").stdout.strip()
    assert Q.quarantine(repo, tmp_path / "q", pre=pre, job="lium-collect", reason="x", now=NOW) is None
    assert list((tmp_path / "q").glob("*")) == []


def test_modified_committed_snapshot_is_quarantined(repo: Path, tmp_path: Path):
    path = repo / SNAP / "2026-12-05.json"
    path.write_text(_snap("2026-12-05", {"updated": True}), encoding="utf-8")
    pre = _git(repo, "rev-parse", "HEAD").stdout.strip()
    run = Q.quarantine(repo, tmp_path / "q", pre=pre, job="gpu-refresh", reason="gate", now=NOW)
    assert run is not None
    kept = run / SNAP / "2026-12-05.json"
    assert json.loads(kept.read_text())["updated"] is True
    assert _sha(kept) == _sha(path)


def test_non_snapshot_and_ignored_files_are_skipped(repo: Path, tmp_path: Path):
    (repo / SNAP / "index.json").write_text("{}", encoding="utf-8")
    (repo / SNAP / "notes.txt").write_text("nope", encoding="utf-8")
    (repo / "data" / "other.json").write_text("{}", encoding="utf-8")
    pre = _git(repo, "rev-parse", "HEAD").stdout.strip()
    assert Q.quarantine(repo, tmp_path / "q", pre=pre, job="lium-collect", reason="x", now=NOW) is None


def test_survives_reset_clean_and_public_copy_prune(repo: Path, tmp_path: Path):
    """The Dec 6 failure mode: gate fails, reset+clean delete the source, page build prunes data/snapshots/."""
    src = repo / SNAP / "2026-12-06.json"
    src.write_text(SAMPLE, encoding="utf-8")
    public = repo / "data" / "snapshots"
    public.mkdir(parents=True)
    # A gitignored public copy, as generate/publish_snapshots writes.
    (public / "2026-12-06.json").write_text(SAMPLE, encoding="utf-8")
    (repo / ".gitignore").write_text("data/snapshots/\n", encoding="utf-8")
    pre = _git(repo, "rev-parse", "HEAD").stdout.strip()
    dest = tmp_path / "quarantine"
    run = Q.quarantine(repo, dest, pre=pre, job="lium-collect", reason="hard-gate pytest", now=NOW)
    assert run is not None
    # fail() then resets and cleans (without -x, so the gitignored public copy remains).
    _git(repo, "reset", "--hard", pre)
    _git(repo, "clean", "-fdq")
    assert not src.exists()
    assert (public / "2026-12-06.json").is_file()  # survives clean -fdq
    # Later page build rebuilds public copies from the (now older) source tree and prunes extras.
    PS.write_all(repo, src=repo / SNAP)
    assert not (public / "2026-12-06.json").exists()
    assert (public / "2026-12-05.json").is_file()
    # The outside-worktree quarantine still has the exact bytes.
    kept = run / SNAP / "2026-12-06.json"
    assert kept.read_text(encoding="utf-8") == SAMPLE
    assert _sha(kept) == hashlib.sha256(SAMPLE.encode()).hexdigest()
    assert json.loads((run / "manifest.json").read_text())["publish"] is False


def test_cli_uses_env_dest_and_returns_0(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (repo / SNAP / "2026-12-06.json").write_text(SAMPLE, encoding="utf-8")
    pre = _git(repo, "rev-parse", "HEAD").stdout.strip()
    dest = tmp_path / "from-env"
    monkeypatch.setenv("LW_SNAPSHOT_QUARANTINE", str(dest))
    rc = Q.main(["--root", str(repo), "--pre", pre, "--job", "lium-collect",
                 "--reason", "pytest", "--now", "2026-12-06T16:21:00Z"])
    assert rc == 0
    assert (dest / "20261206T162100Z-lium-collect" / "manifest.json").is_file()


def test_is_snapshot_name():
    assert Q.is_snapshot_name("2026-12-06.json")
    assert not Q.is_snapshot_name("index.json")
    assert not Q.is_snapshot_name("2026-13-01.json")
    assert not Q.is_snapshot_name("2026-12-06.json.bak")
