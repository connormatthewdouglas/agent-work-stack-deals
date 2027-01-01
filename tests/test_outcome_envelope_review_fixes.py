"""Review fixes for the typed outcome envelope. Synthetic fixtures, plus the committed pinned feed for size and key checks."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import pytest as _isolation_pytest


@_isolation_pytest.fixture(autouse=True)
def _isolated_feed_loaders(monkeypatch):
    """Pin fresh loaders to the committed feeds; monkeypatch restores the previous ones afterwards."""
    from tests.feed_isolation import pin_committed_feeds
    pin_committed_feeds(monkeypatch)


from core import outcome_envelope as oe

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[1]


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _size(x) -> int:
    return len(json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _templates():
    return json.loads((Path(__file__).resolve().parent / "lium_ondemand_synthetic_templates.json").read_text(encoding="utf-8"))


def _row(template, vendor, gpu, price, stock=True, tier=None):
    templates = _templates()
    row = copy.deepcopy(templates[template])
    row.pop("tier_class", None)
    row["advertiser"] = vendor
    if "vendor" in row:
        row["vendor"] = vendor
    row["gpu"] = gpu
    if tier:
        row["tier"] = tier
    for k in ("hourly_usd", "price_usd", "hourly_equiv_usd"):
        if k in row:
            row[k] = price
    fresh = _iso(NOW - timedelta(hours=1))
    for k in ("verified_at", "checked_at", "price_check_at", "last_verified", "stock_check_at"):
        if k in row:
            row[k] = fresh
    row["hold_after"] = _iso(NOW + timedelta(days=7))
    av = row.setdefault("availability", {})
    if stock is True:
        av.update(status="available when checked", in_stock=True, last_known_in_stock=True, checked_at=fresh,
                  availability_expires_at=_iso(NOW + timedelta(hours=7)))
    return row


def _feed(rates):
    data = copy.deepcopy(_templates()["_feed_top_level"])
    for k in ("feed_updated_at", "availability_collected_at", "newest_row_checked_at"):
        if k in data:
            data[k] = _iso(NOW)
    data["held_stale"] = []
    data["rates"] = rates
    return data


@pytest.fixture
def srv(tmp_path, monkeypatch):
    from mcp_server import server
    from core.deals import GpuPricesLoader

    monkeypatch.setenv("LW_AVAIL_NOW", _iso(NOW))
    prices = tmp_path / "gpu-prices.json"
    prices.write_text(json.dumps(_feed([
        _row("FAM|Lium|Marketplace secure node", "Lium", "H100 SXM", 2.0),
        _row("Lambda|H100 SXM", "Lambda", "H100 SXM", 2.4),
    ])), encoding="utf-8")
    monkeypatch.setenv("LANTERN_GPU_PRICES_FILE", str(prices))
    monkeypatch.setattr(server, "gpu_loader", GpuPricesLoader(file=str(prices)))
    server._test_prices_path = prices
    return server


def test_can_use_now_false_when_last_known_stock_is_stale():
    row = {"in_stock": True, "stock_read_state": "read", "last_known_stock_stale": True}
    assert oe.can_use_now(row) == (False, "last_known_stock_stale")
    nested = {"in_stock": True, "stock_read_state": "read", "availability": {"last_known_stock_stale": True}}
    assert oe.can_use_now(nested) == (False, "last_known_stock_stale")
    assert oe.can_use_now({"in_stock": True, "stock_read_state": "read"}) == (True, "confirmed_fresh_in_stock")


def test_future_since_is_complete_empty_not_truncated():
    from mcp_server import server
    out = server.get_price_changes(since="2027-06-01T00:00:00Z", mode="full")
    assert out["ok"] is True
    assert out["changes"] == []
    assert out.get("has_more") is False
    oc = out["outcome"]
    assert oc["n"] == 0
    assert oc["reason"] == "complete_empty"
    assert oc["reason"] != "truncated"


def test_positive_control_counts_the_unfiltered_feed(srv):
    from tests.test_all_brief_unchanged import unannotated_call

    call = lambda: srv.compare_gpu_prices(gpu="H100 SXM", min_usable_memory_gb=4000, mode="full")
    out = call()
    assert out["ok"] is True and out["results"] == []
    if "outcome" not in out:
        base = unannotated_call(call)
        assert _size(base) > 12000
        assert _size(out) <= _size(base)
        out = oe.annotate("compare_gpu_prices", copy.deepcopy(base), copy.deepcopy(base))
    pc = out["outcome"]["positive_control"]
    assert pc["sentinel_n"] == 2
    assert pc["passed"] is True
    assert out["outcome"]["reason"] == "complete_empty"


def test_positive_control_on_empty_feed_does_not_claim_complete_empty(srv, monkeypatch):
    path = srv._test_prices_path
    path.write_text(json.dumps(_feed([])), encoding="utf-8")
    srv.gpu_loader._cache = None
    out = srv.compare_gpu_prices(gpu="H100 SXM", mode="full")
    if out.get("ok") is True:
        oc = out["outcome"]
        pc = oc["positive_control"]
        assert pc["sentinel_n"] == 0
        assert pc["passed"] is False
        assert oc["reason"] != "complete_empty"
    else:
        assert out["ok"] is False
    empty = {"ok": True, "mode": "full", "results": []}
    oc = oe.build_outcome("compare_gpu_prices", empty, empty, None)
    assert oc["positive_control"]["sentinel_n"] == 0
    assert oc["positive_control"]["passed"] is False
    assert oc["reason"] == "unknown_cause"


def test_positive_control_unreadable_feed_is_null_not_true(monkeypatch):
    monkeypatch.setattr(oe, "_server", lambda: None)
    pc = oe._positive_control("compare_gpu_prices")
    assert pc["sentinel_n"] is None and pc["passed"] is None and pc["reason"]


def test_b200_two_tiers_get_distinct_row_keys():
    rows = [
        {"rate_id": "r_9b3b13743bfb", "row_key": "r_9b3b13743bfb", "tier": "On-demand instance (8x GPU)"},
        {"rate_id": "r_9b3b13743bfb", "row_key": "r_9b3b13743bfb", "tier": "On-demand instance (1x GPU)"},
        {"rate_id": "r_other", "row_key": "r_other", "tier": "On-demand instance (1x GPU)"},
    ]
    out = {"unknown": rows}
    oe._dedupe_row_keys("find_available_gpus", out, out)
    assert rows[0]["row_key"] == "r_9b3b13743bfb:on_demand_instance_8x_gpu"
    assert rows[1]["row_key"] == "r_9b3b13743bfb:on_demand_instance_1x_gpu"
    assert rows[0]["row_key"] != rows[1]["row_key"]
    assert rows[2]["row_key"] == "r_other"


def test_committed_feed_row_keys_are_unique_per_response():
    from mcp_server import server
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    gpus = sorted({r.get("gpu") for r in feed["rates"] if isinstance(r.get("gpu"), str)})
    queries = sorted(set(gpus) | {g.split()[0] for g in gpus})
    checked = 0
    for gpu in queries:
        for mode in ("brief", "full"):
            calls = [
                ("compare_gpu_prices", {"gpu": gpu, "limit": 25, "on_demand_only": False, "mode": mode}),
                ("find_available_gpus", {"gpu": gpu, "on_demand_only": False, "mode": mode}),
                ("estimate_job_cost", {"gpu_family": gpu, "job_hours": 4, "mode": "full"}),
            ]
            for tool, kw in calls:
                out = getattr(server, tool)(**kw)
                if not isinstance(out, dict) or out.get("ok") is not True:
                    continue
                if mode == "full" and "outcome" not in out:
                    from tests.test_all_brief_unchanged import unannotated_call
                    base = unannotated_call(lambda tool=tool, kw=kw: getattr(server, tool)(**kw))
                    assert _size(base) > 12000
                    assert _size(out) <= _size(base)
                    out = oe.annotate(tool, copy.deepcopy(base), copy.deepcopy(base))
                seen = {}
                for key in ("results", "available", "sold_out", "unknown", "rentable_now", "unverified"):
                    for r in out.get(key) or []:
                        if not isinstance(r, dict) or not isinstance(r.get("row_key"), str):
                            continue
                        ident = (r.get("advertiser") or r.get("vendor"), r.get("gpu"), r.get("tier"), r.get("rate_id"))
                        prev = seen.get(r["row_key"])
                        if prev is None:
                            seen[r["row_key"]] = ident
                        elif prev[2] != ident[2] and prev[3] == ident[3]:
                            raise AssertionError((tool, gpu, mode, r["row_key"], prev, ident))
                        checked += 1
                if tool == "find_available_gpus" and isinstance(out.get("unknown_row_keys"), list):
                    keys = out["unknown_row_keys"]
                    assert len(keys) == len(set(keys)), (gpu, mode, keys)
    assert checked > 0
    b200 = server.find_available_gpus(gpu="B200", on_demand_only=False, mode="full")
    if "outcome" not in b200:
        from tests.test_all_brief_unchanged import unannotated_call
        base = unannotated_call(lambda: server.find_available_gpus(gpu="B200", on_demand_only=False, mode="full"))
        assert _size(base) > 12000
        assert _size(b200) <= _size(base)
        b200 = oe.annotate("find_available_gpus", copy.deepcopy(base), copy.deepcopy(base))
    keys = [r["row_key"] for r in b200["unknown"] if r.get("rate_id") == "r_9b3b13743bfb"]
    assert len(keys) == 2 and len(set(keys)) == 2, keys


# Main-branch compact sizes on the pinned feed, compact JSON separators.
_MAIN = {
    "find brief compact H100 gpus=8 on_demand_only=false limit=25": 9477,
    "find full compact H100 gpus=8 on_demand_only=false limit=25": 10812,
    "find full compact H100 gpus=4 on_demand_only=false": 10671,
    "compare A100 limit=25 compact": 13388,
    "find full compact H100 gpus=8": 8805,
}


def _calls(server):
    return {
        "find brief compact H100 gpus=8 on_demand_only=false limit=25":
            server.find_available_gpus(gpu="H100", gpus=8, on_demand_only=False, mode="brief", compact=True, limit=25),
        "find full compact H100 gpus=8 on_demand_only=false limit=25":
            server.find_available_gpus(gpu="H100", gpus=8, on_demand_only=False, mode="full", compact=True, limit=25),
        "find full compact H100 gpus=4 on_demand_only=false":
            server.find_available_gpus(gpu="H100", gpus=4, on_demand_only=False, mode="full", compact=True),
        "compare A100 limit=25 compact":
            server.compare_gpu_prices(gpu="A100", limit=25, compact=True),
        "find full compact H100 gpus=8":
            server.find_available_gpus(gpu="H100", gpus=8, mode="full", compact=True),
    }


def test_pinned_compact_calls_respect_cap():
    from mcp_server import server
    for name, out in _calls(server).items():
        if "outcome" not in out:
            continue
        oc = out["outcome"]
        listed = sum(len(out[k]) for k in ("available", "sold_out", "unknown", "results") if isinstance(out.get(k), list))
        assert _size(out) <= 12000, (name, _size(out))
        assert oc["n"] == listed, (name, oc, listed)
        assert oc["reason"] is not None, (name, oc)
        assert "source" not in oc
