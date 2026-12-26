"""Lium's on-demand "flex" tier is not serverless, and a record's listing_url becomes the published redeem_url.

Lium flex rows are on-demand node rentals (the provider cannot reclaim the node), so the bare word "flex" in the tier
label must not hold them as serverless. RunPod/Modal-style "Flex" tiers and any explicit "serverless" tier stay held.
A record that carries listing_url (the human rent page) publishes it as redeem_url; source_url and
evidence.source_url stay the provenance URL."""
import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
from core import deals, gpu  # noqa: E402
from core.cost_per_job import estimate_job_cost  # noqa: E402
from core.serverless import rate_reason, row_reason  # noqa: E402

LIUM_DOC = json.loads((ROOT / "data" / "gpu_pricing" / "lium.json").read_text(encoding="utf-8"))
NODES_API = "https://lium.io/api/public/v1/nodes"
MODEL = "RTX 4090"  # a Lium model whose secure row has no multi-GPU minimum
FLEX_CAVEAT = "may move to other GPUs of the same model and count, with a short break"
# Tier labels as the Lium collector writes them.
LIUM_FLEX = f"Marketplace flex node (on-demand; provider cannot reclaim it; {FLEX_CAVEAT})"
LIUM_FLEX_LOWMIN = f"Marketplace flex node (on-demand; provider cannot reclaim it; {FLEX_CAVEAT}; lowest minimum bill)"
RENT_PAGE = "https://lium.io/browse-pods/11955807-c4ec-47ba-a73d-218409ff5b76"
NOW = datetime.fromisoformat(LIUM_DOC["checked_at"]).astimezone(timezone.utc)
_ABSENT = object()


def _lium_record(tier, *, listing_url=RENT_PAGE, price=0.5, **kw):
    base = next(r for r in LIUM_DOC["records"] if r["gpu"] == MODEL and r["tier"] == "Marketplace secure node")
    r = copy.deepcopy(base)
    r.update(tier=tier, price_usd=price, hourly_usd=price, interruptible=False, min_gpus=1, gpu_count=1)
    r.pop("server_hourly_usd", None)
    r["quote"] = r["evidence"]["quote"] = f"Lium nodes API: {MODEL} [{tier}] ${price}/hr"
    if listing_url is _ABSENT:
        r.pop("listing_url", None)
    else:
        r["listing_url"] = listing_url
    r.update(kw)
    return r


def _build(records, deals_list=None, deal_id=None):
    doc = copy.deepcopy(LIUM_DOC)
    doc["records"] = records
    if deal_id:
        doc["deal_id"] = deal_id
    out = gpu.build_rates(deals_list or [], [doc], now=NOW)
    assert not out.get("problems"), out.get("problems")
    return out


def _rate(tier, advertiser="Lium", **kw):
    r = {"advertiser": advertiser, "tier": tier, "interruptible": False, "billing_unit": "hourly",
         "billing": "per hour while running"}
    r.update(kw)
    return r


# ---- serverless classification ----

LIUM_FLEX_LABELS = [LIUM_FLEX, LIUM_FLEX_LOWMIN, "On-demand (flex)", "Flex", "flex", "FLEX", "Marketplace Flex node"]


@pytest.mark.parametrize("tier", LIUM_FLEX_LABELS)
@pytest.mark.parametrize("vendor_key", ["advertiser", "vendor", "provider"])
def test_lium_on_demand_flex_is_not_serverless(tier, vendor_key):
    r = _rate(tier)
    r.pop("advertiser")
    r[vendor_key] = "Lium"
    assert rate_reason(r) is None
    assert row_reason(r) is None


@pytest.mark.parametrize("advertiser,tier", [
    ("RunPod", "Flex"),
    ("RunPod", "Serverless flex"),
    ("Modal", "Flex"),
    ("Modal", "Serverless, preemptible (per second)"),
    ("Koyeb", "Serverless GPU instance (per-second billing)"),
    ("SomeVendor", "Flex workers"),
    ("Lium", "Serverless Flex"),
    ("Lium", "Lium serverless flex"),
    ("Lium", "Serverless"),
])
def test_other_flex_and_serverless_tiers_stay_serverless(advertiser, tier):
    assert rate_reason(_rate(tier, advertiser)) is not None


def test_lium_flex_with_other_serverless_signal_is_still_held():
    assert rate_reason(_rate(LIUM_FLEX, price_per_second_usd=0.001)) is not None
    assert rate_reason(_rate("flex per second")) is not None
    assert rate_reason(_rate("flex", billing="scale-to-zero")) is not None
    assert row_reason({"vendor": "Lium", "tier": "flex", "price_usd_sec": 0.001}) is not None
    assert row_reason({"vendor": "Lium", "tier": "flex", "note": "serverless endpoint"}) is not None


def test_flex_without_vendor_keeps_old_rule():
    assert rate_reason({"tier": LIUM_FLEX, "interruptible": False, "billing_unit": "hourly"}) is not None
    assert row_reason({"tier": "flex"}) is not None


def test_lium_flex_row_is_ranked_by_compare_not_held():
    feed = _build([_lium_record(LIUM_FLEX, price=0.50),
                   _lium_record("Marketplace secure node", listing_url=_ABSENT, price=0.90)])
    out = deals.compare_gpu_prices(feed, MODEL, now=NOW, limit=25)
    ranked = [(r["advertiser"], r["tier"]) for r in out["results"]]
    assert ("Lium", LIUM_FLEX) in ranked, (ranked, out.get("summary"))
    held = [(h["vendor"], h["tier"]) for h in out.get("held_serverless", [])]
    assert ("Lium", LIUM_FLEX) not in held
    flex = next(r for r in out["results"] if r["tier"] == LIUM_FLEX)
    assert flex["redeem_url"] == RENT_PAGE
    job = estimate_job_cost(feed, MODEL, 1, job_hours=1, now=NOW, top_n=25)
    assert ("Lium", LIUM_FLEX) not in [(h["vendor"], h["tier"]) for h in job.get("held_serverless", [])]
    avail = deals.find_available_gpus(feed, MODEL, now=NOW, limit=25, on_demand_only=False)
    rows = [r for k in ("available", "unknown", "sold_out") for r in avail.get(k, []) if isinstance(r, dict)]
    flex_rows = [r for r in rows if r.get("tier") == LIUM_FLEX]
    assert flex_rows, {k: avail.get(k) for k in ("excluded_serverless", "excluded_non_on_demand")}
    # find_available_gpus rows carry source_url only (no redeem_url field), so nothing rewrites the link there


def test_runpod_and_modal_flex_rows_stay_in_held_serverless():
    feed = copy.deepcopy(_build([_lium_record("Marketplace secure node", listing_url=_ABSENT, price=0.90)]))
    template = feed["rates"][0]
    others = {("RunPod", "Flex"), ("Modal", "Flex"), ("Lium", "Serverless Flex")}
    for adv, tier in sorted(others):
        feed["rates"].append(dict(copy.deepcopy(template), advertiser=adv, tier=tier, price_usd=0.10,
                                  hourly_equiv_usd=0.10))
    out = deals.compare_gpu_prices(feed, MODEL, now=NOW, limit=25)
    held = {(h["vendor"], h["tier"]) for h in out.get("held_serverless", [])}
    assert others <= held, held
    ranked = {(r["advertiser"], r["tier"]) for r in out["results"]}
    assert not ranked & others


# ---- redeem_url / listing_url ----

def test_listing_url_becomes_redeem_url_and_provenance_is_unchanged():
    feed = _build([_lium_record("Marketplace secure node", listing_url=RENT_PAGE)])
    (rate,) = feed["rates"]
    assert rate["redeem_url"] == RENT_PAGE
    assert rate["source_url"] == NODES_API
    assert rate["evidence"]["source_url"] == NODES_API
    out = deals.compare_gpu_prices(feed, MODEL, now=NOW, limit=25)
    row = next(r for r in out["results"] if r["advertiser"] == "Lium")
    assert row["redeem_url"] == RENT_PAGE and row["source_url"] == NODES_API
    assert row["evidence"]["source_url"] == NODES_API


@pytest.mark.parametrize("listing", [_ABSENT, None, "", "   ", 7])
def test_missing_or_blank_listing_url_falls_back_to_source_url(listing):
    feed = _build([_lium_record("Marketplace secure node", listing_url=listing)])
    (rate,) = feed["rates"]
    assert rate["redeem_url"] == rate["source_url"] == NODES_API


def test_listing_url_is_stripped():
    feed = _build([_lium_record("Marketplace secure node", listing_url=f"  {RENT_PAGE}  ")])
    assert feed["rates"][0]["redeem_url"] == RENT_PAGE


def test_deal_redeem_url_still_wins_over_listing_url():
    out = _build([_lium_record("Marketplace secure node", listing_url=RENT_PAGE)],
                 [{"id": "deal-lium-test", "redeem_url": "https://lium.io/?ref=deal"}], deal_id="deal-lium-test")
    assert out["rates"][0]["redeem_url"] == "https://lium.io/?ref=deal"
