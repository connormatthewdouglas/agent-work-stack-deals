#!/usr/bin/env python3
"""Offline tests for the EverXCloud offers[] source in wider_gpu.py (SDPE-59). No network, no secrets, no sleeps.
Fixture: fixtures/everxcloud_pricing_20261224.json = raw public GET of https://everxcloud.ai/pricing.json on 2026-12-24.
Run: python3 test_everxcloud_offers.py"""
import copy, hashlib, io, json, os, re, sys
from contextlib import redirect_stderr
from datetime import datetime, timedelta, timezone

D = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, D)
os.chdir(D)
import collect_v2 as c, wider_gpu as w

RAW = json.load(open(os.path.join(D, "fixtures", "everxcloud_pricing_20261224.json")))
UPDATED = datetime.fromisoformat(RAW["updated_at"].replace("Z", "+00:00"))
SEEN = UPDATED.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
NOW = UPDATED + timedelta(minutes=2)
TS = "2026-12-24T10:20:00Z"
OFFERS = RAW["offers"]


def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except ValueError as e:
        return str(e)
    raise AssertionError("expected ValueError")


def payload(offers=None, **kw):
    p = copy.deepcopy(RAW)
    p.update(kw)
    if offers is not None:
        p["offers"] = offers
    return p


# 0) Fixture sanity check
assert len(OFFERS) == 57
assert sum(1 for o in OFFERS if o["availability"] == "in_stock") == 44
assert sum(1 for o in OFFERS if o["availability"] == "out_of_stock") == 13
assert sum(1 for o in OFFERS if o["kind"] == "full_gpu") == 40
assert sum(1 for o in OFFERS if o["kind"] == "gpu_share") == 17

# 1) Normal ingest: 34 in-stock full_gpu listed rows (30 premium on-demand, 2 marketplace on-demand, 2 marketplace spot)
rows, st = w.everxcloud_rows(RAW, TS, now=NOW)
assert len(rows) == st["groups"] == st["valid"] == 34
assert st["not_in_stock"] == 13
assert st["not_full_gpu"] == 10  # 10 in-stock gpu_share (MIG/shared slices)
assert st["not_listed"] == 0 and st["invalid"] == 0
assert st["region_unstated"] == 30  # 30 premium rows have "Premium (location on request)"

by_oid = {r["offer_id"]: r for r in rows}
assert len(by_oid) == 34

for r in rows:
    o = next(x for x in OFFERS if x["offer_id"] == r["offer_id"])
    assert r["vendor"] == "EverXCloud"
    assert r["price_usd_hr"] == round(float(o["price_usd_per_gpu_hour"]), 4)
    assert r["in_stock"] is None and r["vendor_availability"] == "in_stock" and r["gpu_count"] == 1
    assert r["source_url"] == "https://everxcloud.ai/pricing.json" and "?" not in r["source_url"]
    assert r["verified_at"] == r["checked_at"] == SEEN and r["collected_at"] == TS
    assert r["payload_updated_at"] == RAW["updated_at"]
    assert r["offer_id"] in r["price_quote"] and r["offer_id"] in r["source_detail"]
    assert len(r["price_quote"]) <= 200
    amts = [float(x) for x in re.findall(r"\$\s*([0-9][0-9,]*\.?[0-9]*)", r["price_quote"])]
    assert r["price_usd_hr"] in amts, f"price missing from quote: {r['price_quote']}"
    if o["tier"] == "premium":
        assert r["region"] == "all" and r["tier"] == "On-demand (Premium)"
    else:
        assert r["region"] == o["region"]
        assert r["tier"] == ("Spot (Marketplace)" if o["pricing_type"] == "spot" else "On-demand (Marketplace)")

# RTX PRO 6000 Blackwell alias -> RTX PRO 6000, verbatim model kept in quote
r_pro = by_oid["rtx-pro-6000-96gb-marketplace-sg"]
assert r_pro["gpu_model"] == "RTX PRO 6000" and r_pro["vram_gb"] == 96
assert "RTX PRO 6000 Blackwell" in r_pro["price_quote"]

# Marketplace and premium spaces stay distinct for same GPU (B300)
b300_tiers = {r["tier"]: r["price_usd_hr"] for r in rows if r["gpu_model"] == "B300"}
assert b300_tiers == {
    "On-demand (Marketplace)": 7.7,
    "Spot (Marketplace)": 5.18,
    "On-demand (Premium)": 9.11,
}

# 2) Non-listed (indicative) offers are skipped, never published
ind = copy.deepcopy(OFFERS[0])
ind["offer_id"] = "b300-indicative-test"
ind["price_basis"] = "indicative"
ind["price_usd_per_gpu_hour"] = 0.01
rows2, st2 = w.everxcloud_rows(payload(offers=[ind, OFFERS[0]]), TS, now=NOW)
assert len(rows2) == 1 and rows2[0]["offer_id"] == OFFERS[0]["offer_id"] and st2["not_listed"] == 1

# 3) Multi-region deduplication: cheapest wins; tie broken by region name, then offer_id, then feed index
a = copy.deepcopy(OFFERS[0]); a.update(offer_id="b300-eu", region="Europe Central", price_usd_per_gpu_hour=7.50)
b = copy.deepcopy(OFFERS[0]); b.update(offer_id="b300-us", region="US East", price_usd_per_gpu_hour=7.50)
d_exp = copy.deepcopy(OFFERS[0]); d_exp.update(offer_id="b300-ap", region="Asia-Pacific", price_usd_per_gpu_hour=8.10)
rows3, _ = w.everxcloud_rows(payload(offers=[b, d_exp, a]), TS, now=NOW)
assert len(rows3) == 1
assert rows3[0]["offer_id"] == "b300-eu" and rows3[0]["region"] == "Europe Central" and rows3[0]["price_usd_hr"] == 7.50
assert rows3[0]["listed_offer_count"] == 3 and rows3[0]["listed_regions"] == ["Asia-Pacific", "Europe Central", "US East"]
assert "ties broken by region name (alphabetical)" in rows3[0]["source_detail"]

# 4) Stale, future, missing updated_at, bad currency, missing offers[] all raise ValueError
assert "missing or unparseable" in raises(w.everxcloud_rows, payload(updated_at=None), TS, now=NOW)
assert "missing or unparseable" in raises(w.everxcloud_rows, payload(updated_at="2026-12-24T10:00:00"), TS, now=NOW)
assert "future" in raises(w.everxcloud_rows, payload(), TS, now=UPDATED - timedelta(seconds=1))
assert "older than" in raises(w.everxcloud_rows, payload(), TS, now=UPDATED + timedelta(hours=w.EVERXCLOUD_MAX_PAYLOAD_AGE_H, seconds=1))
assert "not USD" in raises(w.everxcloud_rows, payload(currency="EUR"), TS, now=NOW)
assert "no offers[]" in raises(w.everxcloud_rows, {"updated_at": RAW["updated_at"]}, TS, now=NOW)

# 5) everxcloud() raises if zero usable offers (never silent empty success)
orig_get, orig_now = c.get, c.NOW
try:
    c.NOW = lambda: TS
    c.get = lambda u: payload(offers=[o for o in OFFERS if o["availability"] == "out_of_stock"])
    # patch now via updated_at = current utc
    fresh_now = datetime.now(timezone.utc).isoformat()
    c.get = lambda u: payload(offers=[o for o in OFFERS if o["availability"] == "out_of_stock"], updated_at=fresh_now)
    buf = io.StringIO()
    with redirect_stderr(buf):
        assert "no usable" in raises(w.everxcloud)
finally:
    c.get, c.NOW = orig_get, orig_now

print(f"test_everxcloud_offers OK: {len(rows)} rows from {len(OFFERS)} offers")
