"""P100 + P99 extra line: freshness-name docs and the workers.dev Browser Integrity Check sentence."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ("llms.txt", "USAGE.md", "api/index.html")
UA_NOTES = ("llms.txt", "USAGE.md", "api/index.html", "for-agents/index.html")


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_p100_freshness_names_documented():
    for rel in DOCS:
        text = _read(rel)
        assert "Feed freshness names (P100)" in text, rel
        assert "newest_row_checked_at" in text and "prices_verified_through" in text, rel
        assert "same timestamp under two names" in text, rel
        assert "reader_clock_age" in text and "definitions-only block" in text, rel
        assert "Frosty" not in text, rel


def test_p100_doc_claim_matches_current_feed():
    feed = json.loads(_read("api/v1/gpu-prices.json"))
    assert feed["newest_row_checked_at"] == feed["prices_verified_through"]
    assert all(r.get("verified_at") == r.get("checked_at") for r in feed["rates"])
    block = feed["reader_clock_age"]
    assert isinstance(block, dict) and block
    assert all(isinstance(v, str) for v in block.values()), "reader_clock_age should hold text only"


def test_p99_workers_dev_browser_integrity_sentence():
    for rel in UA_NOTES:
        text = _read(rel)
        assert "Browser Integrity Check can't be turned off on" in text, rel
        assert "workers.dev" in text, rel
        assert "hosted MCP endpoint" in text, rel
