"""P121: Receipts recheck & correction policy on /receipts/ and in api/v1/receipts.json."""
import copy
import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import receipts_page  # noqa: E402


def _source_rows():
    return json.loads((ROOT / "data/receipts-index.json").read_text(encoding="utf-8"))["tests"]


def test_receipts_page_states_recheck_policy_and_honest_zero_retests():
    page = (ROOT / "receipts/index.html").read_text(encoding="utf-8")
    assert 'id="recheck-policy"' in page
    assert "Recheck &amp; correction policy" in page
    assert "Append-only dated rows" in page
    assert "never overwritten" in page
    assert "90 days after its" in page
    assert "upstream version changes, whichever comes first" in page
    rows = _source_rows()
    assert len(rows) == 96
    assert f"0 re-tests recorded yet across {len(rows)} single-run records" in html.unescape(page)


def test_receipts_json_exposes_recheck_policy_and_retest_stats():
    published = json.loads((ROOT / "api/v1/receipts.json").read_text(encoding="utf-8"))
    rows = _source_rows()
    # Existing keys and records are intact.
    for key in ("schema_version", "schema", "publication", "counts", "tests"):
        assert key in published
    assert published["tests"] == rows
    assert published["recheck_policy"] == {
        "mode": "append_only_dated_rows",
        "window_days": 90,
        "trigger": "90_days_or_upstream_version_bump",
        "overwrites_prior_verdicts": False,
    }
    stats = published["retest_stats"]
    assert stats["records"] == len(rows)
    assert stats["servers"] == len(rows)
    assert stats["retested_servers"] == 0
    assert stats["retest_rows"] == 0
    assert stats["verdict_flips"] == 0
    assert stats["summary"] == f"0 re-tests recorded yet across {len(rows)} single-run records"
    assert stats == receipts_page.retest_stats(rows)


def test_retest_stats_counts_append_only_reruns_and_flips():
    base = [
        {"id": "001", "package": "alpha-mcp", "server": "Alpha", "tested_at": "2026-10-29", "verdict": "broken"},
        {"id": "002", "package": "beta-mcp", "server": "Beta", "tested_at": "2026-10-30", "verdict": "works"},
        {"id": "003", "package": "gamma-mcp", "server": "Gamma", "tested_at": "2026-10-31", "verdict": "works_with_caveats"},
    ]
    zero = receipts_page.retest_stats(base)
    assert (zero["retested_servers"], zero["retest_rows"], zero["verdict_flips"]) == (0, 0, 0)
    assert zero["summary"] == "0 re-tests recorded yet across 3 single-run records"

    reruns = copy.deepcopy(base) + [
        # Alpha re-tested later: broken -> works (flip). Listed out of date order on purpose.
        {"id": "101", "package": "alpha-mcp", "server": "Alpha", "tested_at": "2026-12-20", "verdict": "works"},
        # Beta re-tested later with the same verdict (re-test, no flip).
        {"id": "102", "package": "beta-mcp", "server": "Beta", "tested_at": "2026-12-21", "verdict": "works"},
        # Alpha re-tested a third time: works -> works_with_caveats (second flip).
        {"id": "103", "package": "Alpha-MCP", "server": "Alpha", "tested_at": "2027-01-15", "verdict": "works_with_caveats"},
    ]
    stats = receipts_page.retest_stats(reruns)
    assert stats["records"] == 6
    assert stats["servers"] == 3
    assert stats["retested_servers"] == 2
    assert stats["retest_rows"] == 3
    assert stats["verdict_flips"] == 2
    assert stats["summary"] == "2 verdict flips across 3 re-tests (2 re-tested servers)"
    # Input rows are not mutated or reordered by the helper.
    assert [r["id"] for r in reruns] == ["001", "002", "003", "101", "102", "103"]


def test_build_adds_policy_without_changing_records():
    source = (ROOT / "data/receipts-index.json").read_bytes()
    doc = receipts_page.build(source)
    assert doc["tests"] == json.loads(source)["tests"]
    assert doc["recheck_policy"]["overwrites_prior_verdicts"] is False
    assert doc["retest_stats"]["retest_rows"] == 0
