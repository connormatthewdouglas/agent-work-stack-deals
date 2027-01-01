"""Typed empty-outcome envelope, per-row can_use_now, unknown_class alias and row_key on the GPU price tools.

Self-contained: every case builds its own synthetic feed (fixed clock) and points the loaders at temp files.
"""
from __future__ import annotations

import asyncio
import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import pytest as _isolation_pytest


@_isolation_pytest.fixture(autouse=True)
def _isolated_feed_loaders(monkeypatch):
    """Pin fresh loaders to the committed feeds; monkeypatch restores the previous ones afterwards."""
    from tests.feed_isolation import pin_committed_feeds
    pin_committed_feeds(monkeypatch)


from core import contract
from core import outcome_envelope as oe

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


_TEMPLATES = json.loads((Path(__file__).resolve().parent / "lium_ondemand_synthetic_templates.json").read_text(encoding="utf-8"))


def _row(template, vendor, gpu, form, price, stock):
    row = copy.deepcopy(_TEMPLATES[template])
    row.pop("tier_class", None)
    row["advertiser"] = vendor
    if "vendor" in row:
        row["vendor"] = vendor
    row["gpu"] = gpu
    row["form_factor"] = form
    for k in ("hourly_usd", "price_usd", "hourly_equiv_usd"):
        if k in row or k != "price_usd":
            row[k] = price
    fresh = _iso(NOW - timedelta(hours=1))
    for k in ("verified_at", "checked_at", "price_check_at", "last_verified", "stock_check_at", "last_attempt_at",
              "last_usable_read_at", "snapshot_at", "min_rentable_read_at", "stock_read_state_as_of"):
        if k in row:
            row[k] = fresh
    row["hold_after"] = _iso(NOW + timedelta(days=7))
    av = row.setdefault("availability", {})
    for reg in av.get("available_regions_detail") or []:
        if isinstance(reg, dict):
            for k in ("checked_at", "first_read_at", "second_read_at", "stock_read_at"):
                if isinstance(reg.get(k), str):
                    reg[k] = fresh
    if stock is True:
        av.update(status="available when checked", in_stock=True, last_known_in_stock=True, checked_at=fresh,
                  availability_expires_at=_iso(NOW + timedelta(hours=7)))
    elif stock is False:
        av.update(status="out of stock when checked", in_stock=False, last_known_in_stock=False, checked_at=fresh,
                  availability_expires_at=_iso(NOW + timedelta(hours=7)))
    elif stock == "stale":
        old = _iso(NOW - timedelta(hours=400))
        av.update(status="unknown (stale availability, last checked earlier)", in_stock=None, checked_at=old)
        for k in ("stock_read_at", "price_read_at", "last_known_at"):
            if k in av:
                av[k] = old
        av["availability_expires_at"] = _iso(NOW - timedelta(hours=392))
    else:
        av.update(status="unknown", in_stock=None, checked_at=None)
        for k in ("stock_read_at", "last_known_at", "availability_expires_at"):
            av.pop(k, None)
    for k in ("stock_read_at", "price_read_at", "last_known_at"):
        if stock in (True, False) and k in av:
            av[k] = fresh
    return row


BASE_RATES = [
    _row("FAM|Lium|Marketplace secure node", "Lium", "A100 PCIe", "PCIe", 1.10, True),
    _row("FAM|Lium|Marketplace secure node", "Lium", "A100 SXM", "SXM", 1.50, True),
    _row("Lambda|H100 SXM", "Lambda", "A100 SXM", "SXM", 1.30, False),
    _row("FAM|Lambda|On-demand instance (1x GPU)", "Lambda", "A100 PCIe", "PCIe", 0.90, None),
    _row("Verda (formerly DataCrunch)|H100 SXM", "Verda (formerly DataCrunch)", "A100 SXM", "SXM", 1.20, "stale"),
    _row("FAM|Vast.ai|None", "Vast.ai", "A100 SXM", "SXM", 1.05, True),
    _row("Civo|H100 SXM", "Civo", "A100 SXM", "SXM", 1.60, True),
]


def _feed(rates):
    data = copy.deepcopy(_TEMPLATES["_feed_top_level"])
    for k in ("feed_updated_at", "availability_collected_at", "newest_row_checked_at"):
        if k in data:
            data[k] = _iso(NOW)
    data["held_stale"] = []
    data["rates"] = rates
    return data




@pytest.fixture
def srv(tmp_path, monkeypatch):
    from mcp_server import server
    from core.deals import GpuChangesLoader, GpuHistoryLoader, GpuPricesLoader

    monkeypatch.setenv("LW_AVAIL_NOW", _iso(NOW))
    prices = tmp_path / "gpu-prices.json"
    prices.write_text(json.dumps(_feed(copy.deepcopy(BASE_RATES))), encoding="utf-8")
    monkeypatch.setenv("LANTERN_GPU_PRICES_FILE", str(prices))
    monkeypatch.setattr(server, "gpu_loader", GpuPricesLoader(file=str(prices)))
    root = Path(__file__).resolve().parents[1]
    hist = root / "api" / "v1" / "gpu-prices" / "history.json"
    changes = root / "api" / "v1" / "gpu-price-changes.json"
    if hist.exists():
        monkeypatch.setattr(server, "history_loader", GpuHistoryLoader(file=str(hist)))
    if changes.exists():
        monkeypatch.setattr(server, "changes_loader", GpuChangesLoader(file=str(changes)))
    server._test_prices_path = prices  # type: ignore[attr-defined]
    return server


def _size(x):
    return len(json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


# ---------------------------------------------------------------- typed empty-outcome envelope

def _check_envelope(tool, out):
    oc = out["outcome"]
    assert set(oc) >= {"ok", "source", "n", "reason"}, oc
    assert oc["ok"] is True
    assert oc["source"]["tool"] == tool
    assert isinstance(oc["source"]["query"], dict)
    assert isinstance(oc["n"], int) and oc["n"] >= 0
    assert oc["reason"] is None or oc["reason"] in oe.OUTCOME_REASONS
    return oc


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_non_empty_answers_carry_the_envelope(srv, mode):
    for tool, kw in (("compare_gpu_prices", {"gpu": "A100 SXM", "limit": 25}),
                     ("find_available_gpus", {"gpu": "A100 SXM", "limit": 25}),
                     ("estimate_job_cost", {"gpu_family": "A100 SXM", "job_hours": 4, "top_n": 25}),
                     ("get_price_changes", {}),
                     ("get_price_moves", {})):
        out = getattr(srv, tool)(**kw, mode=mode)
        assert out["ok"] is True, (tool, out)
        if mode == "brief":
            if tool == "compare_gpu_prices":
                _assert_brief_compare_unchanged(out)
            else:
                from tests.test_all_brief_unchanged import assert_brief_without_new_fields
                assert_brief_without_new_fields(out)
            continue
        if "outcome" not in out:
            from tests.test_all_brief_unchanged import unannotated_call
            base = unannotated_call(lambda t=tool, a=dict(kw): getattr(srv, t)(**a, mode=mode))
            assert _size(base) > 12000, tool
            assert _size(out) <= _size(base), tool
            continue
        oc = _check_envelope(tool, out)
        if oc["n"] > 0 and oc["reason"] is None:
            assert "positive_control" not in oc


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_empty_success_is_complete_empty_with_positive_control(srv, mode):
    out = srv.compare_gpu_prices(gpu="A100 SXM", min_usable_memory_gb=4000, mode=mode)
    assert out["ok"] is True and out["results"] == []
    if mode == "brief":
        _assert_brief_compare_unchanged(out)
        assert contract.is_error(out) is False
    elif "outcome" not in out:
        from tests.test_all_brief_unchanged import unannotated_call
        base = unannotated_call(lambda: srv.compare_gpu_prices(gpu="A100 SXM", min_usable_memory_gb=4000, mode=mode))
        assert _size(base) > 12000
        assert _size(out) <= _size(base)
        assert contract.is_error(out) is False
    else:
        oc = _check_envelope("compare_gpu_prices", out)
        assert oc["n"] == 0 and oc["reason"] == "complete_empty"
        assert oc["positive_control"]["passed"] is True
        assert oc["source"]["query"]["gpu"] == "A100 SXM"
        assert contract.is_error(out) is False


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_unknown_model_is_not_found_error_with_typed_outcome(srv, mode):
    for tool, kw in (("compare_gpu_prices", {"gpu": "NoSuchGPU"}),
                     ("find_available_gpus", {"gpu": "NoSuchGPU"}),
                     ("estimate_job_cost", {"gpu_family": "NoSuchGPU", "job_hours": 4})):
        out = getattr(srv, tool)(**kw, mode=mode)
        assert out["ok"] is False and {"ok", "error"} <= set(out) <= {"ok", "error", "outcome"}
        assert out["error"]["code"] == "not_found"
        assert contract.is_error(out) is True
        oc = oe.error_outcome(tool, out["error"]["code"], kw)
        assert oc["ok"] is False and oc["n"] == 0 and oc["reason"] == "not_found"
        assert set(oc) >= {"ok", "source", "n", "reason"}


def test_transport_failure_is_an_error_classified_transport_error(srv, tmp_path, monkeypatch):
    from core.deals import GpuPricesLoader
    monkeypatch.setenv("LANTERN_GPU_PRICES_FILE", str(tmp_path / "missing.json"))
    monkeypatch.setattr(srv, "gpu_loader", GpuPricesLoader(file=str(tmp_path / "missing.json")))
    for tool, kw in (("compare_gpu_prices", {"gpu": "A100 SXM"}), ("find_available_gpus", {"gpu": "A100 SXM"}),
                     ("estimate_job_cost", {"gpu_family": "A100 SXM", "job_hours": 4})):
        out = getattr(srv, tool)(**kw)
        assert out["ok"] is False and out["error"]["code"] == "feed_unavailable", out
        assert contract.is_error(out) is True
        assert oe.error_outcome(tool, out["error"]["code"])["reason"] == "transport_error"


def test_credential_errors_are_mcp_errors_with_machine_readable_code():
    for code in ("unauthorized", "forbidden", "auth_error"):
        oc = oe.error_outcome("compare_gpu_prices", code)
        assert oc["reason"] == "auth_error" and oc["error_code"] == code and oc["ok"] is False
    env = contract.error("feed_unavailable", "x")
    assert contract.is_error(env) is True
    assert oe.error_outcome("compare_gpu_prices", "something_else")["reason"] == "unknown_cause"


def test_truncated_when_rows_are_left_off(srv):
    out = srv.compare_gpu_prices(gpu="A100 SXM", limit=1, mode="full")
    assert out["total"] > out["count"]
    if "outcome" not in out:
        from tests.test_all_brief_unchanged import unannotated_call
        base = unannotated_call(lambda: srv.compare_gpu_prices(gpu="A100 SXM", limit=1, mode="full"))
        assert _size(base) > 12000
        assert _size(out) <= _size(base)
    else:
        oc = _check_envelope("compare_gpu_prices", out)
        assert oc["reason"] == "truncated"
    ch = srv.get_price_changes(limit=1, mode="full")
    if ch.get("ok") and ch.get("total", 0) > 1:
        if "outcome" not in ch:
            from tests.test_all_brief_unchanged import unannotated_call
            base = unannotated_call(lambda: srv.get_price_changes(limit=1, mode="full"))
            assert _size(base) > 12000
            assert _size(ch) <= _size(base)
        else:
            assert ch["outcome"]["reason"] == "truncated"


def test_renamed_required_argument_blames_the_call_not_the_data(srv):
    bad = contract.check_args(srv.compare_gpu_prices, {"gpu_model": "A100 SXM"})
    assert bad is not None and bad["ok"] is False
    assert bad["error"]["code"] == "invalid_argument"
    assert contract.is_error(bad) is True


def test_positive_control_query_returns_rows(srv):
    out = srv.compare_gpu_prices(gpu="A100 SXM", limit=25, mode="full")
    assert out["ok"]
    if "outcome" not in out:
        from tests.test_all_brief_unchanged import unannotated_call
        base = unannotated_call(lambda: srv.compare_gpu_prices(gpu="A100 SXM", limit=25, mode="full"))
        assert _size(base) > 12000
        assert _size(out) <= _size(base)
    else:
        assert out["outcome"]["n"] > 0


# ---------------------------------------------------------------- can_use_now

def test_can_use_now_rules():
    assert oe.can_use_now({"in_stock": True, "stock_read_state": "read"}) == (True, "confirmed_fresh_in_stock")
    assert oe.can_use_now({"in_stock": False, "stock_read_state": "read"}) == (False, "confirmed_sold_out")
    assert oe.can_use_now({"in_stock": None, "stock_read_state": "never_read"}) == (None, "stock_never_read")
    assert oe.can_use_now({"in_stock": None, "stock_read_state": "read_expired"}) == (None, "stock_read_expired")
    assert oe.can_use_now({"in_stock": True, "stock_read_state": "read_expired"}) == (None, "stock_read_expired")
    assert oe.can_use_now({"stock_read_state": "read"}) == (None, "stock_unknown")
    assert oe.can_use_now({"in_stock": True, "stock_read_state": "read", "provider_outage_ref": "X|Y"})[0] is False
    assert oe.can_use_now({"in_stock": True, "stock_read_state": "read",
                           "eligibility": {"eligible": False, "unmet": [{"constraint": "region"}]}}) == (False, "not_eligible")
    # a tier-filter mismatch alone is not a firm no
    assert oe.can_use_now({"in_stock": True, "stock_read_state": "read",
                           "eligibility": {"eligible": False, "unmet": [{"constraint": "tiers"}]}})[0] is True
    assert oe.can_use_now({})[0] is None


def _assert_brief_compare_unchanged(out):
    from tests.test_brief_compare_unchanged import CASES, _nested_fields

    assert out["ok"] is True and out["mode"] == "brief"
    assert "outcome" not in out and "brief_fields_omitted" not in out
    assert not _nested_fields(out)
    # The recorded previous brief compare key sets.
    previous_key_sets = {tuple(c["keys"]) for c in CASES}
    assert tuple(out) in previous_key_sets, list(out)


def _assert_brief_omission(out, *lists):
    from tests.test_all_brief_unchanged import assert_brief_without_new_fields
    assert_brief_without_new_fields(out)


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_can_use_now_on_rows_never_false_for_unknown(srv, mode):
    f = srv.find_available_gpus(gpu="A100 SXM", limit=25, mode=mode)
    assert f["ok"]
    if mode == "brief":
        assert f["unknown"], "fixture should produce unknown rows"
        assert f["available"] and f["sold_out"]
        _assert_brief_omission(f, "available", "sold_out", "unknown", "excluded_min_gpus")
        c = srv.compare_gpu_prices(gpu="A100 SXM", limit=25, mode=mode)
        assert c["results"]
        _assert_brief_compare_unchanged(c)
        e = srv.estimate_job_cost(gpu_family="A100 SXM", job_hours=4, top_n=25, mode="full")
        from tests.test_all_brief_unchanged import unannotated_call
        base = unannotated_call(lambda: srv.estimate_job_cost(gpu_family="A100 SXM", job_hours=4, top_n=25, mode="full"))
        if _size(base) > 12000:
            assert _size(e) <= _size(base)
            for r in e["results"]:
                assert "can_use_now" not in r
        else:
            for r in e["results"]:
                assert "can_use_now" in r and r["can_use_now_reason"] in oe.CAN_USE_NOW_REASONS
                if r.get("in_stock") is None:
                    assert r["can_use_now"] is not True
            by_vendor = {r["vendor"]: r for r in e["results"]}
            if "Gamma GPU" in by_vendor:
                assert by_vendor["Gamma GPU"]["can_use_now"] is None
        return
    from tests.test_all_brief_unchanged import unannotated_call
    base_find = unannotated_call(lambda: srv.find_available_gpus(gpu="A100 SXM", limit=25, mode=mode))
    if _size(base_find) > 12000:
        assert _size(f) <= _size(base_find)
        for r in f["available"] + f["sold_out"] + f["unknown"]:
            assert "can_use_now" not in r
        c = srv.compare_gpu_prices(gpu="A100 SXM", limit=25, mode=mode)
        base_c = unannotated_call(lambda: srv.compare_gpu_prices(gpu="A100 SXM", limit=25, mode=mode))
        if _size(base_c) > 12000:
            assert _size(c) <= _size(base_c)
            for r in c["results"]:
                assert "can_use_now" not in r
        e = srv.estimate_job_cost(gpu_family="A100 SXM", job_hours=4, top_n=25, mode="full")
        base_e = unannotated_call(lambda: srv.estimate_job_cost(gpu_family="A100 SXM", job_hours=4, top_n=25, mode="full"))
        if _size(base_e) > 12000:
            assert _size(e) <= _size(base_e)
            for r in e["results"]:
                assert "can_use_now" not in r
        return
    for r in f["available"]:
        assert r["can_use_now"] is True and r["can_use_now_reason"] == "confirmed_fresh_in_stock"
    for r in f["sold_out"]:
        assert r["can_use_now"] is False and r["can_use_now_reason"] == "confirmed_sold_out"
    assert f["unknown"], "fixture should produce unknown rows"
    for r in f["unknown"]:
        assert r["can_use_now"] is None, r
        assert r["can_use_now_reason"] in oe.CAN_USE_NOW_REASONS
    for tool, kw in (("compare_gpu_prices", {"gpu": "A100 SXM", "limit": 25}),):
        c = getattr(srv, tool)(**kw, mode=mode)
        for r in c["results"]:
            assert r["can_use_now"] in (True, False, None) and type(r["can_use_now"]) in (bool, type(None))
            if r.get("in_stock") is None:
                assert r["can_use_now"] is not False or r["can_use_now_reason"] in (
                    "not_eligible", "does_not_serve_requested_gpus", "provider_outage", "price_stale")
    e = srv.estimate_job_cost(gpu_family="A100 SXM", job_hours=4, top_n=25, mode="full")
    for r in e["results"]:
        assert "can_use_now" in r and r["can_use_now_reason"] in oe.CAN_USE_NOW_REASONS
        if r.get("in_stock") is None:
            assert r["can_use_now"] is not True
    by_vendor = {r["vendor"]: r for r in e["results"]}
    if "Gamma GPU" in by_vendor:
        assert by_vendor["Gamma GPU"]["can_use_now"] is None


def test_estimate_brief_declares_omitted_row_fields(srv):
    b = srv.estimate_job_cost(gpu_family="A100 SXM", job_hours=4, mode="brief")
    _assert_brief_omission(b, "results")


# ---------------------------------------------------------------- unknown_class + row_key

def test_unknown_class_mapping():
    assert oe.unknown_class({"reason": "no_signal", "unknown_recoverability": "unrecoverable"}) == "observation_gap_no_signal"
    assert oe.unknown_class({"reason": "stale", "unknown_recoverability": "recoverable"}) == "observation_gap_recoverable"
    assert oe.unknown_class({"reason": "held_stale", "unknown_recoverability": "recoverable"}) == "observation_gap_recoverable"
    assert oe.unknown_class({"reason": "no_source", "unknown_recoverability": "unrecoverable"}) == "observation_gap_unrecoverable"
    assert oe.unknown_class({"in_stock": True}) is None


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_unknown_rows_keep_existing_labels_and_gain_alias(srv, mode):
    f = srv.find_available_gpus(gpu="A100 SXM", limit=25, mode=mode)
    if mode == "brief":
        assert f["unknown"]
        _assert_brief_omission(f, "unknown")
        for r in f["unknown"]:
            assert "reason" in r and "unknown_recoverability" in r
        return
    from tests.test_all_brief_unchanged import unannotated_call
    base = unannotated_call(lambda: srv.find_available_gpus(gpu="A100 SXM", limit=25, mode=mode))
    if _size(base) > 12000:
        assert _size(f) <= _size(base)
        for r in f["unknown"]:
            assert "reason" in r and "unknown_recoverability" in r
            assert "unknown_class" not in r
        return
    for r in f["unknown"]:
        assert "reason" in r and "unknown_recoverability" in r
        assert r["unknown_class"].startswith("observation_gap_")
        if r["reason"] == "no_signal":
            assert r["unknown_class"] == "observation_gap_no_signal"


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_row_key_reconciles_across_tools_and_distinguishes_vendor_and_form_factor(srv, mode):
    c = srv.compare_gpu_prices(gpu="A100 SXM", limit=25, on_demand_only=False, mode=mode)
    f = srv.find_available_gpus(gpu="A100 SXM", limit=25, on_demand_only=False, mode=mode)
    e = srv.estimate_job_cost(gpu_family="A100 SXM", job_hours=4, top_n=25, allow_interruptible=True, mode="full")
    if mode == "brief":
        _assert_brief_compare_unchanged(c)
        _assert_brief_omission(f, "available", "sold_out", "unknown", "excluded_min_gpus")
        from tests.test_all_brief_unchanged import unannotated_call
        base_e = unannotated_call(lambda: srv.estimate_job_cost(gpu_family="A100 SXM", job_hours=4, top_n=25, allow_interruptible=True, mode="full"))
        if _size(base_e) > 12000:
            assert _size(e) <= _size(base_e)
            for r in e["results"]:
                assert "row_key" not in r
        else:
            for r in e["results"]:
                assert r["row_key"] == r["rate_id"]
        pcie = srv.compare_gpu_prices(gpu="A100 PCIe", limit=25, on_demand_only=False, mode=mode)
        _assert_brief_compare_unchanged(pcie)

        # Brief rows reconcile with the full responses for the same queries.
        fc = srv.compare_gpu_prices(gpu="A100 SXM", limit=25, on_demand_only=False, mode="full")
        ff = srv.find_available_gpus(gpu="A100 SXM", limit=25, on_demand_only=False, mode="full")
        fp = srv.compare_gpu_prices(gpu="A100 PCIe", limit=25, on_demand_only=False, mode="full")
        for brief_out, full_out, lists in (
            (c, fc, ("results",)),
            (f, ff, ("available", "sold_out", "unknown")),
            (pcie, fp, ("results",)),
        ):
            for k in lists:
                assert [r["rate_id"] for r in brief_out[k]] == [r["rate_id"] for r in full_out[k]]
                for r in full_out[k]:
                    if "row_key" in r:
                        assert r["row_key"] == r["rate_id"]
                    else:
                        assert "outcome" not in full_out
        lium_sxm = [r["rate_id"] for r in c["results"] if r["advertiser"] == "Lambda"]
        lium_pcie = [r["rate_id"] for r in pcie["results"] if r["advertiser"] == "Lambda"]
        assert len(lium_sxm) == 1 and len(lium_pcie) == 1
        assert lium_sxm[0] != lium_pcie[0]
        assert all(r["gpu"] == "A100 PCIe" for r in pcie["results"] if r["advertiser"] == "Lambda")
        sxm = {r["advertiser"]: r["rate_id"] for r in c["results"] if r["gpu"] == "A100 SXM"}
        assert len(set(sxm.values())) == len(sxm) and len(sxm) >= 2
        if "outcome" in ff:
            find_keys = {r["rate_id"]: r["row_key"] for r in ff["available"] + ff["sold_out"] + ff["unknown"]}
            keys = {}
            for r in c["results"]:
                if r["rate_id"] in find_keys:
                    keys[r["rate_id"]] = find_keys[r["rate_id"]] == r["rate_id"]
            assert keys and all(keys.values())
            est_keys = {r["row_key"] for r in e["results"]}
            assert all(r["row_key"] == r["rate_id"] for r in e["results"])
            assert "unknown_row_keys" not in f
            assert set(ff["unknown_row_keys"]) == {r["row_key"] for r in ff["unknown"]}
        else:
            assert "unknown_row_keys" not in ff
        b = srv.estimate_job_cost(gpu_family="A100 SXM", job_hours=4, mode="brief")
        _assert_brief_omission(b, "results", "rentable_now", "unverified", "fresh_results", "stale_reference", "stale_prices")
        est_keys = {r.get("row_key", r["rate_id"]) for r in e["results"]}
        assert all(r["rate_id"] in est_keys | {x["rate_id"] for x in e["results"]} for r in b["results"])
        return

    keys = {}
    if "outcome" not in c or "outcome" not in f or "outcome" not in e:
        from tests.test_all_brief_unchanged import unannotated_call
        for out, fn in (
            (c, lambda: srv.compare_gpu_prices(gpu="A100 SXM", limit=25, on_demand_only=False, mode=mode)),
            (f, lambda: srv.find_available_gpus(gpu="A100 SXM", limit=25, on_demand_only=False, mode=mode)),
            (e, lambda: srv.estimate_job_cost(gpu_family="A100 SXM", job_hours=4, top_n=25, allow_interruptible=True, mode="full")),
        ):
            base = unannotated_call(fn)
            if _size(base) > 12000:
                assert _size(out) <= _size(base)
                assert "outcome" not in out
        return
    for rows in (c["results"], f["available"] + f["sold_out"] + f["unknown"], e["results"]):
        for r in rows:
            assert r["row_key"] == r["rate_id"]
    # Same vendor, same model family, different form factor: query each exact form factor and compare keys.
    pcie = srv.compare_gpu_prices(gpu="A100 PCIe", limit=25, on_demand_only=False, mode=mode)
    lium_sxm = [r["row_key"] for r in c["results"] if r["advertiser"] == "Lambda"]
    lium_pcie = [r["row_key"] for r in pcie["results"] if r["advertiser"] == "Lambda"]
    assert len(lium_sxm) == 1 and len(lium_pcie) == 1
    assert lium_sxm[0] != lium_pcie[0]
    assert all(r["gpu"] == "A100 PCIe" for r in pcie["results"] if r["advertiser"] == "Lambda")
    sxm = {r["advertiser"]: r["row_key"] for r in c["results"] if r["gpu"] == "A100 SXM"}
    assert len(set(sxm.values())) == len(sxm) and len(sxm) >= 2  # same card, different vendors
    find_keys = {r["rate_id"]: r["row_key"] for r in f["available"] + f["sold_out"] + f["unknown"]}
    for r in c["results"]:
        if r["rate_id"] in find_keys:
            keys[r["rate_id"]] = find_keys[r["rate_id"]] == r["row_key"]
    assert keys and all(keys.values())
    est_keys = {r["row_key"] for r in e["results"]}
    assert all(r["row_key"] == r["rate_id"] for r in e["results"])  # estimate lists rows compare may filter
    assert set(f["unknown_row_keys"]) == {r["row_key"] for r in f["unknown"]}
    if mode == "brief":
        b = srv.estimate_job_cost(gpu_family="A100 SXM", job_hours=4, mode="brief")
        assert all(r["rate_id"] in est_keys | {x["rate_id"] for x in e["results"]} for r in b["results"])


def test_estimate_full_quotes_carry_row_key(srv):
    e = srv.estimate_job_cost(gpu_family="A100 SXM", job_hours=4, top_n=25, mode="full")
    if "outcome" not in e:
        from tests.test_all_brief_unchanged import unannotated_call
        base = unannotated_call(lambda: srv.estimate_job_cost(gpu_family="A100 SXM", job_hours=4, top_n=25, mode="full"))
        assert _size(base) > 12000
        assert _size(e) <= _size(base)
        assert all("row_key" not in r for r in e["results"])
        return
    assert e["results"] and all(r["row_key"] == r["rate_id"] for r in e["results"])


def test_existing_fields_unchanged(srv):
    c = srv.compare_gpu_prices(gpu="A100 SXM", limit=25, mode="full")
    for k in ("summary", "count", "total", "results"):
        assert k in c
    assert [r["rank"] for r in c["results"]] == list(range(1, len(c["results"]) + 1))
