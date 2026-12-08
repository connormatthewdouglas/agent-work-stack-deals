#!/usr/bin/env python3
"""P99: machine-readable URLs must answer clients that send a NON-default User-Agent.

Cloudflare blocks the bare default Python-urllib User-Agent (Python-urllib/3.x) with HTTP 403 "error code: 1010"
by a Cloudflare-wide UA signature (Brain #1807; not caused by our zone's settings: Browser Integrity Check off,
path-scoped or zone-wide, did not change it). That case is probed and reported as a known XFAIL. It never fails
the run. If it starts returning 200 we print XPASS so we notice, and still do not fail.
Clients that set any other User-Agent are what we control through our docs (set a User-Agent), so those are the
pass/fail: every checked URL must answer 200 for a curl UA, a python-requests UA and a custom UA.

Usage: check_default_ua_access.py [--hosted] [--site URL]
  --hosted  also check the hosted MCP (workers.dev): POST /mcp initialize and GET /stats.json
Env: LW_SITE overrides the site base (default https://thelanternworks.com).
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

SITE = os.environ.get("LW_SITE", "https://thelanternworks.com").rstrip("/")
HOSTED = "https://lantern-works-mcp.lantern-works.workers.dev"
SITE_PATHS = (
    "/api/v1/gpu-prices.json",
    "/api/v1/gpu-prices/history.json",
    "/stats.json",
    "/llms.txt",
    "/openapi.json",
)
# Non-default User-Agents that must get 200 (pass/fail).
PASS_UAS = ("curl/8.5.0", "python-requests/2.31.0", "lantern-works-smoke/1.0")
MCP_INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "default-ua-check", "version": "1"}}}
XFAIL_LABEL = "XFAIL (Cloudflare-wide UA signature block, Brain #1807)"


def fetch_status(url: str, user_agent: str | None, opener=None, data: bytes | None = None,
                 content_headers: dict | None = None, timeout: int = 30):
    """Return (status, detail). user_agent=None sends no User-Agent header, so urllib adds its default."""
    opener = opener or urllib.request.urlopen
    headers = dict(content_headers or {})
    if user_agent is not None:
        headers["User-Agent"] = user_agent
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with opener(req, timeout=timeout) as r:
            return r.status, ""
    except urllib.error.HTTPError as e:
        try:
            body = e.read(80).decode("utf-8", "replace").strip().replace("\n", " ")
        except Exception:
            body = ""
        return e.code, body
    except Exception as e:  # DNS, TLS, timeout: a failure, never a pass
        return None, f"{type(e).__name__}: {e}"


def jobs_for(site: str, hosted: bool) -> list[tuple[str, bytes | None, dict | None]]:
    jobs = [(f"{site}{p}", None, None) for p in SITE_PATHS]
    if hosted:
        jobs.append((f"{HOSTED}/stats.json", None, None))
        jobs.append((f"{HOSTED}/mcp", json.dumps(MCP_INIT).encode(),
                     {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}))
    return jobs


def run(site: str = SITE, hosted: bool = False, opener=None) -> tuple[list[str], list[str]]:
    """Return (failures, xpass). failures: non-default UA did not get 200. xpass: default urllib got 200."""
    failures, xpass = [], []
    for url, data, hdrs in jobs_for(site, hosted):
        method = "POST" if data else "GET "
        for ua in PASS_UAS:
            status, detail = fetch_status(url, ua, opener, data, hdrs)
            shown = status if status is not None else "ERR"
            print(f"{shown} {method} UA={ua!r} {url}" + (f"  ({detail})" if status != 200 and detail else ""))
            if status != 200:
                failures.append(f"{url} [UA={ua}]: {shown} {detail}".rstrip())
        status, detail = fetch_status(url, None, opener, data, hdrs)  # bare default urllib UA
        if status == 200:
            xpass.append(url)
            print(f"XPASS {method} default urllib UA {url}: 200 (was blocked, Brain #1807)")
        else:
            print(f"{XFAIL_LABEL} {method} default urllib UA {url}: {status if status is not None else 'ERR'}")
    return failures, xpass


def main(argv: list[str]) -> int:
    site = SITE
    if "--site" in argv:
        site = argv[argv.index("--site") + 1].rstrip("/")
    failures, xpass = run(site, hosted="--hosted" in argv)
    if xpass:
        print(f"DEFAULT_URLLIB_XPASS: {len(xpass)} URL(s) now answer 200 to the default urllib UA; revisit Brain #1807.")
    if failures:
        print("NONDEFAULT_UA_FAIL: a non-default User-Agent did not get 200 from:")
        for f in failures:
            print("  ", f)
        return 1
    print("NONDEFAULT_UA_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
