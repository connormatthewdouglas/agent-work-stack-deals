"""P91 (marxsignal, Colony 3e257156): one provider-wide outage record instead of N separate attempt_failed rows.

A provider_outages[] entry is emitted only when every probed row for that provider and exact tier
(the existing cloud grouping, e.g. RunPod 'On-demand (Community Cloud)') is unusable in the same
read window with the same failure reason. Never-attempted rows are not probed and are ignored.
Individual rates keep their attempt_failed and P87 fields; nothing is hidden or deduped away.

since is the first failed read in the current run of this outage, taken from real availability
history when a transition is visible; otherwise null with a reason. last_usable_read_at is the
newest usable read among all rows in that provider+tier (including unprobed), or null.
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .check_receipt import outage_receipt_fields
from .stock_age import _parse_ts
from .stock_read_state import ATTEMPT_FAILED, IN_STOCK, NEVER_ATTEMPTED, OUT_OF_STOCK

# Same bound as a stock claim lifetime: attempts farther apart than this are not one read window.
_WINDOW_HOURS = 8.0
_MIN_AFFECTED = 2

ROW_REF_KEY = "provider_outage_ref"
FEED_KEY = "provider_outages"
PARTIAL_FEED_KEY = "provider_partial_outages"  # P96: some probed rows failed, others usable
PARTIAL_STATUS = "partial_outage"

_SINCE_BEFORE_HISTORY = "failure_run_starts_before_recorded_history"
_SINCE_NO_HISTORY = "availability_history_not_available"
_SINCE_NOT_VISIBLE = "failure_not_visible_in_committed_history"
_SINCE_AFTER_ATTEMPT = "since_after_last_attempt_at"
_USABLE_NONE = "no_usable_read_recorded"
# P97 contiguity
_CONTIG_NOT_CHECKED = "availability_history_not_checked"
_CONTIG_NO_HISTORY = "availability_history_not_available"
_CONTIG_BEFORE_HISTORY = "failure_window_starts_before_recorded_history"
_NO_LAST_KNOWN = "no_last_known_stock_recorded"


def _z(raw) -> str | None:
    ts = _parse_ts(raw) if isinstance(raw, str) else raw if isinstance(raw, datetime) else None
    if ts is None:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hours(a: datetime, b: datetime) -> float:
    return abs((a - b).total_seconds()) / 3600.0


def _provider(row: dict) -> str:
    return (row.get("advertiser") or row.get("vendor") or "").strip()


def _tier(row: dict) -> str:
    return (row.get("tier") or "").strip()


def _repo_root() -> Path:
    """Repo root containing data/gpu_availability/latest.json. Tests may monkeypatch this."""
    return Path(__file__).resolve().parents[1]


def group_key(row: dict) -> tuple[str, str]:
    return (_provider(row), _tier(row))


def outage_id(provider: str, tier: str) -> str:
    return f"{provider}|{tier}"


def rate_key(row: dict) -> str:
    from .gpu_history import series_key
    return series_key(_provider(row), row.get("gpu"), row.get("tier"), row.get("vram_gb"), row.get("gpu_count") or 1)


def _attempt_ts(row: dict) -> datetime | None:
    av = row.get("availability") if isinstance(row.get("availability"), dict) else {}
    # Stock-attempt time only: last_attempt_at or availability.checked_at. Price-row checked_at is not a stock read.
    for raw in (row.get("last_attempt_at"), av.get("checked_at")):
        ts = _parse_ts(raw) if isinstance(raw, str) else None
        if ts:
            return ts
    return None


def _is_probed(row: dict) -> bool:
    return row.get("stock_read_outcome") not in (None, NEVER_ATTEMPTED)


def _is_failed(row: dict) -> bool:
    return row.get("stock_read_outcome") == ATTEMPT_FAILED and isinstance(row.get("stock_read_outcome_reason"), str) and row["stock_read_outcome_reason"].strip()


def _hist_check_ts(row: dict):
    return _parse_ts(row.get("availability_checked_at") or row.get("checked_at")
                     or (row.get("availability") or {}).get("checked_at"))


def _contiguity_fields(provider: str, tier: str, probed: list[dict], attempts: list, history: list | None) -> dict:
    """P97: were the failures of this outage contiguous, i.e. did no row of this provider+tier read usable
    strictly between the first and the last failed attempt? Display only; membership, ids and refs are unchanged.

    Evidence is the committed availability history (snapshots) plus each affected row's own last_usable_read_at.
    failures_contiguous is null with a reason when it cannot be decided; never a guessed true."""
    lo, hi = min(attempts), max(attempts)
    out = {"first_failure_at": _z(lo), "last_failed_attempt_at": _z(hi)}

    def res(flag, reason, at=None, key=None):
        return {**out, "failures_contiguous": flag, "failures_contiguous_null_reason": reason,
                "intervening_success_at": at, "intervening_success_key": key}

    if lo == hi:
        return res(True, None)
    # the affected rows' own last usable read, when it falls inside the interval
    best = None
    for r in probed:
        ts = _parse_ts(r["last_usable_read_at"]) if isinstance(r.get("last_usable_read_at"), str) else None
        if ts and lo < ts < hi and (best is None or ts > best[0]):
            best = (ts, rate_key(r))
    skipped = history is not None and not history  # history=[] is the membership-only pass: no git walk
    if history is None:
        history = load_availability_history()
    if not history:
        if best:
            return res(False, None, _z(best[0]), best[1])
        return res(None, _CONTIG_NOT_CHECKED if skipped else _CONTIG_NO_HISTORY)
    earliest = None
    for _stamp, rows in history:
        for r in _group_rows(rows, provider, tier):
            ts = _hist_check_ts(r)
            if ts is None:
                continue
            if earliest is None or ts < earliest:
                earliest = ts
            if lo < ts < hi and _row_state(r)[0] == "usable" and (best is None or ts > best[0]):
                best = (ts, rate_key(r))
    if best:
        return res(False, None, _z(best[0]), best[1])
    if earliest is None:
        return res(None, _CONTIG_NO_HISTORY)
    if earliest > lo:
        return res(None, _CONTIG_BEFORE_HISTORY)
    return res(True, None)
def _is_usable(row: dict) -> bool:
    return row.get("stock_read_outcome") in (IN_STOCK, OUT_OF_STOCK)


def _row_counts(rows: list[dict]) -> dict:
    """P96: how many rows of this provider+tier were never probed, probed, failed or usable. Counts rows, as published."""
    probed = [r for r in rows if _is_probed(r)]
    return {
        "rows_n": len(rows),
        "probed_rows_n": len(probed),
        "failed_rows_n": sum(1 for r in probed if _is_failed(r)),
        "usable_rows_n": sum(1 for r in probed if _is_usable(r)),
        "unprobed_rows_n": len(rows) - len(probed),
    }


def _affected_last_known(rows: list[dict]) -> list[dict]:
    """P96: last good stock value and its age beside each failed row, copied from the row's own P87 fields.

    Nothing is computed or filled in: a row with no last_known_stock gives null with the row's own reason."""
    out = []
    for r in sorted(rows, key=rate_key):
        has = r.get("last_known_stock") is not None
        reason = None if has else (r.get("last_known_stock_reason") or _NO_LAST_KNOWN)
        out.append({
            "key": rate_key(r),
            "last_known_stock": r.get("last_known_stock") if has else None,
            "last_known_stock_read_at": r.get("last_known_stock_read_at") if has else None,
            "last_known_stock_age_hours": r.get("last_known_stock_age_hours") if has else None,
            "last_known_stock_stale": r.get("last_known_stock_stale") if has else None,
            "last_known_stock_null_reason": reason,
        })
    return out


def detect_outages(rates: list | None, history: list | None = None) -> list[dict]:
    """Return provider_outages records for a rates list. history is optional [(stamp, rows), ...] oldest first."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for r in rates or []:
        if not isinstance(r, dict) or not _provider(r) or not _tier(r):
            continue
        groups.setdefault(group_key(r), []).append(r)
    out = []
    for (provider, tier), rows in sorted(groups.items()):
        rec = _outage_for_group(provider, tier, rows, history)
        if rec:
            out.append(rec)
    return out


def _outage_for_group(provider: str, tier: str, rows: list[dict], history: list | None) -> dict | None:
    probed = [r for r in rows if _is_probed(r)]
    if not probed or not all(_is_failed(r) for r in probed):
        return None
    keys = sorted({rate_key(r) for r in probed})
    if len(keys) < _MIN_AFFECTED:
        return None
    reasons = {r["stock_read_outcome_reason"] for r in probed}
    if len(reasons) != 1:
        return None
    reason = reasons.pop()
    attempts = [_attempt_ts(r) for r in probed]
    if any(t is None for t in attempts):
        return None
    if _hours(max(attempts), min(attempts)) > _WINDOW_HOURS:
        return None
    usable = [_parse_ts(r["last_usable_read_at"]) for r in rows if isinstance(r.get("last_usable_read_at"), str) and _parse_ts(r.get("last_usable_read_at"))]
    last_usable = _z(max(usable)) if usable else None
    since, since_reason = _since_for_group(provider, tier, reason, history)
    last_attempt = _z(max(attempts))
    # B1: a since later than this group's last attempt is not a first failed read.
    if since and last_attempt:
        st, at = _parse_ts(since), _parse_ts(last_attempt)
        if st and at and st > at:
            since, since_reason = None, _SINCE_AFTER_ATTEMPT
    contig = _contiguity_fields(provider, tier, probed, attempts, history)  # P97
    return {
        "id": outage_id(provider, tier),
        "provider": provider,
        "tier": tier,
        "reason": reason,
        "affected_keys": keys,
        "affected_count": len(keys),
        "since": since,
        "since_null_reason": since_reason,
        "last_attempt_at": last_attempt,
        "last_usable_read_at": last_usable,
        "last_usable_read_at_null_reason": None if last_usable else _USABLE_NONE,
        **contig,
        "status": "full_outage",  # P96
        **_row_counts(rows),  # P96: probed_rows_n / failed_rows_n / unprobed_rows_n of the whole provider+tier
        "affected_last_known": _affected_last_known(probed),  # P96
        **outage_receipt_fields(probed),  # P95: stock_check_* receipt of the failed attempt (id null until the collector records it)
    }


def detect_partial_outages(rates: list | None, history: list | None = ()) -> list[dict]:
    """P96: partial provider outage records. Display only; rows, refs and provider_outages[] are not changed.

    One record per provider+tier+failure reason when at least _MIN_AFFECTED probed rows failed with that same
    reason inside one read window while at least one other probed row read usable (so it is not a full outage).
    Counts are the published rows' own states; a silent tier is never read as healthy.

    P97: each record also carries the contiguity fields, computed over the failed attempts of that reason against
    every probed row of the provider+tier (a usable read of any of them strictly between the first and last failure
    breaks contiguity). history follows detect_outages: a list is used as given, None walks the committed snapshots,
    and the default () is the membership-only pass (no git walk; contiguity null, availability_history_not_checked)."""
    if history == ():
        history = []
    groups: dict[tuple[str, str], list[dict]] = {}
    for r in rates or []:
        if not isinstance(r, dict) or not _provider(r) or not _tier(r):
            continue
        groups.setdefault(group_key(r), []).append(r)
    out = []
    for (provider, tier), rows in sorted(groups.items()):
        if not any(_is_usable(r) for r in rows if _is_probed(r)):
            continue
        by_reason: dict[str, list[dict]] = {}
        for r in rows:
            if _is_probed(r) and _is_failed(r):
                by_reason.setdefault(r["stock_read_outcome_reason"], []).append(r)
        for reason, failed in sorted(by_reason.items()):
            keys = sorted({rate_key(r) for r in failed})
            attempts = [_attempt_ts(r) for r in failed]
            if len(keys) < _MIN_AFFECTED or any(t is None for t in attempts) or _hours(max(attempts), min(attempts)) > _WINDOW_HOURS:
                continue
            usable = [_parse_ts(r["last_usable_read_at"]) for r in rows if isinstance(r.get("last_usable_read_at"), str) and _parse_ts(r.get("last_usable_read_at"))]
            last_usable = _z(max(usable)) if usable else None
            out.append({
                "id": f"{outage_id(provider, tier)}|partial|{reason}",
                "status": PARTIAL_STATUS,
                "provider": provider,
                "tier": tier,
                "reason": reason,
                "affected_keys": keys,
                "affected_count": len(keys),
                **_row_counts(rows),
                "last_attempt_at": _z(max(attempts)),
                "last_usable_read_at": last_usable,
                "last_usable_read_at_null_reason": None if last_usable else _USABLE_NONE,
                "affected_last_known": _affected_last_known(failed),
                **_contiguity_fields(provider, tier, [r for r in rows if _is_probed(r)], attempts, history),  # P97
                **outage_receipt_fields(failed),
            })
    return out


def _row_state(row: dict) -> tuple[str, str | None]:
    """Return (probed-state, reason) for a feed rate or a latest.json availability row."""
    if row.get("stock_read_outcome") is not None:
        if not _is_probed(row):
            return "unprobed", None
        if _is_failed(row):
            return "failed", row.get("stock_read_outcome_reason")
        return "usable", None
    why = _historical_reason(row)
    in_stock = row.get("in_stock")
    probed = bool(row.get("availability_checked_at") or row.get("availability_reason") or row.get("availability_source"))
    if not probed:
        return "unprobed", None
    if why in (None, "in_stock", "out_of_stock") and isinstance(in_stock, bool):
        return "usable", None
    if why:
        return "failed", why
    if isinstance(in_stock, bool):
        return "usable", None
    return "failed", why


def _group_rows(rows: list, provider: str, tier: str) -> list[dict]:
    return [r for r in rows if isinstance(r, dict) and _provider(r) == provider and _tier(r) == tier]


def _group_stamp(rows: list, provider: str, tier: str) -> str | None:
    """Newest availability check among probed rows in this provider+tier group only (never other providers)."""
    stamps = []
    for r in _group_rows(rows, provider, tier):
        if _row_state(r)[0] == "unprobed":
            continue
        ts = _parse_ts(r.get("availability_checked_at") or r.get("checked_at")
                       or (r.get("availability") or {}).get("checked_at")
                       or r.get("last_attempt_at"))
        if ts:
            stamps.append(ts)
    return _z(max(stamps)) if stamps else None


def _snapshot_holds(rows: list[dict], provider: str, tier: str, reason: str) -> tuple[bool, str | None, bool]:
    """(holds, group_stamp, present) for one historical snapshot.

    present is False when the snapshot has no probed row for this provider+tier: it says nothing about the
    outage, so a walk skips it. A present snapshot that does not hold ends the current run.
    """
    group = _group_rows(rows, provider, tier)
    probed = [r for r in group if _row_state(r)[0] != "unprobed"]
    if not probed:
        return False, None, False
    if len({rate_key(r) for r in probed}) < _MIN_AFFECTED:
        return False, None, True
    states = [_row_state(r) for r in probed]
    if any(state != "failed" for state, _w in states):
        return False, None, True
    whys = {w for _s, w in states}
    if not (len(whys) == 1 and reason in whys):
        return False, None, True
    return True, _group_stamp(group, provider, tier), True


def _historical_reason(row: dict) -> str | None:
    reason = row.get("availability_reason")
    detail = row.get("availability_reason_detail")
    if isinstance(reason, str) and reason.strip():
        if reason == "no_source":
            return f"no_source:{detail.strip()}" if isinstance(detail, str) and detail.strip() else "no_source"
        if reason.startswith("check_failed") or reason in ("no_source",):
            return f"{reason}:{detail.strip()}" if isinstance(detail, str) and detail.strip() else reason
        if reason == "in_stock" and row.get("in_stock") is None:
            return "type_wide_hint_no_region_confirmed"
        return reason.strip()
    return None


def _since_for_group(provider: str, tier: str, reason: str, history: list | None) -> tuple[str | None, str | None]:
    # history is oldest-first when injected. Walk newest-first to find the start of the current run.
    # The snapshot stamp used for `since` is always the group's own newest check, never other providers.
    if history is not None:
        snaps = list(history)
        if not snaps:
            return None, _SINCE_NO_HISTORY
        held_from = None
        first_holds = False
        saw = False
        first_seen = True
        for _injected, rows in snaps:
            holds, stamp, present = _snapshot_holds(rows, provider, tier, reason)
            if not present:
                continue  # no probed row for this provider+tier: no evidence either way
            saw = True
            if holds:
                if held_from is None:
                    held_from = stamp
                    first_holds = first_seen
            else:
                held_from = None
                first_holds = False
            first_seen = False
        if not saw:
            return None, _SINCE_NO_HISTORY
        if held_from is None:
            return None, _SINCE_NOT_VISIBLE
        if first_holds:
            return None, _SINCE_BEFORE_HISTORY
        return _z(held_from), None
    return _since_from_git(provider, tier, reason)


def _iter_latest_commits(root: Path, reverse: bool = False):
    rel = "data/gpu_availability/latest.json"
    args = ["git", "log", "--format=%h", "--", rel]
    if reverse:
        args = ["git", "log", "--reverse", "--format=%h", "--", rel]
    try:
        commits = subprocess.check_output(args, cwd=root, text=True, stderr=subprocess.DEVNULL).split()
    except (OSError, subprocess.CalledProcessError):
        return rel, None
    return rel, commits


def _show_latest(root: Path, commit: str, rel: str) -> tuple[dict | None, list | None]:
    try:
        raw = subprocess.check_output(["git", "show", f"{commit}:{rel}"], cwd=root, stderr=subprocess.DEVNULL)
        doc = json.loads(raw)
    except (OSError, subprocess.CalledProcessError, ValueError):
        return None, None
    rows = doc.get("rows") if isinstance(doc, dict) else None
    return doc, rows if isinstance(rows, list) else None


def _since_from_git(provider: str, tier: str, reason: str) -> tuple[str | None, str | None]:
    """Walk committed latest.json newest-first; stop at the first snapshot that does not hold."""
    root = _repo_root()
    rel, commits = _iter_latest_commits(root)
    if commits is None:
        return None, _SINCE_NO_HISTORY
    if not commits:
        return None, _SINCE_NO_HISTORY
    held_stamp = None
    saw = False
    oldest_holds = False
    last_i = -1
    for i, c in enumerate(commits):
        doc, rows = _show_latest(root, c, rel)
        if rows is None:
            continue
        holds, stamp, present = _snapshot_holds(rows, provider, tier, reason)
        if not present:
            continue  # snapshot has no probed row for this group: skip, it does not end the run
        saw = True
        last_i = i
        if holds:
            held_stamp = stamp
            oldest_holds = True
        else:
            # A present snapshot that does not hold ends the walk. If it is the newest one, the failure is
            # not visible in committed history (held_stamp stays None).
            oldest_holds = False
            break
    if not saw:
        return None, _SINCE_NO_HISTORY
    if held_stamp is None:
        return None, _SINCE_NOT_VISIBLE
    if oldest_holds and last_i == len(commits) - 1:
        return None, _SINCE_BEFORE_HISTORY
    return _z(held_stamp), None


def load_availability_history() -> list[tuple[str, list]]:
    """Committed latest.json snapshots, oldest first. Tests inject history instead of calling this."""
    root = _repo_root()
    rel, commits = _iter_latest_commits(root, reverse=True)
    if not commits:
        return []
    out = []
    for c in commits:
        doc, rows = _show_latest(root, c, rel)
        if rows is None:
            continue
        # Per-snapshot stamp here is unused by since (recomputed per group); keep a group-agnostic value only for listing.
        stamps = [_parse_ts(r.get("availability_checked_at") or r.get("checked_at")) for r in rows if isinstance(r, dict)]
        stamps = [x for x in stamps if x]
        stamp = _z(max(stamps)) if stamps else None
        if not stamp:
            continue
        out.append((stamp, rows))
    return out


def apply_row_refs(rates: list | None, outages: list | None = None) -> list[dict]:
    """Stamp provider_outage_ref on affected rates and clear it everywhere else. No git, no clock.

    The ref is derived only from the rows' own P82/P87 fields, so every path that re-bakes those fields
    (the publisher, and any rebuild that compares against the published file) must call this too, or a ref
    written by one path is missing or stale in the other. core.stock_read_state.apply_to_feed does.
    Returns the outage records the refs point at.
    """
    rates = [r for r in (rates or []) if isinstance(r, dict)]
    for r in rates:
        r.pop(ROW_REF_KEY, None)
    if outages is None:
        outages = detect_outages(rates, history=[])  # membership only; since is not needed for a ref
    by_id = {o["id"]: set(o["affected_keys"]) for o in outages}
    for r in rates:
        oid = outage_id(_provider(r), _tier(r))
        if oid in by_id and rate_key(r) in by_id[oid]:
            r[ROW_REF_KEY] = oid
    return outages


def apply_to_feed(payload: dict, history: list | None = None) -> dict:
    """Write provider_outages and a row-level provider_outage_ref. Mutates payload. Display only."""
    if not isinstance(payload, dict):
        return payload
    rates = payload.get("rates") if isinstance(payload.get("rates"), list) else []
    if history is None:
        # Skip the git walk when the current read shows no outage.
        candidates = detect_outages(rates, history=[])
        outages = detect_outages(rates, history=None) if candidates else []
    else:
        outages = detect_outages(rates, history=history)
    apply_row_refs(rates, outages)
    payload[FEED_KEY] = outages
    if history is None:  # P97: walk committed history for partial records only when there is one (like full outages)
        partial = detect_partial_outages(rates, history=None) if detect_partial_outages(rates) else []
    else:
        partial = detect_partial_outages(rates, history=history)
    payload[PARTIAL_FEED_KEY] = partial  # P96: after the full-outage pass; no row ref
    return payload


def outages_for_rows(feed_or_rates, rows: list | None) -> list[dict]:
    """Subset of feed outages whose affected_keys intersect the given result rows."""
    if isinstance(feed_or_rates, dict):
        outages = feed_or_rates.get(FEED_KEY)
        if not isinstance(outages, list):
            outages = detect_outages(feed_or_rates.get("rates") or [])
    else:
        outages = detect_outages(feed_or_rates or [])
    present = {rate_key(r) for r in (rows or []) if isinstance(r, dict)}
    # result rows may already be tool rows without gpu_count; also match by ref
    refs = {r.get(ROW_REF_KEY) for r in (rows or []) if isinstance(r, dict) and r.get(ROW_REF_KEY)}
    picked = []
    for o in outages:
        if not isinstance(o, dict):
            continue
        if o.get("id") in refs or present & set(o.get("affected_keys") or []):
            picked.append(o)
    return picked


def partial_outages_for_rows(feed_or_rates, rows: list | None) -> list[dict]:
    """P96: subset of partial outage records whose affected_keys intersect the given result rows."""
    if isinstance(feed_or_rates, dict):
        recs = feed_or_rates.get(PARTIAL_FEED_KEY)
        if not isinstance(recs, list):
            recs = detect_partial_outages(feed_or_rates.get("rates") or [])
    else:
        recs = detect_partial_outages(feed_or_rates or [])
    present = {rate_key(r) for r in (rows or []) if isinstance(r, dict)}
    return [o for o in recs if isinstance(o, dict) and present & set(o.get("affected_keys") or [])]
