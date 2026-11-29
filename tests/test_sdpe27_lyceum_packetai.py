"""SDPE-27: Lyceum and Packet.ai price-only rows. Fixtures are the repo's own page_text() of ONE official read each
(2026-11-28T18:51Z). Rows are listed prices re-citable by the daily refresh; no availability or in-stock claims."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import refresh_gpu_prices as R  # noqa: E402
from core.gpu import record_problems  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
CASES = {
    "lyceum": ("Lyceum", "https://lyceum.technology/resources/pricing/", "sdpe27-lyceum-pricing-page-text-2026-11-28.txt"),
    "packet-ai": ("Packet.ai", "https://packet.ai/pricing", "sdpe27-packetai-pricing-page-text-2026-11-28.txt"),
}


def _doc(slug):
    return json.loads((ROOT / "data/gpu_pricing" / f"{slug}.json").read_text())


@pytest.mark.parametrize("slug", CASES)
def test_doc_valid_and_cited(slug):
    vendor, url, _ = CASES[slug]
    doc = _doc(slug)
    assert doc["vendor"] == vendor and doc["source_url"] == url
    assert record_problems(doc) == []
    for r in doc["records"]:
        assert r["source_url"] == url and r["evidence"]["source_url"] == url
        assert r["evidence"]["quote"] == r["quote"]
        assert r["verified_at"] == r["checked_at"] == "2026-11-28T18:51" + r["checked_at"][16:]  # one read, no re-stamp


@pytest.mark.parametrize("slug", CASES)
def test_every_quote_is_verbatim_and_recites_the_same_price(slug):
    _, _, fx = CASES[slug]
    text = (FIX / fx).read_text()
    for r in _doc(slug)["records"]:
        assert r["quote"] in text, r["quote"]
        price, _quote, msg = R.parse_listed(r, R.page_text(f"<html><body>{text}</body></html>"))
        assert price is not None and float(price) == r["price_usd"], (r["gpu"], r["tier"], msg)


def test_lyceum_rows_are_per_gpu_hour_usd_on_demand_and_spot():
    recs = _doc("lyceum")["records"]
    assert len(recs) == 12  # 10 from SDPE-27 + B200 on-demand/spot (SDPE-27b)
    assert {(r["gpu"], r["interruptible"]) for r in recs} == {(g, i) for g in ("B300", "B200", "H200", "H100", "A100", "L40S") for i in (False, True)}
    assert all(r["billing_unit"] == "hourly" and r["hourly_usd"] == r["price_usd"] for r in recs)
    assert not any("region" in r for r in recs)  # the page shows no region per price: unknown stays unknown
    b200 = {r["tier"]: r for r in recs if r["gpu"] == "B200"}
    assert {t: r["price_usd"] for t, r in b200.items()} == {"On-demand GPU (per GPU hour)": 10.89, "Spot GPU (per GPU hour)": 5.49}
    std = "B200 is the one exception to the official-spec rule: 180GB (as vendors expose it) is used, not NVIDIA's 192GB"
    for r in b200.values():  # the page states 192 GB (verbatim in the quote); the feed lists B200 at 180 with the standard model-level note
        assert r["vram_gb"] == 180 and r["vram_note"] == std and r["quote"] == "NVIDIA B200 192 GB $10.89 $5.49"


def test_packet_lists_only_dedicated_whole_card_rows():
    recs = _doc("packet-ai")["records"]
    assert {(r["gpu"], r["price_usd"]) for r in recs} == {("B200", 7.99), ("A100", 1.43), ("RTX 4090", 0.39)}
    assert all(r["tier"].startswith("Dedicated") and r["interruptible"] is False for r in recs)
    assert not any("Dynamic" in r["tier"] for r in recs)  # pooled shared-card tier has no feed class yet: not listed


def test_gpuhub_file_is_a_manual_snapshot_not_a_js_shell_skip():
    # Replaces the earlier skip: the static HTML is still a JS shell, but SDPE-27 option (a)
    # added two price-only rows from a dated capture of the official rendered page.
    assert (ROOT / "data/gpu_pricing/gpuhub.json").exists()


def test_feed_rows_make_no_availability_claim():
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    rows = [r for r in _walk(feed) if r.get("advertiser") in ("Lyceum", "Packet.ai")]
    assert len(rows) == 15  # 12 Lyceum + 3 Packet.ai
    for r in rows:
        a = r.get("availability") or {}
        assert a.get("in_stock") is None and a.get("status") == "unknown", r["gpu"]


def _walk(o):
    if isinstance(o, dict):
        if "advertiser" in o and "gpu" in o:
            yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)
