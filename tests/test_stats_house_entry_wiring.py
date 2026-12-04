"""B1: Trial-by-name exclusion must apply on a typical tools/call POST through entry.py.

Streamable HTTP sends initialize and tools/call as separate requests; the tools/call
body has no clientInfo. The same-isolate IP+UA cache from initialize has to feed
daily callers, demand, and watch/alert counters, not only weekly_callers.

This file runs the entry.py import in a subprocess: entry.py installs a FastMCP
stand-in into sys.modules, which would otherwise break the rest of the pytest process.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_trial_initialize_then_tool_call_without_client_info_is_excluded():
    res = subprocess.run(
        [sys.executable, str(Path(__file__)), "--run"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert res.returncode == 0, (res.stdout or "") + "\n" + (res.stderr or "")
    assert "OK" in (res.stdout or "")


def _run() -> None:
    import asyncio
    import json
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
            if self.env is None and len(a) > 1:
                self.env = a[1]

    w.Response = _Response
    w.WorkerEntrypoint = _Entrypoint
    w.fetch = None
    sys.modules["workers"] = w

    sys.path.insert(0, str(ROOT / "hosted" / "src"))
    sys.path.insert(0, str(ROOT))

    spec = importlib.util.spec_from_file_location(
        "hosted_entry_wiring", ROOT / "hosted" / "src" / "entry.py"
    )
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)

    import weekly_callers as W  # noqa: E402

    IP, UA = "203.0.113.77", "python-mcp/1.0"
    TRIAL = {"name": "lw-house-dogfood-trial", "version": "0.1"}
    CURSOR = {"name": "cursor-mcp", "version": "1.2.3"}
    SECRET = "test-caller-id-secret"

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
        def __init__(self, script: Path):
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
        def __init__(self, url, method="POST", body="", headers=None):
            self.url = url
            self.method = method
            self.headers = _Headers(headers or {})
            self._body = body

        async def text(self):
            return self._body

    class _Poster:
        """DoH answers with a public IP so create_watch_key can succeed."""

        async def __call__(self, url, method="GET", headers=None, body=None, redirect=None):
            if str(url).startswith("https://cloudflare-dns.com/") or "dns-query" in str(url) or "name=" in str(url):
                text = json.dumps({"Answer": [{"type": 1, "data": "93.184.216.34"}]})

                async def _text():
                    return text

                return types.SimpleNamespace(status=200, text=_text)
            return types.SimpleNamespace(status=200, text=lambda: asyncio.sleep(0, result=""))

    def _env():
        stats = FakeD1(ROOT / "hosted" / "schema.sql")
        watch = FakeD1(ROOT / "hosted" / "watch_schema.sql")
        return types.SimpleNamespace(
            DB=stats,
            WATCH_DB=watch,
            CALLER_ID_SECRET=SECRET,
            WATCH_SIGNING_MASTER="test-master-not-a-real-secret",
        )

    def _preload_feeds():
        now = time.time()
        for url in entry.FEEDS.values():
            name = Path(urlparse(url).path).name
            if name == "history.json":
                path = ROOT / "api" / "v1" / "gpu-prices" / "history.json"
            else:
                path = ROOT / "api" / "v1" / name
            if not path.exists():
                path = ROOT / name
            entry._cache[url] = (now, json.loads(path.read_text()))

    def _app(env):
        app = entry.Default.__new__(entry.Default)
        app.env = env
        entry.fetch = _Poster()
        return app

    def _post(app, body, ip=IP, ua=UA, ref="none"):
        url = f"https://example.test/mcp?ref={ref}" if ref else "https://example.test/mcp"
        req = _Req(
            url,
            body=json.dumps(body),
            headers={"content-type": "application/json", "cf-connecting-ip": ip, "user-agent": ua},
        )
        return asyncio.run(app.fetch(req))

    def _initialize(app, info, **kw):
        return _post(app, {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "clientInfo": info, "capabilities": {}},
        }, **kw)

    def _call(app, name, args=None, **kw):
        return _post(app, {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": name, "arguments": args or {}},
        }, **kw)

    W._info_cache.clear()
    _preload_feeds()
    env = _env()
    app = _app(env)

    init = _initialize(app, TRIAL)
    assert init.status == 200, init.body

    call = _call(app, "compare_gpu_prices", {"gpu": "H100"})
    assert call.status == 200, call.body
    payload = json.loads(call.body)
    assert "result" in payload or payload.get("error") is None, payload

    # Daily callers, weekly hashes, and headline demand all skip the untagged Trial tools/call.
    assert env.DB.c.execute("SELECT COUNT(*) FROM callers").fetchone()[0] == 0
    assert env.DB.c.execute("SELECT COUNT(*) FROM weekly_callers").fetchone()[0] == 0
    demand = [dict(r) for r in env.DB.c.execute("SELECT traffic_class, n FROM demand")]
    assert all(r["traffic_class"] == "house" for r in demand)
    assert not any(r["traffic_class"] == "external" for r in demand)

    watch = _call(app, "create_watch_key", {"webhook_url": "https://hooks.example.com/lw-trial"})
    assert watch.status == 200, watch.body
    wbody = json.loads(watch.body)
    structured = (wbody.get("result") or {}).get("structuredContent") or {}
    assert structured.get("ok") is True, wbody
    signups = env.WATCH_DB.c.execute(
        "SELECT COALESCE(SUM(n), 0) FROM watch_metrics WHERE metric = 'signups'"
    ).fetchone()[0]
    assert signups == 0

    # N2: hits and tool_calls still log this call, the same way house refs stay in the by-ref tables.
    tools = env.DB.c.execute(
        "SELECT COALESCE(SUM(n), 0) FROM tool_calls WHERE tool = 'compare_gpu_prices'"
    ).fetchone()[0]
    hits = env.DB.c.execute(
        "SELECT COALESCE(SUM(n), 0) FROM hits WHERE kind = 'tool' AND name = 'compare_gpu_prices'"
    ).fetchone()[0]
    assert tools >= 1 and hits >= 1

    # A real outside client on a different IP is still counted (the wiring is not a total skip).
    _initialize(app, CURSOR, ip="198.51.100.9")
    _call(app, "compare_gpu_prices", {"gpu": "H100"}, ip="198.51.100.9")
    assert env.DB.c.execute("SELECT COUNT(*) FROM callers").fetchone()[0] >= 1
    external = env.DB.c.execute(
        "SELECT COALESCE(SUM(n), 0) FROM demand WHERE traffic_class = 'external'"
    ).fetchone()[0]
    assert external >= 1
    W._info_cache.clear()
    print("OK")


if __name__ == "__main__":
    if "--run" in sys.argv:
        _run()
    else:
        raise SystemExit("usage: --run")
