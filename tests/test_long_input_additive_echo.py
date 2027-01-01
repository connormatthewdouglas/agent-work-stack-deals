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
    for n in (10800, 11214):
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
    'changes_since/10800/brief/default': 11400,
    'changes_since/10800/full/default': 12306,
    'changes_latest/10800/brief/default': 11290,
    'changes_latest/10800/full/default': 12069,
    'changes_error/10800/brief/default': 10930,
    'changes_error/10800/full/default': 10930,
    'moves/10800/brief/default': 624,
    'moves/10800/full/default': 623,
    'moves_vendor/10800/brief/default': 624,
    'moves_vendor/10800/full/default': 623,
    'moves_error/10800/brief/default': 138,
    'moves_error/10800/full/default': 138,
    'moves_padded/10800/brief/default': 4787,
    'moves_padded/10800/full/default': 10652,
    'compare_error/10800/brief/noncompact': 11536,
    'compare_error/10800/brief/compact': 11536,
    'compare_error/10800/full/noncompact': 11536,
    'compare_error/10800/full/compact': 11536,
    'compare_padded/10800/brief/noncompact': 41590,
    'compare_padded/10800/brief/compact': 17674,
    'compare_padded/10800/full/noncompact': 134491,
    'compare_padded/10800/full/compact': 18243,
    'compare_term/10800/brief/noncompact': 10972,
    'compare_term/10800/brief/compact': 10972,
    'compare_term/10800/full/noncompact': 10972,
    'compare_term/10800/full/compact': 10972,
    'find_error/10800/brief/noncompact': 11549,
    'find_error/10800/brief/compact': 11549,
    'find_error/10800/full/noncompact': 11549,
    'find_error/10800/full/compact': 11549,
    'find_padded/10800/brief/noncompact': 108012,
    'find_padded/10800/brief/compact': 20295,
    'find_padded/10800/full/noncompact': 178435,
    'find_padded/10800/full/compact': 21993,
    'find_vendor/10800/brief/noncompact': 770,
    'find_vendor/10800/brief/compact': 770,
    'find_vendor/10800/full/noncompact': 770,
    'find_vendor/10800/full/compact': 770,
    'estimate_error/10800/brief/default': 10953,
    'estimate_error/10800/full/default': 10953,
    'estimate_success/10800/brief/default': 10576,
    'estimate_success/10800/full/default': 97742,
    'estimate_empty/10800/brief/default': 5497,
    'estimate_empty/10800/full/default': 7937,
    'trend_error/10800/brief/default': 10904,
    'trend_error/10800/full/default': 10904,
    'trend_success/10800/brief/default': 1157,
    'trend_success/10800/full/default': 1544,
    'rebuild_error/10800/brief/default': 86,
    'rebuild_error/10800/full/default': 86,
    'rebuild_success/10800/brief/default': 11564,
    'rebuild_success/10800/full/default': 11909,
    'changes_since/11214/brief/default': 11814,
    'changes_since/11214/full/default': 12720,
    'changes_latest/11214/brief/default': 11704,
    'changes_latest/11214/full/default': 12483,
    'changes_error/11214/brief/default': 11344,
    'changes_error/11214/full/default': 11344,
    'moves/11214/brief/default': 624,
    'moves/11214/full/default': 623,
    'moves_vendor/11214/brief/default': 624,
    'moves_vendor/11214/full/default': 623,
    'moves_error/11214/brief/default': 138,
    'moves_error/11214/full/default': 138,
    'moves_padded/11214/brief/default': 4787,
    'moves_padded/11214/full/default': 10652,
    'compare_error/11214/brief/noncompact': 11950,
    'compare_error/11214/brief/compact': 11950,
    'compare_error/11214/full/noncompact': 11950,
    'compare_error/11214/full/compact': 11950,
    'compare_padded/11214/brief/noncompact': 42004,
    'compare_padded/11214/brief/compact': 18088,
    'compare_padded/11214/full/noncompact': 134905,
    'compare_padded/11214/full/compact': 18657,
    'compare_term/11214/brief/noncompact': 11386,
    'compare_term/11214/brief/compact': 11386,
    'compare_term/11214/full/noncompact': 11386,
    'compare_term/11214/full/compact': 11386,
    'find_error/11214/brief/noncompact': 11963,
    'find_error/11214/brief/compact': 11963,
    'find_error/11214/full/noncompact': 11963,
    'find_error/11214/full/compact': 11963,
    'find_padded/11214/brief/noncompact': 108426,
    'find_padded/11214/brief/compact': 20709,
    'find_padded/11214/full/noncompact': 178849,
    'find_padded/11214/full/compact': 22407,
    'find_vendor/11214/brief/noncompact': 770,
    'find_vendor/11214/brief/compact': 770,
    'find_vendor/11214/full/noncompact': 770,
    'find_vendor/11214/full/compact': 770,
    'estimate_error/11214/brief/default': 11367,
    'estimate_error/11214/full/default': 11367,
    'estimate_success/11214/brief/default': 10576,
    'estimate_success/11214/full/default': 97742,
    'estimate_empty/11214/brief/default': 5497,
    'estimate_empty/11214/full/default': 7937,
    'trend_error/11214/brief/default': 11318,
    'trend_error/11214/full/default': 11318,
    'trend_success/11214/brief/default': 1157,
    'trend_success/11214/full/default': 1544,
    'rebuild_error/11214/brief/default': 86,
    'rebuild_error/11214/full/default': 86,
    'rebuild_success/11214/brief/default': 11564,
    'rebuild_success/11214/full/default': 11909,
}


@pytest.mark.parametrize("key,tool,args", _cases(), ids=[c[0] for c in _cases()])
def test_long_input_does_not_newly_cross_12000(key, tool, args, monkeypatch):
    from mcp_server import server
    from tests.feed_isolation import pin_committed_feeds

    pin_committed_feeds(monkeypatch)
    feed = _setup(server, monkeypatch)
    out = _call(server, feed, tool, args)
    main_size = MAIN_SIZES[key]
    size = _size(out)
    if main_size <= 12000:
        assert size <= 12000, (key, main_size, size)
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
    assert full["outcome"]["source"]["query"]["gpu"] == padded[:64] + "…"
