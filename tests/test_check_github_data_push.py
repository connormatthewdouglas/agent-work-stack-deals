"""36h GitHub data-push watchdog: warn before the 2-day backup restore freshness gate."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from io import BytesIO

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_github_data_push as C  # noqa: E402

NOW = datetime(2026, 12, 6, 19, 34, tzinfo=timezone.utc)  # 7:34 PM ET Dec 6, 2026


def test_threshold_is_36_hours_ahead_of_the_backup_gate():
    assert C.MAX_LAG_HOURS == 36
    assert C.SNAPSHOT_REL == "data/gpu_pricing/snapshots"
    assert C.LABEL == "github-data-push"


def test_fresh_commit_is_quiet():
    last = datetime(2026, 12, 5, 10, 23, tzinfo=timezone.utc)  # ~33h
    assert C.lag_problems(NOW, last_commit=last) == []


def test_commit_older_than_36h_is_a_problem():
    last = datetime(2026, 12, 4, 22, 0, tzinfo=timezone.utc)  # ~45.5h
    probs = C.lag_problems(NOW, last_commit=last)
    assert len(probs) == 1
    assert "45.6h old" in probs[0] or "45.5h old" in probs[0]
    assert "36h" in probs[0]
    assert "2-day backup restore gate" in probs[0]


def test_exactly_36h_is_still_quiet():
    last = NOW.replace(day=5, hour=7, minute=34)  # 36h earlier
    # 7:34 PM ET Dec 6 UTC is 2026-12-07? Wait NOW is 2026-12-06 19:34 UTC.
    last = datetime(2026, 12, 5, 7, 34, tzinfo=timezone.utc)
    assert (NOW - last).total_seconds() / 3600 == 36
    assert C.lag_problems(NOW, last_commit=last) == []
    just_over = datetime(2026, 12, 5, 7, 33, tzinfo=timezone.utc)
    assert C.lag_problems(NOW, last_commit=just_over)


def test_filename_fallback_uses_end_of_utc_day():
    # newest file 2026-12-04: end of day is 2026-12-05 00:00 UTC; at Dec 6 19:34 that is ~43.5h
    probs = C.lag_problems(NOW, last_commit=None, newest_date="2026-12-04")
    assert probs and "2026-12-04.json" in probs[0] and "end of UTC day" in probs[0]
    # newest file 2026-12-05: end of day is 2026-12-06 00:00 UTC; only 19.5h old
    assert C.lag_problems(NOW, last_commit=None, newest_date="2026-12-05") == []


def test_commit_time_is_preferred_over_filename():
    # Filename looks stale, but a commit landed recently (e.g. a restore PR).
    last = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    assert C.lag_problems(NOW, last_commit=last, newest_date="2026-12-04") == []


def test_missing_both_signals_is_a_problem():
    probs = C.lag_problems(NOW, last_commit=None, newest_date=None)
    assert probs and "no snapshot commit or snapshot file" in probs[0]


def test_newest_snapshot_date_from_checkout(tmp_path: Path):
    folder = tmp_path / C.SNAPSHOT_REL
    folder.mkdir(parents=True)
    (folder / "2026-12-04.json").write_text("{}", encoding="utf-8")
    (folder / "2026-12-05.json").write_text("{}", encoding="utf-8")
    (folder / "index.json").write_text("{}", encoding="utf-8")
    assert C.newest_snapshot_date(tmp_path) == "2026-12-05"
    assert C.newest_snapshot_date(tmp_path / "empty") is None


def test_last_commit_from_api_payload():
    payload = [{
        "commit": {
            "author": {"date": "2026-12-04T10:00:00Z"},
            "committer": {"date": "2026-12-04T22:00:00Z"},
        }
    }]
    dt = C.last_commit_from_api_payload(payload)
    assert dt == datetime(2026, 12, 4, 22, 0, tzinfo=timezone.utc)
    assert C.last_commit_from_api_payload([]) is None
    assert C.last_commit_from_api_payload(None) is None


class _Resp:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode()

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_problems_from_github_uses_api_and_reports_stale():
    payload = [{"commit": {"committer": {"date": "2026-12-04T22:00:00Z"}}}]

    def opener(req, timeout=30):
        assert "connormatthewdouglas/agent-work-stack-deals" in req.full_url
        assert "path=data/gpu_pricing/snapshots" in req.full_url
        assert req.get_header("User-agent") or req.headers.get("User-Agent")
        return _Resp(payload)

    probs = C.problems_from_github(NOW, opener=opener)
    assert probs and "36h" in probs[0]


def test_problems_from_github_fresh_and_fetch_error():
    def ok(req, timeout=30):
        return _Resp([{"commit": {"committer": {"date": "2026-12-05T10:23:00Z"}}}])

    assert C.problems_from_github(NOW, opener=ok) == []

    def boom(req, timeout=30):
        raise TimeoutError("network")

    probs = C.problems_from_github(NOW, opener=boom)
    assert len(probs) == 1 and "GitHub API lookup" in probs[0] and "TimeoutError" in probs[0]


def test_dry_run_cli_from_github(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture):
    def ok(req, timeout=30):
        return _Resp([{"commit": {"committer": {"date": "2026-12-05T10:23:00Z"}}}])

    monkeypatch.setattr(C.urllib.request, "urlopen", ok)
    rc = C.main(["--from-github", "--dry-run", "--now", "2026-12-06T19:34:00Z",
                 "--repo", "connormatthewdouglas/agent-work-stack-deals"])
    assert rc == 0
    assert capsys.readouterr().out.strip() == "fresh"


def test_workflow_is_scheduled_and_does_not_touch_actions_settings():
    text = (ROOT / ".github/workflows/github-data-push-watch.yml").read_text(encoding="utf-8")
    assert "cron:" in text and "*/6" in text
    assert "workflow_dispatch" in text
    assert "issues: write" in text
    assert "scripts/check_github_data_push.py" in text
    assert "github-data-push-watch" in text
    # A new workflow file in the repo; do not flip settings on other workflows.
    fresh = (ROOT / ".github/workflows/freshness-watchdog.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch" in fresh
    assert "schedule:" not in fresh
