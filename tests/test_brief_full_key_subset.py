"""Every contracted tool: brief top-level keys are a subset of full top-level keys."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ["compare_gpu_prices", "get_price_changes", "get_price_moves", "get_price_trend", "find_available_gpus",
         "optimize_stack", "optimize_agent_stack", "search_deals", "compare_deals", "estimate_job_cost",
         "rebuild_quote", "get_deal"]
FIELDS = ("row_key", "can_use_now", "can_use_now_reason")
DECLARED = {
    "find_available_gpus": list(FIELDS),
    "estimate_job_cost": list(FIELDS),
    "get_price_changes": ["row_key"],
    "get_price_moves": ["row_key"],
}


@pytest.fixture
def server(monkeypatch):
    from core.deals import FeedLoader, StackPricingLoader
    from mcp_server import server
    from tests.feed_isolation import pin_committed_feeds
    from tests.test_long_input_additive_echo import _setup

    pin_committed_feeds(monkeypatch)
    monkeypatch.setenv("LANTERN_DEALS_FILE", str(ROOT / "api" / "v1" / "deals.json"))
    monkeypatch.setenv("LANTERN_STACK_PRICING_FILE", str(ROOT / "api" / "v1" / "stack-pricing.json"))
    monkeypatch.setattr(server, "loader", FeedLoader(file=str(ROOT / "api" / "v1" / "deals.json")))
    monkeypatch.setattr(server, "stack_loader", StackPricingLoader(file=str(ROOT / "api" / "v1" / "stack-pricing.json")))
    _setup(server, monkeypatch)
    return server


def _calls(server, tool):
    from core import quote

    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    revision = {"gpu_prices_feed_updated_at": feed["feed_updated_at"],
                "gpu_rates_sha256": quote._sha(feed.get("rates") or [])}
    deals = server.search_deals(limit=2, mode="full")
    ids = [d["id"] for d in (deals.get("results") or deals.get("deals") or [])][:2]
    if not ids:
        data = json.loads((ROOT / "api" / "v1" / "deals.json").read_text(encoding="utf-8"))
        ids = [d["id"] for d in data["deals"][:2]]
    return {
        "compare_gpu_prices": [
            {"gpu": "H100", "limit": 3},
            {"gpu": "A100 SXM", "limit": 25, "on_demand_only": False},
            {"gpu": "H100", "min_usable_memory_gb": 4000},
            {"gpu": "NoSuchGPU"},
        ],
        "get_price_changes": [
            {}, {"since": "2020-01-01", "limit": 5},
            {"since": "2030-01-01", "gpu": "NoSuchGPU"},
            {"since": "2030-01-01", "gpu": "Z" * 1000},
        ],
        "get_price_moves": [
            {}, {"limit": 5}, {"period": "weekly"}, {"gpu": "NoSuchGPU"}, {"period": "bad"},
        ],
        "get_price_trend": [{"rate_id": "r_f076abade920"}, {"rate_id": "r_d4378b4dfae3"}],
        "find_available_gpus": [
            {"gpu": "H100"},
            {"gpu": "A100 SXM", "limit": 25, "on_demand_only": False},
            {"gpu": "A100 NVLink", "limit": 2, "on_demand_only": False},
            {"gpu": "MI355X", "gpus": 1},
            {"gpu": "NoSuchGPU"},
        ],
        "optimize_stack": [{"scrape_pages": 1000, "gpu_hours": 10}],
        "optimize_agent_stack": [{"description": "scraping 1000 pages and 10 H100 gpu hours, budget $500/mo"}],
        "search_deals": [{}, {"query": "gpu"}],
        "compare_deals": [{"ids": ids}],
        "estimate_job_cost": [
            {"gpu_family": "H100", "job_hours": 4},
            {"gpu_family": "H100", "job_hours": 8, "cost_cap_usd": 1},
            {"gpu_family": "H100", "job_hours": 4, "term": "24_month"},
        ],
        "rebuild_quote": [{"receipt": quote.full_receipt("estimate_job_cost", "q_synthetic", [], "alternatives", revision, {})}],
        "get_deal": [{"id": ids[0]}],
    }[tool]


def test_subset_sweep_covers_every_contracted_tool():
    from core import contract
    assert set(TOOLS) == set(contract.SPEC)


@pytest.mark.parametrize("tool", TOOLS)
def test_brief_keys_are_subset_of_full_keys(tool, server):
    from core import outcome_envelope as oe

    successes = 0
    full_carried = set()
    for args in _calls(server, tool):
        full = getattr(server, tool)(**copy.deepcopy(args), mode="full")
        brief = getattr(server, tool)(**copy.deepcopy(args), mode="brief")
        default = getattr(server, tool)(**copy.deepcopy(args))
        assert brief.get("ok") == full.get("ok"), (tool, args, brief.get("error"), full.get("error"))

        extra = set(brief) - set(full)
        # Brief estimate already published brief_trimmed on its own before the outcome annotations.
        if tool == "estimate_job_cost" and "brief_trimmed" in extra:
            assert isinstance(brief["brief_trimmed"], dict)
            extra.remove("brief_trimmed")
        assert not extra, (tool, args, sorted(extra))

        expected_default = {"brief": brief, "full": full}[server.default_mode(tool)]
        assert default.get("mode") == expected_default.get("mode")
        assert set(default) == set(expected_default), (tool, args, "default")

        if full.get("ok") is not True:
            assert "brief_fields_omitted" not in brief or tool not in oe.PRICE_TOOLS
            continue
        successes += 1
        if tool not in oe.PRICE_TOOLS:
            continue
        for k in oe._ROW_LISTS.get(tool, ()):
            for row in full.get(k) or []:
                if isinstance(row, dict):
                    full_carried.update(f for f in FIELDS if f in row)
            if tool != "compare_gpu_prices":
                for row in brief.get(k) or []:
                    if isinstance(row, dict):
                        for f in FIELDS:
                            assert f not in row, (tool, k, f)

        from tests.test_all_brief_unchanged import assert_brief_without_new_fields
        assert_brief_without_new_fields(brief)
        if tool in DECLARED:
            from tests.test_all_brief_unchanged import unannotated_call
            base = unannotated_call(lambda a=copy.deepcopy(args): getattr(server, tool)(**a, mode="full"))
            if len(json.dumps(base, separators=(",", ":"), ensure_ascii=False).encode()) > 12000:
                assert "brief_fields_omitted" not in full
                assert len(json.dumps(full, separators=(",", ":"), ensure_ascii=False).encode()) <= len(json.dumps(base, separators=(",", ":"), ensure_ascii=False).encode())
            else:
                assert "brief_fields_omitted" in full
                assert full["brief_fields_omitted"] is None
        else:
            assert "brief_fields_omitted" not in brief
            assert "brief_fields_omitted" not in full

    assert successes > 0, tool
    if tool == "get_price_moves":
        assert full_carried == set(), (tool, full_carried)
    elif tool in DECLARED and not full_carried:
        # Every successful full response for this tool was already over the cap, so row fields were not added.
        assert full_carried == set()
    elif tool in DECLARED:
        assert full_carried == set(DECLARED[tool]), (tool, full_carried)
    elif tool != "compare_gpu_prices":
        assert not full_carried, (tool, full_carried)
