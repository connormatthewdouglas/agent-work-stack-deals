#!/usr/bin/env python3
"""Read-only publication monitor: Scout collection -> public gpu-prices.json readback.

Adapted from Astra's feed_monitor.py (Astra 6.3 recheck, Dec 25 2026). Compares the Scout
generation id with the live public feed, counts expired positive stock and expired region
entries, flags providers whose latest stock checks all failed, and counts newer Scout
observations of live-feed rows that are not in the published generation.

Advisory only. Exit codes:
  0  the check ran (advisories, if any, are reported but never block an update)
  1  --strict and at least one advisory fired (monitoring jobs only)
  2  invalid input, unreadable file, or transport error (the check itself could not run)

Prints one JSON object on stdout. With --text, also prints a short human-readable summary on
stderr. Never writes files, retries, or changes a feed.

  python3 scripts/check_publication_monitor.py                       # one public GET + box Scout latest if present
  python3 scripts/check_publication_monitor.py --feed gpu-prices.json --scout feed_enriched_v2_latest.json
  python3 scripts/check_publication_monitor.py --strict --text
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import urllib.request

PUBLIC_URL = "https://thelanternworks.com/api/v1/gpu-prices.json"
DEFAULT_SCOUT = "/workspace/lantern-scout/out/feed_enriched_v2_latest.json"
# Same User-Agent as check_public_raw_data.get(). Cloudflare answers the bare default
# Python-urllib User-Agent with HTTP 403 "error code: 1010".
USER_AGENT = "lantern-works-ci"

ADVISORY_EXPIRY = "Check expiry handling on every surface. Rebuild or downgrade affected claims."
ADVISORY_STOCK = "Check latest failed stock attempts separately from historical stock observations."
ADVISORY_NEWER = "Newer observations exist. Compare the publishing job, accepted generation and public readback."
ADVISORY_GENERATION = ("Scout generation differs from the published generation. Compare the publishing job, "
                       "accepted generation and public readback.")


class MonitorInputError(ValueError):
    """Input is missing, malformed, or inconsistent."""


def parse_time(value) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise MonitorInputError(f"missing timestamp: {value!r}")
    try:
        d = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as e:
        raise MonitorInputError(f"bad timestamp {value!r}") from e
    if not d.tzinfo:
        raise MonitorInputError(f"timestamp without a timezone: {value!r}")
    return d.astimezone(timezone.utc)


def _generation_time(gen) -> datetime | None:
    """Scout generation ids start with their UTC stamp, e.g. 20261226T015405Z-ba47aee9."""
    if not isinstance(gen, str) or len(gen) < 16:
        return None
    try:
        return datetime.strptime(gen[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def inspect(doc, now: datetime, scout=None) -> dict:
    if not isinstance(doc, dict):
        raise MonitorInputError("feed is not a JSON object")
    rows = doc.get("rates")
    if not isinstance(rows, list) or not rows:
        raise MonitorInputError("feed has no rates")
    if "feed_updated_at" not in doc:
        raise MonitorInputError("feed has no feed_updated_at")
    published = parse_time(doc["feed_updated_at"])
    if now < published:
        raise MonitorInputError("as-of time is before publication")

    active, expired, unknown_expiry = Counter(), Counter(), Counter()
    regions, check_states = Counter(), defaultdict(Counter)
    for row in rows:
        if not isinstance(row, dict):
            raise MonitorInputError("feed rate is not a JSON object")
        provider = row.get("advertiser") or "unknown"
        av = row.get("availability") or {}
        if not isinstance(av, dict):
            raise MonitorInputError(f"availability is not an object for {provider}")
        until = av.get("availability_expires_at")
        if av.get("in_stock") is True:
            bucket = unknown_expiry if not until else (active if parse_time(until) > now else expired)
            bucket[provider] += 1
        for region in av.get("available_regions_detail") or []:
            if not isinstance(region, dict):
                continue
            expiry = region.get("availability_expires_at")
            if expiry and parse_time(expiry) <= now:
                regions[provider] += 1
        check_states[provider][row.get("stock_check_outcome") or "missing"] += 1

    flagged = {p: dict(s) for p, s in check_states.items() if s["failed"] and not s["ok"]}
    advisories = []
    if expired or regions or unknown_expiry:
        advisories.append({"code": "expired_evidence", "message": ADVISORY_EXPIRY})
    if flagged:
        advisories.append({"code": "stock_checks_failed", "message": ADVISORY_STOCK})

    result = {
        "generation_id": doc.get("generation_id"),
        "published": doc["feed_updated_at"],
        "evaluated_at": now.isoformat(),
        "rows": len(rows),
        "positive_before_expiry_filter": sum(active.values()) + sum(expired.values()) + sum(unknown_expiry.values()),
        "positive_unexpired_by_vendor": dict(active),
        "positive_expired_by_vendor": dict(expired),
        "positive_missing_expiry": dict(unknown_expiry),
        "expired_region_entries_by_vendor": dict(regions),
        "stock_failures_without_success_by_vendor": flagged,
        "price_checks_failed": dict(Counter(r["advertiser"] for r in rows
                                            if r.get("price_check_outcome") == "failed" and r.get("advertiser"))),
        "price_request_ids_missing": sum(not r.get("price_check_request_id") for r in rows),
    }

    if scout is not None:
        if not isinstance(scout, dict) or not isinstance(scout.get("rows"), list):
            raise MonitorInputError("scout file has no rows list")
        scout_gen = scout.get("generation_id")
        new = []
        for r in scout["rows"]:
            if not isinstance(r, dict):
                continue
            checked = r.get("availability_checked_at")
            if r.get("in_live_feed") and checked and published < parse_time(checked) <= now:
                new.append(r)
        match = scout_gen is not None and scout_gen == doc.get("generation_id")
        scout_time = _generation_time(scout_gen)
        result["scout_generation"] = scout_gen
        result["scout_generation_at"] = scout_time.isoformat() if scout_time else None
        result["generation_match"] = match
        result["scout_live_rows_checked_after_publication"] = len(new)
        result["scout_live_rows_checked_after_publication_by_vendor"] = dict(
            Counter(r.get("vendor") or "unknown" for r in new))
        if not match and new:
            advisories.append({"code": "newer_unpublished_observations", "message": ADVISORY_NEWER})
        elif not match:
            advisories.append({"code": "generation_mismatch", "message": ADVISORY_GENERATION})
    else:
        result["scout_generation"] = None
        result["generation_match"] = None

    result["advisories"] = advisories
    result["alerts"] = [a["message"] for a in advisories]  # same list Astra's script prints
    result["status"] = "ADVISORY" if advisories else "OK"
    result["advisory_only"] = True
    return result


def fetch_public(url: str, timeout: float = 25, fetch=urllib.request.urlopen) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json",
                                               "Cache-Control": "no-cache"})
    with fetch(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _read_json(path: Path):
    try:
        return json.loads(Path(path).read_bytes())
    except FileNotFoundError as e:
        raise MonitorInputError(f"file not found: {path}") from e
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise MonitorInputError(f"unreadable JSON {path}: {type(e).__name__}: {e}") from e


def resolve_scout(arg: str | None, no_scout: bool) -> Path | None:
    if no_scout:
        return None
    if arg:
        return Path(arg)
    env = os.environ.get("LW_SCOUT_FEED")
    if env:
        return Path(env)
    default = Path(DEFAULT_SCOUT)
    return default if default.is_file() else None


def summary_lines(result: dict) -> list[str]:
    if result.get("status") == "ERROR":
        return [f"PUBLICATION_MONITOR ERROR: {result.get('error')}"]
    lines = [f"PUBLICATION_MONITOR {result['status']} (advisory only): public generation "
             f"{result.get('generation_id')} published {result.get('published')}, {result.get('rows')} rows"]
    if result.get("scout_generation") is not None:
        lines.append(f"  scout generation {result['scout_generation']} "
                     f"({'matches' if result.get('generation_match') else 'differs from'} public); "
                     f"{result.get('scout_live_rows_checked_after_publication', 0)} live-feed Scout rows checked after publication")
    else:
        lines.append("  scout comparison skipped (no Scout file)")
    if result.get("positive_expired_by_vendor"):
        lines.append(f"  expired positive stock by vendor: {json.dumps(result['positive_expired_by_vendor'], sort_keys=True)}")
    if result.get("expired_region_entries_by_vendor"):
        lines.append(f"  expired region entries by vendor: {json.dumps(result['expired_region_entries_by_vendor'], sort_keys=True)}")
    if result.get("price_checks_failed"):
        lines.append(f"  failed price checks by vendor: {json.dumps(result['price_checks_failed'], sort_keys=True)}")
    if result.get("stock_failures_without_success_by_vendor"):
        lines.append("  stock checks failed with no success: "
                     + ", ".join(sorted(result["stock_failures_without_success_by_vendor"])))
    for a in result.get("advisories", []):
        lines.append(f"  advisory [{a['code']}]: {a['message']}")
    return lines


def main(argv: list[str] | None = None, fetch=urllib.request.urlopen) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--feed", type=Path, help="Local gpu-prices.json. Default makes one public GET.")
    parser.add_argument("--url", default=None,
                        help=f"Public feed URL (default $LW_PUBLIC_FEED or {PUBLIC_URL}).")
    scout_group = parser.add_mutually_exclusive_group()
    scout_group.add_argument("--scout", help="Local feed_enriched_v2_latest.json "
                             f"(default $LW_SCOUT_FEED, else {DEFAULT_SCOUT} when it exists).")
    scout_group.add_argument("--no-scout", action="store_true", help="Skip the Scout comparison.")
    parser.add_argument("--at", help="ISO timestamp with zone. Default is current UTC.")
    parser.add_argument("--strict", action="store_true",
                        help="Exit 1 if an advisory fires. Use on a monitoring job only.")
    parser.add_argument("--text", action="store_true", help="Also print a human-readable summary on stderr.")
    a = parser.parse_args(argv)

    source = str(a.feed) if a.feed else (a.url or os.environ.get("LW_PUBLIC_FEED") or PUBLIC_URL)
    scout_path = resolve_scout(a.scout, a.no_scout)
    try:
        now = parse_time(a.at) if a.at else datetime.now(timezone.utc)
        if a.feed:
            data = _read_json(a.feed)
        else:
            try:
                data = fetch_public(source, fetch=fetch)
            except MonitorInputError:
                raise
            except Exception as e:  # noqa: BLE001 - transport or decode failure: the check could not run
                code = getattr(e, "code", None)
                raise MonitorInputError(f"public feed unreadable: {type(e).__name__}"
                                        f"{f' HTTP {code}' if code else ''}: {e}") from e
        scout = _read_json(scout_path) if scout_path is not None else None
        result = inspect(data, now, scout)
        result["source"] = source
        result["scout_source"] = str(scout_path) if scout_path is not None else None
        code = 1 if a.strict and result["advisories"] else 0
    except MonitorInputError as e:
        result = {"status": "ERROR", "advisory_only": True, "error": str(e), "source": source,
                  "scout_source": str(scout_path) if scout_path is not None else None}
        code = 2
    print(json.dumps(result, indent=2, sort_keys=True))
    if a.text:
        print("\n".join(summary_lines(result)), file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
