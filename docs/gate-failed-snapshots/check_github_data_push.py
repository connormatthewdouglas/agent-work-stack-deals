#!/usr/bin/env python3
"""Alert when GitHub main has had no new price-history snapshot data for 36 hours.

The box scheduler is the data path; the daily price-history backup runs on GitHub and its
restore-test freshness gate fails when the newest snapshot on main is more than 2 days old
(scripts/restore_price_history.py NEWEST_MAX_LAG_DAYS). This check warns at 36 hours so a
box-to-GitHub stall is visible before that gate goes red.

Does not edit prices. Opens or updates one GitHub issue labeled github-data-push (or closes
it when the lag is back under the bar). --dry-run only prints problems.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SNAPSHOT_REL = "data/gpu_pricing/snapshots"
MAX_LAG_HOURS = 36
ISSUE_TITLE = "GitHub main has no new price-history snapshot for 36 hours"
LABEL = "github-data-push"
DEFAULT_API = "https://api.github.com/repos/{repo}/commits?path={path}&sha=main&per_page=1"
DEFAULT_REPO = "connormatthewdouglas/agent-work-stack-deals"


def _parse(stamp: str | None) -> datetime | None:
    if not isinstance(stamp, str) or not stamp.strip():
        return None
    s = stamp.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def newest_snapshot_date(root: Path) -> str | None:
    """Newest YYYY-MM-DD.json filename in the snapshot directory, or None."""
    folder = root / SNAPSHOT_REL
    if not folder.is_dir():
        return None
    dates: list[str] = []
    for path in folder.iterdir():
        if not path.is_file() or not path.name.endswith(".json"):
            continue
        stem = path.name[: -len(".json")]
        try:
            datetime.strptime(stem, "%Y-%m-%d")
        except ValueError:
            continue
        dates.append(stem)
    return max(dates) if dates else None


def last_snapshot_commit_time(root: Path) -> datetime | None:
    """Committer time of the latest commit that touched the snapshot directory."""
    try:
        raw = subprocess.check_output(
            ["git", "log", "-1", "--format=%cI", "--", SNAPSHOT_REL],
            cwd=root,
            text=True,
        ).strip()
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return None
    return _parse(raw)


def lag_problems(
    now: datetime,
    *,
    last_commit: datetime | None = None,
    newest_date: str | None = None,
    max_lag_hours: float = MAX_LAG_HOURS,
    source: str = "GitHub main",
) -> list[str]:
    """Return problem strings when the last snapshot push is older than max_lag_hours.

    Prefers the last snapshot-directory commit time (actual push). If that is missing,
    falls back to the newest snapshot filename, treated as the end of that UTC day
    (latest moment that day's file could have been written).
    """
    problems: list[str] = []
    lag_from: datetime | None = last_commit
    via = "last commit touching " + SNAPSHOT_REL
    if lag_from is None and newest_date:
        try:
            day = datetime.strptime(newest_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            problems.append(f"{source}: newest snapshot date {newest_date!r} is unreadable")
            return problems
        lag_from = day + timedelta(days=1)  # end of that UTC day
        via = f"newest snapshot file {newest_date}.json (end of UTC day)"
    if lag_from is None:
        problems.append(f"{source}: no snapshot commit or snapshot file found under {SNAPSHOT_REL}")
        return problems
    age_h = (now - lag_from).total_seconds() / 3600
    if age_h > max_lag_hours:
        stamp = lag_from.strftime("%Y-%m-%dT%H:%M:%SZ")
        problems.append(
            f"{source}: last price-history data ({via}) at {stamp} is {age_h:.1f}h old "
            f"(limit {max_lag_hours:g}h; warns before the 2-day backup restore gate)"
        )
    return problems


def problems_from_checkout(root: Path, now: datetime, *, max_lag_hours: float = MAX_LAG_HOURS) -> list[str]:
    return lag_problems(
        now,
        last_commit=last_snapshot_commit_time(root),
        newest_date=newest_snapshot_date(root),
        max_lag_hours=max_lag_hours,
        source="GitHub main checkout",
    )


def github_commits_url(repo: str) -> str:
    return DEFAULT_API.format(repo=repo, path=SNAPSHOT_REL)


def last_commit_from_api_payload(payload: Any) -> datetime | None:
    if not isinstance(payload, list) or not payload:
        return None
    commit = payload[0] if isinstance(payload[0], dict) else None
    if not commit:
        return None
    # Prefer the committer date (when it landed); fall back to author date.
    inner = commit.get("commit") or {}
    for key in ("committer", "author"):
        stamp = (inner.get(key) or {}).get("date")
        dt = _parse(stamp)
        if dt:
            return dt
    return None


def fetch_github_last_commit(
    repo: str,
    *,
    token: str | None = None,
    opener: Any = None,
) -> datetime | None:
    """Latest main commit touching the snapshot dir, via the GitHub API. opener is for tests."""
    url = github_commits_url(repo)
    headers = {
        "User-Agent": "LanternWorks-GitHubDataPushWatch/1",
        "Accept": "application/vnd.github+json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    get = opener or urllib.request.urlopen
    with get(req, timeout=30) as resp:
        raw = resp.read()
    payload = json.loads(raw.decode("utf-8"))
    return last_commit_from_api_payload(payload)


def problems_from_github(
    now: datetime,
    *,
    repo: str = DEFAULT_REPO,
    token: str | None = None,
    opener: Any = None,
    max_lag_hours: float = MAX_LAG_HOURS,
) -> list[str]:
    try:
        last = fetch_github_last_commit(repo, token=token, opener=opener)
    except Exception as e:  # noqa: BLE001
        return [f"GitHub API lookup of latest snapshot commit failed: {type(e).__name__}: {e}"]
    return lag_problems(
        now,
        last_commit=last,
        newest_date=None,
        max_lag_hours=max_lag_hours,
        source=f"GitHub main ({repo})",
    )


def _gh(*args: str) -> str:
    return subprocess.check_output(["gh", *args], text=True).strip()


def publish(repo: str, problems: list[str], run_url: str) -> None:
    try:
        subprocess.check_call([
            "gh", "label", "create", LABEL, "--repo", repo, "--color", "B60205",
            "--description", "GitHub main has no new price-history snapshot for 36 hours",
        ])
    except subprocess.CalledProcessError:
        pass
    body = (
        "Box data jobs did not land a new `data/gpu_pricing/snapshots/` commit on GitHub "
        "main within 36 hours. This is an early warning before the price-history backup "
        "restore-test 2-day freshness gate fails.\n\n"
    )
    body += "\n".join(f"- {p}" for p in problems)
    if run_url:
        body += f"\n\nRun: {run_url}"
    listed = _gh("issue", "list", "-R", repo, "--label", LABEL, "--state", "open",
                 "--json", "number", "-q", ".[0].number // empty")
    if listed:
        subprocess.check_call(["gh", "issue", "comment", listed, "-R", repo, "--body", body])
    else:
        subprocess.check_call(["gh", "issue", "create", "-R", repo, "--title", ISSUE_TITLE,
                               "--label", LABEL, "--body", body])


def close_open(repo: str, run_url: str) -> None:
    listed = _gh("issue", "list", "-R", repo, "--label", LABEL, "--state", "open",
                 "--json", "number", "-q", ".[0].number // empty")
    if not listed:
        return
    subprocess.check_call(["gh", "issue", "comment", listed, "-R", repo, "--body",
                           f"GitHub main has a fresh snapshot push.{(' Run: ' + run_url) if run_url else ''} Closing."])
    subprocess.check_call(["gh", "issue", "close", listed, "-R", repo, "--reason", "completed"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=None, help="checkout of GitHub main (default: repo root)")
    ap.add_argument("--now", default=None, help="ISO time for tests; default is UTC now")
    ap.add_argument("--dry-run", action="store_true", help="print problems, do not open an issue")
    ap.add_argument("--from-github", action="store_true",
                    help="look up the latest snapshot commit via the GitHub API (for the box watchdog)")
    ap.add_argument("--repo", default=None, help="owner/name (default: GH_REPO, GITHUB_REPOSITORY, or the Lantern Works repo)")
    a = ap.parse_args(argv)
    now = _parse(a.now) or datetime.now(timezone.utc)
    repo = a.repo or os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or DEFAULT_REPO
    root = (a.root or Path(__file__).resolve().parents[1]).resolve()
    if a.from_github:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        problems = problems_from_github(now, repo=repo, token=token)
    else:
        problems = problems_from_checkout(root, now)
    print("\n".join(problems) if problems else "fresh")
    if a.dry_run or not repo:
        return 1 if problems else 0
    run_url = os.environ.get("RUN_URL") or ""
    try:
        if problems:
            publish(repo, problems, run_url)
            return 1
        close_open(repo, run_url)
    except Exception as e:  # noqa: BLE001
        print(f"could not update the {LABEL} issue: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
