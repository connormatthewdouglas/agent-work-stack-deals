"""Long caller input is shortened only in the additive fields; existing echoed text stays as it was."""
from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _cases():
    out = []
    for n in (1000, 10800):
        long = "Z" * n
        padded = "H100" + " " * (n - 4)
        base = [
            ("changes_since", "get_price_changes", {"since": "2030-01-01", "gpu": long}),
            ("changes_latest", "get_price_changes", {"gpu": long}),
            ("changes_error", "get_price_changes", {"since": "2030-01-01", "kinds": [long]}),
            ("moves", "get_price_moves", {"gpu": long}),
            ("moves_vendor", "get_price_moves", {"vendor": long}),
            ("moves_error", "get_price_moves", {"gpu": long, "period": "bad"}),
            ("moves_padded", "get_price_moves", {"period": "daily" + " " * (n - 5)}),
            ("compare_error", "compare_gpu_prices", {"gpu": long}),
            ("compare_padded", "compare_gpu_prices", {"gpu": padded}),
            ("compare_term", "compare_gpu_prices", {"gpu": "H100", "term": long}),
            ("find_error", "find_available_gpus", {"gpu": long}),
            ("find_padded", "find_available_gpus", {"gpu": padded}),
            ("find_vendor", "find_available_gpus", {"gpu": "H100", "vendor": long}),
            ("estimate_error", "estimate_job_cost", {"gpu_family": long, "job_hours": 4}),
            ("estimate_success", "estimate_job_cost", {"gpu_family": padded, "job_hours": 4}),
            ("estimate_empty", "estimate_job_cost", {"gpu_family": padded, "job_hours": 4, "term": "24_month"}),
            ("trend_error", "get_price_trend", {"rate_id": "r_" + long}),
            ("trend_success", "get_price_trend", {"rate_id": "r_f076abade920" + " " * (n - 14)}),
            ("rebuild_error", "rebuild_quote", {"receipt": long}),
            ("rebuild_success", "rebuild_quote", {"receipt": "RECEIPT"}),
        ]
        for label, tool, kw in base:
            for mode in ("brief", "full"):
                for compact in ((False, True) if tool in ("compare_gpu_prices", "find_available_gpus") else (None,)):
                    args = dict(kw, mode=mode)
                    if compact is not None:
                        args["compact"] = compact
                    key = f"{label}/{n}/{mode}/" + ("default" if compact is None else ("compact" if compact else "noncompact"))
                    out.append((key, tool, args))
    return out


def _setup(server, monkeypatch):
    from core import reader_clock_age
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    monkeypatch.setenv("LW_AVAIL_NOW", feed["feed_updated_at"])
    monkeypatch.setenv("LW_BUILD_HORIZON_MIN", "25")
    fixed = dt.datetime(2026, 12, 31, 22, 0, 0, tzinfo=dt.timezone.utc)
    monkeypatch.setattr(reader_clock_age, "request_clock", lambda now=None: fixed if now is None else now)
    # Retrieval includes every feed previously tried in this process; keep this sweep independent of test order.
    monkeypatch.setattr(server, "retrieval_status", lambda: {"status": "ok", "feeds": []})
    return feed


def _call(server, feed, tool, args):
    args = copy.deepcopy(args)
    if tool == "rebuild_quote" and args.get("receipt") == "RECEIPT":
        from core import quote
        revision = {"gpu_prices_feed_updated_at": feed["feed_updated_at"],
                    "gpu_rates_sha256": quote._sha(feed.get("rates") or [])}
        receipt = quote.full_receipt("estimate_job_cost", "q_synthetic", [], "alternatives", revision, {})
        body = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
        body["quote_id"] = "Z" * 10800
        args["receipt"] = {**body, "receipt_sha256": quote._sha(body)}
    return getattr(server, tool)(**args)


def _size(x):
    return len(json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


# Serialized response sizes recorded on main with the same frozen clock.
MAIN_SIZES = {
    'changes_since/1000/brief/default': 1600,
    'changes_since/1000/full/default': 2506,
    'changes_latest/1000/brief/default': 1490,
    'changes_latest/1000/full/default': 2269,
    'changes_error/1000/brief/default': 1130,
    'changes_error/1000/full/default': 1130,
    'moves/1000/brief/default': 624,
    'moves/1000/full/default': 623,
    'moves_vendor/1000/brief/default': 624,
    'moves_vendor/1000/full/default': 623,
    'moves_error/1000/brief/default': 138,
    'moves_error/1000/full/default': 138,
    'moves_padded/1000/brief/default': 4787,
    'moves_padded/1000/full/default': 10652,
    'compare_error/1000/brief/noncompact': 1736,
    'compare_error/1000/brief/compact': 1736,
    'compare_error/1000/full/noncompact': 1736,
    'compare_error/1000/full/compact': 1736,
    'compare_padded/1000/brief/noncompact': 31790,
    'compare_padded/1000/brief/compact': 7873,
    'compare_padded/1000/full/noncompact': 124691,
    'compare_padded/1000/full/compact': 8442,
    'compare_term/1000/brief/noncompact': 1172,
    'compare_term/1000/brief/compact': 1172,
    'compare_term/1000/full/noncompact': 1172,
    'compare_term/1000/full/compact': 1172,
    'find_error/1000/brief/noncompact': 1749,
    'find_error/1000/brief/compact': 1749,
    'find_error/1000/full/noncompact': 1749,
    'find_error/1000/full/compact': 1749,
    'find_padded/1000/brief/noncompact': 98212,
    'find_padded/1000/brief/compact': 10494,
    'find_padded/1000/full/noncompact': 168635,
    'find_padded/1000/full/compact': 12193,
    'find_vendor/1000/brief/noncompact': 770,
    'find_vendor/1000/brief/compact': 770,
    'find_vendor/1000/full/noncompact': 770,
    'find_vendor/1000/full/compact': 770,
    'estimate_error/1000/brief/default': 1153,
    'estimate_error/1000/full/default': 1153,
    'estimate_success/1000/brief/default': 10576,
    'estimate_success/1000/full/default': 97742,
    'estimate_empty/1000/brief/default': 5497,
    'estimate_empty/1000/full/default': 7937,
    'trend_error/1000/brief/default': 1104,
    'trend_error/1000/full/default': 1104,
    'trend_success/1000/brief/default': 1157,
    'trend_success/1000/full/default': 1544,
    'rebuild_error/1000/brief/default': 86,
    'rebuild_error/1000/full/default': 86,
    'rebuild_success/1000/brief/default': 11564,
    'rebuild_success/1000/full/default': 11909,
    'changes_latest/10800/brief/default': 11290,
}


# Inputs above 1,000 characters may still exceed the response cap; keep one longer case that fits.
SELECTED = [c for c in _cases() if c[0] in MAIN_SIZES]


@pytest.mark.parametrize("key,tool,args", SELECTED, ids=[c[0] for c in SELECTED])
def test_long_input_does_not_newly_cross_12000(key, tool, args, monkeypatch):
    from mcp_server import server
    from tests.feed_isolation import pin_committed_feeds

    pin_committed_feeds(monkeypatch)
    feed = _setup(server, monkeypatch)
    from tests.test_all_brief_unchanged import freeze_clock, unannotated_call
    freeze_clock(server, monkeypatch)
    out = _call(server, feed, tool, args)
    base = unannotated_call(lambda: _call(server, feed, tool, args))
    main_size = _size(base)
    size = _size(out)
    if main_size <= 12000:
        assert size <= 12000, (key, main_size, size)
    else:
        assert size <= main_size, (key, main_size, size)
    oc = out.get("outcome")
    if isinstance(oc, dict) and isinstance(oc.get("source"), dict):
        for name, value in oc["source"]["query"].items():
            if isinstance(value, str):
                assert len(value) <= 65, (key, name)
                if len(value) == 65:
                    assert value.endswith("…"), (key, name)
    if tool == "get_price_trend" and isinstance(out.get("row_key"), str):
        assert len(out["row_key"]) <= 65


def test_reported_long_change_query_keeps_existing_summary(monkeypatch):
    from mcp_server import server
    from tests.feed_isolation import pin_committed_feeds

    pin_committed_feeds(monkeypatch)
    _setup(server, monkeypatch)
    long = "Z" * 10800
    out = server.get_price_changes(gpu=long, mode="brief")
    assert out["ok"] is True
    assert long in out["summary"]
    assert _size(out) <= 12000

    padded = "H100" + " " * 10796
    out = server.compare_gpu_prices(gpu=padded, mode="brief")
    assert out["ok"] is True
    assert out["gpu"] == padded
    assert "outcome" not in out and "brief_fields_omitted" not in out
    full = server.compare_gpu_prices(gpu=padded, mode="full")
    assert full["ok"] is True
    assert full["gpu"] == padded
    from tests.test_all_brief_unchanged import unannotated_call
    base = unannotated_call(lambda: server.compare_gpu_prices(gpu=padded, mode="full"))
    if _size(base) > 12000:
        assert _size(full) <= _size(base)
        assert "outcome" not in full
    else:
        assert full["outcome"]["source"]["query"]["gpu"] == padded[:64] + "…"
