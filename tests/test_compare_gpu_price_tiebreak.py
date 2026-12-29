"""Tied compare_gpu_prices rows are ordered by rate_id, independent of input order."""
import copy
import sys
from datetime import datetime, timedelta, timezone
from itertools import permutations
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import deals, ids  # noqa: E402

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)


def _row(advertiser, price, tier="On-demand", *, age_hours=1, in_stock=True, vram=80, interruptible=False):
    stamp = (NOW - timedelta(hours=age_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "advertiser": advertiser,
        "gpu": "H100 PCIe",
        "vram_gb": vram,
        "gpu_count": 1,
        "min_gpus": 1,
        "tier": tier,
        "interruptible": interruptible,
        "unit": "hour",
        "billing_unit": "hourly",
        "price_usd": price,
        "hourly_equiv_usd": price,
        "checked_at": stamp,
        "verified_at": stamp,
        "source_url": "https://example.com/prices",
        "availability": {"in_stock": in_stock, "checked_at": stamp},
    }


def _feed(rows):
    return {"feed_updated_at": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "rates": copy.deepcopy(list(rows))}


def _primary(r):
    age = (NOW - datetime.fromisoformat(r["verified_at"].replace("Z", "+00:00"))).total_seconds() / 3600
    return (deals.tier_class(r) == "reserved", age > 48, r["availability"]["in_stock"] is False,
            r["hourly_equiv_usd"], r["advertiser"], r["gpu"])


@pytest.mark.parametrize("options", [
    {},
    {"on_demand_only": True},
    {"include_reserved": True},
    {"max_data_age_hours": 720},
], ids=["default", "on-demand", "include-reserved", "age-override"])
def test_tied_rows_break_on_rate_id_without_changing_other_ranking(monkeypatch, options):
    monkeypatch.setenv("LW_AVAIL_NOW", NOW.strftime("%Y-%m-%dT%H:%M:%SZ"))
    # Same advertiser and GPU, different memory sizes and offers: all primary sort components tie.
    tied = [
        _row("Example Vendor", 2.0, vram=40),
        _row("Example Vendor", 2.0, vram=80),
        _row("Example Vendor", 2.0, "Community instance", vram=80),
    ]
    # Use on-demand rows only in the on-demand case.
    if options.get("on_demand_only"):
        tied[2] = _row("Example Vendor", 2.0, vram=141)

    cheaper = _row("Zed Vendor", 1.5)
    same_price_other_vendor = _row("Alpha Vendor", 2.0)
    dearer = _row("Omega Vendor", 2.5)
    degraded = _row("Beta Vendor", 0.5, age_hours=72)
    sold_out = _row("Gamma Vendor", 1.0, "Spot instance", in_stock=False, interruptible=True)
    reserved = _row("Example Vendor", 0.25, "Reserved 3 month")

    rows = tied + [cheaper, same_price_other_vendor, dearer, degraded, sold_out, reserved]
    data = _feed(rows)
    original = copy.deepcopy(data)

    def selected(r):
        if options.get("on_demand_only") and not deals.on_demand_for_filter(r):
            return False
        if not options.get("include_reserved") and deals.tier_class(r) == "reserved":
            return False
        return True

    def expected_key(r):
        p = _primary(r)
        if options.get("max_data_age_hours") is not None:
            p = (p[0], False) + p[2:]
        return p + (ids.rate_id(r),)

    expected_rows = sorted((r for r in rows if selected(r)), key=expected_key)
    expected = [ids.rate_id(r) for r in expected_rows]
    assert len(set(expected)) == len(expected)

    # Every permutation of the tied rows, plus reversed whole feeds.
    feeds = [list(p) + rows[len(tied):] for p in permutations(tied)]
    feeds.append(list(reversed(rows)))
    for order in feeds:
        out = deals.compare_gpu_prices(_feed(order), "H100", limit=25, now=NOW, **options)
        assert [r["rate_id"] for r in out["results"]] == expected
        assert [r["rank"] for r in out["results"]] == list(range(1, len(expected) + 1))

        # The tie-breaker applies before the limit cuts the list.
        cutoff = min(expected.index(ids.rate_id(r)) for r in tied) + 1
        limited = deals.compare_gpu_prices(_feed(order), "H100", limit=cutoff, now=NOW, **options)
        assert [r["rate_id"] for r in limited["results"]] == expected[:cutoff]

    result = deals.compare_gpu_prices(data, "H100", limit=25, now=NOW, **options)
    assert data == original
    assert set(r["rate_id"] for r in result["results"]) == {ids.rate_id(r) for r in rows if selected(r)}


def test_same_price_secure_and_spot_offers_are_ordered_by_rate_id(monkeypatch):
    monkeypatch.setenv("LW_AVAIL_NOW", NOW.strftime("%Y-%m-%dT%H:%M:%SZ"))
    secure = _row("Lium", 2.0, "Marketplace secure node")
    spot = _row("Lium", 2.0, "Marketplace spot node (interruptible)", interruptible=True)
    secure_id, spot_id = ids.rate_id(secure), ids.rate_id(spot)
    assert secure_id != spot_id
    for order in ([secure, spot], [spot, secure]):
        data = _feed(order)
        out = deals.compare_gpu_prices(data, "H100", limit=25, now=NOW)
        assert [r["rate_id"] for r in out["results"]] == sorted([secure_id, spot_id])
        on_demand = deals.compare_gpu_prices(data, "H100", limit=25, now=NOW, on_demand_only=True)
        assert [r["rate_id"] for r in on_demand["results"]] == [secure_id]
