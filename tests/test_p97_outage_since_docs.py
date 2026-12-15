"""P97 docs: llms.txt Provider outages section matches the P97 outage fields."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SENTENCES = (
    "`since` on a provider outage is the start of the current unbroken run of failures.",
    "A success in between shows up as `failures_contiguous: false` plus `intervening_success_at` on the same record, not as a new record.",
    "`failures_contiguous` is null, with a `failures_contiguous_null_reason`, when it can't be decided, and `since` can be null with `since_null_reason`.",
    "`provider_partial_outages` records carry the same contiguity fields (`failures_contiguous`, `intervening_success_at`) but have no `since`.",
)


def _section() -> str:
    text = (ROOT / "llms.txt").read_text(encoding="utf-8")
    start = text.index("\n## Provider outages\n")
    end = text.index("\n## ", start + 1)
    return text[start:end]


def test_llms_provider_outages_section():
    sec = _section()
    for s in SENTENCES:
        assert s in sec, s
    assert "Frosty" not in sec


def _assert_documented_fields(feed):
    full = feed["provider_outages"]
    assert full, "expected provider_outages records in the committed feed"
    for o in full:
        for k in ("since", "since_null_reason", "failures_contiguous", "failures_contiguous_null_reason", "intervening_success_at"):
            assert k in o, (o.get("id"), k)
        assert o["failures_contiguous"] is None or isinstance(o["failures_contiguous"], bool)
    for o in feed["provider_partial_outages"]:
        assert "failures_contiguous" in o and "intervening_success_at" in o
        assert "since" not in o


def test_documented_fields_exist_on_outage_records():
    """Fixture path: an outage feed built inside the test, so this holds when the committed feed has no outages."""
    from tests.outage_fixture import build_outage_feed
    feed = build_outage_feed()
    assert feed["provider_partial_outages"], "fixture must contain a partial outage"
    _assert_documented_fields(feed)


def test_documented_fields_exist_on_outage_records_live_feed():
    """Live path: the committed feed, asserted exactly as before; skipped only when it has no provider outages."""
    import pytest
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))
    if not feed["provider_outages"]:
        pytest.skip("committed feed has no provider outages; fixture path covered")
    _assert_documented_fields(feed)
