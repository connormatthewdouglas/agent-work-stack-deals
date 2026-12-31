"""SDPE-89: refresh_stack_quotes verifies each offer on its own.

Offers whose quoted price is shown on the page get a fresh offer-level checked_at even when another offer of the
same vendor is missing. A missing (changed) offer is never rewritten and keeps its old verification date.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import check_gpu_sources as cgs  # noqa: E402
import refresh_stack_quotes as r  # noqa: E402

OLD = "2026-12-14T15:04:56+00:00"
NOW = datetime(2026, 12, 31, 15, 50, tzinfo=timezone.utc)
STAMP = "2026-12-31T15:50:00+00:00"
URL = "https://vendor.test/prices"

# Page as served today: Pro and the pack are unchanged, Enterprise moved from $274.85 to $224.85 /month.
PAGE = ("<p>Pro 100000 emails $ 59.88 /month $ 74.85 /month</p>"
        "<p>Enterprise 500000 emails $ 179.88 /month $ 224.85 /month</p>"
        "<p>Pay As You Go Emails Price 10,000 $ 15</p>")


def vendor(tmp_path):
    d = {"vendor": "Example", "deal_id": "deal-example-001", "source_url": URL, "checked_at": OLD,
         "offers": [
             {"need": "emails_sent", "plan": "Pro", "monthly_usd": 74.85, "included": 100000, "overage_usd": None,
              "overage_per": None, "units_per_item": 1, "quote": "Pro: 100000 emails, $74.85 /month (monthly billing)",
              "assumptions": []},
             {"need": "emails_sent", "plan": "Enterprise", "monthly_usd": 274.85, "included": 500000, "overage_usd": None,
              "overage_per": None, "units_per_item": 1,
              "quote": "Enterprise: 500000 emails, $274.85 /month (monthly billing)", "assumptions": []},
             {"need": "emails_sent", "plan": "Pay As You Go 10,000", "monthly_usd": 15, "included": 10000,
              "overage_usd": None, "overage_per": None, "units_per_item": 1,
              "quote": "Pay As You Go: 10,000 emails, $ 15", "assumptions": []},
         ]}
    p = tmp_path / "example.json"
    p.write_text(json.dumps(d, indent=2) + "\n")
    return p, d


def run(p, d):
    return r.refresh([(p, d)], fetch=lambda u: (200, PAGE), render=lambda u: "", now=NOW)


def by_plan(doc):
    return {o["plan"]: o for o in doc["offers"]}


def test_matching_offers_refresh_when_another_offer_differs(tmp_path):
    p, d = vendor(tmp_path)
    ok, flags = run(p, d)
    out = json.loads(p.read_text())
    offers = by_plan(out)
    assert offers["Pro"]["checked_at"] == STAMP
    assert offers["Pay As You Go 10,000"]["checked_at"] == STAMP
    assert offers["Pro"]["last_verification"]["checked_at"] == STAMP
    assert len(ok) == 2 and len(flags) == 1
    # the vendor-level date is not bumped while one offer is unverified
    assert out["checked_at"] == OLD


def test_changed_offer_is_not_rewritten_and_keeps_old_date(tmp_path):
    p, d = vendor(tmp_path)
    ok, flags = run(p, d)
    out = json.loads(p.read_text())
    ent = by_plan(out)["Enterprise"]
    assert ent["monthly_usd"] == 274.85
    assert ent["quote"] == "Enterprise: 500000 emails, $274.85 /month (monthly billing)"
    assert ent["checked_at"] == OLD
    assert "last_verification" not in ent
    assert "Enterprise" in flags[0] and "quote not rewritten" in flags[0]


def test_changed_offer_stays_stale_in_source_check(tmp_path):
    p, d = vendor(tmp_path)
    run(p, d)
    out = json.loads(p.read_text())
    later = datetime(2026, 12, 31, 16, 0, tzinfo=timezone.utc)
    flags, warnings, _ = cgs.evaluate_sources([], [out], pages={URL: (200, PAGE)}, now=later, check_schema=False)
    stale = [w for w in warnings if w.startswith("stale")]
    assert any("Pro" in w for w in stale) is False
    assert any("Pay As You Go 10,000" in w for w in stale) is False
    # Enterprise: old date kept; its price is missing from the page, so it is still reported, never passed
    assert any("Enterprise" in x for x in flags + warnings)


def test_all_offers_matching_still_bumps_vendor_and_clears_offer_shadow(tmp_path):
    p, d = vendor(tmp_path)
    d["offers"][1]["monthly_usd"] = 224.85
    d["offers"][1]["quote"] = "Enterprise: 500000 emails, $224.85 /month (monthly billing)"
    d["offers"][0]["checked_at"] = OLD
    ok, flags = run(p, d)
    out = json.loads(p.read_text())
    assert not flags and len(ok) == 3
    assert out["checked_at"] == STAMP
    assert by_plan(out)["Pro"]["checked_at"] == STAMP


def test_no_offer_matching_leaves_file_unchanged(tmp_path):
    p, d = vendor(tmp_path)
    before = p.read_text()
    ok, flags = r.refresh([(p, d)], fetch=lambda u: (200, "<p>nothing priced here</p>"), render=lambda u: "", now=NOW)
    assert not ok and len(flags) == 3 and p.read_text() == before
