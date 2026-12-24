"""Eligibility max_price_age_hours uses the precise price age (follow-up to the price-age rounding fix).

core.eligibility.facts fed the 0.1 h rounded display value (data_age_hours) into the max_price_age_hours check, so
for up to 3 minutes after a price passed the caller's limit the row still counted as meeting it. The check now uses
data_age.exact_age_hours, like every other threshold. price_age_hours is an internal eligibility fact (watch alert
matching); it is not a published display field.
"""
from datetime import datetime, timedelta, timezone

import pytest

from core import data_age, eligibility

NOW = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
MIN = 1 / 60


def _row(hours_old):
    ts = (NOW - timedelta(hours=hours_old)).isoformat().replace("+00:00", "Z")
    return {"advertiser": "V", "gpu": "A100", "vram_gb": 80, "hourly_equiv_usd": 1.0, "tier": "On-demand",
            "tier_class": "on-demand", "verified_at": ts, "checked_at": ts}


@pytest.mark.parametrize("limit", [24, 48])
@pytest.mark.parametrize("offset_min, past", [(-1, False), (0, False), (1, True), (2, True), (4, True)])
def test_max_price_age_uses_precise_age(limit, offset_min, past):
    row = _row(limit + offset_min * MIN)
    c = eligibility.normalize(gpu="A100", max_price_age_hours=limit)
    res = eligibility.check(eligibility.facts(row, NOW), c)
    assert (res["eligible"] is False) is past, res
    if offset_min in (1, 2):
        assert data_age.age_fields(row, NOW)["data_age_hours"] == float(limit)  # display still rounds to the limit


def test_undated_price_age_is_unknown_not_zero():
    f = eligibility.facts({"advertiser": "V", "gpu": "A100"}, NOW)
    assert f["price_age_hours"] is None
    res = eligibility.check(f, eligibility.normalize(gpu="A100", max_price_age_hours=48))
    assert res["eligible"] is False and res["unknown"]


def test_future_timestamp_age_is_clamped_to_zero_not_negative():
    row = _row(-2)  # verified 2 h after the clock
    assert data_age.exact_age_hours(row, NOW) == 0.0
    assert data_age.age_fields(row, NOW) == {"data_age_hours": 0.0, "degraded": False, "stale": False}
    assert eligibility.facts(row, NOW)["price_age_hours"] == 0.0
