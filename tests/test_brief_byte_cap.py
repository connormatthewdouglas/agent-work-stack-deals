"""Brief byte cap (main-health, Bjorn 2026-12-14): the allowlisted brief fields stay under the P45 cap for every GPU and
every limit up to 8, measured on the committed feed (not the live URL), and brief only drops what brief_trimmed restores.

Cause: Runcrate's A100 SXM rows took the limit=8 brief from 6 rows to 8, and each row carries ~350-480 bytes of
allowlisted fields (rent_url, P81 identity/min_bill, P82 stock_read_*), so 2465 B became 3175 B against the 2700 B cap.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from core import contract
from tests.test_p45_marketplace_query import _BRIEF_ALLOWLISTED, _BRIEF_ALLOWLISTED_CAP, _brief_without_allowlisted

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"
MAX_LIMIT = 8


@pytest.fixture
def server_on_committed_feed(monkeypatch):
    from mcp_server import server
    monkeypatch.setattr(server.gpu_loader, "file", str(FEED))
    monkeypatch.setattr(server.gpu_loader, "_cache", None)
    return server


def _allowlisted_bytes(brief):
    return len(json.dumps(brief)) - len(json.dumps(_brief_without_allowlisted(brief)))


def test_every_gpu_and_limit_stays_under_the_cap_on_the_committed_feed(server_on_committed_feed):
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    gpus = sorted({r["gpu"] for r in feed["rates"] if r.get("gpu")})
    assert len(gpus) > 10
    worst = (0, None)
    for gpu in gpus:
        for limit in range(1, MAX_LIMIT + 1):
            brief = server_on_committed_feed.compare_gpu_prices(gpu=gpu, limit=limit, mode="brief")
            if not (brief.get("ok") and brief.get("results")):
                continue
            n = _allowlisted_bytes(brief)
            if n > worst[0]:
                worst = (n, (gpu, limit, len(brief["results"])))
    assert worst[0] <= _BRIEF_ALLOWLISTED_CAP, f"worst allowlisted brief is {worst[0]} B at {worst[1]}; cap {_BRIEF_ALLOWLISTED_CAP}"


def test_the_runcrate_a100_case_that_failed_is_under_the_cap(server_on_committed_feed):
    brief = server_on_committed_feed.compare_gpu_prices(gpu="A100 SXM", limit=MAX_LIMIT, mode="brief")
    assert len(brief["results"]) == MAX_LIMIT  # the eight-row case; 3175 B before the trim, 2700 B cap
    assert _allowlisted_bytes(brief) <= _BRIEF_ALLOWLISTED_CAP


def _full_and_brief(server, gpu="A100 SXM", limit=MAX_LIMIT):
    return (server.compare_gpu_prices(gpu=gpu, limit=limit, mode="full"),
            server.compare_gpu_prices(gpu=gpu, limit=limit, mode="brief"))


def test_brief_trims_are_announced_and_restore_to_the_full_values(server_on_committed_feed):
    full, brief = _full_and_brief(server_on_committed_feed)
    note = brief["brief_trimmed"]
    assert note
    as_of, when_absent = note["stock_read_state_as_of"], note["stock_read_outcome_reason_when_absent"]
    assert len(brief["results"]) == len(full["results"])
    dropped_as_of = dropped_reason = 0
    for b, f in zip(brief["results"], full["results"]):
        assert b["rate_id"] == f["rate_id"] and b["rank"] == f["rank"]  # ids and order unchanged
        restored = dict(b)
        if "stock_read_state_as_of" not in b:
            restored["stock_read_state_as_of"] = as_of
            dropped_as_of += 1
        if "stock_read_outcome_reason" not in b:
            restored["stock_read_outcome_reason"] = when_absent[b["stock_read_outcome"]]
            dropped_reason += 1
        for k in ("stock_read_state_as_of", "stock_read_outcome_reason"):  # the fields this trim touches
            assert restored.get(k) == f[k], (b["rank"], k, restored.get(k), f[k])
        for k in b:  # every field brief does carry equals full's
            if k in f:
                assert b[k] == f[k], (b["rank"], k)
    assert dropped_as_of == len(brief["results"]) and dropped_reason > 0


def test_identity_and_min_bill_stay_on_every_brief_row_and_full_is_never_trimmed(server_on_committed_feed):
    full, brief = _full_and_brief(server_on_committed_feed)
    for r in brief["results"]:
        for k in (*contract.node_identity.IDENTITY_KEYS, "min_bill_usd_per_hour", "min_bill_basis"):
            assert k in r, k
    assert full["brief_trimmed"] is None
    assert all("stock_read_state_as_of" in r and "min_bill_basis" in r for r in full["results"])


def test_a_row_that_differs_from_the_stated_value_keeps_its_own():
    """Nothing that differs from the stated value is dropped."""
    def row(rank, **kw):
        base = {"rank": rank, "stock_read_state_as_of": "2026-12-14T00:00:00Z", "stock_read_outcome": "never_attempted",
                "stock_read_outcome_reason": "no_stock_attempt_recorded"}
        base.update(kw)
        return base
    rows = [row(i) for i in range(1, 6)]
    rows[1].update(stock_read_outcome="in_stock", stock_read_outcome_reason="last_known_in_stock")
    rows[2].update(stock_read_outcome="in_stock", stock_read_outcome_reason=None)  # a current read: null is kept
    rows[3].update(stock_read_outcome="attempt_failed", stock_read_outcome_reason="check_failed_http")
    rows[4].update(stock_read_state_as_of="2026-12-14T01:00:00Z")
    b = {"results": copy.deepcopy(rows)}
    contract._trim_brief_tail(b)
    r = b["results"]
    assert "stock_read_outcome_reason" not in r[0] and "stock_read_outcome_reason" not in r[1]
    assert r[2]["stock_read_outcome_reason"] is None
    assert r[3]["stock_read_outcome_reason"] == "check_failed_http"
    assert all("stock_read_state_as_of" not in x for x in r[:4]) and r[4]["stock_read_state_as_of"] == "2026-12-14T01:00:00Z"
    assert b["brief_trimmed"]["stock_read_state_as_of"] == "2026-12-14T00:00:00Z"
