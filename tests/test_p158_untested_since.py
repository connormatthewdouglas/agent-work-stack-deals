"""P158: visible labels and summary distinguish never-rerun Receipts records from explicit retests."""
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


def rec(rid, tested="2026-10-29", **fields):
    return {"id": rid, "tested_at": tested, "headline": "Synthetic record", "caveats": [], **fields}


def reruns(rows):
    """Independent reading of the source records for the live-page assertions."""
    by_id = {int(r["id"]): r for r in rows}
    result = {}
    for row in rows:
        target = row.get("retest_of")
        if target is None:
            target = row.get("recheck_of")
        if target is None:
            match = re.match(r"^\s*(?:Retest|Recheck) of #?(\d+)\b", str(row.get("headline") or ""))
            target = match.group(1) if match else None
        if target is None or isinstance(target, bool):
            continue
        text = str(target).strip().lstrip("#")
        if not (text.isascii() and text.isdigit()):
            continue
        original = by_id.get(int(text))
        if original is None or int(original["id"]) >= int(row["id"]):
            continue
        if row["tested_at"][:10] < original["tested_at"][:10]:
            continue
        result.setdefault(original["id"], []).append(row)
    return {rid: sorted(items, key=lambda r: (r["tested_at"][:10], int(r["id"])))[-1]
            for rid, items in result.items()}


def source_rows():
    return json.loads((ROOT / "data/receipts-index.json").read_text(encoding="utf-8"))["tests"]


def expected_card(rid):
    rows = source_rows()
    row = next(r for r in rows if r["id"] == rid)
    tested = row["tested_at"][:10]
    due = date.fromisoformat(tested) + timedelta(days=90)
    latest = reruns(rows).get(rid)
    if latest is None:
        label = f"untested since {tested}"
    else:
        label = f'rechecked {latest["tested_at"][:10]} (via #{latest["id"]})'
    label += f" · recheck due {due.isoformat()}"
    remaining = (due - receipts_page.recheck_reference_date()).days
    if remaining <= 0:
        label += " · overdue"
    elif remaining <= 14:
        label += " · ageing"
    return [label]


def live_summary():
    rows = source_rows()
    rerun = len(reruns(rows))
    ref = receipts_page.recheck_reference_date()
    remaining = [(date.fromisoformat(r["tested_at"][:10]) + timedelta(days=90) - ref).days for r in rows]
    ageing = sum(1 for days in remaining if 1 <= days <= 14)
    overdue = sum(1 for days in remaining if days <= 0)
    return f"{len(rows) - rerun} untested since first run ({rerun} re-run) · {ageing} ageing · {overdue} overdue"


def card(page, rid):
    start = page.index(f'<article class="receipt" id="test-{rid}">')
    return page[start:page.index("</article>", start)]


def test_never_rerun_label():
    rows = [rec("000"), rec("001", package="same"), rec("002", "2026-11-01", package="same", server="same")]
    labels = receipts_page.record_recheck_labels(rows, date(2026, 12, 31))
    assert labels[0] == {
        "id": "000",
        "recheck_label": "untested since 2026-10-29 · recheck due 2027-01-27",
        "rerun": False,
        "rechecked_at": None,
        "recheck_via": None,
    }
    # Sharing a server or package does not make a record an explicit retest.
    assert labels[1]["recheck_label"] == "untested since 2026-10-29 · recheck due 2027-01-27"
    assert all(not label["rerun"] for label in labels)


@pytest.mark.parametrize("link", [
    {"retest_of": "000"},
    {"retest_of": 0},
    {"recheck_of": "#000"},
    {"headline": "Retest of #000 on 2026-12-28: still works."},
    {"headline": "Recheck of #000: still works."},
])
def test_explicit_retest_labels_original_record(link):
    rows = [rec("000"), rec("001"), rec("002", "2026-12-28T10:00:00Z", **link)]
    saved = copy.deepcopy(rows)
    labels = receipts_page.record_recheck_labels(rows, date(2026, 12, 31))
    assert labels[0] == {
        "id": "000",
        "recheck_label": "rechecked 2026-12-28 (via #002) · recheck due 2027-01-27",
        "rerun": True,
        "rechecked_at": "2026-12-28",
        "recheck_via": "002",
    }
    assert "untested since" not in labels[0]["recheck_label"]
    assert labels[1]["recheck_label"].startswith("untested since 2026-10-29")
    # The retest row itself has not been run again.
    assert labels[2]["recheck_label"] == "untested since 2026-12-28 · recheck due 2027-03-28"
    assert rows == saved


def test_link_precedence_latest_retest_and_invalid_links():
    rows = [
        rec("000"), rec("001"),
        rec("002", "2026-12-20", retest_of="000", recheck_of="001"),
        rec("003", "2026-12-25", recheck_of="000", headline="Retest of #001"),
        rec("004", "2026-12-22", headline="Recheck of #000"),
        rec("005", "2026-12-28", retest_of="999", headline="Retest of #001"),
        rec("006", "2026-12-28", retest_of="006"),
        rec("007", "2026-10-01", retest_of="001"),
        rec("008", "2026-12-28", retest_of=True),
        rec("009", "2026-12-28", retest_of=["001"]),
    ]
    labels = receipts_page.record_recheck_labels(rows, date(2026, 12, 31))
    assert labels[0]["recheck_label"] == "rechecked 2026-12-25 (via #003) · recheck due 2027-01-27"
    assert [label["id"] for label in labels if label["rerun"]] == ["000"]


@pytest.mark.parametrize("ref,suffix,state", [
    ("2027-01-12", "", "current"),
    ("2027-01-13", " · ageing", "ageing"),
    ("2027-01-27", " · overdue", "overdue"),
])
def test_timing_remains_visible_and_states_unchanged(ref, suffix, state):
    rows = [rec("000"), rec("001"), rec("002", "2026-11-01", retest_of="001")]
    day = date.fromisoformat(ref)
    entries = receipts_page.record_rechecks(rows, day)
    labels = receipts_page.record_recheck_labels(rows, day)
    assert entries[:2] == [
        {"id": rid, "tested_at": "2026-10-29", "recheck_due_at": "2027-01-27", "recheck_state": state}
        for rid in ("000", "001")]
    assert labels[0]["recheck_label"] == f"untested since 2026-10-29 · recheck due 2027-01-27{suffix}"
    assert labels[1]["recheck_label"] == f"rechecked 2026-11-01 (via #002) · recheck due 2027-01-27{suffix}"


@pytest.mark.parametrize("extra", [
    {"unknown_future_key": {"nested": [1, None]}},
    {"gates": {"positive_control": {"status": "PASS"}, "future_gate": None}, "unknown_future_key": [1, 2]},
    {"gates": [], "unknown_future_key": "value"},
    {"gates": None},
])
def test_unknown_keys_and_v2_gates_are_tolerated(extra, monkeypatch):
    monkeypatch.setenv("LW_AVAIL_NOW", "2027-01-03T12:00:00Z")
    doc = json.loads((ROOT / "data/receipts-index.json").read_text(encoding="utf-8"))
    doc["schema"]["version"] = 2
    original = copy.deepcopy(doc["tests"][1])
    retest = copy.deepcopy(original)
    retest.update({"id": "999", "tested_at": "2027-01-02", "retest_of": original["id"],
                   "headline": "Synthetic retest", "caveats": []})
    doc["tests"].append(retest)
    plain = receipts_page.build(json.dumps(doc).encode("utf-8"))
    for row in doc["tests"]:
        row.update(copy.deepcopy(extra))
    doc["unknown_top_level"] = True
    built = receipts_page.build(json.dumps(doc).encode("utf-8"))
    assert built["tests"] == doc["tests"]
    assert built["record_recheck_labels"] == plain["record_recheck_labels"]
    assert built["record_rechecks"] == plain["record_rechecks"]
    by_id = {label["id"]: label for label in built["record_recheck_labels"]}
    assert by_id[original["id"]]["recheck_label"].startswith("rechecked 2027-01-02 (via #999) · recheck due ")
    assert by_id["999"]["recheck_label"] == "untested since 2027-01-02 · recheck due 2027-04-02"


def test_summary_counts_rendered_for_synthetic_data():
    rows = [
        rec("000", "2026-10-01"),
        rec("001", "2026-10-20"),
        rec("002", "2026-12-01"),
        rec("003", "2026-12-10", retest_of="000"),
    ]
    ref = date(2027, 1, 10)
    entries = receipts_page.record_rechecks(rows, ref)
    labels = receipts_page.record_recheck_labels(rows, ref)
    expected = "3 untested since first run (1 re-run) · 1 ageing · 1 overdue"
    assert receipts_page.recheck_label_summary(labels, entries) == expected
    page = html.unescape(receipts_page.recheck_policy_html(
        receipts_page.retest_stats(rows), entries, reference=ref, labels=labels))
    summary = re.search(r'<p id="recheck-states">(.*?)</p>', page).group(1)
    assert f"</strong> {expected} (of 4 records)." in summary
    assert "current" not in summary


def test_live_json_and_page_labels_and_summary():
    api = json.loads((ROOT / "api/v1/receipts.json").read_text(encoding="utf-8"))
    rows = source_rows()
    labels = api["record_recheck_labels"]
    assert api["tests"] == rows
    assert [label["id"] for label in labels] == [row["id"] for row in rows]
    assert labels == receipts_page.record_recheck_labels(rows, rechecks=api["record_rechecks"])
    assert api["record_rechecks"] == receipts_page.record_rechecks(rows)
    page = (ROOT / "receipts/index.html").read_text(encoding="utf-8")
    linked = reruns(rows)
    for label in labels:
        rid = label["id"]
        paragraphs = re.findall(r'<p class="receipt-recheck">(.*?)</p>', card(page, rid))
        assert len(paragraphs) == 1
        visible = html.unescape(re.sub(r"<[^>]+>", "", paragraphs[0]))
        assert visible == (f'Recheck: {label["recheck_label"]} '
                           f'(recheck_due_at, 90 days after tested)'), rid
        assert label["rerun"] == (rid in linked)
        if rid in linked:
            assert label["recheck_label"].startswith("rechecked ")
            assert "untested since" not in visible
        else:
            assert label["recheck_label"].startswith("untested since ")
    summary = html.unescape(re.search(r'<p id="recheck-states">(.*?)</p>', page).group(1))
    assert f"</strong> {live_summary()} (of {len(rows)} records)." in summary
    assert not re.search(r"\d+ current\b", summary)


def test_rendered_synthetic_retest_and_determinism(monkeypatch, tmp_path):
    root = tmp_path / "site"
    for rel in ("data", "api/v1", "receipts"):
        shutil.copytree(ROOT / rel, root / rel, dirs_exist_ok=True)
    idx = root / "data/receipts-index.json"
    doc = json.loads(idx.read_text(encoding="utf-8"))
    retest = copy.deepcopy(doc["tests"][1])
    retest.update({"id": "999", "tested_at": "2027-01-02", "recheck_of": "000",
                   "headline": "Synthetic retest", "caveats": [], "gates": {}})
    doc["tests"].append(retest)
    idx.write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.setenv("LW_AVAIL_NOW", "2027-01-20T12:00:00Z")
    import generate_seo_pages as g
    monkeypatch.setattr(g, "ROOT", root)
    receipts_page.write(g)
    first_page = (root / "receipts/index.html").read_bytes()
    first_api = (root / "api/v1/receipts.json").read_bytes()
    page = first_page.decode("utf-8")
    original = doc["tests"][0]
    due = (date.fromisoformat(original["tested_at"][:10]) + timedelta(days=90)).isoformat()
    out = json.loads(first_api)
    label = next(label for label in out["record_recheck_labels"] if label["id"] == "000")
    assert label["recheck_label"].startswith(f"rechecked 2027-01-02 (via #999) · recheck due {due}")
    assert f'<strong>{html.escape(label["recheck_label"])}</strong>' in card(page, "000")
    assert "<strong>untested since 2027-01-02 · recheck due 2027-04-02</strong>" in card(page, "999")
    receipts_page.write(g)
    assert (root / "receipts/index.html").read_bytes() == first_page
    assert (root / "api/v1/receipts.json").read_bytes() == first_api
