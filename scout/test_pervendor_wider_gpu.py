#!/usr/bin/env python3
"""Offline tests for per-vendor isolation in wider_gpu.py (Bjorn 2026-12-14, Dec 1 feed rule): no network, no secrets, no clock sleeps.
One vendor failing -> its rows are the last good rows with ORIGINAL timestamps, marked held/stale, expired ones dropped; others fresh.
All failing / no fresh rows / structural error -> old reject behaviour. Also asserts the Clore path uses collect_v2.clore_get (bounded retry).
Run: python3 test_pervendor_wider_gpu.py"""
import io, json, os, sys, tempfile, urllib.error
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
D = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, D); os.chdir(D)
import collect_v2 as c, wider_gpu as w, scout_io

REAL_NOW = c.NOW
FMT = "%Y-%m-%dT%H:%M:%SZ"
def ago(h): return (datetime.now(timezone.utc) - timedelta(hours=h)).replace(microsecond=0).strftime(FMT)
FAIL = set(); CLORE_CALLS = [0]
def boom(name):
    if name in FAIL: raise RuntimeError(name + " boom")
def mk(vendor, fam, tier, price, ts, **kw): return w.row(vendor, fam, None, 80, tier, price, "basis" if price else None, "detail", ts, **kw)
def f_runpod(): boom("RunPod"); return [mk("RunPod", "B200", "On-demand (Secure Cloud)", 7.99, c.NOW())]
def f_vast(*a): boom("Vast.ai"); return [mk("Vast.ai", "B200", "Marketplace on-demand (verified)", 9.0, c.NOW(), offer_count=6)]
def f_obl(): boom("Oblivus"); return [mk("Oblivus", "B200", "On-demand", None, c.NOW(), available_gpus=2)]
def f_obl_listed():
    boom("Oblivus listed"); r = mk("Oblivus", "H200", "On-demand", 3.5, c.NOW()); r["source_url"] = w.OBL_PRICING_URL; return [r]
def f_verda(*a): boom("Verda"); return [mk("Verda", "B300", "On-demand instance (1x GPU)", 11.35, c.NOW())]
def f_runcrate(): boom("Runcrate"); return [mk("Runcrate", "RTX 4090", "On-demand instance (1x GPU)", 0.56, c.NOW(), gpu_count=1)]
def f_everxcloud(): boom("EverXCloud"); return [mk("EverXCloud", "B300", "On-demand (Marketplace)", 7.7, c.NOW(), gpu_count=1)]
def f_stack99(): boom("99Stack Cloud"); return [mk("99Stack Cloud", "L40S", "On-demand", 1.9178, c.NOW(), gpu_count=1)]
SRV = {"servers": [{"rented": False, "specs": {"gpu": "4x NVIDIA L4", "gpuram": 23}}]}
def f_clore_get(sleep=None):
    CLORE_CALLS[0] += 1
    if "Clore.ai" in FAIL: raise urllib.error.HTTPError(c.CLORE, 401, "Unauthorized", {}, None)
    return SRV
c.clore_get = f_clore_get
c.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError("wider_gpu must not call c.get directly for Clore"))
w.runpod, w.vast, w.oblivus, w.oblivus_listed, w.verda = f_runpod, f_vast, f_obl, f_obl_listed, f_verda
w.runcrate = f_runcrate
w.everxcloud = f_everxcloud
w.stack99 = f_stack99
VENDORS = {"RunPod", "Vast.ai", "Clore.ai", "99Stack Cloud", "Oblivus", "Verda", "Runcrate", "EverXCloud"}

def fresh_out():
    o = tempfile.mkdtemp()
    snap = {"version": "3.2", "collected_at": REAL_NOW(), "rows": [{"vendor": "X", "gpu_model": "H100 SXM", "vram_gb": 80, "tier": "t", "region": "all", "in_stock": None}]}
    enr = {"version": "3.2", "stats": {}, "rows": [{"vendor": "X", "gpu": "H100 SXM", "vram_gb": 80, "tier": "t"}]}
    scout_io.write_latest(snap, enr, o); return o
def run(o, fail=(), at=None):
    """one wider_gpu.main run; at = hours ago to fake the whole run's clock (c.NOW). -> (rc, stderr text, latest doc or None)"""
    FAIL.clear(); FAIL.update(fail); c.NOW = (lambda: ago(at)) if at is not None else REAL_NOW
    err, out = io.StringIO(), io.StringIO()
    try:
        with redirect_stderr(err), redirect_stdout(out): rc = w.main(o, "unused")
    finally: c.NOW = REAL_NOW; FAIL.clear()
    p = os.path.join(o, w.LATEST); return rc, err.getvalue(), (json.load(open(p)) if os.path.exists(p) else None)
def files(o, key): return sorted(f for f in os.listdir(o) if key in f)
def by_vendor(doc, v): return [r for r in doc["rows"] if r["vendor"] == v]
STAMPS = ("collected_at", "verified_at", "checked_at")

# ---- 0: the module facts the rule depends on ----
assert w.KEEP_CEILING_H <= 168 and w.KEEP_CEILING_H == 36, "ceiling never above the 168h cap (36h = importer MAX_AGE)"
assert "c.clore_get()" in open(os.path.join(D, "wider_gpu.py")).read() and "c.get(c.CLORE)" not in open(os.path.join(D, "wider_gpu.py")).read()

# ---- 1: Clore path uses collect_v2.clore_get (hotfix 2026-12-14) ----
CLORE_CALLS[0] = 0; rows = w.clore(); assert CLORE_CALLS[0] == 1 and rows and rows[0]["vendor"] == "Clore.ai", "clore() must go through c.clore_get"
FAIL.add("Clore.ai")
try: w.clore(); raise SystemExit("expected clore() to raise after clore_get gives up")
except urllib.error.HTTPError as ex: assert ex.code == 401
FAIL.clear()
# real clore_get retry, bounded: 401, 401, ok (no sleeping)
import importlib; real_c = importlib.import_module("collect_v2"); importlib.reload(real_c)  # f_clore_get replaced the attribute; reload to exercise the real retry
n = [0]
def flaky(url, data=None):
    n[0] += 1
    if n[0] <= 2: raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)
    return SRV
real_c.get = flaky; waits = []; assert real_c.clore_get(sleep=waits.append) == SRV and n[0] == 3 and waits == [2, 5]
n[0] = -99
try: real_c.clore_get(sleep=lambda s: None); raise SystemExit("expected 401 after bounded tries")
except urllib.error.HTTPError: assert n[0] == -99 + real_c.CLORE_TRIES
# the module-level c used by wider_gpu is the (re)loaded module object: restore our fakes on it
c.clore_get = f_clore_get; c.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError("no direct get"))

# ---- 2: none failing ----
o = fresh_out(); rc, err, doc = run(o)
assert rc == 0 and not doc["errors"] and doc["meta"]["partial"] is False and doc["meta"]["kept_stale_rows"] == 0 and {r["vendor"] for r in doc["rows"]} == VENDORS
assert "ALERT" not in err and not files(o, "PARTIAL") and not files(o, "REJECTED") and scout_io.verify_generation(o) == []
assert not any(r.get("feed_status") == "held_probe_error" for r in doc["rows"])

# ---- 3: one vendor failing (Clore 401): its rows kept with ORIGINAL stamps, held; others fresh ----
o = fresh_out(); rc, err, good = run(o, at=5)            # prior good run, 5h old
OLD = {(r["vendor"], r["gpu_model"], r["tier"]): {k: r[k] for k in STAMPS} for r in good["rows"]}
assert all(v["collected_at"] == good["rows"][0]["collected_at"] for v in OLD.values())
rc, err, doc = run(o, fail={"Clore.ai"})
assert rc == 0 and os.path.exists(os.path.join(o, w.LATEST)) and not files(o, "REJECTED"), "partial run must publish, not reject"
assert set(doc["errors"]) == {"Clore.ai"} and "HTTP Error 401" in doc["errors"]["Clore.ai"] and doc["meta"]["partial"] is True
cl = by_vendor(doc, "Clore.ai"); assert cl and doc["meta"]["kept_stale_rows"] == len(cl)
for r in cl:
    k = (r["vendor"], r["gpu_model"], r["tier"]); assert {s: r[s] for s in STAMPS} == OLD[k], "original timestamps, never restamped"
    assert r["feed_status"] == "held_probe_error" and r["availability_reason"] == "stale" and r["availability_reason_detail"] == "probe_error"
    assert r["probe_error"] == {"type": "HTTPError", "message": "HTTP Error 401: Unauthorized"}
for v in VENDORS - {"Clore.ai"}:
    rs = by_vendor(doc, v); assert rs and all(r["verified_at"] > good["rows"][0]["verified_at"] and not r.get("feed_status") and "probe_error" not in r for r in rs), v
assert doc["collected_at"] > good["collected_at"]
info = doc["meta"]["kept_stale_vendors"]["Clore.ai"]; assert info["kept_rows"] == len(cl) and info["kept_from"] == w.LATEST and info["oldest_original_check"] == good["rows"][0]["checked_at"]
assert "ALERT source failed: Clore.ai" in err and "PARTIAL run" in err and "401" in err and files(o, "_PARTIAL.json")
assert scout_io.verify_generation(o) == [] and scout_io.screen_optional(o) == [], "published file registered and passes the 6h file screen"
cn = doc["meta"]["counts"]; assert cn["total_rows"] == len(doc["rows"]) == cn["publishable_rows"] + cn["stock_only_rows"] + cn["held_rows"] and cn["held_rows"] >= len(cl)
# 3b: still failing next cycle: still the ORIGINAL stamps (chain through the previous partial file), error refreshed
rc, err, doc2 = run(o, fail={"Clore.ai"}); assert rc == 0
for r in by_vendor(doc2, "Clore.ai"): assert {s: r[s] for s in STAMPS} == OLD[(r["vendor"], r["gpu_model"], r["tier"])]
# 3c: recovers: fresh Clore rows, no held marks
rc, err, doc3 = run(o); assert rc == 0 and not doc3["errors"] and all(r["verified_at"] > good["rows"][0]["verified_at"] and not r.get("feed_status") for r in by_vendor(doc3, "Clore.ai"))

# ---- 4: kept rows past the ceiling are dropped (never kept, never restamped) ----
o = fresh_out(); run(o, at=40)                            # 40h old > 36h ceiling
rc, err, doc = run(o, fail={"Clore.ai"})
assert rc == 0 and by_vendor(doc, "Clore.ai") == [] and doc["meta"]["kept_stale_vendors"]["Clore.ai"]["kept_rows"] == 0 and doc["meta"]["kept_stale_vendors"]["Clore.ai"]["dropped_past_ceiling"] >= 1
assert "dropped 1 past the 36h ceiling" in err or "past the 36h ceiling" in err and "ALERT" in err
o = fresh_out(); run(o, at=30); rc, err, doc = run(o, fail={"Clore.ai"}); assert by_vendor(doc, "Clore.ai"), "30h < 36h: kept"
# row with no check time is dropped, not guessed
o = fresh_out(); run(o, at=2); p = os.path.join(o, w.LATEST); d = json.load(open(p))
for r in d["rows"]:
    if r["vendor"] == "Clore.ai": r["checked_at"] = r["verified_at"] = None
json.dump(d, open(p, "w")); rc, err, doc = run(o, fail={"Clore.ai"}); assert rc == 0 and by_vendor(doc, "Clore.ai") == [] and doc["meta"]["kept_stale_vendors"]["Clore.ai"]["dropped_no_timestamp"] >= 1

# ---- 5: failed vendor with no prior file at all: others still publish, nothing invented ----
o = fresh_out(); rc, err, doc = run(o, fail={"Clore.ai"})
assert rc == 0 and by_vendor(doc, "Clore.ai") == [] and doc["meta"]["kept_stale_vendors"]["Clore.ai"]["kept_rows"] == 0 and "ALERT source failed: Clore.ai" in err
# 5b: latest missing (moved aside) -> falls back to newest good dated snapshot
o = fresh_out(); run(o, at=5); os.replace(os.path.join(o, w.LATEST), os.path.join(o, "wider_gpu_prices_SKIPPED_x.json"))
rc, err, doc = run(o, fail={"Clore.ai"}); assert rc == 0 and by_vendor(doc, "Clore.ai") and doc["meta"]["kept_stale_vendors"]["Clore.ai"]["kept_from"].startswith("wider_gpu_prices_2")

# ---- 6: Oblivus has two sources; only the failed one is held ----
o = fresh_out(); run(o, at=5); rc, err, doc = run(o, fail={"Oblivus listed"})
ob = by_vendor(doc, "Oblivus"); held = [r for r in ob if r.get("feed_status")]; fresh = [r for r in ob if not r.get("feed_status")]
assert rc == 0 and held and fresh and all(r["source_url"] == w.OBL_PRICING_URL for r in held) and all(r["source_url"] != w.OBL_PRICING_URL for r in fresh)

# ---- 7: all failing -> old behaviour ----
o = fresh_out(); run(o, at=5)
rc, err, doc = run(o, fail={"RunPod", "Vast.ai", "Clore.ai", "Oblivus", "99Stack Cloud", "Oblivus listed", "Verda", "Runcrate", "EverXCloud"})
assert rc == 1 and doc is None and files(o, "REJECTED") and files(o, "_FAILED.json") and "moved" in err and "ALERT" not in err
# 7b: others deliver nothing fresh (only Clore ok, with a row) but one fails -> still publishes; zero fresh rows -> rejects
o = fresh_out(); run(o, at=5)
_clore = w.clore; w.clore = lambda: []; rc, err, doc = run(o, fail={"RunPod", "Vast.ai", "Oblivus", "99Stack Cloud", "Oblivus listed", "Verda", "Runcrate", "EverXCloud"}); w.clore = _clore
assert rc == 1 and doc is None, "no fresh rows at all -> reject"

# ---- 8: structural error -> old behaviour ----
o = fresh_out(); run(o, at=5)
orig = w.runpod; w.runpod = lambda: [dict(f_runpod()[0], source_url="http://bad")]
rc, err, doc = run(o); w.runpod = orig
assert rc == 1 and doc is None and files(o, "REJECTED"), "structural AssertionError keeps the reject path"

# ---- 9: kept-row helper never changes stamps, and refuses to if they would ----
now = datetime.now(timezone.utc)
prev = [mk("Clore.ai", "L4", "Marketplace on-demand", None, ago(3)), mk("Clore.ai", "T4", "Marketplace on-demand", None, ago(200)), mk("Verda", "B300", "t", 1.0, ago(3))]
kept, info = w.keep_for_failed(prev, {"Clore.ai": "HTTPError: HTTP Error 401: Unauthorized"}, now)
assert len(kept) == 1 and kept[0]["gpu_model"] == "L4" and kept[0]["checked_at"] == prev[0]["checked_at"] and info["Clore.ai"]["dropped_past_ceiling"] == 1
assert prev[0].get("feed_status") is None and "probe_error" not in prev[0], "input rows are not mutated"
# ---- 10: future-dated kept rows are dropped (Gauge N2), strictly-future rule; boundary and normal rows unaffected ----
fut_prev = [mk("Clore.ai", "L4", "Marketplace on-demand", None, ago(-3)),        # 3h in the future
            mk("Clore.ai", "T4", "Marketplace on-demand", None, ago(-2 / 60)),    # 2 minutes in the future
            mk("Clore.ai", "V100", "Marketplace on-demand", None, ago(2))]
kept, info = w.keep_for_failed(fut_prev, {"Clore.ai": "HTTPError: HTTP Error 401: Unauthorized"}, datetime.now(timezone.utc))
assert [r["gpu_model"] for r in kept] == ["V100"], [r["gpu_model"] for r in kept]
assert info["Clore.ai"]["dropped_future_dated"] == 2 and info["Clore.ai"]["kept_rows"] == 1
fixed_now = datetime(2026, 12, 14, 12, 0, 0, tzinfo=timezone.utc)
edge = [mk("Clore.ai", "L4", "Marketplace on-demand", None, "2026-12-14T12:00:00Z"), mk("Clore.ai", "T4", "Marketplace on-demand", None, "2026-12-14T12:00:01Z")]
kept, info = w.keep_for_failed(edge, {"Clore.ai": "HTTPError: HTTP Error 401: Unauthorized"}, fixed_now)
assert [r["gpu_model"] for r in kept] == ["L4"] and info["Clore.ai"]["dropped_future_dated"] == 1, "now == kept (age 0), 1s in the future == dropped"
# end to end: a future-dated row in the last good file is not carried into the published partial file, and the ALERT line says so
o = fresh_out(); run(o, at=-4)  # prior good run stamped 4h in the future
rc, err, doc = run(o, fail={"Clore.ai"})
assert rc == 0 and by_vendor(doc, "Clore.ai") == [] and doc["meta"]["kept_stale_vendors"]["Clore.ai"]["dropped_future_dated"] >= 1 and "future-dated" in err
print("ok: per-vendor wider-gpu isolation (none / one / all failing, ceiling, original stamps, clore_get)")
