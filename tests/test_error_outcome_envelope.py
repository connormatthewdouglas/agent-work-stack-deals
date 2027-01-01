"""Additive typed outcome on failed public price-tool responses. All data is synthetic."""
from __future__ import annotations

import copy
import json

import pytest

import pytest as _isolation_pytest


@_isolation_pytest.fixture(autouse=True)
def _isolated_feed_loaders(monkeypatch):
    """Pin fresh loaders to the committed feeds; monkeypatch restores the previous ones afterwards."""
    from tests.feed_isolation import pin_committed_feeds
    pin_committed_feeds(monkeypatch)


from core import contract
from core import outcome_envelope as oe
from core.deals import DealError, GpuPricesLoader

NOW = "2026-12-20T12:00:00Z"
TOOLS = list(oe.PRICE_TOOLS)

CALLS = {
    "compare_gpu_prices": {"gpu": "H100 SXM"},
    "find_available_gpus": {"gpu": "H100 SXM"},
    "estimate_job_cost": {"gpu_family": "H100", "job_hours": 4},
    "get_price_changes": {},
    "get_price_moves": {},
    "get_price_trend": {"rate_id": "r_000000000000"},
    "rebuild_quote": {"receipt": {}},
}


@pytest.fixture
def srv(tmp_path, monkeypatch):
    from mcp_server import server
    from core.deals import GpuChangesLoader, GpuHistoryLoader

    monkeypatch.setenv("LW_AVAIL_NOW", NOW)
    feed = {
        "feed_updated_at": NOW,
        "rates": [{
            "advertiser": "Synthetic Cloud", "gpu": "H100 SXM", "vram_gb": 80, "gpu_count": 1,
            "tier": "On-demand", "hourly_equiv_usd": 2.0, "price_usd": 2.0, "billing_unit": "hourly",
            "source_url": "https://example.invalid/gpu", "checked_at": NOW, "verified_at": NOW,
            "availability": {"status": "unknown", "in_stock": None, "checked_at": None},
        }],
        "vendors": [],
        "held_stale": [],
    }
    prices = tmp_path / "prices.json"
    prices.write_text(json.dumps(feed), encoding="utf-8")
    monkeypatch.setenv("LANTERN_GPU_PRICES_FILE", str(prices))
    monkeypatch.setattr(server, "gpu_loader", GpuPricesLoader(file=str(prices)))
    for name, cls, env, data in (
        ("history_loader", GpuHistoryLoader, "LANTERN_GPU_HISTORY_FILE", {"series": [], "changes": []}),
        ("changes_loader", GpuChangesLoader, "LANTERN_GPU_CHANGES_FILE", {"changes": []}),
    ):
        p = tmp_path / (name + ".json")
        p.write_text(json.dumps(data), encoding="utf-8")
        monkeypatch.setenv(env, str(p))
        monkeypatch.setattr(server, name, cls(file=str(p)))
    return server


def _assert_error(tool, out, code, reason):
    assert out["ok"] is False, out
    assert set(out) == {"ok", "error", "outcome"}, out
    assert out["error"] == {"code": code, "message": out["error"]["message"]}
    assert contract.is_error(out) is True
    oc = out["outcome"]
    assert oc["ok"] is False
    assert oc["n"] == 0 and not isinstance(oc["n"], bool)
    assert oc["reason"] == reason
    assert oc["error_code"] == code
    assert oc["source"]["tool"] == tool
    assert oc["source"]["feed"]
    assert isinstance(oc["source"]["query"], dict)


MAPPING = [
    ("not_found", "not_found"),
    ("feed_unavailable", "transport_error"),
    ("upstream_unavailable", "transport_error"),
    ("invalid_argument", "unknown_cause"),
    ("invalid_cursor", "unknown_cause"),
    ("cursor_expired", "unknown_cause"),
    ("feed_invalid", "unknown_cause"),
    ("internal_error", "unknown_cause"),
]


@pytest.mark.parametrize("mode", ["brief", "full"])
@pytest.mark.parametrize("code,reason", MAPPING)
def test_each_error_code_maps_to_its_outcome(srv, monkeypatch, mode, code, reason):
    def fail(*a, **k):
        raise DealError(code, "synthetic failure")

    monkeypatch.setattr(srv.gpu_loader, "load", fail)
    out = srv.compare_gpu_prices(gpu="H100 SXM", mode=mode)
    _assert_error("compare_gpu_prices", out, code, reason)
    assert out["error"]["message"] == "synthetic failure"
    for tool in TOOLS:
        _assert_error(tool, contract.finalize(tool, {"error": {"code": code, "message": "m"}}, mode), code, reason)


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_direct_query_errors_carry_outcome(srv, tmp_path, monkeypatch, mode):
    _assert_error("compare_gpu_prices", srv.compare_gpu_prices(gpu="NoSuchGPU", mode=mode), "not_found", "not_found")
    _assert_error("compare_gpu_prices", srv.compare_gpu_prices(gpu="H100 SXM", limit=0, mode=mode),
                  "invalid_argument", "unknown_cause")
    for tool in TOOLS:
        fn = getattr(srv, tool)
        _assert_error(tool, contract.check_args(fn, {"bogus_argument": 1}), "invalid_argument", "unknown_cause")
        _assert_error(tool, fn(**CALLS[tool], mode="tiny"), "invalid_argument", "unknown_cause")
    _assert_error("rebuild_quote", srv.rebuild_quote(receipt={}, mode=mode), "invalid_argument", "unknown_cause")
    _assert_error("compare_gpu_prices", srv.compare_gpu_prices(gpu="H100 SXM", compact="yes", mode=mode),
                  "invalid_argument", "unknown_cause")

    missing = str(tmp_path / "missing.json")
    monkeypatch.setenv("LANTERN_GPU_PRICES_FILE", missing)
    monkeypatch.setattr(srv, "gpu_loader", GpuPricesLoader(file=missing))
    for tool in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost"):
        _assert_error(tool, getattr(srv, tool)(**CALLS[tool], mode=mode), "feed_unavailable", "transport_error")


@pytest.mark.parametrize("code", list(contract.ERROR_CODES) + ["unauthorized", "forbidden", "auth_error"])
def test_public_price_tool_errors_never_emit_auth_error(srv, monkeypatch, code):
    def fail(*a, **k):
        raise DealError(code, "synthetic failure")

    for name in ("gpu_loader", "history_loader", "changes_loader"):
        monkeypatch.setattr(getattr(srv, name), "load", fail)
    for tool in TOOLS:
        for mode in ("brief", "full"):
            outs = [
                getattr(srv, tool)(**copy.deepcopy(CALLS[tool]), mode=mode),
                contract.finalize(tool, {"ok": False, "error": {"code": code, "message": "m"}}, mode),
                contract.with_error_outcome(tool, {"ok": False, "error": {"code": code, "message": "m"}}),
            ]
            for out in outs:
                assert out["ok"] is False and contract.is_error(out) is True, (tool, out)
                assert out["outcome"]["reason"] in ("not_found", "transport_error", "unknown_cause"), (tool, out)
                assert out["outcome"]["reason"] != "auth_error"


def test_success_and_other_tools_are_unchanged(srv, monkeypatch):
    ok = srv.compare_gpu_prices(gpu="H100 SXM", mode="full")
    assert ok["ok"] is True
    if "outcome" not in ok:
        from tests.test_all_brief_unchanged import unannotated_call
        base = unannotated_call(lambda: srv.compare_gpu_prices(gpu="H100 SXM", mode="full"))
        size = lambda v: len(json.dumps(v, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        assert size(base) > 12000
        assert size(ok) <= size(base)
        ok = oe.annotate("compare_gpu_prices", copy.deepcopy(base), copy.deepcopy(base))
    assert ok["outcome"]["ok"] is True
    assert contract.with_error_outcome("compare_gpu_prices", ok) is ok

    def fail(*a, **k):
        raise DealError("not_found", "no such thing")

    monkeypatch.setattr(srv.loader, "deals", fail)
    assert srv.get_deal(id="nope") == {"ok": False, "error": {"code": "not_found", "message": "no such thing"}}
    assert set(contract.check_args(srv.get_deal, {})) == {"ok", "error"}
