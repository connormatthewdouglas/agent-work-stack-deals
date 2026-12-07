"""SDPE-27: GPUhub price-only rows from one dated capture of the official rendered pricing page."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = json.loads((ROOT / "data/gpu_pricing/gpuhub.json").read_text())
FIXTURE = (ROOT / "tests/fixtures/sdpe27-gpuhub-pricing-capture-2026-11-28.txt").read_text()
URL = "https://gpuhub.com/pricing"
CAPTURED = "2026-11-28T22:10:24+00:00"
STD_NOTE_FRAG = "Availability verified Nov 28, 2026, 05:07 PM"


def test_manual_snapshot_uses_existing_convention():
    assert DOC["vendor"] == "GPUhub" and DOC["source_url"] == URL
    assert DOC["checked_at"] == CAPTURED
    ms = DOC["manual_snapshot"]
    assert ms["captured_at"] == CAPTURED
    assert "manual snapshot" in ms["reason"]
    assert "gpuhub-capture/01_hero_rtx4080.png" in ms["reason"]
    assert len(ms["captures"]) == 5
    assert all(p.endswith(".png") and "gpuhub-capture" in p for p in ms["captures"])


def test_only_faithful_existing_feed_classes_are_listed():
    recs = DOC["records"]
    assert {(r["gpu"], r["vram_gb"], r["price_usd"]) for r in recs} == {
        ("RTX 5090", 32, 0.52),
        ("RTX PRO 6000", 96, 1.38),
    }
    assert all(r["billing_unit"] == "hourly" and r["hourly_usd"] == r["price_usd"] for r in recs)
    assert all(r["interruptible"] is False and r["tier"] == "On-demand GPU (per GPU hour)" for r in recs)
    assert not any("region" in r for r in recs)
    # left out (no matching feed class): 4080 SUPER 32GB, 4090 48GB, 5090D, PRO 6000D 84GB, A800
    left = ("4080", "4090", "5090D", "6000D", "A800")
    assert not any(any(s in r["gpu"] for s in left) for r in recs)


def test_quotes_are_verbatim_in_the_dated_capture_transcript():
    for r in DOC["records"]:
        assert r["quote"] in FIXTURE
        assert r["evidence"]["quote"] == r["quote"]
        assert r["source_url"] == URL and r["evidence"]["source_url"] == URL
        assert r["checked_at"] == r["verified_at"] == r["evidence"]["checked_at"] == CAPTURED
        assert f"US${r['price_usd']:.2f}" in r["quote"]
        assert "Available" in r["quote"]  # the page's label is cited, not used as a stock claim


def test_page_availability_stamp_is_in_the_transcript_but_not_a_feed_claim():
    assert STD_NOTE_FRAG in FIXTURE
    assert "Available" in FIXTURE
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())

    def walk(o):
        if isinstance(o, dict):
            if o.get("advertiser") == "GPUhub":
                yield o
            for v in o.values():
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)

    rows = list(walk(feed))
    if not rows:
        # Past hold_after (snapshot + 7 days) the manual snapshot expires: the rows leave `rates` and the vendor is
        # held with its source evidence kept. Expiry is honest, so the contract is "ranked with the stamp, or held".
        held = [h for h in feed["held_stale"] if h["vendor"] == "GPUhub"]
        assert held and all(h.get("expired") is not False for h in held), "GPUhub rows vanished without a held_stale entry"
        assert sum(len(h["records"]) for h in held) == 2
        return
    assert len(rows) == 2
    for r in rows:
        a = r.get("availability") or {}
        assert a.get("in_stock") is None and a.get("status") == "unknown", r
        assert r.get("price_check") == "manual snapshot"
        assert r.get("snapshot_at")
        assert r.get("verified_at") == "2026-11-28T22:10:24Z" or r.get("verified_at") == CAPTURED
        assert r.get("region") in (None, "") or "region" not in r
