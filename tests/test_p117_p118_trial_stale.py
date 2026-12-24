"""P117 (Brain #2027), P118 (Brain #2028) and live MCP stale/brief/moves findings (Dec 24).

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


def _fresh_feed(tmp_path, monkeypatch, rows):
    now = _clock()
    doc = {"feed_updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "hours_per_month": 730, "held_stale": [],
           "rates": rows}
    p = tmp_path / "gpu-prices.json"
    p.write_text(json.dumps(doc))
    from core.deals import GpuPricesLoader
    from mcp_server import server
    monkeypatch.setattr(server, "gpu_loader", GpuPricesLoader(file=str(p)))
    return server, now


def test_p117_fresh_rank1_known_sold_out_is_not_recommended(tmp_path, monkeypatch):
    now = _clock()
    rows = [_row("FreshSold", 2.0, 3, now, in_stock=False), _row("FreshSoldB", 2.5, 5, now, in_stock=False)]
    for r in rows:
        r["availability"]["origin"] = "scout"
    server, _ = _fresh_feed(tmp_path, monkeypatch, rows)
    out = server.estimate_job_cost("H100", job_hours=8, mode="full")
    assert len(out["results"]) == 2 and out["fresh_count"] == 2
    top = out["results"][0]
    assert top["vendor"] == "FreshSold" and top["availability_state"] == "sold_out"
    assert out["actionable"] is False and out["recommended_rate"] is None
    assert "sold out" in out["actionable_reason"]


def test_p117_fresh_rank1_sold_out_with_fresh_in_stock_alternative_does_not_recommend_sold_out(tmp_path, monkeypatch):
    now = _clock()
    rows = [_row("FreshSold", 2.0, 3, now, in_stock=False), _row("FreshB", 2.5, 5, now, in_stock=True)]
    rows[0]["availability"]["origin"] = "scout"
    server, _ = _fresh_feed(tmp_path, monkeypatch, rows)
    out = server.estimate_job_cost("H100", job_hours=8, mode="full")
    sold = [r for r in out["results"] if r["vendor"] == "FreshSold"]
    assert sold and sold[0]["availability_state"] == "sold_out"
    assert out["recommended_rate"] != sold[0]["rate_id"]
    if out["actionable"] is True:
        rec = [r for r in out["results"] if r["rate_id"] == out["recommended_rate"]]
        assert rec and rec[0]["availability_state"] != "sold_out" and not rec[0]["degraded"]


def test_p118_over_48h_by_job_end_is_strict_greater_than_48():
    from core import stale_planning as sp
    assert sp.FRESH_H == 48
    assert sp._job_end(40.0, 7.9)["over_48h_by_job_end"] is False   # 47.9
    assert sp._job_end(40.0, 8.0)["over_48h_by_job_end"] is False   # exactly 48.0: not over
    assert sp._job_end(24.0, 24.0)["over_48h_by_job_end"] is False  # exactly 48.0
    assert sp._job_end(40.0, 8.1)["over_48h_by_job_end"] is True    # 48.1
    assert sp._job_end(47.9, 0.2)["over_48h_by_job_end"] is True    # 48.1
    assert sp._job_end(40.0, 20.0)["over_48h_by_job_end"] is True   # 60.0: over 48 (catches a 72 h threshold)
    assert sp._job_end(None, 8)["over_48h_by_job_end"] is None


def test_p118_over_48h_by_job_end_boundary_through_estimate(tmp_path, monkeypatch):
    # price exactly 40.0 h old under the pinned clock; job_hours moves the end across 48.0
    now = _clock()
    for jh, expect in ((7.9, False), (8.0, False), (8.1, True), (20.0, True)):
        server, _ = _fresh_feed(tmp_path, monkeypatch, [_row("FreshA", 2.0, 40, now, in_stock=True)])
        out = server.estimate_job_cost("H100", job_hours=jh, mode="full")
        assert out["results"], jh
        r = out["results"][0]
        assert r["data_age_hours"] == pytest.approx(40.0, abs=0.05), (jh, r["data_age_hours"])
        assert r["over_48h_by_job_end"] is expect, (jh, r["data_age_hours"])


def _moves_fixture(tmp_path, monkeypatch, day_offset):
    """History + changes with no ranked >= 2% move in the window. day_offset shifts the window end
    back from the real read date (served_at is the wall clock)."""
    import sys
    sys.path.insert(0, str(ROOT / "tests"))
    import test_f5_price_moves_digest as F
    end = datetime.now(timezone.utc).date() - timedelta(days=day_offset)
    d0 = (end - timedelta(days=29)).isoformat()
    days = [(end - timedelta(days=i)).isoformat() for i in range(29, -1, -1)]
    s = F._series([F._pt(d0, 2.00), F._pt(end.isoformat(), 2.00)], vendor="Acme", gpu="H100")
    hist = F._hist([s], dates=days)
    prev = F._snap((end - timedelta(days=1)).isoformat(), [F._rate("Acme", "H100", 2.00)])
    cur = F._snap(end.isoformat(), [F._rate("Acme", "H100", 2.00)])
    ch = F.build_changes([prev, cur])
    prices = tmp_path / "gpu-prices.json"
    history = tmp_path / "history.json"
    changes = tmp_path / "changes.json"
    prices.write_text(json.dumps({"rates": [], "held_stale": [], "hours_per_month": 730}))
    history.write_text(json.dumps(hist))
    changes.write_text(json.dumps(ch))
    monkeypatch.setenv("LANTERN_GPU_HISTORY_FILE", str(history))
    monkeypatch.setenv("LANTERN_GPU_CHANGES_FILE", str(changes))
    from core.deals import GpuChangesLoader, GpuHistoryLoader, GpuPricesLoader
    from mcp_server import server
    monkeypatch.setattr(server, "gpu_loader", GpuPricesLoader(file=str(prices)))
    monkeypatch.setattr(server, "history_loader", GpuHistoryLoader(file=str(history)))
    monkeypatch.setattr(server, "changes_loader", GpuChangesLoader(file=str(changes)))
    return server


def _assert_empty_reason(out):
    assert out["ok"] is True and out["count"] == 0, (out.get("count"), out.get("error"))
    assert "empty_reason" in out
    assert isinstance(out["empty_reason"], str) and out["empty_reason"].strip()
    assert "no ranked price move" in out["empty_reason"]


def test_trial_moves_stale_window_with_zero_moves_has_nonempty_empty_reason(tmp_path, monkeypatch):
    # The moves window follows the read date, not the feed date, so on a feed read the same day the
    # committed window is current (window_stale False) and is honestly not a stale window. Use the
    # controlled zero-move fixture whose window ends 10 days before the read, so this exercises the
    # stale-window zero-moves empty_reason regardless of how fresh the committed data is.
    server = _moves_fixture(tmp_path, monkeypatch, 10)
    seen = 0
    for args in ({"period": "daily"}, {"period": "weekly"}, {"period": "daily", "gpu": "H100"},
                 {"period": "weekly", "gpu": "H100"}):
        out = server.get_price_moves(**args)
        _assert_empty_reason(out)
        assert out["window_age_hours"] > 48, out["window_age_hours"]
        assert out["window_stale"] is True and "not a current-day result" in out["empty_reason"]
        seen += 1
    assert seen == 4


def test_trial_moves_fixture_zero_moves_has_nonempty_empty_reason_stale_and_current(tmp_path, monkeypatch):
    for off, stale in ((10, True), (0, False)):
        server = _moves_fixture(tmp_path, monkeypatch, off)
        for args in ({"period": "daily"}, {"period": "weekly"}):
            out = server.get_price_moves(**args)
            _assert_empty_reason(out)
            if out["window_age_hours"] is None:
                # window end is today 12:00Z and the read is before it: age is null with a reason
                assert out["window_stale"] is None and out.get("window_age_null_reason")
            else:
                assert out["window_stale"] is stale, (off, out["window_age_hours"])
            assert ("not a current-day result" in out["empty_reason"]) is (out["window_stale"] is True)
            b = server.get_price_moves(mode="brief", **args)
            if b.get("mode") == "brief" and b.get("count") == 0:
                _assert_empty_reason(b)
