"""P146: per-record Receipts recheck state, re-test count beside the policy, and count clarity."""
import html
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import receipts_page  # noqa: E402


def _receipts():
    return json.loads((ROOT / "api/v1/receipts.json").read_text(encoding="utf-8"))


def _page():
    return (ROOT / "receipts/index.html").read_text(encoding="utf-8")


def _card(page, rid):
    start = page.index(f'<article class="receipt" id="test-{rid}">')
    return page[start:page.index("</article>", start)]


def test_recheck_due_at_is_90_days_after_tested_at():
    assert receipts_page.recheck_due_at("2026-10-29") == "2027-01-27"
    assert receipts_page.recheck_due_at("2026-12-24") == "2027-03-24"
    assert receipts_page.recheck_due_at("2026-11-20T10:00:00Z") == "2027-02-18"


def test_recheck_state_boundaries_synthetic():
    tested = "2026-10-29"
    due = date(2027, 1, 27)
    assert receipts_page.recheck_state(tested, due - timedelta(days=15)) == "current"
    assert receipts_page.recheck_state(tested, due - timedelta(days=14)) == "ageing"
    assert receipts_page.recheck_state(tested, due - timedelta(days=1)) == "ageing"
    assert receipts_page.recheck_state(tested, due) == "overdue"
    assert receipts_page.recheck_state(tested, due + timedelta(days=3)) == "overdue"
    rows = [{"id": "a", "tested_at": tested}]
    assert receipts_page.record_rechecks(rows, due - timedelta(days=14)) == [
        {"id": "a", "tested_at": tested, "recheck_due_at": "2027-01-27", "recheck_state": "ageing"}]


def test_live_receipts_json_has_per_record_rechecks_and_keeps_records_intact():
    doc = _receipts()
    source = json.loads((ROOT / "data/receipts-index.json").read_text(encoding="utf-8"))["tests"]
    assert doc["tests"] == source  # existing records untouched
    keys = list(doc)
    assert keys.index("record_rechecks") == keys.index("retest_stats") + 1
    assert keys.index("retest_stats") == keys.index("recheck_policy") + 1
    entries = doc["record_rechecks"]
    assert [e["id"] for e in entries] == [r["id"] for r in source]
    ref = receipts_page.recheck_reference_date()
    for e, r in zip(entries, source):
        assert e["tested_at"] == r["tested_at"][:10]
        assert e["recheck_due_at"] == (date.fromisoformat(r["tested_at"][:10]) + timedelta(days=90)).isoformat()
        assert e["recheck_state"] in ("current", "ageing", "overdue")
        assert e["recheck_state"] == receipts_page.recheck_state(r["tested_at"], ref)


def test_receipts_page_shows_state_and_due_date_on_every_record():
    page = _page()
    entries = _receipts()["record_rechecks"]
    assert page.count('class="receipt-recheck"') == len(entries)
    for e in entries:
        card = html.unescape(_card(page, e["id"]))
        assert re.findall(r'<p class="receipt-recheck">Recheck: <strong>(.*?)</strong> \(<code>recheck_due_at</code>, 90 days after tested\)</p>', card) == __import__("test_p158_untested_since").expected_card(e["id"]), e["id"]
        assert e["recheck_due_at"] in card, e["id"]
    text = html.unescape(page)
    assert 'id="recheck-states"' in page
    assert "ageing when recheck_due_at is 1 to 14 days away" in text
    assert "overdue when that date is on or after recheck_due_at" in text
    counts = receipts_page.recheck_state_counts(entries)
    assert re.findall(r'<p id="recheck-states"><strong>Recheck status as of (.*?):</strong> (.*?)\. Recheck timing is', text) == [(receipts_page.recheck_reference_date().isoformat(), f'{__import__("test_p158_untested_since").live_summary()} (of {len(entries)} records)')]


def test_retest_count_sits_right_beside_recheck_policy():
    page = _page()
    section = page[page.index('id="recheck-policy"'):]
    section = section[:section.index("</section>")]
    h2_end = section.index("</h2>")
    retest = section.index('id="retest-count"')
    first_li = section.index("<li>")
    assert h2_end < retest < first_li
    summary = _receipts()["retest_stats"]["summary"]
    assert summary in html.unescape(section[retest:first_li])


def _feed():
    return json.loads((ROOT / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))


def _text(path):
    raw = (ROOT / path).read_text(encoding="utf-8")
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw)))


def test_homepage_explains_held_stale_entries_vs_price_records():
    feed = _feed()
    held = feed["held_stale"]
    entries = len(held)
    records = sum(len(h.get("records") or []) for h in held)
    for path in ("index.html", "gpu/price-comparison/index.html"):
        text = _text(path)
        assert f"held_stale[] in gpu-prices.json lists {entries} {'entry' if entries == 1 else 'entries'}" in text, path
        assert f"those entries hold {records} price record" in text, path


def test_for_agents_matches_homepage_vendor_counts_and_explains_held_stale():
    from core.gpu import vendor_counts
    feed = _feed()
    c = vendor_counts(feed["rates"])
    held = feed["held_stale"]
    entries = len(held)
    records = sum(len(h.get("records") or []) for h in held)
    fa = _text("for-agents/index.html")
    home = _text("index.html")
    if c["serverless_only"]:
        names = c["serverless_only"]
        joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        phrase = f"{c['priced_sources']} priced sources, {c['instance_vendors']} instance vendors"
        assert phrase in fa
        assert phrase in home
        assert f"{joined} {'is' if len(names) == 1 else 'are'} serverless-only" in fa
    assert f"held_stale[] in gpu-prices.json counts entries, {entries} {'entry' if entries == 1 else 'entries'}" in fa
    assert f"those entries hold {records} price record" in fa
