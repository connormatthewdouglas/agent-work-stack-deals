#!/usr/bin/env python3
"""Derive every figure used in the SEO batch-1 pages from the saved snapshots."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

# Refetch text and generated page.md live in the repo data pack, not next to this module.
DIR = Path(__file__).resolve().parents[2] / "data" / "hidden-costs" / "batch4"
SNAPSHOT_PRICES = DIR / "snapshots" / "gpu-prices.json"
SNAPSHOT_HISTORY = DIR / "snapshots" / "gpu-prices-history.json"

ET = ZoneInfo("America/New_York")
WEEK_START = date(2026, 11, 23)
WEEK_END = date(2026, 11, 28)  # last history snapshot; calendar week runs through Nov 29
WEEK_LABEL = "week of Nov 23, 2026"

# Worked example hour counts for the calculator page (assumptions, not measured jobs).
EXAMPLE_HOURS = (1, 8, 24)


def fmt_usd(value: float) -> str:
    """Format a feed price: keep significant decimals, always at least two for whole cents."""
    if value is None:
        raise ValueError("price is None")
    sign = "-" if value < 0 else ""
    v = abs(value)
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    if "." not in s:
        s = f"{s}.00"
    else:
        whole, frac = s.split(".")
        if len(frac) == 1:
            s = f"{whole}.{frac}0"
    return f"{sign}${s}"


def fmt_usd_mul(rate: float, hours: float) -> str:
    # Round the product to 4 decimal places, then format like other money figures.
    # All worked examples in this batch land on exact cents.
    product = rate * hours
    rounded = round(product + 0.0, 4)
    return fmt_usd(rounded)


def parse_iso(ts: str) -> datetime:
    t = ts.replace("Z", "+00:00")
    dt = datetime.fromisoformat(t)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def fmt_et(ts: str, with_utc: bool = True) -> str:
    dt = parse_iso(ts).astimezone(ET)
    # e.g. Nov 28, 2026, 2:02 AM ET
    minute = dt.strftime("%-I:%M")
    ampm = dt.strftime("%p").replace("AM", "AM").replace("PM", "PM")
    et_s = f"{dt.strftime('%b')} {dt.day}, {dt.year}, {minute} {ampm} ET"
    if not with_utc:
        return et_s
    utc = parse_iso(ts).astimezone(timezone.utc)
    utc_s = utc.strftime("%Y-%m-%d %H:%M UTC")
    return f"{et_s} ({utc_s})"


def fmt_et_short(ts: str) -> str:
    dt = parse_iso(ts).astimezone(ET)
    return f"{dt.strftime('%b')} {dt.day}, {dt.year}, {dt.strftime('%-I:%M')} {dt.strftime('%p')} ET"


def bucket(rate: dict) -> str:
    """Classify a live feed row or a history series (tier / tier_class / interruptible)."""
    tc = (rate.get("tier_class") or "").lower()
    tier = rate.get("tier") or ""
    tl = tier.lower()
    if tc == "reserved" or "reserv" in tl or "commit" in tl or (
        "month" in tl and "community" not in tl
    ) or "term contract" in tl:
        return "reserved"
    if "serverless" in tl or tc == "serverless":
        return "serverless"
    if (
        rate.get("interruptible")
        or tc in ("interruptible", "spot", "community")
        or "spot" in tl
        or "community" in tl
        or "preempt" in tl
    ):
        return "spot"
    if tc == "marketplace" or "marketplace" in tl or "aggregator" in tl:
        return "marketplace"
    if tc == "on-demand" or "on-demand" in tl or "on demand" in tl or "public cloud" in tl:
        return "on-demand"
    return "other"


def is_single_gpu(rate: dict) -> bool:
    count = rate.get("gpu_count")
    minimum = rate.get("min_gpus")
    if count is None:
        count = 1
    if minimum is None:
        minimum = 1
    return count == 1 and minimum == 1


def is_referral(rate: dict) -> bool:
    if rate.get("affiliate") is True:
        return True
    redeem = rate.get("redeem_url") or ""
    # Query-string referral markers used in this feed (ref, ref_id).
    if "ref=" in redeem or "ref_id=" in redeem:
        return True
    return False


def row_from_rate(r: dict) -> dict:
    price = r.get("hourly_equiv_usd")
    if price is None:
        price = r.get("price_usd")
    verified = r.get("verified_at") or r.get("checked_at")
    return {
        "vendor": r["advertiser"],
        "gpu": r.get("gpu"),
        "canonical_model": r.get("canonical_model"),
        "form_factor": r.get("form_factor") or "not stated",
        "vram_gb": r.get("vram_gb"),
        "tier": r.get("tier"),
        "tier_class": r.get("tier_class"),
        "interruptible": bool(r.get("interruptible")),
        "gpu_count": r.get("gpu_count") or 1,
        "min_gpus": r.get("min_gpus") or 1,
        "single_gpu": is_single_gpu(r),
        "price_usd": price,
        "price": fmt_usd(price) if price is not None else None,
        "verified_at": verified,
        "verified_et": fmt_et_short(verified) if verified else "unverified",
        "source_url": r.get("source_url"),
        "redeem_url": r.get("redeem_url"),
        "referral": is_referral(r),
        "bucket": bucket(r),
        "deal_id": r.get("deal_id"),
    }


def price_on(points: list[dict], day: date) -> dict | None:
    ds = day.isoformat()
    last = None
    for p in points:
        if p["date"] <= ds:
            last = p
        else:
            break
    return last


def load_snapshots() -> tuple[dict, dict]:
    prices = json.loads(SNAPSHOT_PRICES.read_text())
    history = json.loads(SNAPSHOT_HISTORY.read_text())
    return prices, history



# ---------------------------------------------------------------- batch 2 ----
# slug -> (canonical_model in feed, display name)
GPUS = {
    "H200": ("H200", "H200"),
    "RTX 4090": ("RTX 4090", "RTX 4090"),
    "RTX A6000": ("RTX A6000", "RTX A6000"),
    "B200": ("B200", "B200"),
}
SLUGS = {
    "H200": "/reports/cheapest-h200-week-of-2026-11-23/",
    "RTX 4090": "/reports/cheapest-rtx-4090-week-of-2026-11-23/",
    "RTX A6000": "/reports/cheapest-rtx-a6000-week-of-2026-11-23/",
    "B200": "/reports/cheapest-b200-week-of-2026-11-23/",
    "cost": "/cost/stable-diffusion-or-llm-inference-hourly/",
}
DIRS = {
    "H200": "cheapest-h200-week-of-2026-11-23",
    "RTX 4090": "cheapest-rtx-4090-week-of-2026-11-23",
    "RTX A6000": "cheapest-rtx-a6000-week-of-2026-11-23",
    "B200": "cheapest-b200-week-of-2026-11-23",
    "cost": "stable-diffusion-or-llm-inference-hourly",
}
# Calculator columns: (key, canonical_model, label, optional row predicate)
CALC_GPUS = [
    ("rtx4090", "RTX 4090", "RTX 4090 (24 GB)", None),
    ("rtxa6000", "RTX A6000", "RTX A6000 (48 GB)", None),
    ("l4", "L4", "L4 (24 GB)", None),
    ("l40s", "L40S", "L40S (48 GB)", None),
]


def cheapest_ties(rows: list[dict], buck: str) -> list[dict]:
    """All single-GPU rows in `buck` tied at the minimum price (sorted by vendor)."""
    c = [r for r in rows if r["bucket"] == buck and r["single_gpu"] and r["price_usd"] is not None]
    if not c:
        return []
    m = min(r["price_usd"] for r in c)
    return sorted([r for r in c if r["price_usd"] == m], key=lambda r: (r["vendor"], r["gpu"] or ""))


def rows_for(prices: dict, canonical: str) -> list[dict]:
    rows = [row_from_rate(r) for r in prices["rates"] if r.get("canonical_model") == canonical]
    rows.sort(key=lambda x: (x["price_usd"] is None, x["price_usd"] or 0, x["vendor"], x["gpu"] or ""))
    return rows


def week_days() -> list[date]:
    d, out = WEEK_START, []
    while d <= WEEK_END:
        out.append(d)
        d += timedelta(days=1)
    return out


def history_changes(history: dict, gpu_names: set[str]) -> list[dict]:
    out = []
    for c in history["changes"]:
        if c.get("event_type") == "rekey":  # P92: not a price move
            continue
        if not (WEEK_START.isoformat() <= c["date"] <= WEEK_END.isoformat()) or c.get("gpu") not in gpu_names:
            continue
        out.append({
            "date": c["date"], "vendor": c["vendor"], "gpu": c["gpu"], "tier": c["tier"],
            "from_hourly_usd": c.get("from_hourly_usd"), "to_hourly_usd": c.get("to_hourly_usd"),
            "from_price": fmt_usd(c["from_hourly_usd"]) if c.get("from_hourly_usd") is not None else None,
            "to_price": fmt_usd(c["to_hourly_usd"]) if c.get("to_hourly_usd") is not None else None,
            "change_pct": c.get("change_pct"), "status": c.get("status"),
            "source_url": c.get("source_url"),
        })
    out.sort(key=lambda x: (x["date"], x["vendor"], x["gpu"], x["tier"]))
    return out


def daily_cheapest(history: dict, gpu_names: set[str], buck: str) -> list[dict]:
    """Per snapshot day: cheapest single-GPU ranked row(s) in a bucket, ties kept."""
    series = [s for s in history["series"] if s.get("gpu") in gpu_names and s.get("gpu_count") == 1]
    out = []
    for day in week_days():
        cands = []
        for s in series:
            p = price_on(s["points"], day)
            if not p or p.get("status") != "ranked" or p.get("hourly_usd") is None:
                continue
            if bucket({"tier": s.get("tier")}) != buck:
                continue
            cands.append((p["hourly_usd"], s["vendor"]))
        if not cands:
            out.append({"date": day.isoformat(), "price_usd": None, "price": None, "vendors": [], "n": 0})
            continue
        m = min(c[0] for c in cands)
        out.append({"date": day.isoformat(), "price_usd": m, "price": fmt_usd(m),
                    "vendors": sorted({c[1] for c in cands if c[0] == m}), "n": len(cands)})
    return out


def build_figures(prices: dict | None = None, history: dict | None = None) -> dict:
    if prices is None or history is None:
        sp, sh = load_snapshots()
        prices = prices if prices is not None else sp
        history = history if history is not None else sh
    fam = {}
    for key, (canon, _name) in GPUS.items():
        rows = rows_for(prices, canon)
        names = {r["gpu"] for r in rows}
        by = {}
        for b in ("on-demand", "spot", "marketplace", "serverless", "reserved", "other"):
            g = [r for r in rows if r["bucket"] == b]
            by[b] = {"all": g, "single": [r for r in g if r["single_gpu"]], "multi": [r for r in g if not r["single_gpu"]]}
        fam[key] = {
            "canonical": canon, "rows": rows, "rate_count": len(rows),
            "vendors": sorted({r["vendor"] for r in rows}), "vendor_count": len({r["vendor"] for r in rows}),
            "by_bucket": by,
            "od_ties": cheapest_ties(rows, "on-demand"),
            "spot_ties": cheapest_ties(rows, "spot"),
            "daily_od": daily_cheapest(history, names, "on-demand"),
            "changes": history_changes(history, names),
        }
    calc = {"hours": list(EXAMPLE_HOURS), "hours_per_month": prices["hours_per_month"], "columns": [], "cells": {}}
    for key, canon, label, _ in CALC_GPUS:
        ties = cheapest_ties(rows_for(prices, canon), "on-demand")
        if not ties:
            raise RuntimeError(f"no single-GPU on-demand row for {canon}")
        row = ties[0]
        calc["columns"].append({"key": key, "label": label, "canonical": canon, "row": row,
                                "tied_vendors": [t["vendor"] for t in ties]})
        calc["cells"][key] = {str(h): {"usd": round(row["price_usd"] * h, 4), "display": fmt_usd_mul(row["price_usd"], h)}
                              for h in EXAMPLE_HOURS}
    calc["cells_month"] = {c["key"]: fmt_usd_mul(c["row"]["price_usd"], calc["hours_per_month"]) for c in calc["columns"]}
    sid = [s for s in history["snapshot_ids"] if WEEK_START.isoformat() <= s[:10] <= WEEK_END.isoformat()]
    return {
        "week_label": WEEK_LABEL, "week_start": WEEK_START.isoformat(), "week_end_snapshot": WEEK_END.isoformat(),
        "week_end_calendar": "2026-11-29",
        "feed_updated_at": prices["feed_updated_at"], "feed_updated_at_et": fmt_et(prices["feed_updated_at"]),
        "prices_verified_through": prices["prices_verified_through"],
        "prices_verified_through_et": fmt_et(prices["prices_verified_through"]),
        "license": prices["license"], "snapshot_ids_this_week": sid, "history_snapshot_count_this_week": len(sid),
        "families": fam, "calculator": calc, "slugs": SLUGS,
        "mcp": {
            "hosted_url": "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme",
            "hosted_add": 'claude mcp add --transport http lantern-works-gpu-prices "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme"',
            "uvx_add": "claude mcp add lantern-works-deals -- uvx lantern-works-deals-mcp",
            "uvx_command": "uvx lantern-works-deals-mcp",
            "install_docs": "https://thelanternworks.com/install/", "api_docs": "https://thelanternworks.com/api/",
        },
        "links": {"hub": "https://thelanternworks.com/gpu/", "cost": "https://thelanternworks.com/cost/",
                  "calc": "https://thelanternworks.com/tools/gpu-cost-calculator/"},
    }
