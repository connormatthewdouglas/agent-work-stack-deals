"""P120 / P122 / P123: caveat-axis and failure-mode breakdowns, Batch 2+ method wording, LIMITS attribution."""
import hashlib
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import receipts_page  # noqa: E402

INDEX_SHA256 = "0b2b2a97032d986d7b3a01032f1dc5f8527de5eaf3751f9ac585ad4d55e598f9"
INDEX_BYTES = 157933

LOCKED_METHOD = (
    'From Batch 2 onward, every Receipts test also runs three checks. <strong>Empty-result check:</strong> '
    'when a query returns no results, the transcript records what was queried, the scope searched, and the '
    'count returned, alongside the independently known count for that scope. <strong>Positive-control check:</strong> '
    'in the same session we run a query whose answer must exist; if the control does not return the known answer, '
    'an empty result is not accepted as "nothing exists." <strong>Renamed-argument test:</strong> we resend a valid '
    'call with one required argument renamed and record whether the server returns a proper error (JSON-RPC error '
    'or isError: true) or silently accepts the call.'
)
BASE_FIELDS = {
    "canonical_task", "category", "caveats", "ground_truth", "headline", "id", "package", "registry",
    "server", "tested_at", "tester", "transcript", "verdict", "version", "writeup",
}
ADDITIVE_FIELDS = {"caveat_axis", "egress_note", "residue_note", "failure_mode", "secondary_failure_modes"}


def _rows():
    return json.loads((ROOT / "data/receipts-index.json").read_text(encoding="utf-8"))["tests"]


def _page():
    return (ROOT / "receipts/index.html").read_text(encoding="utf-8")


def _api():
    return json.loads((ROOT / "api/v1/receipts.json").read_text(encoding="utf-8"))


def _card(page: str, rid: str) -> str:
    start = page.index(f'<article class="receipt" id="test-{rid}">')
    end = page.index("</article>", start)
    return page[start:end]


def test_index_is_the_verified_handoff_and_only_adds_classification_fields():
    raw = (ROOT / "data/receipts-index.json").read_bytes()
    assert len(raw) == INDEX_BYTES
    assert hashlib.sha256(raw).hexdigest() == INDEX_SHA256
    assert receipts_page.SOURCE_SHA256 == INDEX_SHA256
    rows = _rows()
    assert len(rows) == 121
    for row in rows:
        keys = set(row)
        assert BASE_FIELDS <= keys, row["id"]
        assert keys - BASE_FIELDS <= ADDITIVE_FIELDS, (row["id"], keys - BASE_FIELDS - ADDITIVE_FIELDS)
        if row["verdict"] == "works_with_caveats":
            assert row["caveat_axis"] in receipts_page.CAVEAT_AXES
            assert "failure_mode" not in row
        elif row["verdict"] == "broken":
            assert row["failure_mode"] in receipts_page.FAILURE_MODES
            assert "caveat_axis" not in row
        else:
            assert not (keys & ADDITIVE_FIELDS), row["id"]
    assert sum(1 for r in rows if r["verdict"] == "works_with_caveats") == 36
    assert sum(1 for r in rows if r["verdict"] == "broken") == 39


def test_p120_caveat_axis_counts_on_page_and_in_json():
    rows = _rows()
    expected = {"functional_quirk": 26, "both": 10, "egress_or_residue": 0, "unverified": 0}
    computed = {k: sum(1 for r in rows if r["verdict"] == "works_with_caveats" and r.get("caveat_axis") == k)
                for k in expected}
    assert computed == expected
    api = _api()
    assert api["caveat_axis_counts"] == expected
    assert api["tests"] == rows
    page = _page()
    assert 'id="caveat-axis-breakdown"' in page
    section = page[page.index('id="caveat-axis-breakdown"'):page.index('id="failure-mode-breakdown"')]
    for key, label in (("functional_quirk", "functional quirk"), ("both", "both (functional + egress/residue)"),
                       ("egress_or_residue", "egress/residue only"), ("unverified", "unverified")):
        assert f'<li data-caveat-axis="{key}"><strong>{expected[key]}</strong> {html.escape(label)}</li>' in section
    # Per-row badge on every works_with_caveats row, and on no other row.
    for row in rows:
        card = _card(page, row["id"])
        if row["verdict"] == "works_with_caveats":
            assert f'data-caveat-axis="{row["caveat_axis"]}"' in card, row["id"]
        else:
            assert "data-caveat-axis=" not in card, row["id"]
    assert page.count('<span class="receipt-badge" data-caveat-axis=') == 36


def test_p120_egress_and_residue_notes_render_where_recorded():
    rows = _rows()
    page = _page()
    api_rows = {r["id"]: r for r in _api()["tests"]}
    egress = [r for r in rows if r.get("egress_note")]
    residue = [r for r in rows if r.get("residue_note")]
    assert egress and residue
    for row in rows:
        card = _card(page, row["id"])
        if row.get("egress_note"):
            assert "Egress note:" in card and html.escape(row["egress_note"]) in card, row["id"]
            assert api_rows[row["id"]]["egress_note"] == row["egress_note"]
        else:
            assert "Egress note:" not in card, row["id"]
        if row.get("residue_note"):
            assert "Residue note:" in card and html.escape(row["residue_note"]) in card, row["id"]
            assert api_rows[row["id"]]["residue_note"] == row["residue_note"]
        else:
            assert "Residue note:" not in card, row["id"]
        if row["verdict"] == "works_with_caveats":
            assert api_rows[row["id"]]["caveat_axis"] == row["caveat_axis"]


def test_p122_failure_mode_counts_on_page_and_in_json():
    rows = _rows()
    expected = {"never_started": 26, "silent_failure": 6, "honest_error": 4, "wrong_output": 2, "unverified": 1}
    computed = {k: sum(1 for r in rows if r["verdict"] == "broken" and r.get("failure_mode") == k) for k in expected}
    assert computed == expected
    api = _api()
    assert api["failure_mode_counts"] == expected
    by_id = {r["id"]: r for r in rows}
    assert by_id["070"]["failure_mode"] == "unverified"
    page = _page()
    section = page[page.index('id="failure-mode-breakdown"'):page.index("</section>", page.index('id="failure-mode-breakdown"'))]
    for key, label in (("never_started", "never started"), ("silent_failure", "silent failure"),
                       ("honest_error", "honest error"), ("wrong_output", "wrong output"), ("unverified", "unverified")):
        assert f'<li data-failure-mode="{key}"><strong>{expected[key]}</strong> {label}</li>' in section
    api_rows = {r["id"]: r for r in api["tests"]}
    for row in rows:
        card = _card(page, row["id"])
        if row["verdict"] == "broken":
            assert f'data-failure-mode="{row["failure_mode"]}"' in card, row["id"]
            assert api_rows[row["id"]]["failure_mode"] == row["failure_mode"]
            if row.get("secondary_failure_modes"):
                assert api_rows[row["id"]]["secondary_failure_modes"] == row["secondary_failure_modes"]
                assert "also:" in card, row["id"]
        else:
            assert "data-failure-mode=" not in card, row["id"]
    assert page.count('<span class="receipt-badge" data-failure-mode=') == 39
    assert 'data-failure-mode="unverified"' in _card(page, "070")


def test_p123_locked_batch2_method_wording_is_verbatim():
    page = _page()
    assert 'id="batch2-method"' in page
    assert f"<p>{LOCKED_METHOD}</p>" in page
    assert receipts_page.BATCH2_METHOD_HTML == LOCKED_METHOD
    text = html.unescape(re.sub(r"<[^>]+>", "", LOCKED_METHOD))
    assert text.startswith("From Batch 2 onward, every Receipts test also runs three checks.")


def test_limits_wording_credits_both_testers():
    limits = receipts_page.LIMITS
    assert "Pax-authored" not in limits
    assert "Pax for #000–#087" in limits and "Proof for #088–#122" in limits
    rows = {r["id"]: r for r in _rows()}
    assert all(rows[i]["tester"] == "Proof" for i in rows if i >= "088")
    assert all(rows[i]["tester"] != "Proof" for i in rows if i < "088")
    page = _page()
    assert html.escape(limits) in page
    assert "Pax-authored summaries" not in page
    api = _api()
    assert api["publication"]["limitations"] == limits
