"""POST /report-price: store a public price-correction report in D1.

Closed public fields only. No raw IP, email or contact field is accepted into the table.
Abuse control reuses callers.py's per-UTC-day salt (caller_salts) and hashes sha256(salt|ip|ua)
before insert; at most LIMIT reports per hash per day. 180-day retention is applied on write
and on stats(). The table is private; /stats.json may publish aggregate counts by reason for
traffic_class=external only. HOUSE_IPS (src_class=house) and house refs are stored as traffic_class=house, not external.

Rate-limit and hash caveats (accepted, not closed here):
- The daily cap is COUNT then INSERT, not a single transaction, so two concurrent requests
  can both see n < LIMIT and both insert (a small burst over five is possible).
- The hash includes the User-Agent, so rotating UA (or IP) mints a fresh 5/day bucket.
"""
from __future__ import annotations

import ipaddress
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
PRICE_SEEN_MAX = 1_000_000.0
MAX_BODY = 8192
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

# Redact before insert. URLs first so an email or IP inside a URL becomes [url] only.
_URL_RE = re.compile(r"(?i)(?:https?://|www\.)[^\s<>\"']+")
_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+\s*@\s*[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
# Obfuscated: [at]/(at)/{at} with [dot]/(dot)/{dot}/ " dot " only. Bare " at " is not an
# email (so "listed at runpod.io", "available at vast.ai", "price at lambda.cloud" stay).
_OBFUSCATED_EMAIL_RE = re.compile(
    r"(?i)\b[A-Za-z0-9._%+\-]+\s*(?:\[at\]|\(at\)|\{at\})\s*[A-Za-z0-9.\-]+"
    r"\s*(?:\[dot\]|\(dot\)|\{dot\}|\bdot\b)\s*[A-Za-z]{2,}"
)
# Runs of hex, colons and dots, plus an optional %zone. Validated with ipaddress.ip_address
# so compressed / leading / trailing :: and mapped v4 forms redact as one token.
# Timestamps like 12:30:45 and ISO datetimes are not valid IP addresses and are left alone.
# Trailing '.' or ':' is stripped before validation and put back (so "::1." → "[ip].").
# Tokens such as a::b, dead::beef, dotted 1.2.3.4 version strings, and 10+ digit SKUs
# that happen to parse as addresses are also redacted: over-redacting is the safe side for privacy.
_IP_CANDIDATE_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9])((?:[0-9a-f:.]*:[0-9a-f:.]*)|(?:[0-9]{1,3}\.){3}[0-9]{1,3})"
    r"(?:%[0-9A-Za-z._\-]+)?(?![A-Za-z0-9])"
)
_IPV4_RE = re.compile(
    r"\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b"
)
# At least 10 digits; not adjacent to letters or hyphens (so runpod-123-4567 and 123.4567 stay).
_PHONE_RE = re.compile(
    r"(?<![A-Za-z0-9-])(\+?\(?\d(?:[\s().-]*\d){9,})(?![A-Za-z0-9-])"
)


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


def _is_ip_token(token: str) -> bool:
    """True when the whole token (zone stripped if needed) is a valid IPv4 or IPv6 address."""
    candidates = (token,)
    if "%" in token:
        candidates = (token, token.split("%", 1)[0])
    for cand in candidates:
        try:
            ipaddress.ip_address(cand)
            return True
        except ValueError:
            continue
    return False


def _redact_ip_candidate(m: re.Match) -> str:
    """Redact a valid IP, leaving trailing '.' or ':' in place (e.g. '::1.' → '[ip].')."""
    token = m.group(0)
    core, punct = token, ""
    while core and core[-1] in ".:":
        if _is_ip_token(core):
            return "[ip]" + punct
        punct = core[-1] + punct
        core = core[:-1]
    if core and _is_ip_token(core):
        return "[ip]" + punct
    return token


def _redact_phone(m: re.Match) -> str:
    raw = m.group(0)
    digits = re.sub(r"\D", "", raw)
    return "[phone]" if len(digits) >= 10 else raw


def redact_note(s: str) -> str:
    """Replace emails, phones, URLs and IP addresses in a note with [email]/[phone]/[url]/[ip]."""
    s = _URL_RE.sub("[url]", s)
    s = _EMAIL_RE.sub("[email]", s)
    s = _OBFUSCATED_EMAIL_RE.sub("[email]", s)
    # IP candidates (v6 compressed/mapped and v4) before a leftover IPv4 pass and phones.
    s = _IP_CANDIDATE_RE.sub(_redact_ip_candidate, s)
    s = _IPV4_RE.sub("[ip]", s)
    s = _PHONE_RE.sub(_redact_phone, s)
    return s


def strip_note(raw) -> str | None:
    """Strip control characters, redact contact-like tokens, collapse whitespace, cap at NOTE_MAX."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ReportError(400, "invalid_argument", "note must be a string")
    s = _ctrl_re().sub(" ", raw)
    s = redact_note(s)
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
        v = float(raw)
    elif isinstance(raw, str):
        s = raw.strip().lstrip("$").replace(",", "")
        try:
            v = float(s)
        except ValueError as e:
            raise ReportError(400, "invalid_argument", "price_seen must be a number") from e
        if v != v or v in (float("inf"), float("-inf")):
            raise ReportError(400, "invalid_argument", "price_seen must be a finite number")
    else:
        raise ReportError(400, "invalid_argument", "price_seen must be a number")
    if not (0 < v <= PRICE_SEEN_MAX):
        raise ReportError(400, "invalid_argument", "price_seen must be greater than 0 and at most 1000000")
    return v


def _observed_at(raw) -> str | None:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ReportError(400, "invalid_argument", "observed_at must be an ISO-8601 datetime")
    s = raw.strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError as e:
        raise ReportError(400, "invalid_argument", "observed_at must be an ISO-8601 datetime") from e
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    if dt > datetime.now(timezone.utc) + timedelta(days=1):
        raise ReportError(400, "invalid_argument", "observed_at must not be more than 1 day in the future")
    if len(s) > STRING_MAX:
        raise ReportError(400, "invalid_argument", "observed_at must be an ISO-8601 datetime")
    return s


def client_info_from_report(data) -> dict:
    """Optional client name on a report body (not persisted). Used only to classify house traffic.

    Accepts clientInfo={name, version}, client_info=..., or a client_name string.
    """
    if not isinstance(data, dict):
        return {}
    info = data.get("clientInfo")
    if info is None:
        info = data.get("client_info")
    if isinstance(info, dict) and (info.get("name") or info.get("version")):
        return {"name": info.get("name"), "version": info.get("version")}
    name = data.get("client_name")
    if isinstance(name, str) and name.strip():
        return {"name": name.strip()}
    return {}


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
    drop = {x.lower() for x in DROP_FIELDS}
    for k in list(data):
        if k.lower() in drop:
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


async def read_body(request) -> str:
    """Read at most MAX_BODY bytes. Over that is 413 invalid_argument."""
    headers = getattr(request, "headers", None) or {}
    get = headers.get if hasattr(headers, "get") else lambda *_: None
    cl = get("content-length")
    if cl not in (None, ""):
        try:
            if int(cl) > MAX_BODY:
                raise ReportError(413, "invalid_argument", "body must be at most 8 KB")
        except (TypeError, ValueError) as e:
            if isinstance(e, ReportError):
                raise
            pass
    text = await request.text()
    n = len((text or "").encode("utf-8"))
    if n > MAX_BODY:
        raise ReportError(413, "invalid_argument", "body must be at most 8 KB")
    return text or ""


def _stmt(db, sql, *a):
    """D1 rejects a Python None bound from Pyodide (it arrives as JS undefined): inline NULL for None args.

    Same workaround as watch_store._stmt. Optional report fields are often None (a body
    with only rate_id, reason and note is valid), and a raw .bind(..., None, ...) 503s
    as report_store_unavailable even when the price_reports table exists.
    """
    if any(x is None for x in a):
        parts = sql.split("?")
        assert len(parts) == len(a) + 1, "placeholder count"
        sql, keep = parts[0], []
        for x, rest in zip(a, parts[1:]):
            sql += ("NULL" if x is None else "?") + rest
            if x is not None:
                keep.append(x)
        a = keep
    st = db.prepare(sql)
    return st.bind(*a) if a else st


async def record(db, fields: dict, *, ip, ua, ua_class, src_class, ref="", day=None, client_info=None) -> str:
    """Insert one report. Raises ReportError 429 or 503. Never stores ip or ua.

    The daily cap is COUNT then INSERT (not one transaction): concurrent requests can
    race and both insert. The hash is salt+IP+UA, so a new UA or IP is a new bucket.
    HOUSE_IPS (src_class=house) and house refs / the Trial client name are traffic_class=house.
    """
    day = day or _today()
    created = _now()
    tclass = demand.traffic_class(ref, ua_class, src_class, client_info)
    # Redact again at the door so a caller of record() cannot skip strip_note.
    if fields.get("note"):
        fields = {**fields, "note": redact_note(fields["note"])}
    try:
        salt = await callers._day_salt(db, day)
        h = callers.caller_hash(salt, ip, ua)
    except Exception as e:
        raise ReportError(503, "report_store_unavailable", "price report store is not available") from e

    try:
        cut = (datetime.fromisoformat(day).date() - timedelta(days=RETENTION_DAYS)).isoformat()
        await _stmt(db, "DELETE FROM price_reports WHERE day < ?", cut).run()
        rows = (await _stmt(db, "SELECT COUNT(*) AS c FROM price_reports WHERE day = ? AND h = ?", day, h).all()).results
        n = rows[0]["c"] if isinstance(rows[0], dict) else rows[0].c
        if n >= LIMIT:
            raise ReportError(429, "rate_limited", f"at most {LIMIT} reports per day; try again tomorrow (UTC)")
        rid = "pr_" + secrets.token_urlsafe(12)
        await _stmt(
            db,
            "INSERT INTO price_reports(id, created_at, day, rate_id, series_key, provider, gpu, tier, "
            "price_seen, observed_at, reason, note, src_class, traffic_class, h) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
        raise ReportError(503, "report_store_unavailable", "price report store is not available") from e


async def stats(db, day=None) -> dict:
    """Aggregate counts by reason for traffic_class=external only. HOUSE_IPS (src_class=house) and house refs are stored as traffic_class=house, not external. Empty if the table is missing.

    Never returns notes, hashes or IPs. House, CI and other tagged classes are stored but not published.
    """
    out = {"n": 0, "by_reason": {r: 0 for r in sorted(REASONS)},
           "note": "counts of retained external reports only; notes, row fields and hashes are not published"}
    try:
        cut = (datetime.fromisoformat(day or _today()).date() - timedelta(days=RETENTION_DAYS)).isoformat()
        await _stmt(db, "DELETE FROM price_reports WHERE day < ?", cut).run()
        rows = (await _stmt(
            db,
            "SELECT reason, COUNT(*) AS c FROM price_reports WHERE traffic_class = 'external' GROUP BY reason",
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
    """Parse, validate and store. Returns (status, body, headers) without touching Response.

    Body-read and parse failures are 400 or 413; store failures are 503. Never raises 500.
    """
    headers = {**REPORT_CORS, "content-type": "application/json"}
    try:
        if request.method == "OPTIONS":
            return 204, {}, {**REPORT_CORS}
        if request.method != "POST":
            return 405, error_body("invalid_argument", "POST only"), {**headers, "allow": "POST, OPTIONS"}
        text = await read_body(request)
        ct = request.headers.get("content-type") if request.headers else None
        raw = parse_body(ct, text)
        client_info = client_info_from_report(raw)
        fields = validate(raw)
        ip = request.headers.get("cf-connecting-ip") if request.headers else None
        ua = request.headers.get("user-agent") if request.headers else None
        rid = await record(env.DB, fields, ip=ip, ua=ua, ua_class=ua_class, src_class=src_class, ref=ref,
                           client_info=client_info)
        return 201, {"ok": True, "id": rid}, headers
    except ReportError as e:
        return e.status, error_body(e.code, e.message), headers
    except Exception:
        return 400, error_body("invalid_argument", "could not read report"), headers
