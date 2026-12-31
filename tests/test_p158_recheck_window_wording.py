"""Receipts copy distinguishes each row's own recheck window from the restarted history window."""
import copy
import html
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import receipts_page  # noqa: E402

ORIGINAL = {"id": "001", "tested_at": "2026-10-29", "headline": "Original", "caveats": []}


def row(rid, tested, **fields):
    return {"id": rid, "tested_at": tested, "headline": "Synthetic", "caveats": [], **fields}


def plain(markup):
    return html.unescape(re.sub(r"<[^>]+>", "", markup))


def section(page, opening, closing):
    start = page.index(opening)
    return plain(page[start:page.index(closing, start)])


def test_each_row_and_retest_row_keep_their_own_due_dates():
    rows = [copy.deepcopy(ORIGINAL), row("002", "2026-12-28", retest_of="001", gates={})]
    saved = copy.deepcopy(rows)
    entries = receipts_page.record_rechecks(rows, date(2027, 1, 27))
    assert entries == [
        {"id": "001", "tested_at": "2026-10-29", "recheck_due_at": "2027-01-27", "recheck_state": "overdue"},
        {"id": "002", "tested_at": "2026-12-28", "recheck_due_at": "2027-03-28", "recheck_state": "current"},
    ]
    assert rows == saved


def test_history_and_next_transition_restart_only_history_window():
    rows = [copy.deepcopy(ORIGINAL), row("002", "2026-12-28", retest_of="001")]
    history, nxt = receipts_page.recheck_transition_history(rows, date(2026, 12, 31))
    assert history == []  # no check transition while the history state is unchanged
    assert nxt == "2027-03-14"  # not the original card's 2027-01-13 ageing date

    history, nxt = receipts_page.recheck_transition_history(rows, date(2027, 3, 28))
    assert [(t["id"], t["to_state"], t["transition_date"], t["cause"]) for t in history] == [
        ("001", "ageing", "2027-03-14", "time"),
        ("002", "ageing", "2027-03-14", "time"),
        ("001", "overdue", "2027-03-28", "time"),
        ("002", "overdue", "2027-03-28", "time"),
    ]
    assert nxt is None


def test_later_retest_records_check_transition_through_linked_chain():
    rows = [
        copy.deepcopy(ORIGINAL),
        row("002", "2027-01-20", retest_of="001"),
        row("003", "2027-05-01", headline="Recheck of #002"),
    ]
    history, nxt = receipts_page.recheck_transition_history(rows, date(2027, 5, 1))
    checks = [(t["id"], t["from_state"], t["to_state"], t["transition_date"], t["retest_id"])
              for t in history if t["cause"] == "check"]
    assert checks == [
        ("001", "ageing", "current", "2027-01-20", "002"),
        ("001", "overdue", "current", "2027-05-01", "003"),
        ("002", "overdue", "current", "2027-05-01", "003"),
    ]
    assert nxt == "2027-07-16"
    assert [e["recheck_due_at"] for e in receipts_page.record_rechecks(rows, date(2027, 5, 1))] == [
        "2027-01-27", "2027-04-20", "2027-07-30"]


def test_page_explains_both_windows():
    page = (ROOT / "receipts/index.html").read_text(encoding="utf-8")
    policy = section(page, 'id="recheck-policy"', "</section>")
    history = section(page, 'id="recheck-transitions"', "</section>")
    assert ("Every card keeps its own recheck_due_at and recheck state, calculated from that row's "
            "tested_at, even if a later retest names it.") in policy
    assert "A retest row starts a fresh 90-day window from its own tested_at." in policy
    assert ("A linked retest restarts the window of earlier linked records only in "
            "Recheck-state history and its next scheduled transition.") in policy
    assert "For this history and its next scheduled transition only," in history
    assert "if the record was ageing or overdue, the restart is listed with cause check" in history
    assert "do not restart: they always use that row's own tested_at, even after a later retest." in history
    assert "Each retest row carries its own fresh window from its own tested_at." in history
    assert "The next scheduled transition counts only the earliest future time-driven change in this history" in history


def test_live_cards_match_each_published_rows_own_window():
    api = json.loads((ROOT / "api/v1/receipts.json").read_text(encoding="utf-8"))
    page = (ROOT / "receipts/index.html").read_text(encoding="utf-8")
    entries = {e["id"]: e for e in api["record_rechecks"]}
    for source in api["tests"]:
        rid = source["id"]
        due = (date.fromisoformat(source["tested_at"][:10]) + timedelta(days=90)).isoformat()
        assert entries[rid]["recheck_due_at"] == due
        assert entries[rid]["recheck_state"] == receipts_page.recheck_state(
            source["tested_at"], receipts_page.recheck_reference_date())
        start = page.index(f'<article class="receipt" id="test-{rid}">')
        card = plain(page[start:page.index("</article>", start)])
        assert f"· recheck due {due}" in card, rid
