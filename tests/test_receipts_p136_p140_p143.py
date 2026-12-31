"""P136 (3) omitted Receipts IDs, P140 verdict crossing rule + deferred summary row,
P143 upstream version-bump detection, and tolerance of unknown additive record keys."""
import copy
import html
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import receipts_page  # noqa: E402


def _source_bytes():
    return (ROOT / "data/receipts-index.json").read_bytes()


def _rows():
    return json.loads(_source_bytes())["tests"]


def _receipts():
    return json.loads((ROOT / "api/v1/receipts.json").read_text(encoding="utf-8"))


def _page():
    return html.unescape((ROOT / "receipts/index.html").read_text(encoding="utf-8"))


def _section(page, sid):
    start = page.index(f'<section id="{sid}"')
    return page[start:page.index("</section>", start)]


# ---- P136 part (3): omitted IDs -------------------------------------------------

def test_omitted_ids_are_computed_from_the_index():
    rows = _rows()
    om = _receipts()["omitted_ids"]
    present = {r["id"] for r in rows}
    ids = sorted(int(i) for i in present)
    expected = [f"{n:03d}" for n in range(ids[0], ids[-1] + 1) if f"{n:03d}" not in present]
    assert [o["id"] for o in om["omitted"]] == expected
    assert om["numbered_slots"] == ids[-1] - ids[0] + 1
    assert om["published_records"] == len(rows)
    assert om["numbered_slots"] - len(om["omitted"]) == len(rows)
    assert om == receipts_page.omitted_ids(rows)


def test_omitted_ids_explain_037_and_078():
    om = {o["id"]: o["reason"] for o in _receipts()["omitted_ids"]["omitted"]}
    assert "037" in om and "078" in om
    assert "version-only re-check of #006" in om["037"]
    assert "not a separate server record" in om["037"]
    assert "held pending responsible disclosure" in om["078"]
    published = {r["id"] for r in _receipts()["tests"]}
    assert "037" not in published and "078" not in published


def test_receipts_page_shows_omitted_ids_note():
    sec = _section(_page(), "omitted-ids")
    assert "Omitted IDs" in sec
    assert 'data-omitted-id="037"' in sec and "version-only re-check of #006" in sec
    assert 'data-omitted-id="078"' in sec and "held pending responsible disclosure" in sec
    assert "000\u2013122" in sec


def test_omitted_ids_follow_a_changed_index():
    rows = [{"id": "000"}, {"id": "001"}, {"id": "003"}, {"id": "004"}]
    om = receipts_page.omitted_ids(rows)
    assert [o["id"] for o in om["omitted"]] == ["002"]
    assert "no recorded explanation" in om["omitted"][0]["reason"]
    assert om["numbered_slots"] == 5 and om["published_records"] == 4


# ---- P140: crossing rule ---------------------------------------------------------

EXACT_RULE = {
    "broken": ("Broken means the canonical task did not produce output matching independent ground truth, "
                "after a reproduction. That covers four cases: (1) the server never starts or never answers "
                "initialize; (2) the task fails with an honest error; (3) the task fails but is reported as "
                "success (silent failure); or (4) the task returns wrong data."),
    "works_with_caveats": ("Works with caveats means the canonical output matched ground truth, but we found "
                            "something the listing doesn't tell you (for example: success-shaped or opaque errors "
                            "on secondary paths, a required environment workaround, a renamed tool, telemetry or "
                            "credential exposure, or non-JSON stdout noise)."),
    "deferred": "Deferred means ground truth could not be independently verified.",
    "error_handling": ("Error-handling quality alone never moves a verdict across the line unless it hides a "
                       "failure of the canonical task."),
}


def test_crossing_rule_is_exact_copy_in_json_and_page():
    assert _receipts()["verdict_crossing_rule"] == EXACT_RULE
    sec = _section(_page(), "verdict-crossing-rule")
    for text in EXACT_RULE.values():
        assert text in sec


# ---- P140: deferred summary row and both denominators ----------------------------

def test_verdict_breakdown_is_dynamic_and_consistent():
    rows = _rows()
    b = _receipts()["verdict_breakdown"]
    counts = Counter(r["verdict"] for r in rows)
    assert b["published_records"] == len(rows)
    for v in ("works", "works_with_caveats", "broken", "deferred"):
        assert b["counts"][v] == counts.get(v, 0)
    d = b["deferred"]
    assert d["total"] == counts.get("deferred", 0)
    assert d["credential_deferred"] + d["other_deferred"] == d["total"]
    assert len(d["credential_deferred_ids"]) == d["credential_deferred"]
    assert len(d["other_deferred_ids"]) == d["other_deferred"]
    deferred_ids = {r["id"] for r in rows if r["verdict"] == "deferred"}
    assert set(d["credential_deferred_ids"]) | set(d["other_deferred_ids"]) == deferred_ids
    assert b["non_deferred_records"] == len(rows) - d["total"]
    assert b == receipts_page.verdict_breakdown(rows)


def test_deferred_records_not_claiming_credentials_are_split_out():
    rows = _rows()
    d = receipts_page.verdict_breakdown(rows)["deferred"]
    by_id = {r["id"]: r for r in rows}
    for rid in d["credential_deferred_ids"]:
        head = by_id[rid]["headline"].lower()
        assert "needs key" in head or "needs oauth" in head or "credential" in head
    for rid in d["other_deferred_ids"]:
        head = by_id[rid]["headline"].lower()
        assert not ("needs key" in head or "needs oauth" in head)


def test_receipts_page_summary_table_has_deferred_row_and_both_denominators():
    rows = _rows()
    counts = Counter(r["verdict"] for r in rows)
    total = len(rows)
    deferred = counts.get("deferred", 0)
    nd = total - deferred
    sec = _section(_page(), "verdict-summary")
    assert "<table" in sec
    assert f'Share of all {total} published records' in sec
    assert f'Share of the {nd} non-deferred records' in sec
    m = re.search(r'<tr data-verdict="deferred">.*?</tr>', sec)
    assert m and f"<td>{deferred}</td>" in m.group(0)
    worked = counts.get("works", 0)
    w = re.search(r'<tr data-verdict="works">.*?</tr>', sec).group(0)
    assert f"{worked} of {total}" in w and f"{worked} of {nd}" in w
    assert "not a production-readiness rate" in sec


# ---- P143: upstream version-bump detection ---------------------------------------

def test_upstream_detection_documented_without_realtime_claims():
    doc = _receipts()
    u = doc["upstream_version_bump_detection"]
    assert u["applies_to_trigger"] == doc["recheck_policy"]["trigger"] == "90_days_or_upstream_version_bump"
    assert "Periodic release checks" in u["how"]
    assert "not real-time webhooks or automated CI triggers" in u["how"]
    assert "lanternworks@agentmail.to" in u["reports"]
    # recheck_policy itself is unchanged (pinned by existing tests).
    assert doc["recheck_policy"] == {
        "mode": "append_only_dated_rows",
        "window_days": 90,
        "trigger": "90_days_or_upstream_version_bump",
        "overwrites_prior_verdicts": False,
    }
    page = _page()
    start = page.index('<section id="recheck-policy"')
    sec = page[start:page.index("</section>", start)]
    assert 'id="upstream-version-bump-detection"' in sec
    assert "Who detects upstream version bumps" in sec
    assert "periodic release checks" in sec
    assert "not real-time webhooks or automated CI triggers" in sec
    assert "lanternworks@agentmail.to" in sec
    assert "report-issue" not in sec  # /report-issue/ does not exist; never link a 404


# ---- Existing records stay byte-identical ----------------------------------------

def test_tests_array_matches_source_index():
    assert _receipts()["tests"] == _rows()


# ---- Schema v2 readiness: unknown additive keys on records are tolerated ----------

def test_unknown_additive_record_keys_are_tolerated_and_preserved():
    source = json.loads(_source_bytes())
    mutated = copy.deepcopy(source)
    for i, row in enumerate(mutated["tests"]):
        row["schema_v2_future_field"] = {"gates": ["install", "initialize", "auth", "task"], "n": i}
        row["another_unknown_key"] = None
    mutated["future_top_level_key"] = ["ignored"]
    doc = receipts_page.build(json.dumps(mutated).encode("utf-8"))
    assert doc["tests"] == mutated["tests"]
    assert doc["counts"] == receipts_page.build(_source_bytes())["counts"]
    base = receipts_page.build(_source_bytes())
    for key in ("omitted_ids", "verdict_crossing_rule", "verdict_breakdown"):
        assert doc[key] == base[key]
    json.dumps(doc)  # serialisable


def test_unknown_additive_keys_render_on_page(tmp_path, monkeypatch):
    """Full write() against a copy of the repo data with unknown keys added to every record."""
    import shutil
    root = tmp_path / "site"
    for rel in ("data", "api/v1", "receipts"):
        src = ROOT / rel
        if src.exists():
            shutil.copytree(src, root / rel, dirs_exist_ok=True)
    feed = ROOT / "api/v1/gpu-prices.json"
    (root / "api/v1").mkdir(parents=True, exist_ok=True)
    shutil.copy(feed, root / "api/v1/gpu-prices.json")
    idx = root / "data/receipts-index.json"
    data = json.loads(idx.read_text(encoding="utf-8"))
    for row in data["tests"]:
        row["schema_v2_future_field"] = "future"
    idx.write_text(json.dumps(data), encoding="utf-8")

    import generate_seo_pages as g
    monkeypatch.setattr(g, "ROOT", root)
    receipts_page.write(g)
    out = json.loads((root / "api/v1/receipts.json").read_text(encoding="utf-8"))
    assert all(r["schema_v2_future_field"] == "future" for r in out["tests"])
    page = (root / "receipts/index.html").read_text(encoding="utf-8")
    assert 'id="omitted-ids"' in page and 'id="verdict-summary"' in page
    assert page.count('<article class="receipt"') == len(data["tests"])
