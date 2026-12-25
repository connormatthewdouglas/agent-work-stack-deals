#!/usr/bin/env python3
"""Publication age + eligible coverage, with a coverage forecast (Recovery step 5, Dec 24 QA handoff).

A frozen published feed can still list 271 rows: on Dec 18 a rebuild from the same inputs kept
only 24 eligible rates. This check looks at the rows themselves.

Eligible coverage at a clock T counts published `rates` whose price is still inside its hold
window at T, using exact raw elapsed time (not the rounded data_age_hours):
  * ordinary (daily) and batch rows: age <= 48 h, age from verified_at, falling back to checked_at
  * manual snapshot rows (price_check == "manual snapshot"): age <= 7 days
Rows with no parseable timestamp are not eligible.

Forecast: eligible coverage at T+6h, T+12h and T+24h plus the first second below the alert
floor assuming no new refresh lands. Future price and publication timestamps page immediately.
With --baseline, estimate the next integrity floor using the same default ratio and minimum.

Status:
  PAGE  current eligible coverage < floor (minimum 135 by default), or zero eligible offers, or publication age >= 24 h
        (two missed daily publication windows), or the feed cannot be read/parsed
  WARN  publication age > 12 h, or forecast coverage at +6h/+12h/+24h < floor
  OK    otherwise
Exit codes: OK 0, WARN 1, PAGE 2. Prints one JSON object. Read-only; never edits data.

This is an alert, not a gate: it does not change the integrity floor or any release check.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

FLOOR = 135  # Minimum alert threshold, independent of the release gate.
HOLD_HOURS = 48
MANUAL_DAYS = 7
WARN_PUB_AGE_H = 12
PAGE_PUB_AGE_H = 24
HORIZONS_H = (6, 12, 24)
DEFAULT_URL = "https://thelanternworks.com/api/v1/gpu-prices.json"
EXIT = {"OK": 0, "WARN": 1, "PAGE": 2}
LABEL = "feed-coverage-watch"
ISSUE_TITLE = "Feed coverage watch: publication age or eligible coverage needs attention"
DEFAULT_REPO = "connormatthewdouglas/agent-work-stack-deals"


def parse_ts(v) -> datetime | None:
    if not isinstance(v, str) or not v.strip():
        return None
    s = v.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def row_time(r: dict) -> datetime | None:
    for k in ("verified_at", "checked_at"):
        t = parse_ts(r.get(k))
        if t is not None:
            return t
    return None


def is_manual(r: dict) -> bool:
    return r.get("price_check") == "manual snapshot"


def eligible(r: dict, at: datetime) -> bool:
    t = row_time(r)
    if t is None:
        return False
    age = at - t
    if age < timedelta(0):
        return False
    if is_manual(r):
        return age <= timedelta(days=MANUAL_DAYS)
    return age <= timedelta(hours=HOLD_HOURS)


def eligible_count(rates: list, at: datetime) -> int:
    return sum(1 for r in rates if isinstance(r, dict) and eligible(r, at))


def first_below(rates: list, now: datetime, floor: int) -> str | None:
    """First whole UTC second below floor in the absence of new observations."""
    alive = [row_time(r) + (timedelta(days=MANUAL_DAYS) if is_manual(r) else timedelta(hours=HOLD_HOURS))
             for r in rates if isinstance(r, dict) and eligible(r, now)]
    if floor < 1:
        return None
    breach = now if len(alive) < floor else sorted(alive)[-floor] + timedelta(seconds=1)
    return breach.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def monitor_floor(baseline: dict, configured: int) -> int:
    # Main is a proxy for PRE. Never relax the configured alert on a smaller checkout.
    if __package__:
        from .vendor_isolation import DEFAULT_MIN_RATES, DEFAULT_MIN_RATIO
    else:
        from vendor_isolation import DEFAULT_MIN_RATES, DEFAULT_MIN_RATIO
    rows = baseline.get("rates")
    if not isinstance(rows, list) or not rows:
        raise ValueError("baseline needs a nonempty rates list")
    return max(configured, DEFAULT_MIN_RATES, int(len(rows) * DEFAULT_MIN_RATIO))


def evaluate(feed: dict, now: datetime, *, floor: int = FLOOR, source: str = "") -> dict:
    rates = feed.get("rates") if isinstance(feed, dict) else None
    if not isinstance(rates, list):
        return {"status": "PAGE", "reasons": ["feed has no rates list"], "source": source}
    fu = parse_ts(feed.get("feed_updated_at"))
    pub_age_h = None if fu is None else round((now - fu).total_seconds() / 3600, 3)
    current = eligible_count(rates, now)
    forecast = {f"+{h}h": eligible_count(rates, now + timedelta(hours=h)) for h in HORIZONS_H}
    page, warn = [], []
    if fu is None:
        page.append("feed_updated_at missing or unparseable")
    elif pub_age_h is not None and pub_age_h >= PAGE_PUB_AGE_H:
        page.append(f"publication age {pub_age_h:.1f}h >= {PAGE_PUB_AGE_H}h (two missed daily publication windows)")
    elif pub_age_h is not None and pub_age_h > WARN_PUB_AGE_H:
        warn.append(f"publication age {pub_age_h:.1f}h > {WARN_PUB_AGE_H}h")
    if fu is not None and fu > now:
        page.append("future publication time")
    future = sum(1 for r in rates if isinstance(r, dict) and row_time(r) and row_time(r) > now)
    if future:
        page.append(f"{future} future price observations")
    if current == 0:
        page.append("zero eligible offers")
    elif current < floor:
        page.append(f"eligible coverage {current} < floor {floor}")
    for k, v in forecast.items():
        if v < floor and current >= floor:
            warn.append(f"forecast eligible coverage at {k} is {v} < floor {floor} if no new refresh lands")
    status = "PAGE" if page else ("WARN" if warn else "OK")
    by_kind: dict[str, int] = {}
    for r in rates:
        if isinstance(r, dict) and eligible(r, now):
            k = "manual snapshot" if is_manual(r) else ("batch" if r.get("price_check") == "batch" else "daily")
            by_kind[k] = by_kind.get(k, 0) + 1
    return {
        "status": status,
        "source": source,
        "now": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "feed_updated_at": feed.get("feed_updated_at"),
        "publication_age_hours": pub_age_h,
        "published_rows": len(rates),
        "eligible_coverage": current,
        "eligible_by_kind": dict(sorted(by_kind.items())),
        "forecast_eligible_coverage": forecast,
        "floor": floor,
        "first_below_floor_utc_without_refresh": first_below(rates, now, floor),
        "reasons": page + warn,
    }


def load_url(url: str, timeout: float = 30) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "LanternWorksFeedCoverageWatch/1", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - https feed
        return json.loads(resp.read().decode("utf-8"))


def _gh(*args: str) -> str:
    return subprocess.check_output(["gh", *args], text=True).strip()


def _open_issue(repo: str) -> str:
    return _gh("issue", "list", "-R", repo, "--label", LABEL, "--state", "open",
               "--json", "number", "-q", ".[0].number // empty")


def sync_issue(repo: str, result: dict, run_url: str = "") -> None:
    """Keep one open issue labelled feed-coverage-watch while WARN/PAGE; comment + close on OK."""
    status = result["status"]
    listed = _open_issue(repo)
    if status == "OK":
        if listed:
            subprocess.check_call(["gh", "issue", "comment", listed, "-R", repo, "--body",
                                   f"Recovered: publication and eligible coverage are OK again."
                                   f"{(' Run: ' + run_url) if run_url else ''} Closing."])
            subprocess.check_call(["gh", "issue", "close", listed, "-R", repo, "--reason", "completed"])
        return
    try:
        subprocess.check_call(["gh", "label", "create", LABEL, "--repo", repo, "--color", "D93F0B",
                               "--description", "Live feed publication age / eligible coverage alert"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        pass
    lines = [f"**{status}**: live feed publication age / eligible coverage check.", ""]
    lines += [f"- {r}" for r in result.get("reasons", [])]
    lines += ["", "```json", json.dumps(result, indent=2, sort_keys=True), "```"]
    if run_url:
        lines += ["", f"Run: {run_url}"]
    body = "\n".join(lines)
    if listed:
        subprocess.check_call(["gh", "issue", "comment", listed, "-R", repo, "--body", body])
    else:
        subprocess.check_call(["gh", "issue", "create", "-R", repo, "--title", ISSUE_TITLE,
                               "--label", LABEL, "--body", body])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--from-local", default=None, help="path to a gpu-prices.json")
    src.add_argument("--from-url", default=None, help=f"feed URL (e.g. {DEFAULT_URL})")
    ap.add_argument("--now", default=None, help="ISO UTC clock for deterministic checks")
    ap.add_argument("--baseline", help="previous good feed or main checkout to estimate the next integrity floor")
    ap.add_argument("--floor", type=int, default=FLOOR)
    ap.add_argument("--github-output", default=None, help="append status=<...> to this file (GITHUB_OUTPUT)")
    ap.add_argument("--sync-issue", action="store_true", help="open/comment/close the single feed-coverage-watch issue")
    ap.add_argument("--repo", default=None, help="owner/name for --sync-issue")
    a = ap.parse_args(argv)
    now = parse_ts(a.now) if a.now else datetime.now(timezone.utc)
    if now is None:
        print(json.dumps({"status": "PAGE", "reasons": [f"bad --now {a.now}"]}))
        return 2
    source = a.from_url or a.from_local or "api/v1/gpu-prices.json"
    try:
        if a.from_url:
            feed = load_url(a.from_url)
        else:
            with open(a.from_local or "api/v1/gpu-prices.json", encoding="utf-8") as f:
                feed = json.load(f)
        floor = a.floor
        if a.baseline:
            with open(a.baseline, encoding="utf-8") as f:
                floor = monitor_floor(json.load(f), floor)
        result = evaluate(feed, now, floor=floor, source=source)
    except Exception as e:  # noqa: BLE001 - unreadable feed is itself a page
        result = {"status": "PAGE", "source": source, "reasons": [f"feed unreadable: {type(e).__name__}: {e}"]}
    print(json.dumps(result, indent=2, sort_keys=True))
    if a.github_output:
        with open(a.github_output, "a", encoding="utf-8") as f:
            f.write(f"status={result['status']}\n")
    if a.sync_issue:
        repo = a.repo or os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or DEFAULT_REPO
        try:
            sync_issue(repo, result, os.environ.get("RUN_URL", ""))
        except Exception as e:  # noqa: BLE001
            print(f"could not update the {LABEL} issue: {type(e).__name__}: {e}", file=sys.stderr)
            return max(1, EXIT[result["status"]])
    return EXIT[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
