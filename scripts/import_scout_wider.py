"""Import Scout's wider-GPU price batch (out/wider_gpu_prices_latest.json, schema 3.2, batch "wider-gpu") into
data/gpu_pricing/<vendor>.json, merged with the existing records. Extra row keys (verified_at, batch) are tolerated.
Re-running removes every previous wider-gpu record (idempotent); curated rows are never touched. Rules: priced rows only; T4 stays unpriced;
held_below_min_offers rows skipped; TensorDock never imported; pulled vendors (core/compliance) skipped;
B300 keeps the vendor's own memory figure; rows with missing allocation/evidence are held (listed as unresolved in wider_meta.json); Vast A40/L4/RTX A4000 = 48/24/16 GB with the vendor's own figure kept in vram_note.
Usage: import_scout_wider.py <wider_gpu_prices_latest.json> [--dry-run]"""
import hashlib
import json
import math
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.check_receipt import REQUEST_ID_RE  # noqa: E402
from core.compliance import is_pulled  # noqa: E402
from core.gpu import INTERRUPTIBLE_TIER_RE, family_of, form_factor_of  # noqa: E402
from core.owner_hold import hold_names, is_held  # noqa: E402
from core.source_urls import split_source, valid_source_url  # noqa: E402
from core import serverless  # noqa: E402  (T63: one shared serverless/per-second rule)
from scripts.true_cost import provider_extras_true_cost, record_true_cost_fields  # noqa: E402

PRICING = ROOT / "data" / "gpu_pricing"
META = ROOT / "data" / "gpu_availability" / "wider_meta.json"
FILES = {"RunPod": "runpod.json", "Lambda": "lambda.json", "Vast.ai": "vast.json", "Verda": "verda.json", "Oblivus": "oblivus.json", "Runcrate": "runcrate.json", "EverXCloud": "everxcloud.json", "Clore.ai": "clore.json", "99Stack Cloud": "99stack.json"}
WIDER_GPU_RECEIPT_PREFIX = "wider-gpu"


def new_check_request_id(vendor: str, source_url: str, started: datetime) -> str:
    """P103 per-vendor-source price-check receipt id: wider-gpu-<vendor-slug>-<YYYYMMDDTHHMMSSZ>-<8 hex>.

    Deterministic over (vendor_slug, source_url, started_utc) so re-importing the exact same wider-gpu batch stays
    idempotent (no fake new attempt id when no new read happened), while any real re-read (new checked_at) or
    distinct vendor source mints a distinct id."""
    t = started.astimezone(timezone.utc)
    ts = t.strftime("%Y%m%dT%H%M%SZ")
    slug = re.sub(r"[^a-z0-9]+", "-", str(vendor).split(" (formerly")[0].lower()).strip("-") or "vendor"
    digest = hashlib.sha256(f"{WIDER_GPU_RECEIPT_PREFIX}|{slug}|{source_url}|{ts}".encode("utf-8")).hexdigest()[:8]
    return f"{WIDER_GPU_RECEIPT_PREFIX}-{slug}-{ts}-{digest}"


BATCH_ONLY_VENDORS = {"Runcrate", "EverXCloud"}  # vendor files with no curated rows: every record is a wider-gpu record
# SDPE-69 (Bjorn ask-r24lnc, Dec 24 2026): EverXCloud rows are read from the machine feed pricing.json, but the citation
# (source_url / evidence.source_url, which the site links as the vendor quote and "Direct link") is EverXCloud's own
# human-readable rendering of that same live list, https://everxcloud.ai/pricing.md (same updated_at, same prices,
# listed in EverXCloud's llms.txt as "Live GPU rental prices"). The machine feed stays in source_detail.
# EverXCloud's per-model pages (/en/gpu/<slug>) are served from a CDN/prerender cache that was observed stale
# (L40S $0.98 vs live $0.91), so they are not used as the citation.
EVERXCLOUD_FEED_URL = "https://everxcloud.ai/pricing.json"
EVERXCLOUD_CITATION_URL = "https://everxcloud.ai/pricing.md"
BATCH_ONLY_SEEDS = {
    "EverXCloud": {
        "vendor": "EverXCloud",
        "deal_id": None,
        "source_url": EVERXCLOUD_CITATION_URL,
        "billing_granularity": None,
        "extras": {
            "egress": {"status": "unknown", "text": "Not published in pricing.json.", "source_url": "https://everxcloud.ai/pricing.json"},
            "storage": {"status": "unknown", "text": "Not published in pricing.json.", "source_url": "https://everxcloud.ai/pricing.json"},
            "interruption": {"status": "published", "text": "Interruptible (spot) rentals can be stopped at any time without notice and are billed until stop.", "source_url": "https://everxcloud.ai/pricing.json"},
        },
        "records": [],
    },
}
NEVER = ("tensordock",)
MIN_VAST_OFFERS = 5  # same floor as core.gpu MIN_MARKET_OFFERS
CLORE_CANONICAL_TIER = "Marketplace on-demand (host USD listings; median per GPU)"
B200_180_VRAM_NOTE = "B200 is the one exception to the official-spec rule: 180GB (as vendors expose it) is used, not NVIDIA's 192GB"
MAX_AGE = timedelta(hours=36)  # prices refresh daily
# B300 is no longer forced to 288 GB (T63): the vendor's own allocation (e.g. Verda 268 GB) is kept as given.
VRAM_FIX = {("L40S", None): 48, ("A40", "Vast.ai"): 48, ("L4", "Vast.ai"): 24, ("RTX A4000", "Vast.ai"): 16}
# Older Scout batches overwrote B300 vram_gb with NVIDIA's official 288 GB and left the vendor
# figure in vram_note. Recover it. Source for Verda 268 GB: public GET
# https://api.datacrunch.io/v1/instance-types (1B300.30V, gpu_memory.size_in_gigabytes 268;
# confirmed 2026-11-10). Do not scrape verda.com/pricing for this figure.
VENDOR_VRAM_NOTE_RE = re.compile(r"vendor reports (\d+)\s*GB", re.I)
UNITS = {"hourly": 1, "per-second": 3600}
RESERVED_RE = re.compile(r"reserved|commit|\d+\s*-?\s*(?:month|year|yr)\b", re.I)
ONE_GPU_RE = re.compile(r"\b1 GPU\b")
# Serverless / per-second / active-worker prices are not dedicated instance rates (Gauge 1104 #102): held, never imported.
# Interruptible matches core.gpu.INTERRUPTIBLE_TIER_RE (spot, preemptible, interruptible, bid). Community and
# marketplace labels stay non-interruptible. The tier text itself is not rewritten.
# Vendor text Scout copied from the page; price_quote is Scout's own field name for it (Gauge 1108 #102 c).
VERBATIM_KEYS = ("quote_verbatim", "verbatim_text", "price_quote")
# Scout's region "all" is an aggregate row, not a place. Blank and missing are the same: unknown.
# A stated location is copied as published. Nothing else is filled in.
_UNSTATED_REGION = {"", "all", "unknown"}


def _ts(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def _int(x):
    return x if isinstance(x, int) and not isinstance(x, bool) and x >= 1 else None


def b300_vendor_vram(vram, note, gpu="B300"):
    """T63: B300 vram_gb is the vendor's own figure. Recover it from vram_note when present."""
    name = str(gpu or "").split()[0]
    if name != "B300" or not isinstance(note, str):
        return vram, note
    m = VENDOR_VRAM_NOTE_RE.search(note)
    if not m:
        return vram, note
    return int(m.group(1)), note


def apply_b300_vendor_vram(doc: dict) -> int:
    """Set B300 vram_gb from a recorded vendor-report note. Prices and timestamps are untouched. Returns rows changed."""
    n = 0
    for r in doc.get("records") or []:
        vram, note = b300_vendor_vram(r.get("vram_gb"), r.get("vram_note"), r.get("gpu"))
        if vram != r.get("vram_gb"):
            r["vram_gb"] = vram
            if note:
                r["vram_note"] = note
            n += 1
    return n



def region_of(raw) -> str:
    """Stated location, or 'unknown'. Never a guessed city, zone, or fresh timestamp."""
    if isinstance(raw, str):
        s = raw.strip()
        if s.lower() not in _UNSTATED_REGION:
            return s
    return "unknown"


def request_evidence(detail: str) -> dict:
    """Pull method, operation and record_id out of a known API citation suffix.

    Scout puts that suffix on source_detail. Only the two formats split_source already
    accepts are read. Any other detail is left as text and is not turned into a URL.
    """
    if not isinstance(detail, str) or not detail.strip():
        return {}
    try:
        _endpoint, ev = split_source(detail.strip())
    except ValueError:
        return {}
    return ev


def _place_new(keep: list[dict], new: list[dict]) -> list[dict]:
    """Curated rows stay first. A new row with no stated region is inserted before the last
    curated row that cites a location, so that citation is still the vendor's region of record."""
    stated = [i for i, x in enumerate(keep) if region_of(x.get("region")) != "unknown" and x.get("region")]
    if not stated:
        return keep + new
    at = stated[-1]
    unstated = [x for x in new if region_of(x.get("region")) == "unknown"]
    stated_new = [x for x in new if region_of(x.get("region")) != "unknown"]
    return keep[:at] + unstated + keep[at:] + stated_new


def serverless_reason(r: dict) -> str | None:
    return serverless.row_reason(r)


def _lowest_offer_identity(vendor: str, r: dict) -> dict:
    """Pass through a lowest-offer machine ID only when its recorded price matches lowest_offer_usd.

    The collector records the unrounded price of the selected minimum-price offer. Batches without
    that evidence (including those from collectors that could skip an unidentified cheapest offer)
    do not establish which machine had the minimum price, so their lowest-offer identity is dropped.
    Only machine IDs from the vendor's own machine/server field are accepted.
    """
    sources = {"Vast.ai": "offers[].machine_id", "Clore.ai": "servers[].id"}
    nid = r.get("lowest_offer_node_id")
    lo = r.get("lowest_offer_usd")
    selected = r.get("lowest_offer_node_id_usd")

    def positive(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0

    if (vendor not in sources or r.get("lowest_offer_node_id_kind") != "machine"
            or r.get("lowest_offer_node_id_source") != sources[vendor]
            or not isinstance(nid, str) or not re.fullmatch(r"-?[0-9]+", nid.strip())
            or not positive(lo) or not positive(selected)
            or round(selected, 4) != lo):
        return {}
    return {"lowest_offer_node_id": nid.strip(), "lowest_offer_node_id_kind": "machine",
            "lowest_offer_node_id_source": sources[vendor]}


def normalize_ex(r: dict) -> tuple[dict | None, str | None]:
    """T63: (record, None) for an importable row, (None, reason) for an unresolved/held row, (None, None) for a skip.
    The full economic offer is carried through: gpu_count, min_gpus and server totals, per-second billing, reserved
    terms and marketplace sample details. Verbatim source text and the importer's normalized summary are separate
    fields; API-derived evidence quotes the actual field and value. Missing allocation or evidence is never guessed."""
    v = r.get("vendor") or ""
    if any(n in v.lower() for n in NEVER):
        return None, None
    priced = r.get("price_usd_hr") is not None or bool(serverless.per_second_keys(r))
    why = serverless_reason(r) if priced else None  # before vendor/GPU checks: a serverless row is always reported as one
    if why:
        return None, why
    if v not in FILES:
        return None, f"unsupported vendor {v!r}"
    if r.get("feed_status") == "held_below_min_offers":
        return None, "thin market: below the minimum offer count"
    if r.get("feed_status") == "held_probe_error":
        # Per-vendor isolation (Scout, Dec 14 2026): a kept last-good row (vendor probe failed) is stale by definition. Skip it like a thin-market
        # hold: it is never re-imported as an ordinary fresh record (the marker would be lost and it could rank as current for up to MAX_AGE).
        return None, "held: last-good row kept after a vendor probe error (stale, not imported)"
    if r.get("price_usd_hr") is None and r.get("price_usd_sec") is None:
        return None, None  # stock-only row, never a price
    m = r.get("gpu_model") or ""
    gpu = re.sub(r"\s*\d+\s*GB$", "", m).strip()
    if family_of(gpu) in (None, "t4"):
        return None, None if family_of(gpu) == "t4" else f"unsupported GPU {m!r}"
    unit = r.get("billing_unit") or ("per-second" if r.get("price_usd_sec") is not None else "hourly")
    if unit not in UNITS:
        return None, f"unsupported billing unit {unit!r}"
    raw = r.get("price_usd_sec") if unit == "per-second" else r.get("price_usd_hr")
    if not isinstance(raw, (int, float)) or isinstance(raw, bool) or raw <= 0:
        return None, f"unsupported price {raw!r}"
    # source_url is the citation. A known API suffix on source_detail (RunPod graphql, Verda instance-types)
    # is the canonical endpoint plus its request evidence. Any other source_detail stays text and is not
    # the URL (Oblivus rows append ' ("RTX 4090" card)', which is not a canonical https URL).
    page = r.get("source_url") or ""
    detail = r.get("source_detail") if isinstance(r.get("source_detail"), str) else ""
    when = r.get("verified_at") or r.get("checked_at") or r.get("collected_at")
    if not (valid_source_url(page) and when):
        return None, "evidence missing: needs an https source_url and a check time"
    try:
        _ts(when)
    except (TypeError, ValueError):
        return None, f"evidence missing: bad check time {when!r}"
    basis = r.get("price_basis") or ""
    verbatim = next((r[k] for k in VERBATIM_KEYS if r.get(k)), None)
    if not (verbatim or basis):
        return None, "evidence missing: no verbatim text and no API field/method"
    # Allocation: explicit fields win; a basis that says "1 GPU" is a 1-GPU allocation; anything else stays held.
    n, mg = _int(r.get("gpu_count")), _int(r.get("min_gpus"))
    if r.get("gpu_count") is not None and n is None or r.get("min_gpus") is not None and mg is None:
        return None, "unsupported allocation: gpu_count/min_gpus must be whole numbers >= 1"
    if n is None and ONE_GPU_RE.search(basis):
        n = 1
    if n is None:
        return None, "allocation missing: the source does not state the GPUs per price (gpu_count/min_gpus)"
    mg = mg or (n if r.get("whole_server_only") else 1)
    server = r.get("server_price_usd_hr") if unit == "hourly" else r.get("server_price_usd_sec")
    if n > 1:
        price = float(server) if isinstance(server, (int, float)) and server > 0 else round(float(raw) * n, 6)
    else:
        price = float(raw)
    factor = UNITS[unit]
    hourly = round(price * factor / n, 4)
    base = re.sub(r"\s+(SXM\d*|PCIe)$", "", gpu)
    form = (re.search(r"\b(SXM\d*|PCIe)\b", gpu) or [None])[0]
    req = request_evidence(detail)
    # The name did not state a form. The vendor record id can ("NVIDIA B300 SXM6 AC" -> SXM6).
    # "not stated" is left as null so a later reader does not treat it as the vendor's own value.
    if not form and req.get("record_id"):
        derived = form_factor_of(gpu, None, "", req["record_id"])
        if derived and derived != "not stated":
            form = derived
    vram = r.get("vram_gb")
    note = r.get("vram_note")
    fix = VRAM_FIX.get((base, None)) or VRAM_FIX.get((base, v))
    if fix and vram != fix:
        note = f"vendor reports {vram}GB" if vram else note
        vram = fix
    vram, note = b300_vendor_vram(vram, note, gpu)
    if gpu == "B200" and vram == 180:
        note = B200_180_VRAM_NOTE
    offers = r.get("offer_count")
    if v in ("Vast.ai", "Clore.ai") and (offers or 0) < MIN_VAST_OFFERS:
        return None, "thin market: below the minimum offer count"
    if v == "Clore.ai" and r.get("distinct_machines") is not None and _int(r.get("distinct_machines")) is not None and _int(r.get("distinct_machines")) < MIN_VAST_OFFERS:
        return None, "thin market: below the minimum offer count"
    unit_txt = "/s" if unit == "per-second" else "/hr"
    alloc = f"{n} GPU" + ("s" if n > 1 else "") + (f", min {mg}" if mg > 1 else "")
    summary = f"{m} {r.get('tier') or ''} ${raw}{unit_txt} ({alloc}) [importer summary, not source text]".replace("  ", " ")
    if verbatim:
        quote, kind = str(verbatim), "verbatim"
    elif v == "Vast.ai" and offers:
        lo_q = r.get("lowest_offer_usd")
        if isinstance(lo_q, (int, float)) and 0 < lo_q <= hourly and n == 1:
            quote, kind = (f"Vast offers API: {offers} verified {gpu} listings ({offers} offers"
                           + (f" on {r['distinct_machines']} machines" if r.get("distinct_machines") else "")
                           + f"); median ${raw}/hr, min ${lo_q}/hr"), "api_field"
        else:
            quote, kind = (f"Vast offers API: median per-GPU dph_total over {offers} offers"
                           + (f" on {r['distinct_machines']} machines" if r.get("distinct_machines") else "")
                           + f" = ${raw}" + (f" ({n}x GPU server = ${price}/hr)" if n > 1 else "")), "api_field"
    elif v == "Clore.ai" and offers:
        lo_q, hi_q = r.get("lowest_offer_usd"), r.get("highest_offer_usd")
        rng = f", range ${lo_q}-${hi_q}" if isinstance(lo_q, (int, float)) and isinstance(hi_q, (int, float)) else ""
        dm = r.get("distinct_machines")
        quote, kind = (f"Clore.ai API: {offers} available {gpu} host USD listings"
                       + (f" on {dm} machines" if dm else "")
                       + f"{rng}; per-GPU median ${raw}/hr"
                       + (f", min ${lo_q}/hr" if isinstance(lo_q, (int, float)) else "")), "api_field"
    else:
        # T41-01 / credibility: published price must appear as a $ amount in evidence.quote
        quote, kind = f"{basis}: ${raw}", "api_field"
    quote = quote[:200]
    if v in ("Runcrate", "Lambda") and n > 1 and unit == "hourly":
        # SDPE-63: the same labelled instance-total suffix is appended for multi-GPU Lambda wider rows (price_usd = N-GPU total).
        # SDPE-61: for a multi-GPU Runcrate offer the published price_usd is the whole N-GPU instance total
        # (per-GPU price_per_gpu_hour x gpu_count), while Scout's verbatim quote states only the offer's own per-GPU price.
        # check_gpu_changes requires the NEW price_usd as a $ amount in evidence.quote, so every real multi-GPU price change
        # was rejected. Append the instance total, derived from the same offer's per-GPU price and gpu_count and labelled as
        # importer-derived (not source text), in the Lium multi-GPU style "(... N GPUs = $total/hr ...)". The verbatim source
        # text, including its per-GPU $ amount (T41-01), is kept unchanged in front. Nothing is restamped.
        per_gpu_src = "price_per_gpu_hour x" if v == "Runcrate" else "per-GPU price_cents_per_hour / 100 / gpu_count x"  # SDPE-63: name Lambda's own field
        suffix = f" ({n} GPUs = ${price}/hr, importer-derived: {per_gpu_src} {n})"
        if len(quote) + len(suffix) <= 200:
            quote += suffix
    tier = r.get("tier")
    if v == "Clore.ai" and tier == "Marketplace on-demand":
        tier = CLORE_CANONICAL_TIER
    intr = bool(INTERRUPTIBLE_TIER_RE.search(tier or ""))
    # A known API citation suffix is the canonical source. The human pricing page is not a substitute
    # for the endpoint, method, operation and record id Scout put on source_detail.
    if req:
        page = split_source(detail.strip())[0]
    if v == "EverXCloud" and page == EVERXCLOUD_FEED_URL:
        page = EVERXCLOUD_CITATION_URL  # SDPE-69: cite the human-readable live price list; pricing.json stays in source_detail
    evidence = {"source_url": page, "quote": quote, "checked_at": when, **req}
    rec = {"vendor": v, "gpu": gpu, "vram_gb": vram, "price_usd": price, "billing_unit": unit, "hourly_usd": hourly,
           "interruptible": intr, "tier": tier, "region": region_of(r.get("region")), "form_factor": form,
           "quote": quote, "source_url": page,
           "checked_at": when, "evidence": evidence,
           "evidence_kind": kind, "normalized_summary": summary, "verified_at": when,
           "batch": "wider-gpu", "price_check": "batch"}  # Gauge G5: re-read only when Scout pushes a batch
    if detail.strip() and detail.strip() != page:
        rec["source_detail"] = detail.strip()  # evidence text, never the citation URL
    if kind == "api_field":
        rec["evidence_method"] = basis or "Vast offers API median"
    if n > 1:
        rec.update(gpu_count=n, server_hourly_usd=round(price * factor, 4))
    if mg > 1:
        rec["min_gpus"] = mg
    if RESERVED_RE.search(r.get("tier") or "") or r.get("term"):
        rec["tier_class"] = "reserved"
        if r.get("term"):
            rec["term"] = r["term"]
    if note:
        rec["vram_note"] = note
    if v == "Vast.ai":
        sample = {k: r[k] for k in ("offer_count", "distinct_machines", "lowest_offer_usd", "price_basis")
                  if r.get(k) is not None}
        lowest_identity = _lowest_offer_identity(v, r)
        sample.update(lowest_identity)
        rec["market_sample"] = sample  # offer_count stays out of the top level (marketplace-only field, T41-19)
        lo = r.get("lowest_offer_usd")
        if isinstance(lo, (int, float)) and 0 < lo <= hourly and n == 1:
            rec.update(price_status="marketplace", lowest_offer_usd=lo, offer_count=offers, price_basis=basis or "median")
            rec.update(lowest_identity)
        else:
            rec.update(price_status="listed", price_basis=f"{basis} ({offers} verified offers)")
        # Per-offer Vast.ai marketplace costs from /api/v0/bundles/ (unknown stays absent, never fabricated).
        for raw_key, norm_key in (("storage_cost", "storage_usd_per_gb_month"), ("inet_up_cost", "egress_usd_per_gb"), ("inet_down_cost", None)):
            val = r.get(raw_key)
            if not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(val) and val >= 0:
                rounded = round(float(val), 6)
                rec[raw_key] = rounded
                if norm_key:
                    rec[norm_key] = rounded
    if v == "Clore.ai":
        sample = {k: r[k] for k in ("offer_count", "distinct_machines", "lowest_offer_usd", "highest_offer_usd", "price_basis")
                  if r.get(k) is not None}
        lowest_identity = _lowest_offer_identity(v, r)
        sample.update(lowest_identity)
        rec["market_sample"] = sample
        rec["tier_class"] = "marketplace"
        lo = r.get("lowest_offer_usd")
        hi = r.get("highest_offer_usd")
        if isinstance(lo, (int, float)) and 0 < lo <= hourly and n == 1:
            rec.update(price_status="marketplace", lowest_offer_usd=lo, offer_count=offers, price_basis=basis or "median")
            if isinstance(hi, (int, float)) and hi >= lo:
                rec["highest_offer_usd"] = hi
            rec.update(lowest_identity)
        else:
            rec.update(price_status="marketplace", offer_count=offers, price_basis=basis or "median")
    incoming_rid = r.get("check_request_id")
    if isinstance(incoming_rid, str) and REQUEST_ID_RE.fullmatch(incoming_rid):
        rec["check_request_id"] = incoming_rid
    # P149: additive vendor-native node/offer identity pass-through (unknown stays absent, never fabricated).
    if v == "EverXCloud":
        # EverXCloud publishes catalog offer IDs, not physical machine IDs.
        oid = r.get("offer_id")
        if isinstance(oid, str) and oid.strip():
            rec["offer_id"] = oid.strip()
            rec["offer_id_kind"] = "offer"
            rec["offer_id_source"] = "offers[].offer_id"
    else:
        raw_nid = r.get("node_id")
        nid_kind = r.get("node_id_kind")
        nid_src = r.get("node_id_source")
        pres = r.get("collection_presence")
        if isinstance(raw_nid, str) and raw_nid.strip() and nid_kind != "offer":
            rec["node_id"] = raw_nid.strip()
            if nid_kind == "machine":
                rec["node_id_kind"] = nid_kind
            if isinstance(nid_src, str) and nid_src.strip():
                rec["node_id_source"] = nid_src.strip()
            if pres in ("present", "absent"):
                rec["collection_presence"] = pres
    tc_rec = record_true_cost_fields(v)
    if tc_rec:
        rec.update(tc_rec)
    return rec, None


def normalize(r: dict) -> dict | None:
    return normalize_ex(r)[0]


def apply(docs: dict, rows: list[dict], names: list[str] | None = None) -> tuple[dict, list[dict], int]:
    """Pure merge: every vendor file loses ALL its previous wider-gpu rows (stale batch rows go even when the vendor is
    absent from this batch); curated rows are never touched and win on (gpu, tier, vram_gb). Idempotent.
    Owner-held vendors are omitted entirely: their documents are not returned, so the caller does not rewrite them."""
    names = list(names or [])
    by_vendor: dict = {}
    unresolved = []
    seen = set()
    everx_spot_mkt: set[tuple[str, int | None, int]] = set()
    snap_dir = PRICING / "snapshots"
    if snap_dir.is_dir():
        for sp in snap_dir.glob("*.json"):
            try:
                sd = json.loads(sp.read_text(encoding="utf-8"))
            except Exception:
                continue
            for sr in sd.get("rows") or []:
                if sr.get("vendor") == "EverXCloud" and sr.get("tier") == "Spot (Marketplace)":
                    everx_spot_mkt.add((sr.get("gpu"), sr.get("vram_gb"), sr.get("gpu_count") or 1))
    for r in rows:
        if is_held(r.get("vendor"), names):
            continue
        if r.get("batch") not in (None, "wider-gpu"):
            continue
        rec, why = normalize_ex(r)
        if why:
            unresolved.append({"vendor": r.get("vendor"), "gpu_model": r.get("gpu_model"), "tier": r.get("tier"), "reason": why})
        if rec:
            if rec["vendor"] == "EverXCloud" and rec["tier"] == "Spot (Marketplace)":
                everx_spot_mkt.add((rec["gpu"], rec["vram_gb"], rec.get("gpu_count") or 1))
            # allocation sizes stay separate rows: (tier, gpu_count) is part of the key (Scout publishes Vast per "(Nx GPU)")
            key = (rec["vendor"], rec["gpu"], rec["tier"], rec["vram_gb"], rec.get("gpu_count") or 1)
            if key not in seen:
                seen.add(key)
                by_vendor.setdefault(rec["vendor"], []).append(rec)
    if "EverXCloud" in by_vendor and everx_spot_mkt:
        kept_ex = []
        for rec in by_vendor["EverXCloud"]:
            if rec["tier"] == "Spot (Premium)" and (rec["gpu"], rec["vram_gb"], rec.get("gpu_count") or 1) in everx_spot_mkt:
                unresolved.append({
                    "vendor": rec["vendor"], "gpu_model": rec["gpu"], "tier": rec["tier"],
                    "reason": "rate_id collision with existing EverXCloud Spot (Marketplace) series (core/ids.py hashes both to tier_class=spot)",
                })
                continue
            kept_ex.append(rec)
        by_vendor["EverXCloud"] = kept_ex
    total = 0
    out = {}
    source_receipt_ids: dict[tuple[str, str, str], str] = {}
    for v, doc in docs.items():
        if is_held(v, names) or is_held((doc or {}).get("vendor"), names):
            continue
        if doc is None:
            recs_seed = by_vendor.get(v, [])
            if v not in BATCH_ONLY_SEEDS or not recs_seed:
                continue
            seed_ts = recs_seed[0]["checked_at"]
            doc = json.loads(json.dumps(BATCH_ONLY_SEEDS[v]))
            doc["checked_at"] = seed_ts
            for ex in (doc.get("extras") or {}).values():
                if isinstance(ex, dict) and not ex.get("checked_at"):
                    ex["checked_at"] = seed_ts
        if is_pulled(doc.get("deal_id")):
            continue
        doc = json.loads(json.dumps(doc))
        recs = by_vendor.get(v, [])
        for x in recs:  # records carry the vendor file's own name (e.g. "Verda (formerly DataCrunch)")
            x["vendor"] = doc.get("vendor") or x["vendor"]
        rec_keys = {(x["gpu"], x["tier"], x["vram_gb"], x.get("gpu_count") or 1) for x in recs}
        keep = [
            x for x in doc.get("records") or []
            if x.get("batch") != "wider-gpu"
            and not (
                v == "Clore.ai"
                and isinstance(x.get("stale"), dict)
                and x["stale"].get("auto") is True
                and (x.get("gpu"), x.get("tier"), x.get("vram_gb"), x.get("gpu_count") or 1) in rec_keys
            )
        ]
        have = {(x.get("gpu"), x.get("tier"), x.get("vram_gb"), x.get("gpu_count") or 1) for x in keep}
        new = [x for x in recs if (x["gpu"], x["tier"], x["vram_gb"], x.get("gpu_count") or 1) not in have]  # existing curated rows win
        merged = _place_new(keep, new)
        if not merged and v in BATCH_ONLY_VENDORS:
            # A vendor file with no records is invalid (record_problems: missing records) and nothing here may restamp it. A vendor whose whole file
            # is wider-gpu rows (Runcrate) and that has no importable row in this batch (probe failed, rows held) is left exactly as it is: its last
            # rows keep their ORIGINAL check times and age into the 48h/72h holds on their own.
            unresolved.append({"vendor": v, "gpu_model": None, "tier": None,
                               "reason": "no importable rows in this batch; vendor file left unchanged (existing records keep their original check times)"})
            continue
        if new:
            for x in new:
                if not (isinstance(x.get("check_request_id"), str) and REQUEST_ID_RE.fullmatch(x["check_request_id"])):
                    src_key = (v, x["source_url"], x["checked_at"])
                    if src_key not in source_receipt_ids:
                        source_receipt_ids[src_key] = new_check_request_id(v, x["source_url"], _ts(x["checked_at"]))
                    x["check_request_id"] = source_receipt_ids[src_key]
            tc_extras = provider_extras_true_cost(doc.get("vendor") or v)
            if tc_extras is not None:
                doc.setdefault("extras", {})["true_cost"] = tc_extras
                tc_rec = record_true_cost_fields(doc.get("vendor") or v)
                for x in new:
                    x.update(tc_rec)
        if v == "EverXCloud" and doc.get("source_url") == EVERXCLOUD_FEED_URL:
            doc["source_url"] = EVERXCLOUD_CITATION_URL  # SDPE-69: vendor-level citation follows the rows (URL only, no stamp change)
        if v == "Clore.ai" and new:
            doc["checked_at"] = max(x["checked_at"] for x in new)
        doc["records"] = merged
        total += len(new)
        out[v] = doc
    return out, unresolved, total


def node_id_coverage(docs: dict) -> dict:
    """Per-vendor machine node_id and separate offer_id coverage over wider-gpu records in merged vendor docs (P149)."""
    by_vendor = {}
    by_kind: dict[str, int] = {}
    tot_nid = 0
    tot_oid = 0
    tot_lo = 0
    tot_rows = 0
    for v, doc in sorted((docs or {}).items()):
        recs = [x for x in (doc or {}).get("records", []) if x.get("batch") == "wider-gpu"]
        if not recs:
            continue
        with_nid = 0
        with_oid = 0
        with_lo = 0
        for x in recs:
            nid = x.get("node_id")
            if isinstance(nid, str) and nid.strip() and v != "EverXCloud" and x.get("node_id_kind") in (None, "machine"):
                with_nid += 1
                k = x.get("node_id_kind") or "unspecified"
                by_kind[k] = by_kind.get(k, 0) + 1
            oid = x.get("offer_id")
            if isinstance(oid, str) and oid.strip():
                with_oid += 1
            lon = x.get("lowest_offer_node_id") or (x.get("market_sample") or {}).get("lowest_offer_node_id")
            if isinstance(lon, str) and lon.strip():
                with_lo += 1
        by_vendor[v] = {"rows_with_node_id": with_nid, "rows_with_offer_id": with_oid, "rows_with_lowest_offer_node_id": with_lo, "total_rows": len(recs)}
        tot_nid += with_nid
        tot_oid += with_oid
        tot_lo += with_lo
        tot_rows += len(recs)
    return {
        "rows_with_node_id": tot_nid,
        "rows_with_offer_id": tot_oid,
        "rows_with_lowest_offer_node_id": tot_lo,
        "total_rows": tot_rows,
        "by_kind": dict(sorted(by_kind.items())),
        "by_vendor": by_vendor,
    }


def format_node_id_coverage(cov: dict) -> str:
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


def main() -> None:
    # Owner hold is resolved before any vendor file is read or hashed and before unresolved rows are recorded.
    names = hold_names()
    src = Path(sys.argv[1])
    dry = "--dry-run" in sys.argv
    d = json.loads(src.read_text())
    if str(d.get("version")) != "3.2" or d.get("batch") != "wider-gpu":
        raise SystemExit(f"refusing: expected version 3.2 batch wider-gpu, got {d.get('version')}/{d.get('batch')}")
    if datetime.now(timezone.utc) - _ts(d["collected_at"]) > MAX_AGE:
        raise SystemExit(f"refusing: wider batch {d['collected_at']} older than {MAX_AGE}")
    incoming = d.get("rows") or []
    held_skipped = sum(1 for r in incoming if is_held(r.get("vendor"), names))
    rows = [r for r in incoming if not is_held(r.get("vendor"), names)]
    docs = {}
    for v, f in FILES.items():
        if is_held(v, names):
            print(f"{v}: owner hold, file unchanged")
            continue
        p = PRICING / f
        docs[v] = json.loads(p.read_text()) if p.is_file() else None
    new_docs, unresolved, total = apply(docs, rows, names)
    for v, doc in sorted(new_docs.items()):
        n = sum(1 for x in doc["records"] if x.get("batch") == "wider-gpu")
        print(f"{v}: {n} wider-gpu records")
        if not dry:
            (PRICING / FILES[v]).write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for u in unresolved:
        print(f"unresolved: {u['vendor']} {u['gpu_model']} ({u['tier']}): {u['reason']}")
    cov = node_id_coverage(new_docs)
    gen = os.environ.get("LW_WIDER_GEN") or d.get("generation_id") or d["collected_at"]
    if not dry:  # carried into gpu-prices.json as wider_generation_id
        META.write_text(json.dumps({"wider_generation_id": gen, "wider_collected_at": d["collected_at"],
                                    "wider_records": total, "node_id_coverage": cov, "unresolved": unresolved,
                                    "owner_hold_skipped": held_skipped}, indent=2) + "\n")
    print(f"wider-gpu records={total} owner_hold_skipped={held_skipped}{' (dry run)' if dry else ''}")
    print(f"wider-gpu {format_node_id_coverage(cov)}")


if __name__ == "__main__":
    main()
