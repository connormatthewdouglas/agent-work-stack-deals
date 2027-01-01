"""Long caller input echoed in error responses is shortened; the rest of the message stays unchanged."""
from __future__ import annotations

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

LONG = "Z" * 11214
SHORT = "Z" * 64 + "…"


def _size(x):
    return len(json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


CASES = [
    ("compare_gpu_prices", {"gpu": LONG}, False),
    ("compare_gpu_prices", {"gpu": LONG}, True),
    ("find_available_gpus", {"gpu": LONG}, False),
    ("find_available_gpus", {"gpu": LONG}, True),
    ("estimate_job_cost", {"gpu_family": LONG, "job_hours": 4}, None),
    ("get_price_changes", {"gpu": LONG, "kinds": [LONG]}, None),
    ("get_price_moves", {"gpu": LONG, "period": "bad"}, None),
    ("get_price_trend", {"rate_id": "r_" + LONG}, None),
    ("rebuild_quote", {"receipt": LONG}, None),
]


def _check(out):
    assert _size(out) <= 12000
    assert out["ok"] is False
    assert isinstance(out["error"]["code"], str) and out["error"]["code"]
    assert isinstance(out["error"]["message"], str) and out["error"]["message"]
    assert out["outcome"]["ok"] is False
    assert "Z" * 65 not in json.dumps(out)


@pytest.mark.parametrize("tool,kw,compact", CASES)
def test_long_input_error_is_bounded_on_every_public_tool(tool, kw, compact):
    from mcp_server import server
    args = dict(kw)
    if compact is not None:
        args["compact"] = compact
    fn = getattr(server, tool)
    out = fn(**args)
    _check(out)

    # Argument checks shared by the stdio and hosted wire handlers.
    wire = contract.check_args(fn, {**args, LONG: 1})
    _check(wire)
    assert wire["error"]["message"].startswith(f"unknown argument(s): {SHORT}; valid: ")


@pytest.mark.parametrize("compact", [False, True])
def test_only_echoed_input_is_shortened(compact):
    from mcp_server import server
    long = server.compare_gpu_prices(gpu=LONG, compact=compact)
    short = server.compare_gpu_prices(gpu="NoSuchGPU", compact=compact)
    assert long["error"]["code"] == short["error"]["code"] == "not_found"
    assert long["error"]["message"] == short["error"]["message"].replace("'NoSuchGPU'", f"'{SHORT}'")


@pytest.mark.parametrize("tool", list(oe.PRICE_TOOLS))
def test_long_error_query_is_shortened(tool):
    out = {"ok": False, "error": {"code": "invalid_argument", "message": "synthetic"},
           "outcome": oe.error_outcome(tool, "invalid_argument", {"gpu": LONG, "gpus": 1})}
    capped = contract.with_error_outcome(tool, out)
    assert capped["outcome"]["source"]["query"] == {"gpu": SHORT, "gpus": 1}
    assert capped["error"]["message"] == "synthetic"
