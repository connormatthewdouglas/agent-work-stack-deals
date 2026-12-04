"""Agent Stack Optimizer: cheapest suitable plan per need among tracked providers (dependency-free).

Prices come only from structured, cited records in data/stack_pricing/<vendor>.json (each offer has the
vendor quote, source_url and checked_at) and from /api/v1/gpu-prices.json for GPU hours. Anything without a
published price or quantity is reported as "unknown", never estimated. Deals pulled from the public feed are
dropped at build time; deals whose signup is manual_only are flagged (and can be excluded).
"""
from __future__ import annotations

import json
import re
import math
from pathlib import Path

from .ids import rate_id
from .quote import offer_rate_id


def deal_page_url(deal_id: str | None, base: str = "https://thelanternworks.com") -> str | None:
    """Public deal page URL: /deals/<slug>/ where slug drops the 'deal-' prefix (matches the site generator)."""
    if not deal_id:
        return None
    s = deal_id.strip()
    s = s[5:] if s.startswith("deal-") else s
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", s).strip("-").lower() or deal_id
    return f"{base}/deals/{s}/"

PRICING_DIR = Path(__file__).resolve().parents[1] / "data" / "stack_pricing"
TRACKED = "cheapest among tracked providers"

# need -> label, unit, deal tags that identify untracked providers of the same need
NEEDS = {
    "scrape_pages": ("Web pages scraped (no JS rendering)", "pages/month", {"scrape", "scraping", "crawl", "reader"}),
    "scrape_pages_js": ("Web pages scraped with JS rendering", "pages/month", {"scrape", "scraping", "browser"}),
    "proxy_gb": ("Residential proxy traffic", "GB/month", {"proxy", "proxies", "residential", "residential-proxy"}),
    "emails_sent": ("Transactional emails sent", "emails/month", {"transactional-email", "transactional", "smtp"}),
    "search_queries": ("Web search API queries", "queries/month", {"serp", "search-api", "search"}),
    "gpu_hours": ("GPU hours", "GPU-hours/month", {"gpu"}),
}
OFFER_FIELDS = ("need", "plan", "monthly_usd", "included", "overage_usd", "overage_per", "units_per_item", "quote", "assumptions")
EXCLUDE_TAGS = {"antidetect-browser"}
MAX_QTY = 10**9
MAX_GPU_HOURS_MONTH = 20000  # Gauge re26 (B): same cap as the browser calculator's hours field


def load_vendor_files(directory: Path | None = None) -> list[dict]:
    d = directory or PRICING_DIR
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(d.glob("*.json"))]


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0


def record_problems(doc: dict) -> list[str]:
    name = doc.get("vendor") or "?"
    out = [f"{name}: missing {k}" for k in ("vendor", "deal_id", "source_url", "checked_at", "offers") if not doc.get(k)]
    for i, o in enumerate(doc.get("offers") or []):
        tag = f"{name} offer {i} ({o.get('plan')})"
        out += [f"{tag}: missing {k}" for k in OFFER_FIELDS if k not in o]
        if o.get("need") not in NEEDS or o.get("need") == "gpu_hours":
            out.append(f"{tag}: unknown need {o.get('need')!r}")
        for k in ("monthly_usd", "included", "units_per_item"):
            if o.get(k) is not None and not _num(o[k]):
                out.append(f"{tag}: {k} must be a non-negative number or null")
        if (o.get("overage_usd") is None) != (o.get("overage_per") is None):
            out.append(f"{tag}: overage_usd and overage_per go together")
        if o.get("overage_per") is not None and not (_num(o["overage_per"]) and o["overage_per"] > 0):
            out.append(f"{tag}: overage_per must be > 0")
        if not str(o.get("quote") or "").strip():
            out.append(f"{tag}: empty quote")
        if not isinstance(o.get("assumptions"), list):
            out.append(f"{tag}: assumptions must be a list")
    return out


def build_payload(deals: list[dict], docs: list[dict] | None = None, base: str = "https://thelanternworks.com") -> dict:
    """Join pricing records with the PUBLIC feed. Records whose deal isn't in the feed (pulled/held) are dropped."""
    docs = load_vendor_files() if docs is None else docs
    by_id = {d["id"]: d for d in deals}
    problems, offers, dropped, priced_ids = [], [], [], set()
    for doc in docs:
        problems += record_problems(doc)
        deal = by_id.get(doc.get("deal_id"))
        if not deal:
            dropped.append(doc.get("vendor"))
            continue
        priced_ids.add(deal["id"])
        for o in doc.get("offers") or []:
            offers.append({"vendor": doc["vendor"], "deal_id": deal["id"], **{k: o.get(k) for k in OFFER_FIELDS},
                           "min_purchase_usd": o.get("min_purchase_usd"), "source_url": o.get("source_url") or doc["source_url"],
                           "checked_at": o.get("checked_at") or doc["checked_at"], "signup": deal.get("signup"),
                           "signup_note": deal.get("signup_note"), "affiliate": bool(deal.get("affiliate")),
                           "redeem_url": deal.get("redeem_url"), "deal_url": deal_page_url(deal["id"], base)})
    priced_names = {(by_id[i].get("advertiser") or "").lower() for i in priced_ids}
    untracked = {}
    for need, (_, _, tags) in NEEDS.items():
        if need == "gpu_hours":
            continue
        rows = [d for d in deals if d["id"] not in priced_ids and not d.get("example")
                and (d.get("advertiser") or "").lower() not in priced_names
                and (set(d.get("tags") or []) & tags) and not (set(d.get("tags") or []) & EXCLUDE_TAGS)]
        untracked[need] = sorted({d.get("advertiser") or d["id"] for d in rows})
    manual = sorted(d["id"] for d in deals if d.get("signup") == "manual_only")
    return {"needs": {k: {"label": v[0], "unit": v[1]} for k, v in NEEDS.items()}, "offers": offers,
            "untracked": untracked, "manual_only_deal_ids": manual, "dropped_vendors": sorted(filter(None, dropped)),
            "problems": problems}


def offer_cost(o: dict, qty: float) -> dict:
    """{'cost': float} or {'unknown': reason} or {'unsuitable': reason}. Never guesses a missing number."""
    if o.get("units_per_item") is None:
        return {"unknown": "usage per item not published"}
    if o.get("monthly_usd") is None:
        return {"unknown": "plan price not published"}
    if o.get("included") is None:
        return {"unknown": "quantity included in the plan not published"}
    units = math.ceil(qty * o["units_per_item"])
    upi = o["units_per_item"]
    conv = f"{qty:,g} x {upi:g} = {units:,} credits; " if upi != 1 else ""
    if units <= o["included"]:
        return {"cost": float(o["monthly_usd"]), "calc": f"{conv}within {o['included']:,} included at ${o['monthly_usd']:g}/mo"}
    if o.get("overage_usd") is None:
        return {"unsuitable": f"needs {units:,} but the plan includes {o['included']:,} and no overage price is published"}
    packs = math.ceil((units - o["included"]) / o["overage_per"])
    extra = packs * o["overage_usd"]
    calc = (f"{conv}${o['monthly_usd']:g}/mo incl. {o['included']:,} + {packs:,} x ${o['overage_usd']:g} per "
            f"{o['overage_per']:,g} extra")
    if o.get("min_purchase_usd") and extra < o["min_purchase_usd"]:
        extra = float(o["min_purchase_usd"])
        calc += f" (raised to the ${o['min_purchase_usd']:g} minimum purchase)"
    return {"cost": round(o["monthly_usd"] + extra, 2), "calc": calc}


def _line_from_offer(o: dict, c: dict) -> dict:
    return {"rate_id": offer_rate_id(o["vendor"], o["need"], o["plan"]), "vendor": o["vendor"], "plan": o["plan"], "deal_id": o["deal_id"], "monthly_cost_usd": c["cost"],
            "calc": c["calc"], "quote": o["quote"], "source_url": o["source_url"], "checked_at": o["checked_at"],
            "assumptions": o["assumptions"], "signup": o.get("signup"), "manual_signup_only": o.get("signup") == "manual_only",
            "signup_note": o.get("signup_note"), "affiliate": o["affiliate"], "redeem_url": o.get("redeem_url"),
            "deal_url": o.get("deal_url")}


def _tc(r):
    from .deals import tier_class
    return tier_class(r)


def avail_fields(r: dict, now=None) -> dict:
    """E5/F1: feed availability with the same P64 request-time stale_guard as find_available_gpus.
    Never invents a stock claim; a lapsed in_stock is unknown (null); last_known_* stays visible."""
    from .deals import oos_note, sold_out_for_rank
    from .gpu_availability import request_availability
    raw = r.get("availability") if isinstance(r.get("availability"), dict) else None
    a = request_availability(raw, now) if raw is not None else None
    rr = r if a is raw else {**r, "availability": a}
    f = {"availability": a, "in_stock": a.get("in_stock") if a else None}
    if sold_out_for_rank(rr):
        f["availability_note"] = oos_note(rr) + "; ranked after in-stock/unknown rows"
    return f


def oos_caveat(opts: list[dict]) -> str | None:
    """F1: note when the pick is out of stock (all rows were) or a cheaper row was skipped for being out of stock."""
    if not opts:
        return None
    ch = opts[0]
    if ch.get("in_stock") is False:
        return f"{ch['vendor']} {ch['plan']} was {ch['availability_note'].split(';')[0]}; no in-stock or unknown-availability row matched."
    cheaper = [o for o in opts if o.get("in_stock") is False and o["monthly_cost_usd"] < ch["monthly_cost_usd"]]
    if not cheaper:
        return None
    c = min(cheaper, key=lambda o: o["monthly_cost_usd"])
    return (f"Cheaper but {c['availability_note'].split(';')[0]}: {c['vendor']} {c['plan']} "
            f"${c['monthly_cost_usd']:,.2f}/mo ({c['calc']}); not picked.")


def _model_match(r: dict, model: str | None) -> bool:
    return not model or (r.get("gpu") == model or str(r.get("gpu", "")).startswith(model + " ")
                         or model.lower() in str(r.get("gpu", "")).lower().split())


def held_serverless(gpu_data: dict, model: str | None) -> list[dict]:
    """Serverless / per-second rates for the model, held out of GPU options by the shared rule (core/serverless.py),
    listed with the reason in the same shape compare_gpu_prices and estimate_job_cost use."""
    from .owner_hold import is_held
    from .serverless import rate_reason
    return [{"vendor": r.get("advertiser"), "gpu": r.get("gpu"), "tier": r.get("tier"), "billing_unit": r.get("billing_unit"),
             "price_per_second_usd": r.get("price_per_second_usd"), "source_url": r.get("source_url"),
             "checked_at": r.get("verified_at") or r.get("checked_at"), "reason": rate_reason(r)}
            for r in gpu_data.get("rates") or []
            if _model_match(r, model) and rate_reason(r) and not is_held(r.get("advertiser") or r.get("vendor"))]  # owner_hold rows are never listed


def _gpu_options(gpu_data: dict, hours: float, model: str | None, manual: set, gpus: int = 1) -> list[dict]:
    from .serverless import rate_reason
    hpm = gpu_data.get("hours_per_month") or 730
    out = []
    from .owner_hold import is_held
    for r in gpu_data.get("rates") or []:
        if is_held(r.get("advertiser") or r.get("vendor")):
            continue  # owner_hold (#128): not a ranked option
        if not _model_match(r, model):
            continue
        if rate_reason(r):
            continue  # serverless / per-second: not a dedicated instance rate, never an option (see held_serverless)
        if (r.get("tier_class") or _tc(r)) == "reserved":
            continue  # reservation/commitment "starting from" prices need a term contract; not a pay-as-you-go option
        per = r.get("gpu_count") or 1
        servers = math.ceil(max(gpus, r.get("min_gpus") or 1) / per)
        mg = servers * per  # billed GPUs: whole servers/instances only
        if r.get("unit") == "hour":
            cost, calc = r["price_usd"] * hours * mg, f"${r['price_usd']:g}/hr x {hours:,g} h x {mg} GPU" + (
                (f" ({gpus} requested, {mg} billed: sold only as whole {per}-GPU servers)" if per > 1 else f" ({gpus} requested, {mg} billed: minimum {mg} GPUs per instance)") if mg > gpus else "")
        else:
            n = max(1, math.ceil(hours / hpm)) * mg  # GPU-months, whole servers only
            per = r.get("gpu_count") or 1
            cost, calc = r["price_usd"] * n, (f"${r['price_usd']:g}/GPU-mo x {n} (per GPU; sold as {per}-GPU servers at "
                                              f"${r.get('server_price_usd') or 0:,.2f}/mo), flat regardless of hours"
                                              if per > 1 else f"${r['price_usd']:g}/mo x {n} server(s), flat regardless of hours")
        out.append({"rate_id": rate_id(r), "vendor": r.get("advertiser"), "plan": f"{r.get('gpu')} ({r.get('tier') or r.get('billing') or ''})".replace(" ()", ""),
                    "deal_id": r.get("deal_id"), "gpus_requested": gpus, "gpus_billed": mg, "monthly_cost_usd": round(cost, 2), "calc": calc, "quote": r.get("basis"),
                    "source_url": r.get("source_url"), "checked_at": r.get("verified_at"),
                    "assumptions": ["Excludes storage, egress, extra vCPU and taxes.", f"{gpus} GPU(s) requested, {mg} billed; hourly rates bill while running."]
                    + (["Interruptible: the vendor may preempt the job."] if r.get("interruptible") else [])
                    + ([f"Variable marketplace price: median of {r.get('offer_count')} offers at check time; lowest offer "
                        f"${r.get('lowest_offer_usd'):g}/hr. Prices change minute to minute."]
                       if r.get("price_status") == "marketplace" else []),
                    "price_status": r.get("price_status", "listed"),
                    "signup": "manual_only" if r.get("deal_id") in manual else None,
                    "manual_signup_only": r.get("deal_id") in manual, "signup_note": None,
                    "affiliate": bool(r.get("affiliate")), "redeem_url": r.get("redeem_url"),
                    "deal_url": deal_page_url(r.get("deal_id")), **avail_fields(r),
                    **({"min_gpus_unmet": True} if (r.get("min_gpus") or 1) > gpus else {})})
    # F1: explicit out-of-stock rows (in_stock False) never outrank in-stock/unknown rows
    # min_gpus: an allocation larger than the request (gpus_billed > gpus_requested because of min_gpus) never ranks first
    # shared lead rule (core.data_age.lead_key): a degraded (> 48 h) price never ranks first while a fresh one exists
    from . import data_age as _da
    return sorted(out, key=lambda x: (_da.lead_key(x), x["in_stock"] is False, x.get("min_gpus_unmet", False), x["monthly_cost_usd"], x["vendor"] or "", x["plan"]))


class StackError(ValueError):
    pass


def optimize(data: dict, needs: dict, gpu_data: dict | None = None, gpu_model: str | None = None,
             exclude_manual_signup: bool = False, alternatives: int = 3) -> dict:
    """needs: {need: quantity per month}, e.g. {"scrape_pages": 50000, "proxy_gb": 10, "emails_sent": 10000,
    "gpu_hours": 100}. Returns one line per need with the cheapest suitable tracked plan (or status 'unknown')."""
    if not isinstance(needs, dict) or not needs:
        raise StackError(f"needs must be an object of need -> monthly quantity; needs: {', '.join(NEEDS)}")
    bad = [k for k in needs if k not in NEEDS]
    if bad:
        raise StackError(f"unknown need(s) {bad}; valid: {', '.join(NEEDS)}")
    for k, v in needs.items():
        cap = MAX_GPU_HOURS_MONTH if k == "gpu_hours" else MAX_QTY
        if not _num(v) or v > cap:
            raise StackError(f"{k} must be a number 0-{cap}" + (" (hours, not GPU-hours)" if k == "gpu_hours" else ""))
    manual = set(data.get("manual_only_deal_ids") or [])
    lines = []
    for need, qty in needs.items():
        if not qty:
            continue
        label, unit, _ = NEEDS[need]
        line = {"need": need, "label": label, "quantity": qty, "unit": unit}
        priced, unknown, unsuitable, excluded = [], [], [], []
        if need == "gpu_hours":
            if gpu_data is None:
                raise StackError("gpu_hours needs GPU price data")
            priced = _gpu_options(gpu_data, qty, gpu_model, manual)
            if held := held_serverless(gpu_data, gpu_model):  # shared serverless rule: listed with reason, never priced
                line["held_serverless"], line["excluded_serverless"] = held, len(held)
            line["gpu_model"] = gpu_model or "any"
            line["gpu_count"] = 1
            untracked = [u.get("advertiser") for u in gpu_data.get("unpriced") or []]
        else:
            for o in data.get("offers") or []:
                if o["need"] != need:
                    continue
                c = offer_cost(o, qty)
                ref = {"rate_id": offer_rate_id(o["vendor"], need, o["plan"]), "vendor": o["vendor"], "plan": o["plan"], "deal_id": o["deal_id"], "source_url": o["source_url"],
                       "checked_at": o["checked_at"], "quote": o["quote"]}
                if "unknown" in c:
                    unknown.append({**ref, "monthly_cost_usd": "unknown", "reason": c["unknown"], "assumptions": o["assumptions"]})
                elif "unsuitable" in c:
                    unsuitable.append({**ref, "reason": c["unsuitable"]})
                else:
                    priced.append(_line_from_offer(o, c))
            priced.sort(key=lambda x: (x["monthly_cost_usd"], x["vendor"], x["plan"]))
            untracked = (data.get("untracked") or {}).get(need, [])
        if exclude_manual_signup:
            excluded = [{"vendor": p["vendor"], "plan": p["plan"], "reason": "manual signup only"} for p in priced if p["manual_signup_only"]]
            priced = [p for p in priced if not p["manual_signup_only"]]
        stale_note = None
        if need == "gpu_hours" and priced:  # Gauge re28: a price older than 168 h never ranks by default
            from . import data_age as _da
            priced, old = _da.split_current(priced, None)
            if old:
                line["stale_prices"] = [_da.stale_option(o) for o in old]
                if not priced:
                    stale_note = _da.all_stale_note(len(old))
        # one row per vendor in alternatives (its cheapest suitable plan)
        best_per_vendor, seen = [], set()
        for p in priced:
            if p["vendor"] not in seen:
                seen.add(p["vendor"]); best_per_vendor.append(p)
        if best_per_vendor:
            line.update(status="priced", choice=best_per_vendor[0], monthly_cost_usd=best_per_vendor[0]["monthly_cost_usd"],
                        alternatives=best_per_vendor[1:1 + alternatives])
            if need == "gpu_hours" and (n := oos_caveat(priced)):
                line["availability_note"] = n
        else:
            line.update(status="unknown", choice=None, monthly_cost_usd="unknown", alternatives=[])
            if stale_note:
                line["note"] = stale_note
        uv = {}
        for u in unknown:
            uv.setdefault(u["vendor"], u)
        line.update(unknown_price=list(uv.values()), not_enough=unsuitable, excluded=excluded,
                    untracked_providers=untracked)
        lines.append(line)
    if not lines:
        raise StackError("every quantity is 0; give at least one need > 0")
    known = [l for l in lines if l["status"] == "priced"]
    manual_lines = [l["need"] for l in known if l["choice"]["manual_signup_only"]]
    return {
        "lines": lines,
        "total_monthly_usd": round(sum(l["monthly_cost_usd"] for l in known), 2),
        "total_is_complete": len(known) == len(lines),
        "unknown_needs": [l["need"] for l in lines if l["status"] != "priced"],
        "manual_signup_needs": manual_lines,
        "ranking": f"Per need, the {TRACKED} (vendors we don't track may cost less). Affiliate status is never a ranking factor.",
        "assumptions": ["Each need is priced on its own; plans that share one credit pool across needs aren't combined.",
                        "Monthly list prices before tax; free tiers count when the quantity fits.",
                        "'unknown' means the vendor doesn't publish the number; nothing is estimated.",
                        "Confirm on each source_url and get the user's approval before any paid signup."],
    }
