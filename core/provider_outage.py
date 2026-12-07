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

from .stock_age import _parse_ts
from .stock_read_state import ATTEMPT_FAILED, NEVER_ATTEMPTED

# Same bound as a stock claim lifetime: attempts farther apart than this are not one read window.
_WINDOW_HOURS = 8.0
_MIN_AFFECTED = 2

ROW_REF_KEY = "provider_outage_ref"
FEED_KEY = "provider_outages"

_SINCE_BEFORE_HISTORY = "failure_run_starts_before_recorded_history"
_SINCE_NO_HISTORY = "availability_history_not_available"
_USABLE_NONE = "no_usable_read_recorded"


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


def group_key(row: dict) -> tuple[str, str]:
    return (_provider(row), _tier(row))


def outage_id(provider: str, tier: str) -> str:
    return f"{provider}|{tier}"


def rate_key(row: dict) -> str:
    from .gpu_history import series_key
    return series_key(_provider(row), row.get("gpu"), row.get("tier"), row.get("vram_gb"), row.get("gpu_count") or 1)


def _attempt_ts(row: dict) -> datetime | None:
    av = row.get("availability") if isinstance(row.get("availability"), dict) else {}
    for raw in (row.get("last_attempt_at"), av.get("checked_at"), row.get("checked_at") if av else None):
        ts = _parse_ts(raw) if isinstance(raw, str) else None
        if ts:
            return ts
    return None


def _is_probed(row: dict) -> bool:
    return row.get("stock_read_outcome") not in (None, NEVER_ATTEMPTED)


def _is_failed(row: dict) -> bool:
    return row.get("stock_read_outcome") == ATTEMPT_FAILED and isinstance(row.get("stock_read_outcome_reason"), str) and row["stock_read_outcome_reason"].strip()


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
    if len(probed) < _MIN_AFFECTED:
        return None
    if not all(_is_failed(r) for r in probed):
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
    keys = sorted({rate_key(r) for r in probed})
    usable = [_parse_ts(r["last_usable_read_at"]) for r in rows if isinstance(r.get("last_usable_read_at"), str) and _parse_ts(r.get("last_usable_read_at"))]
    last_usable = _z(max(usable)) if usable else None
    since, since_reason = _since_for_group(provider, tier, reason, history)
    last_attempt = _z(max(attempts))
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
    }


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


def _snapshot_condition(rows: list[dict], provider: str, tier: str, reason: str) -> bool:
    """True when this historical snapshot already shows the same provider+tier outage (same reason)."""
    group = [r for r in rows if isinstance(r, dict) and (r.get("vendor") or r.get("advertiser")) == provider and (r.get("tier") or "") == tier]
    probed = [_row_state(r) for r in group]
    probed = [(s, w) for s, w in probed if s != "unprobed"]
    if len(probed) < _MIN_AFFECTED:
        return False
    if any(state != "failed" for state, _w in probed):
        return False
    whys = {w for _s, w in probed}
    return len(whys) == 1 and reason in whys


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
    if history is not None:
        snaps = list(history)
        if not snaps:
            return None, _SINCE_NO_HISTORY
        held_from = None
        first_holds = False
        for i, (stamp, rows) in enumerate(snaps):
            if _snapshot_condition(rows, provider, tier, reason):
                if held_from is None:
                    held_from = stamp
                    first_holds = i == 0
            else:
                held_from = None
                first_holds = False
        if held_from is None:
            return None, _SINCE_NO_HISTORY
        if first_holds:
            return None, _SINCE_BEFORE_HISTORY
        return _z(held_from), None
    return _since_from_git(provider, tier, reason)


def _stamp_for_rows(rows: list, doc: dict | None = None) -> str | None:
    stamps = [_parse_ts(r.get("availability_checked_at") or r.get("checked_at")) for r in rows if isinstance(r, dict)]
    stamps = [t for t in stamps if t]
    if stamps:
        return _z(max(stamps))
    if isinstance(doc, dict):
        return _z(doc.get("collected_at") or doc.get("updated_at") or doc.get("checked_at"))
    return None


def _since_from_git(provider: str, tier: str, reason: str) -> tuple[str | None, str | None]:
    """Walk committed latest.json newest-first; stop at the first snapshot that does not hold."""
    root = Path(__file__).resolve().parents[1]
    rel = "data/gpu_availability/latest.json"
    try:
        commits = subprocess.check_output(
            ["git", "log", "--format=%h", "--", rel],
            cwd=root, text=True, stderr=subprocess.DEVNULL,
        ).split()
    except (OSError, subprocess.CalledProcessError):
        return None, _SINCE_NO_HISTORY
    held_stamp = None
    saw = False
    oldest_holds = False
    last_i = -1
    for i, c in enumerate(commits):
        try:
            raw = subprocess.check_output(["git", "show", f"{c}:{rel}"], cwd=root, stderr=subprocess.DEVNULL)
            doc = json.loads(raw)
        except (OSError, subprocess.CalledProcessError, ValueError):
            continue
        rows = doc.get("rows") if isinstance(doc, dict) else None
        if not isinstance(rows, list):
            continue
        stamp = _stamp_for_rows(rows, doc)
        if not stamp:
            continue
        saw = True
        last_i = i
        if _snapshot_condition(rows, provider, tier, reason):
            held_stamp = stamp
            oldest_holds = True
        else:
            oldest_holds = False
            break
    if not saw or held_stamp is None:
        return None, _SINCE_NO_HISTORY
    if oldest_holds and last_i == len(commits) - 1:
        return None, _SINCE_BEFORE_HISTORY
    return _z(held_stamp), None


def load_availability_history() -> list[tuple[str, list]]:
    """Committed latest.json snapshots, oldest first. Tests inject history instead of calling this."""
    root = Path(__file__).resolve().parents[1]
    rel = "data/gpu_availability/latest.json"
    try:
        commits = subprocess.check_output(
            ["git", "log", "--reverse", "--format=%h", "--", rel],
            cwd=root, text=True, stderr=subprocess.DEVNULL,
        ).split()
    except (OSError, subprocess.CalledProcessError):
        return []
    out = []
    for c in commits:
        try:
            raw = subprocess.check_output(["git", "show", f"{c}:{rel}"], cwd=root, stderr=subprocess.DEVNULL)
            doc = json.loads(raw)
        except (OSError, subprocess.CalledProcessError, ValueError):
            continue
        rows = doc.get("rows") if isinstance(doc, dict) else None
        if not isinstance(rows, list):
            continue
        stamp = _stamp_for_rows(rows, doc)
        if not stamp:
            continue
        out.append((stamp, rows))
    return out


def apply_to_feed(payload: dict, history: list | None = None) -> dict:
    """Write provider_outages and a row-level provider_outage_ref. Mutates payload. Display only."""
    if not isinstance(payload, dict):
        return payload
    rates = payload.get("rates") if isinstance(payload.get("rates"), list) else []
    for r in rates:
        if isinstance(r, dict):
            r.pop(ROW_REF_KEY, None)
    if history is None:
        # Skip the git walk when the current read shows no outage.
        candidates = detect_outages(rates, history=[])
        outages = detect_outages(rates, history=None) if candidates else []
    else:
        outages = detect_outages(rates, history=history)
    by_id = {o["id"]: o for o in outages}
    for r in rates:
        if not isinstance(r, dict):
            continue
        oid = outage_id(_provider(r), _tier(r))
        if oid in by_id and rate_key(r) in set(by_id[oid]["affected_keys"]):
            r[ROW_REF_KEY] = oid
    payload[FEED_KEY] = outages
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
