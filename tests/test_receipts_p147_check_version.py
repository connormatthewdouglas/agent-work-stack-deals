"""P147: derived per-record check versions and newer-check coverage."""
import copy
import html
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import receipts_page  # noqa: E402

CHECKS = {
    "empty_result": ("empty_result_check", "empty_result_scope_count"),
    "positive_control": ("positive_control", "positive_control"),
    "renamed_argument": ("renamed_required_argument", "renamed_required_argument"),
}


def _source():
    return json.loads((ROOT / "data/receipts-index.json").read_text(encoding="utf-8"))


def _api():
    return json.loads((ROOT / "api/v1/receipts.json").read_text(encoding="utf-8"))


def _card(page, rid):
    start = page.index('<article class="receipt" id="test-' + rid + '">')
    return page[start:page.index("</article>", start)]


def _build(doc):
    return receipts_page.build(json.dumps(doc).encode("utf-8"))


def _extra(doc, rid, **fields):
    row = copy.deepcopy(doc["tests"][1])
    row.update({"id": rid, "package": "synthetic-" + rid, "server": "synthetic-" + rid,
                "headline": "Synthetic future record", "caveats": [], "tested_at": "2027-01-02"})
    row.update(fields)
    doc["tests"].append(row)
    return row


def test_every_published_record_has_check_version_in_json_and_html():
    rows = _source()["tests"]
    api = _api()
    page = (ROOT / "receipts/index.html").read_text(encoding="utf-8")
    expected = []
    for row in rows:
        if "check_version" in row and isinstance(row["check_version"], str) and row["check_version"].strip():
            version = row["check_version"]
        elif "gates" in row:
            version = "v2"
        elif int(row["id"]) >= 98:
            version = "p123"
        else:
            version = "v1"
        expected.append({"id": row["id"], "check_version": version})
        card = _card(page, row["id"])
        assert 'data-check-version="' + html.escape(version) + '"' in card
        assert "<code>" + html.escape(version) + "</code>" in card
    assert api["record_check_versions"] == expected
    assert page.count('class="receipt-check-version"') == len(rows)
    assert api["tests"] == rows
    for row, entry in zip(rows, api["tests"]):
        assert list(entry) == list(row)


def test_coverage_is_computed_from_published_index_and_shown_by_policy():
    rows = _source()["tests"]
    api = _api()
    coverage = api["newer_check_coverage"]
    assert list(coverage) == list(CHECKS)
    page = (ROOT / "receipts/index.html").read_text(encoding="utf-8")
    start = page.index('<section id="recheck-policy"')
    section = html.unescape(page[start:page.index("</section>", start)])
    assert 'id="newer-check-coverage"' in section
    ids = {r["id"] for r in rows}
    for key, (harness, summary) in CHECKS.items():
        covered = set()
        for row in rows:
            ran = False
            for container in ("p123", "checks", "gates"):
                value = row.get(container)
                if isinstance(value, list):
                    ran |= any(isinstance(x, dict) and x.get("check") in (key, harness, summary)
                               and receipts_page._p147_ran(x) for x in value)
                elif isinstance(value, dict):
                    ran |= any(receipts_page._p147_ran(value.get(k)) for k in (key, harness, summary))
            ran |= any(receipts_page._p147_ran(row.get(k)) for k in (key, harness, summary))
            if ran:
                target = receipts_page._p147_retest_target(row, {i: None for i in ids})
                covered.add(row["id"] if target is None else target)
        entry = coverage[key]
        assert entry["records_rechecked_n"] == len(covered)
        assert entry["records_total"] == len(rows)
        assert entry["harness_key"] == harness
        assert entry["summary_check_id"] == summary
        assert [x["id"] for x in entry["covered_records"]] == [r["id"] for r in rows if r["id"] in covered]
        assert "unverified, not passing" in entry["note"]
        m = re.search('<li data-newer-check="' + key + '">(.*?)</li>', section, re.S)
        assert m
        text = re.sub("<[^>]+>", "", m.group(1))
        assert str(len(covered)) + " of " + str(len(rows)) in text
        assert "not yet checked that way" in text
        assert "unverified, not passing" in text


def test_versions_follow_method_boundaries_and_gates():
    doc = _source()
    for rid in ("098", "099", "111"):
        if rid not in {r["id"] for r in doc["tests"]}:
            _extra(doc, rid)
    doc["tests"][-1]["gates"] = []
    doc["schema"]["version"] = 2
    built = _build(doc)
    versions = {v["id"]: v["check_version"] for v in built["record_check_versions"]}
    for row in doc["tests"][:-1]:
        if "gates" not in row and "check_version" not in row:
            assert versions[row["id"]] == ("p123" if int(row["id"]) >= 98 else "v1")
    assert versions[doc["tests"][-1]["id"]] == "v2"
    assert receipts_page.check_version({"id": "000"}) == "v1"
    assert receipts_page.check_version({"id": "097"}) == "v1"
    assert receipts_page.check_version({"id": "098"}) == "p123"
    assert receipts_page.check_version({"id": "098", "gates": {}}) == "v2"
    assert built["schema"]["version"] == 2
    # A method version alone is not evidence that an individual check ran.
    assert built["newer_check_coverage"]["empty_result"]["records_rechecked_n"] == _api()["newer_check_coverage"]["empty_result"]["records_rechecked_n"]


def test_recorded_checks_and_retests_are_counted_once_without_changing_originals():
    doc = _source()
    original = copy.deepcopy(doc["tests"][2])
    before = _build(doc)["newer_check_coverage"]
    _extra(doc, "901", p123=[
        {"check": "empty_result_scope_count", "assessment": "not_empty"},
        {"check": "empty_result_scope_count", "assessment": "empty_success_UNEXPLAINED"},
        {"check": "positive_control", "status": "FAIL"},
        {"check": "renamed_required_argument", "classification": "silently_accepted"},
    ])
    _extra(doc, "902", headline="Retest of #" + original["id"] + " on 2027-01-02",
           positive_control={"status": "PASS"})
    _extra(doc, "903", retest_of=original["id"], positive_control={"status": "FAIL"})
    _extra(doc, "904", gates={"renamed_required_argument": {"status": "skipped"},
                              "empty_result_check": None, "positive_control": False})
    _extra(doc, "905", headline="Retest of #" + original["id"], ground_truth="An informal positive control")
    snapshot = copy.deepcopy(doc)
    built = _build(doc)
    assert doc == snapshot and built["tests"] == snapshot["tests"]
    cov = built["newer_check_coverage"]
    deltas = {k: cov[k]["records_rechecked_n"] - before[k]["records_rechecked_n"] for k in CHECKS}
    assert deltas == {"empty_result": 1, "positive_control": 2, "renamed_argument": 1}
    for k in CHECKS:
        assert cov[k]["records_total"] == len(doc["tests"])
    versions = {v["id"]: v["check_version"] for v in built["record_check_versions"]}
    assert versions[original["id"]] == receipts_page.check_version(original)
    assert built["tests"][2] == original
    evidence = {x["id"]: x["evidence_ids"] for x in cov["positive_control"]["covered_records"]}
    assert evidence[original["id"]] == ["902", "903"]
    assert "905" in cov["empty_result"]["without_per_check_evidence_ids"]


def test_coverage_changes_when_index_records_are_removed():
    doc = _source()
    _extra(doc, "901", p123=[{"check": "positive_control", "status": "PASS"}])
    full = _build(doc)["newer_check_coverage"]
    doc["tests"].pop()
    less = _build(doc)["newer_check_coverage"]
    assert less["positive_control"]["records_rechecked_n"] == full["positive_control"]["records_rechecked_n"] - 1
    assert less["positive_control"]["records_total"] == full["positive_control"]["records_total"] - 1


def test_future_override_and_unknown_keys_render_and_preserve_source(tmp_path, monkeypatch):
    root = tmp_path / "site"
    for rel in ("data", "api/v1", "receipts"):
        shutil.copytree(ROOT / rel, root / rel, dirs_exist_ok=True)
    idx = root / "data/receipts-index.json"
    doc = json.loads(idx.read_text(encoding="utf-8"))
    _extra(doc, "901", check_version="future<version>", unknown_future_key={"nested": [1, 2]})
    _extra(doc, "902", gates={"positive_control": {"status": "PASS"}}, unknown_future_key=None)
    doc["tests"][0]["unknown_future_key"] = "preserved"
    doc["schema"]["version"] = 2
    idx.write_text(json.dumps(doc), encoding="utf-8")
    saved = idx.read_bytes()

    import generate_seo_pages as g
    monkeypatch.setattr(g, "ROOT", root)
    receipts_page.write(g)
    out = json.loads((root / "api/v1/receipts.json").read_text(encoding="utf-8"))
    assert out["tests"] == doc["tests"]
    assert idx.read_bytes() == saved
    versions = {v["id"]: v["check_version"] for v in out["record_check_versions"]}
    assert versions["901"] == "future<version>"
    assert versions["902"] == "v2"
    assert "check_version" not in out["tests"][-1]
    page = (root / "receipts/index.html").read_text(encoding="utf-8")
    assert "future&lt;version&gt;" in _card(page, "901")
    assert "future<version>" not in page
    assert 'data-check-version="v2"' in _card(page, "902")
