#!/usr/bin/env python3
"""P99: machine-readable URLs must answer a stdlib urllib client that sends its DEFAULT User-Agent (Python-urllib/3.x).

Cloudflare's Browser Integrity Check (error 1010) used to 403 that client while curl got 200, which kept plain
scripts and agents from reading the API. This check fetches each URL with urllib and NO User-Agent override and
exits non-zero on any non-200. Other live checks send a custom UA on purpose, so they would not catch a regression.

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
    "/",
)
MCP_INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "default-ua-check", "version": "1"}}}


def fetch_status(url: str, opener=None, data: bytes | None = None, content_headers: dict | None = None,
                 timeout: int = 30):
    """Return (status, detail). Request carries no User-Agent header, so urllib adds its default one."""
    opener = opener or urllib.request.urlopen
    req = urllib.request.Request(url, data=data, headers=content_headers or {})
    try:
        with opener(req, timeout=timeout) as r:
            return r.status, ""
    except urllib.error.HTTPError as e:
        try:
            body = e.read(80).decode("utf-8", "replace").strip()
        except Exception:
            body = ""
        return e.code, body
    except Exception as e:  # DNS, TLS, timeout: a failure, never a pass
        return None, f"{type(e).__name__}: {e}"


def run(site: str = SITE, hosted: bool = False, opener=None) -> list[str]:
    """Return one failure line per URL that did not answer 200."""
    jobs = [(f"{site}{p}", None, None) for p in SITE_PATHS]
    if hosted:
        jobs.append((f"{HOSTED}/stats.json", None, None))
        jobs.append((f"{HOSTED}/mcp", json.dumps(MCP_INIT).encode(),
                     {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}))
    failures = []
    for url, data, hdrs in jobs:
        status, detail = fetch_status(url, opener, data, hdrs)
        print(f"{status if status is not None else 'ERR'} {'POST' if data else 'GET '} {url}" + (f"  ({detail})" if status != 200 and detail else ""))
        if status != 200:
            failures.append(f"{url}: {status if status is not None else 'ERR'} {detail}".rstrip())
    return failures


def main(argv: list[str]) -> int:
    site = SITE
    if "--site" in argv:
        site = argv[argv.index("--site") + 1].rstrip("/")
    failures = run(site, hosted="--hosted" in argv)
    if failures:
        print("DEFAULT_UA_FAIL: urllib with its default User-Agent did not get 200 from:")
        for f in failures:
            print("  ", f)
        return 1
    print("DEFAULT_UA_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
