"""D1 + webhook glue for hosted price watches (see watch.py). Free-plan sized: few queries per invocation,
multi-row statements, <= 40 webhook POSTs per cron run. `fetch_fn` is injected so tests run in CPython."""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone

import watch as W

MAX_BIND = 90  # D1 caps bound parameters per statement at 100

TOOL_SPECS = [
    ("create_watch_key",
     "Hosted only, free, opt-in. Register a webhook for GPU price alerts and get an api_key plus a webhook signing "
     "secret (both shown ONCE; store them). webhook_url must be public https. email is optional contact only (no mail "
     "is sent). No payment. Stored: a hash of the key, the webhook URL, optional email, your watches and per-key counts.",
     {"webhook_url": {"type": "string"}, "email": {"type": "string"}}, ["webhook_url"]),
    ("watch_price",
     "Hosted only. Alert your webhook (signed POST) after the daily refresh when a tracked rate for `gpu` crosses at "
     "or below max_hourly_usd, or a change of a watched kind (down/up/new; default down) lands at or below it. "
     "Only ELIGIBLE rates match (same contract as compare/estimate): every word of gpu must match the model; "
     "'A100 80GB' or vram_gb=80 never matches a 40GB row; tiers (on-demand, community, marketplace, interruptible/spot, "
     "dedicated-monthly, reserved; default all but reserved) never matches another class; a row confirmed sold out never "
     "matches (in_stock='require' also skips unknown stock). region: code from availability.available_regions; a rate "
     "with no unexpired region evidence stays unresolved and never matches. "
     "Each event is delivered at most once per watch (dedupe on event_id). Pass api_key or an Authorization: Bearer header.",
     {"gpu": {"type": "string"}, "max_hourly_usd": {"type": "number"}, "region": {"type": "string"},
      "vram_gb": {"type": "integer"}, "tiers": {"type": "array", "items": {"type": "string"}},
      "in_stock": {"type": "string", "enum": ["exclude_sold_out", "require"]},
      "kinds": {"type": "array", "items": {"type": "string", "enum": list(W.KINDS)}}, "api_key": {"type": "string"}},
     ["gpu", "max_hourly_usd"]),
    ("list_watches", "Hosted only. Your watches and per-key alert counts.", {"api_key": {"type": "string"}}, []),
    ("delete_watch", "Hosted only. Delete one of your watches by watch_id.",
     {"watch_id": {"type": "string"}, "api_key": {"type": "string"}}, ["watch_id"]),
]
NAMES = {n for n, *_ in TOOL_SPECS}
OUTPUT_SCHEMA = {"type": "object", "required": ["ok"], "additionalProperties": True,
                 "properties": {"ok": {"type": "boolean"},
                                "error": {"type": "object", "required": ["code", "message"],
                                          "properties": {"code": {"type": "string"}, "message": {"type": "string"}}}}}


def tool_list():
    return [{"name": n, "description": d, "inputSchema": {"type": "object", "properties": p, **({"required": r} if r else {})},
             "outputSchema": OUTPUT_SCHEMA, "annotations": {"readOnlyHint": n == "list_watches", "openWorldHint": True}}
            for n, d, p, r in TOOL_SPECS]


def _today():
    return datetime.now(timezone.utc).date().isoformat()


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rows(res):
    """Plain mutable dicts only. Python Worker D1 rows can look like dicts (JsProxy) but reject item
    assignment; deliver() and list_watches write kinds/tiers on the row, which becomes an uncaught 500."""
    rows = getattr(res, "results", res) or []
    if hasattr(rows, "to_py"):
        rows = rows.to_py()
    out = []
    for r in rows:
        if hasattr(r, "to_py"):
            r = r.to_py()
        d = dict(r)
        # workerd D1 SQL NULL is JsNull (falsy, not Python None). Coerce to None so
        # json.dumps of an alert payload does not TypeError after a match.
        for k, v in d.items():
            if v is not None and W._sql_null(v) and not isinstance(v, str):
                d[k] = None
        out.append(d)
    return out


def _stmt(db, sql, a):
    """D1 rejects a Python None bound from Pyodide (it arrives as JS undefined): inline NULL for None args."""
    if any(x is None for x in a):
        parts, out = sql.split("?"), []
        assert len(parts) == len(a) + 1, "placeholder count"
        sql, keep = parts[0], []
        for x, rest in zip(a, parts[1:]):
            sql += ("NULL" if x is None else "?") + rest
            if x is not None:
                keep.append(x)
        a = keep
    st = db.prepare(sql)
    return st.bind(*a) if a else st


# T47: watch eligibility constraints live in their own table (additive; no ALTER on the live watches table)
CONSTRAINTS_DDL = ("CREATE TABLE IF NOT EXISTS watch_constraints (watch_id TEXT PRIMARY KEY, vram_gb INTEGER, tiers TEXT, "
                   "in_stock TEXT)")

ATTEMPTS_DDL = ("CREATE TABLE IF NOT EXISTS watch_attempts (watch_id TEXT NOT NULL, event_id TEXT NOT NULL, attempts INTEGER NOT NULL, "
                "first_at TEXT NOT NULL, last_at TEXT NOT NULL, last_outcome TEXT NOT NULL, next_at TEXT, done INTEGER NOT NULL DEFAULT 0, "
                "PRIMARY KEY (watch_id, event_id))")
OPS_DDL = "CREATE TABLE IF NOT EXISTS watch_ops (k TEXT PRIMARY KEY, v TEXT)"
CANARY_DDL = ("CREATE TABLE IF NOT EXISTS watch_canary (event_id TEXT NOT NULL, watch_id_hash TEXT NOT NULL, "
              "received_at TEXT NOT NULL, PRIMARY KEY (event_id, watch_id_hash))")


def _hdr(headers, name: str) -> str:
    if headers is None:
        return ""
    get = getattr(headers, "get", None)
    if not callable(get):
        return ""
    return (get(name) or get(name.lower()) or get(name.title()) or "") if name else ""


async def canary_ingest(env, body: str, headers, now=None) -> tuple[int, dict]:
    """Verify a signed watch alert and record event_id + watch_id hash + timestamp only. No payload stored."""
    db = env.WATCH_DB
    master = getattr(env, "WATCH_SIGNING_MASTER", None)
    if not master:
        return 503, {"ok": False, "error": "unavailable"}
    await _run(db, CANARY_DDL)
    body = body if isinstance(body, str) else ""
    watch_id = _hdr(headers, "x-lantern-watch-id")
    event_id = _hdr(headers, "x-lantern-event-id")
    sig = _hdr(headers, "x-lantern-signature")
    if not watch_id or not event_id or not isinstance(watch_id, str) or not isinstance(event_id, str):
        return 400, {"ok": False, "error": "invalid_argument"}
    row = await _first(db, "SELECT key_id FROM watches WHERE watch_id = ?", watch_id)
    if not row:
        return 401, {"ok": False, "error": "unauthorized"}
    ts = int(now if now is not None else time.time())
    if not W.verify(W.signing_secret(master, row["key_id"]), sig, body, ts):
        return 401, {"ok": False, "error": "unauthorized"}
    received_at = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    await _run(db, "INSERT INTO watch_canary(event_id, watch_id_hash, received_at) VALUES (?, ?, ?) "
               "ON CONFLICT(event_id, watch_id_hash) DO UPDATE SET received_at = excluded.received_at",
               event_id, W.canary_watch_hash(master, watch_id), received_at)
    return 200, {"ok": True}


async def canary_stats(env) -> dict:
    """Counts and last-received-at only: no event ids, watch ids, hashes, or payloads."""
    db = env.WATCH_DB
    await _run(db, CANARY_DDL)
    row = await _first(db, "SELECT COUNT(*) AS n, MAX(received_at) AS last_received_at FROM watch_canary") or {}
    return {"ok": True, "received": int(row.get("n") or 0), "last_received_at": row.get("last_received_at")}


async def _all(db, sql, *a):
    return _rows(await _stmt(db, sql, a).all())


async def _first(db, sql, *a):
    r = _rows(await _stmt(db, sql, a).all())
    return r[0] if r else None


async def _run(db, sql, *a):
    return await _stmt(db, sql, a).run()


async def _host_is_public(url, fetch_fn) -> bool:
    """Resolve the webhook host over DNS-over-HTTPS (A + AAAA) and require every address to be public. Literal IPs
    were already checked by W.validate_webhook_url. Fails closed: no fetch, a DoH error or no answers -> False."""
    host = (W.urlsplit(url).hostname or "").lower().rstrip(".")
    if W._ip_literal(host) is not None:
        return True
    if fetch_fn is None:
        return False
    docs = []
    try:
        for t in ("A", "AAAA"):
            r = await fetch_fn(f"{W.DOH_URL}?name={host}&type={t}", method="GET", headers={"accept": "application/dns-json"})
            if not 200 <= int(r.status) < 300:
                return False
            docs.append(json.loads(await r.text()))
    except Exception:
        return False
    return W.resolved_ips_public(docs)


async def _bump(db, key_id, metric, n=1):
    await _run(db, "INSERT INTO watch_key_counters(key_id, day, metric, n) VALUES (?, ?, ?, ?) "
                   "ON CONFLICT(key_id, day, metric) DO UPDATE SET n = n + excluded.n", key_id, _today(), metric, n)


async def _auth(db, args, bearer, count_stats=True):
    key = args.get("api_key") or bearer
    key_id = W.parse_key(key)
    row = await _first(db, "SELECT k.key_hash, k.disabled, COALESCE(c.n, 0) AS calls FROM watch_keys k "
                           "LEFT JOIN watch_key_counters c ON c.key_id = k.key_id AND c.day = ? AND c.metric = 'calls' "
                           "WHERE k.key_id = ?", _today(), key_id)
    if not row or not W.check_key(key, row["key_hash"]) or row["disabled"]:
        raise W.WatchError("unauthorized", "unknown or disabled api_key")
    if row["calls"] >= W.MAX_CALLS_PER_KEY_PER_DAY:
        raise W.WatchError("rate_limited", "daily call limit for this key reached; try again tomorrow (UTC)")
    if count_stats:
        await _bump(db, key_id, "calls")
    return key_id


async def bump_pricing(env, args, bearer, count_stats=True):
    """T51: weekly per-key activity for pricing tools too. A bad or missing key never fails the pricing call."""
    if not count_stats:
        return
    try:
        key = args.get("api_key") or bearer
        key_id = W.parse_key(key)
        row = await _first(env.WATCH_DB, "SELECT key_hash, disabled FROM watch_keys WHERE key_id = ?", key_id)
        if row and not row["disabled"] and W.check_key(key, row["key_hash"]):
            await _bump(env.WATCH_DB, key_id, "pricing_calls")
    except Exception:
        pass


async def call(name, args, env, bearer, feeds, fetch_fn=None, count_stats=True):
    """Run one hosted watch tool. feeds: async () -> (prices_doc, history_doc, latest_doc).

    count_stats=False skips public counter increments (house-dogfood / Trial bot) but still
    performs the tool action.
    """
    db = env.WATCH_DB
    try:
        if name == "create_watch_key":
            url = W.validate_webhook_url(args.get("webhook_url"))
            email = W.validate_email(args.get("email"))
            if not await _host_is_public(url, fetch_fn):
                raise W.WatchError("invalid_argument", "webhook_url host must resolve only to public IPs (private, loopback, link-local and reserved addresses are blocked)")
            master = getattr(env, "WATCH_SIGNING_MASTER", None)
            n = await _first(db, "SELECT n FROM watch_metrics WHERE day = ? AND metric = 'signups'", _today())
            if n and n["n"] >= W.MAX_SIGNUPS_PER_DAY:
                raise W.WatchError("rate_limited", "signup limit for today reached; try again tomorrow (UTC)")
            key_id, key = W.new_key()
            secret = W.signing_secret(master, key_id)
            await _run(db, "INSERT INTO watch_keys(key_id, key_hash, webhook_url, email, created_at, disabled) VALUES (?, ?, ?, ?, ?, 0)",
                       key_id, W.key_hash(key), url, email, _now_iso())
            if count_stats:
                await _run(db, "INSERT INTO watch_metrics(day, metric, n) VALUES (?, 'signups', 1) "
                               "ON CONFLICT(day, metric) DO UPDATE SET n = n + 1", _today())
            return {"ok": True, "key_id": key_id, "api_key": key, "webhook_signing_secret": secret,
                    "shown_once": "Store api_key and webhook_signing_secret now; they cannot be shown again.",
                    "signature": "Header X-Lantern-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256(secret, '<t>.<raw body>')>. "
                                 "Reject if t is more than 5 minutes old. X-Lantern-Event-Id is the dedupe key.",
                    "next": "call watch_price(gpu, max_hourly_usd, api_key=...)"}
        key_id = await _auth(db, args, bearer, count_stats=count_stats)
        if name == "watch_price":
            spec = W.normalize_watch(args.get("gpu"), args.get("max_hourly_usd"), args.get("region"), args.get("kinds"),
                                     args.get("vram_gb"), args.get("tiers"), args.get("in_stock"))
            have = await _first(db, "SELECT COUNT(*) AS n FROM watches WHERE key_id = ?", key_id)
            if have and have["n"] >= W.MAX_WATCHES_PER_KEY:
                raise W.WatchError("rate_limited", f"at most {W.MAX_WATCHES_PER_KEY} watches per key")
            prices, history, latest = await feeds()
            W.check_known_gpu(prices, spec)
            wid = W.new_watch_id()
            base_seq = max([int(c.get("seq") or 0) for c in (history or {}).get("changes") or []] or [0])
            base_day = (latest or {}).get("date") or _today()
            await _run(db, "INSERT INTO watches(watch_id, key_id, gpu, region, max_hourly_usd, kinds, baseline_seq, baseline_day, created_at) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", wid, key_id, spec["gpu"], spec["region"],
                       spec["max_hourly_usd"], ",".join(spec["kinds"]), base_seq, base_day, _now_iso())
            await _run(db, CONSTRAINTS_DDL)
            await _run(db, "INSERT OR REPLACE INTO watch_constraints(watch_id, vram_gb, tiers, in_stock) VALUES (?, ?, ?, ?)",
                       wid, spec["vram_gb"], ",".join(spec["tiers"] or []) or None, spec["in_stock"])
            return {"ok": True, "watch": {"watch_id": wid, **spec},
                    "current_matches": W.current_matches(prices, spec),
                    "note": "current_matches are already at or below your max and are NOT alerted; alerts cover changes "
                            "published after now (checked after the daily refresh, ~10:23 UTC)."}
        if name == "list_watches":
            await _run(db, CONSTRAINTS_DDL)
            ws = await _all(db, "SELECT w.watch_id, w.gpu, w.region, w.max_hourly_usd, w.kinds, w.created_at, c.vram_gb, c.tiers, c.in_stock "
                                "FROM watches w LEFT JOIN watch_constraints c ON c.watch_id = w.watch_id WHERE w.key_id = ? ORDER BY w.created_at", key_id)
            for w in ws:
                w["kinds"] = (w.get("kinds") or "").split(",")
                w["tiers"] = [t for t in (w.get("tiers") or "").split(",") if t] or None
                w["in_stock"] = w.get("in_stock") or "exclude_sold_out"
            sent = await _first(db, "SELECT COALESCE(SUM(n), 0) AS n FROM watch_key_counters WHERE key_id = ? AND metric = 'alerts'", key_id)
            return {"ok": True, "count": len(ws), "watches": ws, "alerts_delivered": (sent or {}).get("n", 0),
                    "limits": {"watches_per_key": W.MAX_WATCHES_PER_KEY, "alerts_per_key_per_day": W.MAX_ALERTS_PER_KEY_PER_DAY}}
        if name == "delete_watch":
            wid = str(args.get("watch_id") or "")
            row = await _first(db, "SELECT watch_id FROM watches WHERE watch_id = ? AND key_id = ?", wid, key_id)
            if not row:
                raise W.WatchError("not_found", "no such watch for this key")
            await _run(db, "DELETE FROM watches WHERE watch_id = ? AND key_id = ?", wid, key_id)
            await _run(db, "DELETE FROM watch_deliveries WHERE watch_id = ?", wid)
            await _run(db, CONSTRAINTS_DDL)
            await _run(db, "DELETE FROM watch_constraints WHERE watch_id = ?", wid)
            return {"ok": True, "deleted": wid}
        raise W.WatchError("invalid_argument", f"unknown tool {name}")
    except W.WatchError as e:
        return {"ok": False, "error": {"code": e.code, "message": e.message}}


async def run_cron(env, feeds, fetch_fn, now=None) -> dict:
    """After the daily refresh: send signed alerts for new matching events, at most once per (watch, event)."""
    db = env.WATCH_DB
    master = getattr(env, "WATCH_SIGNING_MASTER", None)
    if not master:
        return {"sent": 0, "skipped": "WATCH_SIGNING_MASTER not set"}
    prices, history, latest = await feeds()
    return await deliver(env, W.candidate_events(latest, history, _today()), W.rate_facts(prices), fetch_fn, now)


async def deliver(env, events, regions, fetch_fn, now=None) -> dict:
    """Match, sign and send for a precomputed event list (pushed by the daily GitHub Actions build, so the Worker never
    parses the big feeds on this path). Same dedupe, caps, https-only and public-IP (after DNS) checks as the cron."""
    db = env.WATCH_DB
    master = getattr(env, "WATCH_SIGNING_MASTER", None)
    if not master:
        return {"sent": 0, "skipped": "WATCH_SIGNING_MASTER not set"}
    today = _today()
    now_dt = datetime.fromtimestamp(now, timezone.utc) if now is not None else datetime.now(timezone.utc)
    now_iso = now_dt.isoformat(timespec="seconds").replace("+00:00", "Z")
    await _run(db, CONSTRAINTS_DDL)
    await _run(db, ATTEMPTS_DDL)
    await _run(db, OPS_DDL)
    watches = await _all(db, "SELECT w.watch_id, w.key_id, w.gpu, w.region, w.max_hourly_usd, w.kinds, w.baseline_seq, "
                             "w.baseline_day, k.webhook_url, c.vram_gb, c.tiers, c.in_stock FROM watches w JOIN watch_keys k ON k.key_id = w.key_id "
                             "LEFT JOIN watch_constraints c ON c.watch_id = w.watch_id WHERE k.disabled = 0")
    for w in watches:
        w["kinds"] = (w.get("kinds") or "down").split(",")
    if not watches or not events:
        r = {"sent": 0, "failed": 0, "events": len(events), "watches": len(watches), "backlog": 0, "outcomes": {}}
        await _ops(db, now_iso, r)
        return r
    ids = list({e["event_id"] for e in events})
    delivered, attempts = set(), {}
    for i in range(0, len(ids), MAX_BIND):
        chunk = ids[i:i + MAX_BIND]
        q = ",".join("?" * len(chunk))
        for r in await _all(db, f"SELECT watch_id, event_id FROM watch_deliveries WHERE event_id IN ({q})", *chunk):
            delivered.add((r["watch_id"], r["event_id"]))
        for r in await _all(db, f"SELECT watch_id, event_id, attempts, first_at, last_at, next_at, done FROM watch_attempts WHERE event_id IN ({q})", *chunk):
            attempts[(r["watch_id"], r["event_id"])] = r
    today_alerts = {r["key_id"]: r["n"] for r in await _all(db, "SELECT key_id, n FROM watch_key_counters WHERE day = ? AND metric = 'alerts'", today)}
    plan, backlog = W.plan_fair(watches, events, delivered, regions, today_alerts, attempts, now_dt, max_posts=W.MAX_PLAN)
    posts = 0
    ok_rows, per_key, att_rows = [], {}, []
    outcomes = {k: 0 for k in W.OUTCOMES}
    host_ok, host_down, budget = {}, set(), W.SUBREQUEST_BUDGET

    def record(w, ev, outcome, retry_after=None):
        k = (w["watch_id"], ev["event_id"])
        prev = attempts.get(k) or {}
        n = int(prev.get("attempts") or 0) + 1
        first = prev.get("first_at") or now_iso
        nxt = W.next_attempt(n, first, now_dt, retry_after) if outcome == "retry" else None
        final = outcome
        if outcome == "retry" and nxt is None:
            final = "expired"
        outcomes[final] += 1
        att_rows.append((w["watch_id"], ev["event_id"], n, first, now_iso, final, nxt, 0 if final == "retry" else 1))

    for w, ev, reason in plan:
        host = (W.urlsplit(w["webhook_url"]).hostname or "").lower()
        try:
            W.validate_webhook_url(w["webhook_url"])  # https-only + literal/suffix checks again at send time
        except W.WatchError:
            record(w, ev, "blocked")
            continue
        if W.is_canary_url(w["webhook_url"]):
            # In-process: do not fetch our own workers.dev URL (same-zone subrequests are unreliable).
            body = W.dumps(W.payload(w, ev, reason, _now_iso()))
            ts = int(now if now is not None else time.time())
            headers = {"content-type": "application/json", "user-agent": "LanternWorks-PriceWatch/1",
                       "x-lantern-event-id": ev["event_id"], "x-lantern-watch-id": w["watch_id"],
                       "x-lantern-signature": W.sign(W.signing_secret(master, w["key_id"]), ts, body)}
            status, _ = await canary_ingest(env, body, headers, now=ts)
            if 200 <= int(status) < 300:
                ok_rows.append((w["watch_id"], ev["event_id"], today))
                per_key[w["key_id"]] = per_key.get(w["key_id"], 0) + 1
                outcomes["acked"] += 1
            else:
                record(w, ev, W.classify(status, False))
            continue
        if host in host_down:  # this receiver already failed in this run: defer, do not burn budget or an attempt
            backlog += 1
            continue
        if host not in host_ok:  # re-resolve at send time (DNS can change after signup); 2 subrequests per host
            if budget < 3:
                backlog += 1
                continue
            budget -= 2
            host_ok[host] = await _host_is_public(w["webhook_url"], fetch_fn)
        if not host_ok[host]:
            record(w, ev, "blocked")
            continue
        if budget < 1 or posts >= W.MAX_POSTS_PER_RUN:
            backlog += 1
            continue
        budget -= 1
        posts += 1
        body = W.dumps(W.payload(w, ev, reason, _now_iso()))
        ts = int(now if now is not None else time.time())
        headers = {"content-type": "application/json", "user-agent": "LanternWorks-PriceWatch/1",
                   "x-lantern-event-id": ev["event_id"], "x-lantern-watch-id": w["watch_id"],
                   "x-lantern-signature": W.sign(W.signing_secret(master, w["key_id"]), ts, body)}
        status, err, ra = None, False, None
        try:
            r = await fetch_fn(w["webhook_url"], method="POST", headers=headers, body=body, redirect="manual")
            status = int(r.status)
            try:
                ra = W.retry_after_seconds(r.headers.get("retry-after"))
            except Exception:
                ra = None
        except Exception:
            err = True
        outcome = W.classify(status, err)
        if outcome == "acked":
            ok_rows.append((w["watch_id"], ev["event_id"], today))
            per_key[w["key_id"]] = per_key.get(w["key_id"], 0) + 1
            outcomes["acked"] += 1
        else:
            if outcome == "retry":
                host_down.add(host)
            record(w, ev, outcome, ra)
    persist_error = None
    try:
        for i in range(0, len(ok_rows), MAX_BIND // 3):
            chunk = ok_rows[i:i + MAX_BIND // 3]
            await _run(db, "INSERT OR IGNORE INTO watch_deliveries(watch_id, event_id, day) VALUES " + ",".join(["(?, ?, ?)"] * len(chunk)),
                       *[x for row in chunk for x in row])
        for i in range(0, len(att_rows), MAX_BIND // 8):
            chunk = att_rows[i:i + MAX_BIND // 8]
            await _run(db, "INSERT INTO watch_attempts(watch_id, event_id, attempts, first_at, last_at, last_outcome, next_at, done) VALUES "
                           + ",".join(["(?, ?, ?, ?, ?, ?, ?, ?)"] * len(chunk)) +
                           " ON CONFLICT(watch_id, event_id) DO UPDATE SET attempts = excluded.attempts, last_at = excluded.last_at, "
                           "last_outcome = excluded.last_outcome, next_at = excluded.next_at, done = excluded.done",
                       *[x for row in chunk for x in row])
        items = list(per_key.items())
        for i in range(0, len(items), MAX_BIND // 4):
            chunk = items[i:i + MAX_BIND // 4]
            await _run(db, "INSERT INTO watch_key_counters(key_id, day, metric, n) VALUES " + ",".join(["(?, ?, 'alerts', ?)"] * len(chunk)) +
                       " ON CONFLICT(key_id, day, metric) DO UPDATE SET n = n + excluded.n", *[x for k, n in chunk for x in (k, today, n)])
        failed = sum(outcomes[k] for k in ("retry", "rejected", "expired"))
        if ok_rows or failed:
            await _run(db, "INSERT INTO watch_metrics(day, metric, n) VALUES (?, 'alerts_delivered', ?), (?, 'alerts_failed', ?) "
                           "ON CONFLICT(day, metric) DO UPDATE SET n = n + excluded.n", today, len(ok_rows), today, failed)
    except Exception as e:  # acked webhooks may be re-sent next run: receivers dedupe on x-lantern-event-id + x-lantern-watch-id
        persist_error = type(e).__name__
    failed = sum(outcomes[k] for k in ("retry", "rejected", "expired"))
    res = {"sent": len(ok_rows), "failed": failed, "blocked_private": outcomes["blocked"], "planned": len(plan),
           "backlog": backlog, "outcomes": outcomes, "events": len(events), "watches": len(watches)}
    if persist_error:
        res["persist_error"] = persist_error
    await _ops(db, now_iso, res)
    return res


async def _ops(db, now_iso, res):
    """Operator state (T49): last push time, last fully successful push, last outcome. Never raises."""
    try:
        rows = [("last_push_at", now_iso), ("last_result", W.dumps({k: res.get(k) for k in ("sent", "failed", "backlog", "outcomes", "persist_error")}))]
        if not res.get("failed") and not res.get("persist_error"):
            rows.append(("last_success_at", now_iso))
        await _run(db, "INSERT INTO watch_ops(k, v) VALUES " + ",".join(["(?, ?)"] * len(rows)) +
                   " ON CONFLICT(k) DO UPDATE SET v = excluded.v", *[x for r in rows for x in r])
    except Exception:
        pass


async def delivery_status(db) -> dict:
    try:
        await _run(db, OPS_DDL)
        await _run(db, ATTEMPTS_DDL)
        ops = {r["k"]: r["v"] for r in await _all(db, "SELECT k, v FROM watch_ops")}
        pend = await _first(db, "SELECT COUNT(*) AS n FROM watch_attempts WHERE done = 0")
    except Exception:
        return {"last_push_at": None, "last_success_at": None, "pending_retries": None, "last_result": None}
    lr = ops.get("last_result")
    return {"last_push_at": ops.get("last_push_at"), "last_success_at": ops.get("last_success_at"),
            "pending_retries": (pend or {}).get("n", 0), "last_result": json.loads(lr) if lr else None,
            "semantics": ("at-least-once: an alert is acked by any 2xx; 408/425/429/5xx/network errors retry with backoff "
                          f"(x4 from {W.RETRY_BASE_MIN} min, Retry-After honoured, max {W.MAX_ATTEMPTS} attempts, none after "
                          f"{W.RETRY_EXPIRY_HOURS} h); other statuses are rejected and not retried. Dedupe on "
                          "x-lantern-event-id + x-lantern-watch-id.")}


async def stats(env) -> dict:
    db = env.WATCH_DB
    try:
        active = await _first(db, "SELECT COUNT(*) AS n FROM watches w JOIN watch_keys k ON k.key_id = w.key_id WHERE k.disabled = 0")
        rows = await _all(db, "SELECT day, metric, n FROM watch_metrics WHERE metric = 'alerts_delivered' ORDER BY day DESC LIMIT 90")
    except Exception:
        return {"active_watches": None, "alerts_delivered_total": None, "alerts_delivered_by_day": []}
    out = {"active_watches": (active or {}).get("n", 0), "alerts_delivered_total": sum(r["n"] for r in rows),
           "alerts_delivered_by_day": [{"day": r["day"], "n": r["n"]} for r in rows]}
    out["weekly_per_key"] = await weekly_per_key(env)
    out["delivery"] = await delivery_status(db)
    return out


STATS_RETENTION_DAYS = 90  # per-key daily counters are never pruned before this (T12); published window = same


async def weekly_per_key(env, today=None) -> dict:
    """T12: weekly (ISO week, UTC) per-key totals of watch tool calls, pricing tool calls (pricing_calls) and alerts, last 90 days. Keys appear only as an
    HMAC label (W.stats_key_hash); no key_id, key hash, webhook URL or email is published."""
    master = getattr(env, "WATCH_SIGNING_MASTER", None)
    note = ("per opt-in watch key, ISO week (UTC), last %d days; key label = HMAC of the key id with a server secret, "
            "not reversible; nothing else about the key is published" % STATS_RETENTION_DAYS)
    if not master:
        return {"note": note, "weeks": []}
    since = (datetime.fromisoformat(today or _today()).date() - timedelta(days=STATS_RETENTION_DAYS)).isoformat()
    rows = await _all(env.WATCH_DB, "SELECT key_id, day, metric, n FROM watch_key_counters WHERE day >= ? AND metric IN ('calls', 'alerts', 'pricing_calls')", since)
    agg: dict = {}
    for r in rows:
        k = (W.iso_week(r["day"]), W.stats_key_hash(master, r["key_id"]))
        a = agg.setdefault(k, {"calls": 0, "alerts": 0, "pricing_calls": 0})
        a[r["metric"]] += r["n"]
    weeks = [{"week": wk, "key": kh, **v} for (wk, kh), v in sorted(agg.items(), key=lambda kv: (kv[0][0], kv[0][1]), reverse=True)]
    return {"note": note, "since": since, "weeks": weeks}
