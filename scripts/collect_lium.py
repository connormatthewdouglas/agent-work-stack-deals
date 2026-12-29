#!/usr/bin/env python3
"""T62 Lium collector (spec: Pax spec-t62-lium-collector-2026-11-02, Brain #279/#112).

Source of truth: GET https://lium.io/api/public/v1/nodes (keyless). pricing.json aggregates (reference/min/max) are
NEVER read as prices (A1): this module does not fetch pricing.json at all.
Derivation per spec section 3: keep nodes with available_now and available_gpu_count > 0, map gpu_model through an
explicit alias table (no fuzzy matching; unmatched strings are quarantined and reported, A6), group by (model, tier);
row price = min price_per_gpu_hour, stock = sum available_gpu_count; the winning node supplies min rental size,
location, rent_url and last_verified_at. Spot, secure and flex stay separate rows (A5). Flex is on-demand (the provider
cannot reclaim it) but may move to other GPUs of the same model and count with a short break, so its label says so.
Each row also carries listing_url, the human rent page for the "Direct link": Lium's live filtered search URL for the
row's Lium gpu_model and the row's GPU count (SDPE-84; Lium asked for this because per-node browse-pods/<id> pages go
stale once that node is rented). The node's rent_url is kept verbatim as captured evidence. source_url and
evidence.source_url stay the nodes API (provenance). A model/tier with no available node
keeps its record but withdraws the price behind a stale hold (A9 flicker; never republished as live). Payload age is
computed from generated_at, not the vendor flag; older than MAX_AGE_MIN -> nothing is written (A7).
Writes data/gpu_pricing/lium.json (a new vendor file; quotes are built from the captured payload values only).
Usage: collect_lium.py [--file nodes.json] [--dry-run]
"""
from __future__ import annotations

import json
import re
import sys
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "data" / "gpu_pricing" / "lium.json"
NODES_URL = "https://lium.io/api/public/v1/nodes"
UA = "Mozilla/5.0 (compatible; LanternWorksPriceCheck/1.1; +https://github.com/connormatthewdouglas/agent-work-stack-deals)"
MAX_AGE_MIN = 60
# nodes gpu_model -> (feed gpu, canonical vram_gb, form_factor). NVL strings map only to NVL rows (A3).
ALIASES = {
    "H100 80GB HBM3": ("H100 SXM", 80, "SXM"),
    "H100 PCIe": ("H100 PCIe", 80, "PCIe"),
    "H100 NVL": ("H100 NVL", 94, "NVL"),
    "H200": ("H200", 141, None),
    "H200 NVL": ("H200 NVL", 141, "NVL"),
    "A100-SXM4-80GB": ("A100 SXM", 80, "SXM"),
    "B200": ("B200", 180, None),
    "B300 SXM6 AC": ("B300", 288, None),
    "L40": ("L40", 48, None),
    "L40S": ("L40S", 48, None),
    "RTX 3090": ("RTX 3090", 24, None),
    "RTX 4090": ("RTX 4090", 24, None),
    "RTX 5090": ("RTX 5090", 32, None),
    "RTX A6000": ("RTX A6000", 48, None),
    "RTX 6000 Ada Generation": ("RTX 6000 Ada", 48, None),
    "RTX PRO 6000 Blackwell Server Edition": ("RTX PRO 6000 Server", 96, None),
    # SDPE-84 (Lium Support 2026-12-27): exact feed strings. Workstation and Max-Q keep the GPU names other vendors
    # already publish ("RTX PRO 6000 Workstation" / "RTX PRO 6000 Max-Q"), so they stay distinct rows with distinct
    # rate_ids and list on the RTX PRO 6000 pages. "A100 80GB PCIe" is A100 PCIe (form PCIe), never A100 SXM.
    "RTX PRO 6000 Blackwell Workstation Edition": ("RTX PRO 6000 Workstation", 96, None),
    "RTX PRO 6000 Blackwell Max-Q Workstation Edition": ("RTX PRO 6000 Max-Q", 96, None),
    "RTX PRO 4500 Blackwell": ("RTX PRO 4500", 32, None),
    "RTX A4000": ("RTX A4000", 16, None),
    "A100 80GB PCIe": ("A100 PCIe", 80, "PCIe"),
}
# SDPE-83: Lium docs (https://docs.lium.io/developers/partners, "Price tiers"): flex is "On-demand: the provider cannot
# reclaim the node, but it may move to other GPUs of the same model and count, with a short break." The label names the
# tier and that caveat; it never calls flex secure.
FLEX_CAVEAT = "may move to other GPUs of the same model and count, with a short break"
TIERS = {"secure": "Marketplace secure node",
         "spot": "Marketplace spot node (interruptible)",
         "flex": f"Marketplace flex node (on-demand; provider cannot reclaim it; {FLEX_CAVEAT})"}
# P78 (Brain #1382): beside the cheapest per-GPU node, carry the node with the lowest MINIMUM BILL
# (price_per_gpu_hour x min_rentable_gpu_count) when it is a different node. Its own tier label keeps it a separate row.
LOWMIN_TIERS = {"secure": "Marketplace secure node (lowest minimum bill)",
                "spot": "Marketplace spot node (interruptible; lowest minimum bill)",
                "flex": f"Marketplace flex node (on-demand; provider cannot reclaim it; {FLEX_CAVEAT}; lowest minimum bill)"}
# SDPE-84: Lium publishes egress, storage and billing terms (docs updated Dec 25, 2026). Wording quotes those pages.
# Egress: the Volumes page prices only network-volume reads/downloads; the Billing "What is charged" table lists only
# the pod hourly price, volumes and backups. Lium Support (Dec 27, 2026) states the pod's own traffic is not billed.
BILLING_DOCS = "https://docs.lium.io/pod-users/billing"
VOLUMES_DOCS = "https://docs.lium.io/pod-users/volumes"
EXTRAS = {
    "egress": {"status": "published", "source_url": VOLUMES_DOCS,
               "text": ("Network volume (mounted at /mnt): \"Egress: every read from /mnt and every download is billed per GB "
                        "at what AWS charges Lium. Writes are free.\" (Volumes docs). The pod's own traffic is not listed as a "
                        "charge: the Billing \"What is charged\" table lists only the pod hourly price, volumes and backups "
                        f"({BILLING_DOCS}).")},
    "storage": {"status": "published", "source_url": VOLUMES_DOCS,
                "text": ("Pricing page FAQ, \"Do the prices include storage or a platform fee?\": \"The price is per GPU-hour, local disk "
                         "included\" (https://lium.io/pricing). Optional network volumes: \"Storage: $0.00005 per GB-hour "
                         "(about $0.036 per GB-month) of data stored, also while detached.\" (Volumes docs).")},
}
BILLING_NOTE = (" Billing: \"Pods are billed per second at their hourly price in USD, with no minimum.\" "
                f"({BILLING_DOCS}).")
BILLING_GRANULARITY = "per-second"
LIUM_RECEIPT_PREFIX = "lium-collect"


def new_check_request_id(started: datetime | None = None) -> str:
    """P103 per-attempt price-check receipt id: lium-collect-<YYYYMMDDTHHMMSSZ>-<8 hex>."""
    t = (started or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return f"{LIUM_RECEIPT_PREFIX}-{t.strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"



def _node_id_of(value):
    """Nodes API `id`, stripped; whitespace-only or missing becomes None. Never parsed from rent_url."""
    if value is None:
        return None
    return str(value).strip() or None

# SDPE-83: human-facing rent links. Lium docs list the nodes feed's per-node rent_url as the link for a rentable node.
# Live feed (2026-12-26): every node carries rent_url = https://lium.io/browse-pods/<node id>, no query string.
# SDPE-84 (Lium Support 2026-12-27): those per-node pages go stale ("currently rented out") once the node is rented,
# so listing_url is now Lium's live filtered search URL, which always lists free machines, cheapest first.
RENT_URL_RE = re.compile(r"^https://lium\.io/browse-pods/[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
RENT_PAGE = "https://lium.io/"
LISTING_UTM = (("utm_source", "lanternworks"), ("utm_medium", "listing"))
# Our canonical GPU name -> the gpu= value Lium uses (pricing.json model names). Only used for the fallback rent page.
RENT_PAGE_GPU = {
    "H100 SXM": "H100 80GB HBM3", "H100 PCIe": "H100 PCIe", "H100 NVL": "H100 NVL",
    "H200": "H200", "H200 NVL": "H200 NVL", "A100 SXM": "A100-SXM4-80GB", "B200": "B200", "B300": "B300",
    "L40": "L40", "L40S": "L40S", "RTX 3090": "RTX 3090", "RTX 4090": "RTX 4090", "RTX 5090": "RTX 5090",
    "RTX A6000": "RTX A6000", "RTX 6000 Ada": "RTX 6000 Ada Generation",
    "RTX PRO 6000 Server": "RTX PRO 6000 Blackwell Server Edition",
    "RTX PRO 6000 Workstation": "RTX PRO 6000 Blackwell Workstation Edition",
    "RTX PRO 6000 Max-Q": "RTX PRO 6000 Blackwell Max-Q Workstation Edition",
    "RTX PRO 4500": "RTX PRO 4500 Blackwell",
    "RTX A4000": "RTX A4000",
    "A100 PCIe": "A100 80GB PCIe",
}


def valid_rent_url(value) -> str | None:
    """The node's rent_url verbatim when it is a clean https://lium.io/browse-pods/<id> URL, else None."""
    if not isinstance(value, str):
        return None
    v = value.strip()
    return v if RENT_URL_RE.match(v) else None


def _count(v) -> int | None:
    """A known GPU count (>= 1), else None."""
    if isinstance(v, bool):
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n >= 1 and (isinstance(v, int) or str(v).strip() == str(n)) else None


def row_gpu_count(r: dict) -> int | None:
    """The GPU count a Lium row is sold at: gpu_count / min_gpus (whole-node rows), else min_rentable_gpu_count."""
    for k in ("gpu_count", "min_gpus", "min_rentable_gpu_count"):
        n = _count(r.get(k))
        if n is not None:
            return n
    return None


def search_url(gpu: str, lium_model: str | None = None, gpu_count=None) -> str:
    """Lium live filtered search for this row's Lium gpu_model (never the JSON feed, never a per-node page).
    gpu_count is included when the row's count is known and omitted only when it is genuinely unknown."""
    name = lium_model or RENT_PAGE_GPU.get(gpu) or gpu
    q = [("gpu", name)]
    n = _count(gpu_count)
    if n is not None:
        q.append(("gpu_count", str(n)))
    q += [("price_mode", "gpu"), ("sort", "price"), *LISTING_UTM]
    return RENT_PAGE + "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)


def fallback_rent_page(gpu: str, lium_model: str | None = None, gpu_count=None) -> str:
    """Kept name (SDPE-83 fallback rent page); now the filtered search URL."""
    return search_url(gpu, lium_model, gpu_count)


def listing_url_for(rent_url, gpu: str, lium_model: str | None = None, gpu_count=None) -> str:
    """SDPE-84: always the live filtered search URL. rent_url is accepted for call compatibility and kept on the
    row as captured evidence, but per-node browse-pods pages are no longer used as the Direct link."""
    del rent_url
    return search_url(gpu, lium_model, gpu_count)


def fetch() -> dict:
    req = urllib.request.Request(NODES_URL, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def _iso(s: str) -> str:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc).replace(microsecond=0).isoformat()


def min_rentable(n: dict) -> int:
    return max(1, int(n.get("min_rentable_gpu_count") or 1))


def min_bill(n: dict) -> float:
    return round(n["price_per_gpu_hour"] * min_rentable(n), 4)


def lowest_min_bill_node(ns: list[dict]) -> dict | None:
    """The rentable-now node with the lowest minimum bill, only when it differs from (and undercuts) the cheapest
    per-GPU node ns[0]. A node must have at least min_rentable_gpu_count GPUs free to count as rentable."""
    ok = [n for n in ns if n["available_gpu_count"] >= min_rentable(n)]
    if not ok:
        return None
    c = min(ok, key=lambda n: (min_bill(n), n["price_per_gpu_hour"], -n["available_gpu_count"]))
    return c if c is not ns[0] and min_bill(c) < min_bill(ns[0]) else None


def derive(payload: dict) -> tuple[dict, list[str]]:
    """{(gpu, tier): group} from one nodes snapshot, plus quarantined (unmatched) gpu_model strings."""
    groups, unmatched = {}, set()
    for n in payload.get("nodes") or []:
        if not (n.get("available_now") is True and (n.get("available_gpu_count") or 0) > 0):
            continue
        if n.get("tier") not in TIERS or not isinstance(n.get("price_per_gpu_hour"), (int, float)) or n["price_per_gpu_hour"] <= 0:
            continue
        a = ALIASES.get(n.get("gpu_model"))
        if a is None:
            unmatched.add(str(n.get("gpu_model")))
            continue
        g = groups.setdefault((a[0], n["tier"]), {"alias": a, "nodes": []})
        g["nodes"].append(n)
    for g in groups.values():
        ns = sorted(g["nodes"], key=lambda n: (n["price_per_gpu_hour"], -n["available_gpu_count"]))
        g["best"], g["stock"], g["node_count"] = ns[0], sum(n["available_gpu_count"] for n in ns), len(ns)
        g["lowmin"] = lowest_min_bill_node(ns)
    return groups, sorted(unmatched)


def build(payload: dict, old: dict | None, now: datetime) -> tuple[dict, list[str]]:
    gen = _iso(payload["generated_at"])
    age = now - datetime.fromisoformat(gen)
    if age > timedelta(minutes=MAX_AGE_MIN):
        raise SystemExit(f"refused: nodes snapshot generated_at {gen} is {int(age.total_seconds() // 60)} min old (> {MAX_AGE_MIN})")
    req_id = new_check_request_id(datetime.fromisoformat(gen))
    groups, unmatched = derive(payload)
    seen = {}  # model-level VRAM notes = the same note on rows from >= 2 vendor files
    for f in sorted(PATH.parent.glob("*.json")):
        if f != PATH:
            for x in json.loads(f.read_text()).get("records") or []:
                if x.get("vram_note"):
                    seen.setdefault((x["gpu"], x["vram_gb"], x["vram_note"]), set()).add(f.name)
    notes = {(g, v): n for (g, v, n), fs in seen.items() if len(fs) >= 2}
    log = [f"generated_at {gen}; {len(payload.get('nodes') or [])} nodes; {len(groups)} model/tier rows"]
    if unmatched:
        log.append("QUARANTINED (not in alias map, not published): " + ", ".join(unmatched))
    recs = {}
    for (gpu, tier), g in groups.items():
        b, (fg, vram, ff) = g["best"], g["alias"]
        p, mg = b["price_per_gpu_hour"], int(b.get("min_rentable_gpu_count") or 1)
        loc = ", ".join(x for x in (b.get("city"), b.get("country")) if x)
        q = (f"Lium nodes API {gen}: {g['node_count']} available {b['gpu_model']} {tier} nodes, {g['stock']} GPUs free; "
             f"lowest price_per_gpu_hour ${p:g} "
             # multi-GPU rows record the whole-node price, so the quote states it (check_gpu_changes needs the recorded price)
             + (f"(min {mg} GPUs = ${round(p * mg, 4):g}/hr, {loc})" if mg > 1 else f"(min rental {mg} GPU, {loc})"))
        if len(q) > 200 and loc:  # core.gpu.MAX_QUOTE: the location is the only optional part of the quote
            q = q.replace(f", {loc})", ")")
        r = {"vendor": "Lium", "gpu": fg, "vram_gb": vram, "price_usd": p, "billing_unit": "hourly", "hourly_usd": p,
             "interruptible": tier == "spot", "tier": TIERS[tier], "form_factor": ff,
             "quote": q, "source_url": NODES_URL, "checked_at": gen, "verified_at": gen,
             "check_request_id": req_id,
             "price_basis": "lowest price_per_gpu_hour among available nodes in the public nodes feed (never pricing.json reference prices)",
             "lium_model": b["gpu_model"], "node_memory_gb": b.get("gpu_memory_gb"), "rent_url": b.get("rent_url"),
             "listing_url": listing_url_for(b.get("rent_url"), fg, b.get("gpu_model"), mg),
             "node_verified_at": b.get("last_verified_at"), "available_nodes": g["node_count"],
             "availability": {"in_stock": True, "checked_at": gen, "source": NODES_URL, "same_capture_as_price": True,
                              "stock_level": f"{g['stock']} GPUs free on {g['node_count']} nodes",
                              "note": f"Lium public nodes API: {g['stock']} available GPUs ({tier} tier)"},
             "evidence": {"source_url": NODES_URL, "quote": q, "checked_at": gen}}
        r.update(min_rentable_gpu_count=mg, min_rentable_read_at=gen)  # P78: configured minimum + its read time on every row
        # P81/P149: winning node's vendor-native id (nodes API `id`); never invented from rent_url
        nid = _node_id_of(b.get("id"))
        r.update(node_id=nid,
                 collection_presence="present")
        if nid:
            r.update(node_id_kind="machine", node_id_source="nodes[].id")
        if mg > 1:  # whole-node ask (A8): sold only as mg GPUs -> server price, per-GPU rate unchanged (T41-09)
            r.update(min_gpus=mg, gpu_count=mg, price_usd=round(p * mg, 4), server_hourly_usd=round(p * mg, 4))
        if notes.get((fg, vram)):  # shared model-level VRAM note (same wording as every other vendor's row)
            r["vram_note"] = notes[(fg, vram)]
        if b.get("gpu_memory_gb") and abs(b["gpu_memory_gb"] - vram) > 2:
            log.append(f"VRAM divergence (A10): {fg} node reports {b['gpu_memory_gb']} GB, canonical {vram} GB")
        recs[(fg, r["tier"])] = r
        log.append(f"{fg} [{tier}]: ${p:g} stock {g['stock']} min {mg}")
    for (gpu, tier), g in groups.items():  # P78: lowest-minimum-bill option beside the cheapest per-GPU row
        b = g.get("lowmin")
        if not b:
            continue
        fg, vram, ff = g["alias"]
        p, mg = b["price_per_gpu_hour"], min_rentable(b)
        loc = ", ".join(x for x in (b.get("city"), b.get("country")) if x)
        bill = round(p * mg, 4)
        q = (f"Lium nodes API {gen}: lowest minimum bill among {g['node_count']} available {b['gpu_model']} {tier} nodes: "
             f"min {mg} GPU{'s' if mg > 1 else ''} = ${bill:g}/hr (price_per_gpu_hour ${p:g}, {b['available_gpu_count']} GPUs free, {loc})")
        if len(q) > 200 and loc:
            q = q.replace(f", {loc})", ")")
        r = {"vendor": "Lium", "gpu": fg, "vram_gb": vram, "price_usd": p, "billing_unit": "hourly", "hourly_usd": p,
             "interruptible": tier == "spot", "tier": LOWMIN_TIERS[tier], "form_factor": ff,
             "quote": q, "source_url": NODES_URL, "checked_at": gen, "verified_at": gen,
             "check_request_id": req_id,
             "price_basis": "lowest minimum bill (price_per_gpu_hour x min_rentable_gpu_count) among rentable nodes in the public nodes feed (never pricing.json reference prices)",
             "lium_model": b["gpu_model"], "node_memory_gb": b.get("gpu_memory_gb"), "rent_url": b.get("rent_url"),
             "listing_url": listing_url_for(b.get("rent_url"), fg, b.get("gpu_model"), mg),
             "node_verified_at": b.get("last_verified_at"), "available_nodes": 1,
             "availability": {"in_stock": True, "checked_at": gen, "source": NODES_URL, "same_capture_as_price": True,
                              "stock_level": f"{b['available_gpu_count']} GPUs free on 1 node",
                              "note": f"Lium public nodes API: {b['available_gpu_count']} available GPUs on the lowest-minimum-bill node ({tier} tier)"},
             "evidence": {"source_url": NODES_URL, "quote": q, "checked_at": gen},
             "min_rentable_gpu_count": mg, "min_rentable_read_at": gen,
             "node_id": _node_id_of(b.get("id")),
             "collection_presence": "present"}
        if r["node_id"]:
            r.update(node_id_kind="machine", node_id_source="nodes[].id")
        if mg > 1:
            r.update(min_gpus=mg, gpu_count=mg, price_usd=bill, server_hourly_usd=bill)
        if notes.get((fg, vram)):
            r["vram_note"] = notes[(fg, vram)]
        recs[(fg, r["tier"])] = r
        log.append(f"{fg} [{tier}] lowest minimum bill: ${p:g} x min {mg} = ${bill:g}/hr (cheapest per-GPU row stays)")
    low_labels = set(LOWMIN_TIERS.values())
    base_of = {LOWMIN_TIERS[k]: TIERS[k] for k in LOWMIN_TIERS}
    # SDPE-83: consumers that key Lium rows by (gpu, interruptible) and keep the last row must still see the secure row,
    # not a flex row (flex is non-interruptible too). Non-interruptible flex rows sort before secure rows of the model.
    flex_labels = {TIERS["flex"], LOWMIN_TIERS["flex"]}
    for r in (old or {}).get("records", []):  # A9: vanished rows -> no stock, price withdrawn, never carried forward
        k = (r["gpu"], r["tier"])
        if k in recs:
            continue
        if r["tier"] in low_labels and (r["gpu"], base_of[r["tier"]]) in recs:
            continue  # P78: this model/tier is still listed but no node undercuts its minimum bill now; row dropped, not held
        # quote/evidence stay the last captured ask (evidence = last parsed price); the price itself is withdrawn
        r.pop("server_hourly_usd", None)
        r["listing_url"] = listing_url_for(r.get("rent_url"), r["gpu"], r.get("lium_model"), row_gpu_count(r))
        r.update(price_usd=None, hourly_usd=None, checked_at=gen,
                 check_request_id=req_id,
                 collection_presence="absent",  # P81: carried / not in this collection
                 availability={"in_stock": False, "checked_at": gen, "source": NODES_URL, "same_capture_as_price": True,
                               "stock_level": "0 GPUs free", "note": "No available node in the Lium public nodes feed"},
                 stale={"reason": f"no available Lium node at {gen}; price withheld until a node is listed again", "auto": True})
        recs[k] = r
        log.append(f"{r['gpu']} [{r['tier']}]: no available node, held")
    ex = {k: dict(v, checked_at=gen) for k, v in EXTRAS.items()}
    ex["interruption"] = {"status": "published", "source_url": NODES_URL, "checked_at": gen,
                          "text": ("Secure tier rows are on-demand node rentals; flex tier rows are on-demand (the provider cannot reclaim the node) "
                                  "but may move to other GPUs of the same model and count, with a short break; "
                                  "spot tier rows are interruptible capacity." + BILLING_NOTE)}
    doc = {"vendor": "Lium", "deal_id": None, "source_url": "https://lium.io/", "checked_at": gen,
           "billing_granularity": BILLING_GRANULARITY, "extras": ex,
           "manual_snapshot": {"reason": "Collected by scripts/collect_lium.py (own workflow, lium-collect.yml), not by the daily page refresh; auto-holds after 7 days without a new capture."},
           "market_note": ("Lium is a GPU marketplace (Bittensor subnet 51). Each row is the cheapest available node per model and tier "
                           "in the public nodes feed, with free-GPU stock and the minimum rental size of that node. "
                           "Where a different node has a lower minimum bill (price per GPU x minimum rentable GPUs), a second row labelled "
                           "'lowest minimum bill' is carried beside it. Lium's pricing.json reference prices are not used."),
           # Order: (gpu, base tier). Within one model/tier the lowest-minimum-bill row is written BEFORE the cheapest
           # per-GPU row, so any consumer that keys Lium rows by (gpu, interruptible) and keeps the last one still
           # sees the cheapest per-GPU row (P78 keeps that row's identity and position of last).
           "records": sorted(recs.values(), key=lambda r: (r["gpu"], bool(r.get("interruptible")),
                                                     0 if r["tier"] in flex_labels else 1,
                                                     base_of.get(r["tier"], r["tier"]), r["tier"] not in base_of))}
    priced = [x for x in doc["records"] if x.get("hourly_usd") is not None]
    priced_with_id = sum(1 for x in priced if x.get("node_id"))
    all_with_id = sum(1 for x in doc["records"] if x.get("node_id"))
    log.append(f"Lium node_id coverage: {priced_with_id}/{len(priced)} priced records ({all_with_id}/{len(doc['records'])} total records, kind=machine, source=nodes[].id)")
    return doc, log


def main() -> int:
    args = sys.argv[1:]
    payload = json.loads(Path(args[args.index("--file") + 1]).read_text()) if "--file" in args else fetch()
    old = json.loads(PATH.read_text()) if PATH.exists() else None
    doc, log = build(payload, old, datetime.now(timezone.utc))
    print("\n".join(log))
    if "--dry-run" not in args:
        PATH.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
