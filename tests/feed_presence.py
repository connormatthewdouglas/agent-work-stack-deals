"""Derive ranked vs held presence from the published GPU feed.

T41-12: auto-refresh / batch rows older than 48h leave `rates` and are listed in
`held_stale` with an honest age reason. Tests must not assume a vendor stays
ranked; they must still require the vendor to appear in rates or held_stale
(never silently dropped) and must not rank a held row.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"


def load_feed(path: Path | None = None) -> dict:
    return json.loads((path or FEED).read_text(encoding="utf-8"))


def mentions_hold(text: str) -> bool:
    """True when the page talks about a hold, not a coincidental 'threshold'."""
    return bool(re.search(r"\bheld\b", text or "", re.I))


def flatten_held(held: list | None, vendor: str | None = None, gpu: str | None = None) -> list[dict]:
    """Last-sourced held records as rate-like dicts, marked _held=True (never for ranking)."""
    out = []
    for h in held or []:
        if vendor and h.get("vendor") != vendor:
            continue
        for rec in h.get("records") or []:
            if gpu and rec.get("gpu") != gpu and not str(rec.get("gpu") or "").startswith(gpu + " "):
                continue
            row = {
                "advertiser": h.get("vendor"),
                "vendor": h.get("vendor"),
                "gpu": rec.get("gpu"),
                "vram_gb": rec.get("vram_gb"),
                "price_usd": rec.get("hourly_usd"),
                "hourly_usd": rec.get("hourly_usd"),
                "hourly_equiv_usd": rec.get("hourly_usd"),
                "tier": rec.get("tier"),
                "quote": rec.get("quote"),
                "evidence": rec.get("evidence") or {},
                "source_url": (rec.get("evidence") or {}).get("source_url") or h.get("source_url"),
                "checked_at": (rec.get("evidence") or {}).get("checked_at") or h.get("checked_at"),
                "verified_at": rec.get("verified_at") or (rec.get("evidence") or {}).get("checked_at") or h.get("checked_at"),
                "hold_reason": h.get("reason"),
                "expired": h.get("expired"),
                "deal_id": h.get("deal_id"),
                "_held": True,
            }
            out.append(row)
    return out


def ranked(feed: dict, vendor: str | None = None, gpu: str | None = None) -> list[dict]:
    rows = list(feed.get("rates") or [])
    if vendor:
        rows = [r for r in rows if r.get("advertiser") == vendor]
    if gpu:
        rows = [r for r in rows if r.get("gpu") == gpu or str(r.get("gpu") or "").startswith(gpu + " ")]
    return rows


def held_rows(feed: dict, vendor: str | None = None, gpu: str | None = None) -> list[dict]:
    return flatten_held(feed.get("held_stale"), vendor, gpu)


def require_in_feed(feed: dict, vendor: str, gpu: str | None = None) -> tuple[list[dict], list[dict]]:
    rs, hs = ranked(feed, vendor, gpu), held_rows(feed, vendor, gpu)
    assert rs or hs, f"{vendor}" + (f" {gpu}" if gpu else "") + " missing from rates and held_stale"
    return rs, hs


def lowest_on_demand(feed: dict, gpu: str, *, in_stock_only: bool = True) -> dict | None:
    """Cheapest ranked on-demand row for a GPU family name (e.g. 'RTX 4090', 'A100')."""
    rows = []
    for r in feed.get("rates") or []:
        name = r.get("gpu") or ""
        if not (name == gpu or name.startswith(gpu + " ")):
            continue
        if r.get("tier_class") != "on-demand" or r.get("interruptible"):
            continue
        av = r.get("availability") or {}
        if in_stock_only and av.get("in_stock") is False:
            continue
        if r.get("hourly_equiv_usd") is None:
            continue
        rows.append(r)
    if not rows:
        return None
    return min(rows, key=lambda r: (r["hourly_equiv_usd"], r["advertiser"], r["gpu"]))


def fresh_rates(vendor: str, deals_path=None) -> list[dict]:
    """Vendor rates rebuilt at the vendor file's checked_at (inside the 48h window)."""
    from datetime import datetime, timezone
    from core.gpu import load_vendor_files, build_rates
    deals = json.loads((deals_path or (ROOT / "deals.json")).read_text())["deals"]
    doc = next(d for d in load_vendor_files() if d["vendor"] == vendor)
    clock = datetime.fromisoformat(str(doc["checked_at"]).replace("Z", "+00:00"))
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=timezone.utc)
    return [r for r in build_rates(deals, now=clock)["rates"] if r["advertiser"] == vendor]


def assert_runcrate_coverage(feed, doc):
    """Account for every recorded offer, including the expired subset, at the build clock."""
    from collections import Counter
    from datetime import datetime, timedelta
    clock = datetime.fromisoformat(feed["feed_updated_at"].replace("Z", "+00:00"))
    def key(r):
        return (r["gpu"], r["vram_gb"], r["tier"], r["evidence"]["quote"],
                datetime.fromisoformat(r["evidence"]["checked_at"].replace("Z", "+00:00")))
    eligible, expired = Counter(), Counter()
    assert doc["records"] and not doc.get("stale")
    for r in doc["records"]:
        assert r["batch"] == "wider-gpu" and not r.get("stale")
        checked = datetime.fromisoformat(r["verified_at"].replace("Z", "+00:00"))
        assert checked == key(r)[-1]
        bucket = expired if clock - checked > timedelta(hours=48) else eligible
        bucket[key(r)] += 1
    held = [h for h in feed["held_stale"] if h["vendor"] == "Runcrate"]
    assert all(h.get("scope") == "record" and h["reason"].startswith("stale price") for h in held)
    mine = [r for r in feed["rates"] if r["advertiser"] == "Runcrate"]
    assert Counter(map(key, mine)) == eligible
    assert Counter(key(r) for h in held for r in h["records"]) == expired
    assert all(r["tier_class"] == "on-demand" and r["region"] and r["evidence"]["quote"] for r in mine)
    assert all(r["last_read"] == r["verified_at"] for r in mine)
