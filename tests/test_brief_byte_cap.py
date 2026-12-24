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


@pytest.mark.parametrize("with_runcrate", [True, False])
def test_the_runcrate_a100_case_that_failed_is_under_the_cap(server_on_committed_feed, monkeypatch, with_runcrate):
    # Same input with the two Runcrate offers present (8) and unavailable (6).
    fixture = ROOT / "tests/fixtures/dec15_price_gate/a100-sxm.json"
    data = json.loads(fixture.read_text(encoding="utf-8"))
    if not with_runcrate:
        data["rates"] = [r for r in data["rates"] if r["advertiser"] != "Runcrate"]
    monkeypatch.setenv("LW_AVAIL_NOW", data["feed_updated_at"])
    monkeypatch.setattr(server_on_committed_feed.gpu_loader, "load", lambda: copy.deepcopy(data))
    brief = server_on_committed_feed.compare_gpu_prices(gpu="A100 SXM", limit=MAX_LIMIT, mode="brief")
    assert len(brief["results"]) == (MAX_LIMIT if with_runcrate else 6)
    assert sum(r["advertiser"] == "Runcrate" for r in brief["results"]) == (2 if with_runcrate else 0)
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


# ---- structural bound (Bjorn 2026-12-15): the cap holds by construction, not by the current data -----------------------
def _worst_row(i, **kw):
    """A brief row with every budgeted field at its longest: strings at BRIEF_STRING_MAX, ids as long as a UUID or more."""
    row = {"rate_id": f"r_{i:012x}", "rank": i,
           "rent_url": "https://example.test/go/" + "u" * 400, "rent_here": "R" * 100,
           "node_id": "n" * 300, "min_rentable_gpu_count": 8, "min_rentable_read_at": "2026-12-15T15:10:18.123456Z" + "z" * 40,
           "collection_presence": "p" * 90, "min_bill_usd_per_hour": 1234567.891234, "min_bill_basis": "b" * 90,
           "stock_read_state": "s" * 90, "stock_read_outcome": "o" * 90, "stock_read_outcome_reason": "r" * 400,
           "stock_read_state_as_of": f"2026-12-15T15:10:{i % 60:02d}Z-" + "a" * 60,
           "last_attempt_at": "2026-12-15T15:10:18Z" + "t" * 60, "last_known_stock_stale": True}
    row.update(kw)
    return row


def test_budget_keys_match_the_p45_allowlist_and_leave_headroom_under_the_cap():
    assert contract.BRIEF_BUDGET_KEYS == tuple(_BRIEF_ALLOWLISTED)  # drift between the two lists would break the proof
    assert contract.BRIEF_BUDGET_BYTES <= _BRIEF_ALLOWLISTED_CAP - 150, "keep real headroom under the 2700 B cap"
    assert set(contract.BRIEF_STRING_MAX) <= set(contract.BRIEF_BUDGET_KEYS)


def test_one_worst_case_row_fits_the_budget_so_the_first_row_is_always_kept():
    b = {"results": [_worst_row(1)]}
    contract._trim_brief_tail(b)
    assert contract._brief_row_bytes(b["results"][0]) <= contract.BRIEF_BUDGET_BYTES // 2  # even the worst row is under half
    assert _allowlisted_bytes(b) <= contract.BRIEF_BUDGET_BYTES


@pytest.mark.parametrize("n_rows", [1, 3, 8, 40, 400])
def test_synthetic_worst_case_any_row_count_stays_under_budget_and_declares_the_omission(n_rows):
    """Long strings and many rows: the growth that took the allowlisted bytes 2550 -> 2744 -> 2965 B cannot pass the cap."""
    rows = [_worst_row(i) for i in range(1, n_rows + 1)]
    b = {"count": n_rows, "results": copy.deepcopy(rows)}
    contract._trim_brief_tail(b)
    n = _allowlisted_bytes(b)
    assert n <= contract.BRIEF_BUDGET_BYTES <= _BRIEF_ALLOWLISTED_CAP, n
    kept = len(b["results"])
    assert 1 <= kept <= n_rows and b["count"] == kept
    assert [r["rate_id"] for r in b["results"]] == [r["rate_id"] for r in rows[:kept]]  # kept rows are the top-ranked prefix
    assert all(r["rank"] == i for i, r in enumerate(b["results"], 1))
    note = b["brief_trimmed"]
    if kept < n_rows:
        om = note["rows_omitted"]
        assert om["count"] == n_rows - kept and om["rows_returned"] == kept
        assert om["reason"] == "brief_byte_budget" and om["budget_bytes"] == contract.BRIEF_BUDGET_BYTES
        assert "mode=full" in om["full_mode"]
    else:
        assert "rows_omitted" not in note
    # every over-long string is cut, and each cut is declared (rate_id, field, chars_omitted) so nothing is hidden
    cut = note["strings_truncated"]
    assert cut and all(c["chars_omitted"] > 0 and c["field"] in contract.BRIEF_STRING_MAX for c in cut)
    for r in b["results"]:
        for k, mx in contract.BRIEF_STRING_MAX.items():
            if k in r:
                assert len(r[k]) <= mx and r[k].endswith("...")


def test_normal_sized_rows_are_not_cut_or_omitted_when_they_fit():
    rows = [{"rate_id": f"r_{i}", "rank": i, "node_id": None, "min_rentable_gpu_count": None, "min_rentable_read_at": None,
             "collection_presence": None, "min_bill_usd_per_hour": 2.5, "min_bill_basis": "hourly_rate",
             "stock_read_state": "never_read", "stock_read_outcome": "never_attempted"} for i in range(1, 9)]
    b = {"count": 8, "results": copy.deepcopy(rows)}
    contract._trim_brief_tail(b)
    # only the declared never_read state (given once in brief_trimmed) is left off; nothing is cut or omitted
    assert b["results"] == [{k: v for k, v in r.items() if k != "stock_read_state"} for r in rows] and b["count"] == 8
    assert b["brief_trimmed"]["stock_read_state_when_absent"] == {"never_attempted": "never_read"}
    assert "rows_omitted" not in (b.get("brief_trimmed") or {}) and "strings_truncated" not in (b.get("brief_trimmed") or {})


def test_real_rows_with_inflated_strings_still_fit_through_finalize(server_on_committed_feed):
    """Today's growth, made worse on purpose: real top-8 rows with 36-char node ids and long reasons, through finalize()."""
    raw = server_on_committed_feed.compare_gpu_prices(gpu="H100", limit=MAX_LIMIT, mode="full")
    raw.pop("ok", None)
    raw.pop("mode", None)
    raw["results"] = (raw["results"] * 5)[:40]  # many rows
    for i, r in enumerate(raw["results"]):
        r["node_id"] = f"{i:08x}-0000-4000-8000-" + "0" * 12 + "x" * 150
        r["min_rentable_gpu_count"] = 8
        r["stock_read_outcome_reason"] = "check_failed_http:" + "y" * 300
    brief = contract.finalize("compare_gpu_prices", raw, "brief")
    assert _allowlisted_bytes(brief) <= contract.BRIEF_BUDGET_BYTES <= _BRIEF_ALLOWLISTED_CAP
    om = brief["brief_trimmed"]["rows_omitted"]
    assert om["count"] + len(brief["results"]) == 40 and brief["count"] == len(brief["results"])
    assert brief["total"] == raw["total"]  # total still says how many matched
    assert brief["brief_trimmed"]["strings_truncated"]
    full = contract.finalize("compare_gpu_prices", copy.deepcopy(raw), "full")
    assert len(full["results"]) == 40 and full["brief_trimmed"] is None  # full mode has every row, untouched
    assert full["results"][0]["node_id"] == raw["results"][0]["node_id"]


def test_every_gpu_and_limit_leaves_headroom_under_the_budget(server_on_committed_feed):
    """Beyond the 2700 B cap: the committed feed never exceeds the budget, and any omission is declared."""
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    for gpu in sorted({r["gpu"] for r in feed["rates"] if r.get("gpu")}):
        for limit in range(1, MAX_LIMIT + 1):
            brief = server_on_committed_feed.compare_gpu_prices(gpu=gpu, limit=limit, mode="brief")
            if not (brief.get("ok") and brief.get("results")):
                continue
            assert _allowlisted_bytes(brief) <= contract.BRIEF_BUDGET_BYTES, (gpu, limit)
            om = (brief["brief_trimmed"] or {}).get("rows_omitted")
            assert brief["count"] == len(brief["results"]) <= limit
            if len(brief["results"]) < min(limit, brief["total"]):
                assert om and om["count"] + len(brief["results"]) <= limit and om["rows_returned"] == len(brief["results"]), (gpu, limit)


def test_requested_rows_fit_without_the_last_resort_guard_up_to_limit_8(server_on_committed_feed):
    """The per-row trims, not the row guard, keep brief under the cap: no row is omitted at limits 1-8 on the committed feed.
    If this fails the data grew past the per-row bounds (the guard still holds the cap); look at what got heavier."""
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    for gpu in sorted({r["gpu"] for r in feed["rates"] if r.get("gpu")}):
        for limit in range(1, MAX_LIMIT + 1):
            brief = server_on_committed_feed.compare_gpu_prices(gpu=gpu, limit=limit, mode="brief")
            if brief.get("ok") and brief.get("results"):
                assert "rows_omitted" not in (brief["brief_trimmed"] or {}), (gpu, limit)
                assert len(brief["results"]) == min(limit, brief["total"]), (gpu, limit)


def test_shared_state_and_reason_are_stated_once_and_restore_exactly():
    def row(rank, outcome, state, reason, **kw):
        r = {"rate_id": f"r_{rank}", "rank": rank, "stock_read_outcome": outcome, "stock_read_state": state,
             "stock_read_outcome_reason": reason}
        r.update(kw)
        return r
    rows = [row(1, "attempt_failed", "read_expired", "check_failed_http:http_401"),
            row(2, "attempt_failed", "read_expired", "check_failed_http:http_401"),
            row(3, "attempt_failed", "read", "check_failed_http:ssl_error"),   # differs on both: keeps its own
            row(4, "never_attempted", "never_read", "no_stock_attempt_recorded"),
            row(5, "in_stock", "read", None),                                   # explicit null is kept
            row(6, "out_of_stock", "read_expired", "last_known_in_stock")]
    b = {"results": copy.deepcopy(rows)}
    contract._trim_brief_tail(b)
    note = b["brief_trimmed"]
    assert note["stock_read_outcome_reason_when_absent"]["attempt_failed"] == "check_failed_http:http_401"
    assert note["stock_read_state_when_absent"]["attempt_failed"] == "read_expired"
    assert note["stock_read_state_when_absent"]["never_attempted"] == "never_read"
    assert "in_stock" not in note["stock_read_state_when_absent"]  # one row only: nothing shared, nothing dropped
    for got, want in zip(b["results"], rows):
        restored = dict(got)
        restored.setdefault("stock_read_state", note["stock_read_state_when_absent"].get(got["stock_read_outcome"]))
        restored.setdefault("stock_read_outcome_reason", note["stock_read_outcome_reason_when_absent"].get(got["stock_read_outcome"]))
        assert restored == want
    assert b["results"][2]["stock_read_state"] == "read" and b["results"][4]["stock_read_outcome_reason"] is None


def test_rows_past_the_budget_scope_are_returned_as_asked_when_the_first_eight_fit():
    """The guard covers the first 8 rows (the cap test's scope); a limit-25 request that fits there is not cut (T41-03)."""
    rows = [{"rate_id": f"r_{i}", "rank": i, "node_id": None, "min_rentable_gpu_count": None, "min_rentable_read_at": None,
             "collection_presence": None, "min_bill_usd_per_hour": 2.5, "min_bill_basis": "hourly_rate",
             "stock_read_outcome": "never_attempted"} for i in range(1, 26)]
    b = {"count": 25, "results": copy.deepcopy(rows)}
    contract._trim_brief_tail(b)
    assert len(b["results"]) == 25 and b["count"] == 25 and "rows_omitted" not in (b.get("brief_trimmed") or {})
    heavy = [_worst_row(i) for i in range(1, 26)]
    b = {"count": 25, "results": heavy}
    contract._trim_brief_tail(b)  # heavy rows inside the scope still stop at the budget, and everything after is dropped
    assert _allowlisted_bytes(b) <= contract.BRIEF_BUDGET_BYTES and b["brief_trimmed"]["rows_omitted"]["count"] == 25 - len(b["results"])
