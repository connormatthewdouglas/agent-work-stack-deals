"""P57: Hot Aisle MI300X shows $2.99 new allocations, grandfathered $1.99, with sources."""
from __future__ import annotations

import html as html_lib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import gpu_display_notes as gdn  # noqa: E402
from tests.feed_presence import require_in_feed, ranked, held_rows, load_feed, mentions_hold

PHRASE = "$2.99 new allocations, grandfathered $1.99"
PRICING = "https://hotaisle.xyz/pricing/"
BLOG = "https://hotaisle.xyz/blog/why-we-raised-our-mi300x-price"


def _ha(**extra):
    row = {
        "advertiser": "Hot Aisle",
        "gpu": "MI300X",
        "tier": "On-demand VM (1, 2 or 4 GPU)",
        "price_usd": 2.99,
        "hourly_equiv_usd": 2.99,
        "source_url": PRICING,
    }
    row.update(extra)
    return row


def test_note_matches_hot_aisle_mi300x_at_listed_price():
    note = gdn.note_for(_ha())
    assert note and note["phrase"] == PHRASE
    assert gdn.source_urls(_ha()) == [PRICING, BLOG]
    assert note.get("capacity_note") is None


def test_note_does_not_apply_to_other_vendors_or_a_moved_price():
    assert gdn.note_for(_ha(advertiser="DigitalOcean GPU Droplets")) is None
    assert gdn.note_for(_ha(gpu="MI355X")) is None
    assert gdn.note_for(_ha(price_usd=3.49, hourly_equiv_usd=3.49)) is None
    assert gdn.note_for(_ha(price_usd=1.99, hourly_equiv_usd=1.99)) is None


def test_annotate_keeps_unit_on_the_ranked_amount():
    # '$2.99/hr' must stay parseable as an hourly rate (test_audit_derived).
    text = gdn.annotate_price_text("$2.99/hr", _ha())
    assert text == "$2.99/hr new allocations, grandfathered $1.99"
    assert gdn.annotate_price_text(text, _ha()) == text
    bare = gdn.annotate_price_text("$2.99", _ha())
    assert bare == PHRASE
    assert gdn.annotate_price_text(bare, _ha()) == bare


def test_html_links_both_sources_and_omits_capacity_claim():
    def esc(s):
        return html_lib.escape(s, quote=True)

    html = gdn.annotate_price_html("$2.99", _ha(), esc)
    assert PHRASE.replace("$2.99 new allocations", "").strip()  # sanity
    assert ">$2.99 new allocations</a>, <a " in html
    assert ">grandfathered $1.99</a>" in html
    assert f'href="{PRICING}"' in html and f'href="{BLOG}"' in html
    assert 'rel="noopener"' in html
    assert "waitlist" not in html.lower()
    assert "100% capacity" not in html.lower()
    assert "checked daily" not in html.lower()
    # Dated attributes stay honest.
    assert "checked 2026-11-28" in html
    assert "published 2026-07-14" in html


def test_rental_and_vendor_pages_show_wording_and_sources():
    rental = ROOT / "gpu" / "mi300x-rental-price" / "index.html"
    vendor = ROOT / "reports" / "vendors" / "hot-aisle" / "index.html"
    cheapest = ROOT / "gpu" / "cheapest-mi300x-rental" / "index.html"
    assert rental.is_file() and vendor.is_file() and cheapest.is_file()
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    ha = [r for r in feed["rates"] if r.get("advertiser") == "Hot Aisle" and r.get("gpu") == "MI300X"]
    if ha:
        for path in (rental, vendor, cheapest):
            text = path.read_text(encoding="utf-8")
            assert ("$2.99 new allocations" in text or "$2.99/hr new allocations" in text), path
            assert "grandfathered $1.99" in text, path
            assert PRICING in text, path
            assert BLOG in text, path
            assert f'href="{PRICING}"' in text and f'href="{BLOG}"' in text, path
            assert "Frosty" not in text and "Connor" not in text
            assert "checked daily" not in text.lower()
            assert "waitlist" not in text.lower()
            assert "100% capacity" not in text.lower()
        assert len(ha) == 1 and ha[0]["hourly_equiv_usd"] == 2.99 and ha[0]["price_usd"] == 2.99
        assert ha[0]["source_url"] == PRICING
    else:
        require_in_feed(feed, "Hot Aisle", "MI300X")
        held = held_rows(feed, "Hot Aisle", "MI300X")
        assert held and any((h.get("hourly_usd") or h.get("price_usd") or h.get("hourly_equiv_usd")) == 2.99 for h in held)
        # Vendor report keeps the sourced wording; rental/cheapest pages list the hold + last sourced price.
        vtext = vendor.read_text(encoding="utf-8")
        assert ("$2.99" in vtext) and (PRICING in vtext)
        rtext = rental.read_text(encoding="utf-8")
        assert "Hot Aisle" in rtext and ("$2.99" in rtext or "2.99" in rtext)
        assert "not ranked" in rtext.lower() or "stale price" in rtext.lower() or mentions_hold(rtext)


