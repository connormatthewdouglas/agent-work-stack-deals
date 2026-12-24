"""P117 (Brain #2027), P118 (Brain #2028) and Trial's live MCP stale/brief/moves findings (Dec 24).

Additive fields only: ranking, results, quote_id and receipts are unchanged.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _clock():
    """The suite pins LW_AVAIL_NOW to the committed feed stamp (autouse); date fixtures from that clock."""
    import os
    v = os.environ.get("LW_AVAIL_NOW")
    now = datetime.fromisoformat(v.replace("Z", "+00:00")) if v else datetime.now(timezone.utc)
    return now.astimezone(timezone.utc).replace(microsecond=0)


def _row(vendor, price, hours_old, now, gpu="H100 PCIe", tier="On-demand", tier_class="on-demand", in_stock=None):
    ts = (now - timedelta(hours=hours_old)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"advertiser": vendor, "gpu": gpu, "vram_gb": 80, "tier": tier, "tier_class": tier_class,
            "price_usd": price, "hourly_equiv_usd": price, "unit": "hour", "gpu_count": 1, "source_url": f"https://example.com/{vendor}",
            "verified_at": ts, "checked_at": ts, "availability": {"in_stock": in_stock, "checked_at": ts}}


@pytest.fixture
def feed(tmp_path, monkeypatch):
    now = _clock()
    rows = [
        _row("StaleA", 2.70, 230, now),
        _row("StaleB", 2.99, 231, now),
        _row("StaleC", 3.10, 225, now),
        _row("CheapMarket", 1.90, 226, now, tier="Marketplace secure node", tier_class="marketplace"),
    ]
    doc = {"feed_updated_at": (now - timedelta(hours=200)).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "rates": rows, "held_stale": [], "hours_per_month": 730}
    p = tmp_path / "gpu-prices.json"
    p.write_text(json.dumps(doc))
    from core.deals import GpuPricesLoader
    from mcp_server import server
    monkeypatch.setattr(server, "gpu_loader", GpuPricesLoader(file=str(p)))
    return server, now


def test_p117_default_all_stale_fails_closed_with_planning_range(feed):
    server, _ = feed
    out = server.estimate_job_cost("H100", job_hours=8, mode="full")
    assert out["ok"] is True and out["results"] == [] and len(out["stale_prices"]) == 4
    assert out["actionable"] is False and out["recommended_rate"] is None
    assert "older than 168 h" in out["actionable_reason"]
    pr = out["planning_range"]
    assert pr["ordered"] is False and pr["count"] == 4
    assert pr["min_usd"] == pytest.approx(1.90 * 8) and pr["max_usd"] == pytest.approx(3.10 * 8)
    assert pr["oldest_price_age_hours"] >= pr["newest_price_age_hours"]
    assert all("price_age_hours" in r and "degraded" in r for r in pr["rows"])
    assert out["fresh_results"] == [] and len(out["stale_reference"]) == 4


def test_p117_max_age_override_ranks_stale_but_is_not_actionable_and_never_calls_them_fresh(feed):
    server, _ = feed
    out = server.estimate_job_cost("H100", job_hours=8, max_data_age_hours=400, mode="full")
    assert out["count"] >= 3  # ranking unchanged: the caller asked to rank stale rows
    assert out["actionable"] is False and out["recommended_rate"] is None and out["fresh_count"] == 0
    assert "Cheaper fresh rate" not in out["summary"]
    assert "Not a purchase quote" in out["actionable_reason"]
    pr = out["planning_range"]
    assert pr["ordered"] is False and pr["basis"] == "compute_subtotal_usd"
    assert pr["min_usd"] == min(r["compute_subtotal_usd"] for r in out["results"])
    assert all(r["availability_state"] == "unverified" for r in out["results"])


def test_p117_brief_keeps_decision_fields_and_compact_band(feed):
    server, _ = feed
    b = server.estimate_job_cost("H100", job_hours=8, mode="brief")
    assert b["mode"] == "brief" and b["actionable"] is False and b["recommended_rate"] is None
    assert "rows" not in b["planning_range"] and b["planning_range"]["count"] == 4


def test_p117_fresh_rows_are_actionable(tmp_path, monkeypatch):
    now = _clock()
    doc = {"feed_updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "hours_per_month": 730, "held_stale": [],
           "rates": [_row("FreshA", 2.0, 3, now, in_stock=True), _row("FreshB", 2.5, 5, now, in_stock=True)]}
    p = tmp_path / "gpu-prices.json"
    p.write_text(json.dumps(doc))
    from core.deals import GpuPricesLoader
    from mcp_server import server
    monkeypatch.setattr(server, "gpu_loader", GpuPricesLoader(file=str(p)))
    out = server.estimate_job_cost("H100", job_hours=8, mode="full")
    assert out["results"] and out["actionable"] is True
    assert out["recommended_rate"] == out["results"][0]["rate_id"]
    assert out["planning_range"] is None and out["fresh_count"] == len(out["results"])


def test_p118_two_clocks_have_distinct_names(feed):
    server, _ = feed
    out = server.estimate_job_cost("H100", job_hours=8, max_data_age_hours=400, mode="full")
    assert out["feed_age_hours"] is not None and out["feed_age_hours"] >= 200 - 0.2
    assert out["feed_age_hours"] != out["results"][0]["price_age_hours"]  # two different clocks
    assert out["feed_updated_at"]
    for r in out["results"]:
        assert r["price_age_hours"] == r["data_age_hours"]
        assert r["price_age_at_job_end_hours"] == pytest.approx(r["data_age_hours"] + 8, abs=0.11)
        assert r["over_48h_by_job_end"] is True
    assert all(s["price_age_hours"] == s["data_age_hours"] for s in out["stale_prices"])
    d = server.estimate_job_cost("H100", job_hours=8, mode="full")
    assert all(s["price_age_hours"] == s["data_age_hours"] for s in d["stale_prices"])


def test_trial_brief_summary_does_not_point_at_missing_stale_prices(feed):
    server, _ = feed
    for call in (lambda **k: server.compare_gpu_prices("H100 PCIe", **k),
                 lambda **k: server.estimate_job_cost("H100", job_hours=8, **k)):
        b = call(mode="brief")
        assert "stale_prices" not in b
        assert "stale_prices;" not in b["summary"] and "See stale_prices," not in b["summary"]
        assert "mode=full" in b["summary"] and b["stale_prices_in"] == "full" and b["excluded_stale"] > 0
        f = call(mode="full")
        assert f["stale_prices"] and "mode=full" not in f["summary"]


def test_trial_moves_carry_read_time_clock_and_window_age():
    from mcp_server import server
    for args in ({"period": "daily"}, {"period": "weekly"}):
        out = server.get_price_moves(**args)
        assert out["ok"] is True
        for k in ("served_at", "feed_age_seconds", "window_age_hours", "window_stale"):
            assert k in out, k
        if out["count"] == 0:
            assert "empty_reason" in out
