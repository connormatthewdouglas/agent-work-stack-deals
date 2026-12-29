"""compare_gpu_prices carries the same unknown-stock recoverability split as the other price tools."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone

import jsonschema
import pytest

from core import compact_response, contract, cost_per_job, deals, owner_hold

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
GPU = "SynthGPU X1"
COUNTS = ("unknown_count", "unknown_recoverable_count", "unknown_unrecoverable_count")
NEW = COUNTS + ("unknown_count_basis",)


def _z(d):
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def _av(stock=True, age=1, regions=("US",), **kw):
    t = NOW - timedelta(hours=age)
    return {"origin": "scout", "in_stock": stock, "checked_at": _z(t),
            "status": "in stock" if stock is True else "out of stock" if stock is False else "unknown",
            "availability_expires_at": _z(t + timedelta(hours=8)),
            "available_regions": list(regions), **kw}


def _row(i, av=None, **kw):
    price = 1 + i / 1000
    r = {"advertiser": f"Synthetic Vendor {i}", "vendor": f"Synthetic Vendor {i}", "gpu": GPU, "vram_gb": 80,
         "tier": "On-demand", "interruptible": False, "price_usd": price, "hourly_equiv_usd": price,
         "unit": "hour", "billing_unit": "hourly", "min_gpus": 1, "gpu_count": 1,
         "source_url": f"https://example.test/{i}", "verified_at": _z(NOW - timedelta(hours=1))}
    if av is not None:
        r["availability"] = copy.deepcopy(av)
    r.update(kw)
    return r


def _feed(rows, held=None):
    return {"feed_updated_at": _z(NOW), "rates": rows, "held_stale": held or []}


def _stale():
    return {"availability_stale": True, "in_stock": None, "checked_at": _z(NOW - timedelta(hours=12)),
            "available_regions": ["US"]}


def _mixed():
    return [
        _row(0, _av(True)),
        _row(1, _av(False)),
        _row(2, _av(True, age=12)),          # expires at call time: recoverable
        _row(3, _stale()),                    # explicitly stale: recoverable
        _row(4),                              # no signal
        _row(5, _av(None, availability_reason="no_source")),
        _row(6, _av(True, basis="vendor_static_label")),
        _row(7, {"in_stock": False}),         # no check time: not a firm observation
    ]


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    holds = tmp_path / "owner_hold.json"
    holds.write_text(json.dumps({"vendors": ["Synthetic Paused"]}), encoding="utf-8")
    monkeypatch.setattr(owner_hold, "CONFIG", holds)
    monkeypatch.setenv("LW_AVAIL_NOW", _z(NOW))


def _cmp(data, **kw):
    args = dict(limit=25, on_demand_only=True, now=NOW)
    args.update(kw)
    return deals.compare_gpu_prices(copy.deepcopy(data), args.pop("gpu", GPU), **args)


def _split(out):
    return tuple(out[k] for k in COUNTS)


def _size(x):
    return len(json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


MODES = [("brief", False), ("full", False), ("brief", True), ("full", True)]


def _view(raw, mode, compact):
    out = contract.finalize("compare_gpu_prices", copy.deepcopy(raw), mode)
    return compact_response.apply_compact("compare_gpu_prices", out) if compact else out


@pytest.mark.parametrize("mode,compact", MODES)
def test_split_is_in_every_mode_and_validates(mode, compact):
    out = _view(_cmp(_feed(_mixed())), mode, compact)
    assert _split(out) == (6, 2, 4)
    assert out["unknown_recoverable_count"] + out["unknown_unrecoverable_count"] == out["unknown_count"]
    assert out["unknown_count_basis"] == "compare_ranked_before_limit"
    assert "unknown_counts_null_reason" not in out
    assert "_p116_rows" not in out
    jsonschema.Draft202012Validator(contract.output_schema("compare_gpu_prices")).validate(out)
    for row in out["results"]:
        assert not set(NEW) & set(row)


def test_same_population_matches_find_available_gpus_and_estimate_job_cost():
    data = _feed(_mixed())
    c = _cmp(data)
    f = deals.find_available_gpus(copy.deepcopy(data), GPU, now=NOW)
    e = cost_per_job.estimate_job_cost(copy.deepcopy(data), GPU, job_hours=8, now=NOW)
    assert _split(c) == (f["unknown_total"], f["unknown_recoverable_count"], f["unknown_unrecoverable_count"])
    assert _split(c) == _split(e)


def test_uses_the_shared_estimator_counter(monkeypatch):
    calls = []
    shared = cost_per_job._unknown_stock_counts

    def spy(rows, cons, now):
        calls.append((len(rows), now))
        return shared(rows, cons, now)

    monkeypatch.setattr(cost_per_job, "_unknown_stock_counts", spy)
    assert _split(_cmp(_feed(_mixed()), limit=1)) == (6, 2, 4)
    assert calls == [(8, NOW)]


def test_known_stock_is_a_real_zero():
    out = _cmp(_feed([_row(0, _av(True)), _row(1, _av(False))]))
    assert _split(out) == (0, 0, 0)
    assert all(type(out[k]) is int for k in COUNTS)


@pytest.mark.parametrize("limit", [1, 3, 25])
def test_counts_cover_every_ranked_row_before_limit(limit):
    out = _cmp(_feed(_mixed()), limit=limit)
    assert out["total"] == 8
    assert _split(out) == (6, 2, 4)


def test_population_differs_explicitly_from_find_available_gpus():
    rows = _mixed() + [
        _row(20, _stale(), advertiser="Synthetic Paused", vendor="Synthetic Paused"),
        _row(21, _stale(), verified_at=_z(NOW - timedelta(hours=300))),
        _row(22, _stale(), billing_unit="per_second", price_per_second_usd=0.001),
    ]
    held = [{"vendor": "Synthetic Held", "records": [_row(30)]}]
    data = _feed(rows, held)
    c = _cmp(data)
    f = deals.find_available_gpus(copy.deepcopy(data), GPU, now=NOW)
    assert c["total"] == 8
    assert _split(c) == (6, 2, 4)
    assert c["unknown_count_basis"] == "compare_ranked_before_limit"
    assert f["unknown_total"] > c["unknown_count"]
    assert f["unknown_recoverable_count"] >= 4  # two stale ranked rows, one old price, one held_stale
    relaxed = _cmp(data, max_data_age_hours=400)
    assert relaxed["total"] == 9
    assert _split(relaxed) == (7, 3, 4)


@pytest.mark.parametrize("excluded", [
    {"gpu": "SynthOther Y2"},
    {"vram_gb": 40},
    {"hourly_equiv_usd": None},
    {"tier": "Spot", "interruptible": True},
    {"tier": "24-month commitment"},
    {"min_gpus": 8, "gpu_count": 8},
    {"availability": _av(None, regions=("EU",))},
    {"verified_at": _z(NOW - timedelta(hours=40))},
])
def test_rows_removed_by_filters_are_not_counted(excluded):
    base = [_row(0, _av(True)), _row(1, _stale())]
    extra = _row(2, None)
    extra.update(copy.deepcopy(excluded))
    args = dict(gpu=GPU + " 80GB", region="US", max_data_age_hours=24)
    plain = _cmp(_feed(base), **args)
    out = _cmp(_feed(base + [extra]), **args)
    assert out["total"] == plain["total"] == 2
    assert _split(out) == _split(plain) == (1, 1, 0)


def test_relaxed_filters_include_the_rows_they_admit():
    data = _feed([_row(0, _av(True)),
                  _row(1, _stale(), tier="Spot", interruptible=True),
                  _row(2, None, tier="24-month commitment"),
                  _row(3, None, min_gpus=8, gpu_count=8)])
    assert _split(_cmp(data)) == (0, 0, 0)
    assert _split(_cmp(data, on_demand_only=False)) == (1, 1, 0)
    assert _split(_cmp(data, include_reserved=True, on_demand_only=False)) == (2, 1, 1)
    assert _split(_cmp(data, term="reserved")) == (1, 0, 1)
    assert _split(_cmp(data, gpus=8)) == (1, 0, 1)


def test_usable_memory_filter_applies_before_counting():
    def keep_first(rows):
        return {"matched": rows[:1], "below": rows[1:], "unknown": [], "note": "synthetic"}
    assert _split(_cmp(_feed(_mixed()), usable_filter=keep_first)) == (0, 0, 0)


def test_unresolved_region_is_unrecoverable_and_excluded_region_is_not_counted():
    unresolved_stale = _stale()
    unresolved_stale["available_regions"] = []
    data = _feed([_row(0, _av(True)), _row(1, _av(True, regions=())),
                  _row(2, unresolved_stale)])
    data["rates"].append(_row(3, None, availability=_av(None, regions=("EU",))))
    assert _split(_cmp(data)) == (2, 1, 1)
    assert _split(_cmp(data, region="US")) == (2, 0, 2)


@pytest.mark.parametrize("case", ["term", "stale", "owner", "memory"])
def test_empty_ranked_population_is_zero_on_the_stated_basis(case):
    rows = _mixed()
    args = {}
    if case == "term":
        args["term"] = "reserved"
    elif case == "stale":
        for r in rows:
            r["verified_at"] = _z(NOW - timedelta(hours=300))
    elif case == "owner":
        for r in rows:
            r["advertiser"] = r["vendor"] = "Synthetic Paused"
    else:
        args["usable_filter"] = lambda rs: {"matched": [], "below": rs, "unknown": [], "note": "synthetic"}
    out = _cmp(_feed(rows), **args)
    assert out["total"] == 0
    assert _split(out) == (0, 0, 0)
    assert out["unknown_count_basis"] == "compare_ranked_before_limit"


@pytest.mark.parametrize("mode,compact", MODES)
def test_counting_failure_is_null_with_a_reason(monkeypatch, mode, compact):
    def fail(*a, **kw):
        raise ValueError("cannot classify")
    monkeypatch.setattr(cost_per_job, "_unknown_stock_counts", fail)
    raw = _cmp(_feed(_mixed()))
    out = _view(raw, mode, compact)
    assert out["ok"] is True and out["results"]
    assert _split(out) == (None, None, None)
    assert out["unknown_counts_null_reason"] == "unknown_counts_unavailable"
    jsonschema.Draft202012Validator(contract.output_schema("compare_gpu_prices")).validate(out)


def test_missing_ranked_population_is_null():
    out = deals._compare_unknown_counts({"total": 3, "results": [{}]}, NOW)
    assert _split(out) == (None, None, None)
    assert out["unknown_counts_null_reason"] == "unknown_counts_unavailable"


def _large(n=1000):
    template = _mixed()
    rows = []
    for i in range(n):
        r = _row(i, template[i % len(template)].get("availability"))
        rows.append(r)
    return _feed(rows)


@pytest.mark.parametrize("n", [8, 400])
def test_brief_growth_is_small_fixed_and_caps_hold(monkeypatch, n):
    data = _large(n)
    with monkeypatch.context() as m:
        m.setattr(deals, "_compare_unknown_counts", lambda out, now: {})
        old = _cmp(data, limit=8)
    new = _cmp(data, limit=8)
    expected = [0, 0, 0]
    pattern = [(0, 0, 0), (0, 0, 0), (1, 1, 0), (1, 1, 0),
               (1, 0, 1), (1, 0, 1), (1, 0, 1), (1, 0, 1)]
    for i in range(n):
        expected = [a + b for a, b in zip(expected, pattern[i % 8])]
    assert _split(new) == tuple(expected)
    assert {k: v for k, v in new.items() if k not in NEW} == old

    for mode, compact in MODES:
        before, after = _view(old, mode, compact), _view(new, mode, compact)
        assert set(after) - set(before) == set(NEW)
        for k in NEW:
            assert after[k] == new[k]
        for k in COUNTS:
            assert type(after[k]) is int
        added = _size({k: after[k] for k in NEW}) - 1
        growth = _size(after) - _size(before)
        assert growth < 200, (mode, compact, growth)
        if not compact:
            assert growth == added
            assert {k: v for k, v in after.items() if k not in NEW} == before
        if compact:
            assert _size(after) < 12000
        if mode == "brief" and not compact:
            stripped = copy.deepcopy(after)
            for row in stripped["results"]:
                for k in contract.BRIEF_BUDGET_KEYS:
                    row.pop(k, None)
            allowed = len(json.dumps(after)) - len(json.dumps(stripped))
            assert allowed <= 2700
        print(f"n={n} mode={mode} compact={compact}: {_size(before)} -> {_size(after)} (+{growth} B)")


@pytest.fixture
def srv(monkeypatch):
    from mcp_server import server
    data = _feed(_mixed())

    def use(d):
        monkeypatch.setattr(server.gpu_loader, "load", lambda: copy.deepcopy(d))
        return server

    monkeypatch.setattr(server.history_loader, "load", lambda: {"series": [], "changes": []})
    return use(data), use


@pytest.mark.parametrize("mode,compact", MODES)
def test_mcp_server_returns_counts_and_leaves_errors_unchanged(srv, mode, compact):
    server, use = srv
    out = server.compare_gpu_prices(gpu=GPU, limit=1, mode=mode, compact=compact)
    assert out["ok"] is True
    assert _split(out) == (6, 2, 4)
    assert out["unknown_count_basis"] == "compare_ranked_before_limit"
    err = server.compare_gpu_prices(gpu="NoSuchSyntheticModel", mode=mode, compact=compact)
    assert err["ok"] is False
    assert not set(NEW) & set(err)
    use(_feed([_row(0, _stale(), tier="Spot", interruptible=True)]))
    fallback = server.compare_gpu_prices(gpu=GPU, mode=mode, compact=compact)
    assert fallback["ok"] is True and fallback.get("on_demand_fallback")
    assert _split(fallback) == (1, 1, 0)

def test_thousand_row_feed_keeps_brief_count_fields_bounded():
    out = _view(_cmp(_large(1000), limit=10), "brief", False)
    assert out["total"] == 1000
    assert _split(out) == (750, 250, 500)
    assert _size({k: out[k] for k in NEW}) - 1 < 200
    assert _size(compact_response.apply_compact("compare_gpu_prices", out)) < 12000
