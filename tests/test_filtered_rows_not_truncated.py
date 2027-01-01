"""Rows removed by a caller filter or a compact omission are not truncation."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from core import contract

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def pinned(monkeypatch):
    from tests.feed_isolation import pin_committed_feeds
    pin_committed_feeds(monkeypatch)
    from mcp_server import server
    return server


def _size_bytes(x):
    return len(_b(x))


def _b(x):
    return json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _with_base(server, monkeypatch, tool, kw):
    cap = {}
    original = contract._annotate_price_outcome
    apply = server.compact_response.apply_compact

    def save_raw(t, result, full):
        cap["raw"] = copy.deepcopy(result)
        return original(t, result, full)

    def save_input(t, out):
        cap.setdefault("input", copy.deepcopy(out))
        return apply(t, out)

    with monkeypatch.context() as m:
        m.setattr(contract, "_annotate_price_outcome", save_raw)
        m.setattr(server.compact_response, "apply_compact", save_input)
        out = getattr(server, tool)(**kw)
    base = None
    if "raw" in cap and "input" in cap:
        raw = cap["raw"]
        if "retrieval" in cap["input"]:
            raw["retrieval"] = cap["input"]["retrieval"]
        base = apply(tool, raw)
    return out, cap.get("raw"), base


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_a100_excluding_unknown_rows_is_not_truncated(pinned, monkeypatch, mode):
    kw = dict(gpu="A100", gpus=1, limit=10, mode=mode, on_demand_only=False, include_unknown=False)
    plain = pinned.find_available_gpus(**kw)
    assert plain["ok"] is True
    assert plain["unknown"] == [] and plain["unknown_rows_omitted"] > 0
    assert plain["available_total"] == len(plain["available"])
    if mode == "brief":
        from tests.test_all_brief_unchanged import assert_brief_without_new_fields
        assert_brief_without_new_fields(plain)
    elif "outcome" not in plain:
        from tests.test_all_brief_unchanged import unannotated_call
        base = unannotated_call(lambda: pinned.find_available_gpus(**kw))
        assert _size_bytes(base) > 12000
        assert _size_bytes(plain) <= _size_bytes(base)
    else:
        assert plain["outcome"]["n"] > 0
        assert plain["outcome"]["reason"] is None

    compact, _, base = _with_base(pinned, monkeypatch, "find_available_gpus", dict(kw, compact=True))
    assert "outcome" not in compact
    assert base is not None and _b(compact) == _b(base)


def test_compact_outcomes_only_for_empty_or_actually_cut_rows(pinned, monkeypatch):
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    gpus = sorted({r["gpu"] for r in feed["rates"] if isinstance(r.get("gpu"), str)})
    queries = sorted(set(gpus) | {g.split()[0] for g in gpus})
    checked = 0
    for gpu in queries:
        for limit in (2, 10):
            for include_unknown in (False, True):
                kw = dict(gpu=gpu, limit=limit, on_demand_only=False, mode="brief",
                          include_unknown=include_unknown, compact=True)
                out, raw, base = _with_base(pinned, monkeypatch, "find_available_gpus", kw)
                if out.get("ok") is not True:
                    continue
                checked += 1
                raw_n = sum(len(raw.get(k) or []) for k in ("available", "sold_out", "unknown"))
                cut = (raw.get("available_total") or 0) - len(raw.get("available") or [])
                bt = raw.get("brief_trimmed")
                capped = isinstance(bt, dict) and ((bt.get("rows_omitted") or {}).get("count") or 0) > 0
                if raw_n > 0 and cut <= 0 and not capped:
                    assert "outcome" not in out, kw
                    assert _b(out) == _b(base), kw
                elif "outcome" in out:
                    oc = out["outcome"]
                    if raw_n > 0:
                        assert oc["reason"] == "truncated" and oc["n_omitted"] >= cut > 0, (kw, oc)
    assert checked > 100

    for gpu in ("H100", "A100", "B200", "L40S"):
        for mode in ("brief", "full"):
            kw = dict(gpu=gpu, limit=25, max_data_age_hours=0.0001, mode=mode, compact=True)
            out, raw, base = _with_base(pinned, monkeypatch, "compare_gpu_prices", kw)
            if out.get("ok") is not True:
                continue
            rows = raw.get("results") or []
            cut = max(0, (raw.get("total") or 0) - len(rows))
            if rows and not cut:
                assert "outcome" not in out, kw
                assert _b(out) == _b(base), kw


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_limit_still_marks_truncated_when_unknown_rows_are_excluded(pinned, mode):
    kw = dict(gpu="A100", gpus=1, limit=1, mode=mode, on_demand_only=False, include_unknown=False)
    plain = pinned.find_available_gpus(**kw)
    cut = plain["available_total"] - len(plain["available"])
    assert cut > 0
    if mode == "brief":
        from tests.test_all_brief_unchanged import assert_brief_without_new_fields
        assert_brief_without_new_fields(plain)
    elif "outcome" not in plain:
        from tests.test_all_brief_unchanged import unannotated_call
        base = unannotated_call(lambda: pinned.find_available_gpus(**kw))
        assert _size_bytes(base) > 12000
        assert _size_bytes(plain) <= _size_bytes(base)
    else:
        assert plain["outcome"]["reason"] == "truncated"
    compact = pinned.find_available_gpus(**kw, compact=True)
    assert compact["outcome"]["reason"] == "truncated"
    assert compact["outcome"]["n_omitted"] == cut
