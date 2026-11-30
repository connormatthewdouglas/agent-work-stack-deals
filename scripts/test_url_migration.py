#!/usr/bin/env python3
"""URL-migration smoke test against the live site (HTTPS only).

- Old GitHub Pages URLs (connormatthewdouglas.github.io/agent-work-stack-deals/...) must 301 to
  the same path on https://thelanternworks.com
- Key pages, canonicals, sitemap URLs and skill links return 200
- /deals.json and /api/v1/deals.json are byte-identical
- query.feed_url is present and fetches the primary feed; query.feed_mirror_url is not required
Usage: python3 scripts/test_url_migration.py [--all-sitemap] [--no-gist]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request

NEW = "https://thelanternworks.com"
OLD = "https://connormatthewdouglas.github.io/agent-work-stack-deals"
PRIMARY_FEED_URL = "https://thelanternworks.com/deals.json"
KEY_PATHS = ["/", "/deals.json", "/api/v1/deals.json", "/schema.json", "/sitemap.xml", "/robots.txt",
             "/agent.json", "/changelog/", "/lanternworks/", "/for-agents/",
             "/skills/lantern-works-deals/SKILL.html", "/SKILL.md", "/query_deals.py", "/USAGE.html", "/install/", "/api/v1/gpu-prices.json"]
OLD_PATHS = ["/", "/deals.json", "/sitemap.xml", "/changelog/", "/lanternworks/", "/for-agents/",
             "/skills/lantern-works-deals/SKILL.html", "/SKILL.md", "/query_deals.py", "/USAGE.html"]
UA = {"User-Agent": "LanternWorksMigrationTest/1.0"}
fails: list[str] = []


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def req(url, follow=True):
    opener = urllib.request.build_opener() if follow else urllib.request.build_opener(NoRedirect)
    for attempt in range(3):
        try:
            r = opener.open(urllib.request.Request(url, headers=UA), timeout=20)
            return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            if e.code >= 500 and attempt < 2:
                time.sleep(2); continue
            return e.code, e.headers, e.read() if e.fp else b""
        except Exception as e:
            if attempt == 2:
                return None, {}, str(e).encode()
            time.sleep(2)


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all-sitemap", action="store_true", help="GET every sitemap URL (slower)")
    ap.add_argument("--no-gist", action="store_true", help="retired: gist mirror is gone; accepted as a no-op")
    a = ap.parse_args()

    for p in OLD_PATHS:
        st, h, _ = req(OLD + p, follow=False)
        loc = (h.get("Location") or "") if h else ""
        check(st == 301 and loc.rstrip("/") == (NEW + p).rstrip("/"), f"old {p} -> {st} {loc}")

    for p in KEY_PATHS:
        st, h, body = req(NEW + p)
        check(st == 200, f"200 {p} ({st})")
        if p == "/" and st == 200:
            m = re.search(rb'<link rel="canonical" href="([^"]+)"', body)
            check(bool(m) and m.group(1).decode().startswith(NEW), f"canonical on / = {m.group(1).decode() if m else None}")
            check(b"github.io" not in body, "no github.io in homepage")

    _, _, feed = req(NEW + "/deals.json?cb=%d" % time.time())
    _, _, v1 = req(NEW + "/api/v1/deals.json?cb=%d" % time.time())
    check(feed == v1 and len(feed) > 1000, f"/deals.json == /api/v1/deals.json ({len(feed)} / {len(v1)} bytes)")
    try:
        doc = json.loads(feed.decode("utf-8"))
        q = doc.get("query") if isinstance(doc, dict) else None
    except Exception:
        doc, q = None, None
    check(isinstance(q, dict), "primary /deals.json has a query object")
    feed_url = q.get("feed_url") if isinstance(q, dict) else None
    check(feed_url == PRIMARY_FEED_URL, f"query.feed_url is the primary feed ({feed_url!r})")
    # No mirror URL is required. If one is still published, do not fetch it (the gist is 404).
    check(
        "feed_mirror_url" not in (q or {}) or isinstance((q or {}).get("feed_mirror_url"), str),
        "query.feed_mirror_url is optional (not required)",
    )
    if feed_url == PRIMARY_FEED_URL:
        st, _, body = req(feed_url + "?cb=%d" % time.time())
        check(st == 200 and body == feed, f"query.feed_url fetches the primary feed ({st})")
    # --no-gist is accepted and ignored (gist lockstep retired).
    _ = a.no_gist

    st, _, sm = req(NEW + "/sitemap.xml")
    locs = re.findall(r"<loc>([^<]+)</loc>", sm.decode("utf-8", "replace"))
    check(len(locs) > 0 and all(u.startswith(NEW + "/") for u in locs), f"sitemap {len(locs)} URLs all on {NEW}")
    sample = locs if a.all_sitemap else locs[:: max(1, len(locs) // 15)]
    for u in sample:
        st, _, _ = req(u)
        check(st == 200, f"sitemap 200 {u.replace(NEW, '')} ({st})")

    st, _, aj = req(NEW + "/agent.json")
    for u in sorted(set(re.findall(r'https://thelanternworks\.com[^"\s)]*', aj.decode("utf-8", "replace")))):
        s2, _, _ = req(u)
        check(s2 == 200, f"agent.json link {u.replace(NEW, '') or '/'} ({s2})")

    print(f"\n{len(fails)} failure(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
