"""MRML-14 (Bjorn, 2026-12-07): the box is the only writer of GitHub main.

No GitHub Actions workflow may commit or push to main. The data workflows are check-only (checks and alerts stay);
the only workflow that pushes anything is verda-daily-recite.yml, which pushes a dated scout/verda-daily-recite-* branch
and never main. The guard is structural (permissions and steps), not an env toggle that could be flipped.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WF = ROOT / ".github" / "workflows"
CHECK_ONLY = ("gpu-refresh.yml", "lium-collect.yml", "scout-import.yml", "site-stats.yml")
BRANCH_ONLY = {"verda-daily-recite.yml"}  # dated branch push, never main (see test_recite_verda_prices.py)
FORBIDDEN_EVERYWHERE = (
    "rebase_push_main", "git-auto-commit", "HEAD:main", "HEAD:refs/heads/main", "push origin main", "--force", "force-with-lease",
)


def _text(name: str) -> str:
    return (WF / name).read_text(encoding="utf-8")


def _perms(doc: dict) -> list[dict]:
    out = [doc.get("permissions") or {}]
    for job in (doc.get("jobs") or {}).values():
        if isinstance(job, dict) and "permissions" in job:
            out.append(job["permissions"] or {})
    return out


def test_no_workflow_can_write_main():
    for path in sorted(WF.glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        for bad in FORBIDDEN_EVERYWHERE:
            assert bad not in text, f"{path.name}: {bad}"
        if path.name in BRANCH_ONLY:
            continue
        assert not re.search(r"\bgit push\b", text), f"{path.name}: git push"
        for perms in _perms(yaml.safe_load(text)):
            assert perms.get("contents") != "write", f"{path.name}: contents: write"


def test_check_only_workflows_are_read_only_and_never_commit_or_dispatch():
    for name in CHECK_ONLY:
        text = _text(name)
        doc = yaml.safe_load(text)
        for perms in _perms(doc):
            assert perms.get("contents") == "read", name
            assert perms.get("actions") != "write", name
        for forbidden in ("git commit", "git push", "git rebase", "git config user", "gh workflow run", "dispatch_deploy_after_push"):
            assert forbidden not in text, f"{name}: {forbidden}"
        assert "check-only" in text.lower(), name


def test_check_only_workflows_keep_their_gates_and_alerts():
    assert "check_gpu_changes.py" in _text("gpu-refresh.yml") and "pytest" in _text("gpu-refresh.yml")
    assert 'pipeline_issue.sh "GPU price refresh"' in _text("gpu-refresh.yml")
    lium = _text("lium-collect.yml")
    assert "validate_feed.py" in lium and "pytest" in lium and "collect_lium.py" in lium
    si = _text("scout-import.yml")
    assert 'pipeline_issue.sh "Scout import"' in si and "pytest" in si and "import_scout_availability.py" in si
    assert "site_stats.py" in _text("site-stats.yml")


def test_verda_only_pushes_a_dated_branch_and_validate_and_deploy_is_read_only():
    v = _text("verda-daily-recite.yml")
    assert 'git push -u origin "$BRANCH"' in v and "scout/verda-daily-recite-" in v
    vd = yaml.safe_load(_text("validate-and-deploy.yml"))
    assert vd["permissions"]["contents"] == "read" and all(p.get("contents") in (None, "read") for p in _perms(vd))
    assert yaml.safe_load(_text("price-history-backup.yml"))["permissions"] == {"contents": "read"}
