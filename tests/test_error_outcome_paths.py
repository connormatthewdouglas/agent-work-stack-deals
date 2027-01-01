"""Error outcome must survive the hosted handler and the stdio output-validation path."""
from __future__ import annotations

import asyncio
import functools
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import pytest as _isolation_pytest


@_isolation_pytest.fixture(autouse=True)
def _isolated_feed_loaders(monkeypatch):
    """Pin fresh loaders to the committed feeds; monkeypatch restores the previous ones afterwards."""
    from tests.feed_isolation import pin_committed_feeds
    pin_committed_feeds(monkeypatch)


ROOT = Path(__file__).resolve().parents[1]

_HOSTED = r"""
import asyncio, importlib.util, json, sys, types
root = sys.argv[1]
sys.path.insert(0, root)
sys.path.insert(0, root + "/hosted/src")
w = types.ModuleType("workers")
w.Response = object
w.WorkerEntrypoint = object
w.fetch = None
sys.modules["workers"] = w
spec = importlib.util.spec_from_file_location("hosted_entry", root + "/hosted/src/entry.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

# A hosted call can fail before the tool itself annotates its result. Return the bare error envelope here so
# only the hosted handler can add the outcome.
def bare_error(**kw):
    raise m.core_deals.DealError("feed_unavailable", "synthetic hosted failure")
bare_error.__name__ = "compare_gpu_prices"
bare_error.__signature__ = __import__("inspect").signature(m.server.compare_gpu_prices)
m.TOOLS[:] = [(bare_error if f.__name__ == "compare_gpu_prices" else f, a) for f, a in m.TOOLS]

async def feeds():
    return None
m._feeds = feeds

msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
       "params": {"name": "compare_gpu_prices", "arguments": {"gpu": "H100", "compact": True}}}
res = asyncio.run(m._handle(msg, types.SimpleNamespace(DB=None), "none"))
print(json.dumps(res))
"""


def test_hosted_handler_adds_outcome_to_error(tmp_path):
    env = dict(os.environ)
    prices = tmp_path / "prices.json"
    prices.write_text(json.dumps({"feed_updated_at": "2026-12-20T12:00:00Z", "rates": [], "vendors": [],
                                  "held_stale": []}), encoding="utf-8")
    env["LANTERN_GPU_PRICES_FILE"] = str(prices)
    r = subprocess.run([sys.executable, "-c", _HOSTED, str(ROOT)], capture_output=True, text=True,
                       timeout=120, env=env, cwd=str(ROOT))
    assert r.returncode == 0, r.stderr[-3000:]
    result = json.loads(r.stdout.strip().splitlines()[-1])["result"]
    out = result["structuredContent"]
    assert result["isError"] is True
    assert out["ok"] is False
    assert out["error"] == {"code": "feed_unavailable", "message": "synthetic hosted failure"}
    assert out["outcome"]["ok"] is False
    assert out["outcome"]["n"] == 0
    assert out["outcome"]["reason"] == "transport_error"
    assert json.loads(result["content"][0]["text"]) == out


@pytest.mark.parametrize("compact", [False, True])
def test_output_validation_error_adds_outcome(monkeypatch, compact):
    from mcp import types as t
    from mcp_server import server

    tool = server.mcp._tool_manager._tools["compare_gpu_prices"]
    orig = tool.fn

    @functools.wraps(orig)
    def broken(*a, **k):
        out = orig(*a, **k)
        return dict(out, ok="invalid synthetic value")

    monkeypatch.setattr(tool, "fn", broken)
    handler = server.mcp._mcp_server.request_handlers[t.CallToolRequest]
    req = t.CallToolRequest(method="tools/call", params=t.CallToolRequestParams(
        name="compare_gpu_prices", arguments={"gpu": "H100", "compact": compact}))
    res = asyncio.run(handler(req))
    root = res.root if hasattr(res, "root") else res
    out = root.structuredContent
    assert root.isError is True
    assert out["ok"] is False
    assert out["error"]["code"] == "internal_error"
    assert out["error"]["message"].startswith("output validation error:")
    assert out["outcome"]["ok"] is False
    assert out["outcome"]["n"] == 0
    assert out["outcome"]["reason"] == "unknown_cause"
    assert out["outcome"]["error_code"] == "internal_error"


@pytest.mark.parametrize("tool,kw,code", [
    ("compare_gpu_prices", {"gpu": "NoSuchGPU"}, "not_found"),
    ("find_available_gpus", {"gpu": "NoSuchGPU"}, "not_found"),
    ("compare_gpu_prices", {"gpu": "H100", "mode": "tiny"}, "invalid_argument"),
    ("find_available_gpus", {"gpu": "H100", "mode": "tiny"}, "invalid_argument"),
])
def test_compact_error_responses_keep_outcome(tool, kw, code):
    from mcp_server import server
    out = getattr(server, tool)(**kw, compact=True)
    plain = getattr(server, tool)(**kw, compact=False)
    assert out["ok"] is False
    assert out["error"]["code"] == code
    assert out["outcome"]["ok"] is False
    assert out["outcome"]["n"] == 0
    assert out == plain
