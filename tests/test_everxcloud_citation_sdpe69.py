"""SDPE-69 (Bjorn ask-r24lnc, Dec 24 2026): EverXCloud citations point at EverXCloud's human-readable live price list.

The collector still reads the machine feed https://everxcloud.ai/pricing.json (kept in source_detail with offer_id and
payload sha256). The importer cites https://everxcloud.ai/pricing.md, EverXCloud's own Markdown rendering of the same
live list (same updated_at and prices), so the linked "Direct link" / vendor quote opens a readable page. Per-model
pages (/en/gpu/<slug>) are not used: their CDN/prerender copies were observed stale against the live list.
No check time is changed by the citation mapping.
"""
import copy
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scout"))
sys.path.insert(0, str(ROOT / "scripts"))
import import_scout_wider as imp  # noqa: E402
import wider_gpu as w  # noqa: E402

RAW = json.loads((ROOT / "scout" / "fixtures" / "everxcloud_pricing_20261224.json").read_text())
UPDATED = datetime.fromisoformat(RAW["updated_at"].replace("Z", "+00:00"))
FEED = "https://everxcloud.ai/pricing.json"
HUMAN = "https://everxcloud.ai/pricing.md"


def _batch(payload=RAW):
    rows, _ = w.everxcloud_rows(payload, "2026-12-24T10:20:00Z", now=UPDATED + timedelta(minutes=2))
    return rows


def _old_doc():
    """Vendor file as stored before SDPE-69: vendor-level citation is the machine feed."""
    return {
        "vendor": "EverXCloud", "deal_id": None, "source_url": FEED, "checked_at": "2026-12-24T10:18:03Z",
        "billing_granularity": None,
        "extras": {"egress": {"status": "unknown", "text": "Not published in pricing.json.", "source_url": FEED,
                              "checked_at": "2026-12-24T10:18:03Z"}},
        "records": [],
    }


def _by_offer(doc):
    return {re.search(r"offer_id=(\S+)", r["source_detail"]).group(1): r for r in doc["records"]}


def test_citation_constants():
    assert imp.EVERXCLOUD_FEED_URL == FEED
    assert imp.EVERXCLOUD_CITATION_URL == HUMAN
    assert "?" not in HUMAN and HUMAN.startswith("https://")


def test_imported_rows_cite_human_readable_live_list_and_keep_machine_feed_in_detail():
    out, _, _ = imp.apply({"EverXCloud": _old_doc()}, _batch())
    doc = out["EverXCloud"]
    assert doc["records"]
    for r in doc["records"]:
        assert r["source_url"] == r["evidence"]["source_url"] == HUMAN
        assert r["source_detail"].startswith(FEED + " offer_id=")
        assert "payload sha256" in r["source_detail"]
    assert doc["source_url"] == HUMAN


def test_citation_mapping_never_changes_check_times():
    rows = _batch()
    out, _, _ = imp.apply({"EverXCloud": _old_doc()}, rows)
    seen = {r["offer_id"]: r["verified_at"] for r in rows}
    for oid, r in _by_offer(out["EverXCloud"]).items():
        assert r["verified_at"] == r["checked_at"] == r["evidence"]["checked_at"] == seen[oid]
    # vendor-level and extras check times are untouched by the URL-only vendor citation change
    assert out["EverXCloud"]["checked_at"] == "2026-12-24T10:18:03Z"
    assert out["EverXCloud"]["extras"]["egress"]["checked_at"] == "2026-12-24T10:18:03Z"


def test_l40s_and_rtx_a6000_prices_come_from_the_feed_row_and_cite_the_human_list():
    rows = {r["offer_id"]: r for r in _batch()}
    out, _, _ = imp.apply({"EverXCloud": _old_doc()}, list(rows.values()))
    recs = _by_offer(out["EverXCloud"])
    offers = {o["offer_id"]: o for o in RAW["offers"]}
    # the Dec 24 fixture predates the RTX A6000 premium row; check whichever of the two it carries
    checked = 0
    for oid, gpu in (("l40s-48gb-premium", "L40S"), ("rtx-a6000-48gb-premium", "RTX A6000")):
        if oid not in offers:
            continue
        checked += 1
        r = recs[oid]
        assert r["gpu"] == gpu and r["tier"] == "On-demand (Premium)"
        assert r["price_usd"] == r["hourly_usd"] == offers[oid]["price_usd_per_gpu_hour"] == rows[oid]["price_usd_hr"]
        assert ("$" + str(offers[oid]["price_usd_per_gpu_hour"]) + "/GPU-hr") in r["quote"]
        assert r["source_url"] == HUMAN
    assert checked >= 1


def test_repo_l40s_and_rtx_a6000_rows_quote_their_published_price_and_cite_human_list():
    doc = json.loads((ROOT / "data" / "gpu_pricing" / "everxcloud.json").read_text())
    rows = {r["gpu"]: r for r in doc["records"] if r["tier"] == "On-demand (Premium)"}
    for gpu, oid in (("L40S", "l40s-48gb-premium"), ("RTX A6000", "rtx-a6000-48gb-premium")):
        if gpu not in rows:
            continue  # a model missing from the live feed is dropped by the importer, never carried forward
        r = rows[gpu]
        assert ("offer_id=" + oid) in r["source_detail"]
        assert ("$" + str(r["hourly_usd"]) + "/GPU-hr") in r["quote"]
        assert r["source_url"] == HUMAN
    assert "L40S" in rows


def test_price_change_in_feed_flows_through_with_same_citation():
    payload = copy.deepcopy(RAW)
    for o in payload["offers"]:
        if o["offer_id"] == "l40s-48gb-premium":
            o["price_usd_per_gpu_hour"] = 0.91
    out, _, _ = imp.apply({"EverXCloud": _old_doc()}, _batch(payload))
    r = _by_offer(out["EverXCloud"])["l40s-48gb-premium"]
    assert r["price_usd"] == 0.91 and "$0.91/GPU-hr" in r["quote"] and r["source_url"] == HUMAN


def test_other_vendors_citations_are_not_remapped():
    rows = [dict(r, vendor="Runcrate") for r in _batch()[:1]]
    rec, why = imp.normalize_ex(rows[0])
    if rec is not None:
        assert rec["source_url"] != HUMAN


def test_repo_everxcloud_file_cites_human_readable_list_and_quote_carries_price():
    doc = json.loads((ROOT / "data" / "gpu_pricing" / "everxcloud.json").read_text())
    assert doc["source_url"] == HUMAN
    assert doc["records"]
    for r in doc["records"]:
        assert r["source_url"] == r["evidence"]["source_url"] == HUMAN
        assert r["source_detail"].startswith(FEED)
        amts = {float(x) for x in re.findall(r"\$\s*([0-9][0-9,]*\.?[0-9]*)", r["quote"])}
        assert r["hourly_usd"] in amts


def test_published_feed_everxcloud_rates_link_human_readable_list():
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())
    ex = [r for r in feed["rates"] if r.get("advertiser") == "EverXCloud"]
    assert ex
    for r in ex:
        assert r["source_url"] == HUMAN and r["redeem_url"] == HUMAN
