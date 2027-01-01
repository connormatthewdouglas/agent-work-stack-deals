"""Compact responses match the unannotated view unless an empty or truncated outcome fits under 12,000 B."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

import pytest as _isolation_pytest


@_isolation_pytest.fixture(autouse=True)
def _isolated_feed_loaders(monkeypatch):
    """Pin fresh loaders to the committed feeds; monkeypatch restores the previous ones afterwards."""
    from tests.feed_isolation import pin_committed_feeds
    pin_committed_feeds(monkeypatch)


from core import compact_response, contract

ROOT = Path(__file__).resolve().parents[1]
CALLS = json.loads((Path(__file__).parent / "fixtures" / "compact_outcome_calls.json").read_text(encoding="utf-8"))


def _b(x) -> bytes:
    return json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


@pytest.fixture
def srv(monkeypatch):
    from mcp_server import server
    from core.deals import GpuPricesLoader
    prices = str(ROOT / "api" / "v1" / "gpu-prices.json")
    monkeypatch.setenv("LANTERN_GPU_PRICES_FILE", prices)
    monkeypatch.setenv("LANTERN_GPU_HISTORY_FILE", str(ROOT / "api" / "v1" / "gpu-prices" / "history.json"))
    monkeypatch.setenv("LANTERN_GPU_CHANGES_FILE", str(ROOT / "api" / "v1" / "gpu-price-changes.json"))
    monkeypatch.setattr(server, "gpu_loader", GpuPricesLoader(file=prices))
    return server


def _pair(server, monkeypatch, tool, kw):
    """Return the actual compact response, the annotated response before compaction, and the compact view of the
    same response captured before any annotation was added (the previously published compact view)."""
    cap = {}
    annotate = contract._annotate_price_outcome
    apply = server.compact_response.apply_compact

    def save_raw(t, result, full):
        cap["raw"] = copy.deepcopy(result)
        return annotate(t, result, full)

    def save_input(t, out):
        cap.setdefault("annotated", copy.deepcopy(out))
        return apply(t, out)

    with monkeypatch.context() as m:
        m.setattr(contract, "_annotate_price_outcome", save_raw)
        m.setattr(server.compact_response, "apply_compact", save_input)
        out = getattr(server, tool)(**kw)
    base = None
    if "raw" in cap and "annotated" in cap:
        raw = cap["raw"]
        if "retrieval" in cap["annotated"]:
            raw["retrieval"] = copy.deepcopy(cap["annotated"]["retrieval"])
        base = apply(tool, raw)
    return out, cap.get("annotated"), base


def _listed(out):
    return sum(len(out[k]) for k in ("available", "sold_out", "unknown", "results") if isinstance(out.get(k), list))


def test_compact_without_outcome_is_byte_identical(srv, monkeypatch):
    sweep = []
    for gpu in ("H100", "H100 SXM", "A100", "A100 SXM", "B200", "RTX 4090", "L40S"):
        for mode in ("brief", "full"):
            for od in (True, False):
                sweep.append(["find_available_gpus", dict(gpu=gpu, gpus=1, mode=mode, on_demand_only=od, compact=True)])
                sweep.append(["compare_gpu_prices", dict(gpu=gpu, gpus=1, mode=mode, on_demand_only=od, compact=True)])
    calls = CALLS["five"] + CALLS["oversized_truncated"] + sweep
    checked = 0
    for tool, kw in calls:
        out, _, base = _pair(srv, monkeypatch, tool, kw)
        if out.get("ok") is not True or "outcome" in out:
            continue
        assert base is not None, (tool, kw)
        assert _b(out) == _b(base), (tool, kw)
        checked += 1
    assert checked >= len(CALLS["oversized_truncated"]) + 3 + 20, checked


@pytest.mark.parametrize("mode", ["brief", "full"])
@pytest.mark.parametrize("tool,kw,reason", [
    ("compare_gpu_prices", {"gpu": "H100", "min_usable_memory_gb": 4000}, "complete_empty"),
    ("compare_gpu_prices", {"gpu": "H100", "limit": 1}, "truncated"),
    ("find_available_gpus", {"gpu": "H100", "limit": 1}, "truncated"),
])
def test_compact_empty_and_truncated_under_limit_carry_outcome(srv, monkeypatch, tool, kw, reason, mode):
    out, annotated, _ = _pair(srv, monkeypatch, tool, dict(kw, mode=mode, compact=True))
    assert out["ok"] is True
    assert annotated["outcome"]["reason"] == reason
    oc = out["outcome"]
    assert set(oc) <= {"ok", "n", "reason", "n_omitted", "positive_control"}
    assert oc["ok"] is True and oc["reason"] == reason
    assert oc["n"] == _listed(out)
    assert len(_b(out)) <= 12000
    if reason == "complete_empty":
        assert oc["n"] == 0 and oc["positive_control"]["passed"] is True
        assert oc["positive_control"]["sentinel_n"] > 0
    else:
        assert oc["n_omitted"] > 0


def _oversized_truncated_calls(srv, monkeypatch):
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    gpus = sorted({r.get("gpu") for r in feed["rates"] if isinstance(r.get("gpu"), str)})
    queries = sorted(set(gpus) | {g.split()[0] for g in gpus})
    found = []
    for tool in ("find_available_gpus", "compare_gpu_prices"):
        for gpu in queries:
            for gpus_n in (1, 2, 4, 8):
                for limit in (10, 25, 50):
                    for od in (True, False):
                        for mode in ("brief", "full"):
                            kw = dict(compact=True, gpu=gpu, gpus=gpus_n, limit=limit,
                                      on_demand_only=od, mode=mode)
                            out, annotated, base = _pair(srv, monkeypatch, tool, kw)
                            if not isinstance(out, dict) or out.get("ok") is not True:
                                continue
                            oc = (annotated or {}).get("outcome")
                            reason = oc.get("reason") if isinstance(oc, dict) else None
                            if reason == "truncated" and "outcome" not in out and len(_b(out)) > 12000 \
                                    and base is not None and _b(out) == _b(base):
                                found.append((tool, kw))
    return found


def test_compact_over_limit_has_no_outcome_and_is_byte_identical(srv, monkeypatch):
    calls = _oversized_truncated_calls(srv, monkeypatch)
    assert calls, "no oversized truncated compact response on the current feed"
    for tool, kw in calls:
        out, annotated, base = _pair(srv, monkeypatch, tool, kw)
        assert annotated["outcome"]["reason"] == "truncated", (tool, kw)
        assert "outcome" not in out, (tool, kw)
        assert len(_b(out)) > 12000, (tool, kw)
        assert _b(out) == _b(base), (tool, kw)


def _synthetic(size):
    out = {"ok": True, "gpu": "Synthetic", "results": [{"rate_id": "r_synthetic", "row_key": "r_synthetic"}],
           "summary": "",
           "outcome": {"ok": True, "source": {"tool": "compare_gpu_prices", "feed": "synthetic", "query": {}},
                       "n": 1, "reason": "truncated"}}
    raw = {k: v for k, v in out.items() if k != "outcome"}
    raw["results"] = [{"rate_id": "r_synthetic"}]
    for _ in range(5):
        n = len(_b(compact_response.apply_compact("compare_gpu_prices", raw)))
        if n == size:
            break
        raw["summary"] = out["summary"] = out["summary"][:len(out["summary"]) + size - n] + "x" * max(0, size - n)
    return out


@pytest.mark.parametrize("base_size", [11900, 12000, 12001])
def test_compact_outcome_is_dropped_only_when_it_would_exceed_cap(base_size):
    out = _synthetic(base_size)
    raw = {k: v for k, v in out.items() if k != "outcome"}
    raw["results"] = [{"rate_id": "r_synthetic"}]
    with_result = compact_response.apply_compact("compare_gpu_prices", out)
    base = compact_response.apply_compact("compare_gpu_prices", raw)
    assert len(_b(base)) == base_size
    if base_size == 11900:
        assert with_result["outcome"]["reason"] == "truncated"
        assert len(_b(with_result)) <= 12000
    else:
        assert "outcome" not in with_result
        assert _b(with_result) == _b(base)


def test_compact_error_keeps_any_error_outcome():
    err = {"ok": False, "error": {"code": "not_found", "message": "synthetic"},
           "outcome": {"ok": False, "n": 0, "reason": "not_found"}}
    assert compact_response.apply_compact("compare_gpu_prices", err) is err
