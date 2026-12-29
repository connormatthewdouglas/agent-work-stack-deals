"""P152: deterministic, derived history of Receipts recheck-state transitions."""
import copy
import html
import json
import re
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import receipts_page  # noqa: E402


def rec(rid, tested="2026-01-01", **fields):
    row = {"id": rid, "tested_at": tested, "headline": "Synthetic record", "caveats": []}
    row.update(fields)
    return row


def history(rows, ref):
    return receipts_page.recheck_transition_history(rows, date.fromisoformat(ref))


def tr(rid, before, after, day, cause, retest=None):
    return {"id": rid, "from_state": before, "to_state": after,
            "transition_date": day, "cause": cause, "retest_id": retest}


def of(rows, rid):
    return [r for r in rows if r["id"] == rid]


def section(page):
    start = page.index('<section id="recheck-transitions"')
    return page[start:page.index("</section>", start)]


def test_time_driven_current_to_ageing_on_boundary():
    rows = [rec("001")]  # due 2026-04-01
    assert history(rows, "2026-03-17") == ([], "2026-03-18")
    assert history(rows, "2026-03-18") == (
        [tr("001", "current", "ageing", "2026-03-18", "time")], "2026-04-01")


def test_time_driven_ageing_to_overdue_on_boundary():
    rows = [rec("001", tested="2026-01-01T23:30:00Z")]
    assert len(history(rows, "2026-03-31")[0]) == 1
    assert history(rows, "2026-04-01") == ([
        tr("001", "current", "ageing", "2026-03-18", "time"),
        tr("001", "ageing", "overdue", "2026-04-01", "time"),
    ], None)


@pytest.mark.parametrize("link", [
    {"retest_of": "001"},
    {"retest_of": 1},
    {"recheck_of": "#001"},
    {"headline": "Retest of #001 on 2026-03-25: synthetic"},
    {"caveats": ["Re-test of #001; original verdict not edited"]},
    {"headline": "Recheck of #001: synthetic"},
])
def test_check_driven_reset_starts_a_new_window(link):
    rows = [rec("001"), rec("100", "2026-03-25", **link)]
    transitions, nxt = history(rows, "2026-03-25")
    assert of(transitions, "001") == [
        tr("001", "current", "ageing", "2026-03-18", "time"),
        tr("001", "ageing", "current", "2026-03-25", "check", "100"),
    ]
    assert nxt == "2026-06-09"
    later, _ = history(rows, "2026-06-23")
    assert of(later, "001")[2:] == [
        tr("001", "current", "ageing", "2026-06-09", "time"),
        tr("001", "ageing", "overdue", "2026-06-23", "time"),
    ]
    assert of(later, "100") == [
        tr("100", "current", "ageing", "2026-06-09", "time"),
        tr("100", "ageing", "overdue", "2026-06-23", "time"),
    ]


def test_overdue_reset_early_retest_and_same_day_boundary():
    overdue = [rec("001"), rec("100", "2026-04-10", retest_of="001")]
    assert of(history(overdue, "2026-04-10")[0], "001")[-1] == tr(
        "001", "overdue", "current", "2026-04-10", "check", "100")

    early = [rec("001"), rec("100", "2026-01-11", retest_of="001")]
    assert history(early, "2026-03-18") == ([], "2026-03-28")

    same_day = [rec("001"), rec("100", "2026-03-18", retest_of="001")]
    assert of(history(same_day, "2026-03-18")[0], "001") == [
        tr("001", "current", "ageing", "2026-03-18", "time"),
        tr("001", "ageing", "current", "2026-03-18", "check", "100"),
    ]


def test_chained_retests_and_unordered_input():
    rows = [
        rec("101", "2026-04-10", retest_of="100"),
        rec("001"),
        rec("100", "2026-03-25", retest_of="001"),
    ]
    transitions, _ = history(rows, "2026-04-10")
    # 2026-04-10: the first retest has already made #001 and #100 current.
    assert [t for t in transitions if t["transition_date"] == "2026-04-10"] == []
    rows[0]["tested_at"] = "2026-06-10"
    transitions, _ = history(rows, "2026-06-10")
    assert [t for t in transitions if t["transition_date"] == "2026-06-10"] == [
        tr("001", "ageing", "current", "2026-06-10", "check", "101"),
        tr("100", "ageing", "current", "2026-06-10", "check", "101"),
    ]
    assert [t["transition_date"] for t in transitions] == sorted(t["transition_date"] for t in transitions)


@pytest.mark.parametrize("link", [
    {"package": "same", "server": "same"},
    {"headline": "This is not a retest of #001"},
    {"retest_of": "999", "headline": "Retest of #001"},
    {"retest_of": ["001"]},
    {"recheck_of": {"id": "001"}},
])
def test_unlinked_or_invalid_rows_do_not_reset_original(link):
    rows = [rec("001", package="same", server="same"), rec("100", "2026-03-25", **link)]
    assert of(history(rows, "2026-03-30")[0], "001") == [
        tr("001", "current", "ageing", "2026-03-18", "time")]


def test_backward_dated_retest_does_not_reset_original():
    rows = [rec("001", "2026-02-01"), rec("100", "2026-01-01", retest_of="001")]
    assert all(t["cause"] == "time" for t in history(rows, "2026-06-01")[0])


def test_no_future_dated_transitions():
    rows = [rec("001"), rec("100", "2026-03-25", retest_of="001"), rec("101", "2026-05-01")]
    for ref in ("2025-12-31", "2026-01-01", "2026-03-17", "2026-03-18",
                "2026-03-24", "2026-03-25", "2026-04-01", "2026-08-01"):
        transitions, nxt = history(rows, ref)
        assert all(t["transition_date"] <= ref for t in transitions)
        assert history(rows, ref) == (transitions, nxt)
        if nxt is not None:
            assert nxt > ref
    before, nxt = history(rows, "2026-03-24")
    assert before == [tr("001", "current", "ageing", "2026-03-18", "time")]
    assert nxt == "2026-04-01"


def test_history_uses_build_reference_not_wall_clock(monkeypatch):
    import datetime

    class GuardedDate(datetime.date):
        @classmethod
        def today(cls):
            raise AssertionError("wall clock read")

        @classmethod
        def now(cls, *args, **kwargs):
            raise AssertionError("wall clock read")

    class GuardedDateTime(datetime.datetime):
        @classmethod
        def now(cls, *args, **kwargs):
            raise AssertionError("wall clock read")

        @classmethod
        def utcnow(cls):
            raise AssertionError("wall clock read")

    monkeypatch.setattr(datetime, "date", GuardedDate)
    monkeypatch.setattr(datetime, "datetime", GuardedDateTime)
    # 2026-03-17 evening in New York is 2026-03-18 UTC.
    monkeypatch.setenv("LW_AVAIL_NOW", "2026-03-17T23:30:00-04:00")
    transitions, nxt = receipts_page.recheck_transition_history([rec("001")])
    assert transitions == [tr("001", "current", "ageing", "2026-03-18", "time")]
    assert nxt == "2026-04-01"


def test_falls_back_to_feed_updated_at(monkeypatch, tmp_path):
    root = tmp_path
    (root / "api/v1").mkdir(parents=True)
    (root / "api/v1/gpu-prices.json").write_text(json.dumps({"feed_updated_at": "2026-04-01T00:00:00Z"}))
    monkeypatch.setattr(receipts_page, "__file__", str(root / "scripts/receipts_page.py"))
    monkeypatch.delenv("LW_AVAIL_NOW", raising=False)
    transitions, _ = receipts_page.recheck_transition_history([rec("001")])
    assert [t["to_state"] for t in transitions] == ["ageing", "overdue"]


def test_empty_state_is_honest():
    transitions, nxt = history([rec("001")], "2026-03-17")
    page = receipts_page.recheck_transitions_html(
        {"recheck_transitions": transitions, "next_recheck_transition_at": nxt})
    assert "No recheck-state transitions have occurred" in page
    assert "2026-03-18" in page
    assert "<tr data-transition-id" not in page
    assert history([], "2026-03-17") == ([], None)


def test_live_json_and_html_match_published_index():
    api = json.loads((ROOT / "api/v1/receipts.json").read_text(encoding="utf-8"))
    source = json.loads((ROOT / "data/receipts-index.json").read_text(encoding="utf-8"))["tests"]
    ref = receipts_page.recheck_reference_date()
    expected, nxt = receipts_page.recheck_transition_history(source, ref)
    assert api["recheck_transitions"] == expected
    assert api["next_recheck_transition_at"] == nxt
    assert api["tests"] == source
    page = section((ROOT / "receipts/index.html").read_text(encoding="utf-8"))
    assert "<h2>Recheck-state history</h2>" in page
    rendered = re.findall(r'<tr data-transition-id="([^"]*)">(.*?)</tr>', page)
    assert len(rendered) == len(expected)
    for (rid, body), t in zip(rendered, expected):
        assert html.unescape(rid) == str(t["id"])
        text = html.unescape(re.sub(r"<[^>]+>", " ", body))
        for key in ("transition_date", "from_state", "to_state", "cause"):
            assert str(t[key]) in text
        assert t["transition_date"] <= ref.isoformat()
        assert t["cause"] in ("time", "check")
    if not expected:
        assert "No recheck-state transitions have occurred" in page
    if nxt:
        assert nxt > ref.isoformat()
        assert f'<time datetime="{nxt}">{nxt}</time>' in page


def _full(doc, rid, tested, **fields):
    row = copy.deepcopy(doc["tests"][1])
    row.update({"id": rid, "tested_at": tested, "package": "synthetic-" + rid,
                "server": "synthetic-" + rid, "headline": "Synthetic record", "caveats": []})
    row.update(fields)
    doc["tests"].append(row)
    return row


@pytest.mark.parametrize("extra", [
    {"unknown_future_key": {"nested": [1, {"x": None}]}},
    {"gates": {"positive_control": {"status": "PASS"}, "future_gate": None}, "unknown_future_key": [1, 2]},
    {"gates": [], "unknown_future_key": "value"},
    {"gates": None},
])
def test_unknown_additive_keys_and_schema_v2_are_tolerated(extra):
    doc = {"schema": {"version": 2}, "tests": [], "unknown_top_level": True}
    base = json.loads((ROOT / "data/receipts-index.json").read_text(encoding="utf-8"))
    doc["tests"] = copy.deepcopy(base["tests"][:2])
    doc["tests"][0]["tested_at"] = "2026-12-01"
    _full(doc, "901", "2027-01-02")
    _full(doc, "902", "2027-03-25", retest_of="901", gates={})
    plain = copy.deepcopy(doc)
    for row in doc["tests"]:
        row.update(copy.deepcopy(extra))
    saved = copy.deepcopy(doc)
    before = receipts_page.recheck_transition_history(plain["tests"], date(2027, 6, 30))
    after = receipts_page.recheck_transition_history(doc["tests"], date(2027, 6, 30))
    assert after == before
    built = receipts_page.build(json.dumps(doc).encode("utf-8"))
    assert built["tests"] == saved["tests"]
    assert built["recheck_transitions"] == receipts_page.recheck_transition_history(plain["tests"])[0]
    assert any(t["cause"] == "check" and t["id"] == "901" for t in after[0])
    assert doc == saved


def test_rendered_v2_transitions_and_preserved_existing_fields(monkeypatch, tmp_path):
    root = tmp_path / "site"
    for rel in ("data", "api/v1", "receipts"):
        shutil.copytree(ROOT / rel, root / rel, dirs_exist_ok=True)
    idx = root / "data/receipts-index.json"
    doc = json.loads(idx.read_text(encoding="utf-8"))
    doc["schema"]["version"] = 2
    _full(doc, "901", "2027-01-02", gates={}, future_key={"a": 1})
    _full(doc, "902", "2027-03-25", retest_of="901", gates=[], future_key=None)
    idx.write_text(json.dumps(doc), encoding="utf-8")
    saved = idx.read_bytes()
    monkeypatch.setenv("LW_AVAIL_NOW", "2027-03-25T12:00:00Z")

    import generate_seo_pages as g
    monkeypatch.setattr(g, "ROOT", root)
    receipts_page.write(g)
    out = json.loads((root / "api/v1/receipts.json").read_text(encoding="utf-8"))
    assert out["tests"] == doc["tests"]
    assert idx.read_bytes() == saved
    assert out["record_rechecks"] == receipts_page.record_rechecks(doc["tests"])
    assert out["recheck_policy"] == dict(receipts_page.RECHECK_POLICY)
    due = date(2027, 1, 2) + timedelta(days=90)
    assert of(out["recheck_transitions"], "901") == [
        tr("901", "current", "ageing", (due - timedelta(days=14)).isoformat(), "time"),
        tr("901", "ageing", "current", "2027-03-25", "check", "902"),
    ]
    page = section((root / "receipts/index.html").read_text(encoding="utf-8"))
    assert '<tr data-transition-id="901">' in page
    assert '<a href="#test-902">#902</a>' in page
    assert "<code>check</code>" in page
