"""P69 (Brain #1096 / #1121): find_available_gpus horizon buckets for a job window."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import contract  # noqa: E402
from core.deals import DealError, find_available_gpus  # noqa: E402
from core.gpu_availability import expires_at  # noqa: E402
from core.horizon import EXPIRES_BEFORE, NO_EXPIRY, VALID_PAST, classify  # noqa: E402
from core.contract import finalize, output_schema  # noqa: E402

NOW = datetime(2026, 11, 23, 18, 0, 0, tzinfo=timezone.utc)
FRESH = "2026-11-23T17:00:00Z"
STALE_8H = "2026-11-23T09:00:00Z"
LONG_EXPIRES = "2026-11-24T01:00:00Z"  # FRESH + 8h
SHORT_EXPIRES = "2026-11-23T20:00:00Z"
HORIZON = "2026-11-23T21:00:00Z"  # after short, before long
START = "2026-11-23T19:00:00Z"


def _av(in_stock, checked, expires=None, **kw):
    av = {"in_stock": in_stock, "checked_at": checked, "origin": "scout",
          "availability_expires_at": expires or expires_at(checked)}
    av.update(kw)
    return av


def _row(vendor, gpu="H100", price=2.0, av=None, min_gpus=1, **kw):
    r = {
        "advertiser": vendor, "vendor": vendor, "gpu": gpu, "tier": "On-demand",
        "vram_gb": 80, "gpu_count": min_gpus, "min_gpus": min_gpus,
        "hourly_equiv_usd": price, "hourly_usd": price, "billing_unit": "hourly",
        "source_url": f"https://example.test/{vendor.lower().replace(' ', '-')}",
        "verified_at": (av or {}).get("checked_at"),
        "checked_at": (av or {}).get("checked_at"),
        "availability": av or {},
    }
    r.update(kw)
    return r


def _feed(rates, held=None):
    return {"rates": rates, "held_stale": held or [],
            "availability_collected_at": "2026-11-23T12:53:11Z",
            "feed_updated_at": "2026-11-23T12:54:52Z"}


def _mixed_feed():
    # Long: valid through 01:00Z. Short: dies at 20:00Z. None: no expiry field.
    # Stale: expired at call time — must stay out of available.
    none_av = {"in_stock": True, "checked_at": FRESH, "origin": "scout"}
    return _feed([
        _row("LongCo", price=3.0, av=_av(True, FRESH, LONG_EXPIRES)),
        _row("ShortCo", price=2.0, av=_av(True, FRESH, SHORT_EXPIRES)),
        _row("NoneCo", price=2.5, av=none_av),
        _row("StaleCo", price=1.0, av=_av(True, STALE_8H, expires_at(STALE_8H))),
    ])


def test_without_horizon_output_is_unchanged():
    feed = _mixed_feed()
    out = find_available_gpus(feed, "H100", now=NOW)
    names = [r["advertiser"] for r in out["available"]]
    assert "StaleCo" not in names
    assert set(names) == {"LongCo", "ShortCo", "NoneCo"}
    assert "available_past_horizon" not in out
    assert "needed_until" not in out
    assert "needed_from" not in out
    assert all("horizon_bucket" not in r for r in out["available"])
    # call-time stale guard still holds: stale is unknown, not available
    assert any(r["advertiser"] == "StaleCo" and r.get("reason") == "stale" for r in out["unknown"])


def test_three_buckets_and_available_stays_call_time_list():
    feed = _mixed_feed()
    baseline = find_available_gpus(feed, "H100", now=NOW)
    out = find_available_gpus(feed, "H100", now=NOW, needed_until=HORIZON)
    # available is still the call-time list (same advertisers, same order)
    assert [r["advertiser"] for r in out["available"]] == [r["advertiser"] for r in baseline["available"]]
    assert out["available_total"] == baseline["available_total"] == 3
    assert out["needed_until"] == HORIZON
    assert "needed_from" not in out
    past = [r["advertiser"] for r in out["available_past_horizon"]]
    shorter = [r["advertiser"] for r in out["available_expires_before_horizon"]]
    none = [r["advertiser"] for r in out["available_no_expiry"]]
    assert past == ["LongCo"]
    assert shorter == ["ShortCo"]
    assert none == ["NoneCo"]
    assert out["available_past_horizon_total"] == 1
    assert out["available_expires_before_horizon_total"] == 1
    assert out["available_no_expiry_total"] == 1
    by = {r["advertiser"]: r for r in out["available"]}
    assert by["LongCo"]["horizon_bucket"] == VALID_PAST
    assert by["LongCo"]["valid_at_call"] is True
    assert by["LongCo"]["valid_past_finish"] is True
    assert by["ShortCo"]["horizon_bucket"] == EXPIRES_BEFORE
    assert by["ShortCo"]["valid_past_finish"] is False
    assert by["NoneCo"]["horizon_bucket"] == NO_EXPIRY
    assert by["NoneCo"]["valid_past_finish"] is False
    assert "StaleCo" not in past + shorter + none
    assert "available is still the call-time stale-guard list" in out["note"]
    assert "Only available_past_horizon is evidence" in out["note"]


def test_needed_from_and_until_set_start_and_finish_flags():
    out = find_available_gpus(_mixed_feed(), "H100", now=NOW, needed_from=START, needed_until=HORIZON)
    by = {r["advertiser"]: r for r in out["available"]}
    # Short expires 20:00: valid past 19:00 start, not past 21:00 finish.
    assert by["ShortCo"]["valid_past_start"] is True
    assert by["ShortCo"]["valid_past_finish"] is False
    assert by["ShortCo"]["horizon_bucket"] == EXPIRES_BEFORE
    assert by["LongCo"]["valid_past_start"] is True
    assert by["LongCo"]["valid_past_finish"] is True
    assert by["LongCo"]["horizon_bucket"] == VALID_PAST
    assert by["NoneCo"]["valid_past_start"] is False
    assert by["NoneCo"]["valid_past_finish"] is False
    assert out["needed_from"] == START
    assert out["needed_until"] == HORIZON


def test_only_needed_from_buckets_against_start():
    # Long and Short both expire after 19:00; None has no expiry so is not evidence.
    out = find_available_gpus(_mixed_feed(), "H100", now=NOW, needed_from=START)
    assert out["needed_from"] == START
    assert "needed_until" not in out
    past = [r["advertiser"] for r in out["available_past_horizon"]]
    none = [r["advertiser"] for r in out["available_no_expiry"]]
    assert set(past) == {"LongCo", "ShortCo"}
    assert none == ["NoneCo"]
    assert out["available_expires_before_horizon"] == []


def test_expiry_equal_to_horizon_is_valid_past():
    feed = _feed([_row("EdgeCo", av=_av(True, FRESH, HORIZON))])
    out = find_available_gpus(feed, "H100", now=NOW, needed_until=HORIZON)
    assert out["available_past_horizon_total"] == 1
    assert out["available"][0]["horizon_bucket"] == VALID_PAST
    assert out["available"][0]["valid_past_finish"] is True


def test_stale_never_enters_horizon_lists():
    out = find_available_gpus(_mixed_feed(), "H100", now=NOW, needed_until=HORIZON)
    for key in ("available", "available_past_horizon", "available_expires_before_horizon", "available_no_expiry"):
        assert all(r["advertiser"] != "StaleCo" for r in out[key])


def test_ranking_unchanged_when_horizon_set():
    feed = _mixed_feed()
    a = [r["advertiser"] for r in find_available_gpus(feed, "H100", now=NOW)["available"]]
    b = [r["advertiser"] for r in find_available_gpus(feed, "H100", now=NOW, needed_until=HORIZON)["available"]]
    assert a == b


def test_limit_slices_split_lists_totals_count_all():
    # Three long-horizon rows, limit 1: list length 1, total 3.
    rates = [
        _row("A", price=3.0, av=_av(True, FRESH, LONG_EXPIRES)),
        _row("B", price=2.0, av=_av(True, FRESH, LONG_EXPIRES)),
        _row("C", price=1.0, av=_av(True, FRESH, LONG_EXPIRES)),
    ]
    out = find_available_gpus(_feed(rates), "H100", limit=1, now=NOW, needed_until=HORIZON)
    assert out["available_total"] == 3
    assert len(out["available"]) == 1
    assert out["available_past_horizon_total"] == 3
    assert len(out["available_past_horizon"]) == 1


def test_invalid_needed_until_is_invalid_argument():
    feed = _feed([_row("LongCo", av=_av(True, FRESH, LONG_EXPIRES))])
    with pytest.raises(DealError) as ei:
        find_available_gpus(feed, "H100", now=NOW, needed_until="not-a-date")
    assert ei.value.code == "invalid_argument"
    assert "needed_until" in ei.value.message
    assert "ISO-8601" in ei.value.message
    assert 'Example: find_available_gpus(gpu="H100", needed_until="2026-11-25T21:00:00Z")' in ei.value.message


def test_date_only_needed_from_is_invalid_argument():
    feed = _feed([_row("LongCo", av=_av(True, FRESH, LONG_EXPIRES))])
    with pytest.raises(DealError) as ei:
        find_available_gpus(feed, "H100", now=NOW, needed_from="2026-11-25")
    assert ei.value.code == "invalid_argument"
    assert "needed_from" in ei.value.message


def test_needed_from_after_needed_until_is_invalid_argument():
    feed = _feed([_row("LongCo", av=_av(True, FRESH, LONG_EXPIRES))])
    with pytest.raises(DealError) as ei:
        find_available_gpus(feed, "H100", now=NOW, needed_from=HORIZON, needed_until=START)
    assert ei.value.code == "invalid_argument"
    assert "needed_from must be at or before needed_until" in ei.value.message


def test_sold_out_and_unknown_not_classified():
    rates = [
        _row("LongCo", av=_av(True, FRESH, LONG_EXPIRES)),
        _row("SoldCo", price=1.5, av=_av(False, FRESH, LONG_EXPIRES)),
        _row("StaleCo", price=1.0, av=_av(True, STALE_8H, expires_at(STALE_8H))),
    ]
    out = find_available_gpus(_feed(rates), "H100", now=NOW, needed_until=HORIZON)
    assert out["sold_out_total"] == 1 and out["sold_out"][0]["advertiser"] == "SoldCo"
    assert "horizon_bucket" not in out["sold_out"][0]
    assert all("horizon_bucket" not in r for r in out["unknown"])


def test_classify_no_expiry_is_not_evidence():
    flags = classify({"availability_expires_at": None}, needed_from=None,
                     needed_until=datetime(2026, 11, 23, 21, 0, tzinfo=timezone.utc))
    assert flags["horizon_bucket"] == NO_EXPIRY
    assert flags["valid_past_finish"] is False


def test_brief_and_full_keep_horizon_fields():
    import copy
    import jsonschema
    raw = find_available_gpus(_mixed_feed(), "H100", now=NOW, needed_from=START, needed_until=HORIZON)
    for mode in ("full", "brief"):
        wrapped = finalize("find_available_gpus", copy.deepcopy(raw), mode)
        assert wrapped["ok"] is True
        assert wrapped["needed_until"] == HORIZON
        assert wrapped["available_past_horizon_total"] == 1
        assert wrapped["available"][0].get("horizon_bucket")
        jsonschema.validate(json.loads(json.dumps(wrapped)), output_schema("find_available_gpus"))

@pytest.mark.parametrize("value", [123, 0, True, 1.5, ["2026-11-25T21:00:00Z"], {"iso": "2026-11-25T21:00:00Z"}])
def test_non_string_needed_until_is_invalid_argument(value):
    """A typo is invalid_argument; a non-string must not be treated as unset."""
    feed = _feed([_row("LongCo", av=_av(True, FRESH, LONG_EXPIRES))])
    with pytest.raises(DealError) as ei:
        find_available_gpus(feed, "H100", now=NOW, needed_until=value)
    assert ei.value.code == "invalid_argument"
    assert "needed_until" in ei.value.message
    assert "ISO-8601" in ei.value.message


def test_blank_needed_until_stays_unset():
    feed = _feed([_row("LongCo", av=_av(True, FRESH, LONG_EXPIRES))])
    out = find_available_gpus(feed, "H100", now=NOW, needed_until="  ")
    assert "needed_until" not in out
    assert "available_past_horizon" not in out

