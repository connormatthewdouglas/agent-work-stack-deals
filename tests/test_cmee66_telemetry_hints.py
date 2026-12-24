"""CMEE-66: cross-isolate +call marks (encrypted Mcp-Session-Id), smoke-sweep tag, monitor_hint.

entry.py is exercised in a subprocess because it installs a FastMCP stand-in into sys.modules.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "hosted" / "src"))
import smoke_sweep  # noqa: E402
import monitor_hint  # noqa: E402

SIG = ROOT / "tests" / "fixtures" / "smoke_sweep_signature.json"


# ---- smoke sweep tag -------------------------------------------------------------------------
def _live_hits_rows():
    """Rows from the committed public stats snapshot are not in the repo; use the signature fixture."""
    fx = json.loads(SIG.read_text())
    return fx


def test_sweep_signature_is_26_calls_over_19_tools():
    assert smoke_sweep.SWEEP_CALLS == 26
    assert len(smoke_sweep.SWEEP_SIGNATURE) == 19
    assert smoke_sweep.SWEEP_SIGNATURE == json.loads(SIG.read_text())["signature"]


def _rows(day, counts, ref="none", uac="other", src="other"):
    return [{"day": day, "kind": "tool", "name": t, "ref": ref, "ua_class": uac, "src_class": src, "n": n}
            for t, n in counts.items()]


def test_sweep_counts_whole_passes_and_keeps_leftover():
    sig = smoke_sweep.SWEEP_SIGNATURE
    dec14 = {t: 6 * n for t, n in sig.items()}
    dec16 = {t: n for t, n in sig.items()}
    dec16["get_price_changes"] += 1
    hits = _rows("2026-12-14", dec14) + _rows("2026-12-16", dec16) + _rows("2026-12-17", {"estimate_job_cost": 2})
    out = smoke_sweep.summarize(hits)["smoke_sweep"]["days"]
    by = {d["day"]: d for d in out}
    assert by["2026-12-14"]["sweep_passes"] == 6 and by["2026-12-14"]["sweep_tool_calls"] == 156
    assert by["2026-12-14"]["untagged_tool_calls_excluding_sweep"] == 0
    assert by["2026-12-16"]["sweep_passes"] == 1 and by["2026-12-16"]["untagged_tool_calls_excluding_sweep"] == 1
    assert by["2026-12-17"]["sweep_passes"] == 0 and by["2026-12-17"]["untagged_tool_calls_excluding_sweep"] == 2
    assert by["2026-12-17"]["sweep_tag"] is None and by["2026-12-14"]["sweep_tag"] == "smoke-sweep-26"


def test_sweep_ignores_tagged_or_classified_traffic_and_never_drops_rows():
    sig = smoke_sweep.SWEEP_SIGNATURE
    hits = _rows("2026-12-14", sig, ref="ci") + _rows("2026-12-14", sig, uac="house")
    before = json.dumps(hits, sort_keys=True)
    out = smoke_sweep.summarize(hits)["smoke_sweep"]["days"]
    assert out == []
    assert json.dumps(hits, sort_keys=True) == before
    assert smoke_sweep.summarize(None)["smoke_sweep"]["days"] == []


def test_partial_signature_is_not_a_sweep():
    sig = dict(smoke_sweep.SWEEP_SIGNATURE)
    sig.pop("delete_alert")  # 18 of 19 tools: not the sweep
    out = smoke_sweep.summarize(_rows("2026-12-14", sig))["smoke_sweep"]["days"]
    assert out[0]["sweep_passes"] == 0


# ---- monitor_hint ------------------------------------------------------------------------------
def test_monitor_hint_uses_top_row_rate_id_and_hourly_price():
    out = {"ok": True, "results": [{"rate_id": "r_ef5b6c0b4300", "vendor": "Hyperstack", "gpu": "H100 PCIe",
                                    "hourly_usd_per_gpu": 2.7}]}
    hint, reason = monitor_hint.build("estimate_job_cost", out)
    assert reason is None
    assert hint["tool"] == "create_alert"
    assert hint["arguments"] == {"rate_id": "r_ef5b6c0b4300", "threshold_usd": 2.7, "direction": "below"}
    assert hint["poll_with"] == "check_alerts"


def test_monitor_hint_null_with_reason_never_invents_price():
    assert monitor_hint.build("compare_gpu_prices", {"ok": True, "results": []}) == (None, "no_ranked_row")
    assert monitor_hint.build("find_available_gpus", {"ok": True, "available": [{"gpu": "H100"}]}) == (
        None, "top_row_has_no_rate_id")
    assert monitor_hint.build("compare_gpu_prices", {"ok": True, "results": [{"rate_id": "r_0123456789ab",
                                                                              "hourly_usd": None}]}) == (
        None, "top_row_has_no_hourly_price")


def test_monitor_hint_add_skips_errors_and_other_tools_and_syncs_text():
    body = {"method": "tools/call", "params": {"name": "search_deals"}}
    res = {"structuredContent": {"ok": True, "results": []}, "content": [{"type": "text", "text": "{}"}]}
    monitor_hint.add(body, res)
    assert "monitor_hint" not in res["structuredContent"]
    body = {"method": "tools/call", "params": {"name": "compare_gpu_prices"}}
    err = {"structuredContent": {"ok": False, "error": {"code": "not_found", "message": "x"}}}
    monitor_hint.add(body, err)
    assert "monitor_hint" not in err["structuredContent"]
    ok = {"structuredContent": {"ok": True, "results": [{"rate_id": "r_0123456789ab", "hourly_usd": 1.5}]},
          "content": [{"type": "text", "text": ""}]}
    monitor_hint.add(body, ok)
    assert ok["structuredContent"]["monitor_hint"]["arguments"]["threshold_usd"] == 1.5
    assert json.loads(ok["content"][0]["text"]) == ok["structuredContent"]


# ---- entry: session across isolates -------------------------------------------------------------
def _sub(flag):
    res = subprocess.run([sys.executable, str(Path(__file__)), flag], cwd=str(ROOT),
                         capture_output=True, text=True, timeout=180)
    assert res.returncode == 0, (res.stdout or "") + "\n" + (res.stderr or "")
    assert "OK" in (res.stdout or "")


def test_entry_cross_isolate_tool_call_marks_plus_call_via_session():
    _sub("--run-session")


def test_entry_monitor_hint_and_smoke_sweep_block():
    _sub("--run-hint")


def test_entry_excluded_ref_session_never_marks_plus_call_cross_isolate():
    _sub("--run-session")


def test_initialize_instructions_mention_create_alert_and_check_alerts_follow_up():
    _sub("--run-instructions")


def _harness():
    import sqlite3
    import time
    import types
    from urllib.parse import urlparse
    import importlib.util

    w = types.ModuleType("workers")

    class _Response:
        def __init__(self, body="", status=200, headers=None):
            self.body, self.status, self.headers = body, status, headers or {}

    class _Entrypoint:
        def __init__(self, *a, **k):
            self.env = k.get("env")

    w.Response, w.WorkerEntrypoint, w.fetch = _Response, _Entrypoint, None
    sys.modules["workers"] = w
    sys.path.insert(0, str(ROOT / "hosted" / "src"))
    sys.path.insert(0, str(ROOT))
    spec = importlib.util.spec_from_file_location("hosted_entry_cmee66", ROOT / "hosted" / "src" / "entry.py")
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    import weekly_callers as W

    class _Stmt:
        def __init__(self, c, sql):
            self.c, self.sql, self.args = c, sql, ()

        def bind(self, *a):
            self.args = a
            return self

        async def all(self):
            return types.SimpleNamespace(results=[dict(r) for r in self.c.execute(self.sql, self.args).fetchall()])

        async def run(self):
            self.c.execute(self.sql, self.args)
            self.c.commit()

    class FakeD1:
        def __init__(self, script):
            self.c = sqlite3.connect(":memory:")
            self.c.row_factory = sqlite3.Row
            self.c.executescript(script.read_text())

        def prepare(self, sql):
            return _Stmt(self.c, sql)

    class _Headers(dict):
        def get(self, k, default=None):
            for key, val in self.items():
                if key.lower() == k.lower():
                    return val
            return default

    class _Req:
        def __init__(self, url, body="", headers=None):
            self.url, self.method, self._body = url, "POST", body
            self.headers = _Headers(headers or {})

        async def text(self):
            return self._body

    def env():
        return types.SimpleNamespace(DB=FakeD1(ROOT / "hosted" / "schema.sql"),
                                     WATCH_DB=FakeD1(ROOT / "hosted" / "watch_schema.sql"),
                                     CALLER_ID_SECRET="test-caller-id-secret",
                                     WATCH_SIGNING_MASTER="test-master-not-a-real-secret")

    def preload():
        now = time.time()
        for url in entry.FEEDS.values():
            name = Path(urlparse(url).path).name
            path = ROOT / "api" / "v1" / ("gpu-prices/history.json" if name == "history.json" else name)
            if not path.exists():
                path = ROOT / name
            entry._cache[url] = (now, json.loads(path.read_text()))

    def app(e):
        a = entry.Default.__new__(entry.Default)
        a.env = e
        return a

    def post(a, body, ip="203.0.113.77", ua="python-mcp/1.0", ref="none", sid=None):
        h = {"content-type": "application/json", "cf-connecting-ip": ip, "user-agent": ua}
        if sid:
            h["mcp-session-id"] = sid
        return asyncio.run(a.fetch(_Req(f"https://example.test/mcp?ref={ref}", body=json.dumps(body), headers=h)))

    def init(a, info, **kw):
        return post(a, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                        "params": {"protocolVersion": "2025-06-18", "clientInfo": info, "capabilities": {}}}, **kw)

    def call(a, name, args, **kw):
        return post(a, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                        "params": {"name": name, "arguments": args}}, **kw)

    preload()
    return types.SimpleNamespace(entry=entry, W=W, env=env, app=app, post=post, init=init, call=call)


def _weekly(e):
    return [tuple(r) for r in e.DB.c.execute("SELECT iso_week, h, days_seen FROM weekly_callers ORDER BY h")]


def _run_session():
    H = _harness()
    W = H.W
    CURSOR = {"name": "cursor-mcp", "version": "1.2.3"}
    e = H.env()
    a = H.app(e)
    r = H.init(a, CURSOR)
    sid = r.headers.get("mcp-session-id")
    assert sid and sid.startswith(W.SESSION_PREFIX), r.headers
    assert "cursor-mcp" not in sid and "203.0.113" not in sid
    assert r.headers.get("access-control-expose-headers") == "mcp-session-id"
    # Simulate another isolate / recycle: the per-isolate cache is gone.
    W._info_cache.clear()
    c = H.call(a, "compare_gpu_prices", {"gpu": "H100"}, sid=sid)
    assert c.status == 200
    rows = _weekly(e)
    assert len(rows) == 1 and rows[0][2].endswith("+call"), rows
    # Without the session and without the cache the old behaviour stands: no mark invented.
    e2 = H.env()
    a2 = H.app(e2)
    H.init(a2, CURSOR, ip="198.51.100.5")
    W._info_cache.clear()
    H.call(a2, "compare_gpu_prices", {"gpu": "H100"}, ip="198.51.100.5")
    assert not any(x[2].endswith("+call") for x in _weekly(e2)), _weekly(e2)
    # Different network prefix: token is not honoured.
    e3 = H.env()
    a3 = H.app(e3)
    s3 = H.init(a3, CURSOR, ip="198.51.100.5").headers.get("mcp-session-id")
    W._info_cache.clear()
    H.call(a3, "compare_gpu_prices", {"gpu": "H100"}, ip="192.0.2.9", sid=s3)
    assert not any(x[2].endswith("+call") for x in _weekly(e3))
    # Tampered token rejected.
    W._info_cache.clear()
    bad = s3[:-2] + ("AA" if not s3.endswith("AA") else "BB")
    assert W.open_session(e3, bad, "198.51.100.5") is None
    assert W.open_session(e3, "other-client-session", "198.51.100.5") is None
    # Expired token rejected.
    old = W.mint_session(e3, CURSOR, "198.51.100.5", "none", "other", "other",
                         now=datetime.now(timezone.utc) - timedelta(days=9))
    assert W.open_session(e3, old, "198.51.100.5") is None
    # Trial-by-name initialize: its session keeps the later cross-isolate tools/call excluded.
    e4 = H.env()
    a4 = H.app(e4)
    s4 = H.init(a4, {"name": "lw-house-dogfood-trial", "version": "0.1"}).headers.get("mcp-session-id")
    W._info_cache.clear()
    H.call(a4, "compare_gpu_prices", {"gpu": "H100"}, sid=s4)
    assert _weekly(e4) == [], _weekly(e4)
    # session_excluded is enforced on its own: an initialize excluded only by its ref (house/CI ref,
    # ordinary client name) mints an excluded session. Its later cross-isolate tools/call arrives with
    # ref=none and the ordinary name, so only the session's excluded flag can keep it out.
    for j, xref in enumerate(("ci", "house-dogfood", "qa")):
        e6 = H.env()
        a6 = H.app(e6)
        s6 = H.init(a6, CURSOR, ip=f"198.51.100.{20 + j}", ref=xref).headers.get("mcp-session-id")
        assert s6, xref
        opened = W.open_session(e6, s6, f"198.51.100.{20 + j}")
        assert opened and opened["excluded"] is True, (xref, opened)
        W._info_cache.clear()
        H.call(a6, "compare_gpu_prices", {"gpu": "H100"}, ip=f"198.51.100.{20 + j}", ref="none", sid=s6)
        assert _weekly(e6) == [], (xref, _weekly(e6))
        assert not any(x[2].endswith("+call") for x in _weekly(e6)), xref
    # Control: the same ordinary client initialized with ref=none gets a non-excluded session and is marked.
    e7 = H.env()
    a7 = H.app(e7)
    s7 = H.init(a7, CURSOR, ip="198.51.100.30", ref="none").headers.get("mcp-session-id")
    assert W.open_session(e7, s7, "198.51.100.30")["excluded"] is False
    W._info_cache.clear()
    H.call(a7, "compare_gpu_prices", {"gpu": "H100"}, ip="198.51.100.30", ref="none", sid=s7)
    assert any(x[2].endswith("+call") for x in _weekly(e7)), _weekly(e7)
    # No secret: no session header, and nothing breaks.
    e5 = H.env()
    e5.CALLER_ID_SECRET = ""
    r5 = H.init(H.app(e5), CURSOR)
    assert r5.status == 200 and "mcp-session-id" not in r5.headers
    print("OK")


def _run_hint():
    H = _harness()
    e = H.env()
    a = H.app(e)
    H.init(a, {"name": "cursor-mcp", "version": "1.2.3"})
    for name, args in (("estimate_job_cost", {"gpu_family": "H100", "job_hours": 8}),
                       ("compare_gpu_prices", {"gpu": "H100"}),
                       ("compare_gpu_prices", {"gpu": "H100", "mode": "full"}),
                       ("find_available_gpus", {"gpu": "H100"})):
        res = json.loads(H.call(a, name, args).body)["result"]
        out = res["structuredContent"]
        assert "monitor_hint" in out, (name, sorted(out))
        h = out["monitor_hint"]
        if h is None:
            assert out["monitor_hint_null_reason"]
        else:
            assert h["tool"] == "create_alert" and h["arguments"]["rate_id"].startswith("r_")
            assert isinstance(h["arguments"]["threshold_usd"], (int, float))
        assert json.loads(res["content"][0]["text"]) == out
    top = json.loads(H.call(a, "estimate_job_cost", {"gpu_family": "H100", "job_hours": 8}).body)
    hint = top["result"]["structuredContent"]["monitor_hint"]
    assert hint is not None and hint["arguments"]["rate_id"] == top["result"]["structuredContent"]["results"][0]["rate_id"]
    other = json.loads(H.call(a, "search_deals", {"query": "gpu"}).body)["result"]["structuredContent"]
    assert "monitor_hint" not in other
    # /stats.json wiring: the additive sweep block is published from the same hits rows.
    src = (ROOT / "hosted" / "src" / "entry.py").read_text()
    blk = src[src.index('if path == "/stats.json"'):src.index('if path == "/internal/watch-events"')]
    assert "smoke_sweep.summarize(await _hits(self.env))" in blk
    print("OK")


def _run_instructions():
    H = _harness()
    sys.path.insert(0, str(ROOT / "mcp_server"))
    from mcp_server import server
    text = server.INSTRUCTIONS
    sentence = [x for x in text.split(". ") if x.startswith("Next step after a quote")]
    assert len(sentence) == 1, sentence
    assert "create_alert" in sentence[0] and "check_alerts" in sentence[0], sentence
    assert "monitor_hint" in sentence[0] and "hosted endpoint" in sentence[0], sentence
    # Existing get-started text is still present and still comes first.
    assert text.startswith("Get started:") and text.index("Best first call:") < text.index("Next step after a quote")
    e = H.env()
    r = H.init(H.app(e), {"name": "cursor-mcp", "version": "1.2.3"})
    served = json.loads(r.body)["result"]["instructions"]
    assert served == text
    assert "Next step after a quote" in served and "create_alert" in served and "check_alerts" in served
    print("OK")


if __name__ == "__main__":
    if "--run-session" in sys.argv:
        _run_session()
    elif "--run-hint" in sys.argv:
        _run_hint()
    elif "--run-instructions" in sys.argv:
        _run_instructions()
    else:
        raise SystemExit("usage: --run-session | --run-hint")
