"""check_latest_scout_import.sh must fetch scout-data even when the checkout has no origin remote, and must fail loudly
when it cannot, instead of silently judging a stale local origin/scout-data ref (Dec 13 feed stall)."""
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_latest_scout_import.sh"


def _git(cwd, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost", *a], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


def _fixture(tmp_path):
    remote = tmp_path / "remote"
    remote.mkdir()
    _git(remote, "init", "-q", "-b", "main")
    (remote / "f").write_text("old")
    _git(remote, "add", "f")
    _git(remote, "commit", "-qm", "old")
    _git(remote, "checkout", "-qb", "scout-data")
    old = _git(remote, "rev-parse", "HEAD")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(remote), str(clone))
    _git(clone, "remote", "remove", "origin")  # box checkout: no origin remote
    _git(clone, "update-ref", "refs/remotes/origin/scout-data", old)
    (remote / "f").write_text("new")
    _git(remote, "commit", "-qam", "new snapshot")
    new = _git(remote, "rev-parse", "HEAD")
    # run only the fetch block of the script
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("# Always fetch scout-data")
    end = text.index('git -C "$ROOT" worktree add')
    block = tmp_path / "block.sh"
    block.write_text("set -eu\nROOT=$(git rev-parse --show-toplevel)\n" + text[start:end]
                     + 'git rev-parse refs/remotes/origin/scout-data\n')
    return clone, remote, old, new, block


def _run(clone, block, **env):
    e = {k: v for k, v in os.environ.items() if not k.startswith(("LANTERN_", "LW_"))}
    e.update(env)
    return subprocess.run(["sh", str(block)], cwd=clone, capture_output=True, text=True, env=e)


def test_no_origin_remote_still_fetches_the_newest_scout_data(tmp_path):
    clone, remote, old, new, block = _fixture(tmp_path)
    r = _run(clone, block, LW_SCOUT_DATA_URL=str(remote))
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == new and new != old


def test_failed_fetch_fails_loudly_and_does_not_use_the_local_ref(tmp_path):
    clone, remote, old, new, block = _fixture(tmp_path)
    r = _run(clone, block, LW_SCOUT_DATA_URL=str(tmp_path / "does-not-exist"))
    assert r.returncode != 0
    assert "scout-data fetch failed" in r.stderr
    assert _git(clone, "rev-parse", "refs/remotes/origin/scout-data") == old


def test_failed_fetch_message_redacts_url_userinfo(tmp_path):
    clone, remote, old, new, block = _fixture(tmp_path)
    url = "https://scoutuser:s3cr3t-placeholder@127.0.0.1:9/connormatthewdouglas/agent-work-stack-deals.git"
    r = _run(clone, block, LW_SCOUT_DATA_URL=url, GIT_TERMINAL_PROMPT="0")
    assert r.returncode != 0
    assert "scout-data fetch failed" in r.stderr
    assert "s3cr3t-placeholder" not in r.stderr and "scoutuser" not in r.stderr
    assert "https://***@127.0.0.1:9/" in r.stderr
