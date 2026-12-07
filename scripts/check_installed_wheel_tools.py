#!/usr/bin/env python3
"""Installed-wheel smoke: every registered MCP tool must answer without internal_error / ModuleNotFoundError.

  python scripts/check_installed_wheel_tools.py --installed   # run with an interpreter where the wheel is installed;
                                                               # executes from a temp dir so the checkout is never imported

Sibling of check_benchmark_asset.py --installed (T43), which calls only estimate_job_cost. Five older lazy
`from core...` imports in mcp_server/server.py broke find_available_gpus, get_price_trend and get_price_moves in
the wheel while that check stayed green. This check calls every tool the server registers (tools/list), in-process,
with minimal valid arguments. Tools whose arguments depend on data (rate_id, deal ids, receipt) get them from
earlier calls. Typed errors (invalid_argument, not_found, feed_unavailable) are reported but do not fail;
ok=false with error.code internal_error, or any raised exception, fails.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile

CHILD = r'''
import asyncio, json, sys, traceback
from lantern_works_deals_mcp import server

async def registered():
    return [t.name for t in await server.mcp.list_tools()]

names = asyncio.run(registered())
results = []
cache = {}

def call(name, **args):
    fn = getattr(server, name)
    try:
        out = fn(**args)
    except Exception as e:  # noqa: BLE001
        return {"raised": type(e).__name__, "trace": traceback.format_exc()[-600:]}
    return out if isinstance(out, dict) else {"raised": "non-dict result"}

def rate_id():
    if "rate_id" not in cache:
        c = call("compare_gpu_prices", gpu="H100", mode="full")
        ids = [r.get("rate_id") for r in (c.get("results") or []) if isinstance(r, dict) and r.get("rate_id")]
        cache["rate_id"] = ids[0] if ids else "r_000000000000"
    return cache["rate_id"]

def deal_ids():
    if "deal_ids" not in cache:
        s = call("search_deals", limit=3)
        cache["deal_ids"] = [d.get("id") for d in (s.get("results") or []) if isinstance(d, dict) and d.get("id")]
    return cache["deal_ids"]

def receipt():
    if "receipt" not in cache:
        o = call("estimate_job_cost", gpu_family="H100", job_hours=10, mode="full")
        cache["receipt"] = o.get("receipt") or {}
    return cache["receipt"]

def args_for(name):
    if name in ("compare_gpu_prices", "find_available_gpus"):
        return {"gpu": "H100"}
    if name == "get_price_trend":
        return {"rate_id": rate_id()}
    if name == "compare_deals":
        return {"ids": deal_ids()[:2]}
    if name == "get_deal":
        ids = deal_ids()
        return {"id": ids[0] if ids else "deal-none"}
    if name == "rebuild_quote":
        return {"receipt": receipt()}
    if name == "estimate_job_cost":
        return {"gpu_family": "H100", "job_hours": 10}
    if name == "optimize_stack":
        return {"gpu_hours": 100, "gpu_model": "H100"}
    if name == "optimize_agent_stack":
        return {"description": "100 GPU hours of H100"}
    return {}

for name in names:
    out = call(name, **args_for(name))
    err = out.get("error") if isinstance(out.get("error"), dict) else {}
    results.append({"tool": name, "ok": out.get("ok"), "error_code": err.get("code"),
                    "raised": out.get("raised"), "trace": out.get("trace")})
print("RESULT " + json.dumps({"registered": names, "results": results}))
'''


def judge(payload: dict) -> list[str]:
    errs = []
    registered = payload.get("registered") or []
    seen = {r["tool"] for r in payload.get("results") or []}
    if not registered:
        errs.append("tools/list returned no tools")
    for missing in sorted(set(registered) - seen):
        errs.append(f"{missing}: not called")
    for r in payload.get("results") or []:
        if r.get("raised"):
            errs.append(f"{r['tool']}: raised {r['raised']}")
        elif r.get("error_code") == "internal_error":
            errs.append(f"{r['tool']}: internal_error")
    return errs


def main() -> int:
    with tempfile.TemporaryDirectory() as d:  # outside the source checkout
        p = subprocess.run([sys.executable, "-c", CHILD], cwd=d, capture_output=True, text=True,
                           env={**os.environ, "PYTHONPATH": ""}, timeout=300)
    line = next((l for l in reversed(p.stdout.splitlines()) if l.startswith("RESULT ")), None)
    if p.returncode or line is None:
        print(p.stderr[-2000:])
        print("FAIL: installed-wheel tool smoke crashed")
        return 1
    payload = json.loads(line[len("RESULT "):])
    for r in payload["results"]:
        status = "ok" if r.get("ok") is True else f"ok={r.get('ok')} {r.get('error_code') or ''}".strip()
        if r.get("raised"):
            status = f"raised {r['raised']}"
        print(f"  {r['tool']:<22} {status}")
    errs = judge(payload)
    for e in errs:
        print("FAIL:", e)
    if errs:
        return 1
    print(f"INSTALLED_WHEEL_TOOLS_OK: {len(payload['results'])} registered tools answered without internal_error")
    return 0


if __name__ == "__main__":
    sys.exit(main())
