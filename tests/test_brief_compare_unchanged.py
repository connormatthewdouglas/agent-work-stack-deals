"""Successful brief compare responses remain byte-identical to the unannotated response on the current feed."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tests.test_long_input_additive_echo import _setup
from tests.test_response_size_guard import _b

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "brief_compare_before_outcome.json"
FIELDS = ("row_key", "can_use_now", "can_use_now_reason", "unknown_class")


@pytest.fixture
def server(monkeypatch):
    from mcp_server import server
    from tests.feed_isolation import pin_committed_feeds

    pin_committed_feeds(monkeypatch)
    _setup(server, monkeypatch)
    return server


def _nested_fields(value):
    found = set()
    if isinstance(value, dict):
        found.update(k for k in value if k in FIELDS)
        for v in value.values():
            found.update(_nested_fields(v))
    elif isinstance(value, list):
        for v in value:
            found.update(_nested_fields(v))
    return found


CASES = json.loads(FIXTURE.read_text(encoding="utf-8")) if FIXTURE.exists() else []


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_brief_compare_matches_previous_bytes(case, server, monkeypatch):
    from tests.test_all_brief_unchanged import freeze_clock, unannotated_call

    freeze_clock(server, monkeypatch)
    out = server.compare_gpu_prices(**case["args"])
    base = unannotated_call(lambda: server.compare_gpu_prices(**case["args"]))
    raw = _b(out)
    expected = _b(base)
    assert out["ok"] is True and out["mode"] == "brief"
    assert "outcome" not in out and "brief_fields_omitted" not in out
    assert not _nested_fields(out)
    assert list(out) == list(base)
    assert raw == expected
    assert hashlib.sha256(raw).hexdigest() == hashlib.sha256(expected).hexdigest()
    if len(expected) <= 12000:
        assert len(raw) <= 12000
    else:
        assert len(raw) <= len(expected)


@pytest.mark.parametrize("gpu,limit", [("H100", 2), ("A100 SXM", 2), ("L4", 10)])
def test_full_compare_carries_outcome_and_row_fields(gpu, limit, server):
    out = server.compare_gpu_prices(gpu=gpu, limit=1, mode="full", on_demand_only=False)
    assert out["ok"] is True and out["mode"] == "full"
    from tests.test_all_brief_unchanged import unannotated_call
    base = unannotated_call(lambda: server.compare_gpu_prices(gpu=gpu, limit=1, mode="full", on_demand_only=False))
    assert out["results"]
    if len(_b(base)) > 12000:
        assert len(_b(out)) <= len(_b(base))
        assert "outcome" not in out
    else:
        assert {"ok", "source", "n", "reason"} <= set(out["outcome"])
        assert out["outcome"]["ok"] is True
        assert out["outcome"]["source"]["tool"] == "compare_gpu_prices"
        for r in out["results"]:
            assert isinstance(r["row_key"], str) and r["row_key"]
            assert "can_use_now" in r and "can_use_now_reason" in r
        assert "brief_fields_omitted" not in out


def test_brief_compare_sweep_includes_near_limit_calls():
    calls = {(c["args"]["gpu"], c["args"].get("limit")) for c in CASES}
    assert {("H100", 2), ("L4", 10), ("A100 SXM", 2)} <= calls
