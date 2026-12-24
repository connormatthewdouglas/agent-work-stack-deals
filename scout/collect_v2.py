"""Lantern Scout collectors v2 (v3.0: Oblivus public availability page; Vast H100 + Oblivus two reads; v2.9: region rows expire 1h, confirmed = both reads in stock, confirmation field; v2.7: claim checked_at/source/availability_expires_at; RunPod per-DC retry+log). Public no-auth endpoints. Unknown -> null."""
import json, csv, os, re, sys, time, statistics, urllib.request, urllib.parse
from collections import defaultdict
from datetime import datetime, timezone, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import cancel_terms
from core.gpu import family_of as _core_family_of
UA = "LanternWorks-Scout/0.2 (+https://thelanternworks.com)"
def NOW(): return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
FIELDS = ["vendor","gpu_model","vram_gb","tier","region","in_stock","offer_count","unrented_servers","stock_level","price_usd_hr","price_basis","source_url","collected_at","price_refresh","availability_refresh","vram_note","availability_note","source","observation","checked_at","availability_expires_at","stock_level_scope","confirmation","confirmed","second_read_stock_level","second_read_at","available_gpus","second_read_offer_count","second_read_available_gpus","second_read_in_stock","second_read_gap_s","generation_id","feed_status","derived_from_regions","overall_recomputed_at","cancellation"]
def get(url, data=None):  # GET unless data is given
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r: return json.load(r)

QUERIED = {}
VAST = {"H100 SXM": "H100 SXM", "H100 PCIe": "H100 PCIE", "A100 SXM": "A100 SXM4", "A100 PCIe": "A100 PCIE", "RTX 4090": "RTX 4090"}
def vast():
    rows = []
    for model, name in VAST.items():
        q = {"gpu_name": {"eq": name}, "rentable": {"eq": True}, "rented": {"eq": False}, "verified": {"eq": True}, "type": "on-demand", "limit": 1000}
        url = "https://console.vast.ai/api/v0/bundles/?q=" + urllib.parse.quote(json.dumps(q, separators=(",", ":")))
        offers = get(url).get("offers", []); FIRST_READ["Vast.ai|" + model] = time.time(); ts = NOW()
        by = defaultdict(list)
        for o in offers:
            if not o.get("num_gpus") or not o.get("gpu_ram"): continue
            vram = round(o["gpu_ram"] / 1024)  # MB -> GB
            reg = (o.get("geolocation") or "").split(",")[-1].strip() or None
            p = o["dph_total"] / o["num_gpus"]
            by[(vram, "all")].append(p)  # country-less offers still count here
            if reg is not None: by[(vram, reg)].append(p)  # no per-region row for null region
        for (vram, reg), ps in sorted(by.items(), key=lambda kv: (kv[0][0], kv[0][1] != "all", str(kv[0][1]))):
            rows.append(dict(vendor="Vast.ai", gpu_model=model, vram_gb=vram, tier="Marketplace on-demand (verified)", region=reg,
                in_stock=True, offer_count=len(ps), stock_level=None, price_usd_hr=round(statistics.median(ps), 4),
                price_basis="median per-GPU dph_total, same snapshot as offer_count", source_url=url, collected_at=ts, price_refresh="4h", availability_refresh="4h", vram_note=None, availability_note=None))
        QUERIED["Vast.ai|" + model] = {"source_url": url, "queried_at": ts}
        if not offers:  # model queried, zero rentable offers -> real 0, region all
            rows.append(dict(vendor="Vast.ai", gpu_model=model, vram_gb=None, tier="Marketplace on-demand (verified)", region="all", in_stock=False,
                offer_count=0, stock_level=None, price_usd_hr=None, price_basis=None, source_url=url, collected_at=ts, price_refresh="4h", availability_refresh="4h", vram_note="0 verified rentable offers in this snapshot; VRAM not readable from API and no feed row to verify it, so left null", availability_note=None))
        time.sleep(2)
    return rows

RP = {
    "NVIDIA H100 80GB HBM3": ("H100 SXM", 80),
    "NVIDIA H100 PCIe": ("H100 PCIe", 80),
    "NVIDIA H100 NVL": ("H100 NVL", 94),
    "NVIDIA A100-SXM4-80GB": ("A100 SXM", 80),
    "NVIDIA A100 80GB PCIe": ("A100 PCIe", 80),
    "NVIDIA GeForce RTX 4090": ("RTX 4090", 24),
    "NVIDIA GeForce RTX 5090": ("RTX 5090", 32),
    "NVIDIA GeForce RTX 3090": ("RTX 3090", 24),
    "NVIDIA L40S": ("L40S", 48),
    "NVIDIA L40": ("L40", 48),
    "NVIDIA L4": ("L4", 24),
    "NVIDIA H200": ("H200", 141),
    "NVIDIA B200": ("B200", 180),
    "NVIDIA B300 SXM6 AC": ("B300", 288),
    "NVIDIA A40": ("A40", 48),
    "AMD Instinct MI300X OAM": ("MI300X", 192),
    "NVIDIA RTX 6000 Ada Generation": ("RTX 6000 Ada", 48),
    "NVIDIA RTX A6000": ("RTX A6000", 48),
    "NVIDIA RTX A5000": ("RTX A5000", 24),
    "NVIDIA RTX A4000": ("RTX A4000", 16),
    "NVIDIA RTX PRO 6000 Blackwell Server Edition": ("RTX PRO 6000 Server", 96),
    "NVIDIA RTX PRO 6000 Blackwell Workstation Edition": ("RTX PRO 6000 Workstation", 96),
    "NVIDIA RTX PRO 6000 Blackwell Max-Q Workstation Edition": ("RTX PRO 6000 Max-Q", 96),
    "Tesla V100-SXM2-16GB": ("V100 SXM2", 16),
}  # SDPE-65: all RunPod GPUs in data/gpu_pricing/runpod.json supported by core.gpu.family_of()
IN = {"High": True, "Medium": True, "Low": True}  # null/absent -> None (unknown)
# v3.5 (Gauge 5): RunPod stockStatus values that mean "out of stock". RunPod's public API (introspection disabled) has only ever
# returned High/Medium/Low or null: 4857 null vs High 9/Medium 9/Low 725 in out/, and a live dataCenters read 17:5x ET returned
# null with available=false for every unavailable GPU. No named out-of-stock level exists, so this set is empty and no RunPod
# region is confirmed out from a level (unknown instead). Add a value here only once the API is seen returning it.
RUNPOD_OUT_LEVELS = frozenset()
def _runpod_in_stock(status):
    """Map RunPod stockStatus -> True/False/None. null or unknown strings ALWAYS map to None (unknown), never False."""
    if status in IN: return True
    if isinstance(status, str) and status in RUNPOD_OUT_LEVELS: return False
    return None
RPURL = "https://api.runpod.io/graphql"
RP_TRIES, RP_BACKOFF, RP_LOG = 3, 2.0, []
def RP_SLEEP(sec): time.sleep(sec)
def runpod():
    rows, observed = [], set()
    for cloud, secure in (("Secure", "true"), ("Community", "false")):  # separate query per cloud type
        q = "{ gpuTypes { id lowestPrice(input:{gpuCount:1, secureCloud:%s}){ stockStatus uninterruptablePrice } } }" % secure
        d = get(RPURL, json.dumps({"query": q}).encode())["data"]; ts = NOW()
        for g in d["gpuTypes"]:
            if g["id"] not in RP: continue
            lp = g["lowestPrice"] or {}; s = lp.get("stockStatus"); observed.add(s)
            price = lp.get("uninterruptablePrice")
            rows.append(dict(vendor="RunPod", gpu_model=RP[g["id"]][0], vram_gb=RP[g["id"]][1], tier=f"On-demand ({cloud} Cloud)", region="all",
                in_stock=_runpod_in_stock(s), offer_count=None, stock_level=s, price_usd_hr=price,
                price_basis="lowestPrice.uninterruptablePrice, 1 GPU" if price is not None else None,
                source_url=f"{RPURL} gpuTypes.lowestPrice(secureCloud:{secure})", collected_at=ts, price_refresh="4h", availability_refresh="4h", vram_note=None,
                availability_note=("unknown: RunPod's public API returned no stock status or price for this cloud type at check time" if s is None else None)))
        time.sleep(2)
    # v2.6: per data center AND cloud type. lowestPrice(input:{dataCenterId, secureCloud}) returns stock for that DC+cloud, so
    # region rows carry a real cloud tier and join to the matching Secure/Community feed row via available_regions.
    d = get(RPURL, json.dumps({"query": "{ dataCenters { id location gpuAvailability { gpuTypeId stockStatus } } }"}).encode())["data"]; ts = NOW()
    dcs = [dc for dc in d["dataCenters"] if dc.get("id")]
    typed = set(); pending = []; RP_GAPS.clear()
    def emit(dc, cloud, secure, gl, ts2, second, second_at, gap):
        for g in gl:
            if g["id"] not in RP: continue
            lp = g.get("lowestPrice") or {}; s = lp.get("stockStatus")
            if s is None: continue  # no signal for this GPU in this DC+cloud: emit nothing (never invent)
            observed.add(s); typed.add((dc["id"], g["id"])); price = lp.get("uninterruptablePrice")
            rows.append(dict(vendor="RunPod", gpu_model=RP[g["id"]][0], vram_gb=RP[g["id"]][1], tier=f"On-demand ({cloud} Cloud)",
                region=f'{dc["id"]} ({dc.get("location")})', in_stock=_runpod_in_stock(s), offer_count=None, stock_level=s, price_usd_hr=price,
                price_basis="lowestPrice.uninterruptablePrice, 1 GPU, this data center" if price is not None else None,
                source_url=f"{RPURL} gpuTypes.lowestPrice(secureCloud:{secure}, dataCenterId:{dc['id']})", collected_at=ts2,
                price_refresh="4h", availability_refresh="4h", vram_note=None, availability_note=None,
                second_read_stock_level=None if second is None else second.get(g["id"]), second_read_at=second_at, second_read_gap_s=gap,
                confirmation="single_read" if second is None else "two_reads",
                confirmed=None if second is None else (_runpod_in_stock(s) is True and _runpod_in_stock(second.get(g["id"])) is True)))  # v2.9: both reads in stock
    for cloud, secure in (("Secure", "true"), ("Community", "false")):
        for dc in dcs:  # one query per DC+cloud (a single aliased batch query returned HTTP 500)
            q = '{ gpuTypes { id lowestPrice(input:{gpuCount:1, secureCloud:%s, dataCenterId:%s}){ stockStatus uninterruptablePrice } } }' % (secure, json.dumps(dc["id"]))
            listed = {x["gpuTypeId"] for x in dc.get("gpuAvailability") or [] if x["gpuTypeId"] in RP}
            gl, attempts, errors = None, 0, []
            for attempt in range(RP_TRIES):  # v2.7: retry on HTTP/network error, or null for a GPU the DC lists (RunPod flickers)
                attempts = attempt + 1
                try:
                    gl = get(RPURL, json.dumps({"query": q}).encode())["data"]["gpuTypes"] or []
                except Exception as e:
                    errors.append(type(e).__name__ + ": " + str(e)[:120]); gl = None
                ts2 = NOW()
                null = None if gl is None else sorted(g["id"] for g in gl if g["id"] in listed and not (g.get("lowestPrice") or {}).get("stockStatus"))
                if gl is not None and not null: break
                if attempt + 1 < RP_TRIES: RP_SLEEP(RP_BACKOFF * 2 ** attempt)
            time.sleep(0.5)
            if errors or gl is None or null or not gl or attempts > 1:
                RP_LOG.append({"data_center": dc["id"], "cloud": cloud, "attempts": attempts, "errors": errors or None,
                               "result": "error" if gl is None else "empty" if not gl else "null_for_listed_gpu" if null else "recovered_after_retry",
                               "null_gpus": null, "final_at": ts2})
            if gl is None: continue
            # v3.1: second reads are deferred until all first reads are done, then each is taken >= RP_SECOND_GAP after its own first read
            if any(g["id"] in RP and (g.get("lowestPrice") or {}).get("stockStatus") for g in gl):
                pending.append(dict(dc=dc, cloud=cloud, secure=secure, q=q, gl=gl, ts2=ts2, t1=RP_CLOCK()))
            else:
                emit(dc, cloud, secure, gl, ts2, None, None, None)
        time.sleep(2)
    for p in pending:
        w = RP_SECOND_GAP - (RP_CLOCK() - p["t1"])
        if w > 0: RP_SLEEP(w)
        try:
            gl2 = get(RPURL, json.dumps({"query": p["q"]}).encode())["data"]["gpuTypes"] or []
            second = {g["id"]: (g.get("lowestPrice") or {}).get("stockStatus") for g in gl2}
        except Exception as e:
            RP_LOG.append({"data_center": p["dc"]["id"], "cloud": p["cloud"], "attempts": 1, "errors": [type(e).__name__ + ": " + str(e)[:120]],
                           "result": "second_read_error", "null_gpus": None, "final_at": NOW()}); second = None
        gap = round(RP_CLOCK() - p["t1"], 1); RP_GAPS.append(gap)
        emit(p["dc"], p["cloud"], p["secure"], p["gl"], p["ts2"], second, NOW(), gap); time.sleep(0.5)
    # Fallback: GPU listed in a DC's gpuAvailability but no cloud-typed signal -> keep untyped row (never joined to feed rows).
    for dc in dcs:
        for a in dc.get("gpuAvailability") or []:
            if a["gpuTypeId"] not in RP or (dc["id"], a["gpuTypeId"]) in typed: continue
            s = a.get("stockStatus"); observed.add(s)
            rows.append(dict(vendor="RunPod", gpu_model=RP[a["gpuTypeId"]][0], vram_gb=RP[a["gpuTypeId"]][1], tier="Data center (cloud type not stated by API)",
                region=f'{dc["id"]} ({dc.get("location")})', in_stock=_runpod_in_stock(s), offer_count=None, stock_level=s, price_usd_hr=None, price_basis=None,
                source_url=f"{RPURL} dataCenters.gpuAvailability", collected_at=ts, price_refresh="4h", availability_refresh="4h", vram_note=None,
                availability_note=("unknown: RunPod's public API returned no stock status for this GPU in this data center at check time" if s is None else None)))
    return rows, sorted(observed, key=str)

VBASE = "https://api.datacrunch.io/v1"
def _verda_env(path="secrets/verda.env"):
    env = {}
    for line in open(path):
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.strip().split("=", 1); env[k] = v.strip().strip('"').strip("'")
    return env
_VERDA = {}
def verda():
    e = _verda_env()
    tok = get(VBASE + "/oauth2/token", json.dumps({"grant_type": "client_credentials", "client_id": e["VERDA_CLIENT_ID"],
              "client_secret": e["VERDA_CLIENT_SECRET"]}).encode())["access_token"]
    def aget(path):
        req = urllib.request.Request(VBASE + path, headers={"User-Agent": UA, "Authorization": "Bearer " + tok})
        with urllib.request.urlopen(req, timeout=40) as r: return json.load(r)
    types = aget("/instance-types"); ts_t = NOW()
    want = {}
    for t in types:
        n = (t.get("gpu") or {}).get("number_of_gpus") or 0; desc = (t.get("gpu") or {}).get("description") or ""
        model = "H100 SXM" if "H100 SXM" in desc else "A100 SXM" if "A100 SXM" in desc else "RTX 4090" if "4090" in desc else None
        if not model or n != 1: continue  # 1-GPU types: matches feed rows "(1x GPU)"
        want[t["instance_type"]] = (model, round(t["gpu_memory"]["size_in_gigabytes"] / n), t.get("price_per_hour"), t.get("spot_price"))
    rows = []
    _VERDA.clear(); _VERDA.update(aget=aget, its={})  # v3.0: kept for the second read pass (same token, read-only GET)
    for tier, spot, pkey in (("On-demand instance (1x GPU)", "false", 2), ("Spot instance (1x GPU)", "true", 3)):
        av = aget(f"/instance-availability?is_spot={spot}"); FIRST_READ["Verda|" + spot] = time.time(); ts = NOW()
        loc_has = {a["location_code"]: set(a.get("availabilities") or []) for a in av}
        groups = defaultdict(list)
        for it, w in want.items(): groups[(w[0], w[1])].append(it)
        for (model, vram), its in sorted(groups.items()):
            prices = [float(want[i][pkey]) for i in its if want[i][pkey]]
            price = min(prices) if prices else None
            in_locs = sorted(l for l, has in loc_has.items() if has & set(its))
            _VERDA["its"][(model, vram)] = list(its)
            base = dict(vendor="Verda", source="authenticated vendor API (not publicly reproducible)",
                        gpu_model=model, vram_gb=vram, tier=tier, offer_count=None, stock_level=None,
                        price_usd_hr=price, price_basis=("instance-types %s (1 GPU)" % ("spot_price" if spot == "true" else "price_per_hour")) if price else None,
                        source_url=f"{VBASE}/instance-availability?is_spot={spot} + /instance-types", collected_at=ts,
                        price_refresh="4h" if spot == "true" else "daily", availability_refresh="4h", vram_note=None,
                        availability_note="offer_count not exposed by Verda API; in_stock=false means no listed location reports this type available")
            obs = None if in_locs else "authenticated observation: sold out - no Verda location listed this type as available at check time"
            rows.append({**base, "region": "all", "in_stock": bool(in_locs), "observation": obs, "derived_from_regions": True})
            for loc in sorted(loc_has):
                rows.append({**base, "region": loc, "in_stock": loc in in_locs,
                             "observation": None if loc in in_locs else "authenticated observation: not listed as available in this location"})
    return rows

CLORE = "https://api.clore.ai/v1/marketplace"  # public, no auth
CLORE_TRIES = 3; CLORE_RETRY_DELAYS = (2, 5)
def clore_get(sleep=None):
    """Bounded retry (3 tries, 2s/5s waits) for the Clore GET: an intermittent 401 on the first read used to be fatal. After the last try the
    last error is raised; the callers route it to meta.nonfatal_errors (holds only Clore, no fresh Clore timestamps)."""
    sleep = sleep or time.sleep
    for i in range(CLORE_TRIES):
        try: return get(CLORE)
        except Exception:
            if i == CLORE_TRIES - 1: raise
            sleep(CLORE_RETRY_DELAYS[min(i, len(CLORE_RETRY_DELAYS) - 1)])
CLORE_GPU = {"NVIDIA A100SXM440GB": ("A100 SXM", 40), "NVIDIA GeForce RTX 4090": ("RTX 4090", 24), "NVIDIA H100 NVL": ("H100 NVL", 94)}
CLORE_NOTE = "unrented servers (one server may hold several GPUs), any currency"
def clore():
    """Clore.ai public marketplace. v2.5: emits unrented_servers (NOT offer_count: the feed's Clore offer_count counts USD-listed offers). Exact GPU names only (4090 D / Laptop excluded);
    VRAM must equal the model's VRAM (e.g. hosts reporting 23 or 48 GB for a 4090 are skipped, not coerced)."""
    servers = clore_get()["servers"]; FIRST_READ["Clore.ai"] = time.time(); ts = NOW()
    by = _clore_count(servers); seen = by.pop("_seen")
    rows = []
    for (model, vram) in sorted(set(CLORE_GPU.values())):
        regs = sorted(r for (k, r) in by if k == (model, vram) and r != "all")
        n = by.get(((model, vram), "all"), 0)
        base = dict(vendor="Clore.ai", gpu_model=model, vram_gb=vram, tier="Marketplace on-demand", stock_level=None, price_usd_hr=None, price_basis=None,
                    source_url=CLORE + " (servers[].rented == false)", collected_at=ts, price_refresh="4h", availability_refresh="4h", vram_note=None,
                    availability_note=CLORE_NOTE, observation=None if n else ("0 unrented servers in this snapshot" + ("" if (model, vram) in seen else "; model not listed at all")))
        # v3.5c (Gauge QA 20261030T222314Z): overall never in_stock=True on its own; it becomes True only when a per-host region
        # (servers[].specs.net.cc, the host's own country code) is confirmed in stock on two reads (see second_reads/finalize_clore).
        rows.append({**base, "region": "all", "in_stock": None if n > 0 else False, "unrented_servers": n})
        for r in regs: rows.append({**base, "region": r, "in_stock": True, "unrented_servers": by[((model, vram), r)], "observation": None,
                                    "confirmation": "single_read", "confirmed": None})
    return rows
def _clore_count(servers):
    """Unrented servers per ((model, vram), region); region "all" = every unrented server, cc = host's specs.net.cc (never invented)."""
    by = defaultdict(int); seen = set()
    for v in servers:
        sp = v.get("specs") or {}; g = sp.get("gpu") or ""
        if "x " not in g: continue
        name = g.split("x ", 1)[1].strip()
        if name not in CLORE_GPU or sp.get("gpuram") != CLORE_GPU[name][1]: continue
        k = CLORE_GPU[name]; seen.add(k)
        if v.get("rented") is not False: continue
        by[(k, "all")] += 1
        cc = (sp.get("net") or {}).get("cc")
        if cc: by[(k, cc)] += 1
    by["_seen"] = seen
    return by
def finalize_clore(rows):
    """v3.5c: no Clore row says in_stock=True without a two-read confirmed region. Unconfirmed region rows -> in_stock null;
    overall row -> True only if >= 1 confirmed region, else null (False kept only for an observed zero)."""
    grp = lambda r: (r.get("gpu_model"), r.get("vram_gb"), r.get("tier"))
    conf = {grp(r) for r in rows if r.get("vendor") == "Clore.ai" and r.get("region") not in (None, "all") and r.get("in_stock") is True and r.get("confirmed") is True}
    for r in rows:
        if r.get("vendor") != "Clore.ai": continue
        if r.get("region") not in (None, "all"):
            if r.get("in_stock") is True and r.get("confirmed") is not True:
                r["in_stock"] = None; r["observation"] = "listed unrented on one read only; not confirmed on a second read"
        elif r.get("in_stock") is not False:
            r["in_stock"] = True if grp(r) in conf else None
            if r["in_stock"] is None and r.get("unrented_servers"): r["observation"] = "no host region confirmed in stock on two reads; in_stock unknown"
    return rows

LBASE = "https://cloud.lambda.ai/api/v1/instance-types"  # read-only GET; never launch/mutate
LAMBDA = {"gpu_1x_h100_sxm5": ("H100 SXM", 80, 1), "gpu_1x_h100_pcie": ("H100 PCIe", 80, 1), "gpu_1x_a100_sxm4": ("A100 SXM", 40, 1),
          "gpu_1x_a100": ("A100 PCIe", 40, 1), "gpu_8x_h100_sxm5": ("H100 SXM", 80, 8), "gpu_8x_a100_80gb_sxm4": ("A100 SXM", 80, 8)}
def lambda_(path="secrets/lambda.env"):
    import base64
    key = _verda_env(path)["LAMBDA_API_KEY"]
    req = urllib.request.Request(LBASE, headers={"User-Agent": UA, "Authorization": "Basic " + base64.b64encode((key + ":").encode()).decode()})
    with urllib.request.urlopen(req, timeout=40) as r: data = json.load(r)["data"]
    ts = NOW(); rows = []
    for it, (model, vram, n) in LAMBDA.items():
        v = data.get(it)
        if not v: continue  # type not listed -> no row (unknown)
        t = v["instance_type"]; desc = t.get("gpu_description") or ""
        assert f"{vram} GB" in desc, (it, desc)  # VRAM read from API, not assumed
        regs = sorted(r["name"] for r in v.get("regions_with_capacity_available") or [])
        base = dict(vendor="Lambda", source="authenticated vendor API (not publicly reproducible)", gpu_model=model, vram_gb=vram,
                    tier=f"On-demand instance ({n}x GPU)", offer_count=None, stock_level=None,
                    price_usd_hr=round(t["price_cents_per_hour"] / 100 / n, 4), price_basis="price_cents_per_hour / GPUs",
                    source_url=LBASE + " regions_with_capacity_available", collected_at=ts, price_refresh="daily", availability_refresh="4h", vram_note=None,
                    availability_note="offer_count not exposed by Lambda API; in_stock=false means no region listed capacity for this instance type")
        rows.append({**base, "region": "all", "in_stock": bool(regs),
                     "observation": None if regs else "authenticated observation: sold out - regions_with_capacity_available empty at check time", "derived_from_regions": True})  # v3.3
        for reg in regs: rows.append({**base, "region": reg, "in_stock": True, "observation": None})
    return rows

# ---- T73: CloudRift public instance-types API (no auth; POST is a read-only list query) ----
CR_URL = "https://api.cloudrift.ai/api/v1/instance-types/list"
CR_BODY = json.dumps({"version": "2025-02-10", "data": {"selector": {"ByServiceAndLocation": {"services": ["vm"]}}}}).encode()
CR_GPU = {
    ("A100 SXM4", 80): ("A100 SXM", 80),
    ("A100 SXM4 40GB", 40): ("A100 SXM", 40),
    ("H200", 141): ("H200", 141),
    ("L40S", 48): ("L40S", 48),
    ("RTX 5090", 32): ("RTX 5090", 32),
    ("RTX 4090", 24): ("RTX 4090", 24),
    ("RTX 4090", 23): ("RTX 4090", 24),
    ("RTX PRO 6000 WE", 96): ("RTX PRO 6000 Workstation", 96),
    ("RTX PRO 6000 Max-Q WE", 96): ("RTX PRO 6000 Max-Q", 96),
    ("V100 SXM2", 16): ("V100 SXM2", 16),
    ("V100 SXM3", 32): ("V100 SXM3", 32),
}  # SDPE-65: widened beyond A100 80GB to all Dedicated CloudRift GPUs supported by core.gpu.family_of()
CR_TIMEOUT = 20
CR_NOTE = "tier 'On-demand' is INFERRED by Scout (the CloudRift API has no tier label); the feed join attaches this claim only if cost_per_hour/100 equals the feed price and VRAM matches. available_gpus = CloudRift nodes with a free 1-GPU slot per data center (available_nodes_per_dc of the 1-GPU variant); nodes, not GPUs"
def _cr_get():
    req = urllib.request.Request(CR_URL, data=CR_BODY, headers={"User-Agent": UA, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=CR_TIMEOUT) as r: return json.load(r)
def _cr_count(doc):
    """{(gpu_model, vram): {"listed": bool, "dc": {dc: free nodes}, "total": int, "nodes": int|None, "prices": set}} from 1-GPU
    Dedicated non-MIG variants only. VRAM is read from the API (per-GPU bytes, rounded to GB; 23-GB reading of 24-GB 4090 accepted)."""
    out = {}
    for it in (doc.get("data") or {}).get("instance_types") or []:
        for v in it.get("variants") or []:
            if v.get("gpu_count") != 1 or not isinstance(v.get("vram"), int): continue
            if v.get("cpu_sharing_policy") != "Dedicated" or v.get("mig_profile") is not None: continue  # T73 (Gauge fix 2): Packed / MIG never counted
            gb = round(v["vram"] / 2**30)
            k = CR_GPU.get((it.get("brand_short"), gb))
            if not k: continue
            e_ = out.setdefault(k, {"listed": True, "dc": {}, "total": 0, "nodes": None, "prices": set()})
            for dc, n in (v.get("available_nodes_per_dc") or {}).items():
                if isinstance(n, int): e_["dc"][dc] = e_["dc"].get(dc, 0) + n
            e_["total"] += v.get("available_nodes") or 0
            nd = v.get("nodes")
            if isinstance(nd, int) and not isinstance(nd, bool):
                e_["nodes"] = (e_["nodes"] or 0) + nd
            cph = v.get("cost_per_hour")
            if isinstance(cph, (int, float)): e_["prices"].add(round(cph / 100, 4))  # API cents/h -> USD/h
    return out
def cloudrift():
    """Rows only for models CloudRift lists. Overall in_stock False only when available_nodes is 0 AND fleet has nodes > 0
    (confirmed by a second read >= 60s later via zero_capacity_two_reads); sum(nodes)==0 stays unknown (null). Never invents."""
    data = _cr_count(_cr_get()); FIRST_READ["CloudRift"] = time.time(); ts = NOW(); rows = []
    for (model, vram), d in sorted(data.items()):
        pr = sorted(d.get("prices") or [])
        base = dict(vendor="CloudRift", gpu_model=model, vram_gb=vram, tier="On-demand", offer_count=None, stock_level=None,
                    price_usd_hr=pr[0] if len(pr) == 1 else None, price_candidates=pr if len(pr) > 1 else None,
                    price_basis="cost_per_hour / 100, 1-GPU Dedicated variant" if len(pr) == 1 else None,
                    source_url=CR_URL + " (available_nodes_per_dc, 1-GPU variant)", collected_at=ts, price_refresh="daily",
                    availability_refresh="4h", vram_note=None, availability_note=CR_NOTE, source="public no-auth API", observation=None)
        tot = d.get("total", 0)
        nodes = d.get("nodes")
        if tot > 0:
            state, obs = True, None
        elif nodes is not None and nodes == 0:
            state, obs = None, "public API: nodes=0 for the 1-GPU variant (not currently provisioned in fleet)"
        else:
            state, obs = False, "public API: available_nodes 0 for the 1-GPU variant at check time"
        rows.append({**base, "region": "all", "in_stock": state, "available_gpus": None, "derived_from_regions": True, "observation": obs})
        for dc, n in sorted(d["dc"].items()):
            if n > 0: rows.append({**base, "region": dc, "in_stock": True, "available_gpus": None})
    import vendor_overrides as _vo; _ov = _vo.load_vendor_overrides()
    return [_vo.apply_vendor_overrides(r, _ov) for r in rows]  # CloudRift 2026-11-04: vendor_overrides.json (additive)

class _KeyedHTTPError(RuntimeError):
    """T73: HTTP error from a keyed API: keeps .code (for backoff) but never the request headers/key."""
    def __init__(self, vendor, code): super().__init__(f"{vendor} HTTP {code}"); self.code = code
# ---- T73: Hyperstack GET /v1/core/stocks (read-only, api_key header; key from env HYPERSTACK_API_KEY or HS_KEY_FILE, never logged) ----
HS_URL = "https://infrahub-api.nexgencloud.com/v1/core/stocks"
HS_DOCS = "https://docs.hyperstack.cloud/docs/api-reference/get-gpu-stock"  # source_url: public docs, never the key
HS_KEY_FILE = "/workspace/secrets/hyperstack_api_key.txt"
HS_TIMEOUT = 20
# Exact API model string -> (feed gpu, vram, feed tier). Anything not listed (incl. Reservation tiers) stays unknown.
HS_MODELS = {"H100-80G-SXM5": ("H100 SXM", 80, "On-demand"), "H100-80G-PCIe-NVLink": ("H100 NVLink", 80, "On-demand"),
             "H100-80G-PCIe": ("H100 PCIe", 80, "On-demand"), "A100-80G-SXM4": ("A100 SXM", 80, "On-demand"),
             "A100-80G-PCIe-NVLink": ("A100 NVLink", 80, "On-demand"), "A100-80G-PCIe": ("A100 PCIe", 80, "On-demand"),
             "H100-80G-PCIe-spot": ("H100 PCIe", 80, "Spot VM"), "A100-80G-PCIe-spot": ("A100 PCIe", 80, "Spot VM")}
HS_NOTE = "tier 'On-demand' for non-spot models is INFERRED by Scout (the stock API has no tier label; '-spot' models map to 'Spot VM'); the feed join attaches the claim only if the live pricebook price (GET /v1/pricebook, same exact model name) equals the feed price and VRAM matches. Hyperstack stock API 'available' per region (string, e.g. '10+' read as >= 10); model matched by exact API name incl. VRAM; Reservation prices have no stock signal and stay unknown"
def _hs_key():
    k = os.environ.get("HYPERSTACK_API_KEY")
    if not k:
        with open(HS_KEY_FILE) as f: k = f.read()
    k = k.strip()
    if not k: raise RuntimeError("Hyperstack key missing")
    return k
HS_PRICE_URL = "https://infrahub-api.nexgencloud.com/v1/pricebook"  # read-only GET, same key
def _hs_get(url=None):
    req = urllib.request.Request(url or HS_URL, headers={"User-Agent": UA, "accept": "application/json", "api_key": _hs_key()})
    try:
        with urllib.request.urlopen(req, timeout=HS_TIMEOUT) as r: return json.load(r)
    except urllib.error.HTTPError as ex: raise _KeyedHTTPError("Hyperstack", ex.code) from None  # message never carries headers/key
def _hs_count(doc):
    """{(gpu, vram, tier): {region: n}} for exact model names only. Unparseable 'available' -> region skipped (unknown)."""
    import re
    out = {}
    for st in (doc or {}).get("stocks") or []:
        if st.get("stock-type") != "GPU" or not st.get("region"): continue
        for m in st.get("models") or []:
            k = HS_MODELS.get(m.get("model"))
            a = m.get("available")
            if not k or not isinstance(a, str) or not re.fullmatch(r"\d+\+?", a.strip()): continue
            out.setdefault(k, {})[st["region"]] = int(a.strip().rstrip("+"))
    return out
def _hs_prices(book):
    """{exact model name: USD/h} from the pricebook; non-numeric values skipped (price stays null -> join gate fails -> unknown)."""
    out = {}
    for it in book if isinstance(book, list) else []:
        try: out[it["name"]] = round(float(it["value"]), 4)
        except (KeyError, TypeError, ValueError): pass
    return out
HS_PRICE_KEY = {v: k for k, v in HS_MODELS.items()}  # (gpu, vram, tier) -> exact API model name
def hyperstack():
    """Region rows for regions with available > 0; overall in_stock False only when every listed region reads 0 (confirmed by a
    second read >= 60s later). Models absent from the response emit no rows (unknown)."""
    data = _hs_count(_hs_get()); FIRST_READ["Hyperstack"] = time.time(); ts = NOW(); rows = []
    try: prices = _hs_prices(_hs_get(HS_PRICE_URL))
    except Exception: prices = {}  # no live price -> claims not attached at the join (never a guessed price)
    for (model, vram, tier), regs in sorted(data.items()):
        pr = prices.get(HS_PRICE_KEY[(model, vram, tier)])
        base = dict(vendor="Hyperstack", gpu_model=model, vram_gb=vram, tier=tier, offer_count=None, stock_level=None, price_usd_hr=pr,
                    price_basis="GET /v1/pricebook value for " + HS_PRICE_KEY[(model, vram, tier)] if pr is not None else None,
                    source_url=HS_DOCS, collected_at=ts, price_refresh="daily", availability_refresh="4h", vram_note=None, availability_note=HS_NOTE,
                    source="Hyperstack API (read-only key)", observation=None)
        tot = sum(regs.values())
        rows.append({**base, "region": "all", "in_stock": tot > 0, "available_gpus": None, "derived_from_regions": True,
                     "observation": None if tot else "Hyperstack stock API: available 0 in every listed region at check time"})
        for rg, n in sorted(regs.items()):
            if n > 0: rows.append({**base, "region": rg, "in_stock": True, "available_gpus": None})
    return rows

def hyperstack_reserved_cancel_terms(source, *, source_url=cancel_terms.HYPERSTACK_TERMS_URL,
                                     collected_at, fetch_ok, reason=None):
    """Cancellation terms for Hyperstack Reservation (starting from) rows.

    Reads the public general terms page (no API key). confirmed_absent is
    allowed only after that page is read successfully; a contracts-docs-only
    read is unreadable, not confirmed_absent. A failed fetch is unreadable
    and never stamps terms_read_at or price timestamps. Stock API results
    are left untouched.
    """
    return cancel_terms.probe_from_page(
        "Hyperstack", source, source_url=source_url, terms_read_at=collected_at,
        fetch_ok=fetch_ok, reason=reason,
    )

def attach_hyperstack_reserved_cancel_terms(rows, cancellation):
    """Attach a terms probe to Reservation-tier rows only (stock rows stay as-is)."""
    return cancel_terms.attach_to_reserved_records(rows, cancellation, vendor="Hyperstack")

# ---- T73: Novita GPU products list (read-only GET, Bearer key from env NOVITA_API_KEY or NV_KEY_FILE, never logged; no deploys) ----
NV_URL = "https://api.novita.ai/gpu-instance/openapi/v1/products?gpuNum=1&billingMethod=onDemand"
NV_DOCS = "https://docs.novita.ai/api-reference/gpu-instance-list-products"
NV_KEY_FILE = "/workspace/secrets/novita_api_key.txt"
NV_TIMEOUT = 20
NV_MODELS = {"RTX 4090 24GB": ("RTX 4090", 24)}  # exact product name incl. VRAM; anything else ignored
NV_IN, NV_OUT = ("low", "normal", "high"), ("none",)
NV_NOTE = ("Novita products API (gpuNum=1, billingMethod=onDemand): in stock = availableDeploy true AND inventoryState low/normal/high; "
           "out of stock = availableDeploy false AND inventoryState none for every matching product; mixed/other -> unknown. "
           "Region rows only for a deployable product that lists exactly one cluster (multi-cluster lists don't say which cluster has stock)")
ONE_HOUR_VENDORS = ("Novita AI",)  # T73: overall rows expire after 1h, not 8h
def _nv_key():
    k = os.environ.get("NOVITA_API_KEY")
    if not k:
        with open(NV_KEY_FILE) as f: k = f.read()
    k = k.strip()
    if not k: raise RuntimeError("Novita key missing")
    return k
def _nv_get():
    req = urllib.request.Request(NV_URL, headers={"User-Agent": UA, "Content-Type": "application/json", "Authorization": "Bearer " + _nv_key()})
    try:
        with urllib.request.urlopen(req, timeout=NV_TIMEOUT) as r: return json.load(r)
    except urllib.error.HTTPError as ex: raise _KeyedHTTPError("Novita", ex.code) from None  # message never carries headers/key
def _nv_state(doc):
    """{(gpu, vram): {"in_stock": True/False/None, "regions": set of single-cluster deployable regions, "prices": set}}"""
    out = {}
    for p in (doc or {}).get("data") or []:
        k = NV_MODELS.get(p.get("name"))
        if not k or "onDemand" not in (p.get("billingMethods") or []): continue
        ad, inv = p.get("availableDeploy"), p.get("inventoryState")
        st = True if ad is True and inv in NV_IN else False if ad is False and inv in NV_OUT else None
        e_ = out.setdefault(k, {"states": [], "regions": set(), "prices": set()})
        e_["states"].append(st)
        regs = p.get("regions") or []
        if st is True and len(regs) == 1: e_["regions"].add(regs[0])
        try: e_["prices"].add(round(int(p.get("price")) / 100000, 4))  # API 1/100000 USD per hour
        except (TypeError, ValueError): pass
    for e_ in out.values():
        ss = e_.pop("states")
        e_["in_stock"] = True if True in ss else False if ss and all(x is False for x in ss) else None
    return out
def novita():
    data = _nv_state(_nv_get()); FIRST_READ["Novita AI"] = time.time(); ts = NOW(); rows = []
    for (model, vram), d in sorted(data.items()):
        if d["in_stock"] is None: continue  # unknown stays unknown
        pr = sorted(d["prices"])
        base = dict(vendor="Novita AI", gpu_model=model, vram_gb=vram, tier="On-demand", offer_count=None, stock_level=None,
                    price_usd_hr=pr[0] if len(pr) == 1 else None, price_basis="price / 100000 (onDemand, 1 GPU)" if len(pr) == 1 else None,
                    source_url=NV_DOCS, collected_at=ts, price_refresh="daily", availability_refresh="4h", vram_note=None, availability_note=NV_NOTE,
                    source="Novita API (read-only key)", observation=None, available_gpus=None)
        rows.append({**base, "region": "all", "in_stock": d["in_stock"],
                     "observation": None if d["in_stock"] else "Novita products API: every RTX 4090 24GB product availableDeploy false, inventoryState none"})
        for rg in sorted(d["regions"]): rows.append({**base, "region": rg, "in_stock": True})
    return rows

# ---- T73: Thunder Compute GET /v2/status + /v2/pricing (read-only, documented no-auth: no token is sent; no creates) ----
TC_BASE = "https://api.thundercompute.com:8443"
TC_DOCS = "https://www.thundercompute.com/docs/api-reference/utilities/get-gpu-availability"
TC_TIMEOUT = 20
TC_SPECS = {"h100_x1": ("H100 SXM", 80), "a100xl_x1": ("A100", 80)}  # 1-GPU spec keys (tnr CLI: a100xl = A100 80GB); no RTX 4090 offered
TC_OUT = ("unavailable", "sold_out", "out_of_stock")  # explicit only; any other status string -> unknown
TC_NOTE = ("Thunder /v2/status specs[<gpu>_x1]: 'available' -> in stock, unavailable/sold_out/out_of_stock -> out, anything else unknown; "
           "price from /v2/pricing[<gpu>_x1] (USD/h). The API has no region, so only an overall claim is made")
ONE_HOUR_VENDORS += ("Thunder Compute",)
def _tc_get(path):
    h = {"User-Agent": UA, "accept": "application/json"}  # T73 rev4: no Authorization header (endpoints are no-auth)
    try:
        with urllib.request.urlopen(urllib.request.Request(TC_BASE + path, headers=h), timeout=TC_TIMEOUT) as r: return json.load(r)
    except urllib.error.HTTPError as ex: raise _KeyedHTTPError("Thunder", ex.code) from None
def _tc_state(status, pricing):
    sp = (status or {}).get("specs") or {}; pm = (pricing or {}).get("pricing") or {}; out = {}
    for key, k in TC_SPECS.items():
        st = sp.get(key); pr = pm.get(key)
        ins = True if st == "available" else False if st in TC_OUT else None
        out[k] = {"in_stock": ins, "price": float(pr) if isinstance(pr, (int, float)) and not isinstance(pr, bool) else None}
    return out
def thunder():
    data = _tc_state(_tc_get("/v2/status"), _tc_get("/v2/pricing")); FIRST_READ["Thunder Compute"] = time.time(); ts = NOW(); rows = []
    for (model, vram), d in sorted(data.items()):
        if d["in_stock"] is None and d["price"] is None: continue  # nothing observed
        rows.append(dict(vendor="Thunder Compute", gpu_model=model, vram_gb=vram, tier="On-demand", region="all", in_stock=d["in_stock"], offer_count=None,
                         stock_level=None, available_gpus=None, price_usd_hr=d["price"], price_basis="/v2/pricing <gpu>_x1" if d["price"] is not None else None,
                         source_url=TC_DOCS, collected_at=ts, price_refresh="daily", availability_refresh="4h", vram_note=None, availability_note=TC_NOTE,
                         source="Thunder Compute API (read-only)", observation=None if d["in_stock"] is not False else "Thunder /v2/status: 1-GPU spec not available"))
    return rows

# ---- v3.0: Oblivus public availability page (per-location GPU counts) ----
OBL_URL = "https://oblivus.com/availability/"
OBL_GPU = {"H100 80GB SXM5": ("H100 SXM", 80), "H100 80GB NVLINK": ("H100 NVLink", 80), "H100 80GB PCIE": ("H100 PCIe", 80), "A100 80GB PCIE": ("A100 PCIe", 80)}

# ---- SDPE-65: Lium GET https://lium.io/pricing.json (public no-auth JSON; strict stale === false guard) ----
LIUM_URL = "https://lium.io/pricing.json"
LIUM_TIMEOUT = 20
LIUM_GPU = {
    "H100 80GB HBM3": ("H100 SXM", 80),
    "H100 PCIe": ("H100 PCIe", 80),
    "H100 NVL": ("H100 NVL", 94),
    "A100-SXM4-80GB": ("A100 SXM", 80),
    "A100 80GB PCIe": ("A100 PCIe", 80),
    "A100-SXM4-40GB": ("A100 SXM", 40),
    "H200": ("H200", 141),
    "H200 NVL": ("H200 NVL", 141),
    "B200": ("B200", 180),
    "B300 SXM6 AC": ("B300", 288),
    "B300": ("B300", 288),
    "L40S": ("L40S", 48),
    "L40": ("L40", 48),
    "RTX 4090": ("RTX 4090", 24),
    "RTX 5090": ("RTX 5090", 32),
    "RTX 3090": ("RTX 3090", 24),
    "RTX 6000 Ada Generation": ("RTX 6000 Ada", 48),
    "RTX 6000 Ada": ("RTX 6000 Ada", 48),
    "RTX A6000": ("RTX A6000", 48),
    "RTX A4000": ("RTX A4000", 16),
    "RTX PRO 6000 Blackwell Server Edition": ("RTX PRO 6000 Server", 96),
    "RTX PRO 6000 Blackwell Workstation Edition": ("RTX PRO 6000 Workstation", 96),
    "RTX PRO 6000 Blackwell Max-Q Workstation Edition": ("RTX PRO 6000 Max-Q", 96),
}
ONE_HOUR_VENDORS += ("Lium",)
def _lium_get():
    req = urllib.request.Request(LIUM_URL, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=LIUM_TIMEOUT) as r: return json.load(r)
def _lium_state(doc):
    """Parse Lium pricing.json -> {"stale": bool, "models": {(gpu_model, vram): {...}}}.
    Strict stale === False guard: if stale is True, missing, or non-bool False, all models return in_stock=None (unknown)."""
    if not isinstance(doc, dict): return {"stale": True, "models": {}}
    is_fresh = doc.get("stale") is False
    out = {}
    for m in doc.get("models") or []:
        if not isinstance(m, dict): continue
        k = LIUM_GPU.get(m.get("gpu_model"))
        if not k: continue
        model, vram = k
        if _core_family_of(model) is None: continue
        mv = m.get("vram_gb")
        if isinstance(mv, int) and not isinstance(mv, bool) and mv > 0 and mv != vram: continue
        avail = m.get("available_gpus")
        nodes = m.get("available_nodes")
        listed = m.get("listed_gpus")
        if not is_fresh:
            out[k] = {"in_stock": None, "available_gpus": None, "available_nodes": None, "listed_gpus": listed,
                      "min_price": None, "obs": "pricing.json: stale flag is not false -> unknown"}
            continue
        ok_a = isinstance(avail, int) and not isinstance(avail, bool) and avail >= 0
        ok_l = isinstance(listed, int) and not isinstance(listed, bool) and listed >= 0
        ok_n = isinstance(nodes, int) and not isinstance(nodes, bool) and nodes >= 0
        if ok_a and avail > 0:
            state = True
            obs = f"pricing.json: available_gpus={avail} across {nodes if ok_n else '?'} nodes"
        elif ok_a and avail == 0 and ok_l and listed > 0:
            state = False
            obs = f"pricing.json: available_gpus=0 (listed_gpus={listed})"
        else:
            state = None
            obs = "pricing.json: listed_gpus=0 (no active fleet listing)"
        mp = m.get("min_price_usd_per_gpu_hour")
        price = round(float(mp), 4) if state is not None and isinstance(mp, (int, float)) and not isinstance(mp, bool) and mp > 0 else None
        out[k] = {"in_stock": state, "available_gpus": avail if ok_a and state is not None else None,
                  "available_nodes": nodes if ok_n else None, "listed_gpus": listed if ok_l else None,
                  "min_price": price, "obs": obs}
    return {"stale": not is_fresh, "models": out}
def lium():
    """Lium model-level fleet availability from https://lium.io/pricing.json (stale === false strictly enforced)."""
    doc = _lium_get(); FIRST_READ["Lium"] = time.time(); ts = NOW()
    st = _lium_state(doc); rows = []
    for (model, vram), d in sorted(st["models"].items()):
        state = d["in_stock"]
        rows.append(dict(
            vendor="Lium", gpu_model=model, vram_gb=vram, tier="Marketplace", region="all",
            in_stock=state, offer_count=None, unrented_servers=None, stock_level=None,
            available_gpus=d["available_gpus"],
            price_usd_hr=d["min_price"] if state is not None else None,
            price_basis="pricing.json min_price_usd_per_gpu_hour" if (state is not None and d["min_price"] is not None) else None,
            source_url=LIUM_URL, collected_at=ts if state is not None else None,
            price_refresh="4h", availability_refresh="4h", vram_note=None,
            availability_note=("unknown: Lium pricing.json stale flag is not false" if st["stale"] else None),
            source="public no-auth API", observation=d["obs"],
        ))
    return rows

# ---- SDPE-65: Runcrate GET https://www.runcrate.ai/api/gpu-pricing (public no-auth JSON; two-read out_of_stock) ----
RUNCRATE_URL = "https://www.runcrate.ai/api/gpu-pricing"
RUNCRATE_TIMEOUT = 20
RUNCRATE_MAX_AGE_H = 2
RUNCRATE_NAMES = {"A4000": "RTX A4000", "A5000": "RTX A5000", "A6000": "RTX A6000"}
_RC_VRAM_RE = re.compile(r"\s+\d+\s*GB$")
RUNCRATE_GPU_TYPES = {
    "B300": ("B300", 288), "B200": ("B200", 180),
    "H200": ("H200", 141), "H200_nvl": ("H200 NVL", 141),
    "H100": ("H100", 80), "GH200": ("GH200", 96), "MI300X": ("MI300X", 192),
    "A100_80G": ("A100", 80), "A100": ("A100", 40),
    "L40S": ("L40S", 48), "L40": ("L40", 48),
    "RTX5090": ("RTX 5090", 32), "RTX4090": ("RTX 4090", 24),
    "RTX6000Ada": ("RTX 6000 Ada", 48), "RTXPro6000": ("RTX PRO 6000", 96),
    "A6000": ("RTX A6000", 48), "A5000": ("RTX A5000", 24),
    "A40": ("A40", 48), "RTX3090": ("RTX 3090", 24),
    "L4": ("L4", 24), "A4000": ("RTX A4000", 16),
    "A10": ("A10", 24), "V100_32G": ("V100", 32), "V100": ("V100", 16),
}
ONE_HOUR_VENDORS += ("Runcrate",)
ONE_HOUR_VENDORS += ("EverXCloud",)
def _rc_get():
    req = urllib.request.Request(RUNCRATE_URL, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=RUNCRATE_TIMEOUT) as r: return json.load(r)
def _rc_fetched_at(doc, now=None):
    now = now or datetime.now(timezone.utc)
    raw = doc.get("fetched_at") if isinstance(doc, dict) else None
    try:
        t = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if t.tzinfo is None: raise ValueError("no tz")
    except (TypeError, ValueError):
        raise ValueError("Runcrate fetched_at missing or unparseable")
    t = t.astimezone(timezone.utc)
    if t > now + timedelta(seconds=60):
        raise ValueError("Runcrate fetched_at is in the future")
    if (now - t).total_seconds() > RUNCRATE_MAX_AGE_H * 3600:
        raise ValueError(f"Runcrate fetched_at {raw} older than {RUNCRATE_MAX_AGE_H}h")
    return t.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
def _rc_state(doc, now=None):
    """Parse Runcrate api/gpu-pricing -> (fetched_at_utc, {(gpu_model, vram): {"in_stock": bool, "options": int, "regions": int, "min_price": float|None, "obs": str}})."""
    if not isinstance(doc, dict): raise ValueError("Runcrate payload is not a JSON object")
    fetched_at = _rc_fetched_at(doc, now=now)
    out = {}
    by_offer = defaultdict(lambda: {"count": 0, "regions": set(), "prices": []})
    for o in doc.get("offers") or []:
        if not isinstance(o, dict) or o.get("pricing") != "on_demand": continue
        g = o.get("gpu"); vram = o.get("vram_gb"); p = o.get("price_per_gpu_hour"); n = o.get("gpu_count")
        if not isinstance(g, str) or not g.strip(): continue
        if not (isinstance(vram, int) and not isinstance(vram, bool) and vram > 0): continue
        if not (isinstance(n, int) and not isinstance(n, bool) and n > 0): continue
        if not (isinstance(p, (int, float)) and not isinstance(p, bool) and p > 0): continue
        fam = _RC_VRAM_RE.sub("", g.strip()); fam = RUNCRATE_NAMES.get(fam, fam)
        if _core_family_of(fam) is None: continue
        slot = by_offer[(fam, vram)]
        slot["count"] += 1
        if isinstance(o.get("region"), str) and o["region"].strip(): slot["regions"].add(o["region"].strip())
        slot["prices"].append(round(float(p), 4))
    for k, slot in by_offer.items():
        nreg = len(slot["regions"])
        out[k] = {"in_stock": True, "options": slot["count"], "regions": nreg,
                  "min_price": min(slot["prices"]) if slot["prices"] else None,
                  "obs": f"api/gpu-pricing: available_options={slot['count']} across {nreg} regions"}
    for g in doc.get("gpus") or []:
        if not isinstance(g, dict): continue
        k = RUNCRATE_GPU_TYPES.get(g.get("gpu_type"))
        if not k or _core_family_of(k[0]) is None: continue
        ao = g.get("available_options")
        if not (isinstance(ao, int) and not isinstance(ao, bool) and ao >= 0): continue
        if ao == 0:
            if k not in out:
                last_at = g.get("last_in_stock_at")
                out[k] = {"in_stock": False, "options": 0, "regions": 0, "min_price": None,
                          "obs": f"api/gpu-pricing: available_options=0 (last_in_stock_at={last_at})"}
        elif k not in out:
            nreg = len(g.get("regions") or [])
            mp = g.get("min_price_hr")
            price = round(float(mp), 4) if isinstance(mp, (int, float)) and not isinstance(mp, bool) and mp > 0 else None
            out[k] = {"in_stock": True, "options": ao, "regions": nreg, "min_price": price,
                      "obs": f"api/gpu-pricing: available_options={ao} across {nreg} regions"}
    return fetched_at, out
def runcrate(now=None):
    """Runcrate live on-demand stock from https://www.runcrate.ai/api/gpu-pricing (uses feed's own fetched_at)."""
    doc = _rc_get(); FIRST_READ["Runcrate"] = time.time()
    fetched_at, data = _rc_state(doc, now=now); rows = []
    for (model, vram), d in sorted(data.items()):
        rows.append(dict(
            vendor="Runcrate", gpu_model=model, vram_gb=vram, tier="On-demand", region="all",
            in_stock=d["in_stock"], offer_count=d["options"], unrented_servers=None, stock_level=None,
            available_gpus=None, price_usd_hr=d["min_price"],
            price_basis="api/gpu-pricing min on-demand per-GPU price" if d["min_price"] is not None else None,
            source_url=RUNCRATE_URL, collected_at=fetched_at,
            price_refresh="4h", availability_refresh="4h", vram_note=None, availability_note=None,
            source="public no-auth API", observation=d["obs"],
        ))
    return rows


# ---- SDPE-67 Wave 2: Vast.ai per-GPU live stock for the GPUs beyond the original five (per-GPU eq queries; the bundles API
# returns at most 64 offers per response, so one combined query starves most GPUs). c.VAST / vast() are left byte-for-byte as they
# were (existing tests pin their positional responses); these rows are appended by the cycle entry points instead.
# Honesty rules:
# - a response whose offers are not a list, that is truncated, or that holds exactly VAST_PAGE_CAP offers while none of them is a
#   usable 1..n GPU offer -> unknown (never read as empty);
# - 0 usable rentable verified on-demand offers -> candidate out_of_stock ONLY if the same gpu_name is listed at all (an unfiltered
#   gpu_name eq read returns >= 1 offer). An unknown/misspelt name also returns 0 offers, so an unlisted name stays unknown;
# - second read >= 60s later per model: empty->stocked = in_stock, empty->empty listed = out_of_stock (zero_capacity_two_reads),
#   empty->error/inconclusive = unknown. A failed model never carries a fresh collected_at.
VAST_WAVE2 = {
    "H100 NVL": "H100 NVL", "H200": "H200", "H200 NVL": "H200 NVL", "B200": "B200", "B300": "B300",
    "L40S": "L40S", "L40": "L40", "L4": "L4", "RTX 5090": "RTX 5090", "RTX 3090": "RTX 3090",
    "RTX 6000 Ada": "RTX 6000Ada", "RTX PRO 6000 Server": "RTX PRO 6000 S", "RTX PRO 6000 Workstation": "RTX PRO 6000 WS",
    "RTX PRO 6000 Max-Q": "RTX PRO 6000 Max-Q", "RTX PRO 5000": "RTX PRO 5000", "RTX PRO 4500": "RTX PRO 4500",
    "RTX PRO 4000": "RTX PRO 4000", "A40": "A40", "A10": "A10", "T4": "Tesla T4", "V100": "Tesla V100",
    "RTX A4000": "RTX A4000", "RTX A5000": "RTX A5000", "RTX A6000": "RTX A6000", "Quadro RTX 6000": "Q RTX 6000",
    "GH200": "GH200", "MI300X": "MI300X",
}  # every model is supported by core.gpu.family_of(); the original five stay in VAST
VAST_PAGE_CAP = 64
VAST_W2_SRC = "VastWave2"  # second-read log source; distinct from "Vast.ai" so a failed Wave 2 re-read never drops the original Vast rows
VAST_W2_TIER = "Marketplace on-demand (verified)"
def _vast_w2_url(name, listed=False):
    q = {"gpu_name": {"eq": name}, "limit": 1000} if listed else \
        {"gpu_name": {"eq": name}, "rentable": {"eq": True}, "rented": {"eq": False}, "verified": {"eq": True}, "type": "on-demand", "limit": 1000}
    return "https://console.vast.ai/api/v0/bundles/?q=" + urllib.parse.quote(json.dumps(q, separators=(",", ":")))
def _vast_w2_read(name):
    """One per-GPU read -> {"state": True|False|None, "offers": [...usable offers...], "listed": bool|None, "url": str, "why": str|None}."""
    url = _vast_w2_url(name)
    doc = get(url)
    offers = doc.get("offers") if isinstance(doc, dict) else None
    if not isinstance(offers, list):
        return {"state": None, "offers": [], "listed": None, "url": url, "why": "response has no offers[] list"}
    if doc.get("truncated") is True:
        return {"state": None, "offers": [], "listed": None, "url": url, "why": "response truncated"}
    usable = [o for o in offers if isinstance(o, dict) and o.get("gpu_name") == name
              and isinstance(o.get("num_gpus"), int) and not isinstance(o.get("num_gpus"), bool) and o["num_gpus"] > 0
              and isinstance(o.get("gpu_ram"), (int, float)) and not isinstance(o.get("gpu_ram"), bool) and o["gpu_ram"] > 0
              and isinstance(o.get("dph_total"), (int, float)) and not isinstance(o.get("dph_total"), bool) and o["dph_total"] > 0]
    if usable:
        return {"state": True, "offers": usable, "listed": True, "url": url, "why": None}
    if len(offers) >= VAST_PAGE_CAP:
        return {"state": None, "offers": [], "listed": None, "url": url, "why": f"{len(offers)} offers at the {VAST_PAGE_CAP}-offer cap, none usable"}
    time.sleep(1)
    ldoc = get(_vast_w2_url(name, listed=True))
    lo = ldoc.get("offers") if isinstance(ldoc, dict) else None
    if not isinstance(lo, list):
        return {"state": None, "offers": [], "listed": None, "url": url, "why": "listing read has no offers[] list"}
    listed = any(isinstance(o, dict) and o.get("gpu_name") == name for o in lo)
    if not listed:
        return {"state": None, "offers": [], "listed": False, "url": url, "why": "0 rentable offers and gpu_name not listed on Vast (unknown, not out of stock)"}
    return {"state": False, "offers": [], "listed": True, "url": url, "why": None}
def vast_wave2_rows(reads, ts_by_model):
    """Pure: {model: read} -> rows (overall region 'all' + in-stock country rows), same shape as vast()."""
    rows = []
    for model, rd in reads.items():
        name = VAST_WAVE2[model]; url = rd["url"]; ts = ts_by_model.get(model)
        base = dict(vendor="Vast.ai", gpu_model=model, tier=VAST_W2_TIER, stock_level=None, source_url=url,
                    price_refresh="4h", availability_refresh="4h", availability_note=None, source="public no-auth API")
        if rd["state"] is True:
            by = defaultdict(list)
            for o in rd["offers"]:
                vram = round(o["gpu_ram"] / 1024)
                reg = (o.get("geolocation") or "").split(",")[-1].strip() or None
                p = o["dph_total"] / o["num_gpus"]
                by[(vram, "all")].append(p)
                if reg is not None: by[(vram, reg)].append(p)
            for (vram, reg), ps in sorted(by.items(), key=lambda kv: (kv[0][0], kv[0][1] != "all", str(kv[0][1]))):
                rows.append(dict(base, vram_gb=vram, region=reg, in_stock=True, offer_count=len(ps), price_usd_hr=round(statistics.median(ps), 4),
                                 price_basis="median per-GPU dph_total, same snapshot as offer_count", collected_at=ts, vram_note=None,
                                 observation=f"console.vast.ai/api/v0/bundles gpu_name={name}: {len(ps)} verified rentable on-demand offers"))
        elif rd["state"] is False:
            rows.append(dict(base, vram_gb=None, region="all", in_stock=False, offer_count=0, price_usd_hr=None, price_basis=None, collected_at=ts,
                             vram_note="0 verified rentable offers in this snapshot; VRAM not readable from API and no feed row to verify it, so left null",
                             observation=f"console.vast.ai/api/v0/bundles gpu_name={name}: 0 verified rentable on-demand offers (gpu_name is listed on Vast)"))
        else:
            rows.append(dict(base, vram_gb=None, region="all", in_stock=None, offer_count=None, price_usd_hr=None, price_basis=None, collected_at=None,
                             vram_note=None, observation=None, availability_note=f"unknown: {rd['why']}"))
    return rows
def vast_wave2(models=None, sleep=None):
    """Per-GPU Vast.ai reads for VAST_WAVE2. A failing model yields one unknown row (no timestamp); other models continue."""
    sleep = time.sleep if sleep is None else sleep
    reads, tss, errors = {}, {}, {}
    for i, (model, name) in enumerate((models or VAST_WAVE2).items()):
        if _core_family_of(model) is None: continue
        if i: sleep(2)
        try:
            reads[model] = _vast_w2_read(name); tss[model] = NOW()
        except Exception as ex:
            errors[model] = type(ex).__name__ + ": " + str(ex)[:120]
            reads[model] = {"state": None, "offers": [], "listed": None, "url": _vast_w2_url(name), "why": "read failed (" + type(ex).__name__ + ")"}
        FIRST_READ[VAST_W2_SRC + "|" + model] = time.time()
    return vast_wave2_rows(reads, tss), errors
def vast_wave2_second(rows, sleep=time.sleep, clock=time.time):
    """Second read (>= 60s after each model's own first read) for Wave 2 Vast rows. Returns log entries (source VastWave2)."""
    log = []
    models = []
    for r in rows:
        if r.get("vendor") == "Vast.ai" and r.get("gpu_model") in VAST_WAVE2 and r["gpu_model"] not in models: models.append(r["gpu_model"])
    for model in models:
        name = VAST_WAVE2[model]
        t0 = FIRST_READ.get(VAST_W2_SRC + "|" + model, clock())
        w = SECOND_READ_MIN_GAP - (clock() - t0)
        if w > 0: sleep(w)
        mine = [r for r in rows if r.get("vendor") == "Vast.ai" and r.get("gpu_model") == model]
        try:
            rd = _vast_w2_read(name); ts = NOW()
        except Exception as ex:
            log.append({"source": VAST_W2_SRC, "key": VAST_W2_SRC + "|" + model, "error": type(ex).__name__})
            for r in mine:
                if r.get("in_stock") is False:
                    r.update(in_stock=None, offer_count=None, price_usd_hr=None, collected_at=None, confirmed=False, zero_capacity_two_reads=False,
                             observation=None, availability_note=f"unknown: Vast.ai second read failed ({type(ex).__name__})")
            continue
        SECOND_READ_GAPS[VAST_W2_SRC + "|" + model] = round(clock() - t0, 1)
        have = defaultdict(int)
        for o in rd["offers"]:
            reg = (o.get("geolocation") or "").split(",")[-1].strip() or None
            if reg: have[(round(o["gpu_ram"] / 1024), reg)] += 1
        s2 = rd["state"]
        for r in mine:
            if r["region"] != "all":
                n2 = have.get((r["vram_gb"], r["region"]), 0) if s2 is True else 0
                r.update(confirmation="two_reads", confirmed=bool(r["in_stock"]) and s2 is True and n2 > 0, second_read_offer_count=n2, second_read_at=ts)
            elif r.get("in_stock") is False:
                if s2 is False:
                    r.update(confirmation="two_reads", second_read_offer_count=0, second_read_at=ts, second_read_in_stock=False,
                             confirmed=True, zero_capacity_two_reads=True)
                elif s2 is True:
                    # overall rows are re-derived from region rows (scout_io.rederive_overall): add the 2nd read's country rows per VRAM,
                    # confirmed by the model-level two-read (empty -> stocked); the vram-null placeholder is dropped.
                    byv = defaultdict(lambda: defaultdict(list))
                    for o in rd["offers"]:
                        reg = (o.get("geolocation") or "").split(",")[-1].strip() or None
                        if reg: byv[round(o["gpu_ram"] / 1024)][reg].append(o["dph_total"] / o["num_gpus"])
                    obs = f"Vast.ai {model}: 1st read empty, 2nd read stocked -> in_stock"
                    for vram, regs in sorted(byv.items()):
                        allp = [x for ps in regs.values() for x in ps]
                        rows.append(dict(r, vram_gb=vram, region="all", in_stock=True, offer_count=sum(len(ps) for ps in regs.values()),
                                         collected_at=r.get("collected_at") or ts, price_usd_hr=round(statistics.median(allp), 4),
                                         price_basis="median per-GPU dph_total, second read", vram_note=None,
                                         confirmation="two_reads", second_read_at=ts, second_read_in_stock=True, confirmed=False,
                                         zero_capacity_two_reads=False, observation=obs))
                        for reg, ps in sorted(regs.items()):
                            rows.append(dict(r, vram_gb=vram, region=reg, in_stock=True, offer_count=len(ps), collected_at=ts, vram_note=None,
                                             price_usd_hr=round(statistics.median(ps), 4), price_basis="median per-GPU dph_total, second read",
                                             confirmation="two_reads", confirmed=True, second_read_offer_count=len(ps), second_read_at=ts,
                                             observation=obs))
                    if byv:
                        r["_drop"] = True
                    else:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=True, in_stock=True,
                                 offer_count=len(rd["offers"]), confirmed=False, zero_capacity_two_reads=False, observation=obs)
                else:
                    r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=None, in_stock=None, offer_count=None,
                             collected_at=None, confirmed=False, zero_capacity_two_reads=False, observation=None,
                             availability_note=f"unknown: Vast.ai second read inconclusive ({rd['why']})")
            elif r.get("in_stock") is True:
                r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=s2)
    rows[:] = [r for r in rows if not r.get("_drop")]
    return log

# ---- SDPE-67 Wave 2: EverXCloud GET https://everxcloud.ai/pricing.json (public no-auth JSON) ----
# Live marketplace rows (tier == "marketplace", kind == "full_gpu", pricing_type == "on-demand") carry a countable offer_count and
# availability in_stock/out_of_stock. tier == "premium" rows (H100/A100/L40S ...) are on-request capacity with no offer_count and are
# always labelled in_stock by the vendor -> never a stock signal (unknown). gpu_share (MIG / shared slices) rows are not full GPUs.
EVERX_URL = "https://everxcloud.ai/pricing.json"
EVERX_TIMEOUT = 20
EVERX_MAX_AGE_H = 2
EVERX_NAMES = {"RTX PRO 6000 Blackwell": "RTX PRO 6000"}
EVERX_TIER = "On-demand (Marketplace)"
def _everx_get():
    req = urllib.request.Request(EVERX_URL, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=EVERX_TIMEOUT) as r: return json.load(r)
def _everx_updated_at(doc, now=None):
    now = now or datetime.now(timezone.utc)
    raw = doc.get("updated_at") if isinstance(doc, dict) else None
    try:
        t = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if t.tzinfo is None: raise ValueError("no tz")
    except (TypeError, ValueError):
        raise ValueError("EverXCloud updated_at missing or unparseable")
    t = t.astimezone(timezone.utc)
    if t > now + timedelta(seconds=60): raise ValueError("EverXCloud updated_at is in the future")
    if (now - t).total_seconds() > EVERX_MAX_AGE_H * 3600: raise ValueError(f"EverXCloud updated_at {raw} older than {EVERX_MAX_AGE_H}h")
    return t.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
def _everx_state(doc, now=None):
    """-> (updated_at, {(gpu_model, vram): {in_stock, offer_count, regions, min_price, obs}}). Raises ValueError on stale/bad feed."""
    if not isinstance(doc, dict) or not isinstance(doc.get("offers"), list): raise ValueError("EverXCloud payload has no offers[] list")
    if doc.get("currency") not in (None, "USD"): raise ValueError("EverXCloud currency is not USD")
    updated = _everx_updated_at(doc, now=now)
    groups = defaultdict(lambda: {"in": 0, "out": 0, "bad": 0, "count": 0, "regions_in": set(), "prices": [], "seen": set()})
    for o in doc["offers"]:
        if not isinstance(o, dict): continue
        if o.get("tier") != "marketplace" or o.get("kind") != "full_gpu" or o.get("pricing_type") != "on-demand": continue
        if o.get("rental_type") not in (None, "dedicated_gpu"): continue
        model, vram, oid = o.get("model"), o.get("vram_gb"), o.get("offer_id")
        if not isinstance(model, str) or not model.strip() or not isinstance(oid, str) or not oid.strip(): continue
        if not (isinstance(vram, int) and not isinstance(vram, bool) and vram > 0): continue
        fam = EVERX_NAMES.get(model.strip(), model.strip())
        if _core_family_of(fam) is None: continue
        g = groups[(fam, vram)]
        if oid in g["seen"]: continue
        g["seen"].add(oid)
        av, oc = o.get("availability"), o.get("offer_count")
        ok_oc = isinstance(oc, int) and not isinstance(oc, bool) and oc >= 0
        reg = o.get("region") if isinstance(o.get("region"), str) else None
        if av == "in_stock" and ok_oc and oc > 0:
            g["in"] += 1; g["count"] += oc
            if reg: g["regions_in"].add(reg)
            p = o.get("price_usd_per_gpu_hour")
            if isinstance(p, (int, float)) and not isinstance(p, bool) and p > 0: g["prices"].append(round(float(p), 4))
        elif av == "out_of_stock" and ok_oc and oc == 0:
            g["out"] += 1
        else:
            g["bad"] += 1  # availability/offer_count missing or contradictory -> never guessed
    out = {}
    for k, g in groups.items():
        if g["in"] > 0:
            st = True; obs = f"pricing.json marketplace full_gpu on-demand: offer_count={g['count']} in stock across {len(g['regions_in'])} region(s)"
        elif g["out"] > 0 and g["bad"] == 0:
            st = False; obs = f"pricing.json marketplace full_gpu on-demand: offer_count=0 in all {g['out']} listed region(s)"
        else:
            st = None; obs = "pricing.json: marketplace availability/offer_count missing or contradictory -> unknown"
        out[k] = {"in_stock": st, "offer_count": g["count"] if st is True else (0 if st is False else None),
                  "min_price": min(g["prices"]) if (st is True and g["prices"]) else None, "obs": obs}
    return updated, out
def everxcloud(now=None):
    doc = _everx_get(); FIRST_READ["EverXCloud"] = time.time()
    updated, data = _everx_state(doc, now=now); rows = []
    for (model, vram), d in sorted(data.items()):
        st = d["in_stock"]
        rows.append(dict(vendor="EverXCloud", gpu_model=model, vram_gb=vram, tier=EVERX_TIER, region="all", in_stock=st,
                         offer_count=d["offer_count"], unrented_servers=None, stock_level=None, available_gpus=None,
                         price_usd_hr=d["min_price"], price_basis="pricing.json lowest in-stock marketplace on-demand price" if d["min_price"] is not None else None,
                         source_url=EVERX_URL, collected_at=updated if st is not None else None, price_refresh="4h", availability_refresh="4h",
                         vram_note=None, availability_note=None if st is not None else d["obs"], source="public no-auth API", observation=d["obs"]))
    return rows

def parse_oblivus(page):
    """-> {(gpu_model, vram): {location: count}} from the 'GPU Availability' table; only cells that parse as ints."""
    import re, html as H
    i = page.find("GPU Availability"); seg = page[i:]
    tbl = seg[seg.find("<table"):seg.find("</table>")]
    trs = re.findall(r"<tr[^>]*>(.*?)</tr>", tbl, re.S)
    cells = [[H.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)] for tr in trs]
    if not cells or cells[0][0].upper() != "GPU": raise ValueError("Oblivus availability table not found")
    locs = [c.split(" (")[0].strip() for c in cells[0][1:]]  # 'MON1 (CANADA, MONTREAL)' -> 'MON1'
    labels = {c.split(" (")[0].strip(): c for c in cells[0][1:]}
    out = {}
    for row in cells[1:]:
        if row and row[0] in OBL_GPU and len(row) == len(locs) + 1:
            out[OBL_GPU[row[0]]] = {l: int(v) for l, v in zip(locs, row[1:]) if v.isdigit()}
    return out, labels
def _get_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; LanternWorks-Scout/0.2)"})
    with urllib.request.urlopen(req, timeout=40) as r: return r.read().decode("utf-8", "replace")
FIRST_READ = {}  # source -> time.time() of its first read (v3.0: 60s gap measured per source)
def oblivus():
    data, labels = parse_oblivus(_get_text(OBL_URL)); FIRST_READ["Oblivus"] = time.time(); ts = NOW(); rows = []
    for (model, vram), per in sorted(data.items()):
        base = dict(vendor="Oblivus", gpu_model=model, vram_gb=vram, tier="On-demand", offer_count=None, stock_level=None, price_usd_hr=None, price_basis=None,
                    source_url=OBL_URL + " (GPU Availability table)", collected_at=ts, price_refresh="daily", availability_refresh="4h", vram_note=None,
                    availability_note="available_gpus = GPUs available per location on Oblivus' public availability page", source="public vendor web page", observation=None)
        rows.append({**base, "region": "all", "in_stock": sum(per.values()) > 0, "available_gpus": sum(per.values()), "derived_from_regions": True})
        for loc, n in sorted(per.items()):
            rows.append({**base, "region": labels[loc],
                         "in_stock": n > 0, "available_gpus": n, "_loc": loc})
    return rows

# ---- v3.0: second read pass for sources counted toward the H100 target (Vast H100, Oblivus) ----
SECOND_READ_GAPS = {}
RP_SECOND_GAP = 60  # v3.1: RunPod per-DC second read >= 60s after its first
RP_GAPS = []
RP_CLOCK = time.time
SECOND_READ_MIN_GAP = 60  # seconds between first and second read
VAST_CONFIRM = tuple(VAST)  # v3.5 (Gauge 2): every Vast model gets the second read (was H100 SXM/PCIe only)
def _vast_regions(url):
    have = defaultdict(int); offers = get(url).get("offers", [])
    have["_total"] = len(offers)  # v3.5: raw offer count (zero-offer check), not a region key
    for o in offers:
        if not o.get("num_gpus") or not o.get("gpu_ram"): continue
        reg = (o.get("geolocation") or "").split(",")[-1].strip() or None
        if reg: have[(round(o["gpu_ram"] / 1024), reg)] += 1
    return have
def second_reads(rows, first_read_at=None, sleep=time.sleep, clock=time.time, first=None):
    """Re-read Vast H100 bundles, Verda availability and the Oblivus page; confirmed = in stock on both reads (matched by location).
    v3.0: waits until >= SECOND_READ_MIN_GAP after THAT source's own first read, and logs the measured gap. Never invents."""
    first = FIRST_READ if first is None else first
    log, GAPS = [], {}
    def wait_for(key):
        t0 = first.get(key, first_read_at if first_read_at is not None else clock())
        w = SECOND_READ_MIN_GAP - (clock() - t0)
        if w > 0: sleep(w)
        return t0
    def gap(key, t0): GAPS[key] = round(clock() - t0, 1)
    vast_urls = {}
    for r in rows:
        if r["vendor"] == "Vast.ai" and r["gpu_model"] in VAST_CONFIRM and (r["region"] != "all" or r.get("offer_count") == 0): vast_urls[r["source_url"]] = r["gpu_model"]  # v3.5: zero-offer models re-read too
    jobs = [("Vast.ai|" + m, "vast", u) for u, m in vast_urls.items()]
    if _VERDA.get("aget") and any(r["vendor"] == "Verda" for r in rows): jobs += [("Verda|" + sp, "verda", sp) for sp in ("false", "true")]
    if any(r["vendor"] == "Oblivus" for r in rows): jobs.append(("Oblivus", "oblivus", None))
    if any(r["vendor"] == "Clore.ai" and r["region"] != "all" for r in rows): jobs.append(("Clore.ai", "clore", None))  # v3.5c
    if any(r["vendor"] == "CloudRift" for r in rows): jobs.append(("CloudRift", "cloudrift", None))  # T73
    if any(r["vendor"] == "Hyperstack" for r in rows): jobs.append(("Hyperstack", "hyperstack", None))  # T73
    if any(r["vendor"] == "Novita AI" for r in rows): jobs.append(("Novita AI", "novita", None))  # T73
    if any(r["vendor"] == "Thunder Compute" for r in rows): jobs.append(("Thunder Compute", "thunder", None))  # T73
    if any(r["vendor"] == "Lium" for r in rows): jobs.append(("Lium", "lium", None))  # SDPE-65
    if any(r["vendor"] == "Runcrate" for r in rows): jobs.append(("Runcrate", "runcrate", None))  # SDPE-65
    if any(r["vendor"] == "EverXCloud" for r in rows): jobs.append(("EverXCloud", "everxcloud", None))  # SDPE-67
    jobs.sort(key=lambda j: first.get(j[0], 0))  # earliest first read first -> least waiting
    for key, kind, arg in jobs:
        t0 = wait_for(key)
        try:
            if kind == "vast":
                have = _vast_regions(arg); ts = NOW(); gap(key, t0)
                for r in rows:
                    if r["vendor"] == "Vast.ai" and r["source_url"] == arg and r["region"] != "all":
                        n2 = have.get((r["vram_gb"], r["region"]), 0)
                        r.update(confirmation="two_reads", confirmed=bool(r["in_stock"]) and n2 > 0, second_read_offer_count=n2, second_read_at=ts)
                    elif r["vendor"] == "Vast.ai" and r["source_url"] == arg and r.get("offer_count") == 0:  # v3.5: zero offers on both reads
                        n2 = have["_total"]; r.update(confirmation="two_reads", second_read_offer_count=n2, second_read_at=ts, zero_capacity_two_reads=n2 == 0)
            elif kind == "verda":
                av = _VERDA["aget"](f"/instance-availability?is_spot={arg}"); ts = NOW(); gap(key, t0)
                loc_has = {a["location_code"]: set(a.get("availabilities") or []) for a in av}
                for r in rows:
                    if r["vendor"] != "Verda" or r["region"] == "all" or ("Spot" in r["tier"]) != (arg == "true"): continue
                    its = set(_VERDA["its"].get((r["gpu_model"], r["vram_gb"]), []))
                    in2 = bool(loc_has.get(r["region"], set()) & its) if r["region"] in loc_has else None
                    r.update(confirmation="two_reads", confirmed=bool(r["in_stock"]) and in2 is True, second_read_in_stock=in2, second_read_at=ts)
            elif kind == "clore":
                by2 = _clore_count(clore_get()["servers"]); ts = NOW(); gap(key, t0)
                for r in rows:
                    if r["vendor"] == "Clore.ai" and r["region"] != "all":
                        n2 = by2.get(((r["gpu_model"], r["vram_gb"]), r["region"]), 0)
                        r.update(confirmation="two_reads", confirmed=bool(r["in_stock"]) and n2 > 0, second_read_unrented_servers=n2, second_read_at=ts)
            elif kind == "cloudrift":  # T73
                d2 = _cr_count(_cr_get()); ts = NOW(); gap(key, t0)
                for r in rows:
                    if r["vendor"] != "CloudRift": continue
                    g2 = d2.get((r["gpu_model"], r["vram_gb"]))
                    if r["region"] != "all":
                        n2 = None if g2 is None else g2["dc"].get(r["region"], 0)
                        r.update(confirmation="two_reads", confirmed=bool(r["in_stock"]) and bool(n2), second_read_in_stock=None if n2 is None else n2 > 0, second_read_at=ts)
                    else:
                        if r["in_stock"] is False and g2 is not None and g2.get("total", 0) > 0:
                            r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=True, in_stock=True,
                                     confirmed=False, zero_capacity_two_reads=False,
                                     observation="CloudRift: 1st read empty, 2nd read stocked -> in_stock")
                        elif r["in_stock"] is False:
                            both_empty = g2 is not None and g2.get("total", 0) == 0 and (g2.get("nodes") is None or g2["nodes"] > 0)
                            r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=False if both_empty else None,
                                     confirmed=both_empty, zero_capacity_two_reads=both_empty)
                            if not both_empty:
                                r.update(in_stock=None, observation="CloudRift: 2nd read inconclusive -> unknown")
                        else:
                            r.update(confirmation="two_reads", second_read_at=ts,
                                     second_read_in_stock=(None if g2 is None else g2.get("total", 0) > 0),
                                     zero_capacity_two_reads=False)
            elif kind == "hyperstack":  # T73
                d2 = _hs_count(_hs_get()); ts = NOW(); gap(key, t0)
                for r in rows:
                    if r["vendor"] != "Hyperstack": continue
                    g2 = d2.get((r["gpu_model"], r["vram_gb"], r["tier"]))
                    if r["region"] != "all":
                        n2 = None if g2 is None else g2.get(r["region"], 0)
                        r.update(confirmation="two_reads", confirmed=bool(r["in_stock"]) and bool(n2), second_read_in_stock=None if n2 is None else n2 > 0, second_read_at=ts)
                    else:
                        r.update(confirmation="two_reads", second_read_at=ts, zero_capacity_two_reads=(r["in_stock"] is False and g2 is not None and sum(g2.values()) == 0))
            elif kind == "thunder":  # T73: stock claim kept only if both reads agree; otherwise unknown
                d2 = _tc_state(_tc_get("/v2/status"), {}); ts = NOW(); gap(key, t0)
                for r in rows:
                    if r["vendor"] != "Thunder Compute": continue
                    s2 = (d2.get((r["gpu_model"], r["vram_gb"])) or {}).get("in_stock")
                    agree = r["in_stock"] is not None and s2 is r["in_stock"]
                    r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=s2, confirmed=agree, zero_capacity_two_reads=(r["in_stock"] is False and agree))
                    if r["in_stock"] is not None and not agree: r.update(in_stock=None, observation="Thunder reads disagreed -> unknown")
            elif kind == "novita":  # T73: overall claim kept only if both reads agree; otherwise unknown
                d2 = _nv_state(_nv_get()); ts = NOW(); gap(key, t0)
                for r in rows:
                    if r["vendor"] != "Novita AI": continue
                    g2 = d2.get((r["gpu_model"], r["vram_gb"])) or {"in_stock": None, "regions": set()}
                    if r["region"] != "all":
                        r.update(confirmation="two_reads", confirmed=bool(r["in_stock"]) and r["region"] in g2["regions"], second_read_in_stock=r["region"] in g2["regions"], second_read_at=ts)
                    else:
                        agree = g2["in_stock"] is r["in_stock"]
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=g2["in_stock"], confirmed=agree,
                                 zero_capacity_two_reads=(r["in_stock"] is False and agree))
                        if not agree: r.update(in_stock=None, observation="Novita reads disagreed -> unknown")
            elif kind == "lium":  # SDPE-65: two-read confirmation; stale != false -> unknown
                st2 = _lium_state(_lium_get()); ts = NOW(); gap(key, t0)
                for r in rows:
                    if r["vendor"] != "Lium": continue
                    d2 = st2["models"].get((r["gpu_model"], r["vram_gb"]))
                    s2 = None if (st2["stale"] or d2 is None) else d2.get("in_stock")
                    s1 = r["in_stock"]
                    if s1 is False and s2 is False:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=False,
                                 second_read_available_gpus=0, confirmed=True, zero_capacity_two_reads=True)
                    elif s1 is False and s2 is True:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=True,
                                 second_read_available_gpus=d2.get("available_gpus"), in_stock=True,
                                 available_gpus=d2.get("available_gpus"), confirmed=False, zero_capacity_two_reads=False,
                                 observation="Lium: 1st read empty, 2nd read stocked -> in_stock")
                    elif s1 is True and s2 is True:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=True,
                                 second_read_available_gpus=d2.get("available_gpus"), confirmed=True, zero_capacity_two_reads=False)
                    else:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=s2,
                                 in_stock=None, available_gpus=None, price_usd_hr=None, confirmed=False, zero_capacity_two_reads=False,
                                 observation="Lium: reads disagreed or stale -> unknown")
            elif kind == "runcrate":  # SDPE-65: two-read confirmation for Runcrate
                _, d2 = _rc_state(_rc_get()); ts = NOW(); gap(key, t0)
                for r in rows:
                    if r["vendor"] != "Runcrate": continue
                    g2 = d2.get((r["gpu_model"], r["vram_gb"]))
                    s2 = None if g2 is None else g2.get("in_stock")
                    s1 = r["in_stock"]
                    if s1 is False and s2 is False:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=False,
                                 second_read_offer_count=0, confirmed=True, zero_capacity_two_reads=True)
                    elif s1 is False and s2 is True:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=True,
                                 second_read_offer_count=g2.get("options"), in_stock=True, offer_count=g2.get("options"),
                                 confirmed=False, zero_capacity_two_reads=False,
                                 observation="Runcrate: 1st read empty, 2nd read stocked -> in_stock")
                    elif s1 is True and s2 is True:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=True,
                                 second_read_offer_count=g2.get("options"), confirmed=True, zero_capacity_two_reads=False)
                    else:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=s2,
                                 in_stock=None, offer_count=None, price_usd_hr=None, confirmed=False, zero_capacity_two_reads=False,
                                 observation="Runcrate: reads disagreed -> unknown")
            elif kind == "everxcloud":  # SDPE-67: two-read confirmation for EverXCloud marketplace rows
                _, d2 = _everx_state(_everx_get()); ts = NOW(); gap(key, t0)
                for r in rows:
                    if r["vendor"] != "EverXCloud": continue
                    g2 = d2.get((r["gpu_model"], r["vram_gb"]))
                    s2 = None if g2 is None else g2.get("in_stock")
                    s1 = r["in_stock"]
                    if s1 is False and s2 is False:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=False,
                                 second_read_offer_count=0, confirmed=True, zero_capacity_two_reads=True)
                    elif s1 is False and s2 is True:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=True,
                                 second_read_offer_count=g2.get("offer_count"), in_stock=True, offer_count=g2.get("offer_count"),
                                 confirmed=False, zero_capacity_two_reads=False,
                                 observation="EverXCloud: 1st read empty, 2nd read stocked -> in_stock")
                    elif s1 is True and s2 is True:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=True,
                                 second_read_offer_count=g2.get("offer_count"), confirmed=True, zero_capacity_two_reads=False)
                    elif s1 is None:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=s2)
                    else:
                        r.update(confirmation="two_reads", second_read_at=ts, second_read_in_stock=s2,
                                 in_stock=None, offer_count=None, price_usd_hr=None, collected_at=None, confirmed=False, zero_capacity_two_reads=False,
                                 observation="EverXCloud: reads disagreed or 2nd read inconclusive -> unknown")
            else:
                data, _ = parse_oblivus(_get_text(OBL_URL)); ts = NOW(); gap(key, t0)
                for r in rows:
                    if r["vendor"] == "Oblivus" and r["region"] != "all":
                        n2 = data.get((r["gpu_model"], r["vram_gb"]), {}).get(r["_loc"])
                        r.update(confirmation="two_reads", confirmed=bool(r["in_stock"]) and bool(n2), second_read_available_gpus=n2, second_read_at=ts)
        except Exception as ex:
            src_name = key.split("|")[0]
            log.append({"source": src_name, "key": key, "error": type(ex).__name__})
            if src_name in ("Lium", "Runcrate", "CloudRift", "EverXCloud"):
                for r in rows:
                    if r["vendor"] == src_name and r.get("in_stock") is False:
                        r.update(in_stock=None, offer_count=None, available_gpus=None, price_usd_hr=None,
                                 confirmed=False, zero_capacity_two_reads=False,
                                 observation=f"{src_name}: second read failed ({type(ex).__name__}) -> unknown")
        time.sleep(1)
    SECOND_READ_GAPS.clear(); SECOND_READ_GAPS.update(GAPS)
    finalize_clore(rows)  # v3.5c: runs even if the Clore second read failed (then nothing is confirmed -> null)
    for r in rows: r.pop("_loc", None)
    return log

CLAIM_TTL, REGION_TTL, SPOT_REGION_TTL = timedelta(hours=8), timedelta(hours=1), timedelta(minutes=15)
DERIVED_VENDORS = ("Lambda", "Verda", "Oblivus", "RunPod", "Vast.ai", "Clore.ai", "CloudRift", "Hyperstack")  # T73: CloudRift, Hyperstack  # v3.5c: Clore overall capped 1h too; v3.3; v3.5 (Gauge a): Vast overall rows capped 1h + recomputed from regions
def feed_min_market_offers(path=None):
    """v3.2: the feed's own publish threshold (feed-src core/gpu.py MIN_MARKET_OFFERS); None if not readable (then nothing is marked)."""
    import re
    path = path or os.path.join(os.environ.get("SCOUT_DIR") or os.path.dirname(os.path.abspath(__file__)), "feed-src", "core", "gpu.py")
    try: m = re.search(r"^MIN_MARKET_OFFERS\s*=\s*(\d+)", open(path).read(), re.M)
    except OSError: return None
    return int(m.group(1)) if m else None
def mark_vast_held(rows, min_offers):
    """v3.2: Vast (model, vram) groups whose overall offer_count is below the feed's minimum are held from the feed; mark every row
    of the group feed_status='held_below_min_offers' (readings themselves are kept unchanged)."""
    if not min_offers: return rows
    held = {(r["gpu_model"], r["vram_gb"]) for r in rows if r["vendor"] == "Vast.ai" and r["region"] == "all" and r.get("offer_count") and r["offer_count"] < min_offers}
    for r in rows:
        if r["vendor"] == "Vast.ai" and (r["gpu_model"], r["vram_gb"]) in held:
            r["feed_status"] = "held_below_min_offers"; r["feed_min_offers"] = min_offers
    return rows
def add_claim_fields(rows):
    """v2.7: every row making a non-null claim (in_stock, stock_level or price) gets checked_at=collected_at, source, availability_expires_at=+8h."""
    finalize_clore(rows)  # v3.5c safety net (idempotent)
    for r in rows:
        if r.get("region") not in (None, "all"):  # v2.9: every region row says how it was confirmed
            r.setdefault("confirmation", "single_read"); r.setdefault("confirmed", None)
        r["stock_level_scope"] = None if r.get("stock_level") is None else "aggregate" if r.get("region") == "all" else "region"
        claim = any(r.get(k) is not None for k in ("in_stock", "stock_level", "price_usd_hr", "offer_count", "unrented_servers"))
        r.setdefault("source", "public no-auth API")
        if claim and r.get("collected_at"):
            r["checked_at"] = r["collected_at"]
            spot = r.get("vendor") == "Verda" and "Spot" in (r.get("tier") or "")
            ttl = SPOT_REGION_TTL if spot else REGION_TTL if r.get("vendor") in ONE_HOUR_VENDORS else CLAIM_TTL if r.get("region") == "all" else REGION_TTL  # T73: Novita 1h  # v3.2: Verda spot overall AND region rows 15m  # v2.9: per-region/data-center claims 1h, overall rows 8h
            r["availability_expires_at"] = (datetime.strptime(r["collected_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) + ttl).strftime("%Y-%m-%dT%H:%M:%SZ")
        else:
            r["checked_at"] = None; r["availability_expires_at"] = None
    # v3.3: overall rows of region-reporting vendors never outlive their regions: latest in-stock region expiry, or +1h when none
    # (sold out / no region signal); never past +1h (Verda spot keeps 15m).
    grp = lambda r: (r.get("vendor"), r.get("gpu_model"), r.get("vram_gb"), r.get("tier"))
    for o in rows:
        if o.get("region") != "all" or o.get("vendor") not in DERIVED_VENDORS or not o.get("availability_expires_at"): continue
        o["derived_from_regions"] = True
        cap = datetime.strptime(o["collected_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) + min(REGION_TTL, SPOT_REGION_TTL if "Spot" in (o.get("tier") or "") and o["vendor"] == "Verda" else REGION_TTL)
        cap = cap.strftime("%Y-%m-%dT%H:%M:%SZ")
        ins = [r["availability_expires_at"] for r in rows if r.get("region") not in (None, "all") and grp(r) == grp(o) and r.get("in_stock") is True and r.get("availability_expires_at")]
        o["availability_expires_at"] = min(max(ins), cap) if (ins and o.get("in_stock") is True) else cap
    return rows

def after_second_reads(rows, meta, log):
    """T73 (Gauge fix 1): gap meta is ALWAYS written; only the CloudRift drop is conditional on its second read failing."""
    meta["second_read_log"] = log
    meta["second_read_gap_s"] = dict(SECOND_READ_GAPS); meta["runpod_second_read_gap_s"] = {"min": min(RP_GAPS, default=None), "max": max(RP_GAPS, default=None), "n": len(RP_GAPS)}
    for v in ("CloudRift", "Hyperstack", "Novita AI", "Thunder Compute", "Lium", "Runcrate", "EverXCloud"):
        if any(x["source"] == v for x in log):  # unconfirmed claims are dropped, not kept
            rows = [r for r in rows if r["vendor"] != v]; meta["nonfatal_errors"] = dict(meta.get("nonfatal_errors") or {}, **{v: "second read failed"})
    return rows

# T73 advisory: per-source backoff. After an error a source is skipped for BACKOFF_CYCLES runs (BACKOFF_429 after HTTP 429/5xx).
BACKOFF_FILE, BACKOFF_CYCLES, BACKOFF_429 = os.environ.get("SCOUT_BACKOFF_FILE") or "out/.source_backoff.json", 1, 3
def with_backoff(name, fn, path=None):
    path = path or BACKOFF_FILE
    try: st = json.load(open(path))
    except (OSError, ValueError): st = {}
    if st.get(name, 0) > 0:
        st[name] -= 1; json.dump(st, open(path, "w")); raise RuntimeError(f"backoff: skipped ({st[name]} more runs after this)")
    try: out = fn()
    except Exception as ex:
        code = getattr(ex, "code", None)
        st[name] = BACKOFF_429 if code == 429 or (isinstance(code, int) and code >= 500) else BACKOFF_CYCLES
        json.dump(st, open(path, "w")); raise
    if name in st: st.pop(name); json.dump(st, open(path, "w"))
    return out

if __name__ == "__main__":
    rows, errs, meta = [], {}, {}
    t_first = time.time()
    try: r = vast(); rows += r; print("vast", len(r))
    except Exception as e: errs["vast"] = repr(e)
    try: r, obs = runpod(); rows += r; meta["runpod_stock_level_observed"] = obs; print("runpod", len(r), obs)
    except Exception as e: errs["runpod"] = repr(e)
    try: r = verda(); rows += r; print("verda", len(r))
    except Exception as e: errs["verda"] = type(e).__name__ + ": " + str(e)[:200]
    try: r = clore(); rows += r; print("clore", len(r))
    except Exception as e: meta["nonfatal_errors"] = dict(meta.get("nonfatal_errors") or {}, **{"Clore.ai": type(e).__name__ + ": " + str(e)[:200]})  # Clore is non-fatal: held, other vendors publish
    _lam = None
    try:  # T113 fix: the 4h cycle now takes Lambda's second read too (same code as refresh_multi); without it every Lambda
        # claim was nulled by scout_io.rederive_overall (regions unconfirmed, sold-out rows lack zero_capacity_two_reads)
        import refresh_multi as _rm; _lam = _rm; r = _rm.lambda_first(); rows += r; print("lambda", len(r))
    except Exception as e: errs["lambda"] = type(e).__name__ + ": " + str(e)[:200]
    try: r = oblivus(); rows += r; print("oblivus", len(r))
    except Exception as e: errs["oblivus"] = type(e).__name__ + ": " + str(e)[:200]
    try: r = with_backoff("CloudRift", cloudrift); rows += r; print("cloudrift", len(r))  # T73: non-fatal (never fails the cycle); 20s HTTP timeout
    except Exception as e: meta["nonfatal_errors"] = dict(meta.get("nonfatal_errors") or {}, CloudRift=type(e).__name__ + ": " + str(e)[:200])
    try: r = with_backoff("Hyperstack", hyperstack); rows += r; print("hyperstack", len(r))  # T73: non-fatal; 20s timeout
    except Exception as e: meta["nonfatal_errors"] = dict(meta.get("nonfatal_errors") or {}, Hyperstack=type(e).__name__ + ": " + str(e)[:200])
    try: r = with_backoff("Novita AI", novita); rows += r; print("novita", len(r))  # T73: non-fatal; 20s timeout
    except Exception as e: meta["nonfatal_errors"] = dict(meta.get("nonfatal_errors") or {}, **{"Novita AI": type(e).__name__ + ": " + str(e)[:200]})
    try: r = with_backoff("Thunder Compute", thunder); rows += r; print("thunder", len(r))  # T73: non-fatal; 20s timeout
    except Exception as e: meta["nonfatal_errors"] = dict(meta.get("nonfatal_errors") or {}, **{"Thunder Compute": type(e).__name__ + ": " + str(e)[:200]})
    try: r = with_backoff("Lium", lium); rows += r; print("lium", len(r))  # SDPE-65: non-fatal; 20s timeout
    except Exception as e: meta["nonfatal_errors"] = dict(meta.get("nonfatal_errors") or {}, Lium=type(e).__name__ + ": " + str(e)[:200])
    try: r = with_backoff("Runcrate", runcrate); rows += r; print("runcrate", len(r))  # SDPE-65: non-fatal; 20s timeout
    except Exception as e: meta["nonfatal_errors"] = dict(meta.get("nonfatal_errors") or {}, Runcrate=type(e).__name__ + ": " + str(e)[:200])
    if "vast" not in errs:  # SDPE-67: Wave 2 Vast per-GPU rows only beside a successful original Vast read
        try:
            r, w2err = vast_wave2(); rows += r; print("vast wave2", len(r))
            if w2err: meta["vast_wave2_errors"] = w2err
        except Exception as e: meta["nonfatal_errors"] = dict(meta.get("nonfatal_errors") or {}, VastWave2=type(e).__name__ + ": " + str(e)[:200])
    try: r = with_backoff("EverXCloud", everxcloud); rows += r; print("everxcloud", len(r))  # SDPE-67: non-fatal; 20s timeout
    except Exception as e: meta["nonfatal_errors"] = dict(meta.get("nonfatal_errors") or {}, EverXCloud=type(e).__name__ + ": " + str(e)[:200])
    rows = after_second_reads(rows, meta, second_reads(rows, t_first))
    try: meta["second_read_log"] = list(meta.get("second_read_log") or []) + vast_wave2_second(rows)  # SDPE-67
    except Exception as e: meta["nonfatal_errors"] = dict(meta.get("nonfatal_errors") or {}, VastWave2=type(e).__name__ + ": " + str(e)[:200])
    if _lam is not None and "lambda" not in errs:
        try: meta["second_read_gap_s"]["Lambda"] = _lam.lambda_second(rows)
        except Exception as e:  # T113: unconfirmed Lambda claims are dropped (unknown), never kept; non-fatal
            rows = [r for r in rows if r["vendor"] != "Lambda"]; meta["nonfatal_errors"] = dict(meta.get("nonfatal_errors") or {}, Lambda="second read failed: " + type(e).__name__)
    for r in rows: r.setdefault("source", "public no-auth API"); r.setdefault("observation", None)
    meta["queried"] = QUERIED
    meta["runpod_dc_query_log"] = RP_LOG  # every per-DC query that errored, came back empty, or null for a listed GPU (after retries)
    mark_vast_held(rows, feed_min_market_offers()); meta["feed_min_market_offers"] = feed_min_market_offers()
    add_claim_fields(rows)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    doc = {"version": "3.2", "collected_at": NOW(), "errors": errs, "meta": meta, "rows": rows}
    json.dump(doc, open(f"out/availability_v2_{stamp}{'_FAILED' if errs else ''}.json", "w"), indent=1)
    if errs:  # keep last good *_latest; signal failure to cron
        print("ERRORS, latest files not overwritten:", errs, file=sys.stderr); sys.exit(1)
    try:
        json.dump(doc, open("out/.availability_v2_staged.json.tmp", "w"), indent=1)
    except BaseException:
        if os.path.exists("out/.availability_v2_staged.json.tmp"): os.remove("out/.availability_v2_staged.json.tmp")
        raise
    os.replace("out/.availability_v2_staged.json.tmp", "out/availability_v2_staged.json")  # v3.0: enrich promotes snapshot+enriched together
    print(errs or "no errors")
