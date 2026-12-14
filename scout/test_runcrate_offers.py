#!/usr/bin/env python3
"""Offline tests for the Runcrate offers[] source in wider_gpu.py (SDPE-50). No network, no secrets, no sleeps.
Fixture: fixtures/runcrate_gpu_pricing_20261214.json = the raw public feed GET of 2026-12-14 (gpus[] summary + 188 offers[], all pricing "on_demand").
Run: python3 test_runcrate_offers.py"""
import copy, hashlib, io, json, os, re, sys
from contextlib import redirect_stderr
from datetime import datetime, timedelta, timezone
D = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, D); os.chdir(D)
import collect_v2 as c, wider_gpu as w

RAW = json.load(open(os.path.join(D, "fixtures", "runcrate_gpu_pricing_20261214.json")))
FETCHED = datetime.fromisoformat(RAW["fetched_at"].replace("Z", "+00:00"))
NOW = FETCHED + timedelta(minutes=2)
TS = "2026-12-14T14:25:00Z"
OFFERS = RAW["offers"]
def raises(fn, *a, **k):
    try: fn(*a, **k)
    except ValueError as e: return str(e)
    raise AssertionError("expected ValueError")
def payload(offers=None, **kw):
    p = copy.deepcopy(RAW); p.update(kw)
    if offers is not None: p["offers"] = offers
    return p

# 0) the fixture is what the vendor describes: gpus[] is a summary, offers[] are single on-demand offers
assert len(OFFERS) == 188 and {o["pricing"] for o in OFFERS} == {"on_demand"} and "min_price_hr" in RAW["gpus"][0]
assert all(k in o for o in OFFERS for k in ("gpu", "gpu_count", "region", "pricing", "price_per_gpu_hour"))

rows, st = w.runcrate_rows(RAW, TS, now=NOW)
groups = {}
for o in OFFERS: groups.setdefault((o["gpu"], o["gpu_count"]), []).append(o)
# 1) one row per (gpu, gpu_count), each one a verbatim concrete offer: the cheapest on-demand offer of its group, with that offer's own region and price
assert len(rows) == len(groups) == st["groups"] == 74 and st["on_demand_valid"] == 188 and st["not_on_demand"] == st["invalid"] == 0
for r in rows:
    g = next(k for k in groups if w.RUNCRATE_NAMES.get(w._RC_VRAM.sub("", k[0]), w._RC_VRAM.sub("", k[0])) == r["gpu_model"] and k[1] == r["gpu_count"] and f"({k[1]}x GPU)" in r["tier"]
             and r["offer_index"] < len(OFFERS) and OFFERS[r["offer_index"]]["gpu"] == k[0])
    o = OFFERS[r["offer_index"]]
    assert r["price_usd_hr"] == o["price_per_gpu_hour"] == min(x["price_per_gpu_hour"] for x in groups[g])
    assert r["region"] == o["region"] and r["gpu_count"] == o["gpu_count"] == g[1] and r["tier"] == f"On-demand instance ({g[1]}x GPU)"
    assert r["listed_offer_count"] == len(groups[g]) and r["listed_regions"] == sorted({x["region"] for x in groups[g]})
    assert r["vendor"] == "Runcrate" and r["in_stock"] is None and r["offer_count"] is None and r["source_url"] == w.RUNCRATE_URL.split("?")[0] and "?" not in r["source_url"]
    # quote is text with the price as a $ amount (T41-01 reads $ amounts); every value is the offer's own, verbatim
    assert r["price_quote"] == f"Runcrate offers[]: {o['gpu']} {o['gpu_count']}x, region {o['region']}, on_demand, " + "$" + f"{o['price_per_gpu_hour']}/GPU-hr" and len(r["price_quote"]) <= 200
    amts = [float(x) for x in re.findall(r"\$\s*([0-9][0-9,]*\.?[0-9]*)", r["price_quote"])]
    assert r["price_usd_hr"] in amts, "published price must appear as a $ amount in the quote"
    # N1: min_gpus = gpu_count is labelled an inference on multi-GPU rows only
    assert ("min_gpus = gpu_count is an inference" in r["source_detail"]) == (r["gpu_count"] > 1)
    # N3: a tie among equal-price offers is documented in source_detail
    same = sum(1 for x in groups[g] if x["price_per_gpu_hour"] == o["price_per_gpu_hour"])
    assert ("ties broken by region name (alphabetical)" in r["source_detail"]) == (same > 1)
    if same > 1: assert r["region"] == min(x["region"] for x in groups[g] if x["price_per_gpu_hour"] == o["price_per_gpu_hour"])
    assert (r.get("whole_server_only") is True) == (r["gpu_count"] > 1)
# 2) gpus[] is never a price: poison the summary, nothing changes
p = payload(); [g.update(min_price_hr=0.01, max_price_hr=999.0, avg_price_hr=5.0) for g in p["gpus"]]
r2, _ = w.runcrate_rows(p, TS, now=NOW); assert [(x["gpu_model"], x["tier"], x["price_usd_hr"]) for x in r2] == [(x["gpu_model"], x["tier"], x["price_usd_hr"]) for x in rows]
assert not any(x["price_usd_hr"] in (0.01, 999.0, 5.0) for x in r2)
# 3) only pricing == "on_demand": cheaper non-on-demand offers are skipped and counted, never read
extra = [dict(OFFERS[0], pricing="reserved", price_per_gpu_hour=0.01), dict(OFFERS[0], pricing="spot", price_per_gpu_hour=0.02), dict(OFFERS[0], pricing=None, price_per_gpu_hour=0.03), "junk", None]
r3, s3 = w.runcrate_rows(payload(OFFERS + extra), TS, now=NOW)
assert s3["not_on_demand"] == 5 and [(x["gpu_model"], x["tier"], x["price_usd_hr"]) for x in r3] == [(x["gpu_model"], x["tier"], x["price_usd_hr"]) for x in rows]
# 4) unusable offers are dropped and counted, not repaired: no price, zero/negative/str/bool price, bad gpu_count, no gpu name
bad = [dict(OFFERS[0], price_per_gpu_hour=None), dict(OFFERS[0], price_per_gpu_hour=0), dict(OFFERS[0], price_per_gpu_hour=-1), dict(OFFERS[0], price_per_gpu_hour="0.5"),
       dict(OFFERS[0], price_per_gpu_hour=True), dict(OFFERS[0], gpu_count=0), dict(OFFERS[0], gpu_count="8"), dict(OFFERS[0], gpu_count=True), dict(OFFERS[0], gpu=""), dict(OFFERS[0], gpu=None)]
r4, s4 = w.runcrate_rows(payload(OFFERS + bad), TS, now=NOW)
assert s4["invalid"] == len(bad) and len(r4) == len(rows) and [x["price_usd_hr"] for x in r4] == [x["price_usd_hr"] for x in rows]
# 5) unknown stays unknown: a missing region is not guessed (row region "all" = unstated, quote carries null)
one = [dict(OFFERS[0], region=None), dict(OFFERS[1], region="  ")]
r5, s5 = w.runcrate_rows(payload(one), TS, now=NOW)
assert s5["region_unstated"] == 2 and all(x["region"] == "all" for x in r5) and "region not stated" in r5[0]["price_quote"]
# 6) timestamps: the check time is the feed's own fetched_at (never later than our read); collected_at is the read time handed in; nothing is stamped "now"
assert all(x["verified_at"] == x["checked_at"] == "2026-12-14T14:23:05Z" and x["collected_at"] == TS for x in rows)
assert all(x["payload_fetched_at"] == RAW["fetched_at"] for x in rows)
# 7) provenance: payload hash (canonical JSON) and the offers[] position are on every row; no vendor offer id is invented
sha = hashlib.sha256(json.dumps(RAW, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
assert all(x["payload_sha256"] == sha and f"offers[{x['offer_index']}]" in x["source_detail"] and sha[:16] in x["source_detail"] and w.RUNCRATE_URL in x["source_detail"] for x in rows)
assert not any(k in x for x in rows for k in ("offer_id", "listing_id", "node_id", "machine_id"))
# 8) a feed that cannot be trusted fails the source (it never yields rows with a made-up or stale time)
assert "offers[]" in raises(w.runcrate_rows, {"gpus": [], "fetched_at": RAW["fetched_at"]}, TS, now=NOW)
assert "offers[]" in raises(w.runcrate_rows, {"gpus": [], "offers": "x", "fetched_at": RAW["fetched_at"]}, TS, now=NOW)
assert "fetched_at" in raises(w.runcrate_rows, {k: v for k, v in RAW.items() if k != "fetched_at"}, TS, now=NOW)
assert "fetched_at" in raises(w.runcrate_rows, payload(fetched_at="yesterday"), TS, now=NOW)
assert "fetched_at" in raises(w.runcrate_rows, payload(fetched_at="2026-12-14T14:23:05"), TS, now=NOW)        # no zone = not evidence
assert "future" in raises(w.runcrate_rows, RAW, TS, now=FETCHED - timedelta(seconds=1))
assert "older" in raises(w.runcrate_rows, RAW, TS, now=FETCHED + timedelta(hours=w.RUNCRATE_MAX_PAYLOAD_AGE_H, seconds=1))
w.runcrate_rows(RAW, TS, now=FETCHED + timedelta(hours=w.RUNCRATE_MAX_PAYLOAD_AGE_H))   # exactly at the limit still reads
# 9) runcrate(): one GET of the public feed URL; an empty / non-on-demand feed is a FAILED source, not a silent success
calls = []
def fake(rc_payload):
    def get(url, data=None): calls.append((url, data)); return rc_payload
    return get
fresh = payload(fetched_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
real_get, c.get = c.get, fake(fresh)
try:
    err = io.StringIO()
    with redirect_stderr(err): got = w.runcrate()
    assert calls == [(w.RUNCRATE_URL, None)] and len(got) == 74 and "74 rows" in err.getvalue()
    c.get = fake(payload([dict(o, pricing="spot") for o in OFFERS], fetched_at=fresh["fetched_at"]))
    with redirect_stderr(io.StringIO()): assert "no usable on-demand" in raises(w.runcrate)
    c.get = fake(payload([], fetched_at=fresh["fetched_at"]))
    with redirect_stderr(io.StringIO()): assert "no usable on-demand" in raises(w.runcrate)
finally: c.get = real_get
# 10) failure path = per-vendor isolation: Runcrate's last-good rows are kept held with their ORIGINAL stamps, never refreshed; past the ceiling they are dropped
now = NOW + timedelta(hours=5)
kept, info = w.keep_for_failed(rows + [dict(rows[0], vendor="Verda")], {"Runcrate": "URLError: boom"}, now)
assert len(kept) == len(rows) and info["Runcrate"]["kept_rows"] == len(rows) and all(k["vendor"] == "Runcrate" for k in kept)
assert all(k["feed_status"] == "held_probe_error" and k["verified_at"] == "2026-12-14T14:23:05Z" and k["checked_at"] == "2026-12-14T14:23:05Z" and k["collected_at"] == TS for k in kept)
kept, info = w.keep_for_failed(rows, {"Runcrate": "x"}, FETCHED + timedelta(hours=w.KEEP_CEILING_H + 1))
assert kept == [] and info["Runcrate"]["dropped_past_ceiling"] == len(rows) and w.KEEP_CEILING_H <= 36
print("test_runcrate_offers OK:", len(rows), "rows from", len(OFFERS), "offers")
