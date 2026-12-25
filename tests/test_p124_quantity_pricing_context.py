"""P124 (outside feedback, follow-up to P116): form factor and last stock check beside each
quantity_pricing total in compare_gpu_prices.

"I'd show the required form factor and last stock check beside each total." If SXM is required, a cheaper PCIe row
is not a saving.
"""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from core import contract, quantity_pricing as qp
from core.gpu import form_factor_of
from core.ids import rate_id
from core.stock_age import stock_age_fields, stock_timestamp
from mcp_server import server

ROOT = Path(__file__).resolve().parents[1]
FEED = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
BY_ID = {rate_id(r): r for r in FEED["rates"]}

PICKS = ("lowest_bill_for_requested_gpus", "lowest_rentable_now_bill_for_requested_gpus")
NEW = ("form_factor", "last_stock_check_at", "last_stock_check_basis", "last_stock_check_hours_ago",
       "stock_read_state", "last_stock_check_null_reason")
MODES = ("brief", "full")


@pytest.fixture(autouse=True)
def offline_feeds(monkeypatch):
    monkeypatch.setattr(server.gpu_loader, "file", str(ROOT / "api" / "v1" / "gpu-prices.json"))
    monkeypatch.setattr(server.gpu_loader, "_cache", None)
    monkeypatch.setattr(server.history_loader, "file", str(ROOT / "api" / "v1" / "gpu-prices" / "history.json"))
    monkeypatch.setattr(server.history_loader, "_cache", None)
    monkeypatch.setattr(server.changes_loader, "file", str(ROOT / "api" / "v1" / "gpu-price-changes.json"))
    monkeypatch.setattr(server.changes_loader, "_cache", None)


def _picks(out):
    q = out["quantity_pricing"]
    return [q[k] for k in PICKS if isinstance(q.get(k), dict)]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("gpu,gpus", [("H100", 1), ("H100", 8), ("A100", 1), ("RTX 4090", 1), ("L40S", 2)])
def test_compare_picks_carry_form_factor_and_last_stock_check(mode, gpu, gpus):
    out = server.compare_gpu_prices(gpu=gpu, gpus=gpus, limit=25, mode=mode, on_demand_only=False)
    picks = _picks(out)
    assert picks, (gpu, gpus, mode)
    for p in picks:
        for k in NEW:
            assert k in p, (k, p)
        src = BY_ID.get(p["rate_id"])
        if src is not None:
            expected_ff = src.get("form_factor") or form_factor_of(src["gpu"])
            assert p["form_factor"] == expected_ff
            ts, basis = stock_timestamp(src.get("availability"))
            if ts is None:
                assert p["last_stock_check_at"] is None
                assert p["last_stock_check_hours_ago"] is None
                assert p["last_stock_check_null_reason"] == "never_read"
                assert p["stock_read_state"] == "never_read"
            else:
                assert p["last_stock_check_at"] == ts.strftime("%Y-%m-%dT%H:%M:%SZ")
                assert p["last_stock_check_basis"] == basis
                assert p["last_stock_check_hours_ago"] == stock_age_fields(src.get("availability"))["stock_age_hours"]
                assert p["last_stock_check_null_reason"] is None
                assert p["stock_read_state"] in ("read", "read_expired")


@pytest.mark.parametrize("mode", MODES)
def test_h100_cheaper_pcie_pick_is_distinguishable_from_sxm_rentable_pick(mode):
    out = server.compare_gpu_prices(gpu="H100", gpus=1, mode=mode)
    q = out["quantity_pricing"]
    low, rent = q["lowest_bill_for_requested_gpus"], q["lowest_rentable_now_bill_for_requested_gpus"]
    if low is None or rent is None:
        pytest.skip("feed has no such pick")
    for p in (low, rent):
        assert p["form_factor"] in ("PCIe", "SXM", "SXM2", "SXM4", "SXM5", "SXM6", "NVL", "not stated")
        assert "last_stock_check_at" in p and "last_stock_check_hours_ago" in p
    # brief and full agree
    other = server.compare_gpu_prices(gpu="H100", gpus=1, mode="full" if mode == "brief" else "brief")["quantity_pricing"]
    for k in PICKS:
        if isinstance(q[k], dict):
            assert {n: q[k][n] for n in NEW} == {n: other[k][n] for n in NEW}


def test_unknown_form_factor_is_not_stated_never_guessed():
    assert qp._form_factor({"gpu": "H100"}, None) == "not stated"
    assert qp._form_factor({"gpu": "H100 NVLink"}, None) == "not stated"
    assert qp._form_factor({"gpu": "H100"}, {"gpu": "H100", "form_factor": "not stated"}) == "not stated"
    assert qp._form_factor({"gpu": "H100 PCIe"}, None) == "PCIe"
    assert qp._form_factor({"gpu": "H100"}, {"form_factor": "SXM"}) == "SXM"
    assert qp._form_factor({"gpu": "H100", "form_factor": "PCIe"}, {"form_factor": "SXM"}) == "PCIe"
    assert qp._form_factor({}, None) == "not stated"


def test_missing_stock_check_is_null_with_never_read_not_zero():
    for av in (None, {}, {"in_stock": None}, {"checked_at": "not a time"}):
        ctx = qp._pick_context({"gpu": "H100", "availability": av}, None)
        assert ctx["last_stock_check_at"] is None
        assert ctx["last_stock_check_hours_ago"] is None
        assert ctx["last_stock_check_basis"] is None
        assert ctx["last_stock_check_null_reason"] == "never_read"
        assert ctx["stock_read_state"] == "never_read"


def test_feed_availability_used_when_candidate_row_has_none():
    feed = {"gpu": "H100 SXM", "form_factor": "SXM",
            "availability": {"in_stock": True, "stock_read_at": "2026-12-25T10:00:00Z"}}
    ctx = qp._pick_context({"gpu": "H100 SXM"}, feed)
    assert ctx["form_factor"] == "SXM"
    assert ctx["last_stock_check_at"] == "2026-12-25T10:00:00Z"
    assert ctx["last_stock_check_basis"] == "stock_read_at"
    assert ctx["last_stock_check_null_reason"] is None


def test_price_checked_at_is_not_used_as_a_stock_check():
    # row-level checked_at is the price check; only availability stamps count as a stock check
    ctx = qp._pick_context({"gpu": "H100", "checked_at": "2026-12-25T10:00:00Z", "verified_at": "2026-12-25T10:00:00Z"},
                           {"checked_at": "2026-12-25T10:00:00Z"})
    assert ctx["last_stock_check_at"] is None
    assert ctx["last_stock_check_null_reason"] == "never_read"


@pytest.mark.parametrize("mode", MODES)
def test_existing_quantity_pricing_values_unchanged(mode):
    out = server.compare_gpu_prices(gpu="H100", gpus=1, mode=mode)
    q = out["quantity_pricing"]
    for k in PICKS:
        if isinstance(q[k], dict):
            assert q[k]["bill_for_requested_gpus_usd_per_hour"] == q[k + "_usd_per_hour"]
    assert q["requested_gpus"] == 1


@pytest.mark.parametrize("mode", MODES)
def test_compare_output_validates_against_schema_and_schema_documents_fields(mode):
    out = server.compare_gpu_prices(gpu="H100", gpus=1, mode=mode)
    jsonschema.validate(json.loads(json.dumps(out)), contract.output_schema("compare_gpu_prices"))
    desc = contract.output_schema("compare_gpu_prices")["properties"]["quantity_pricing"]["description"]
    for k in ("form_factor", "last_stock_check_at", "last_stock_check_hours_ago", "never_read"):
        assert k in desc


def test_brief_compare_allowlisted_bytes_stay_under_2700():
    from tests.test_p45_marketplace_query import _BRIEF_ALLOWLISTED, _BRIEF_ALLOWLISTED_CAP
    for gpu in ("A100 SXM", "H100"):
        b = server.compare_gpu_prices(gpu=gpu, limit=8, mode="brief")
        stripped = json.loads(json.dumps(b))
        for row in stripped.get("results") or []:
            for k in _BRIEF_ALLOWLISTED:
                row.pop(k, None)
        allowlisted = len(json.dumps(b)) - len(json.dumps(stripped))
        assert allowlisted <= _BRIEF_ALLOWLISTED_CAP == 2700, (gpu, allowlisted)
