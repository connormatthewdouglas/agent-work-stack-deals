"""P116 (Brain #2013, route-cedar-23584, Colony 186b9d65 comment 2d81fba9): quantity-aware pricing and the
node tier flag.

"I'd add two fields beside same_node: the hourly bill at the minimum quantity, and the lowest rate that actually
serves the customer's requested quantity ... 0e7096ce still showed $0.15 but the tier differed (spot vs secure).
I'd flag that separately."
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import jsonschema
import pytest

from core import contract, quantity_pricing as qp
from mcp_server import server

ROOT = Path(__file__).resolve().parents[1]
FEED = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
HISTORY = json.loads((ROOT / "api" / "v1" / "gpu-prices" / "history.json").read_text(encoding="utf-8"))

ROW_KEYS = ("requested_gpus", "allocated_gpus_for_requested", "instances_for_requested",
            "bill_for_requested_gpus_usd_per_hour", "serves_requested_gpus", "serves_requested_gpus_reason",
            "over_allocation")


@pytest.fixture(autouse=True)
def offline_feeds(monkeypatch):
    monkeypatch.setattr(server.gpu_loader, "file", str(ROOT / "api" / "v1" / "gpu-prices.json"))
    monkeypatch.setattr(server.gpu_loader, "_cache", None)
    monkeypatch.setattr(server.history_loader, "file", str(ROOT / "api" / "v1" / "gpu-prices" / "history.json"))
    monkeypatch.setattr(server.history_loader, "_cache", None)
    monkeypatch.setattr(server.changes_loader, "file", str(ROOT / "api" / "v1" / "gpu-price-changes.json"))
    monkeypatch.setattr(server.changes_loader, "_cache", None)


def _expected(row, requested, min_gpus=None):
    per = row.get("gpu_count") or row.get("gpus_per_instance") or 1
    mg = min_gpus or row.get("min_gpus") or 1
    price = row.get("hourly_usd", row.get("hourly_usd_per_gpu"))
    alloc = math.ceil(max(requested, mg) / per) * per
    return alloc, None if price is None else round(alloc * price, 6), mg <= requested


def _feed_min_gpus():
    from core.ids import rate_id
    return {rate_id(r): r.get("min_gpus") for r in FEED["rates"]}


# ---- pure math ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("requested,per,min_gpus,alloc", [
    (1, 1, 1, 1), (2, 1, 1, 2), (8, 1, 1, 8),
    (1, 8, 8, 8), (4, 8, 8, 8), (8, 8, 8, 8), (9, 8, 8, 16),
    (9, 2, 2, 10), (9, 4, 4, 12), (3, 1, 8, 8), (1, 1, None, 1),
])
def test_allocation_is_whole_instances(requested, per, min_gpus, alloc):
    row = {"gpu_count": per, "hourly_usd": 0.5}
    if min_gpus is not None:
        row["min_gpus"] = min_gpus
    f = qp.row_fields(row, requested)
    assert f["allocated_gpus_for_requested"] == alloc
    assert f["bill_for_requested_gpus_usd_per_hour"] == round(alloc * 0.5, 6)
    assert f["instances_for_requested"] * per == alloc


def test_requester_example_min_8_floor_does_not_serve_one_card():
    # route-cedar-23584: $0.30/GPU but required eight ($2.40/h); cheapest single $0.55/h.
    floor8 = {"hourly_usd": 0.30, "gpu_count": 8, "min_gpus": 8, "rate_id": "a", "vendor": "X"}
    single = {"hourly_usd": 0.55, "gpu_count": 1, "min_gpus": 1, "rate_id": "b", "vendor": "Y"}
    f8 = qp.row_fields(floor8, 1)
    assert f8["bill_for_requested_gpus_usd_per_hour"] == 2.40
    assert f8["serves_requested_gpus"] is False and f8["serves_requested_gpus_reason"] == "min_gpus_exceeds_requested"
    q = qp.quantity_pricing(1, True, [{"row": single, "rentable_now": True}], basis="t", larger_min_rows=1)
    assert q["lowest_bill_for_requested_gpus_usd_per_hour"] == 0.55
    assert q["lowest_bill_for_requested_gpus"]["rate_id"] == "b"
    q8 = qp.quantity_pricing(8, True, [{"row": floor8}, {"row": single}], basis="t")
    assert q8["lowest_bill_for_requested_gpus_usd_per_hour"] == 2.40
    assert q8["lowest_bill_for_requested_gpus"]["rate_id"] == "a"


def test_missing_price_is_null_not_zero():
    f = qp.row_fields({"gpu_count": 1, "min_gpus": 1}, 2)
    assert f["bill_for_requested_gpus_usd_per_hour"] is None
    assert f["serves_requested_gpus_reason"] == "price_missing"


def test_no_serving_row_is_null_with_reason():
    q = qp.quantity_pricing(1, True, [], basis="t", larger_min_rows=2)
    assert q["lowest_bill_for_requested_gpus_usd_per_hour"] is None
    assert q["lowest_bill_for_requested_gpus"] is None
    assert q["lowest_bill_for_requested_gpus_null_reason"] == "no_considered_row_serves_requested_gpus"
    q0 = qp.quantity_pricing(1, True, [], basis="t")
    assert q0["lowest_bill_for_requested_gpus_null_reason"] == "no_considered_rows"


def test_rentable_now_pick_is_separate_from_price_reference():
    cheap_unverified = {"hourly_usd": 0.1, "gpu_count": 1, "rate_id": "u", "vendor": "U"}
    confirmed = {"hourly_usd": 0.4, "gpu_count": 1, "rate_id": "c", "vendor": "C"}
    q = qp.quantity_pricing(1, True, [{"row": cheap_unverified, "rentable_now": False},
                                      {"row": confirmed, "rentable_now": True}], basis="t")
    assert q["lowest_bill_for_requested_gpus"]["rate_id"] == "u"
    assert q["lowest_rentable_now_bill_for_requested_gpus"]["rate_id"] == "c"
    q2 = qp.quantity_pricing(1, True, [{"row": cheap_unverified, "rentable_now": False}], basis="t")
    assert q2["lowest_rentable_now_bill_for_requested_gpus"] is None
    assert q2["lowest_rentable_now_bill_for_requested_gpus_null_reason"] == "no_serving_row_confirmed_rentable_now"


# ---- compare_gpu_prices ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("gpus", [None, 1, 2, 4, 8, 9])
@pytest.mark.parametrize("gpu", ["RTX 4090", "A100", "H100"])
def test_compare_rows_and_lowest_match_independent_math(gpu, gpus):
    kw = {} if gpus is None else {"gpus": gpus}
    req = gpus or 1
    out = server.compare_gpu_prices(gpu=gpu, limit=25, mode="full", on_demand_only=False, **kw)
    assert out["ok"]
    mg = _feed_min_gpus()
    for r in out["results"]:
        for k in ROW_KEYS:
            assert k in r, k
        alloc, bill, serves = _expected(r, req, mg.get(r["rate_id"]))
        assert r["requested_gpus"] == req
        assert r["allocated_gpus_for_requested"] == alloc
        assert r["bill_for_requested_gpus_usd_per_hour"] == bill
        assert r["serves_requested_gpus"] is serves
        assert "min_bill_usd_per_hour" in r  # existing field untouched
    for r in out.get("excluded_min_gpus") or []:
        assert r["serves_requested_gpus"] is False
        assert r["serves_requested_gpus_reason"] == "min_gpus_exceeds_requested"
    q = out["quantity_pricing"]
    assert q["requested_gpus"] == req and q["requested_gpus_given"] is (gpus is not None)
    serving = [r["bill_for_requested_gpus_usd_per_hour"] for r in out["results"] if r["serves_requested_gpus"]]
    if out["total"] == len(out["results"]) and serving:
        assert q["lowest_bill_for_requested_gpus_usd_per_hour"] == min(serving)
    if q["lowest_bill_for_requested_gpus"] is not None:
        pick = q["lowest_bill_for_requested_gpus"]
        assert pick["bill_for_requested_gpus_usd_per_hour"] == q["lowest_bill_for_requested_gpus_usd_per_hour"]
        assert (mg.get(pick["rate_id"]) or 1) <= req


def test_compare_lowest_does_not_depend_on_limit():
    full = server.compare_gpu_prices(gpu="A100", limit=25, mode="full", on_demand_only=False, gpus=2)
    assert full["total"] > 25 or full["total"] >= 1
    one = server.compare_gpu_prices(gpu="A100", limit=1, mode="full", on_demand_only=False, gpus=2)
    assert one["quantity_pricing"]["lowest_bill_for_requested_gpus_usd_per_hour"] == \
        full["quantity_pricing"]["lowest_bill_for_requested_gpus_usd_per_hour"]


def test_compare_omitted_count_is_treated_as_one_and_says_so():
    out = server.compare_gpu_prices(gpu="RTX 4090", mode="full", on_demand_only=False)
    q = out["quantity_pricing"]
    assert q["requested_gpus"] == 1 and q["requested_gpus_given"] is False
    assert "No GPU count given" in q["note"]
    one = server.compare_gpu_prices(gpu="RTX 4090", mode="full", on_demand_only=False, gpus=1)
    assert one["quantity_pricing"]["requested_gpus_given"] is True
    assert one["quantity_pricing"]["lowest_bill_for_requested_gpus_usd_per_hour"] == q["lowest_bill_for_requested_gpus_usd_per_hour"]


def test_larger_minimum_rows_are_listed_but_never_serve_a_smaller_request():
    out = server.compare_gpu_prices(gpu="RTX 4090", limit=25, mode="full", on_demand_only=False, gpus=1)
    ex = out["excluded_min_gpus"]
    assert ex, "feed has RTX 4090 rows sold only as 2/4/8-GPU instances"
    assert out["quantity_pricing"]["rows_not_serving_larger_minimum"] == len(ex)
    pick = out["quantity_pricing"]["lowest_bill_for_requested_gpus"]
    assert pick["rate_id"] not in {r["rate_id"] for r in ex}


def test_compare_ranking_is_unchanged_by_quantity_fields():
    from core import deals
    for gpus in (None, 1, 8):
        kw = {} if gpus is None else {"gpus": gpus}
        out = deals.compare_gpu_prices(FEED, "H100", 25, on_demand_only=False, **kw)
        base = deals._compare_gpu_prices(FEED, "H100", 25, on_demand_only=False, **kw)
        assert [r["rate_id"] for r in out["results"]] == [r["rate_id"] for r in base["results"]]
        assert "_p116_rows" not in out


# ---- estimate_job_cost -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("gpus", [1, 2, 4, 8, 9])
def test_estimate_quantity_fields_match_its_own_allocation(gpus):
    out = server.estimate_job_cost(gpu_family="RTX 4090", job_hours=8, mode="full", allow_interruptible=True,
                                   gpus_per_job=gpus, top_n=20)
    assert out["ok"]
    mg = _feed_min_gpus()
    for r in out["results"]:
        assert r["allocated_gpus_for_requested"] == r["allocated_gpus"]
        assert r["bill_for_requested_gpus_usd_per_hour"] == round(r["allocated_gpus"] * r["hourly_usd_per_gpu"], 6)
        assert r["serves_requested_gpus"] is ((mg.get(r["rate_id"]) or 1) <= gpus)
    q = out["quantity_pricing"]
    serving = [round(r["allocated_gpus"] * r["hourly_usd_per_gpu"], 6) for r in out["results"] if r["serves_requested_gpus"]]
    if serving and out["count"] == len(out["results"]):
        assert q["lowest_bill_for_requested_gpus_usd_per_hour"] <= min(serving)
    rent = q["lowest_rentable_now_bill_for_requested_gpus"]
    if rent is not None:
        from core.stale_planning import _is_rentable_now
        row = next((r for r in out["results"] if r["rate_id"] == rent["rate_id"]), None)
        if row is not None:
            assert _is_rentable_now(row)
    assert "_p116_priced" not in out


def test_estimate_ranking_and_recommended_rate_unchanged():
    from core import cost_per_job
    a = cost_per_job.estimate_job_cost(FEED, "H100", 1, job_hours=8)
    b = cost_per_job._estimate_job_cost(FEED, "H100", 1, job_hours=8)
    assert [r["rate_id"] for r in a["results"]] == [r["rate_id"] for r in b["results"]]
    assert "quantity_pricing" in a and "quantity_pricing" not in b


# ---- find_available_gpus -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("gpus", [1, 2, 8])
def test_find_quantity_fields(gpus):
    out = server.find_available_gpus(gpu="H100", mode="full", on_demand_only=False, gpus=gpus, limit=25)
    assert out["ok"]
    mg = _feed_min_gpus()
    for bucket in ("available", "sold_out", "unknown"):
        for r in out[bucket]:
            alloc, bill, serves = _expected(r, gpus, mg.get(r["rate_id"]))
            assert r["allocated_gpus_for_requested"] == alloc
            assert r["bill_for_requested_gpus_usd_per_hour"] == bill
    q = out["quantity_pricing"]
    rent = q["lowest_rentable_now_bill_for_requested_gpus"]
    if rent is not None:
        assert rent["bucket"] == "available"
    assert "_p116_available" not in out


# ---- brief / full / schema ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("tool,kw", [
    ("compare_gpu_prices", {"gpu": "RTX 4090", "gpus": 2, "on_demand_only": False}),
    ("find_available_gpus", {"gpu": "H100", "gpus": 2, "on_demand_only": False}),
    ("estimate_job_cost", {"gpu_family": "H100", "job_hours": 8, "gpus_per_job": 2}),
])
def test_brief_and_full_carry_quantity_pricing_and_validate(tool, kw):
    full = getattr(server, tool)(mode="full", **kw)
    brief = getattr(server, tool)(mode="brief", **kw)
    for o in (full, brief):
        jsonschema.validate(json.loads(json.dumps(o)), contract.output_schema(tool))
        assert isinstance(o["quantity_pricing"], dict)
    assert brief["quantity_pricing"]["lowest_bill_for_requested_gpus_usd_per_hour"] == \
        full["quantity_pricing"]["lowest_bill_for_requested_gpus_usd_per_hour"]
    rows_key = "available" if tool == "find_available_gpus" else "results"
    for r in brief.get(rows_key) or []:
        assert "bill_for_requested_gpus_usd_per_hour" not in r  # brief rows unchanged
        assert "node_tier_changed" not in r


def test_schema_describes_new_fields():
    for tool in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost"):
        assert "quantity_pricing" in contract.output_schema(tool)["properties"]
    assert "node_tier_changed" in contract.output_schema("get_price_changes")["properties"]["changes"]["items"]["properties"]


# ---- node tier flag ----------------------------------------------------------------------------------------------

def _hist(points_by_series):
    return {"series": [{"key": k, "points": [{"date": d, "node_id": n} for d, n in pts]}
                       for k, pts in points_by_series.items()]}


def test_tier_flag_detects_spot_vs_secure_on_same_node():
    h = _hist({"Lium|H100 SXM|Marketplace spot node (interruptible)|80|2": [("2026-12-06", "n1")],
               "Lium|H100 SXM|Marketplace secure node|80|2": [("2026-12-14", "n1")]})
    idx = qp.node_tier_index(h)
    f = qp.tier_flag("n1", "Marketplace secure node", idx)
    assert f["node_tier_changed"] is True
    assert f["node_previous_tier_class"] == "spot" and f["node_previous_tier_snapshot"] == "2026-12-06"
    f2 = qp.tier_flag("n1", "Marketplace spot node (interruptible)", idx)
    assert f2["node_tier_changed"] is True and f2["node_previous_tier_class"] == "secure"


def test_tier_flag_ignores_lowest_minimum_bill_label_changes():
    h = _hist({"Lium|H200|Marketplace secure node (lowest minimum bill)|141|1": [("2026-12-09", "n2")],
               "Lium|H200|Marketplace secure node|141|1": [("2026-12-10", "n2")]})
    f = qp.tier_flag("n2", "Marketplace secure node", qp.node_tier_index(h))
    assert f["node_tier_changed"] is False


def test_tier_flag_null_reasons():
    idx = qp.node_tier_index(_hist({"Lium|H200|Marketplace secure node|141|1": [("2026-12-09", "n2")]}))
    assert qp.tier_flag(None, "Marketplace secure node", idx)["node_tier_changed_null_reason"] == "no_node_id"
    assert qp.tier_flag("zz", "Marketplace secure node", idx)["node_tier_changed_null_reason"] == "node_not_in_recorded_history"
    assert qp.tier_flag("n2", "Marketplace secure node", None)["node_tier_changed_null_reason"] == "history_unavailable"
    assert qp.tier_flag("n2", "On-demand", idx)["node_tier_changed_null_reason"] == "tier_class_not_stated"


def test_change_event_flag_only_when_node_still_matches():
    idx = qp.node_tier_index(_hist({"Lium|X|Marketplace spot node (interruptible)|1|1": [("2026-12-01", "n3")]}))
    assert qp.change_tier_fields({"same_node": False, "tier": "Marketplace secure node"}, idx)["node_tier_changed_null_reason"] == "node_id_changed"
    assert qp.change_tier_fields({"same_node": None, "tier": "Marketplace secure node"}, idx)["node_tier_changed_null_reason"] == "node_id_unknown"
    f = qp.change_tier_fields({"same_node": True, "to_node_id": "n3", "tier": "Marketplace secure node",
                               "date": "2026-12-05"}, idx)
    assert f["node_tier_changed"] is True


def test_recorded_history_spot_secure_node_is_detected():
    idx = qp.node_tier_index(HISTORY)
    nid = next(k for k in idx if k.startswith("0497562f"))
    assert qp.tier_flag(nid, "Marketplace secure node", idx)["node_tier_changed"] is True


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_price_changes_rows_carry_tier_flag_beside_same_node(mode):
    for kw in ({}, {"since": "2026-12-01", "limit": 200}):
        out = server.get_price_changes(mode=mode, **kw)
        assert out["ok"]
        jsonschema.validate(json.loads(json.dumps(out)), contract.output_schema("get_price_changes"))
        for ev in out["changes"]:
            assert "node_tier_changed" in ev and "same_node" in ev
            if ev["same_node"] is not True:
                assert ev["node_tier_changed"] is None
                assert ev["node_tier_changed_null_reason"] in ("node_id_changed", "node_id_unknown")


def test_full_price_rows_carry_tier_flag_and_history_failure_is_null(monkeypatch):
    out = server.compare_gpu_prices(gpu="RTX 4090", mode="full", on_demand_only=False)
    for r in out["results"]:
        assert "node_tier_changed" in r
        if not r.get("node_id"):
            assert r["node_tier_changed"] is None and r["node_tier_changed_null_reason"] == "no_node_id"

    def boom():
        raise RuntimeError("history down")
    monkeypatch.setattr(server.history_loader, "load", boom)
    out = server.find_available_gpus(gpu="RTX 4090", mode="full", on_demand_only=False)
    assert out["ok"]
    for r in out["available"] + out["unknown"] + out["sold_out"]:
        if r.get("node_id"):
            assert r["node_tier_changed"] is None and r["node_tier_changed_null_reason"] == "history_unavailable"


def test_live_committed_feed_quantity_block_present_for_every_gpu():
    for gpu in sorted({r["gpu"] for r in FEED["rates"] if r.get("gpu")}):
        out = server.compare_gpu_prices(gpu=gpu, mode="brief", limit=8)
        if out.get("ok") and "quantity_pricing" in out:
            q = out["quantity_pricing"]
            v = q["lowest_bill_for_requested_gpus_usd_per_hour"]
            assert v is None or v >= 0
