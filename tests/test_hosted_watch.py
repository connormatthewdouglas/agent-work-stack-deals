"""Hosted price watches: key/URL safety, signing, matching, never-twice dedupe, caps, and an end-to-end cron on a
sqlite-backed fake D1. The local stdio server must stay keyless (no watch tools)."""
from __future__ import annotations
import re

import asyncio
import json
import sqlite3
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "hosted" / "src"))

from core import gpu_history as H  # noqa: E402
import watch as W  # noqa: E402
import watch_store as S  # noqa: E402

MASTER = "test-master-not-a-real-secret"


@pytest.fixture(autouse=True)
def _freeze_watch_today(monkeypatch):
    """Pin calendar day so Nov 1–2 feed fixtures stay inside LOOKBACK_DAYS as the wall clock moves."""
    monkeypatch.setattr(S, "_today", lambda: "2026-11-02")


# ---- fake D1 ---------------------------------------------------------------------------------------------------
class _Stmt:
    def __init__(self, db, sql):
        self.db, self.sql, self.args = db, sql, ()

    def bind(self, *a):
        self.args = a
        return self

    async def all(self):
        cur = self.db.execute(self.sql, self.args)
        return types.SimpleNamespace(results=[dict(r) for r in cur.fetchall()])

    async def run(self):
        self.db.execute(self.sql, self.args)
        self.db.commit()


class FakeD1:
    def __init__(self):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row
        self.c.executescript((ROOT / "hosted" / "watch_schema.sql").read_text())

    def prepare(self, sql):
        return _Stmt(self.c, sql)


def env():
    return types.SimpleNamespace(WATCH_DB=FakeD1(), WATCH_SIGNING_MASTER=MASTER)


def run(c):
    return asyncio.run(c)


# ---- synthetic feeds -------------------------------------------------------------------------------------------
def snap(day, prices):
    return {"date": day, "rows": [
        {"key": H.series_key(v, "H100", "On-demand", 80, 1), "vendor": v, "gpu": "H100", "tier": "On-demand",
         "vram_gb": 80, "gpu_count": 1, "billing_unit": "hourly", "price_usd": p, "hourly_usd": p, "status": "ranked",
         "verified_at": f"{day}T10:00:00+00:00", "source_url": "https://example.com/p"} for v, p in prices.items()]}


def prices_doc(prices, regions=None):
    return {"rates": [{"advertiser": v, "gpu": "H100", "tier": "On-demand", "tier_class": "on_demand", "hourly_equiv_usd": p,
                       "billing_unit": "hourly", "vram_gb": 80, "gpu_count": 1,
                       **({"availability": {"available_regions": regions[v]}} if regions and v in regions else {})}
                      for v, p in prices.items()]}


DAY1 = {"Acme": 2.50, "Bolt": 2.10}
DAY2 = {"Acme": 1.90, "Bolt": 2.05}   # Acme crosses below 2.00; Bolt moves down but stays above


def feeds_for(snaps, prices, latest=None):
    hist = H.build_history(snaps)
    lat = latest or {"date": snaps[-1]["date"], "changes": []}

    async def f():
        return prices, hist, lat
    return f


class Poster:
    """Fake Workers fetch: DNS-over-HTTPS lookups answer from `dns` (host -> list of IPs; default a public IP);
    webhook POSTs are recorded in .calls."""
    def __init__(self, status=200, dns=None):
        self.calls, self.lookups, self.status, self.dns = [], [], status, dns or {}

    async def __call__(self, url, method, headers, body=None, redirect=None):
        if url.startswith(W.DOH_URL):
            assert method == "GET"
            q = dict(x.split("=", 1) for x in url.split("?", 1)[1].split("&"))
            self.lookups.append((q["name"], q["type"]))
            ips = self.dns.get(q["name"], ["93.184.216.34"])
            want = 28 if q["type"] == "AAAA" else 1
            ans = [{"type": 28 if ":" in ip else 1, "data": ip} for ip in ips]
            text = json.dumps({"Answer": [a for a in ans if a["type"] == want]})

            async def _text():
                return text
            return types.SimpleNamespace(status=200, text=_text)
        assert method == "POST" and redirect == "manual"
        self.calls.append((url, headers, body))
        return types.SimpleNamespace(status=self.status)


def signup(e, url="https://hooks.example.com/lw"):
    out = run(S.call("create_watch_key", {"webhook_url": url}, e, None, feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1)), Poster()))
    assert out["ok"], out
    return out


# ---- unit ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("url", ["http://hooks.example.com/x", "https://localhost/x", "https://127.0.0.1/x", "https://10.0.0.5/x",
                                 "https://192.168.1.1/x", "https://169.254.169.254/latest", "https://[::1]/x", "https://[::ffff:10.0.0.1]/x",
                                 "https://0x7f000001/x", "https://2130706433/x", "https://printer.local/x", "https://intranet/x",
                                 "https://user:pw@hooks.example.com/x", "https://hooks.example.com:8443/x", "", None, "ftp://x.com"])
def test_webhook_url_blocked(url):
    with pytest.raises(W.WatchError):
        W.validate_webhook_url(url)


def test_webhook_url_ok():
    assert W.validate_webhook_url("https://webhook.site/abc-123") == "https://webhook.site/abc-123"


def test_sign_verify_roundtrip_and_tamper():
    sec = W.signing_secret(MASTER, "abcdef012345")
    assert sec.startswith("whsec_") and sec != W.signing_secret(MASTER, "abcdef012346")
    h = W.sign(sec, 1000, '{"a":1}')
    assert W.verify(sec, h, '{"a":1}', 1000)
    assert not W.verify(sec, h, '{"a":2}', 1000)
    assert not W.verify(sec, h, '{"a":1}', 1000 + 301)
    assert not W.verify("whsec_other", h, '{"a":1}', 1000)


def test_keys_hashed_and_checked():
    kid, key = W.new_key()
    assert W.parse_key(key) == kid and W.check_key(key, W.key_hash(key)) and not W.check_key(key + "x", W.key_hash(key))
    with pytest.raises(W.WatchError):
        W.parse_key("nope")


def test_normalize_watch_validation():
    assert W.normalize_watch("H100", 2)["kinds"] == ["down"]
    for bad in [("", 2), ("H100", -1), ("H100", "x"), ("H100", 2, None, ["sideways"])]:
        with pytest.raises(W.WatchError):
            W.normalize_watch(*bad)


# ---- end to end ------------------------------------------------------------------------------------------------
def test_end_to_end_crossing_fires_once_signed():
    e = env()
    key = signup(e)
    api, secret = key["api_key"], key["webhook_signing_secret"]
    f1 = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    w = run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2.0}, e, api, f1))  # bearer auth
    assert w["ok"] and w["current_matches"] == []
    stored = e.WATCH_DB.c.execute("SELECT key_hash, webhook_url FROM watch_keys").fetchone()
    assert stored["key_hash"] != api and api not in json.dumps(dict(stored)) and secret not in json.dumps(dict(stored))

    f2 = feeds_for([snap("2026-11-01", DAY1), snap("2026-11-02", DAY2)], prices_doc(DAY2))
    p = Poster()
    r = run(S.run_cron(e, f2, p, now=5000))
    assert r["sent"] == 1 and len(p.calls) == 1
    url, hdr, body = p.calls[0]
    doc = json.loads(body)
    assert doc["reason"] == "crossed_below_max" and doc["change"]["vendor"] == "Acme" and hdr["x-lantern-event-id"] == doc["event_id"]
    assert W.verify(secret, hdr["x-lantern-signature"], body, 5000)

    # second run (retry cron, next day) never re-sends the same event
    p2 = Poster()
    assert run(S.run_cron(e, f2, p2))["sent"] == 0 and p2.calls == []
    lst = run(S.call("list_watches", {"api_key": api}, e, None, f2))
    assert lst["count"] == 1 and lst["alerts_delivered"] == 1
    st = run(S.stats(e))
    assert st["active_watches"] == 1 and st["alerts_delivered_total"] == 1
    # T12: weekly per-key aggregates, HMAC key label only, nothing identifying
    wk = st["weekly_per_key"]["weeks"]
    assert len(wk) == 1 and wk[0]["alerts"] == 1 and wk[0]["calls"] >= 2 and re.fullmatch(r"\d{4}-W\d{2}", wk[0]["week"])
    kid = lst.get("key_id") or W.parse_key(api)
    blob = json.dumps(st)
    assert kid not in blob and api not in blob and "webhook" not in json.dumps(wk) and re.fullmatch(r"k_[0-9a-f]{16}", wk[0]["key"])
    assert S.STATS_RETENTION_DAYS >= 90


def test_failed_post_is_retried_then_once():
    e = env()
    api = signup(e)["api_key"]
    f1 = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2.0, "api_key": api}, e, None, f1))
    f2 = feeds_for([snap("2026-11-01", DAY1), snap("2026-11-02", DAY2)], prices_doc(DAY2))
    assert run(S.run_cron(e, f2, Poster(500)))["sent"] == 0
    ok = Poster()
    assert run(S.run_cron(e, f2, ok))["sent"] == 0  # T49: retry not due yet (backoff 15 min)
    later = int(__import__("time").time()) + 3600
    assert run(S.run_cron(e, f2, ok, now=later))["sent"] == 1
    assert run(S.run_cron(e, f2, Poster(), now=later + 3600))["sent"] == 0


def test_events_before_watch_creation_not_alerted():
    e = env()
    api = signup(e)["api_key"]
    f2 = feeds_for([snap("2026-11-01", DAY1), snap("2026-11-02", DAY2)], prices_doc(DAY2))
    w = run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2.0, "api_key": api}, e, None, f2))
    assert [m["vendor"] for m in w["current_matches"]] == ["Acme"]  # reported, not alerted
    assert run(S.run_cron(e, f2, Poster()))["sent"] == 0


def test_kinds_and_region():
    e = env()
    api = signup(e)["api_key"]
    f1 = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2.2, "api_key": api}, e, None, f1))               # Bolt 2.10->2.05 down under max
    run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 3, "region": "eu", "api_key": api}, e, None, f1))  # only Bolt publishes EU
    run(S.call("watch_price", {"gpu": "A100", "max_hourly_usd": 9, "api_key": api}, e, None, f1))                 # other gpu: nothing
    f2 = feeds_for([snap("2026-11-01", DAY1), snap("2026-11-02", DAY2)], prices_doc(DAY2, {"Bolt": ["EU", "US"]}))
    p = Poster()
    run(S.run_cron(e, f2, p))
    got = sorted((json.loads(b)["watch"]["max_hourly_usd"], json.loads(b)["change"]["vendor"], json.loads(b)["reason"]) for _, _, b in p.calls)
    assert got == [(2.2, "Acme", "crossed_below_max"), (2.2, "Bolt", "price_change_at_or_below_max"), (3.0, "Bolt", "price_change_at_or_below_max")]


def test_auth_and_ownership():
    e = env()
    a, b = signup(e)["api_key"], signup(e)["api_key"]
    f1 = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    wid = run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2, "api_key": a}, e, None, f1))["watch"]["watch_id"]
    assert run(S.call("list_watches", {}, e, None, f1))["error"]["code"] == "unauthorized"
    assert run(S.call("list_watches", {"api_key": a[:-1] + ("A" if a[-1] != "A" else "B")}, e, None, f1))["error"]["code"] == "unauthorized"
    assert run(S.call("delete_watch", {"watch_id": wid, "api_key": b}, e, None, f1))["error"]["code"] == "not_found"
    assert run(S.call("delete_watch", {"watch_id": wid, "api_key": a}, e, None, f1))["ok"]
    assert run(S.call("list_watches", {"api_key": a}, e, None, f1))["count"] == 0


def test_caps():
    e = env()
    api = signup(e)["api_key"]
    f1 = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    for _ in range(W.MAX_WATCHES_PER_KEY):
        assert run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2, "api_key": api}, e, None, f1))["ok"]
    assert run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2, "api_key": api}, e, None, f1))["error"]["code"] == "rate_limited"
    f2 = feeds_for([snap("2026-11-01", DAY1), snap("2026-11-02", DAY2)], prices_doc(DAY2))
    p = Poster()
    r = run(S.run_cron(e, f2, p))  # 20 watches x 1 event, one receiver host: T49 caps a host at 10 per run
    assert r["sent"] == W.MAX_POSTS_PER_HOST_PER_RUN and r["backlog"] == 20 - W.MAX_POSTS_PER_HOST_PER_RUN
    assert run(S.run_cron(e, f2, p))["sent"] == 20 - W.MAX_POSTS_PER_HOST_PER_RUN  # fair continuation next run
    plan = W.plan_deliveries([{"watch_id": f"w{i}", "key_id": "k", "gpu": "H100", "region": None, "max_hourly_usd": 2, "kinds": ["down"],
                               "baseline_seq": 0, "baseline_day": ""} for i in range(10)],
                             [{"event_id": "e1", "seq": 1, "gpu": "H100", "to_hourly_usd": 1, "from_hourly_usd": 3, "direction": "down"}],
                             set(), {}, {"k": W.MAX_ALERTS_PER_KEY_PER_DAY - 3})
    assert len(plan) == 3


def test_signup_rejects_bad_url_and_needs_master():
    e = env()
    f = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    assert run(S.call("create_watch_key", {"webhook_url": "https://10.1.2.3/h"}, e, None, f))["ok"] is False
    e.WATCH_SIGNING_MASTER = None
    assert run(S.call("create_watch_key", {"webhook_url": "https://hooks.example.com/h"}, e, None, f, Poster()))["error"]["code"] == "watch_unavailable"


@pytest.mark.parametrize("ips", [["10.0.0.7"], ["127.0.0.1"], ["169.254.169.254"], ["93.184.216.34", "192.168.0.2"], ["::1"],
                                 ["fe80::1"], ["100.64.0.1"], []])
def test_signup_blocks_hosts_resolving_private(ips):
    e = env()
    f = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    out = run(S.call("create_watch_key", {"webhook_url": "https://rebind.example.com/h"}, e, None, f, Poster(dns={"rebind.example.com": ips})))
    assert out["ok"] is False and out["error"]["code"] == "invalid_argument"
    # no fetch available -> fails closed
    assert run(S.call("create_watch_key", {"webhook_url": "https://hooks.example.com/h"}, e, None, f))["ok"] is False


def test_cron_rechecks_dns_before_posting():
    e = env()
    api = signup(e)["api_key"]
    f1 = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2.0, "api_key": api}, e, None, f1))
    f2 = feeds_for([snap("2026-11-01", DAY1), snap("2026-11-02", DAY2)], prices_doc(DAY2))
    p = Poster(dns={"hooks.example.com": ["10.9.9.9"]})  # DNS changed to a private IP after signup
    r = run(S.run_cron(e, f2, p))
    assert r["sent"] == 0 and r["blocked_private"] == 1 and p.calls == []


def test_tool_names_no_collision_and_stdio_keyless():
    from mcp_server import server
    src = (ROOT / "mcp_server" / "server.py").read_text()
    for n in S.NAMES:
        assert f"def {n}(" not in src and not hasattr(server, n)
    assert "api_key" not in src
    for t in S.tool_list():
        assert t["outputSchema"]["required"] == ["ok"]


def test_none_args_inlined_as_null_not_bound():
    """Pyodide passes Python None to D1 as JS undefined, which D1 rejects: None must become a NULL literal."""
    seen = []

    class St:
        def __init__(self, sql):
            self.sql = sql

        def bind(self, *a):
            seen.append((self.sql, a))
            return self

    class Db:
        def prepare(self, sql):
            return St(sql)

    S._stmt(Db(), "INSERT INTO t(a, b, c) VALUES (?, ?, ?)", ("x", None, 3))
    assert seen == [("INSERT INTO t(a, b, c) VALUES (?, NULL, ?)", ("x", 3))]


# ---- push path (daily Actions build -> /internal/watch-events) ---------------------------------------------------
PUSH = "test-push-secret-not-real"


def _pushed(f2):
    prices, history, latest = run(f2())
    evs = [{k: x.get(k) for k in W.PUSH_EVENT_KEYS} for x in W.candidate_events(latest, history, "2026-11-02")]
    body = json.dumps({"events": evs, "regions": {}}, separators=(",", ":"), sort_keys=True)
    return body


def test_push_auth_and_validation():
    body = json.dumps({"events": []})
    assert W.parse_push(body, W.sign(PUSH, 1000, body), PUSH, 1000) == ([], {})
    for hdr, now, sec in [(W.sign("wrong", 1000, body), 1000, PUSH), (W.sign(PUSH, 1000, body), 2000, PUSH), ("", 1000, PUSH),
                          (W.sign(PUSH, 1000, body), 1000, None)]:
        with pytest.raises(W.WatchError):
            W.parse_push(body, hdr, sec, now)
    big = json.dumps({"events": [{"event_id": f"e{i}", "direction": "down"} for i in range(W.MAX_PUSH_EVENTS + 1)]})
    with pytest.raises(W.WatchError):
        W.parse_push(big, W.sign(PUSH, 1, big), PUSH, 1)


def test_pushed_events_deliver_signed_once():
    e = env()
    key = signup(e)
    api, secret = key["api_key"], key["webhook_signing_secret"]
    f1 = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2.0, "api_key": api}, e, None, f1))
    f2 = feeds_for([snap("2026-11-01", DAY1), snap("2026-11-02", DAY2)], prices_doc(DAY2))
    body = _pushed(f2)
    evs, regs = W.parse_push(body, W.sign(PUSH, 7000, body), PUSH, 7000)
    p = Poster()
    assert run(S.deliver(e, evs, regs, p, now=7000))["sent"] == 1
    url, hdr, sent = p.calls[0]
    assert W.verify(secret, hdr["x-lantern-signature"], sent, 7000)
    p2 = Poster()
    assert run(S.deliver(e, evs, regs, p2))["sent"] == 0 and p2.calls == []  # same event_id never re-sent


def test_push_script_batches_are_small_and_valid():
    sys.path.insert(0, str(ROOT / "scripts"))
    import push_watch_events as P
    for b in P.batches("2026-10-29"):
        body = json.dumps(b, separators=(",", ":"), sort_keys=True)
        assert len(b["events"]) <= P.BATCH <= W.MAX_PUSH_EVENTS
        W.parse_push(body, W.sign(PUSH, 1, body), PUSH, 1)

def test_d1_rows_copied_to_plain_mutable_dicts():
    """Python Worker D1 rows can be dict-like JsProxy objects that raise on item assignment."""
    class FrozenRow(dict):
        def __setitem__(self, k, v):
            raise TypeError("D1 row is frozen")

    row = FrozenRow(watch_id="w1", kinds="down,up,new", gpu="H100")
    out = S._rows(types.SimpleNamespace(results=[row]))
    assert len(out) == 1 and type(out[0]) is dict
    out[0]["kinds"] = ["down"]
    assert out[0]["kinds"] == ["down"]
    assert row["kinds"] == "down,up,new"  # original left alone


def test_deliver_with_immutable_d1_rows():
    """A watch-events push must not 500 when D1 returns frozen rows (the live /internal/watch-events bug)."""
    class FrozenRow(dict):
        def __setitem__(self, k, v):
            raise TypeError("D1 row is frozen")

    orig = _Stmt.all

    async def frozen_all(self):
        cur = self.db.execute(self.sql, self.args)
        return types.SimpleNamespace(results=[FrozenRow(dict(r)) for r in cur.fetchall()])

    e = env()
    key = signup(e)
    api = key["api_key"]
    f1 = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2.0, "api_key": api}, e, None, f1))
    f2 = feeds_for([snap("2026-11-01", DAY1), snap("2026-11-02", DAY2)], prices_doc(DAY2))
    body = _pushed(f2)
    evs, regs = W.parse_push(body, W.sign(PUSH, 7000, body), PUSH, 7000)
    _Stmt.all = frozen_all
    try:
        p = Poster()
        out = run(S.deliver(e, evs, regs, p, now=7000))
    finally:
        _Stmt.all = orig
    assert out.get("ok") is not False
    assert out["sent"] == 1
    assert p.calls, "expected one signed webhook POST"


class _JsNull:
    """workerd D1 SQL NULL: falsy, not Python None, not an int/float. Repr matches the live isolate."""
    def __bool__(self):
        return False

    def __repr__(self):
        return "jsnull"


def test_d1_rows_coerce_jsnull_to_none():
    """LEFT JOIN NULLs arrive as JsNull and must become Python None before payload JSON."""
    row = {"watch_id": "w1", "vram_gb": _JsNull(), "region": _JsNull(), "gpu": "H100", "max_hourly_usd": 100}
    out = S._rows(types.SimpleNamespace(results=[row]))
    assert out[0]["vram_gb"] is None and out[0]["region"] is None
    assert out[0]["gpu"] == "H100" and out[0]["max_hourly_usd"] == 100


def test_constraints_treats_d1_jsnull_as_absent():
    """LEFT JOIN watch_constraints NULLs must not raise EligibilityError (live /internal/watch-events bug)."""
    c = W.constraints({"gpu": "H100", "vram_gb": _JsNull(), "region": _JsNull(), "tiers": _JsNull(),
                       "in_stock": _JsNull()})
    assert c.get("vram_gb") is None
    assert c.get("region") is None
    assert c["in_stock"] == "exclude_sold_out"


def test_constraints_keeps_real_vram():
    c = W.constraints({"gpu": "H100", "vram_gb": 80})
    assert c["vram_gb"] == 80


def test_match_skips_invalid_stored_watch():
    spec = {"gpu": "H100", "max_hourly_usd": 2.0, "kinds": ["down", "up", "new"], "region": "not a region",
            "baseline_day": "2026-10-01", "baseline_seq": 0}
    ev = {"event_id": "e-bad", "date": "2026-11-16", "gpu": "H100", "tier": "On-demand", "direction": "down",
          "from_hourly_usd": 2.5, "to_hourly_usd": 1.9, "rate_id": "r1"}
    assert W.match(spec, ev, {}) is None


def _jsnull_watch_rows(orig_all):
    async def jsnull_all(self):
        cur = self.db.execute(self.sql, self.args)
        rows = []
        for r in cur.fetchall():
            d = dict(r)
            for k in ("vram_gb", "tiers", "in_stock", "region"):
                if d.get(k) is None:
                    d[k] = _JsNull()
            rows.append(d)
        return types.SimpleNamespace(results=rows)
    return jsnull_all


def test_deliver_with_d1_jsnull_vram_does_not_500():
    """A valid H100 watch with no watch_constraints row must still match when D1 LEFT JOIN NULLs are JsNull."""
    e = env()
    key = signup(e)
    api, secret = key["api_key"], key["webhook_signing_secret"]
    f1 = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2.0, "api_key": api}, e, None, f1))
    # Prod-like: no constraints row (older watch). sqlite None becomes JsNull on workerd.
    e.WATCH_DB.c.execute("DELETE FROM watch_constraints")
    e.WATCH_DB.c.commit()
    f2 = feeds_for([snap("2026-11-01", DAY1), snap("2026-11-02", DAY2)], prices_doc(DAY2))
    body = _pushed(f2)
    evs, regs = W.parse_push(body, W.sign(PUSH, 7000, body), PUSH, 7000)
    orig = _Stmt.all
    _Stmt.all = _jsnull_watch_rows(orig)
    try:
        p = Poster()
        out = run(S.deliver(e, evs, regs, p, now=7000))
    finally:
        _Stmt.all = orig
    assert out.get("ok") is not False
    assert out["sent"] == 1
    assert p.calls, "expected one signed webhook POST for the eligible H100 crossing"
    assert W.verify(secret, p.calls[0][1]["x-lantern-signature"], p.calls[0][2], 7000)


def test_deliver_skips_invalid_stored_watch_without_500():
    """A genuinely invalid stored spec is skipped (no alert) and must not 500 the batch."""
    e = env()
    key = signup(e)
    api = key["api_key"]
    f1 = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2.0, "api_key": api}, e, None, f1))
    e.WATCH_DB.c.execute("UPDATE watches SET region = 'not a region'")
    e.WATCH_DB.c.commit()
    f2 = feeds_for([snap("2026-11-01", DAY1), snap("2026-11-02", DAY2)], prices_doc(DAY2))
    body = _pushed(f2)
    evs, regs = W.parse_push(body, W.sign(PUSH, 7000, body), PUSH, 7000)
    p = Poster()
    out = run(S.deliver(e, evs, regs, p, now=7000))
    assert out.get("ok") is not False
    assert out["sent"] == 0
    assert p.calls == []


def test_canary_url_is_exact_only():
    assert W.is_canary_url(W.CANARY_WEBHOOK_URL)
    assert not W.is_canary_url(W.CANARY_WEBHOOK_URL + "/")
    assert not W.is_canary_url(W.CANARY_WEBHOOK_URL + "?x=1")
    assert not W.is_canary_url("https://example.com/internal/watch-canary")
    W.validate_webhook_url(W.CANARY_WEBHOOK_URL)


def test_canary_ingest_verifies_signature_and_hides_ids():
    e = env()
    key = signup(e)
    f1 = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    wr = run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2.0, "api_key": key["api_key"]}, e, None, f1))
    assert wr["ok"], wr
    wid = wr["watch"]["watch_id"]
    body = '{"type":"lantern_works.price_watch.alert"}'
    ts = 7000
    bad = {"x-lantern-event-id": "ev-canary-1", "x-lantern-watch-id": wid,
           "x-lantern-signature": W.sign("whsec_not-the-real-secret", ts, body)}
    status, _ = run(S.canary_ingest(e, body, bad, now=ts))
    assert status == 401
    assert run(S.canary_stats(e))["received"] == 0
    hdr = {"x-lantern-event-id": "ev-canary-1", "x-lantern-watch-id": wid,
           "x-lantern-signature": W.sign(key["webhook_signing_secret"], ts, body)}
    status, out = run(S.canary_ingest(e, body, hdr, now=ts))
    assert status == 200 and out == {"ok": True}
    st = run(S.canary_stats(e))
    assert st["received"] == 1 and st["ok"] is True and st["last_received_at"]
    dumped = json.dumps(st)
    assert set(st) == {"ok", "received", "last_received_at"}
    assert wid not in dumped and "ev-canary-1" not in dumped
    assert "lantern_works" not in dumped


def test_canary_deliver_is_acked_in_process():
    """deliver() must ack the exact canary URL in-process and never fetch (avoids same-zone subrequests)."""
    e = env()
    key = signup(e)
    api = key["api_key"]
    f1 = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    wr = run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2.0, "api_key": api}, e, None, f1))
    assert wr["ok"], wr
    e.WATCH_DB.c.execute("UPDATE watch_keys SET webhook_url = ?", (W.CANARY_WEBHOOK_URL,))
    e.WATCH_DB.c.commit()
    f2 = feeds_for([snap("2026-11-01", DAY1), snap("2026-11-02", DAY2)], prices_doc(DAY2))
    body = _pushed(f2)
    evs, regs = W.parse_push(body, W.sign(PUSH, 7000, body), PUSH, 7000)
    p = Poster()
    out = run(S.deliver(e, evs, regs, p, now=7000))
    assert p.calls == [] and p.lookups == []
    assert out.get("ok") is not False
    assert out["sent"] == 1 and out["failed"] == 0 and out["outcomes"]["acked"] == 1
    st = run(S.canary_stats(e))
    assert st["received"] == 1 and st["last_received_at"]


def test_non_canary_webhook_still_fetched():
    e = env()
    key = signup(e)
    api = key["api_key"]
    f1 = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2.0, "api_key": api}, e, None, f1))
    f2 = feeds_for([snap("2026-11-01", DAY1), snap("2026-11-02", DAY2)], prices_doc(DAY2))
    body = _pushed(f2)
    evs, regs = W.parse_push(body, W.sign(PUSH, 7000, body), PUSH, 7000)
    p = Poster()
    out = run(S.deliver(e, evs, regs, p, now=7000))
    assert out["sent"] == 1 and p.calls, "ordinary webhooks must still go through fetch"


def test_house_dogfood_excluded_from_watch_alert_counters():
    """House/Trial traffic still creates a key, but is omitted from published signup and per-key counters."""
    e = env()
    f = feeds_for([snap("2026-11-01", DAY1)], prices_doc(DAY1))
    counted = run(S.call("create_watch_key", {"webhook_url": "https://hooks.example.com/lw"}, e, None, f, Poster()))
    assert counted["ok"], counted
    house = run(S.call("create_watch_key", {"webhook_url": "https://hooks.example.com/lw-house"}, e, None, f, Poster(),
                       count_stats=False))
    assert house["ok"], house
    n = e.WATCH_DB.c.execute("SELECT COALESCE(SUM(n), 0) FROM watch_metrics WHERE metric = 'signups'").fetchone()[0]
    assert n == 1
    # watch_price on the house key must not increment published calls
    watch = run(S.call("watch_price", {"gpu": "H100", "max_hourly_usd": 2.0, "api_key": house["api_key"]},
                       e, None, f, count_stats=False))
    assert watch["ok"], watch
    calls = e.WATCH_DB.c.execute("SELECT COALESCE(SUM(n), 0) FROM watch_key_counters WHERE metric = 'calls'").fetchone()[0]
    assert calls == 0
    # pricing bump is also skipped
    run(S.bump_pricing(e, {"api_key": house["api_key"]}, None, count_stats=False))
    pricing = e.WATCH_DB.c.execute("SELECT COALESCE(SUM(n), 0) FROM watch_key_counters WHERE metric = 'pricing_calls'").fetchone()[0]
    assert pricing == 0
