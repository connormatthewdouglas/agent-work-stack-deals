"""Privacy-safe weekly repeat-caller IDs for the hosted MCP worker (Frosty approved via Bjorn).

On the MCP initialize handshake, if CALLER_ID_SECRET is set, store only (iso_week, hash, days_seen):

    id = HMAC-SHA256(key = secret + ISO week, msg = clientInfo.name | clientInfo.version | network prefix)

truncated to 16 hex characters. The prefix is IPv4 /24 or IPv6 /48 from CF-Connecting-IP.
The raw IP, the prefix and the client name are never stored or logged. A missing secret is a
no-op and never fails the request. House, CI, known bots, GitHub Actions, MCP Registry
health checks (ref=mcp-registry or ref=registry-install, or a registry-like client name),
and the in-house Trial bot (ref=house-dogfood or clientInfo.name lw-house-dogfood-trial)
are excluded using the same classification as the existing stats counters.

days_seen stores comma-separated UTC dates. A hash that made at least one tools/call in the
week is marked with a "+call" suffix (no schema change). callers_3plus_days counts only
hashes seen on 3 or more distinct UTC days that also made a tools/call that week;
initialize-only hashes stay in distinct_callers but not in callers_3plus_days.

A week is covered by tools/call evidence only if it begins after the earliest ISO week
that contains any +call mark. days_seen also lists initialize days, so the exact first
mark calendar day cannot be recovered; using the week after the first marked week is the
first week known to have begun after evidence was being recorded. Weeks that are not
covered publish callers_3plus_days as null with null_reason tools_call_evidence_not_recorded
(never 0) and callers_3plus_days_unfiltered_legacy (the old any-request 3+ day count).
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
from datetime import datetime, timedelta, timezone

from callers import HOUSE_REF_RE, REGISTRY_REFS, is_house, is_house_client

SECRET = "CALLER_ID_SECRET"  # name of the Worker env var that holds the salt, not a secret value
ID_LEN = 16
RETENTION_WEEKS = 18  # ~126 days, in line with the 120-day hits/callers window
REGISTRY_REF = "mcp-registry"  # kept for callers; REGISTRY_REFS also includes registry-install
REGISTRY_NAME_RE = re.compile(r"mcp[\s_-]*registry", re.I)
TOOLS_MARK = "+call"
NULL_REASON_EVIDENCE = "tools_call_evidence_not_recorded"
# Best-effort isolate cache: initialize clientInfo recalled on a later tools/call from the same IP+UA.
# Workers may drop this on a cold isolate; tools/call still works when clientInfo is on the request.
_info_cache = {}


def iso_week(now=None) -> str:
    d = (now or datetime.now(timezone.utc)).date()
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def network_prefix(ip):
    raw = (ip or "").strip()
    if not raw:
        return None
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        return None
    n = 24 if addr.version == 4 else 48
    return str(ipaddress.ip_network((addr, n), strict=False).network_address)


def caller_id(secret, week, name, version, prefix) -> str:
    key = f"{secret}{week}".encode()
    msg = f"{name or ''}|{version or ''}|{prefix or ''}".encode()
    return hmac.new(key, msg, hashlib.sha256).hexdigest()[:ID_LEN]


def excluded(ref, ua_class, src_class, client_info=None) -> bool:
    """Reuse house/bot/CI classification; also drop MCP Registry health checks and GitHub Actions.

    Registry tags are mcp-registry and registry-install. The Trial bot is dropped on
    ref=house-dogfood (house-*) and on clientInfo.name lw-house-dogfood-trial even when untagged.
    """
    if src_class in ("house", "github-actions") or ua_class in ("house", "ci", "known-bot"):
        return True
    if is_house(ref, src_class, client_info):
        return True
    if (ref or "") in REGISTRY_REFS or bool(HOUSE_REF_RE.match(ref or "")):
        return True
    name = str((client_info or {}).get("name") or "")
    if REGISTRY_NAME_RE.search(name) or is_house_client(client_info):
        return True
    return False


def _days_part(seen: str) -> str:
    s = seen or ""
    if s.endswith(TOOLS_MARK):
        s = s[: -len(TOOLS_MARK)]
    return s


def has_tool_call(seen: str) -> bool:
    return (seen or "").endswith(TOOLS_MARK)


def first_marked_week(weeks_seen) -> str | None:
    """Earliest ISO week that has any +call mark, or None if no marks exist yet."""
    marked = [week for week, seens in weeks_seen.items() if any(has_tool_call(s) for s in seens)]
    return min(marked) if marked else None


def evidence_covers_week(week, first_marked) -> bool:
    """True when this ISO week began after tools/call evidence was being recorded.

    The first week that contains a +call mark is itself not covered: the mark may have
    started mid-week, and days_seen mixes initialize days with the tools/call day so the
    exact first mark date is not recoverable. String compare is safe for zero-padded
    ISO week labels (YYYY-Www).
    """
    return first_marked is not None and week > first_marked


def _format_days(days: list[str], saw_tool: bool) -> str:
    body = ",".join(days)
    return body + TOOLS_MARK if saw_tool else body


def remember_client(ip, client_info, now=None, ua=None):
    """Cache initialize clientInfo so a later tools/call from the same IP (and UA, if given) can be marked."""
    info = client_info if isinstance(client_info, dict) else {}
    if not ip or not info.get("name"):
        return
    _info_cache[_cache_key(ip, now, ua)] = {
        "name": info.get("name"),
        "version": info.get("version"),
    }


def recall_client(ip, now=None, ua=None):
    if not ip:
        return {}
    key = _cache_key(ip, now, ua)
    if key in _info_cache:
        return dict(_info_cache[key])
    if ua is not None:
        return dict(_info_cache.get(_cache_key(ip, now, None), {}) or {})
    return {}


def _cache_key(ip, now, ua=None):
    return (str(ip or ""), iso_week(now), str(ua or ""))


def _row(r) -> dict:
    """Plain mutable dict copy. Worker D1 rows can look like dicts but reject item assignment."""
    if hasattr(r, "to_py"):
        r = r.to_py()
    return dict(r)


def _secret(env):
    s = getattr(env, SECRET, None)
    return (str(s) if s is not None else "").strip() or None


def _days(seen: str) -> list[str]:
    return [d for d in _days_part(seen).split(",") if d]


async def record(env, client_info, ip, ref, ua_class, src_class, now=None, *, tool_call=False, ua=None,
                  session_excluded=False):
    """Count one initialize handshake, or mark a tools/call for that week's hash.

    Never raises; no-op without a secret or before the migration. On initialize, clientInfo is
    cached by IP (and UA when given) so a later tools/call can set the +call marker. A tools/call
    with no clientInfo and no cache entry is a no-op (the hash cannot be recomputed).
    """
    try:
        secret = _secret(env)
        if not secret:
            return
        info = client_info if isinstance(client_info, dict) else {}
        now = now or datetime.now(timezone.utc)
        if tool_call and not (info.get("name") or info.get("version")):
            info = recall_client(ip, now, ua) or info
        # Remember initialize clientInfo even when this handshake is excluded, so a later
        # tools/call on this isolate can apply the same house/Trial/registry exclusion.
        if not tool_call:
            remember_client(ip, info, now, ua)
        if session_excluded and tool_call:
            return  # CMEE-66: the initialize that minted this session was excluded (house/Trial/registry/CI)
        if excluded(ref, ua_class, src_class, info):
            return
        prefix = network_prefix(ip)
        if prefix is None:
            return
        if tool_call and not (info.get("name") or info.get("version")):
            return
        week = iso_week(now)
        day = now.date().isoformat()
        h = caller_id(secret, week, info.get("name"), info.get("version"), prefix)
        db = env.DB
        res = (await db.prepare(
            "SELECT iso_week, h, days_seen FROM weekly_callers WHERE iso_week = ? AND h = ?"
        ).bind(week, h).all()).results
        if res:
            row = _row(res[0])
            seen = row.get("days_seen") or ""
            days = _days(seen)
            saw = has_tool_call(seen) or bool(tool_call)
            if day in days and saw == has_tool_call(seen):
                return
            if day not in days:
                days.append(day)
                days.sort()
            await db.prepare(
                "UPDATE weekly_callers SET days_seen = ? WHERE iso_week = ? AND h = ?"
            ).bind(_format_days(days, saw), week, h).run()
        else:
            await db.prepare(
                "INSERT INTO weekly_callers(iso_week, h, days_seen) VALUES (?, ?, ?)"
            ).bind(week, h, _format_days([day], bool(tool_call))).run()
    except Exception:
        pass  # counting never breaks a request


async def stats(db, now=None):
    """Per-ISO-week distinct_callers and callers_3plus_days. Empty before the migration is applied.

    callers_3plus_days is null with null_reason tools_call_evidence_not_recorded when the week
    is not fully covered by tools/call marks (see evidence_covers_week). Never published as 0
    for missing evidence. Covered weeks use 0 only when evidence was recorded and no hash qualified.
    """
    out = {"weekly_callers": []}
    try:
        now = now or datetime.now(timezone.utc)
        cut = iso_week(now - timedelta(weeks=RETENTION_WEEKS))
        await db.prepare("DELETE FROM weekly_callers WHERE iso_week < ?").bind(cut).run()
        rows = (await db.prepare(
            "SELECT iso_week, days_seen FROM weekly_callers"
        ).all()).results
        # Aggregate in Python so the +call marker is not counted as a day, and so
        # callers_3plus_days requires a tools/call that week (no schema change).
        weeks = {}
        seen_by_week = {}
        for r in rows:
            row = _row(r)
            week = row["iso_week"]
            seen = row.get("days_seen") or ""
            bucket = weeks.setdefault(week, {
                "iso_week": week,
                "distinct_callers": 0,
                "callers_3plus_days": 0,
                "unfiltered_3plus": 0,
            })
            bucket["distinct_callers"] += 1
            day_n = len(_days(seen))
            if day_n >= 3:
                bucket["unfiltered_3plus"] += 1
                if has_tool_call(seen):
                    bucket["callers_3plus_days"] += 1
            seen_by_week.setdefault(week, []).append(seen)
        first_marked = first_marked_week(seen_by_week)
        published = []
        for week in sorted(weeks, reverse=True)[:52]:
            b = weeks[week]
            if evidence_covers_week(week, first_marked):
                published.append({
                    "iso_week": week,
                    "distinct_callers": b["distinct_callers"],
                    "callers_3plus_days": b["callers_3plus_days"],
                    "null_reason": None,
                })
            else:
                published.append({
                    "iso_week": week,
                    "distinct_callers": b["distinct_callers"],
                    "callers_3plus_days": None,
                    "null_reason": NULL_REASON_EVIDENCE,
                    "callers_3plus_days_unfiltered_legacy": b["unfiltered_3plus"],
                })
        out["weekly_callers"] = published
    except Exception:
        pass
    return out


# --- CMEE-66: cross-isolate +call marks via a stateless, encrypted Mcp-Session-Id -------------------
# The per-isolate _info_cache is lost when a later tools/call lands on another Worker isolate (or after a
# recycle), so the +call mark was silently skipped. The initialize response now carries an
# Mcp-Session-Id that is the client's (name, version, network prefix, excluded flag) encrypted and
# authenticated under CALLER_ID_SECRET. A compliant Streamable HTTP client echoes it on later requests,
# so any isolate can recompute the same weekly hash. Nothing new is stored: the token lives only with
# the client, is bound to the same coarse network prefix, and expires after SESSION_MAX_AGE_S.
import base64
import json as _json
import secrets as _secrets

SESSION_PREFIX = "lw1."
SESSION_MAX_AGE_S = 8 * 24 * 3600  # one ISO week plus a day of slack
_SESSION_NONCE = 16
_SESSION_TAG = 16


def _skey(secret, label: str) -> bytes:
    return hmac.new(str(secret).encode(), b"weekly-callers-session|" + label.encode(), hashlib.sha256).digest()


def _stream(key: bytes, nonce: bytes, n: int) -> bytes:
    out, i = b"", 0
    while len(out) < n:
        out += hmac.new(key, nonce + i.to_bytes(4, "big"), hashlib.sha256).digest()
        i += 1
    return out[:n]


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def mint_session(env, client_info, ip, ref, ua_class, src_class, now=None):
    """Encrypted session token for an initialize response, or None (no secret, no prefix, bad input). Never raises."""
    try:
        secret = _secret(env)
        if not secret:
            return None
        prefix = network_prefix(ip)
        if prefix is None:
            return None
        info = client_info if isinstance(client_info, dict) else {}
        name, version = info.get("name"), info.get("version")
        if not (name or version):
            return None
        now = now or datetime.now(timezone.utc)
        payload = _json.dumps({
            "n": str(name or ""), "v": str(version or ""), "p": prefix,
            "x": 1 if excluded(ref, ua_class, src_class, info) else 0,
            "t": int(now.timestamp()),
        }, separators=(",", ":")).encode()
        nonce = _secrets.token_bytes(_SESSION_NONCE)
        ct = bytes(a ^ b for a, b in zip(payload, _stream(_skey(secret, "enc"), nonce, len(payload))))
        tag = hmac.new(_skey(secret, "mac"), nonce + ct, hashlib.sha256).digest()[:_SESSION_TAG]
        return SESSION_PREFIX + _b64e(nonce + ct + tag)
    except Exception:
        return None


def open_session(env, token, ip, now=None):
    """Decode a token minted by mint_session. Returns {"client_info": {...}, "excluded": bool} or None.

    None on a missing secret, a foreign/forged/garbled token, an expired token, or a different network
    prefix than the one that initialized (then the caller falls back to the isolate cache as before).
    """
    try:
        secret = _secret(env)
        if not secret or not isinstance(token, str) or not token.startswith(SESSION_PREFIX):
            return None
        raw = _b64d(token[len(SESSION_PREFIX):])
        if len(raw) < _SESSION_NONCE + _SESSION_TAG + 2:
            return None
        nonce, ct, tag = raw[:_SESSION_NONCE], raw[_SESSION_NONCE:-_SESSION_TAG], raw[-_SESSION_TAG:]
        want = hmac.new(_skey(secret, "mac"), nonce + ct, hashlib.sha256).digest()[:_SESSION_TAG]
        if not hmac.compare_digest(tag, want):
            return None
        data = _json.loads(bytes(a ^ b for a, b in zip(ct, _stream(_skey(secret, "enc"), nonce, len(ct)))))
        now = now or datetime.now(timezone.utc)
        age = int(now.timestamp()) - int(data.get("t", 0))
        if age < -300 or age > SESSION_MAX_AGE_S:
            return None
        prefix = network_prefix(ip)
        if prefix is None or data.get("p") != prefix:
            return None
        info = {"name": data.get("n") or "", "version": data.get("v") or ""}
        if not (info["name"] or info["version"]):
            return None
        return {"client_info": info, "excluded": bool(data.get("x"))}
    except Exception:
        return None
