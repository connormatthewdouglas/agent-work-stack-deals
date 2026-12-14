"""T41-03 must expect the documented lead rule (core.data_age.lead_key): a degraded (> 48 h) row is never "cheapest"
while a fresh row exists. Dec 14 data: Lium H100 PCIe 1.85 verified 2026-12-11T04:03:57Z (68.6 h) vs fresh RunPod 1.99."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "release_gate"))
from t41_counts import lead_pool, lead_order_key  # noqa: E402

ROWS = [{"id": "lium", "hourly_equiv_usd": 1.85, "deg": True}, {"id": "runpod", "hourly_equiv_usd": 1.99, "deg": False},
        {"id": "other", "hourly_equiv_usd": 2.59, "deg": False}]


def test_expected_cheapest_is_the_cheapest_fresh_row_when_one_exists():
    pool = lead_pool(ROWS, lambda r: r["deg"])
    assert min(r["hourly_equiv_usd"] for r in pool) == 1.99


def test_all_degraded_falls_back_to_the_cheapest_row():
    rows = [dict(r, deg=True) for r in ROWS]
    assert min(r["hourly_equiv_usd"] for r in lead_pool(rows, lambda r: r["deg"])) == 1.85


def test_order_puts_degraded_rows_after_fresh_then_out_of_stock_last():
    fresh_199 = {"degraded": False, "in_stock": None, "hourly_usd": 1.99}
    fresh_oos = {"degraded": False, "in_stock": False, "hourly_usd": 1.50}
    old_185 = {"degraded": True, "in_stock": None, "hourly_usd": 1.85}
    good = [fresh_199, fresh_oos, old_185]
    assert [lead_order_key(x) for x in good] == sorted(lead_order_key(x) for x in good)
    bad = [old_185, fresh_199]  # a degraded cheaper row leading fresh rows is still a failure
    assert [lead_order_key(x) for x in bad] != sorted(lead_order_key(x) for x in bad)
    unsorted = [fresh_199, {"degraded": False, "in_stock": None, "hourly_usd": 1.90}]
    assert [lead_order_key(x) for x in unsorted] != sorted(lead_order_key(x) for x in unsorted)


def test_t41_03_uses_the_lead_rule():
    src = (ROOT / "tests" / "release_gate" / "run_t41.py").read_text(encoding="utf-8")
    body = src[src.index('@case("T41-03")'):src.index('@case("T41-04")')]
    assert "lead_pool(" in body and "lead_order_key(" in body
