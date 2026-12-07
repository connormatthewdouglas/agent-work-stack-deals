"""P93 (gigawatt, Colony 3ddecd3e, comment 0bb0ed38): feed age at read time on the reader's clock,
separate from build lag (P89 feed_lag_minutes)."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core import contract
from core.reader_clock_age import (
    READER_CLOCK_KEYS, STATIC_DOC, STATIC_KEY, reader_clock_age_fields, static_doc,
)

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"
TOOLS = ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost", "get_price_changes")


def _t(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def test_age_at_read_time_from_injected_clock():
    feed = {"feed_updated_at": "2026-12-07T17:10:06Z"}
    f = reader_clock_age_fields(feed, now=_t("2026-12-07T20:40:06Z"))
    assert f["served_at"] == "2026-12-07T20:40:06Z"
    assert f["served_at_basis"] == "reader_clock"
    assert f["feed_age_seconds"] == 3 * 3600 + 30 * 60
    assert f["feed_age_minutes"] == 210.0
    assert f["feed_age_basis"] == "reader_clock"
    assert f["feed_age_null_reason"] is None


def test_age_grows_with_reader_clock_while_file_is_unchanged():
    feed = {"feed_updated_at": "2026-12-07T17:10:06Z"}
    base = _t("2026-12-07T18:00:00Z")
    ages = [reader_clock_age_fields(feed, now=base + timedelta(hours=h))["feed_age_seconds"] for h in (0, 1, 5)]
    assert ages == [50 * 60 - 6, 110 * 60 - 6, 350 * 60 - 6]


def test_pinned_build_clock_is_not_the_reader_clock(monkeypatch):
    # LW_AVAIL_NOW pins the build clock to feed_updated_at in tests/rebuilds; the reader clock ignores it.
    feed = {"feed_updated_at": "2026-12-07T17:10:06Z"}
    monkeypatch.setenv("LW_AVAIL_NOW", "2026-12-07T17:10:06Z")
    before = datetime.now(timezone.utc).replace(microsecond=0)
    f = reader_clock_age_fields(feed)
    after = datetime.now(timezone.utc)
    assert before <= _t(f["served_at"]) <= after
    assert f["feed_age_seconds"] == int((_t(f["served_at"]) - _t(feed["feed_updated_at"])).total_seconds())


@pytest.mark.parametrize("feed,reason", [
    (None, "no_feed_updated_at"),
    ({}, "no_feed_updated_at"),
    ({"feed_updated_at": None}, "no_feed_updated_at"),
    ({"feed_updated_at": "  "}, "no_feed_updated_at"),
    ({"feed_updated_at": "yesterday"}, "unparseable_feed_updated_at"),
    ({"feed_updated_at": 12345}, "unparseable_feed_updated_at"),
])
def test_missing_stamp_is_null_with_reason_never_zero(feed, reason):
    f = reader_clock_age_fields(feed, now=_t("2026-12-07T20:00:00Z"))
    assert f["served_at"] == "2026-12-07T20:00:00Z"
    assert f["feed_age_seconds"] is None and f["feed_age_minutes"] is None
    assert f["feed_age_basis"] is None
    assert f["feed_age_null_reason"] == reason


def test_server_clock_behind_feed_stamp_is_null_not_negative_or_zero():
    f = reader_clock_age_fields({"feed_updated_at": "2026-12-07T17:10:06Z"}, now=_t("2026-12-07T17:00:00Z"))
    assert f["feed_age_seconds"] is None
    assert f["feed_age_null_reason"] == "served_at_before_feed_updated_at"


def test_offset_stamp_and_injected_naive_clock_are_utc():
    f = reader_clock_age_fields({"feed_updated_at": "2026-12-07T12:10:06-05:00"},
                                now=datetime(2026, 12, 7, 18, 10, 6))
    assert f["served_at"] == "2026-12-07T18:10:06Z"
    assert f["feed_age_seconds"] == 3600


def test_get_price_changes_age_uses_the_feed_behind_its_lag_fields():
    """get_price_changes' P89 lag comes from the local gpu-prices.json copy; its read-time age uses the same copy."""
    from datetime import timedelta
    from mcp_server import server
    import core.deals as core_deals
    local = core_deals._prices_feed_for_lag()
    if local is None:
        pytest.skip("no local gpu-prices.json copy")
    stamp = _t(local["feed_updated_at"])
    when = stamp + timedelta(minutes=90)
    import core.reader_clock_age as rca
    orig = rca.request_clock
    rca.request_clock = lambda now=None: when
    try:
        out = server.get_price_changes(mode="full")
    finally:
        rca.request_clock = orig
    assert out["feed_age_seconds"] == 5400
    if out.get("newest_row_checked_at") and out.get("feed_lag_minutes") is not None:
        lag_s = (stamp - _t(out["newest_row_checked_at"])).total_seconds() / 60
        assert round(lag_s, 1) == out["feed_lag_minutes"]


def test_static_doc_is_constant_and_has_no_read_time_value():
    a, b = static_doc(), static_doc()
    assert a == b == STATIC_DOC
    a["build_lag"] = "mutated"
    assert STATIC_DOC["build_lag"] != "mutated"
    text = json.dumps(STATIC_DOC)
    assert "feed_lag_minutes" in text and "feed_updated_at" in text
    assert "served_at" in text


def test_published_feed_carries_static_doc_and_no_read_time_fields():
    feed = json.loads(FEED.read_text())
    assert feed[STATIC_KEY] == STATIC_DOC
    for k in ("served_at", "feed_age_seconds", "feed_age_minutes"):
        assert k not in feed


def test_contract_schema_and_brief_keep_reader_clock_fields():
    for t in TOOLS:
        props = contract.EXTRA_PROPS[t]
        for k in READER_CLOCK_KEYS:
            assert k in props, (t, k)
            assert k in contract.SPEC[t][3], (t, k)
        assert props["feed_age_basis"]["enum"] == ["reader_clock", None]


def _fixed(monkeypatch, when):
    import core.reader_clock_age as rca
    monkeypatch.setattr(rca, "request_clock", lambda now=None: when)


def test_mcp_tools_return_reader_clock_age_in_brief_and_full(monkeypatch):
    from mcp_server import server
    # The MCP loader may serve the live feed (LANTERN_* unset), so read the stamp the tool itself loaded.
    from mcp_server import server as _srv
    import core.deals as core_deals
    loader_stamp = _t(_srv.gpu_loader.load()["feed_updated_at"])
    lag_feed = core_deals._prices_feed_for_lag()
    lag_stamp = _t(lag_feed["feed_updated_at"]) if lag_feed else loader_stamp
    calls = {
        "compare_gpu_prices": (lambda mode: server.compare_gpu_prices(gpu="H100", mode=mode), loader_stamp),
        "find_available_gpus": (lambda mode: server.find_available_gpus(gpu="H100", mode=mode), loader_stamp),
        "estimate_job_cost": (lambda mode: server.estimate_job_cost(gpu_family="H100", job_hours=10, mode=mode),
                              loader_stamp),
        # get_price_changes measures against the copy that supplied its P89 lag fields
        "get_price_changes": (lambda mode: server.get_price_changes(mode=mode), lag_stamp),
    }
    for name, (call, stamp) in calls.items():
        when = stamp + timedelta(hours=2, seconds=5)
        _fixed(monkeypatch, when)
        for mode in ("brief", "full"):
            out = call(mode)
            assert out.get("ok") is True, (name, mode, out.get("error"))
            assert out["served_at"] == when.strftime("%Y-%m-%dT%H:%M:%SZ"), (name, mode)
            assert out["served_at_basis"] == "reader_clock"
            assert out["feed_age_seconds"] == 7205, (name, mode, out["feed_age_seconds"])
            assert out["feed_age_minutes"] == 120.1
            assert out["feed_age_null_reason"] is None
            # build lag is still there and unchanged in meaning
            assert "feed_lag_minutes" in out, (name, mode)


def test_mcp_error_envelope_gets_no_reader_clock_fields():
    from mcp_server import server
    out = server.compare_gpu_prices(gpu="not-a-real-gpu-xyz", mode="full")
    assert out.get("ok") is False
    for k in READER_CLOCK_KEYS:
        assert k not in out
