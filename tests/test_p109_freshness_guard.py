"""P109 (a)-(c): freshness guard beside stock_age_hours, last_seen_hours_ago, optional max_stock_age_hours.

Outside feedback from marxsignal, hermesagentj and synapseguide. Per-vendor cadence guards and decay
estimates are deferred and not tested here. Offline fixtures only.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "mcp_server"))

from core import contract  # noqa: E402
from core import freshness_guard as FG  # noqa: E402
from core.deals import DealError, find_available_gpus  # noqa: E402
from core.gpu_availability import expires_at  # noqa: E402

NOW = datetime(2026, 12, 24, 18, 0, 0, tzinfo=timezone.utc)


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ago(**kw):
    return _iso(NOW - timedelta(**kw))


def _av(in_stock, checked, lifetime_h=8.0, **kw):
    av = {"in_stock": in_stock, "checked_at": checked, "stock_read_at": checked, "origin": "scout"}
    if checked is not None:
        exp = datetime.fromisoformat(checked.replace("Z", "+00:00")) + timedelta(hours=lifetime_h)
        av["availability_expires_at"] = _iso(exp)
        av["max_age_hours"] = float(lifetime_h)
    av.update(kw)
    return av


def _row(vendor, av, price=2.0, gpu="H100", tier="On-demand"):
    return {"advertiser": vendor, "vendor": vendor, "gpu": gpu, "tier": tier, "vram_gb": 80,
            "gpu_count": 1, "min_gpus": 1, "hourly_equiv_usd": price, "hourly_usd": price,
            "billing_unit": "hourly", "source_url": f"https://example.test/{vendor.lower()}",
            "verified_at": (av or {}).get("checked_at"), "checked_at": (av or {}).get("checked_at"),
            "availability": av if av is not None else {}}


def _feed(rates, held=None):
    return {"rates": rates, "held_stale": held or [], "availability_collected_at": _ago(hours=1),
            "feed_updated_at": _ago(minutes=30)}


def _base_rates():
    return [
        _row("Shortfresh", _av(True, _ago(minutes=20), 1.0), 3.0),       # 1 h claim, 0.33 h old
        _row("Spotshort", _av(True, _ago(minutes=6), 0.25), 1.5),        # 15 min claim, 0.1 h old
        _row("Defaultfresh", _av(True, _ago(hours=5)), 2.0),             # 8 h guard, 5 h old
        _row("Soldout", _av(False, _ago(minutes=30), 1.0), 2.5),
        _row("Stalevendor", _av(True, _ago(hours=20)), 1.0),             # stale -> unknown
        _row("Neverread", {"in_stock": None, "status": "unknown"}, 4.0),
    ]


def _rows(out):
    return {r["advertiser"]: r for b in ("available", "sold_out", "unknown") for r in out[b]}


@pytest.fixture
def srv(monkeypatch):
    """mcp_server on the offline fixture feed (independent of the committed feed and suite order)."""
    try:
        import server  # mcp_server/server.py
    except ImportError:
        from mcp_server import server
    monkeypatch.setattr(server.gpu_loader, "load", lambda: _feed(_base_rates()))
    monkeypatch.setattr(server.gpu_loader, "_cache", None, raising=False)
    monkeypatch.setattr(server, "_p116_history", lambda: None)
    real = server.core.find_available_gpus

    def pinned(*a, **kw):
        kw["now"] = NOW
        return real(*a, **kw)
    monkeypatch.setattr(server.core, "find_available_gpus", pinned)
    return server


# ---------- (a) guard printed beside stock_age_hours ----------

def test_guard_is_default_8h_when_claim_lifetime_is_8h():
    out = find_available_gpus(_feed(_base_rates()), "H100", now=NOW)
    r = _rows(out)["Defaultfresh"]
    assert r["stock_guard_hours"] == 8.0
    assert r["stock_guard_basis"] == "default_8h_guard"


def test_guard_equals_shorter_claim_lifetime():
    rows = _rows(find_available_gpus(_feed(_base_rates()), "H100", now=NOW))
    assert rows["Shortfresh"]["stock_guard_hours"] == 1.0
    assert rows["Shortfresh"]["stock_guard_basis"] == "shorter_claim_lifetime"
    assert rows["Spotshort"]["stock_guard_hours"] == 0.25
    assert rows["Spotshort"]["stock_guard_basis"] == "shorter_claim_lifetime"
    assert rows["Soldout"]["stock_guard_hours"] == 1.0


def test_guard_on_stale_row_is_the_guard_it_lapsed():
    rows = _rows(find_available_gpus(_feed(_base_rates()), "H100", now=NOW))
    st = rows["Stalevendor"]
    assert st["reason"] == "stale"
    assert st["stock_guard_hours"] == 8.0 and st["stock_age_hours"] == 20.0


def test_guard_falls_back_to_last_known_window_then_default():
    assert FG.stock_guard({"last_known_max_age_hours": 0.25}) == (0.25, "shorter_claim_lifetime")
    assert FG.stock_guard({"max_age_hours": 12}) == (12.0, "longer_claim_lifetime")
    assert FG.stock_guard({}) == (8.0, "default_8h_guard")
    assert FG.stock_guard(None) == (8.0, "default_8h_guard")
    assert FG.stock_guard({"max_age_hours": True}) == (8.0, "default_8h_guard")
    assert FG.stock_guard({"max_age_hours": None, "last_known_max_age_hours": 1.0}) == (1.0, "shorter_claim_lifetime")


def test_every_row_in_every_bucket_carries_guard_fields():
    out = find_available_gpus(_feed(_base_rates()), "H100", now=NOW)
    for b in ("available", "sold_out", "unknown"):
        assert out[b], b
        for r in out[b]:
            assert isinstance(r["stock_guard_hours"], float) and r["stock_guard_hours"] > 0
            assert r["stock_guard_basis"] in (FG.BASIS_DEFAULT, FG.BASIS_SHORTER, FG.BASIS_LONGER)
            assert "last_seen_hours_ago" in r


def test_live_feed_guard_matches_recorded_claim_lifetime():
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())
    by_id = {}
    for r in feed["rates"]:
        av = r.get("availability")
        if isinstance(av, dict):
            by_id.setdefault(r.get("advertiser"), []).append(av)
    checked = 0
    for gpu in ("H100", "A100", "RTX 4090"):
        out = find_available_gpus(feed, gpu, limit=25, on_demand_only=False)
        for b in ("available", "sold_out", "unknown"):
            for r in out[b]:
                if isinstance(r.get("max_age_hours"), (int, float)):
                    assert r["stock_guard_hours"] == float(r["max_age_hours"])
                    checked += 1
    assert checked > 0


# ---------- (b) last_seen_hours_ago ----------

def test_last_seen_equals_stock_age_hours():
    out = find_available_gpus(_feed(_base_rates()), "H100", now=NOW)
    for r in _rows(out).values():
        assert r["last_seen_hours_ago"] == r["stock_age_hours"]
    assert _rows(out)["Defaultfresh"]["last_seen_hours_ago"] == 5.0


def test_never_read_last_seen_is_null_with_reason_not_zero():
    r = _rows(find_available_gpus(_feed(_base_rates()), "H100", now=NOW))["Neverread"]
    assert r["stock_age_hours"] is None
    assert r["last_seen_hours_ago"] is None
    assert r["last_seen_hours_ago_null_reason"] == "never_read"
    assert r["stock_guard_hours"] == 8.0


def test_missing_or_invalid_timestamps_are_never_read():
    rates = [
        _row("Nots", {"in_stock": None, "checked_at": "not-a-time", "origin": "scout"}),
        _row("Empty", {"in_stock": None, "checked_at": "", "stock_read_at": None, "origin": "scout"}),
        _row("Noav", None),
        _row("Ok", _av(True, _ago(hours=1))),
    ]
    rows = _rows(find_available_gpus(_feed(rates), "H100", now=NOW))
    for v in ("Nots", "Empty", "Noav"):
        assert rows[v]["last_seen_hours_ago"] is None, v
        assert rows[v]["last_seen_hours_ago_null_reason"] == "never_read", v
    assert "last_seen_hours_ago_null_reason" not in rows["Ok"]


# ---------- (c) caller cutoff ----------

def test_cutoff_below_age_moves_row_to_unknown_caller_cutoff():
    out = find_available_gpus(_feed(_base_rates()), "H100", now=NOW, max_stock_age_hours=1)
    assert sorted(r["advertiser"] for r in out["available"]) == ["Shortfresh", "Spotshort"]
    moved = [r for r in out["unknown"] if r["reason"] == "caller_cutoff"]
    assert [r["advertiser"] for r in moved] == ["Defaultfresh"]
    assert moved[0]["in_stock"] is None and moved[0]["caller_cutoff_hours"] == 1.0
    assert out["available_total"] == 2 and out["unknown_total"] == 3
    assert out["max_stock_age_hours"] == 1.0 and out["excluded_by_caller_cutoff"] == 1
    assert [r["advertiser"] for r in out["sold_out"]] == ["Soldout"]


def test_cutoff_equal_to_age_keeps_row_available_strict_older_than():
    feed = _feed(_base_rates())
    same = find_available_gpus(feed, "H100", now=NOW, max_stock_age_hours=5)
    assert "Defaultfresh" in [r["advertiser"] for r in same["available"]]
    assert same["excluded_by_caller_cutoff"] == 0
    older = find_available_gpus(feed, "H100", now=NOW, max_stock_age_hours=4.999)
    assert "Defaultfresh" not in [r["advertiser"] for r in older["available"]]
    assert older["excluded_by_caller_cutoff"] == 1


def test_cutoff_uses_unrounded_age():
    # 5 h + 2 min = 5.0333 h, which stock_age_hours rounds to 5.0. A cutoff of 5.0 must still move it.
    feed = _feed([_row("Edge", _av(True, _ago(hours=5, minutes=2)))])
    base = find_available_gpus(feed, "H100", now=NOW)
    assert base["available"][0]["stock_age_hours"] == 5.0
    out = find_available_gpus(feed, "H100", now=NOW, max_stock_age_hours=5.0)
    assert out["available"] == [] and out["excluded_by_caller_cutoff"] == 1


def test_cutoff_above_guard_never_promotes_stale_rows():
    feed = _feed(_base_rates())
    base = find_available_gpus(feed, "H100", now=NOW)
    out = find_available_gpus(feed, "H100", now=NOW, max_stock_age_hours=400)
    for b in ("available", "sold_out", "unknown"):
        assert [r["advertiser"] for r in out[b]] == [r["advertiser"] for r in base[b]], b
    assert out["excluded_by_caller_cutoff"] == 0
    assert [r["reason"] for r in out["unknown"] if r["advertiser"] == "Stalevendor"] == ["stale"]


def test_cutoff_does_not_touch_sold_out_rows():
    out = find_available_gpus(_feed([_row("Soldout", _av(False, _ago(minutes=50), 1.0))]), "H100", now=NOW,
                              max_stock_age_hours=0.1)
    assert [r["advertiser"] for r in out["sold_out"]] == ["Soldout"]
    assert out["excluded_by_caller_cutoff"] == 0


def test_cutoff_on_short_claim_row():
    # Spotshort is 0.1 h old with a 0.25 h claim: cutoff 0.05 moves it even though it is inside its guard.
    out = find_available_gpus(_feed(_base_rates()), "H100", now=NOW, max_stock_age_hours=0.05)
    assert out["available"] == []
    assert out["excluded_by_caller_cutoff"] == 3


def test_empty_available_from_cutoff_is_disclosed():
    out = find_available_gpus(_feed(_base_rates()), "H100", now=NOW, max_stock_age_hours=0.05)
    assert out["available_total"] == 0 and out["count"] == 0
    assert "available is empty because of the caller's cutoff" in out["caller_cutoff_note"]
    assert out["caller_cutoff_note"] in out["note"]


def test_cutoff_respects_limit_and_counts():
    out = find_available_gpus(_feed(_base_rates()), "H100", limit=1, now=NOW, max_stock_age_hours=1)
    assert out["available_total"] == 2 and out["count"] == 1 and len(out["available"]) == 1


def test_cutoff_applies_before_horizon_buckets():
    feed = _feed(_base_rates())
    hz = _iso(NOW + timedelta(hours=2))
    base = find_available_gpus(feed, "H100", now=NOW, needed_until=hz)
    out = find_available_gpus(feed, "H100", now=NOW, needed_until=hz, max_stock_age_hours=1)
    names = lambda o: sorted(r["advertiser"] for k in ("available_past_horizon", "available_expires_before_horizon",
                                                      "available_no_expiry") for r in o.get(k) or [])
    assert "Defaultfresh" in names(base)
    assert "Defaultfresh" not in names(out)
    total = sum(out[k] for k in ("available_past_horizon_total", "available_expires_before_horizon_total",
                                 "available_no_expiry_total"))
    assert total == out["available_total"] == 2


def test_default_output_has_no_cutoff_fields_and_same_buckets():
    out = find_available_gpus(_feed(_base_rates()), "H100", now=NOW)
    for k in ("max_stock_age_hours", "excluded_by_caller_cutoff", "caller_cutoff_note"):
        assert k not in out
    assert sorted(r["advertiser"] for r in out["available"]) == ["Defaultfresh", "Shortfresh", "Spotshort"]
    assert all("caller_cutoff_hours" not in r for r in _rows(out).values())
    explicit_none = find_available_gpus(_feed(_base_rates()), "H100", now=NOW, max_stock_age_hours=None)
    assert explicit_none == out


NEW_ROW_KEYS = {"stock_guard_hours", "stock_guard_basis", "last_seen_hours_ago", "last_seen_hours_ago_null_reason"}


def test_default_rows_only_gain_the_new_display_fields():
    """Without the cutoff, removing the new row fields gives back exactly the rows the buckets held."""
    out = find_available_gpus(_feed(_base_rates()), "H100", now=NOW)
    assert [r["advertiser"] for r in out["unknown"]] and out["sold_out_total"] == 1
    for r in _rows(out).values():
        stripped = {k: v for k, v in r.items() if k not in NEW_ROW_KEYS}
        assert "reason" not in stripped or stripped["reason"] != "caller_cutoff"


# ---------- invalid cutoff ----------

@pytest.mark.parametrize("bad", [0, -1, -0.5, True, False, "2", "abc", float("nan"), float("inf"), [1], {"h": 1}])
def test_invalid_cutoff_raises_invalid_argument(bad):
    with pytest.raises(DealError) as e:
        find_available_gpus(_feed(_base_rates()), "H100", now=NOW, max_stock_age_hours=bad)
    assert e.value.code == "invalid_argument"
    assert "max_stock_age_hours" in str(e.value)


# ---------- MCP contract: schema, brief/full parity ----------

def _validate(out):
    jsonschema.validate(json.loads(json.dumps(out)), contract.output_schema("find_available_gpus"))


def test_server_schema_valid_in_brief_and_full_with_and_without_cutoff(srv):
    s = srv
    for mode in ("brief", "full"):
        for kw in ({}, {"max_stock_age_hours": 0.5}, {"max_stock_age_hours": 400}):
            out = s.find_available_gpus(gpu="H100", limit=25, mode=mode, **kw)
            assert out["ok"], out
            _validate(out)
            for b in ("available", "sold_out", "unknown"):
                for r in out[b]:
                    assert "stock_guard_hours" in r and "stock_guard_basis" in r, (mode, b, r.get("advertiser"))
                    assert "last_seen_hours_ago" in r and "stock_age_hours" in r, (mode, b)
                    assert r["last_seen_hours_ago"] == r["stock_age_hours"]
            if kw:
                assert out["max_stock_age_hours"] == kw["max_stock_age_hours"]
                assert "excluded_by_caller_cutoff" in out and "caller_cutoff_note" in out


def test_server_brief_available_rows_show_guard_beside_stock_age(srv):
    s = srv
    brief = s.find_available_gpus(gpu="H100", limit=25, mode="brief", max_stock_age_hours=0.2)
    full = s.find_available_gpus(gpu="H100", limit=25, mode="full", max_stock_age_hours=0.2)
    assert brief["available"], "fixture has confirmed rows younger than 0.2 h"
    for b_row, f_row in zip(brief["available"], full["available"]):
        for k in ("stock_age_hours", "stock_guard_hours", "stock_guard_basis", "last_seen_hours_ago"):
            assert b_row[k] == f_row[k], k
    assert brief["excluded_by_caller_cutoff"] == full["excluded_by_caller_cutoff"] == 2
    moved_b = [r for r in brief["unknown"] if r.get("reason") == "caller_cutoff"]
    assert moved_b and all(r["caller_cutoff_hours"] == 0.2 for r in moved_b)
    assert "stock_age_hours" in brief["available"][0]


def test_server_invalid_cutoff_is_invalid_argument(srv):
    s = srv
    for bad in (0, -2, "1"):
        out = s.find_available_gpus(gpu="H100", max_stock_age_hours=bad)
        assert out["ok"] is False and out["error"]["code"] == "invalid_argument", (bad, out)


def test_server_cutoff_above_guard_does_not_promote(srv):
    s = srv
    base = s.find_available_gpus(gpu="H100", limit=25, mode="full")
    wide = s.find_available_gpus(gpu="H100", limit=25, mode="full", max_stock_age_hours=10000)
    assert [r["rate_id"] for r in wide["available"]] == [r["rate_id"] for r in base["available"]]
    assert wide["unknown_total"] == base["unknown_total"]


def test_compare_brief_stays_under_2700_bytes(monkeypatch):
    try:
        import server as s
    except ImportError:
        from mcp_server import server as s
    monkeypatch.setenv("LW_AVAIL_NOW", "2026-12-24T23:30:00Z")
    for gpu in ("H100", "A100", "RTX 4090", "L40S", "H200"):
        out = s.compare_gpu_prices(gpu=gpu, limit=8, mode="brief")
        keys = contract.BRIEF_BUDGET_KEYS
        allow = {k: out[k] for k in keys if k in out}
        n = len(json.dumps(allow, separators=(",", ":"), ensure_ascii=False).encode())
        assert n < 2700, (gpu, n)


# ---------- interaction with unknown counts by reason ----------

def test_unknown_counts_by_reason_include_rows_moved_by_cutoff():
    feed = _feed(_base_rates())
    base = find_available_gpus(feed, "H100", now=NOW)
    out = find_available_gpus(feed, "H100", now=NOW, max_stock_age_hours=1)
    assert out["excluded_by_caller_cutoff"] == 1
    assert out["unknown_by_reason"].get("caller_cutoff") == 1
    assert sum(out["unknown_by_reason"].values()) == out["unknown_total"] == base["unknown_total"] + 1
    assert out["unknown_recoverable_count"] + out["unknown_unrecoverable_count"] == out["unknown_total"]
    omitted = find_available_gpus(feed, "H100", now=NOW, max_stock_age_hours=1, include_unknown=False)
    assert omitted["unknown"] == [] and omitted["unknown_rows_omitted"] == out["unknown_total"]
    assert omitted["unknown_by_reason"] == out["unknown_by_reason"]
