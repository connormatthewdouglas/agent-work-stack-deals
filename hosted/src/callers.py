"""Anonymized distinct-caller counting for the hosted worker (Frosty approved 2026-11-10).

Per UTC day, a random salt is created in D1 (caller_salts) on first use and deleted once the day is over, so hashes
from different days cannot be linked. Each counted request stores only sha256(salt | ip | user-agent) beside the
coarse buckets the T51 counters already use. The raw IP and user agent are never stored, logged or returned, and
neither is the salt. House traffic (src_class=house or github-actions, or a house ref tag) is not counted at all. src_class is decided in entry before this function runs, so a house or Actions IP is never hashed. No secret is needed.
"""
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from house_net import HOUSE_SRC_CLASSES

RETENTION_DAYS = 120  # same as hits
HOUSE_REF_RE = re.compile(r"^(ci|qa|test|smoke|house-[a-z0-9_-]*|t\d+(-[a-z0-9_-]*)?)$")
HOUSE_REF_EXACT = frozenset({"pulse-check", "job-cost-docs"})
# Official MCP Registry install tag; excluded from weekly/demand the same way as mcp-registry.
REGISTRY_REFS = frozenset({"mcp-registry", "registry-install"})
# In-house Trial bot (clientInfo.name). Anchored exact match, case-insensitive.
HOUSE_CLIENT_RE = re.compile(r"^lw-house-dogfood-trial$", re.I)
_salt = {}  # isolate cache: {day: salt}; holds at most today's salt


def today():
    return datetime.now(timezone.utc).date().isoformat()


def client_name(client_info=None) -> str:
    """clientInfo.name from an MCP initialize payload, or empty."""
    if not isinstance(client_info, dict):
        return ""
    return str(client_info.get("name") or "").strip()


def is_house_client(client_info=None) -> bool:
    """True for the in-house Trial bot clientInfo.name (lw-house-dogfood-trial)."""
    return bool(HOUSE_CLIENT_RE.fullmatch(client_name(client_info)))


def is_house(ref, src_class, client_info=None):
    """True for src_class=house or github-actions, or a house ref: ci, qa*, test, smoke, house-*, readonly-*, t<N>/t<N>-*, pulse-check, job-cost-docs, or the Trial client name.

    github-actions is set in entry when CF-Connecting-IP is in the baked Actions CIDR list;
    house is also set when the IP is in the HOUSE_IPS secret. Classification happens before hashing.
    ref=mcp-registry and ref=registry-install are not house (they are excluded separately on the weekly and demand paths).
    """
    r = ref or ""
    return (
        src_class in HOUSE_SRC_CLASSES
        or bool(HOUSE_REF_RE.match(r))
        or r.startswith("readonly-")
        or r.startswith("qa")
        or r in HOUSE_REF_EXACT
        or is_house_client(client_info)
    )


def caller_hash(salt, ip, ua):
    return hashlib.sha256(f"{salt}\n{ip or ''}\n{ua or ''}".encode()).hexdigest()


async def _day_salt(db, day):
    if day in _salt:
        return _salt[day]
    await db.prepare("DELETE FROM caller_salts WHERE day < ?").bind(day).run()  # yesterday's salt is gone for good
    await db.prepare("INSERT OR IGNORE INTO caller_salts(day, salt) VALUES (?, ?)").bind(day, secrets.token_hex(32)).run()
    rows = (await db.prepare("SELECT salt FROM caller_salts WHERE day = ?").bind(day).all()).results
    salt = rows[0]["salt"] if isinstance(rows[0], dict) else rows[0].salt
    _salt.clear()
    _salt[day] = salt
    return salt


async def record(db, kind, ref, ua_class, src_class, ip, ua, day=None, client_info=None):
    """Count one request. Never raises; does nothing for house traffic or before the migration is applied."""
    if is_house(ref, src_class, client_info):
        return
    day = day or today()
    try:
        h = caller_hash(await _day_salt(db, day), ip, ua)
        await db.prepare("INSERT OR IGNORE INTO callers(day, kind, ref, ua_class, src_class, h) VALUES (?, ?, ?, ?, ?, ?)"
                         ).bind(day, kind, ref, ua_class, src_class, h).run()
    except Exception:
        pass  # counting never breaks a request


def _get(r, k):
    return r[k] if isinstance(r, dict) else getattr(r, k)


async def stats(db, day=None):
    """Daily distinct-caller counts (no hashes, no salt). Empty lists before the migration is applied."""
    out = {"callers_daily": [], "callers": []}
    try:
        cut = (datetime.fromisoformat(day or today()).date() - timedelta(days=RETENTION_DAYS)).isoformat()
        await db.prepare("DELETE FROM callers WHERE day < ?").bind(cut).run()
        await db.prepare("DELETE FROM caller_salts WHERE day < ?").bind(day or today()).run()
        rows = (await db.prepare("SELECT day, COUNT(DISTINCT h) AS c FROM callers GROUP BY day ORDER BY day DESC LIMIT 400").all()).results
        out["callers_daily"] = [{"day": _get(r, "day"), "distinct_callers": _get(r, "c")} for r in rows]
        rows = (await db.prepare("SELECT day, kind, ref, ua_class, src_class, COUNT(DISTINCT h) AS c FROM callers "
                                 "GROUP BY day, kind, ref, ua_class, src_class ORDER BY day DESC, kind, ref, ua_class, src_class LIMIT 5000").all()).results
        out["callers"] = [{"day": _get(r, "day"), "kind": _get(r, "kind"), "ref": _get(r, "ref"), "ua_class": _get(r, "ua_class"),
                           "src_class": _get(r, "src_class"), "distinct_callers": _get(r, "c")} for r in rows]
    except Exception:
        pass
    return out
