"""Full responses shrink additive fields, without dropping keys, to stay within 12,000 bytes; brief responses are unchanged."""
from __future__ import annotations

import copy
import json

import pytest

from tests.test_long_input_additive_echo import _call, _cases, _setup


def _b(x):
    return json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


# Existing text recorded on main.
MAIN_TEXT = {
    "rebuild_success/10800/full/default": {
        "quote_id": "Z" * 10800,
    },
}


from mcp_server import server as _server_module
_REAL_RETRIEVAL = _server_module.retrieval_status


@pytest.fixture
def server(monkeypatch):
    from mcp_server import server
    from tests.feed_isolation import pin_committed_feeds

    from core.deals import FeedLoader, StackPricingLoader
    from pathlib import Path

    pin_committed_feeds(monkeypatch)
    root = Path(__file__).resolve().parents[1]
    # Reset every loader reported by retrieval, including deals and stack pricing, so earlier tests cannot change sizes.
    deals_loader = FeedLoader(file=str(root / "api" / "v1" / "deals.json"))
    monkeypatch.setenv("LANTERN_DEALS_FILE", str(root / "api" / "v1" / "deals.json"))
    monkeypatch.setattr(server, "loader", deals_loader)
    monkeypatch.setenv("LANTERN_STACK_PRICING_FILE", str(root / "api" / "v1" / "stack-pricing.json"))
    monkeypatch.setattr(server, "stack_loader", StackPricingLoader(file=str(root / "api" / "v1" / "stack-pricing.json")))
    server_feed = _setup(server, monkeypatch)
    monkeypatch.setattr(server, "_guard_test_feed", server_feed, raising=False)
    return server


@pytest.mark.parametrize("key", list(MAIN_TEXT))
def test_guarded_long_response_keeps_keys_and_existing_text(key, server):
    feed = server._guard_test_feed
    _, tool, args = next(c for c in _cases() if c[0] == key)
    out = _call(server, feed, tool, args)
    assert out["ok"] is True
    assert len(_b(out)) <= 12000

    if tool == "get_price_changes":
        assert "Z" * 11214 in out["summary"]
        normal = server.get_price_changes(since="2030-01-01", gpu="NoSuchGPU", mode="brief")
    else:
        assert out["quote_id"] == "Z" * 10800
        from core import quote
        revision = {"gpu_prices_feed_updated_at": feed["feed_updated_at"],
                    "gpu_rates_sha256": quote._sha(feed.get("rates") or [])}
        receipt = quote.full_receipt("estimate_job_cost", "q_synthetic", [], "alternatives", revision, {})
        normal = server.rebuild_quote(receipt=receipt, mode="full")

    assert len(_b(out)) <= 12000
    assert set(out) == set(normal)
    for field, expected in MAIN_TEXT[key].items():
        assert out[field].encode("utf-8") == expected.encode("utf-8")
    assert "source" in normal["outcome"]
    assert out["outcome"] == {"ok": True, "n": 0, "reason": "complete_empty"}


def test_over_budget_estimate_keeps_keys_and_uses_slim_tier(server, monkeypatch):
    from tests.test_all_brief_unchanged import assert_brief_without_new_fields

    monkeypatch.setattr(server, "retrieval_status", _REAL_RETRIEVAL)
    over = server.estimate_job_cost(gpu_family="H100", gpus_per_job=1, job_hours=8, cost_cap_usd=1, mode="brief")
    plain = server.estimate_job_cost(gpu_family="H100", gpus_per_job=1, job_hours=8, cost_cap_usd=10**6, mode="brief")
    assert_brief_without_new_fields(over)
    assert_brief_without_new_fields(plain)
    assert over["budget_verdict"] == "over"
    assert len(_b(over)) <= 12000
    expected = set(plain) - ({"budget_verdict_null_reason"} if plain.get("budget_verdict") is None else set())
    assert set(over) == expected
    full = server.estimate_job_cost(gpu_family="H100", gpus_per_job=1, job_hours=8, cost_cap_usd=1, mode="full")
    assert set(over) <= set(full) | {"brief_trimmed"}
    from tests.test_all_brief_unchanged import baseline_already_over, unannotated_call
    base = unannotated_call(lambda: server.estimate_job_cost(gpu_family="H100", gpus_per_job=1, job_hours=8, cost_cap_usd=1, mode="full"))
    if len(_b(base)) > 12000:
        assert len(_b(full)) <= len(_b(base))
    else:
        assert "source" in full["outcome"]


def _synthetic_call(server, monkeypatch, mode, base_size):
    from core import contract

    synthetic = {"ok": True, "summary": "", "changes": [], "total": 0}
    final = contract.finalize("get_price_changes", copy.deepcopy(synthetic), mode)
    base = {k: v for k, v in final.items() if k != "outcome"}
    base["retrieval"] = {"status": "ok", "feeds": []}
    # base_size is the original response, without either additive field.
    original = {k: v for k, v in base.items() if k != "brief_fields_omitted"}
    synthetic["summary"] = "x" * (base_size - len(_b(original)))

    monkeypatch.setattr(server.core, "price_changes", lambda *a, **kw: copy.deepcopy(synthetic))
    monkeypatch.setattr(server, "_with_reader_clock_age", lambda out, feed=None: out)
    out = server.get_price_changes(since="2030-01-01", mode=mode)
    expected = copy.deepcopy(base)
    expected["summary"] = synthetic["summary"]
    return out, expected, (None if mode == "brief" else final["outcome"])


OMITTED = ["row_key", "can_use_now", "can_use_now_reason"]
FULL_DECLARATION = {
    "row_fields": ["row_key"],
    "rows": "changes",
    "see": "mode=full (same arguments); a brief row's rate_id is its row_key",
}


@pytest.mark.parametrize("mode", ["brief", "full"])
@pytest.mark.parametrize("tier", ["full", "slim", "minimal", "ok_only", "already_over"])
def test_synthetic_response_selects_tier_and_keeps_keys(mode, tier, server, monkeypatch):
    slim = {"ok": True, "n": 0, "reason": "complete_empty"}
    minimal = {"ok": True, "reason": "complete_empty"}
    only_ok = {"ok": True}

    def cost(outcome):
        # Bytes this tier adds to the original response.
        value = len(_b({"outcome": outcome})) - 1
        if mode == "brief":
            value += len(_b({"brief_fields_omitted": {"row_fields": ["row_key"]}})) - 1
        else:
            value += len(_b({"brief_fields_omitted": None})) - 1
        return value

    slim_cost = cost(slim)
    minimal_cost = cost(minimal)
    only_ok_cost = cost(only_ok)

    if tier == "full":
        base_size = 11000
    elif tier == "slim":
        base_size = 12000 - slim_cost
    elif tier == "minimal":
        base_size = 12000 - slim_cost + 1
    elif tier == "ok_only":
        base_size = 12000 - minimal_cost + 1
    else:
        base_size = 12001

    out, expected, full = _synthetic_call(server, monkeypatch, mode, base_size)
    original = {k: v for k, v in expected.items() if k != "brief_fields_omitted"}
    assert len(_b(original)) == base_size
    if mode == "brief":
        from tests.test_all_brief_unchanged import assert_brief_without_new_fields
        assert_brief_without_new_fields(out)
        assert out == original
        if tier != "already_over":
            assert len(_b(out)) <= 12000
        else:
            assert len(_b(out)) == 12001
        return
    if tier == "already_over":
        assert "outcome" not in out
        assert out == original
        assert len(_b(out)) == len(_b(original))
        return
    assert "outcome" in out
    assert set(out) == set(expected) | {"outcome"}
    assert [k for k in out if k != "outcome"] == list(expected)

    if mode == "brief":
        declaration = FULL_DECLARATION if tier in ("full", "already_over") else {"row_fields": ["row_key"]}
        assert out["brief_fields_omitted"] == declaration
        expected["brief_fields_omitted"] = declaration
    else:
        assert "brief_fields_omitted" in out and out["brief_fields_omitted"] is None
    assert {k: v for k, v in out.items() if k != "outcome"} == expected

    if tier in ("full", "already_over"):
        assert set(out["outcome"]) == {"ok", "source", "n", "reason", "positive_control"}
        assert out["outcome"]["source"]["tool"] == "get_price_changes"
    elif tier == "slim":
        assert out["outcome"] == slim
    elif tier == "minimal":
        assert out["outcome"] == minimal
        assert base_size + minimal_cost <= 12000
    else:
        assert out["outcome"] == only_ok
        assert base_size + only_ok_cost <= 12000
    if tier != "already_over":
        assert len(_b(out)) <= 12000


def test_ok_only_tier_keeps_reason_in_smaller_full_response(server, monkeypatch):
    from core import outcome_envelope as oe

    base = {"ok": True, "mode": "brief", "summary": "", "results": [],
            "brief_fields_omitted": {"row_fields": OMITTED}}
    candidate = {**base, "outcome": {"ok": True, "source": {"tool": "compare_gpu_prices"},
                                    "n": 0, "reason": "complete_empty"}}
    last = {**base, "outcome": {"ok": True}}
    padding = "x" * (12000 - len(_b(last)))
    base["summary"] = padding
    last["summary"] = padding
    candidate["summary"] = padding
    original = {k: v for k, v in base.items() if k != "brief_fields_omitted"}
    assert original["summary"] == padding
    assert len(_b(original)) <= 12000

    out = oe.guard_added_fields(candidate, original)
    assert list(out) == list(candidate)
    assert out["outcome"] == {"ok": True}
    assert len(_b(out)) == 12000

    full = server.get_price_changes(since="2030-01-01", gpu="NoSuchGPU", mode="full")
    assert full["outcome"]["ok"] is True
    assert full["outcome"]["reason"] == "complete_empty"


ROW_TOOLS = [
    ("compare_gpu_prices", {"gpu": "A100 SXM", "limit": 25, "on_demand_only": False}, ("results",)),
    ("find_available_gpus", {"gpu": "A100 SXM", "limit": 25, "on_demand_only": False},
     ("available", "sold_out", "unknown")),
    ("estimate_job_cost", {"gpu_family": "A100 SXM", "job_hours": 4, "top_n": 25}, ("results",)),
    ("get_price_changes", {"since": "2020-01-01", "limit": 5}, ("changes",)),
    ("get_price_moves", {"limit": 5}, ("results",)),
]


@pytest.mark.parametrize("tool,args,lists", ROW_TOOLS, ids=[t[0] for t in ROW_TOOLS])
def test_brief_declares_omission_and_full_keeps_row_fields(tool, args, lists, server):
    brief = getattr(server, tool)(**args, mode="brief")
    full = getattr(server, tool)(**args, mode="full")
    small = getattr(server, tool)(**{**args, **({"top_n": 1} if tool == "estimate_job_cost" else {"limit": 1})},
                                  mode="brief")
    from core.outcome_envelope import CAN_USE_NOW_REASONS

    assert brief["ok"] is True and full["ok"] is True and small["ok"] is True

    brief_rows = [r for k in lists for r in brief.get(k, [])]
    full_rows = [r for k in lists for r in full.get(k, [])]
    assert brief_rows and full_rows
    if tool == "compare_gpu_prices":
        from tests.test_brief_compare_unchanged import CASES, _nested_fields
        for out in (brief, small):
            assert "outcome" not in out and "brief_fields_omitted" not in out
            assert not _nested_fields(out)
            assert list(out) in [c["keys"] for c in CASES]
    else:
        from tests.test_all_brief_unchanged import assert_brief_without_new_fields
        for out in (brief, small):
            assert_brief_without_new_fields(out)
    for out in (brief, small):
        for k in lists:
            for r in out.get(k, []):
                for field in OMITTED:
                    assert field not in r, (tool, k, field)

    from tests.test_all_brief_unchanged import unannotated_call
    base = unannotated_call(lambda: getattr(server, tool)(**args, mode="full"))
    if len(_b(base)) > 12000:
        assert len(_b(full)) <= len(_b(base))
        assert "outcome" not in full
        for r in full_rows:
            for field in OMITTED:
                assert field not in r
    else:
        if tool == "compare_gpu_prices":
            assert "brief_fields_omitted" not in full
        else:
            assert "brief_fields_omitted" in full and full["brief_fields_omitted"] is None
        if tool == "get_price_moves":
            for r in full_rows:
                assert "row_key" not in r
        else:
            for r in full_rows:
                assert isinstance(r["row_key"], str) and r["row_key"]
        if tool in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost"):
            for r in full_rows:
                assert "can_use_now" in r
                assert r["can_use_now"] is True or r["can_use_now"] is False or r["can_use_now"] is None
                assert r["can_use_now_reason"] in CAN_USE_NOW_REASONS
        assert "source" in full["outcome"] and "reason" in full["outcome"]


@pytest.mark.parametrize("gpu,limit", [("H100", 2), ("A100 SXM", 2), ("L4", 10)])
def test_near_limit_brief_compare_stays_within_cap_with_stable_keys(gpu, limit, server, monkeypatch):
    monkeypatch.setattr(server, "retrieval_status", _REAL_RETRIEVAL)
    args = dict(gpu=gpu, mode="brief", on_demand_only=False)
    from tests.test_all_brief_unchanged import freeze_clock, unannotated_call
    freeze_clock(server, monkeypatch)
    out = server.compare_gpu_prices(**args, limit=limit)
    normal = server.compare_gpu_prices(**args, limit=3)
    full = server.compare_gpu_prices(gpu=gpu, mode="full", limit=1, on_demand_only=False)

    assert out["ok"] is True and out["results"]
    base = unannotated_call(lambda: server.compare_gpu_prices(**args, limit=limit))
    if len(_b(base)) <= 12000:
        assert len(_b(out)) <= 12000
    else:
        assert len(_b(out)) <= len(_b(base))
    assert set(out) == set(normal)
    from tests.test_brief_compare_unchanged import CASES, _nested_fields
    for response in (out, normal):
        assert "outcome" not in response and "brief_fields_omitted" not in response
        assert not _nested_fields(response)
        assert list(response) in [c["keys"] for c in CASES]
    for r in out["results"]:
        for field in OMITTED:
            assert field not in r
    base_full = unannotated_call(lambda: server.compare_gpu_prices(gpu=gpu, mode="full", limit=1, on_demand_only=False))
    if len(_b(base_full)) > 12000:
        assert len(_b(full)) <= len(_b(base_full))
        assert "outcome" not in full
    else:
        assert "reason" in full["outcome"]
        for r in full["results"]:
            assert all(field in r for field in OMITTED)


def test_slim_truncated_outcome_keeps_omitted_count():
    from core import outcome_envelope as oe

    base = {"ok": True, "summary": "", "results": [{"x": 1}], "total": 3}
    candidate = {**base,
                 "brief_fields_omitted": {"row_fields": ["row_key", "can_use_now", "can_use_now_reason"],
                                          "rows": "results", "see": "mode=full"},
                 "unknown_row_keys": ["r_1"],
                 "outcome": {"ok": True, "source": {"tool": "compare_gpu_prices", "feed": "f", "query": {}},
                             "n": 1, "reason": "truncated"}}
    candidate = copy.deepcopy(candidate)
    candidate["summary"] = "x" * (12020 - len(_b(candidate)))
    base = copy.deepcopy(base)
    base["summary"] = candidate["summary"]

    out = oe.guard_added_fields(candidate, base)
    assert list(out) == list(candidate)
    assert len(_b(out)) <= 12000
    assert out["outcome"] == {"ok": True, "n": 1, "reason": "truncated", "n_omitted": 2}
    assert out["brief_fields_omitted"] == {"row_fields": ["row_key", "can_use_now", "can_use_now_reason"]}
    assert out["unknown_row_keys"] == ["r_1"]


def test_shared_guard_exact_boundary_and_compact_behavior():
    from core import outcome_envelope as oe

    candidate = {"ok": True, "summary": "", "outcome": {"ok": True, "source": {"tool": "compare_gpu_prices"},
                                                          "n": 1, "reason": None}}
    candidate["summary"] = "x" * (12000 - len(_b(candidate)))
    exact_base = {k: v for k, v in candidate.items() if k != "outcome"}
    assert len(_b(candidate)) == 12000
    assert oe.guard_added_fields(candidate, exact_base) is candidate
    assert oe.guard_added_fields(candidate, exact_base, compact=True) is candidate

    over = copy.deepcopy(candidate)
    over["summary"] += "é"  # two UTF-8 bytes
    over_base = {k: v for k, v in over.items() if k != "outcome"}
    shrunk = oe.guard_added_fields(over, over_base)
    assert list(shrunk) == list(over)
    assert shrunk["outcome"] == {"ok": True, "n": 1, "reason": None}
    assert len(_b(shrunk)) <= 12000
    assert oe.guard_added_fields(over, over_base, compact=True) is over_base
