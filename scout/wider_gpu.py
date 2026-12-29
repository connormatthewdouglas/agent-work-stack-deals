"""Lantern Scout wider-GPU price batch, rev 4 (STAGED, schema stays 3.2). Additive rows file: out/wider_gpu_prices_latest.json,
registered in out/latest_manifest.json (scout_io.register_optional). Not called by the hourly refresh; run_cycle.sh calls it after enrich.
One read-only pass per source: RunPod gpuTypes, Vast bundles (one query), Clore marketplace, Oblivus availability page, Verda
/instance-types (authenticated GET), Lambda /instance-types (authenticated GET; all mapped Lambda rows are live-feed duplicates and
are dropped by DROP_LIVE_DUPES, so the Lambda read is skipped unless that setting is off).
Rules: unknown stays null; in_stock null on every row; source_url = public pricing page, API/query detail in source_detail;
verified_at UTC; Vast groups with < MIN_MARKET_OFFERS distinct machine_id are held and their price is blanked.
Per-vendor isolation (Bjorn 2026-12-14, Dec 1 feed rule): one failing source (e.g. Clore HTTP 401) no longer rejects the whole file. Its rows are
carried over from the last good file with their ORIGINAL collected_at/verified_at/checked_at, marked feed_status=held_probe_error + probe_error
(scout_nonfatal.mark_kept_stale), dropped once older than KEEP_CEILING_H, and the other sources' rows are fresh. An ALERT line is logged per failed
source. All sources failing, no fresh rows, or any structural error keep the old reject behaviour (rc 1, file moved aside)."""
import json, math, os, sys, time, statistics, urllib.request, urllib.parse, base64, hashlib
from collections import defaultdict
from datetime import datetime, timezone
import re
import collect_v2 as c
from scout_nonfatal import mark_kept_stale, successful_check_at, sanitize_probe_message

# ---- Mart's decisions (rev 4) as single switches ----
VRAM_MODE = "official"     # "official": vram_gb = official spec, vendor figure in vram_note | "vendor": vram_gb = vendor's figure
NAME_MODE = "bare"         # "bare": gpu_model has no VRAM (live-feed convention, e.g. "B200", "H100 SXM") | "with_vram": "<MODEL> [<FORM>] <VRAM>GB"
DROP_LIVE_DUPES = True     # drop rows the live feed already publishes (vendor, gpu, vram_gb, tier) -> LIVE_DUPES
LIVE_DUPES = {("Lambda", "GH200", 96, "On-demand instance (1x GPU)"), ("Lambda", "A10", 24, "On-demand instance (1x GPU)"),
              ("Lambda", "Quadro RTX 6000", 24, "On-demand instance (1x GPU)"), ("Lambda", "V100", 16, "On-demand instance (8x GPU)"),
              ("Lambda", "B200", 192, "On-demand instance (1x GPU)"), ("Lambda", "B200", 192, "On-demand instance (8x GPU)"),
              ("Lambda", "B200", 180, "On-demand instance (1x GPU)"), ("Lambda", "B200", 180, "On-demand instance (8x GPU)")}
OFFICIAL_VRAM = {"B200": 180,  # Mart option A (rev 5): B200 = 180GB as vendors expose it, the ONE exception to the official-spec rule; set 192 to revert
                 "B300": 288, "A40": 48, "L4": 24, "RTX A4000": 16, "RTX PRO 6000": 96, "T4": 16, "GB300": 288, "RTX PRO 5000": 48, "RTX PRO 4500": 32, "RTX PRO 4000": 24, "RTX 5090": 32, "L40S": 48}
# B300 keeps the vendor's own allocation (T63), not NVIDIA's official 288 GB.
# Source for Verda: public GET https://api.datacrunch.io/v1/instance-types (same payload at
# https://api.verda.com/v1/instance-types). 1B300.30V is gpu.description "1x B300 SXM6 268GB"
# and gpu_memory.size_in_gigabytes 268 (confirmed 2026-11-10). Do not scrape verda.com/pricing
# for this figure. RunPod B300 still publishes 288, so vram_gb stays 288 there.
VENDOR_VRAM = {"B300"}
PAGES = {"RunPod": "https://www.runpod.io/pricing", "Vast.ai": "https://vast.ai/pricing", "Clore.ai": "https://clore.ai/marketplace",
         "Oblivus": "https://oblivus.com/availability/", "Verda": "https://verda.com/pricing", "Lambda": "https://lambda.com/pricing"}
PAGES["Runcrate"] = "https://www.runcrate.ai/api/gpu-pricing"  # offers[] feed, on-demand rows only (runcrate() below)
PAGES["EverXCloud"] = "https://everxcloud.ai/pricing.json"  # offers[] feed, in-stock full_gpu listed rows (everxcloud() below)
PAGES["99Stack Cloud"] = "https://www.99stack.com/products/nvme-vps-gpu-nvidia-l40s"  # per-GPU page URL overrides on each row (stack99() below)
FAMILY_SCOPE = ("B200", "B300", "GH200", "MI300X", "A40", "L4", "L40S", "T4", "V100", "A10", "RTX 4090", "RTX 6000 Ada", "RTX PRO 6000", "RTX A4000", "GB300", "Quadro RTX 6000", "RTX PRO 5000", "RTX PRO 4500", "RTX PRO 4000", "RTX 5090", "H100", "A100")

VRAM_EXCEPTIONS = {"B200": "B200 is the one exception to the official-spec rule: 180GB (as vendors expose it) is used, not NVIDIA's 192GB"} if OFFICIAL_VRAM["B200"] == 180 else {}
def spec_label(family): return "listed as" if family in VRAM_EXCEPTIONS else "official spec"
_SEQ = [0]
def stamp():
    """unique set-aside suffix: UTC time + PID + per-process counter"""
    _SEQ[0] += 1; return f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{os.getpid()}-{_SEQ[0]}"

def canon(family, form, vendor_vram):
    """-> (gpu_model, vram_gb, vram_note). family keys OFFICIAL_VRAM; form e.g. 'Server' or None."""
    off = OFFICIAL_VRAM.get(family)
    use_vendor = VRAM_MODE == "vendor" or off is None or family in VENDOR_VRAM
    vram = vendor_vram if use_vendor else off
    if vram is None: vram = off
    note = None if vendor_vram == vram or vendor_vram is None else f"vendor reports {vendor_vram}GB; {spec_label(family)} {vram}GB"
    if family in VENDOR_VRAM and vendor_vram is not None and off is not None and vendor_vram != off:
        # vram_gb is the vendor figure; NVIDIA's official spec stays in the note
        note = f"vendor reports {vendor_vram}GB; official spec {off}GB"
    if family in VRAM_EXCEPTIONS and VRAM_MODE == "official": note = "; ".join(x for x in (note, VRAM_EXCEPTIONS[family]) if x)
    name = family + (f" {form}" if form else "")
    if NAME_MODE == "with_vram" and vram: name += f" {vram}GB"
    return name, vram, note

def row(vendor, fam, form, vendor_vram, tier, price, basis, detail, ts, src="public no-auth API", note=None, **kw):
    model, vram, vn = canon(fam, form, vendor_vram)
    if "vram_note" in kw: vn = "; ".join(x for x in (vn, kw.pop("vram_note")) if x)
    r = dict(vendor=vendor, gpu_model=model, vram_gb=vram, tier=tier, region="all", in_stock=None, offer_count=None, unrented_servers=None,
             stock_level=None, price_usd_hr=None if price is None else round(float(price), 4), price_basis=basis if price is not None else None,
             source_url=PAGES[vendor], source_detail=detail, collected_at=ts, verified_at=ts, checked_at=ts, price_refresh="daily", availability_refresh=None,
             vram_note=vn, availability_note=note or "in_stock not asserted: no two-read region confirmation in this batch",
             source=src, observation=None, feed_status=None, batch="wider-gpu")
    r.update(kw); return r

# ---- RunPod ----
RP_NEW = {"AMD Instinct MI300X OAM": ("MI300X", None, 192), "NVIDIA B200": ("B200", None, 180), "NVIDIA B300 SXM6 AC": ("B300", None, 288),
          "NVIDIA A40": ("A40", None, 48), "NVIDIA L4": ("L4", None, 24), "NVIDIA RTX 6000 Ada Generation": ("RTX 6000 Ada", None, 48),
          "NVIDIA RTX A4000": ("RTX A4000", None, 16), "NVIDIA RTX PRO 6000 Blackwell Server Edition": ("RTX PRO 6000", "Server", 96),
          "NVIDIA RTX PRO 6000 Blackwell Workstation Edition": ("RTX PRO 6000", "Workstation", 96),
          "NVIDIA RTX PRO 6000 Blackwell Max-Q Workstation Edition": ("RTX PRO 6000", "Max-Q", 96),
          "NVIDIA RTX PRO 5000 Blackwell": ("RTX PRO 5000", None, 48), "NVIDIA RTX PRO 4000 Blackwell": ("RTX PRO 4000", None, 24),  # T69
          "NVIDIA RTX PRO 4500 Blackwell": ("RTX PRO 4500", None, 32), "NVIDIA RTX PRO 4500 Blackwell Server Edition": ("RTX PRO 4500", "Server", 32),  # T69
          "Tesla V100-SXM2-16GB": ("V100", "SXM2", 16), "Tesla V100-PCIE-16GB": ("V100", "PCIe", 16)}
def runpod():
    q = "{ gpuTypes { id memoryInGb secureCloud communityCloud securePrice communityPrice } }"
    d = c.get(c.RPURL, json.dumps({"query": q}).encode())["data"]["gpuTypes"]; ts = c.NOW(); rows = []
    for g in d:
        if g["id"] not in RP_NEW: continue
        fam, form, expect = RP_NEW[g["id"]]
        if g.get("memoryInGb") != expect: continue  # vendor VRAM changed from what the alias asserts: skip, never coerce
        for cloud, flag, pk in (("Secure", "secureCloud", "securePrice"), ("Community", "communityCloud", "communityPrice")):
            p = g.get(pk)
            if not g.get(flag) or not p: continue
            rows.append(row("RunPod", fam, form, g["memoryInGb"], f"On-demand ({cloud} Cloud)", p, f"gpuTypes.{pk} (list price, 1 GPU)",
                            f"{c.RPURL} gpuTypes.{pk} id={g['id']}", ts))
    return rows

# ---- Vast: per-GPU query (Vast bundles API caps each response at 64 offers total, so one combined query starves most GPUs);
# grouped per (gpu, vram, num_gpus) with explicit gpu_count/min_gpus; hold = distinct machine_id < MIN_MARKET_OFFERS; held rows carry no price ----
VAST_NEW = {"B200": ("B200", None), "B300": ("B300", None), "RTX 6000Ada": ("RTX 6000 Ada", None), "RTX PRO 6000 S": ("RTX PRO 6000", "Server"),
            "RTX PRO 6000 WS": ("RTX PRO 6000", "Workstation"), "RTX PRO 6000 Max-Q": ("RTX PRO 6000", "Max-Q"),
            "RTX PRO 5000": ("RTX PRO 5000", None), "RTX PRO 4500": ("RTX PRO 4500", None), "RTX PRO 4000": ("RTX PRO 4000", None),
            "A40": ("A40", None), "L4": ("L4", None), "Tesla T4": ("T4", None), "Tesla V100": ("V100", None), "A10": ("A10", None),
            "RTX A4000": ("RTX A4000", None), "GH200": ("GH200", None), "MI300X": ("MI300X", None), "Q RTX 6000": ("Quadro RTX 6000", None),
            "RTX 5090": ("RTX 5090", None), "H100 SXM": ("H100", "SXM"), "H100 PCIE": ("H100", "PCIe")}  # T65: focus cells (same min-machines hold applies)
VAST_COST_FIELDS = ("storage_cost", "inet_up_cost", "inet_down_cost")
def _vast_offer_costs(offers):
    """Pure median of valid finite non-negative per-offer Vast.ai cost fields (storage_cost USD/GB-mo, inet_*_cost USD/GB)."""
    out = {}
    for k in VAST_COST_FIELDS:
        vals = []
        for o in offers or ():
            if not isinstance(o, dict): continue
            v = o.get(k)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0: continue
            vals.append(float(v))
        if vals:
            out[k] = round(statistics.median(vals), 6)
    return out
def _vast_url(gpu_name):
    q = {"gpu_name": {"eq": gpu_name}, "rentable": {"eq": True}, "rented": {"eq": False}, "verified": {"eq": True}, "type": "on-demand", "limit": 1000}
    return "https://console.vast.ai/api/v0/bundles/?q=" + urllib.parse.quote(json.dumps(q, separators=(",", ":")))
def _lowest_offer_node_fields(offers, source):
    """Identify a machine at the exact minimum price behind lowest_offer_usd.

    offers contains (unrounded per-GPU price, vendor ID) for every offer contributing to that
    price. Only offers whose price equals the overall minimum exactly are eligible; among them,
    choose the numerically smallest integer ID (booleans and non-integers are ignored). If none
    of those minimum-price offers has a usable ID, emit nothing rather than naming a pricier
    machine. The unrounded price of the chosen offer accompanies the ID so the importer can check it.
    """
    if not offers:
        return {}
    minimum = min(price for price, _ in offers)
    ids = [mid for price, mid in offers
           if price == minimum and isinstance(mid, int) and not isinstance(mid, bool)]
    if not ids:
        return {}
    return {"lowest_offer_node_id": str(min(ids)), "lowest_offer_node_id_kind": "machine",
            "lowest_offer_node_id_source": source, "lowest_offer_node_id_usd": minimum}

def vast_rows(offers_by_gpu, ts, min_machines=None):
    """Pure transform: {gpu_name: (url, offers)} -> wider-gpu rows grouped by (family, form, vram, num_gpus)."""
    grp = defaultdict(lambda: {"p": [], "s": [], "m": set(), "raw": defaultdict(int), "nomid": 0, "url": None, "offers": []})
    for gn, (url, offers) in sorted(offers_by_gpu.items()):
        if gn not in VAST_NEW: continue
        fam, form = VAST_NEW[gn]
        for o in offers or ():
            if not isinstance(o, dict) or o.get("gpu_name") != gn: continue
            ng, gram, dph = o.get("num_gpus"), o.get("gpu_ram"), o.get("dph_total")
            if (isinstance(ng, bool) or not isinstance(ng, int) or ng < 1
                    or isinstance(gram, bool) or not isinstance(gram, (int, float)) or gram <= 0
                    or isinstance(dph, bool) or not isinstance(dph, (int, float)) or dph <= 0): continue
            vr = round(gram / 1024)
            _model, vram, _ = canon(fam, form, vr)
            g = grp[(fam, form, vram, ng)]
            g["p"].append(dph / ng); g["s"].append(float(dph)); g["raw"][vr] += 1; g["url"] = url; g["offers"].append(o)
            if o.get("machine_id") is not None: g["m"].add(o["machine_id"])
            else: g["nomid"] += 1
    rows = []
    for (fam, form, vram, ng), g in sorted(grp.items(), key=lambda kv: str(kv[0])):
        n, m = len(g["p"]), len(g["m"])
        held = bool(min_machines) and m < min_machines
        figs = dict(g["raw"]); off = vram
        vn = None if set(figs) == {off} else "vendor reports " + ", ".join(f"{k}GB ({v} offers)" for k, v in sorted(figs.items())) + f"; {spec_label(fam)} {off}GB"
        official = OFFICIAL_VRAM.get(fam)
        if fam in VENDOR_VRAM and official is not None and official != vram:
            # vram_gb is already the vendor figure; keep NVIDIA's official spec in the note
            official_note = f"official spec {official}GB"
            vn = official_note if vn is None else f"{vn}; {official_note}"
        cnt = f"{n} offers on {m} distinct machine_id" + (f" ({g['nomid']} offers without machine_id, not counted)" if g["nomid"] else "")
        med = statistics.median(g["p"])
        tier = "Marketplace on-demand (verified)" if ng == 1 else f"Marketplace on-demand (verified, {ng}x GPU)"
        extra = {"gpu_count": ng, "min_gpus": ng}
        if ng > 1: extra["whole_server_only"] = True
        if not held:
            extra["lowest_offer_usd"] = round(min(g["p"]), 4)
            extra.update(_lowest_offer_node_fields(
                [(o["dph_total"] / ng, o.get("machine_id")) for o in g["offers"]], "offers[].machine_id"))
            if ng > 1: extra["server_price_usd_hr"] = round(statistics.median(g["s"]), 4)
        else:
            extra["feed_min_offers"] = min_machines
        r = row("Vast.ai", fam, form, vram, tier, None if held else med,
                "median per-GPU dph_total, same snapshot as offer_count", g["url"], ts, offer_count=n, distinct_machines=m, price_refresh="4h",
                feed_status="held_below_min_offers" if held else None,
                availability_note=f"{cnt}; " + (f"held: fewer than {min_machines} distinct machines, price withheld" if held else "in_stock not asserted (single read)"),
                **extra)
        r["vram_note"] = "; ".join(x for x in (vn, VRAM_EXCEPTIONS.get(fam) if VRAM_MODE == "official" else None) if x) or None
        if not held: r.update(_vast_offer_costs(g["offers"]))  # SDPE-66: per-offer costs; withheld on held rows
        rows.append(r)
    return rows
def vast(min_machines=None):
    offers_by_gpu = {}
    for gn in sorted(VAST_NEW):
        url = _vast_url(gn)
        offers_by_gpu[gn] = (url, c.get(url).get("offers", []))
    return vast_rows(offers_by_gpu, c.NOW(), min_machines=min_machines)

# ---- Clore: stock-only CLORE_NEW + Gauge-reviewed USD-Blockchain priced CLORE_PRICED (SDPE-71) ----
CLORE_NEW = {"NVIDIA L4": ("L4", None, 23), "Tesla T4": ("T4", None, 15), "NVIDIA RTX A4000": ("RTX A4000", None, 16),
             "Tesla V100SXM216GB": ("V100", "SXM2", 16), "Tesla V100SXM232GB": ("V100", "SXM2", 32),
             "NVIDIA RTX PRO 6000 Blackwell Workstation": ("RTX PRO 6000", "Workstation", 96), "Quadro RTX 6000": ("Quadro RTX 6000", None, 24)}
# Exact Gauge-reviewed build_clore.py SPEC: (family, form, gpu_array regex, vendor gpuram, require SXM).
# price.on_demand["USD-Blockchain"] is per-day whole-server price -> per GPU-hr = value / 24 / gpu_count.
# Homogeneous servers only (every gpu_array entry matches, count matches), rented == false, spot/bid excluded,
# >= min_machines distinct server IDs required (below floor -> held_below_min_offers, price withheld).
CLORE_PRICED = [
    ("RTX 4090", None, r"RTX 4090(?! ?D)(?! Laptop)", 24, False),
    ("RTX 5090", None, r"RTX 5090(?! ?D)(?! Laptop)", 32, False),
    ("A100", "SXM", r"A100", 40, True),
    ("H100", "NVL", r"H100 NVL", 94, False),
    ("L40S", None, r"L40S", 45, False),
]
def clore_rows(servers, ts, min_machines=5):
    n = defaultdict(int); seen = set()
    for s in servers:
        sp = s.get("specs") or {}; g = sp.get("gpu") or ""
        if "x " not in g: continue
        name = g.split("x ", 1)[1].strip()
        if name not in CLORE_NEW or sp.get("gpuram") != CLORE_NEW[name][2]: continue
        seen.add(name)
        if s.get("rented") is False: n[name] += 1
    rows = []
    for name in sorted(seen):
        fam, form, vend = CLORE_NEW[name]
        rows.append(row("Clore.ai", fam, form, vend, "Marketplace on-demand", None, None, c.CLORE + " (servers[].rented == false)", ts,
                        unrented_servers=n[name], availability_note=c.CLORE_NOTE + "; in_stock not asserted (single read)", price_refresh="4h",
                        observation="stock-only: Clore price.on_demand is documented per-day per server; unit of price.usd not confirmed"))
    for fam, form, pat, gram, require_sxm in CLORE_PRICED:
        prices = []; priced_machines = []; machines = set(); avail_all = 0; seen_any = 0
        for s in servers:
            arr = s.get("gpu_array") or []
            if not arr or not all(re.search(pat, str(a)) for a in arr): continue
            sp = s.get("specs") or {}
            if sp.get("gpuram") != gram: continue
            m = re.match(r"(\d+)x", sp.get("gpu") or "")
            gcnt = int(m.group(1)) if m else len(arr)
            if gcnt != len(arr) or gcnt < 1: continue
            if require_sxm and not all("SXM" in str(a) for a in arr): continue
            seen_any += 1
            if bool(s.get("rented")): continue
            avail_all += 1
            od = ((s.get("price") or {}).get("on_demand") or {}).get("USD-Blockchain")
            if isinstance(od, (int, float)) and not isinstance(od, bool) and math.isfinite(od) and od > 0:
                per = round(float(od) / 24.0 / gcnt, 4)
                prices.append(per)
                sid = s.get("id")
                priced_machines.append((float(od) / 24.0 / gcnt, sid))
                machines.add(sid if sid is not None else len(prices))
        if not seen_any:
            continue
        detail = c.CLORE + " (servers[].rented == false, price.on_demand['USD-Blockchain'] / 24 / gpu_count)"
        if len(machines) >= min_machines:
            med = round(statistics.median(prices), 4)
            lo = round(min(prices), 4)
            hi = round(max(prices), 4)
            basis = "median per-GPU price of available on-demand host USD-Blockchain listings (USD/day / 24 / gpu_count, 1 GPU); spot/bid excluded"
            clore_extra = _lowest_offer_node_fields(priced_machines, "servers[].id")
            rows.append(row("Clore.ai", fam, form, gram, "Marketplace on-demand", med, basis, detail, ts,
                            gpu_count=1, min_gpus=1, offer_count=len(prices), distinct_machines=len(machines),
                            lowest_offer_usd=lo, highest_offer_usd=hi, unrented_servers=avail_all,
                            availability_note=c.CLORE_NOTE + "; in_stock not asserted (single read)", price_refresh="4h",
                            **clore_extra))
        else:
            rows.append(row("Clore.ai", fam, form, gram, "Marketplace on-demand", None, None, detail, ts,
                            offer_count=len(prices), distinct_machines=len(machines), unrented_servers=avail_all,
                            feed_status="held_below_min_offers", price_refresh="4h",
                            availability_note=f"{len(prices)} USD-priced offers on {len(machines)} distinct machines (< {min_machines}); price withheld",
                            observation=f"held: {len(machines)} distinct USD-priced Clore machines < {min_machines}"))
    return rows
def clore(min_machines=None):
    mmo = c.feed_min_market_offers() if min_machines is None else min_machines
    return clore_rows(c.clore_get()["servers"], c.NOW(), min_machines=mmo)

# ---- 99Stack Cloud: public per-GPU product pages, explicit (1 GPU) tables only (SDPE-71) ----
# H100 and B200 pages currently list duplicate plan IDs at conflicting prices and stay held;
# L40S and L4 publish clean, unique 1-GPU hourly rates under explicit "(1 GPU)" headings.
STACK99_PAGES = [
    ("L40S", None, 48, "https://www.99stack.com/products/nvme-vps-gpu-nvidia-l40s", "G4 gpu NVIDIA L40S (1 GPU)"),
    ("L4", None, 24, "https://www.99stack.com/products/nvme-vps-gpu-nvidia-l4", "G4 gpu NVIDIA L4 (1 GPU)"),
]
def stack99_rows(pages_by_url, ts):
    import html as H
    rows = []
    for fam, form, vram, url, heading in STACK99_PAGES:
        page = pages_by_url.get(url)
        if not page: continue
        m_sec = re.search(r"<h3[^>]*>\s*" + re.escape(heading) + r"\s*</h3>(.*?)</table>", page, re.S | re.I)
        if not m_sec: continue
        tbl = m_sec.group(1)
        trs = re.findall(r'<tr\s+id="([^"]+)"[^>]*>(.*?)</tr>', tbl, re.S | re.I)
        if not trs: continue
        # Fail-closed ambiguity guard: if any plan ID appears more than once in the table, withhold the table.
        ids = [pid.strip() for pid, _ in trs]
        if len(ids) != len(set(ids)): continue
        parsed = []
        for pid, body in trs:
            pm = re.search(r'<b[^>]*class="[^"]*price_hr[^"]*"[^>]*>\s*\$([0-9]+(?:\.[0-9]+)?)\s*/hr', body, re.S | re.I)
            if not pm: continue
            price = float(pm.group(1))
            if not (math.isfinite(price) and price > 0): continue
            tds = [H.unescape(re.sub(r"<[^>]+>", " ", x)).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", body, re.S | re.I)]
            spec = ", ".join(re.sub(r"\s+", " ", x) for x in tds[1:5] if x)
            parsed.append((price, pid.strip(), spec))
        if not parsed: continue
        parsed.sort(key=lambda x: x[0])
        price, pid, spec = parsed[0]
        quote = f"{heading}: {pid} ({spec}) ${price:.4f} /hr" if spec else f"{heading}: {pid} ${price:.4f} /hr"
        rows.append(row("99Stack Cloud", fam, form, vram, "On-demand", price,
                        f"{heading} {pid} (1 GPU on-demand hourly list price)",
                        f"{url} ({heading} table, plan {pid})", ts,
                        src="public vendor web page", source_url=url, gpu_count=1, min_gpus=1,
                        quote_verbatim=quote))
    return rows
def stack99():
    pages = {url: c._get_text(url) for _, _, _, url, _ in STACK99_PAGES}
    rows = stack99_rows(pages, c.NOW())
    if not rows: raise ValueError("99Stack Cloud pages yielded no unambiguous 1-GPU rows")
    return rows

# ---- Oblivus: stock only ----
OBL_NEW = {"B200 SXM": ("B200", None, "vendor page lists no VRAM"),
           "RTX PRO6000 SE": ("RTX PRO 6000", "Server", "vendor page lists no VRAM; 96GB is the official spec")}
def oblivus():
    import re, html as H
    page = c._get_text(c.OBL_URL); ts = c.NOW()
    seg = page[page.find("GPU Availability"):]; tbl = seg[seg.find("<table"):seg.find("</table>")]
    cells = [[H.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)] for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tbl, re.S)]
    if not cells or cells[0][0].upper() != "GPU": raise ValueError("Oblivus availability table not found")
    rows = []
    for r in cells[1:]:
        if r and r[0] in OBL_NEW:
            fam, form, vn = OBL_NEW[r[0]]; nums = [int(v) for v in r[1:] if v.isdigit()]
            rows.append(row("Oblivus", fam, form, None, "On-demand", None, None, c.OBL_URL + " (GPU Availability table)", ts, src="public vendor web page",
                            vram_note=vn, available_gpus=sum(nums) if nums else None, observation="stock-only row (Mart): no price"))
    return rows

OBL_PRICING_URL = "https://oblivus.com/pricing/"
OBL_PRICED = {"RTX 4090": ("RTX 4090", None, 24), "H200 141GB SXM5": ("H200", "SXM", 141)}
def parse_obl_pricing(page):
    import re, html as H
    L = [x.strip() for x in H.unescape(re.sub(r"<[^>]+>", "\n", page)).split("\n") if x.strip()]
    out = {}
    for i, x in enumerate(L[:-2]):
        if x in OBL_PRICED and x not in out:
            m = re.fullmatch(r"On-Demand: \$(\d+(?:\.\d+)?)/hr", L[i + 2])
            if m: out[x] = (float(m.group(1)), L[i + 2])
    return out
def parse_obl_configs(page):
    """{card name: [(config code, 'Nx GPU - ...' line, N), ...]} from the pricing page's Configurations lists; only the vendor's own text."""
    import re, html as H
    L = [x.strip() for x in H.unescape(re.sub(r"<[^>]+>", "\n", page)).split("\n") if x.strip()]
    out = {}
    for i, x in enumerate(L[:-1]):
        for name in OBL_PRICED:
            m = re.fullmatch(re.escape(name.replace(" ", "_")) + r"_x(\d+)", x)
            g = m and re.fullmatch(r"(\d+)x GPU - .+", L[i + 1])
            if g and g.group(1) == m.group(1): out.setdefault(name, []).append((x, L[i + 1], int(g.group(1))))
    return out
def obl_availability():
    """{gpu name: [(location, count), ...]} from the availability table; raises if unreadable."""
    import re, html as H
    page = c._get_text(c.OBL_URL); seg = page[page.find("GPU Availability"):]; tbl = seg[seg.find("<table"):seg.find("</table>")]
    cells = [[H.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)] for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tbl, re.S)]
    if not cells or cells[0][0].upper() != "GPU": raise ValueError("Oblivus availability table not found")
    locs = cells[0][1:]
    return {r[0]: [(l, int(v)) for l, v in zip(locs, r[1:]) if v.isdigit()] for r in cells[1:] if r}
def obl_status(counts):
    if not counts: return "unknown", "unknown", "availability page could not be read (or GPU row/counts missing)"
    per = ", ".join(f"{l}: {n}" for l, n in counts)
    if any(n > 0 for _, n in counts): return "in_stock", "in_stock", f"{sum(n for _, n in counts)} GPUs available on availability page ({per})"
    return "out_of_stock", "out_of_stock", f"0 GPUs available on availability page ({per})"
def oblivus_listed(avail=None, ts=None):
    """T65 (Mart GO): listed on-demand price rows; written whenever the price text is on the pricing page. Stock comes from the
    availability page and never gates the row."""
    ts = ts or c.NOW()
    page = c._get_text(OBL_PRICING_URL); prices = parse_obl_pricing(page); configs = parse_obl_configs(page)
    if avail is None:
        try: avail = obl_availability()
        except Exception: avail = {}
    rows = []
    for name, (fam, form, vv) in OBL_PRICED.items():
        if name not in prices: continue  # price gone -> skip row
        p, quote = prices[name]; counts = avail.get(name)
        st, rs, det = obl_status(counts)
        r = row("Oblivus", fam, form, vv, "On-demand", p, "per GPU-hour (listed on-demand)", OBL_PRICING_URL, ts, src="public vendor web page",
                observation="listed price, not a stock claim (Mart GO T65)")
        r.update(source_url=OBL_PRICING_URL, price_quote=f"{name} ... {quote}", in_stock={"in_stock": True, "out_of_stock": False}.get(st),
                 available_gpus=sum(n for _, n in counts) if counts else None, availability_status=st, availability_reason=rs,
                 availability_reason_detail=det + f" [{c.OBL_URL}]")
        one = [cf for cf in configs.get(name, []) if cf[2] == 1]
        if one:  # allocation only when the vendor lists a 1x GPU configuration for this card; otherwise left unset (unknown)
            r.update(gpu_count=1, min_gpus=1, allocation_quote=f"{one[0][0]}: {one[0][1]}")
        rows.append(r)
    return rows

# ---- Verda: 1x types, on-demand + spot; CC excluded ----
VERDA_NEW = (("GB300", "GB300", None), ("B300", "B300", None), ("B200", "B200", None), ("RTX PRO 6000", "RTX PRO 6000", None),
             ("RTX 6000 Ada", "RTX 6000 Ada", None), ("V100", "V100", None),
             ("RTX PRO 4500", "RTX PRO 4500", None))  # SDPE-63: live 1RTXPRO4500.14V "1x RTX PRO 4500 32GB" (family rtx-pro-4500 exists in core.gpu)
def verda(secrets="secrets/verda.env"):
    e = c._verda_env(secrets)
    tok = c.get(c.VBASE + "/oauth2/token", json.dumps({"grant_type": "client_credentials", "client_id": e["VERDA_CLIENT_ID"], "client_secret": e["VERDA_CLIENT_SECRET"]}).encode())["access_token"]
    req = urllib.request.Request(c.VBASE + "/instance-types", headers={"User-Agent": c.UA, "Authorization": "Bearer " + tok})
    with urllib.request.urlopen(req, timeout=40) as r: types = json.load(r)
    ts = c.NOW(); rows = []
    for t in types:
        g = t.get("gpu") or {}; n = g.get("number_of_gpus") or 0; desc = g.get("description") or ""; it = t.get("instance_type") or ""
        if n != 1 or "CC" in it.upper() or "confidential" in desc.lower(): continue
        hit = next((fam for key, fam, _ in VERDA_NEW if key in desc and not (key == "B300" and "GB300" in desc)), None)
        if not hit: continue
        vram = round(t["gpu_memory"]["size_in_gigabytes"] / n)
        if f"{vram}GB" not in desc.replace(" GB", "GB"): continue
        extra = ("form factor not stated by Verda" if hit == "V100" else
                 "Verda does not state the edition (Server / Workstation / Max-Q)" if hit == "RTX PRO 6000" else None)
        for tier, k, b in (("On-demand instance (1x GPU)", "price_per_hour", "instance-types price_per_hour (1 GPU)"), ("Spot instance (1x GPU)", "spot_price", "instance-types spot_price (1 GPU)")):
            p = t.get(k)
            if p in (None, "", 0): continue
            rows.append(row("Verda", hit, None, vram, tier, p, b, f"{c.VBASE}/instance-types ({it})", ts, src="authenticated vendor API (not publicly reproducible)",
                            price_refresh="4h" if "Spot" in tier else "daily", **({"vram_note": extra} if extra else {})))
    return rows

# ---- Lambda (every mapped row is a live-feed duplicate today; kept behind DROP_LIVE_DUPES) ----
LAMBDA_NEW = {"gpu_1x_gh200": ("GH200", None, 96, 1, "96 GB"), "gpu_1x_a10": ("A10", None, 24, 1, "24 GB PCIe"),
              "gpu_1x_b200_sxm6": ("B200", None, 180, 1, "180 GB SXM6"), "gpu_8x_b200_sxm6": ("B200", None, 180, 8, "180 GB SXM6"),
              "gpu_1x_rtx6000": ("Quadro RTX 6000", None, 24, 1, "RTX 6000 (24 GB)"), "gpu_8x_v100": ("V100", None, 16, 8, "16 GB"),
              # SDPE-63: live SKUs the live feed does not publish (not in LIVE_DUPES). Multi-GPU instance types are fixed
              # configurations, so the row states gpu_count = min_gpus = N (whole_server_only) and keeps the instance type id.
              "gpu_2x_b200_sxm6": ("B200", None, 180, 2, "180 GB SXM6"), "gpu_8x_b300_e": ("B300", None, 288, 8, "288 GB")}
# SDPE-63: with DROP_LIVE_DUPES on, Lambda is read (authenticated GET only) only to publish these non-duplicate SKUs; every other
# mapped Lambda row is still dropped by LIVE_DUPES. Without the key file the Lambda read is skipped exactly as before.
LAMBDA_EXTRA_SKUS = ("gpu_2x_b200_sxm6", "gpu_8x_b300_e")
def lambda_(secrets="secrets/lambda.env"):
    key = c._verda_env(secrets)["LAMBDA_API_KEY"]
    req = urllib.request.Request(c.LBASE, headers={"User-Agent": c.UA, "Authorization": "Basic " + base64.b64encode((key + ":").encode()).decode()})
    with urllib.request.urlopen(req, timeout=40) as r: data = json.load(r)["data"]
    ts = c.NOW(); rows = []
    for it, (fam, form, vend, n, must) in LAMBDA_NEW.items():
        v = data.get(it)
        if not v or must not in (v["instance_type"].get("gpu_description") or ""): continue
        t = v["instance_type"]
        kw = {}
        if it in LAMBDA_EXTRA_SKUS:  # explicit allocation from the instance type itself; evidence stays the API field/method quote
            kw = dict(gpu_count=n)
            if n > 1: kw.update(min_gpus=n, whole_server_only=True)
        rows.append(row("Lambda", fam, form, vend, f"On-demand instance ({n}x GPU)", t["price_cents_per_hour"] / 100 / n, "price_cents_per_hour / GPUs",
                        c.LBASE + f" ({it})", ts, src="authenticated vendor API (not publicly reproducible)", **kw))
    return rows


# ---- Runcrate: offers[] of the public gpu-pricing feed, pricing == "on_demand" rows only (SDPE-50, Bjorn 2026-12-14) ----
# Runcrate (vendor reply, Dec 14 2026) says it is a direct AI cloud. The feed has two lists. gpus[] is a min/max/avg SUMMARY per GPU type and is
# never read here (it was the reason Runcrate was held as aggregated: its only row used gpus[].min_price_hr). offers[] lists each live offer with
# gpu, gpu_count, region, pricing and price_per_gpu_hour; each on-demand offer becomes one row. Offers carry no vendor id and no per-offer stock or
# time field, so: no offer id is invented (offer_index is only the position in this payload; payload_sha256 + payload_fetched_at identify it),
# in_stock stays null (unknown), and verified_at/checked_at are the feed's OWN fetched_at (never later than our read, never invented).
# Each offers[] entry is one fixed-size configuration (it states its own gpu_count and a per-GPU price), so a multi-GPU offer is marked
# whole_server_only (min_gpus = gpu_count): it is the price of that N-GPU configuration, not of a single GPU out of it.
# A feed with no usable on-demand offer, no offers[] list, or a missing/future/old fetched_at raises, so the source counts as failed and the
# per-vendor isolation path keeps (held, original timestamps) or drops the old rows. Failure never produces a fresh timestamp.
RUNCRATE_URL = PAGES["Runcrate"]
RUNCRATE_MAX_PAYLOAD_AGE_H = 2   # a feed whose own fetched_at is older than this is a stale read, not a collection
RUNCRATE_NAMES = {"A4000": "RTX A4000", "A5000": "RTX A5000", "A6000": "RTX A6000"}  # explicit aliases to the names the other vendor files use; nothing fuzzy
_RC_VRAM = re.compile(r"\s+\d+\s*GB$")
def _runcrate_time(payload, now):
    raw = payload.get("fetched_at")
    try:
        t = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if t.tzinfo is None: raise ValueError("no zone")
    except (TypeError, ValueError): raise ValueError("Runcrate feed fetched_at missing or unparseable (no check time is invented)")
    t = t.astimezone(timezone.utc)
    if t > now: raise ValueError("Runcrate feed fetched_at is in the future (not evidence)")
    if (now - t).total_seconds() > RUNCRATE_MAX_PAYLOAD_AGE_H * 3600: raise ValueError(f"Runcrate feed fetched_at {raw} is older than {RUNCRATE_MAX_PAYLOAD_AGE_H}h")
    return t.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"), str(raw)
def runcrate_rows(payload, ts, now=None):
    """payload = parsed feed. -> (rows, stats). Raises ValueError for a structurally unusable feed. Pure: no network, no clock besides now.
    Scope: only offers with pricing == "on_demand". Every kept row is ONE concrete offer taken verbatim (its own gpu, gpu_count, region, price_per_gpu_hour):
    for each (gpu, gpu_count) the cheapest on-demand offer (ties: region name, then feed position). The downstream feed holds one rate per
    (vendor, gpu, vram, tier, gpu_count), so one offer per (gpu, gpu_count) is published; how many other on-demand offers / regions exist is
    recorded on the row (listed_offer_count, listed_regions), never averaged or blended into the price."""
    now = now or datetime.now(timezone.utc)
    if not isinstance(payload, dict) or not isinstance(payload.get("offers"), list): raise ValueError("Runcrate feed has no offers[] list")
    seen_at, raw_at = _runcrate_time(payload, now)
    sha = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    st = {"offers": len(payload["offers"]), "not_on_demand": 0, "invalid": 0, "region_unstated": 0, "on_demand_valid": 0, "groups": 0}
    groups = {}
    for i, o in enumerate(payload["offers"]):
        if not isinstance(o, dict) or o.get("pricing") != "on_demand": st["not_on_demand"] += 1; continue
        gpu, n, p, reg = o.get("gpu"), o.get("gpu_count"), o.get("price_per_gpu_hour"), o.get("region")
        if (not isinstance(gpu, str) or not gpu.strip() or isinstance(n, bool) or not isinstance(n, int) or n < 1
                or isinstance(p, bool) or not isinstance(p, (int, float)) or not p > 0): st["invalid"] += 1; continue
        reg = reg.strip() if isinstance(reg, str) and reg.strip() else None
        if reg is None: st["region_unstated"] += 1
        st["on_demand_valid"] += 1
        groups.setdefault((gpu.strip(), n), []).append((p, reg or "", i, o, reg))
    rows = []
    for (gpu, n), offs in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        p, _, i, o, reg = min(offs, key=lambda t: (t[0], t[1], t[2]))
        regions = sorted({t[4] for t in offs if t[4]})
        fam = _RC_VRAM.sub("", gpu); fam = RUNCRATE_NAMES.get(fam, fam)
        vram = o.get("vram_gb") if isinstance(o.get("vram_gb"), int) and not isinstance(o.get("vram_gb"), bool) and o["vram_gb"] > 0 else None
        # Evidence quote as text with the price written as a $ amount (T41-01 reads dollar amounts out of evidence.quote). Every value is the offer's own,
        # copied verbatim: gpu, gpu_count, region, pricing, price_per_gpu_hour. A missing region is written "not stated", never guessed.
        quote = (f"Runcrate offers[]: {o['gpu']} {n}x, region {reg if reg else 'not stated'}, on_demand, ${p}/GPU-hr")[:200]
        cc = o.get("country_code") if isinstance(o.get("country_code"), str) else None
        rows.append(row("Runcrate", fam, None, vram, f"On-demand instance ({n}x GPU)", p, "offers[].price_per_gpu_hour (pricing=on_demand)",
                        f"{RUNCRATE_URL} offers[{i}] pricing=on_demand" + (f" country_code={cc}" if cc else "")
                        + f"; lowest of {len(offs)} on-demand offer(s) for this gpu and gpu_count"
                        + ("; ties broken by region name (alphabetical), then feed position" if sum(1 for t in offs if t[0] == p) > 1 else "")
                        + ("; min_gpus = gpu_count is an inference: the feed lists this fixed-size configuration, it does not state a minimum rental size" if n > 1 else "")
                        + f"; payload sha256 {sha[:16]}; feed fetched_at {raw_at}", ts,
                        src="public no-auth API", region=reg or "all", gpu_count=n, **({"whole_server_only": True} if n > 1 else {}), price_quote=quote, verified_at=seen_at, checked_at=seen_at,
                        offer_index=i, listed_offer_count=len(offs), listed_regions=regions, payload_sha256=sha, payload_fetched_at=raw_at, country_code=cc,
                        availability_note="in_stock not asserted: the offers[] feed carries no stock field"))
    st["groups"] = len(rows)
    return rows, st
def runcrate():
    payload = c.get(RUNCRATE_URL)
    rows, st = runcrate_rows(payload, c.NOW())
    print(f"wider-gpu: Runcrate offers[] {st['offers']}: {st['on_demand_valid']} valid on-demand offers -> {len(rows)} rows (lowest per gpu and gpu_count); skipped not_on_demand={st['not_on_demand']} invalid={st['invalid']} region_unstated={st['region_unstated']}", file=sys.stderr)
    if not rows: raise ValueError("Runcrate feed has no usable on-demand offers")   # a source that yields nothing is a failed source, never a silent empty success
    return rows

# ---- EverXCloud: offers[] of the public pricing.json feed, in-stock listed full_gpu rows only (SDPE-59, Bjorn 2026-12-24) ----
# EverXCloud publishes https://everxcloud.ai/pricing.json with top-level updated_at, currency="USD", unit="per GPU per hour", and offers[].
# Each offer has a stable unique offer_id, kind ("full_gpu" vs "gpu_share" MIG/shared slices), availability ("in_stock" vs "out_of_stock"),
# price_basis ("listed" vs indicative), tier ("marketplace" vs "premium"), and pricing_type ("on-demand" vs "spot").
# Rules:
# - Only availability == "in_stock", kind == "full_gpu" (rental_type == "dedicated_gpu"), and price_basis == "listed" are emitted.
#   Out-of-stock rows carry historical last_listed_at prices and gpu_share rows are fractional slices; neither is published as a live full-GPU rate.
# - marketplace and premium price spaces are never merged, and on-demand and spot are never merged (distinct tier labels).
# - For each (model, vram_gb, tier, pricing_type) group, the cheapest in-stock offer is selected (ties: region name, then offer_id, then feed position);
#   listed_offer_count and listed_regions record the group size without averaging or blending prices.
# - verified_at/checked_at are the feed's OWN updated_at (never later than our read, never older than EVERXCLOUD_MAX_PAYLOAD_AGE_H, never invented).
# - Unstated regions ("Premium (location on request)", "Location not disclosed", blank/null) map to "all" (importer writes "unknown").
EVERXCLOUD_URL = PAGES["EverXCloud"]
EVERXCLOUD_MAX_PAYLOAD_AGE_H = 2
EVERXCLOUD_NAMES = {"RTX PRO 6000 Blackwell": "RTX PRO 6000"}  # explicit alias to match repo vendor files; verbatim model stays in price_quote
EVERXCLOUD_TIERS = {
    ("marketplace", "on-demand"): "On-demand (Marketplace)",
    ("marketplace", "spot"): "Spot (Marketplace)",
    ("premium", "on-demand"): "On-demand (Premium)",
    ("premium", "spot"): "Spot (Premium)",
}
EVERXCLOUD_UNSTATED_REGIONS = {"", "location not disclosed", "premium (location on request)"}
def _everxcloud_time(payload, now):
    raw = payload.get("updated_at")
    try:
        t = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if t.tzinfo is None: raise ValueError("no zone")
    except (TypeError, ValueError): raise ValueError("EverXCloud feed updated_at missing or unparseable (no check time is invented)")
    t = t.astimezone(timezone.utc)
    if t > now: raise ValueError("EverXCloud feed updated_at is in the future (not evidence)")
    if (now - t).total_seconds() > EVERXCLOUD_MAX_PAYLOAD_AGE_H * 3600: raise ValueError(f"EverXCloud feed updated_at {raw} is older than {EVERXCLOUD_MAX_PAYLOAD_AGE_H}h")
    return t.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"), str(raw)
def everxcloud_rows(payload, ts, now=None):
    """payload = parsed feed. -> (rows, stats). Raises ValueError for a structurally unusable feed. Pure: no network, no clock besides now."""
    now = now or datetime.now(timezone.utc)
    if not isinstance(payload, dict) or not isinstance(payload.get("offers"), list): raise ValueError("EverXCloud feed has no offers[] list")
    cur = payload.get("currency")
    if cur is not None and cur != "USD": raise ValueError(f"EverXCloud feed currency {cur!r} is not USD")
    seen_at, raw_at = _everxcloud_time(payload, now)
    sha = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    st = {"offers": len(payload["offers"]), "not_in_stock": 0, "not_full_gpu": 0, "not_listed": 0, "invalid": 0, "region_unstated": 0, "valid": 0, "groups": 0}
    groups = {}
    for i, o in enumerate(payload["offers"]):
        if not isinstance(o, dict): st["invalid"] += 1; continue
        if o.get("availability") != "in_stock": st["not_in_stock"] += 1; continue
        if o.get("kind") != "full_gpu" or o.get("rental_type") not in (None, "dedicated_gpu"): st["not_full_gpu"] += 1; continue
        if o.get("price_basis") != "listed": st["not_listed"] += 1; continue
        oid, model = o.get("offer_id"), o.get("model")
        tier_key = o.get("tier")
        raw_ptype = o.get("pricing_type")
        ptype = raw_ptype if raw_ptype is not None else payload.get("pricing_type")
        rmode = o.get("rental_mode")
        p = o.get("price_usd_per_gpu_hour")
        vram_raw = o.get("vram_gb")
        vram = vram_raw if isinstance(vram_raw, int) and not isinstance(vram_raw, bool) and vram_raw > 0 else None
        # SDPE-69: never allow spot/interruptible offers into on-demand rows (or contradictory mode/id pairs).
        oid_l = oid.strip().lower() if isinstance(oid, str) else ""
        mode_conflict = (
            (ptype == "on-demand" and ((rmode is not None and rmode != "on-demand") or oid_l.endswith("-spot")))
            or (ptype == "spot" and rmode is not None and rmode not in ("interruptible", "spot"))
        )
        if (not oid_l or not isinstance(model, str) or not model.strip()
                or (tier_key, ptype) not in EVERXCLOUD_TIERS
                or mode_conflict
                or isinstance(p, bool) or not isinstance(p, (int, float)) or not p > 0):
            st["invalid"] += 1; continue
        raw_reg = o.get("region").strip() if isinstance(o.get("region"), str) and o.get("region").strip() else None
        norm_reg = None if (raw_reg is None or raw_reg.lower() in EVERXCLOUD_UNSTATED_REGIONS) else raw_reg
        if norm_reg is None: st["region_unstated"] += 1
        st["valid"] += 1
        groups.setdefault((model.strip(), vram, tier_key, ptype), []).append((p, norm_reg or "", oid.strip(), i, o, norm_reg, raw_reg))
    rows = []
    for (model_s, vram, tier_key, ptype), offs in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0, kv[0][2], kv[0][3])):
        p, _, oid, i, o, norm_reg, raw_reg = min(offs, key=lambda t: (t[0], t[1], t[2], t[3]))
        regions = sorted({t[5] for t in offs if t[5]})
        fam = EVERXCLOUD_NAMES.get(model_s, model_s)
        tier_label = EVERXCLOUD_TIERS[(tier_key, ptype)]
        cc = o.get("country") if isinstance(o.get("country"), str) and o.get("country").strip() else None
        offer_url = o.get("url") if isinstance(o.get("url"), str) and o.get("url").startswith("https://") else None
        quote = (f"EverXCloud offers[]: {oid} | {model_s} ({tier_key}, {ptype}, {raw_reg or 'not stated'}), $" + f"{p}/GPU-hr")[:200]
        detail = (f"{EVERXCLOUD_URL} offer_id={oid} offers[{i}] tier={tier_key} pricing_type={ptype} availability=in_stock price_basis=listed"
                  + (f" country={cc}" if cc else "")
                  + f"; lowest of {len(offs)} in-stock offer(s) for this model, tier and pricing_type"
                  + ("; ties broken by region name (alphabetical), then offer_id, then feed position" if sum(1 for t in offs if t[0] == p) > 1 else "")
                  + f"; payload sha256 {sha[:16]}; feed updated_at {raw_at}")
        ex_node = {}
        if isinstance(oid, str) and oid.strip():
            ex_node = {"offer_id_kind": "offer", "offer_id_source": "offers[].offer_id"}
        rows.append(row("EverXCloud", fam, None, vram, tier_label, p,
                        "offers[].price_usd_per_gpu_hour (availability=in_stock, kind=full_gpu, price_basis=listed)",
                        detail, ts, src="public no-auth API", region=norm_reg or "all", gpu_count=1,
                        price_quote=quote, verified_at=seen_at, checked_at=seen_at,
                        offer_id=oid, offer_index=i, offer_url=offer_url, tier_key=tier_key, pricing_type=ptype,
                        listed_offer_count=len(offs), listed_regions=regions, payload_sha256=sha, payload_updated_at=raw_at,
                        country_code=cc, vendor_availability="in_stock", availability_note="in_stock not asserted: no two-read region confirmation in this batch (vendor pricing.json reports availability=in_stock)",
                        **ex_node))
    st["groups"] = len(rows)
    return rows, st
def everxcloud():
    payload = c.get(EVERXCLOUD_URL)
    rows, st = everxcloud_rows(payload, c.NOW())
    print(f"wider-gpu: EverXCloud offers[] {st['offers']}: {st['valid']} valid in-stock full_gpu offers -> {len(rows)} rows; skipped not_in_stock={st['not_in_stock']} not_full_gpu={st['not_full_gpu']} not_listed={st['not_listed']} invalid={st['invalid']} region_unstated={st['region_unstated']}", file=sys.stderr)
    if not rows: raise ValueError("EverXCloud feed has no usable in-stock full_gpu offers")
    return rows

def is_live_dupe(r): return (r["vendor"], r["gpu_model"], r["vram_gb"], r["tier"]) in LIVE_DUPES
def counts(rows):
    pub = [r for r in rows if r["price_usd_hr"] is not None and not r.get("feed_status")]
    return {"total_rows": len(rows), "publishable_rows": len(pub), "stock_only_rows": sum(1 for r in rows if r["price_usd_hr"] is None and not r.get("feed_status")),
            "held_rows": sum(1 for r in rows if r.get("feed_status"))}

def node_id_coverage(rows):
    """Per-vendor machine node_id and separate offer_id coverage over wider-gpu rows (additive P149 summary)."""
    by_vendor = {}
    by_kind = defaultdict(int)
    tot_nid = 0
    tot_lo = 0
    tot_oid = 0
    for r in rows or ():
        v = r.get("vendor") or "unknown"
        entry = by_vendor.setdefault(v, {"rows_with_node_id": 0, "rows_with_offer_id": 0, "rows_with_lowest_offer_node_id": 0, "total_rows": 0})
        entry["total_rows"] += 1
        nid = r.get("node_id")
        if isinstance(nid, str) and nid.strip() and v != "EverXCloud" and r.get("node_id_kind") in (None, "machine"):
            entry["rows_with_node_id"] += 1
            tot_nid += 1
            by_kind[r.get("node_id_kind") or "unspecified"] += 1
        oid = r.get("offer_id")
        if isinstance(oid, str) and oid.strip():
            entry["rows_with_offer_id"] += 1
            tot_oid += 1
        lon = r.get("lowest_offer_node_id")
        if isinstance(lon, str) and lon.strip():
            entry["rows_with_lowest_offer_node_id"] += 1
            tot_lo += 1
    return {
        "rows_with_node_id": tot_nid,
        "rows_with_offer_id": tot_oid,
        "rows_with_lowest_offer_node_id": tot_lo,
        "total_rows": len(rows or ()),
        "by_kind": dict(sorted(by_kind.items())),
        "by_vendor": dict(sorted(by_vendor.items())),
    }

def format_node_id_coverage(cov):
    """One-line human-readable per-pull node_id coverage summary."""
    parts = []
    offer_parts = []
    for v, s in sorted((cov.get("by_vendor") or {}).items()):
        extra = f" (+{s['rows_with_lowest_offer_node_id']} lowest_offer_node_id)" if s.get("rows_with_lowest_offer_node_id") else ""
        parts.append(f"{v}={s['rows_with_node_id']}/{s['total_rows']}{extra}")
        offer_parts.append(f"{v}={s.get('rows_with_offer_id', 0)}/{s['total_rows']}")
    return (
        f"node_id coverage (machine): {cov['rows_with_node_id']}/{cov['total_rows']} rows"
        + (f" (+{cov['rows_with_lowest_offer_node_id']} lowest_offer_node_id)" if cov.get("rows_with_lowest_offer_node_id") else "")
        + (f" [{', '.join(parts)}]" if parts else "")
        + f"; offer_id coverage: {cov.get('rows_with_offer_id', 0)}/{cov['total_rows']} rows"
        + (f" [{', '.join(offer_parts)}]" if offer_parts else "")
    )

# ---- per-vendor isolation: failed source -> its last-good rows, original timestamps, marked held ----
KEEP_CEILING_H = min(36, 168)  # 36h = scripts/import_scout_wider.py MAX_AGE (prices refresh daily); 168h = the hard 7-day cap. Never raise either.
KEEP_FROM = [None]             # out dir to read the last good file from; set by main() (collect() keeps its one-argument signature)
SRC_VENDOR = {"Oblivus listed": "Oblivus"}  # source name -> row["vendor"] (every other source is named after its vendor)
_DATED = re.compile(r"wider_gpu_prices_\d{8}T\d{6}Z(_PARTIAL)?\.json")  # good dated snapshots; _FAILED / REJECTED / SKIPPED never match
def src_owns(src, r):
    """Which previous rows a failed source is responsible for. Oblivus has two sources: stock rows (availability page) and listed-price rows (pricing page)."""
    v = SRC_VENDOR.get(src, src)
    if not isinstance(r, dict) or r.get("vendor") != v: return False
    if v == "Oblivus": return (r.get("source_url") == OBL_PRICING_URL) == (src == "Oblivus listed")
    return True
def _usable(d): return isinstance(d, dict) and d.get("batch") == "wider-gpu" and isinstance(d.get("rows"), list)
def load_last_good(out):
    """-> (doc, file name) of the last good wider-GPU file: out/LATEST, else the newest good dated snapshot; (None, None) if none is usable."""
    if not out or not os.path.isdir(out): return None, None
    for n in [LATEST] + sorted((f for f in os.listdir(out) if _DATED.fullmatch(f)), reverse=True):
        try: d = json.load(open(os.path.join(out, n)))
        except (OSError, ValueError): continue
        if _usable(d): return d, n
    return None, None
def keep_for_failed(prev_rows, failed, now, ceiling_h=KEEP_CEILING_H):
    """failed = {source: error text}. -> (kept rows, {source: info}). A kept row is a deep copy of the previous row marked stale/held; its
    collected_at/verified_at/checked_at are never touched (mark_kept_stale raises if they change). A row whose original check (checked_at, else
    verified_at) is missing, older than ceiling_h, or strictly in the future of now (a future stamp is not evidence; the codebase has no clock-skew
    tolerance and the stamps come from this host's own clock) is dropped, never kept."""
    kept, info = [], {}
    for src, err in failed.items():
        n, old, no_ts, fut, stamps = 0, 0, 0, 0, []
        for r in prev_rows or []:
            if not src_owns(src, r): continue
            t = successful_check_at(r)
            if t is None: no_ts += 1; continue
            age_h = (now - t).total_seconds() / 3600
            if age_h < 0: fut += 1; continue
            if age_h > ceiling_h: old += 1; continue
            kept.append(mark_kept_stale(r, err)); n += 1; stamps.append(t)
        info[src] = {"vendor": SRC_VENDOR.get(src, src), "error": err, "kept_rows": n, "dropped_past_ceiling": old, "dropped_no_timestamp": no_ts,
                     "dropped_future_dated": fut, "oldest_original_check": min(stamps).strftime("%Y-%m-%dT%H:%M:%SZ") if stamps else None}
    return kept, info

def collect(secrets_dir="secrets"):
    rows, errs, ok_srcs, t0 = [], {}, [], time.time()
    mmo = c.feed_min_market_offers()
    srcs = [("RunPod", runpod), ("Vast.ai", lambda: vast(mmo)), ("Clore.ai", lambda: clore(mmo)), ("99Stack Cloud", stack99), ("Oblivus", oblivus), ("Oblivus listed", oblivus_listed),
            ("Verda", lambda: verda(os.path.join(secrets_dir, "verda.env"))), ("Runcrate", runcrate), ("EverXCloud", everxcloud)]
    lam_env = os.path.join(secrets_dir, "lambda.env")
    if not DROP_LIVE_DUPES or os.path.isfile(lam_env):  # SDPE-63: read Lambda for the non-duplicate LAMBDA_EXTRA_SKUS
        srcs.append(("Lambda", lambda: lambda_(lam_env)))
    for name, fn in srcs:
        try: rows += fn(); ok_srcs.append(name)
        except Exception as ex: errs[name] = type(ex).__name__ + ": " + str(ex)[:160]
    dropped = [r for r in rows if DROP_LIVE_DUPES and is_live_dupe(r)]
    rows = [r for r in rows if r not in dropped]
    kept, kept_map, prev_name, partial = [], {}, None, False
    if errs and ok_srcs and rows:  # some source failed, others delivered fresh rows: isolate the failures. No fresh rows / every source failed -> old reject path
        prev, prev_name = load_last_good(KEEP_FROM[0])
        kept, kept_map = keep_for_failed((prev or {}).get("rows"), errs, datetime.now(timezone.utc))
        for v in kept_map.values(): v["kept_from"] = prev_name
        rows, partial = rows + kept, True
    for r in rows:
        if not r.get("source_url", "").startswith("https://") or "?" in r["source_url"] or not r.get("verified_at"): raise AssertionError(r)
    return {"version": "3.2", "batch": "wider-gpu", "collected_at": c.NOW(), "errors": errs, "family_scope": list(FAMILY_SCOPE),
            "settings": {"VRAM_MODE": VRAM_MODE, "NAME_MODE": NAME_MODE, "DROP_LIVE_DUPES": DROP_LIVE_DUPES},
            "meta": {"feed_min_market_offers": mmo, "vast_hold_counts": "distinct machine_id", "run_seconds": round(time.time() - t0, 1),
                     "dropped_live_dupes": len(dropped), "counts": counts(rows), "node_id_coverage": node_id_coverage(rows), "partial": partial, "fresh_sources": ok_srcs,
                     "failed_sources": sorted(errs), "kept_stale_vendors": kept_map, "kept_stale_rows": len(kept), "keep_ceiling_hours": KEEP_CEILING_H}, "rows": rows}

LATEST = "wider_gpu_prices_latest.json"
def move_aside(out, why):
    """Failed run or failed register: the latest file must not be pushed -> rename it aside (never deleted)."""
    p = os.path.join(out, LATEST)
    if os.path.exists(p):
        dst = os.path.join(out, f"wider_gpu_prices_REJECTED_{stamp()}.json")
        os.replace(p, dst); print(f"wider-gpu: {why}; moved {LATEST} aside -> {os.path.basename(dst)}", file=sys.stderr)

def alert_partial(doc):
    """One ALERT line per failed source plus a summary; goes to stderr -> out/cron.log via run_cycle.sh. Messages are sanitized (no secrets)."""
    m = doc["meta"]
    for src, i in m["kept_stale_vendors"].items():
        print(f"wider-gpu: ALERT source failed: {src} ({sanitize_probe_message(i['error'])}); its rows are HELD, not refreshed: kept {i['kept_rows']} last-good row(s) "
              f"with original timestamps (oldest check {i['oldest_original_check']}) from {i['kept_from']}, dropped {i['dropped_past_ceiling']} past the "
              f"{m['keep_ceiling_hours']}h ceiling and {i['dropped_no_timestamp']} without a check time, {i['dropped_future_dated']} future-dated", file=sys.stderr)
    print(f"wider-gpu: PARTIAL run: failed {m['failed_sources']}; fresh {m['fresh_sources']}; published fresh rows + {m['kept_stale_rows']} held row(s)", file=sys.stderr)

def main(out="out", secrets=None):
    KEEP_FROM[0] = out
    try: doc = collect(secrets or os.environ.get("WGPU_SECRETS_DIR", "secrets"))
    except Exception as ex: move_aside(out, f"run failed ({type(ex).__name__})"); return 1
    finally: KEEP_FROM[0] = None
    os.makedirs(out, exist_ok=True)
    stamp = doc["collected_at"].replace("-", "").replace(":", "")
    partial = bool(doc["errors"]) and bool((doc.get("meta") or {}).get("partial"))  # only collect() sets partial (>= 1 source delivered rows)
    suffix = "" if not doc["errors"] else "_PARTIAL" if partial else "_FAILED"
    json.dump(doc, open(f"{out}/wider_gpu_prices_{stamp}{suffix}.json", "w"), indent=1)
    if doc["errors"] and not partial:
        move_aside(out, f"run failed {sorted(doc['errors'])}"); return 1
    tmp = f"{out}/.{LATEST}.tmp"; json.dump(doc, open(tmp, "w"), indent=1); os.replace(tmp, f"{out}/{LATEST}")
    try:
        import scout_io
        scout_io.register_optional(LATEST, out)
    except Exception as ex:
        move_aside(out, f"register failed ({type(ex).__name__})"); return 1
    if partial: alert_partial(doc)
    print(len(doc["rows"]), "rows", doc["meta"]["counts"], "in", doc["meta"]["run_seconds"], "s")
    print("wider-gpu:", format_node_id_coverage(doc["meta"]["node_id_coverage"]))
    return 0

if __name__ == "__main__": sys.exit(main())
