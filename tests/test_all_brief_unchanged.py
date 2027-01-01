"""Successful non-compact brief responses of every tool remain byte-identical to the previous release."""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "all_brief_before_outcome.json"
NEW_FIELDS = ("outcome", "brief_fields_omitted", "row_key", "can_use_now", "can_use_now_reason",
              "unknown_class", "unknown_row_keys", "positive_control")



def freeze_clock(server=None, monkeypatch=None):
    """Freeze clocks that can change between two calls, including next_refresh_utc.

    Patches are restored by monkeypatch after the test, so later tests see the real clocks.
    """
    from core import deals, quote, reader_clock_age

    fixed = dt.datetime(2027, 1, 1, 18, 0, 0, tzinfo=dt.timezone.utc)
    original_clock = reader_clock_age.request_clock

    def frozen_clock(now=None):
        if now is None:
            return fixed
        return original_clock(now)

    if monkeypatch is None:
        raise AssertionError("freeze_clock needs monkeypatch so the clock is restored")
    monkeypatch.setattr(deals, "next_refresh_utc", lambda now=None: "2027-01-02T10:23:00Z")
    monkeypatch.setattr(reader_clock_age, "request_clock", frozen_clock)

    class FrozenDatetime:
        def __getattr__(self, name):
            return getattr(dt.datetime, name)

    # quote.datetime may already be a frozen subclass from configure(); leave its type alone.


def baseline_size(value):
    return len(serialize(value))


def baseline_already_over(fn):
    """True when the unannotated response on the current feed is already over 12,000 bytes."""
    return baseline_size(unannotated_call(fn)) > 12000


def unannotated_call(fn):
    """Run fn with outcome annotations disabled, on the current feed."""
    from core import outcome_envelope as oe

    original = oe.annotate
    oe.annotate = lambda tool, out, full=None, sentinel_n=None: out
    try:
        return fn()
    finally:
        oe.annotate = original


def serialize(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def added_fields(value):
    found = set()
    if isinstance(value, dict):
        found.update(k for k in value if k in NEW_FIELDS)
        for v in value.values():
            found.update(added_fields(v))
    elif isinstance(value, list):
        for v in value:
            found.update(added_fields(v))
    return found


def assert_brief_without_new_fields(out):
    assert out["ok"] is True and out["mode"] == "brief", out
    assert not added_fields(out), sorted(added_fields(out))


def cases():
    from core import quote

    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    out = []

    def add(name, tool, args, state="fixed"):
        out.append({"id": name, "tool": tool, "args": dict(args, mode="brief"), "state": state})

    for gpu in ("A100 NVLink", "H100 NVLink"):
        add(f"reported find/{gpu}", "find_available_gpus", {"gpu": gpu, "gpus": 1, "limit": 10}, "three")
    for n in (11020, 11050):
        add(f"reported changes/{n}", "get_price_changes", {"since": "2030-01-01", "gpu_length": n}, "three")

    for gpu in ("A100 NVLink", "H100 NVLink", "H100", "A100 SXM", "L4"):
        for gpus in (1, 4):
            for limit in (1, 10, 25):
                add(f"find/{gpu}/{gpus}/{limit}", "find_available_gpus",
                    {"gpu": gpu, "gpus": gpus, "limit": limit, "on_demand_only": False}, "three")

    revision = {"gpu_prices_feed_updated_at": feed["feed_updated_at"],
                "gpu_rates_sha256": quote._sha(feed.get("rates") or [])}
    receipt = quote.full_receipt("estimate_job_cost", "q_synthetic", [], "alternatives", revision, {})
    data = json.loads((ROOT / "api" / "v1" / "deals.json").read_text(encoding="utf-8"))
    ids = [d["id"] for d in data["deals"][:2]]
    others = {
        "compare_gpu_prices": [{"gpu": "H100", "limit": 2, "on_demand_only": False},
                               {"gpu": "A100 SXM", "limit": 2, "on_demand_only": False},
                               {"gpu": "L4", "limit": 10, "on_demand_only": False}],
        "find_available_gpus": [{"gpu": "MI355X", "gpus": 1},
                                {"gpu": "A100", "include_unknown": False}],
        "get_price_changes": [{}, {"since": "2030-01-01", "gpu": "NoSuchGPU"},
                              {"since": "2030-01-01", "gpu_length": 1000}],
        "get_price_moves": [{}, {"period": "weekly"}, {"gpu": "NoSuchGPU"}],
        "get_price_trend": [{"rate_id": "r_f076abade920"}, {"rate_id": "r_d4378b4dfae3"}],
        "estimate_job_cost": [{"gpu_family": "H100", "job_hours": 4},
                              {"gpu_family": "H100", "gpus_per_job": 1, "job_hours": 8, "cost_cap_usd": 1},
                              {"gpu_family": "H100", "job_hours": 4, "term": "24_month"}],
        "rebuild_quote": [{"receipt": receipt}],
        "optimize_stack": [{"scrape_pages": 1000, "gpu_hours": 10}],
        "optimize_agent_stack": [{"description": "scraping 1000 pages and 10 H100 gpu hours, budget $500/mo"}],
        "search_deals": [{}, {"query": "gpu"}],
        "compare_deals": [{"ids": ids}],
        "get_deal": [{"id": ids[0]}],
    }
    for tool, calls in others.items():
        for i, args in enumerate(calls):
            add(f"{tool}/{i}", tool, args)
    return out


def configure(server, monkeypatch):
    from core.deals import FeedLoader, GpuChangesLoader, GpuHistoryLoader, GpuPricesLoader, StackPricingLoader
    from core import reader_clock_age

    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    monkeypatch.setenv("LW_AVAIL_NOW", feed["feed_updated_at"])
    monkeypatch.setenv("LW_BUILD_HORIZON_MIN", "25")
    fixed = dt.datetime(2026, 12, 31, 22, 0, 0, tzinfo=dt.timezone.utc)
    monkeypatch.setattr(reader_clock_age, "request_clock", lambda now=None: fixed if now is None else now)
    from core import quote

    class FrozenDatetime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            value = fixed.astimezone(tz) if tz is not None else fixed.replace(tzinfo=None)
            return dt.datetime(
                value.year, value.month, value.day, value.hour, value.minute, value.second,
                value.microsecond, tzinfo=value.tzinfo,
            )

    monkeypatch.setattr(quote, "datetime", FrozenDatetime)
    specs = (
        ("loader", FeedLoader, "deals.json"),
        ("gpu_loader", GpuPricesLoader, "gpu-prices.json"),
        ("history_loader", GpuHistoryLoader, "gpu-prices/history.json"),
        ("changes_loader", GpuChangesLoader, "gpu-price-changes.json"),
        ("stack_loader", StackPricingLoader, "stack-pricing.json"),
    )

    def reset(state):
        for attr, cls, name in specs:
            ld = cls(file=str(ROOT / "api" / "v1" / name))
            ld.clock = lambda: fixed.timestamp()
            monkeypatch.setattr(server, attr, ld)
        if state == "three":
            for attr in ("gpu_loader", "history_loader", "changes_loader"):
                getattr(server, attr).load()

    return reset


def call(server, reset, case, monkeypatch):
    reset(case["state"])
    args = copy.deepcopy(case["args"])
    if "gpu_length" in args:
        args["gpu"] = "Z" * args.pop("gpu_length")
    real = server.retrieval_status
    try:
        if case["state"] == "fixed":
            server.retrieval_status = lambda: {"status": "ok", "feeds": []}
        return getattr(server, case["tool"])(**args)
    finally:
        server.retrieval_status = real


CASES = cases()

RECORDED = json.loads(FIXTURE.read_text(encoding="utf-8")) if FIXTURE.exists() else {}


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_brief_response_is_byte_identical_to_previous_release(case, monkeypatch):
    from mcp_server import server

    reset = configure(server, monkeypatch)
    freeze_clock(server, monkeypatch)
    out = call(server, reset, case, monkeypatch)
    base = unannotated_call(lambda: call(server, reset, case, monkeypatch))
    assert_brief_without_new_fields(out)
    raw = serialize(out)
    expected = serialize(base)
    assert raw == expected
    assert hashlib.sha256(raw).hexdigest() == hashlib.sha256(expected).hexdigest()
    assert len(raw) == len(expected)
    assert len(raw) <= len(expected), "brief response grew"
    if case["state"] == "three":
        assert [f["feed"] for f in out["retrieval"]["feeds"]] == [
            "GPU prices", "GPU price history", "GPU price changes"]


def test_brief_byte_sweep_covers_every_tool():
    from core import contract

    assert {c["tool"] for c in CASES} == set(contract.SPEC)
    assert set(RECORDED) == {c["id"] for c in CASES}
