"""POST /report-price: store a public price-correction report in D1.

Closed public fields only. No raw IP, email or contact field is accepted into the table.
Abuse control reuses callers.py's per-UTC-day salt (caller_salts) and hashes sha256(salt|ip|ua)
before insert; at most LIMIT reports per hash per day. 180-day retention is applied on write
and on stats(). The table is private; /stats.json may publish aggregate counts by reason only.
"""
from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl

import callers
import demand

REASONS = frozenset({"wrong_price", "out_of_stock", "wrong_link", "other"})
NOTE_MAX = 500
STRING_MAX = 200
LIMIT = 5
RETENTION_DAYS = 180
SITE_ORIGIN = "https://thelanternworks.com"
# Closed set persisted or accepted on the wire (email/contact/ip are dropped, never stored).
PUBLIC_FIELDS = frozenset({
    "rate_id", "series_key", "provider", "gpu", "tier",
    "price_seen", "observed_at", "reason", "note",
})
DROP_FIELDS = frozenset({"email", "contact", "ip", "cf-connecting-ip", "address", "phone"})

REPORT_CORS = {
    "access-control-allow-origin": SITE_ORIGIN,
    "access-control-allow-methods": "POST, OPTIONS",
    "access-control-allow-headers": "content-type",
    "access-control-max-age": "86400",
    "vary": "origin",
}


class ReportError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def error_body(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": str(message)}}


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _ctrl_re():
    return re.compile(r"[\x00-\x1f\x7f]")


def strip_note(raw) -> str | None:
    """Strip control characters, collapse whitespace, cap at NOTE_MAX. None if empty."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ReportError(400, "invalid_argument", "note must be a string")
    s = _ctrl_re().sub(" ", raw)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > NOTE_MAX:
        raise ReportError(400, "invalid_argument", f"note must be at most {NOTE_MAX} characters")
    return s or None


def _clean_str(name, raw, *, required=False) -> str | None:
    if raw is None or raw == "":
        if required:
            raise ReportError(400, "invalid_argument", f"{name} is required")
        return None
    if not isinstance(raw, str):
        raise ReportError(400, "invalid_argument", f"{name} must be a string")
    s = _ctrl_re().sub("", raw).strip()
    if len(s) > STRING_MAX:
        raise ReportError(400, "invalid_argument", f"{name} must be at most {STRING_MAX} characters")
    if not s:
        if required:
            raise ReportError(400, "invalid_argument", f"{name} is required")
        return None
    return s


def _price_seen(raw):
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        raise ReportError(400, "invalid_argument", "price_seen must be a number")
    if isinstance(raw, (int, float)):
        if raw != raw or raw in (float("inf"), float("-inf")):  # noqa: PLR0124
            raise ReportError(400, "invalid_argument", "price_seen must be a finite number")
        return float(raw)
    if isinstance(raw, str):
        s = raw.strip().lstrip("$").replace(",", "")
        try:
            v = float(s)
        except ValueError as e:
            raise ReportError(400, "invalid_argument", "price_seen must be a number") from e
        if v != v or v in (float("inf"), float("-inf")):
            raise ReportError(400, "invalid_argument", "price_seen must be a finite number")
        return v
    raise ReportError(400, "invalid_argument", "price_seen must be a number")


def _observed_at(raw) -> str | None:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ReportError(400, "invalid_argument", "observed_at must be an ISO-8601 datetime")
    s = raw.strip()
    try:
        datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError as e:
        raise ReportError(400, "invalid_argument", "observed_at must be an ISO-8601 datetime") from e
    if len(s) > STRING_MAX:
        raise ReportError(400, "invalid_argument", "observed_at must be an ISO-8601 datetime")
    return s


def parse_body(content_type: str | None, text: str) -> dict:
    """Parse JSON or form-encoded input into a flat dict of public fields."""
    ct = (content_type or "").split(";", 1)[0].strip().lower()
    text = text or ""
    data = None
    if ct in ("application/json", "text/json") or (not ct and text.lstrip().startswith("{")):
        try:
            data = json.loads(text) if text else {}
        except ValueError as e:
            raise ReportError(400, "invalid_argument", "body is not valid JSON") from e
        if not isinstance(data, dict):
            raise ReportError(400, "invalid_argument", "body must be a JSON object")
    elif ct in ("application/x-www-form-urlencoded", "multipart/form-data") or (not ct and "=" in text):
        # multipart is not fully parsed here; the site form should use urlencoded or JSON.
        if ct.startswith("multipart/"):
            raise ReportError(400, "invalid_argument", "send JSON or application/x-www-form-urlencoded")
        data = {}
        for k, v in parse_qsl(text, keep_blank_values=True):
            if k not in data:
                data[k] = v
    else:
        raise ReportError(400, "invalid_argument", "send JSON or application/x-www-form-urlencoded")
    # Drop contact / IP fields; never store them.
    for k in list(data):
        if k.lower() in DROP_FIELDS or k.lower() in {x.lower() for x in DROP_FIELDS}:
            data.pop(k, None)
    return data


def validate(data: dict) -> dict:
    """Return the closed public field set, or raise ReportError (400 invalid_argument)."""
    if not isinstance(data, dict):
        raise ReportError(400, "invalid_argument", "body must be an object")
    # Unknown keys are ignored (closed persist set) except we already dropped contact/IP.
    rate_id = _clean_str("rate_id", data.get("rate_id"))
    series_key = _clean_str("series_key", data.get("series_key"))
    if not rate_id and not series_key:
        raise ReportError(400, "invalid_argument", "rate_id or series_key is required")
    reason = _clean_str("reason", data.get("reason"), required=True)
    if reason not in REASONS:
        raise ReportError(400, "invalid_argument", "reason must be one of " + ", ".join(sorted(REASONS)))
    return {
        "rate_id": rate_id,
        "series_key": series_key,
        "provider": _clean_str("provider", data.get("provider")),
        "gpu": _clean_str("gpu", data.get("gpu")),
        "tier": _clean_str("tier", data.get("tier")),
        "price_seen": _price_seen(data.get("price_seen")),
        "observed_at": _observed_at(data.get("observed_at")),
        "reason": reason,
        "note": strip_note(data.get("note")),
    }


def _missing_table(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return "no such table" in msg or "no such column" in msg


async def record(db, fields: dict, *, ip, ua, ua_class, src_class, ref="", day=None) -> str:
    """Insert one report. Raises ReportError 429 or 503. Never stores ip or ua."""
    day = day or _today()
    created = _now()
    tclass = demand.traffic_class(ref, ua_class, src_class)
    try:
        salt = await callers._day_salt(db, day)
        h = callers.caller_hash(salt, ip, ua)
    except Exception as e:
        if _missing_table(e):
            raise ReportError(503, "report_store_unavailable", "price report store is not available") from e
        raise ReportError(503, "report_store_unavailable", "price report store is not available") from e

    try:
        cut = (datetime.fromisoformat(day).date() - timedelta(days=RETENTION_DAYS)).isoformat()
        await db.prepare("DELETE FROM price_reports WHERE day < ?").bind(cut).run()
        rows = (await db.prepare("SELECT COUNT(*) AS c FROM price_reports WHERE day = ? AND h = ?").bind(day, h).all()).results
        n = rows[0]["c"] if isinstance(rows[0], dict) else rows[0].c
        if n >= LIMIT:
            raise ReportError(429, "rate_limited", f"at most {LIMIT} reports per day; try again tomorrow (UTC)")
        rid = "pr_" + secrets.token_urlsafe(12)
        await db.prepare(
            "INSERT INTO price_reports(id, created_at, day, rate_id, series_key, provider, gpu, tier, "
            "price_seen, observed_at, reason, note, src_class, traffic_class, h) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        ).bind(
            rid, created, day,
            fields.get("rate_id"), fields.get("series_key"),
            fields.get("provider"), fields.get("gpu"), fields.get("tier"),
            fields.get("price_seen"), fields.get("observed_at"),
            fields["reason"], fields.get("note"),
            src_class or None, tclass, h,
        ).run()
        return rid
    except ReportError:
        raise
    except Exception as e:
        if _missing_table(e):
            raise ReportError(503, "report_store_unavailable", "price report store is not available") from e
        raise ReportError(503, "report_store_unavailable", "price report store is not available") from e


async def stats(db, day=None) -> dict:
    """Aggregate counts by reason only. Empty if the table is missing. Never returns notes, hashes or IPs."""
    out = {"n": 0, "by_reason": {r: 0 for r in sorted(REASONS)},
           "note": "counts of retained reports only; notes, row fields and hashes are not published"}
    try:
        cut = (datetime.fromisoformat(day or _today()).date() - timedelta(days=RETENTION_DAYS)).isoformat()
        await db.prepare("DELETE FROM price_reports WHERE day < ?").bind(cut).run()
        rows = (await db.prepare(
            "SELECT reason, COUNT(*) AS c FROM price_reports GROUP BY reason"
        ).all()).results
        total = 0
        for r in rows:
            reason = r["reason"] if isinstance(r, dict) else r.reason
            c = r["c"] if isinstance(r, dict) else r.c
            if reason in out["by_reason"]:
                out["by_reason"][reason] = c
            total += c
        out["n"] = total
    except Exception:
        pass
    return out


async def submit(request, env, *, ua_class, src_class, ref="") -> tuple[int, dict, dict]:
    """Parse, validate and store. Returns (status, body, headers) without touching Response."""
    headers = {**REPORT_CORS, "content-type": "application/json"}
    if request.method == "OPTIONS":
        return 204, {}, {**REPORT_CORS}
    if request.method != "POST":
        return 405, error_body("invalid_argument", "POST only"), {**headers, "allow": "POST, OPTIONS"}
    try:
        text = await request.text()
        ct = request.headers.get("content-type")
        fields = validate(parse_body(ct, text))
        ip = request.headers.get("cf-connecting-ip")
        ua = request.headers.get("user-agent")
        rid = await record(env.DB, fields, ip=ip, ua=ua, ua_class=ua_class, src_class=src_class, ref=ref)
        return 201, {"ok": True, "id": rid}, headers
    except ReportError as e:
        return e.status, error_body(e.code, e.message), headers
