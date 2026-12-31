"""estimate_job_cost stays within a CPU budget for every valid top_n on the hosted Worker.

The hosted endpoint intermittently returned HTTP 503 (Cloudflare error 1102, resource limits) for
estimate_job_cost with a large top_n. Profiling the same code in the local Python Worker showed fixed
per-call work: the feed content hash for the receipt was recomputed on every call, the cleared
provider-outage history was built once for quantity-pricing views that discard it, and the contract
walks (last-known stock, failure reason, tracked links, raw-field strip) revisited rows that
rentable_now / unverified share with results. Those are now done once per call or per shared row.

The feed here is synthetic and self-contained (timestamps relative to the test clock), so the checks
do not depend on which rows the live feed happens to carry.
"""
from __future__ import annotations

import copy
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.cost_per_job import MAX_TOP  # noqa: E402

NOTE = ("Where a status is shown, it is a snapshot from the time in the row, not a guarantee. Statuses from a "
        "vendor's live stock check can change within minutes.")


def _z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row(i: int, now: datetime, *, spot: bool, stock) -> dict:
    checked = _z(now - timedelta(hours=1 + (i % 5)))
    stock_at = _z(now - timedelta(minutes=20 + i))
    vendor = "Synth Vendor %02d" % i
    tier = "Spot (interruptible)" if spot else "On-demand"
    price = round(1.5 + 0.07 * i, 2)
    basis = "1 x H100 $%.2f per hour" % price
    av = {
        "status": "available when checked" if stock else ("sold out when checked" if stock is False else "not checked"),
        "in_stock": stock,
        "checked_at": stock_at if stock is not None else None,
        "refresh": "automated check, time shown",
        "note": NOTE,
        "origin": "scout",
        "availability_expires_at": _z(now + timedelta(hours=7)) if stock is not None else None,
        "max_age_hours": 8.0,
        "source": "https://example.com/%d/stock" % i,
    }
    return {
        "deal_id": None, "advertiser": vendor, "gpu": "H100 SXM" if i % 2 else "H100 PCIe", "vram_gb": 80,
        "price_usd": price, "gpu_count": 1, "min_gpus": 1, "price_status": "listed", "unit": "hour",
        "tier": tier, "hourly_equiv_usd": price, "billing": "per hour while running", "billing_unit": "hourly",
        "interruptible": spot, "canonical_model": "H100", "price_scope": "gpu_hour_only",
        "price_check": "daily", "tier_class": "interruptible" if spot else "on-demand", "affiliate": False,
        "verified_at": checked, "checked_at": checked, "source_url": "https://example.com/%d/pricing" % i,
        "price_check_outcome": "ok", "price_check_at": checked, "quote_currency": "USD",
        "redeem_url": "https://example.com/%d/pricing" % i, "basis": basis,
        "evidence": {"source_url": "https://example.com/%d/pricing" % i, "quote": basis, "checked_at": checked},
        "availability": av,
    }


def synthetic_feed(now: datetime, n_rows: int = 60) -> dict:
    rows = []
    for i in range(n_rows):
        stock = True if i % 3 == 0 else (None if i % 3 == 1 else False)
        rows.append(_row(i, now, spot=(i % 4 == 3), stock=stock))
    cleared = []
    for j in range(18):
        cleared.append({
            "episode_id": "Synth Vendor %02d|On-demand|episode|1" % j, "record_id": "Synth Vendor %02d|On-demand" % j,
            "kind": "full", "provider": "Synth Vendor %02d" % j, "tier": "On-demand",
            "started_at": _z(now - timedelta(days=10, hours=j)), "cleared_at": _z(now - timedelta(days=9, hours=j)),
            "duration_hours": 24.0, "affected_gpus": ["H100"], "observations": 12,
        })
    stamp = _z(now - timedelta(minutes=30))
    return {
        "schema": "gpu-prices/1", "feed_updated_at": stamp, "generation_id": "synthetic",
        "hours_per_month": 730, "rates": rows, "vendors": [], "held_stale": [],
        "provider_outages": [], "provider_partial_outages": [], "newest_row_checked_at": stamp,
        "provider_outage_history": {
            "available": True, "null_reason": None, "cleared_count": len(cleared), "active_tracked_count": 0,
            "tracking_started_at": _z(now - timedelta(days=20)), "cleared_empty_reason": None,
            "cleared_provider_outages": cleared,
        },
    }


REPRO = dict(gpu_family="H100", gpus_per_job=1, job_hours=4, allow_interruptible=True,
             checkpoint_interval_hours=2, acceptable_restarts=1)

VOLATILE_SUFFIXES = ("_age_hours", "_age_minutes", "_age_seconds", "_as_of")
VOLATILE_KEYS = {"served_at", "issued_at", "retrieval", "quote_id"}


def _stable(o):
    if isinstance(o, dict):
        return {k: _stable(v) for k, v in o.items()
                if k not in VOLATILE_KEYS and not k.endswith(VOLATILE_SUFFIXES)}
    if isinstance(o, list):
        return [_stable(v) for v in o]
    return o


@pytest.fixture()
def synth(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    feed = tmp_path / "gpu-prices.json"
    feed.write_text(json.dumps(synthetic_feed(now)), encoding="utf-8")
    hist = tmp_path / "history.json"
    hist.write_text(json.dumps({"series": []}), encoding="utf-8")
    changes = tmp_path / "changes.json"
    changes.write_text(json.dumps({"changes": []}), encoding="utf-8")
    monkeypatch.setenv("LANTERN_GPU_PRICES_FILE", str(feed))
    monkeypatch.setenv("LANTERN_GPU_HISTORY_FILE", str(hist))
    monkeypatch.setenv("LANTERN_GPU_CHANGES_FILE", str(changes))
    from mcp_server import server
    yield server


def _cpu(fn, repeats=5):
    best = None
    out = None
    for _ in range(repeats):
        t0 = time.process_time()
        out = fn()
        dt = time.process_time() - t0
        best = dt if best is None else min(best, dt)
    return best, out


def _envelope_bytes(out) -> int:
    text = json.dumps(out)
    return len(json.dumps({"jsonrpc": "2.0", "id": 1, "result": {
        "content": [{"type": "text", "text": text}], "structuredContent": out, "isError": False}}))


def test_synthetic_feed_returns_large_top_n(synth):
    out = synth.estimate_job_cost(**REPRO, top_n=MAX_TOP)
    assert out.get("ok") is True, out
    assert out["count"] == MAX_TOP
    assert len(out["results"]) == MAX_TOP


@pytest.mark.parametrize("mode", ["full", "brief"])
def test_large_top_n_cpu_is_bounded_by_small_top_n_baseline(synth, mode):
    def call(n):
        return synth.estimate_job_cost(**REPRO, top_n=n, mode=mode)
    call(5)
    base, small = _cpu(lambda: call(5))
    assert small.get("ok") is True and small["count"] == 5
    for n in (20, MAX_TOP):
        dt, out = _cpu(lambda: call(n))
        capped = isinstance(out, dict) and "top_n_applied" in out
        if capped:
            assert out["top_n_requested"] == n
            assert out["top_n_applied"] < n
            assert out.get("top_n_capped_reason")
            continue
        assert out.get("ok") is True, out
        assert out["count"] == n
        # Budget proportional to the local top_n=5 baseline measured in the same process.
        assert dt <= base * 2.5 + 0.010, "top_n=%d took %.1f ms vs baseline %.1f ms" % (n, dt * 1000, base * 1000)


@pytest.mark.parametrize("mode", ["full", "brief"])
def test_large_top_n_response_bytes_stay_bounded(synth, mode):
    small = synth.estimate_job_cost(**REPRO, top_n=5, mode=mode)
    big = synth.estimate_job_cost(**REPRO, top_n=MAX_TOP, mode=mode)
    b_small, b_big = _envelope_bytes(small), _envelope_bytes(big)
    per_row = 30000 if mode == "full" else 4000
    assert b_big <= b_small + per_row * (MAX_TOP - 5), (b_small, b_big)
    assert b_big <= (600_000 if mode == "full" else 120_000), b_big


def test_top_n_5_results_are_prefix_of_larger_top_n(synth):
    small = synth.estimate_job_cost(**REPRO, top_n=5)
    big = synth.estimate_job_cost(**REPRO, top_n=MAX_TOP)
    ids_small = [r["rate_id"] for r in small["results"]]
    ids_big = [r["rate_id"] for r in big["results"]]
    assert len(ids_small) == 5
    assert ids_big[:5] == ids_small
    assert [r["compute_subtotal_usd"] for r in big["results"][:5]] == [r["compute_subtotal_usd"] for r in small["results"]]
    assert "top_n_applied" not in small and "top_n_requested" not in small
    assert _stable(small["results"]) == _stable(big["results"][:5])


def test_repeated_calls_hash_the_feed_once(synth, monkeypatch):
    from core import quote
    synth.estimate_job_cost(**REPRO, top_n=5)
    data = synth.gpu_loader.load()
    rates = data.get("rates") or []
    calls = []
    orig = quote._sha

    def counting(obj):
        if obj is rates:
            calls.append(1)
        return orig(obj)
    monkeypatch.setattr(quote, "_sha", counting)
    for n in (5, 20, MAX_TOP):
        synth.estimate_job_cost(**REPRO, top_n=n)
    assert len(calls) <= 1, "feed rates were re-hashed %d times across repeated calls" % len(calls)


def test_shared_rows_are_walked_once_by_contract(synth, monkeypatch):
    from core import gpu_availability
    out = synth.estimate_job_cost(**REPRO, top_n=MAX_TOP)
    shared = sum(len(out.get(k) or []) for k in ("rentable_now", "unverified"))
    assert shared > 0, "fixture should split rows into rentable_now / unverified"
    calls = []
    orig = gpu_availability.annotate_last_known_window

    def spy(av, *a, **kw):
        calls.append(id(av))
        return orig(av, *a, **kw)
    monkeypatch.setattr(gpu_availability, "annotate_last_known_window", spy)
    synth.estimate_job_cost(**REPRO, top_n=MAX_TOP)
    repeats = len(calls) - len(set(calls))
    assert repeats == 0, "last-known stock was recomputed %d times on availability dicts already filled" % repeats


def test_feed_hash_cache_matches_uncached_hash(synth):
    from core import quote
    synth.estimate_job_cost(**REPRO, top_n=5)
    data = synth.gpu_loader.load()
    rates = data["rates"]
    quote._RATES_SHA_CACHE.clear()
    first = quote.feed_revision(data)["gpu_rates_sha256"]
    second = quote.feed_revision(data)["gpu_rates_sha256"]
    assert first == second == quote._sha(rates)
    changed = copy.deepcopy(rates)
    changed[0]["hourly_equiv_usd"] = 99.0
    assert quote._rates_sha(changed) == quote._sha(changed) != first
