#!/usr/bin/env python3
"""Gauge re21 live check: every repo raw data path must 404 on the site, or have no stock claim/availability
fields; /data/gpu_availability/latest.json must 404."""
import json, os, sys, urllib.request, urllib.error
sys.path.insert(0, os.path.dirname(__file__))
from guard_site_raw_data import has_avail, ALLOW, RAW_DIRS, is_allowed, is_snapshot_pub
BASE = os.environ.get("LW_SITE", "https://thelanternworks.com")
def get(path):
    try:
        r = urllib.request.urlopen(urllib.request.Request(f"{BASE}/{path}?ref=ci&cb={os.getpid()}", headers={"User-Agent": "lantern-works-ci"}), timeout=20)
        return r.status, r.read()
    except urllib.error.HTTPError as e: return e.code, b""
paths = sorted({os.path.join(r, f) for d in RAW_DIRS for r, _, fs in os.walk(d) for f in fs if f.endswith(".json")})
paths.append("data/gpu_availability/latest.json")
bad = []
for p in sorted(set(paths)):
    code, body = get(p)
    if p == "data/gpu_availability/latest.json" and code != 404: bad.append(f"{p}: {code}, expected 404")
    elif code == 200:
        try: o = json.loads(body)
        except Exception: o = None
        if not is_allowed(p): bad.append(f"{p}: served (200)")
        elif o is not None and has_avail(o) and not is_snapshot_pub(p): bad.append(f"{p}: availability fields")
# re23 Q2: every repo .json the site may serve outside api/v1 (any folder), plus every .json URL in the sitemap
from guard_site_raw_data import served_json
SERVED = {p for p in served_json(".") if not p.startswith(RAW_DIRS)} - set(paths)
try:
    from read_public_sitemap import read_public_sitemap
    sm = read_public_sitemap(f"{BASE}/sitemap.xml")
    import re as _re
    SERVED |= {u.split(BASE + "/", 1)[1] for u in _re.findall(r"<loc>([^<]+\.json)</loc>", sm)
               if u.startswith(BASE + "/") and not u.split(BASE + "/", 1)[1].startswith("api/v1/")}
except Exception as e:
    status = f" HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else ""
    bad.append(f"sitemap.xml unreadable: {type(e).__name__}{status}")
ROOT_JSON = sorted(SERVED)
for p in ROOT_JSON:
    code, body = get(p)
    if code != 200: continue
    try: o = json.loads(body)
    except Exception: continue
    if has_avail(o) and not is_snapshot_pub(p): bad.append(f"{p}: served JSON with in_stock/availability fields")
print(f"sampled {len(set(paths))} raw paths + {len(ROOT_JSON)} other served JSON")
if bad: print("PUBLIC_RAW_FAIL"); [print(" ", b) for b in bad]; sys.exit(1)
print("PUBLIC_RAW_OK")
