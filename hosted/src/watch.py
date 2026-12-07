"""Hosted-only GPU price watches with signed webhook alerts (free opt-in key; no payment, no email sending).

Pure logic (no Workers imports) so it is unit-tested in CPython; entry.py wires it to D1, fetch and the cron.

Privacy/storage: per key we keep the key's SHA-256 hash, the webhook URL, an optional contact email, the watch
specs, delivered event ids (for dedupe) and per-key daily counts. No call payloads, IPs or user agents.
Signing: the per-key webhook secret is DERIVED, never stored: HMAC-SHA256(WATCH_SIGNING_MASTER, "whsec|" + key_id).
It is returned once at signup; receivers verify X-Lantern-Signature: t=<unix>,v1=hex(HMAC(secret, f"{t}.{body}")).
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

from core import deals as core_deals
from core import eligibility as EL
from core.ids import rate_id

KEY_RE = re.compile(r"^lwk_([0-9a-f]{12})_[A-Za-z0-9_-]{20,64}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}$")
KINDS = ("down", "up", "new")
MAX_WATCHES_PER_KEY = 20
MAX_ALERTS_PER_KEY_PER_DAY = 100
MAX_CALLS_PER_KEY_PER_DAY = 2000
MAX_SIGNUPS_PER_DAY = 200
MAX_POSTS_PER_RUN = 40          # free plan: 50 subrequests per invocation; 3 feed fetches + headroom
SUBREQUEST_BUDGET = 45          # per cron run after the 3 feed fetches: webhook POSTs + 2 DNS lookups per new host
DOH_URL = "https://cloudflare-dns.com/dns-query"
LOOKBACK_DAYS = 7               # failed deliveries are retried on later runs within this window
BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".intranet", ".corp")


class WatchError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


# ---- keys & signing ------------------------------------------------------------------------------------------------
def new_key() -> tuple[str, str]:
    key_id = secrets.token_hex(6)
    return key_id, f"lwk_{key_id}_{secrets.token_urlsafe(24)}"


def key_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def parse_key(key) -> str:
    m = KEY_RE.match(str(key or "").strip())
    if not m:
        raise WatchError("unauthorized", "missing or malformed api_key (get one with create_watch_key)")
    return m.group(1)


def check_key(key: str, stored_hash: str | None) -> bool:
    return bool(stored_hash) and hmac.compare_digest(key_hash(key), stored_hash)


def stats_key_hash(master: str, key_id: str) -> str:
    """Public, non-reversible label for a key in /stats.json (T12): HMAC with the Worker secret, so the 12-hex key_id
    can't be brute-forced from the published value. Stable per key; not the key, its hash, or its key_id."""
    return "k_" + hmac.new(master.encode(), ("stats-v1:" + key_id).encode(), hashlib.sha256).hexdigest()[:16]


def iso_week(day: str) -> str:
    y, w, _ = date.fromisoformat(day).isocalendar()
    return f"{y}-W{w:02d}"


def signing_secret(master: str, key_id: str) -> str:
    if not master:
        raise WatchError("watch_unavailable", "watches are not configured on this deployment")
    return "whsec_" + hmac.new(master.encode("utf-8"), f"whsec|{key_id}".encode("utf-8"), hashlib.sha256).hexdigest()


def sign(secret: str, ts: int, body: str) -> str:
    mac = hmac.new(secret.encode("utf-8"), f"{ts}.{body}".encode("utf-8"), hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def verify(secret: str, header: str, body: str, now: int, tolerance: int = 300) -> bool:
    """Reference verifier for receivers (also used by tests)."""
    parts = dict(p.split("=", 1) for p in (header or "").split(",") if "=" in p)
    try:
        ts = int(parts["t"])
    except (KeyError, ValueError):
        return False
    return abs(now - ts) <= tolerance and hmac.compare_digest(sign(secret, ts, body), header)


# Exact canary receiver. deliver() short-circuits this one destination in-process so the Worker never
# fetches its own workers.dev URL (Cloudflare may block or loop same-zone subrequests). Private-IP
# and DNS checks are not relaxed for any other URL.
CANARY_WEBHOOK_URL = "https://lantern-works-mcp.lantern-works.workers.dev/internal/watch-canary"


def is_canary_url(url) -> bool:
    return str(url or "").strip() == CANARY_WEBHOOK_URL


def canary_watch_hash(master: str, watch_id: str) -> str:
    """Keyed hash of a watch_id for canary receipts (not the raw id, not a signing secret)."""
    return hmac.new((master or "").encode(), f"canary-watch|{watch_id}".encode(), hashlib.sha256).hexdigest()[:16]


# ---- webhook URL safety --------------------------------------------------------------------------------------------
def _ip_literal(host: str):
    h = host.strip("[]")
    try:
        return ipaddress.ip_address(h)
    except ValueError:
        pass
    # inet_aton-style forms browsers/resolvers accept: 2130706433, 0x7f.1, 127.1, 0177.0.0.1
    if re.fullmatch(r"(0x[0-9a-f]+|\d+)(\.(0x[0-9a-f]+|\d+)){0,3}", h, re.I):
        return "numeric"
    return None


def validate_webhook_url(url) -> str:
    url = str(url or "").strip()
    if len(url) > 500:
        raise WatchError("invalid_argument", "webhook_url too long")
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        raise WatchError("invalid_argument", "webhook_url is not a valid URL") from None
    if u.scheme != "https":
        raise WatchError("invalid_argument", "webhook_url must use https")
    host = (u.hostname or "").lower().rstrip(".")
    if not host or u.username or u.password:
        raise WatchError("invalid_argument", "webhook_url needs a host and no user:password")
    if port not in (None, 443):
        raise WatchError("invalid_argument", "webhook_url must use the default https port (443)")
    if host == "localhost" or host.endswith(BLOCKED_HOST_SUFFIXES) or "." not in host and not host.startswith("["):
        raise WatchError("invalid_argument", "webhook_url host must be a public internet name")
    ip = _ip_literal(host)
    if ip == "numeric":
        raise WatchError("invalid_argument", "webhook_url must not be a numeric IP form")
    if ip is not None:
        mapped = getattr(ip, "ipv4_mapped", None) or ip
        if not mapped.is_global or mapped.is_multicast:
            raise WatchError("invalid_argument", "webhook_url must not point at a private, loopback, link-local or reserved IP")
    return url


def resolved_ips_public(answers_by_type: list[dict]) -> bool:
    """DoH JSON answers (A and AAAA): True only if at least one address came back and every address is global
    (no private, loopback, link-local, CGNAT, reserved, multicast or IPv4-mapped private targets)."""
    ips = []
    for doc in answers_by_type:
        for a in (doc or {}).get("Answer") or []:
            if a.get("type") in (1, 28):
                try:
                    ips.append(ipaddress.ip_address(str(a.get("data", "")).strip()))
                except ValueError:
                    return False
    if not ips:
        return False
    for ip in ips:
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast:
            return False
    return True


def validate_email(email):
    if email in (None, ""):
        return None
    email = str(email).strip()
    if not EMAIL_RE.match(email):
        raise WatchError("invalid_argument", "email is optional contact only; it must look like name@example.com")
    return email


# ---- watch specs ---------------------------------------------------------------------------------------------------
def normalize_watch(gpu, max_hourly_usd, region=None, kinds=None, vram_gb=None, tiers=None, in_stock=None) -> dict:
    """T47: a watch is a shared eligibility constraint set (core.eligibility) plus a price cap and change kinds.
    'A100 80GB' (or vram_gb=80) never matches a 40GB row; tiers=['on-demand'] never matches spot; a row confirmed
    sold out never matches; a region without unexpired evidence stays unresolved (no match)."""
    gpu = str(gpu or "").strip()
    if not gpu or len(gpu) > 40:
        raise WatchError("invalid_argument", "gpu is required, e.g. 'H100' or 'A100 80GB' (all words must match the model)")
    try:
        mx = float(max_hourly_usd)
    except (TypeError, ValueError):
        raise WatchError("invalid_argument", "max_hourly_usd must be a number (USD per GPU-hour)") from None
    if not 0 < mx < 1000:
        raise WatchError("invalid_argument", "max_hourly_usd must be between 0 and 1000")
    if isinstance(kinds, str):
        kinds = [k.strip() for k in kinds.split(",") if k.strip()]
    kinds = list(dict.fromkeys(kinds or ["down"]))
    bad = [k for k in kinds if k not in KINDS]
    if bad:
        raise WatchError("invalid_argument", f"kinds must be among {', '.join(KINDS)}")
    try:
        c = EL.normalize(gpu=gpu, vram_gb=vram_gb, tiers=tiers, region=region, in_stock=in_stock or "exclude_sold_out")
    except EL.EligibilityError as e:
        raise WatchError("invalid_argument", str(e)) from None
    if c["in_stock"] == "ignore":
        raise WatchError("invalid_argument", "in_stock must be exclude_sold_out (default) or require for a watch")
    return {"gpu": gpu, "max_hourly_usd": round(mx, 6), "region": c.get("region"), "kinds": kinds,
            "vram_gb": c.get("vram_gb"), "tiers": c.get("tiers"), "in_stock": c["in_stock"]}


def check_known_gpu(prices_doc: dict, spec: dict) -> None:
    """re30 b: a GPU form no tracked rate has (after SXM4->SXM, PCIe5->PCIe folding) is not_found, as in compare."""
    c = EL.normalize(gpu=spec["gpu"], vram_gb=spec.get("vram_gb"))
    rates = (prices_doc or {}).get("rates") or []
    if not rates:
        return
    for r in rates:
        if set(c["gpu"]) <= set(EL._tokens(r.get("gpu"))) and ("vram_gb" not in c or r.get("vram_gb") == c["vram_gb"]):
            return
    models = sorted({f"{r.get('gpu')} {r.get('vram_gb')}GB" if r.get("vram_gb") else str(r.get("gpu")) for r in rates})
    raise WatchError("not_found", f"No tracked price for GPU '{spec['gpu']}'" + (f" with {c['vram_gb']}GB" if "vram_gb" in c else "")
                     + f". Tracked models: {', '.join(models)}")


def _sql_null(v) -> bool:
    """True when a D1 LEFT JOIN produced a SQL NULL. workerd exposes that as JsNull (falsy, `is not None`,
    not an int/float), so eligibility.normalize must not treat it as a provided value."""
    if v is None or v == "":
        return True
    if isinstance(v, (int, float, bool, str, list, tuple, dict, bytes)):
        return False
    return not v


def constraints(spec: dict) -> dict:
    """The eligibility constraints of a stored watch (older watches: gpu/region only; reserved never matches)."""
    tiers, vram, region, stock = spec.get("tiers"), spec.get("vram_gb"), spec.get("region"), spec.get("in_stock")
    if _sql_null(tiers):
        tiers = None
    elif isinstance(tiers, str):
        tiers = [t for t in tiers.split(",") if t]
    if _sql_null(vram):
        vram = None
    if _sql_null(region):
        region = None
    if _sql_null(stock):
        stock = None
    return EL.normalize(gpu=spec["gpu"], vram_gb=vram,
                        tiers=tiers or [t for t in EL.TIER_CLASSES if t != "reserved"],
                        region=region, in_stock=stock or "exclude_sold_out")


def rate_facts(prices_doc: dict, now=None) -> dict:
    """rate_id -> eligibility facts (vram, tier class, guarded stock and regions) for alert matching."""
    out = {}
    for r in (prices_doc or {}).get("rates") or []:
        out[rate_id({**r, "vendor": r.get("advertiser")})] = EL.facts(r, now)
    return out


def rate_regions(prices_doc: dict) -> dict:
    """Legacy: rate_id -> set of published region codes (only rates that publish regions)."""
    return {k: set(v["regions"]) for k, v in rate_facts(prices_doc).items() if v.get("regions")}


def _ev_facts(ev: dict, facts: dict) -> dict:
    f = (facts or {}).get(ev.get("rate_id"))
    if isinstance(f, dict):
        return {**f, "gpu": ev.get("gpu") or f.get("gpu"), "price_age_hours": 0.0}
    # no facts pushed for this rate: only the event's own fields are known (unknown vram/stock never pass as known)
    return {"gpu": ev.get("gpu"), "vram_gb": None, "tier_class": core_deals.tier_class({"tier": ev.get("tier")}),
            "in_stock": None, "regions": sorted(f) if isinstance(f, (list, tuple, set)) and f else None, "price_age_hours": 0.0}


def current_matches(prices_doc: dict, spec: dict, limit: int = 5) -> list[dict]:
    """Rates already at or under the threshold AND eligible when the watch is created (reported, never alerted)."""
    c = constraints(spec)
    rows = []
    for r in (prices_doc or {}).get("rates") or []:
        h = r.get("hourly_equiv_usd")
        if not isinstance(h, (int, float)) or h > spec["max_hourly_usd"]:
            continue
        res = EL.evaluate(r, c)
        if not res["eligible"]:
            continue
        rows.append({"rate_id": rate_id({**r, "vendor": r.get("advertiser")}), "vendor": r.get("advertiser"), "gpu": r.get("gpu"),
                     "vram_gb": r.get("vram_gb"), "tier": r.get("tier"), "hourly_usd": h, "source_url": r.get("source_url"),
                     "unknown": [u["constraint"] for u in res["unknown"]]})
    return sorted(rows, key=lambda x: x["hourly_usd"])[:limit]


def candidate_events(latest_doc: dict, history_doc: dict, today: str) -> list[dict]:
    """Price-change events (T38 ids) from the last LOOKBACK_DAYS of history plus today's newly tracked rates."""
    since = (date.fromisoformat(today) - timedelta(days=LOOKBACK_DAYS)).isoformat()
    evs = {}
    if history_doc:
        # price_changes caps at 200; walk the cursor so nothing in the window is dropped
        first = core_deals.price_changes(None, history_doc, since=since, limit=200)
        for c in first["changes"]:
            if c.get("direction") in KINDS:  # P92: rekey events are not price-watch alerts (push accepts down/up/new)
                evs[c["event_id"]] = c
        cur = first.get("next_cursor")
        while cur and first.get("has_more"):
            page = core_deals.price_changes(None, history_doc, cursor=cur, limit=200)
            for c in page["changes"]:
                if c.get("direction") in KINDS:
                    evs[c["event_id"]] = c
            cur, first = page["next_cursor"], page
    if latest_doc:
        for c in core_deals.price_changes(latest_doc, None, limit=200)["changes"]:
            if c["direction"] == "new" and c.get("event_id"):
                evs.setdefault(c["event_id"], c)
    return sorted(evs.values(), key=lambda c: (c.get("date") or "", c["event_id"]))


def after_baseline(watch: dict, ev: dict) -> bool:
    """Only events published after the watch was created: history events by T38 seq, newly tracked rates (latest
    feed, no seq) by feed date. Rates already under the threshold at creation are reported, not alerted."""
    if isinstance(ev.get("seq"), int):
        return ev["seq"] > int(watch.get("baseline_seq") or 0)
    return (ev.get("date") or "") > (watch.get("baseline_day") or "")


def match(spec: dict, ev: dict, facts: dict) -> str | None:
    """Alert reason or None. Fires when an ELIGIBLE rate (core.eligibility, same contract as compare/estimate) crosses
    at/under max_hourly_usd, or a change of a watched kind lands at/under it. facts: rate_id -> eligibility facts
    (legacy pushes: rate_id -> region list)."""
    if not after_baseline(spec, ev):
        return None
    try:
        c = constraints(spec)
    except EL.EligibilityError:
        return None  # invalid stored watch: skip it; do not 500 the whole batch
    if not EL.check(_ev_facts(ev, facts), c)["eligible"]:
        return None
    to, frm, mx, d = ev.get("to_hourly_usd"), ev.get("from_hourly_usd"), spec["max_hourly_usd"], ev.get("direction")
    if to is None or to > mx:
        return None
    if d == "new":
        return "new_at_or_below_max"
    if frm is not None and frm > mx:
        return "crossed_below_max"
    if d in spec["kinds"]:
        return "price_change_at_or_below_max"
    return None


def payload(watch: dict, ev: dict, reason: str, sent_at: str) -> dict:
    return {"type": "lantern_works.price_watch.alert", "version": 1, "watch_id": watch["watch_id"],
            "event_id": ev["event_id"], "rate_id": ev.get("rate_id"), "reason": reason,
            "watch": {k: watch.get(k) for k in ("gpu", "region", "max_hourly_usd", "kinds")},
            "change": {k: ev.get(k) for k in ("date", "vendor", "gpu", "tier", "direction", "from_hourly_usd",
                                              "to_hourly_usd", "change_pct", "source_url")},
            "scope": "tracked providers only (not the whole market); confirm on the vendor page before spending",
            "sent_at": sent_at}


def plan_deliveries(watches: list[dict], events: list[dict], delivered: set, regions: dict, alerts_today: dict,
                    max_posts: int = MAX_POSTS_PER_RUN) -> list[tuple[dict, dict, str]]:
    """(watch, event, reason) to send this run. Never includes an already-delivered (watch_id, event_id); respects
    the per-key daily alert cap and the per-run subrequest budget."""
    out, per_key = [], dict(alerts_today)
    for w in sorted(watches, key=lambda w: w["watch_id"]):
        for ev in events:
            if len(out) >= max_posts:
                return out
            if (w["watch_id"], ev["event_id"]) in delivered:
                continue
            reason = match(w, ev, regions)
            if not reason:
                continue
            if per_key.get(w["key_id"], 0) >= MAX_ALERTS_PER_KEY_PER_DAY:
                break
            per_key[w["key_id"]] = per_key.get(w["key_id"], 0) + 1
            out.append((w, ev, reason))
    return out


MAX_PUSH_EVENTS = 25            # per /internal/watch-events request: keeps each Worker invocation tiny
MAX_PUSH_BYTES = 65536
PUSH_EVENT_KEYS = ("event_id", "seq", "date", "rate_id", "vendor", "gpu", "tier", "direction", "from_hourly_usd",
                   "to_hourly_usd", "change_pct", "source_url")


FACT_KEYS = ("gpu", "vram_gb", "tier_class", "in_stock", "regions", "availability_age_hours", "price_age_hours")


def parse_push(body: str, header: str, secret: str, now: int) -> tuple[list[dict], dict]:
    """Authenticate (HMAC-SHA256 over 't.body', 5-minute window, same format as alert signatures) and validate a
    pushed event batch. Returns (events, regions {rate_id: [codes]}). Raises WatchError on anything off."""
    if not secret:
        raise WatchError("unavailable", "push not configured")
    if len(body.encode()) > MAX_PUSH_BYTES:
        raise WatchError("invalid_argument", "batch too large")
    if not verify(secret, header or "", body, now):
        raise WatchError("unauthorized", "bad push signature")
    try:
        doc = json.loads(body)
    except ValueError:
        raise WatchError("invalid_argument", "body is not JSON")
    evs = doc.get("events") if isinstance(doc, dict) else None
    if not isinstance(evs, list) or len(evs) > MAX_PUSH_EVENTS:
        raise WatchError("invalid_argument", f"events must be a list of at most {MAX_PUSH_EVENTS}")
    out = []
    for e in evs:
        if not isinstance(e, dict) or not isinstance(e.get("event_id"), str) or e.get("direction") not in KINDS:
            raise WatchError("invalid_argument", "bad event")
        out.append({k: e.get(k) for k in PUSH_EVENT_KEYS})
    regions = doc.get("regions") or {}
    if not isinstance(regions, dict):
        raise WatchError("invalid_argument", "regions must be an object")
    facts = {str(k): tuple(str(x) for x in v) for k, v in regions.items() if isinstance(v, list)}
    rf = doc.get("facts") or {}
    if not isinstance(rf, dict):
        raise WatchError("invalid_argument", "facts must be an object")
    for k, v in rf.items():
        if isinstance(v, dict):
            facts[str(k)] = {f: v.get(f) for f in FACT_KEYS}
    return out, facts


def new_watch_id() -> str:
    return "w_" + secrets.token_hex(8)


def dumps(o) -> str:
    return json.dumps(o, separators=(",", ":"), sort_keys=True)


# ---- T49: bounded retries, fair continuation, defined outcomes --------------------------------------------------
MAX_ATTEMPTS = 6                # per (watch, event); then 'expired'
RETRY_EXPIRY_HOURS = 72         # no attempt after 72 h from the first one; then 'expired'
RETRY_BASE_MIN = 15             # backoff 15 m, 1 h, 4 h, 16 h, 24 h ... (x4, capped 24 h); Retry-After honoured up to 24 h
MAX_POSTS_PER_HOST_PER_RUN = 10  # one receiver can never take the whole run
MAX_PLAN = 400                  # candidates considered per run; POSTs stay capped at MAX_POSTS_PER_RUN
OUTCOMES = ("acked", "retry", "rejected", "expired", "blocked")


def classify(status: int | None, error: bool = False) -> str:
    """HTTP result -> outcome. 2xx acked; 408/425/429/5xx/network/timeouts retry; any other status (3xx are not followed,
    4xx) is a permanent rejection: never retried."""
    if error or status is None:
        return "retry"
    s = int(status)
    if 200 <= s < 300:
        return "acked"
    if s in (408, 425, 429) or s >= 500:
        return "retry"
    return "rejected"


def _ts(iso: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")) if iso else None
    except ValueError:
        return None


def next_attempt(attempts: int, first_at: str, now: datetime, retry_after_s: float | None = None) -> str | None:
    """ISO time of the next allowed attempt after `attempts` failed tries, or None when retries are exhausted/expired."""
    if attempts >= MAX_ATTEMPTS:
        return None
    first = _ts(first_at) or now
    delay = min(RETRY_BASE_MIN * 60 * (4 ** max(attempts - 1, 0)), 86400)
    if retry_after_s is not None and retry_after_s > 0:
        delay = max(delay, min(float(retry_after_s), 86400))
    nxt = now + timedelta(seconds=delay)
    if nxt > first + timedelta(hours=RETRY_EXPIRY_HOURS):
        return None
    return nxt.isoformat(timespec="seconds").replace("+00:00", "Z")


def retry_after_seconds(v) -> float | None:
    try:
        return float(str(v).strip()) if v not in (None, "") else None
    except ValueError:
        return None


def plan_fair(watches: list[dict], events: list[dict], delivered: set, facts: dict, alerts_today: dict,
              attempts: dict, now: datetime, max_posts: int = MAX_POSTS_PER_RUN) -> tuple[list[tuple[dict, dict, str]], int]:
    """(plan, backlog). Every due (watch, event) match is a candidate; never-tried pairs go first, then the least
    recently tried, so failing early recipients cannot starve later ones; at most MAX_POSTS_PER_HOST_PER_RUN per
    receiver host. attempts: {(watch_id, event_id): {attempts, first_at, last_at, next_at, done}}. backlog = due
    matches left for a later run."""
    cands = []
    for w in watches:
        for ev in events:
            k = (w["watch_id"], ev["event_id"])
            if k in delivered:
                continue
            a = attempts.get(k) or {}
            if a.get("done"):
                continue
            nxt = _ts(a.get("next_at"))
            if nxt and nxt > now:
                continue
            reason = match(w, ev, facts)
            if reason:
                cands.append((int(a.get("attempts") or 0), a.get("last_at") or "", ev.get("date") or "", w["watch_id"], ev["event_id"], w, ev, reason))
    cands.sort(key=lambda c: c[:5])
    out, per_key, per_host = [], dict(alerts_today), {}
    for *_, w, ev, reason in cands:
        if len(out) >= max_posts:
            break
        if per_key.get(w["key_id"], 0) >= MAX_ALERTS_PER_KEY_PER_DAY:
            continue
        host = (urlsplit(w.get("webhook_url") or "").hostname or "").lower()
        if per_host.get(host, 0) >= MAX_POSTS_PER_HOST_PER_RUN:
            continue
        per_key[w["key_id"]] = per_key.get(w["key_id"], 0) + 1
        per_host[host] = per_host.get(host, 0) + 1
        out.append((w, ev, reason))
    return out, len(cands) - len(out)
