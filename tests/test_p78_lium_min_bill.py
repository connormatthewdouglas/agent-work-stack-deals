"""P78 (Brain #1382): Lium rows carry the lowest-minimum-bill node beside the cheapest per-GPU node, plus the configured minimum."""
import copy
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("collect_lium_p78", ROOT / "scripts" / "collect_lium.py")
CL = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CL)

GEN = "2026-11-28T22:00:15Z"
NOW = datetime(2026, 11, 28, 22, 3, tzinfo=timezone.utc)


def node(i, price, minr, free, gpus=8, model="RTX 5090", tier="secure"):
    return {"id": i, "gpu_model": model, "tier": tier, "available_now": True, "available_gpu_count": free, "gpu_count": gpus,
            "min_rentable_gpu_count": minr, "price_per_gpu_hour": price, "city": "Paris", "country": "France",
            "gpu_memory_gb": 32, "rent_url": f"https://lium.io/browse-pods/{i}", "last_verified_at": "2026-11-28T21:59:00Z"}


def build(nodes, old=None):
    return CL.build({"generated_at": GEN, "nodes": nodes}, old, NOW)[0]


def by_tier(doc):
    return {r["tier"]: r for r in doc["records"]}


def test_lowest_minimum_bill_row_beside_cheapest_per_gpu():
    # Cheapest per-GPU is $0.50 x min 3 = $1.50/hr; a 1-GPU node at $0.58 has the lowest minimum bill.
    doc = build([node("a", 0.50, 3, 4), node("b", 0.58, 1, 2), node("c", 0.61, 2, 8)])
    t = by_tier(doc)
    best, low = t["Marketplace secure node"], t["Marketplace secure node (lowest minimum bill)"]
    assert best["hourly_usd"] == 0.50 and best["min_gpus"] == 3 and best["server_hourly_usd"] == 1.5  # cheapest per-GPU row unchanged
    assert low["hourly_usd"] == 0.58 and low["price_usd"] == 0.58 and "min_gpus" not in low  # 1-GPU rental, per-GPU price
    assert best["min_rentable_gpu_count"] == 3 and low["min_rentable_gpu_count"] == 1
    assert best["min_rentable_read_at"] == low["min_rentable_read_at"] == "2026-11-28T22:00:15+00:00"
    assert low["checked_at"] == low["verified_at"] == "2026-11-28T22:00:15+00:00"  # capture time only, never a fresh stamp
    assert low["availability"]["stock_level"] == "2 GPUs free on 1 node" and low["available_nodes"] == 1
    assert "$0.58" in low["quote"] and "min 1 GPU = $0.58/hr" in low["quote"] and len(low["quote"]) <= 200
    assert low["evidence"]["quote"] == low["quote"]


def test_multi_gpu_minimum_bill_row_records_whole_node_price():
    doc = build([node("a", 0.40, 8, 8), node("b", 0.55, 2, 4)])
    low = by_tier(doc)["Marketplace secure node (lowest minimum bill)"]
    assert low["min_gpus"] == low["gpu_count"] == 2 and low["server_hourly_usd"] == 1.1 and low["price_usd"] == 1.1
    assert low["hourly_usd"] == 0.55 and "min 2 GPUs = $1.1/hr" in low["quote"]


def test_no_extra_row_when_cheapest_node_is_also_lowest_minimum_bill():
    doc = build([node("a", 0.50, 1, 4), node("b", 0.58, 1, 2), node("c", 0.70, 2, 8)])
    assert list(by_tier(doc)) == ["Marketplace secure node"]
    assert by_tier(doc)["Marketplace secure node"]["min_rentable_gpu_count"] == 1


def test_node_without_enough_free_gpus_is_not_offered_as_minimum_bill():
    # b needs 2 GPUs but only 1 is free: not rentable now, so it must not become the lowest-minimum-bill row.
    doc = build([node("a", 0.50, 4, 4), node("b", 0.55, 2, 1)])
    assert list(by_tier(doc)) == ["Marketplace secure node"]


def test_spot_gets_its_own_interruptible_minimum_bill_row():
    doc = build([node("a", 0.30, 4, 4, tier="spot"), node("b", 0.45, 1, 2, tier="spot")])
    low = by_tier(doc)["Marketplace spot node (interruptible; lowest minimum bill)"]
    assert low["interruptible"] is True and low["hourly_usd"] == 0.45


def old_doc(tier_label, **extra):
    r = {"vendor": "Lium", "gpu": "RTX 5090", "vram_gb": 32, "price_usd": 0.58, "hourly_usd": 0.58, "billing_unit": "hourly",
         "interruptible": False, "tier": tier_label, "quote": "old", "evidence": {"quote": "old"}, "source_url": CL.NODES_URL,
         "checked_at": "2026-11-28T20:40:24+00:00", "verified_at": "2026-11-28T20:40:24+00:00"}
    r.update(extra)
    return {"records": [r]}


def test_stale_minimum_bill_row_is_dropped_when_model_tier_still_listed():
    low_label = CL.LOWMIN_TIERS["secure"]
    doc = build([node("a", 0.50, 1, 4)], old_doc(low_label))
    assert low_label not in by_tier(doc)  # not carried as a stale 'no available node' row


def test_minimum_bill_row_is_held_not_republished_when_the_model_vanishes():
    low_label = CL.LOWMIN_TIERS["secure"]
    doc = build([node("x", 1.0, 1, 1, model="H200")], old_doc(low_label))
    r = by_tier(doc)[low_label]
    assert r["price_usd"] is None and r["availability"]["in_stock"] is False and r["stale"]["auto"] is True
    assert r["checked_at"] == "2026-11-28T22:00:15+00:00" and r["verified_at"] == "2026-11-28T20:40:24+00:00"  # verified_at never refreshed


def test_failed_snapshot_still_refused():
    import pytest
    with pytest.raises(SystemExit):
        CL.build({"generated_at": "2026-11-28T20:00:15Z", "nodes": [node("a", 0.5, 1, 1)]}, None, NOW)


def _assert_lium_min_rentable(feed):
    lium = [r for r in feed["rates"] if r["advertiser"] == "Lium"]
    assert lium and all(isinstance(r.get("min_rentable_gpu_count"), int) and r.get("min_rentable_read_at") for r in lium
                        if "lowest minimum bill" in r["tier"] or r.get("min_rentable_read_at"))
    low = [r for r in lium if r["tier"].startswith("Marketplace secure node (lowest minimum bill)")]
    assert low and all(r["min_gpus"] == r["min_rentable_gpu_count"] for r in low)
    return lium


def test_published_feed_carries_min_rentable_fields_and_the_extra_row():
    """Live path: every ranked Lium row. When Lium has no ranked row (Dec 24: manual snapshots older than 7 days,
    held), each held Lium record must carry an explicit hold reason instead; the captured Dec 15 regression follows."""
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())
    if any(r["advertiser"] == "Lium" for r in feed["rates"]):
        _assert_lium_min_rentable(feed)
        return
    held = [h for h in feed["held_stale"] if h["vendor"] == "Lium"]
    assert held, "Lium missing from rates and held_stale"
    assert all(h.get("reason") for h in held), "held Lium rows must state why they are held"


def test_captured_dec15_feed_carries_min_rentable_fields_and_the_extra_row():
    feed = json.loads((ROOT / "tests" / "fixtures" / "dec15_price_gate" / "gpu-prices.json").read_text())
    assert feed["feed_updated_at"] == "2026-12-15T23:53:03Z"
    _assert_lium_min_rentable(feed)


def test_cheapest_per_gpu_row_is_last_for_its_model_and_interruptible_identity():
    """Consumers keying Lium rows by (gpu, interruptible) and keeping the last row (test_lium_collector.rows) keep the cheapest per-GPU row."""
    doc = build([node("a", 0.50, 3, 4), node("b", 0.58, 1, 2), node("c", 0.30, 8, 8, tier="spot"), node("d", 0.45, 1, 2, tier="spot")])
    last = {}
    for r in doc["records"]:
        last[(r["gpu"], r["interruptible"])] = r
    assert last[("RTX 5090", False)]["tier"] == "Marketplace secure node" and last[("RTX 5090", False)]["hourly_usd"] == 0.50
    assert last[("RTX 5090", True)]["tier"] == "Marketplace spot node (interruptible)" and last[("RTX 5090", True)]["hourly_usd"] == 0.30
