"""SDPE-22: keep a failed vendor's last good rows with original timestamps (flag-gated).

When LW_SCOUT_SDPE22 is on and at least one vendor succeeded, a vendor error does not
abort the cycle: previous availability_v2_latest.json rows for that vendor are copied
with their original checked/collected/verified/expiry timestamps, marked stale
(probe_error object + feed_status=held_probe_error), and other vendors' fresh rows are kept.
If every vendor fails, or the previous latest file is unusable and the failed vendor
has no prior rows, the cycle still fails as before. Watchdog/expiry is not loosened:
kept rows age out on their original availability_expires_at. Rows whose original
successful checked_at is more than 72h old are not re-held.
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import datetime, timedelta, timezone

# collect_v2 error-dict keys -> row["vendor"] display name
ERR_KEY_TO_VENDOR = {
    "vast": "Vast.ai",
    "runpod": "RunPod",
    "verda": "Verda",
    "lambda": "Lambda",
    "oblivus": "Oblivus",
    "clore": "Clore.ai",
    "civo": "Civo",
    "CloudRift": "CloudRift",
    "Hyperstack": "Hyperstack",
    "Novita AI": "Novita AI",
    "Thunder Compute": "Thunder Compute",
    "Clore.ai": "Clore.ai",
    "Civo": "Civo",
    "Lambda": "Lambda",
}

# Timestamps that must never be refreshed on a kept row.
TIMESTAMP_FIELDS = (
    "checked_at",
    "collected_at",
    "verified_at",
    "availability_expires_at",
    "first_read_at",
    "second_read_at",
    "price_checked_at",
    "effective_at",
)

PREVIOUS_LATEST = "out/availability_v2_latest.json"
HELD_STATUS = "held_probe_error"
HOLD_MAX_AGE = timedelta(hours=72)
PROBE_MESSAGE_LIMIT = 200

# Same redaction as core.gpu_availability.sanitize_probe_message (P73).
_PROBE_SECRET_QS = re.compile(
    r"(?i)([?&](?:access_token|token|key|secret|password|passwd|api[_-]?key|auth|authorization|bearer)=)[^&\s]*"
)
_PROBE_SECRET_KV = re.compile(
    r"(?i)\b(access_token|token|secret|password|passwd|api[_-]?key|authorization|bearer)\b\s*[:=]\s*\S+"
)
_PROBE_USERINFO = re.compile(r"://[^/@\s]+:[^/@\s]+@")


def sanitize_probe_message(message: str, limit: int = PROBE_MESSAGE_LIMIT) -> str:
    """Short exception text with credentials, tokens, and userinfo URLs stripped. Never returns secrets."""
    s = " ".join(str(message or "").split())
    s = _PROBE_USERINFO.sub("://[redacted]@", s)
    s = _PROBE_SECRET_QS.sub(r"\1[redacted]", s)
    s = _PROBE_SECRET_KV.sub(r"\1=[redacted]", s)
    return s[:limit]


def format_probe_error(error) -> dict:
    """P73 probe_error object: {type, message} with a sanitized message of at most 200 characters."""
    if isinstance(error, BaseException):
        typ = type(error).__name__
        raw = str(error)
    else:
        s = str(error or "")
        typ, sep, rest = s.partition(": ")
        if sep and typ and typ[0].isupper() and typ.replace("_", "").isalnum():
            raw = rest
        else:
            typ, raw = "Error", s
    typ = sanitize_probe_message(typ, limit=80) or "Error"
    return {"type": typ, "message": sanitize_probe_message(raw)}


def vendor_display(err_key: str) -> str:
    return ERR_KEY_TO_VENDOR.get(err_key, err_key)


def same_vendor(row_vendor, display: str) -> bool:
    a = (row_vendor or "").split(" (formerly")[0].strip()
    d = (display or "").split(" (formerly")[0].strip()
    if d.lower() == "verda":
        return a.lower() == "verda" or a.lower().startswith("verda")
    if d.lower() in ("clore.ai", "clore"):
        return a.lower() in ("clore.ai", "clore")
    return a.lower() == d.lower()


def _parse_ts(value):
    if not value or not isinstance(value, str):
        return None
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def successful_check_at(row: dict):
    """Last successful check only (checked_at, else verified_at). Never a probe attempt time."""
    return _parse_ts((row or {}).get("checked_at") or (row or {}).get("verified_at"))


def within_hold_ceiling(row: dict, now: datetime | None = None) -> bool:
    """True when the original successful check is at most 72h old. Over 72h, or no stamp, is not re-held."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    checked = successful_check_at(row)
    if checked is None:
        return False
    return (now - checked) <= HOLD_MAX_AGE


def mark_kept_stale(row: dict, error_text: str) -> dict:
    """Copy a prior row; original timestamps stay; add stale/held + probe_error. Does not change in_stock."""
    kept = deepcopy(row)
    before = {k: kept.get(k) for k in TIMESTAMP_FIELDS}
    kept["probe_error"] = format_probe_error(error_text)
    kept["feed_status"] = HELD_STATUS
    kept["availability_reason"] = "stale"
    kept["availability_reason_detail"] = "probe_error"
    after = {k: kept.get(k) for k in TIMESTAMP_FIELDS}
    if after != before:  # defensive: mark_kept_stale must never invent or refresh stamps
        raise RuntimeError("kept-row timestamps changed")
    return kept


def load_previous_latest(path: str = PREVIOUS_LATEST) -> dict | None:
    try:
        doc = json.loads(open(path, encoding="utf-8").read())
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("rows"), list):
        return None
    return doc


def failed_vendor_displays(errs: dict, nonfatal: dict) -> dict[str, str]:
    """Map display vendor name -> error text from both fatal errs and nonfatal_errors."""
    out: dict[str, str] = {}
    for src in (errs or {}), (nonfatal or {}):
        for k, msg in src.items():
            out[vendor_display(k)] = msg if isinstance(msg, str) else str(msg)
    return out


def keep_rows_for_failed_vendors(previous_rows: list, failed: dict[str, str],
                                 now: datetime | None = None) -> tuple[list[dict], dict[str, int]]:
    kept = []
    skipped = {display: 0 for display in failed}
    now = now or datetime.now(timezone.utc)
    for row in previous_rows or []:
        if not isinstance(row, dict):
            continue
        for display, err in failed.items():
            if same_vendor(row.get("vendor"), display):
                if not within_hold_ceiling(row, now=now):
                    skipped[display] += 1
                    break
                kept.append(mark_kept_stale(row, err))
                break
    return kept, skipped


def apply_nonfatal_keep(
    rows: list,
    errs: dict,
    nonfatal: dict,
    ok_vendors: set,
    previous_doc: dict | None,
    now: datetime | None = None,
) -> tuple[list, dict, bool]:
    """Return (rows, kept_map, recovered).

    recovered is True when at least one vendor succeeded and failed vendors were
    handled (kept from previous, skipped as over 72h, or they had no prior rows).
    False means all-fail (no successful vendor) and the caller must fail as before.
    """
    if not ok_vendors:
        return list(rows), {}, False
    failed = failed_vendor_displays(errs, nonfatal)
    if not failed:
        return list(rows), {}, True
    prev_rows = (previous_doc or {}).get("rows") or []
    kept, skipped = keep_rows_for_failed_vendors(prev_rows, failed, now=now)
    kept_map = {}
    for display, err in failed.items():
        n = sum(1 for r in kept if same_vendor(r.get("vendor"), display))
        kept_map[display] = {
            "error": err,
            "kept_rows": n,
            "skipped_over_72h": skipped.get(display, 0),
        }
    return list(rows) + kept, kept_map, True
