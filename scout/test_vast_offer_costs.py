"""Offline unit tests for Vast.ai per-offer storage_cost / inet_up_cost / inet_down_cost extraction."""
from __future__ import annotations

import os
import sys
from pathlib import Path

SCOUT_DIR = Path(__file__).resolve().parent
if str(SCOUT_DIR) not in sys.path:
    sys.path.insert(0, str(SCOUT_DIR))

import wider_gpu as wg


def test_vast_offer_costs_medians_and_edge_cases():
    offers = [
        {"storage_cost": 0.20, "inet_up_cost": 0.004, "inet_down_cost": 0.002},
        {"storage_cost": 0.10, "inet_up_cost": 0.002, "inet_down_cost": 0.0},
        {"storage_cost": 0.15, "inet_up_cost": 0.003, "inet_down_cost": 0.001},
    ]
    res = wg._vast_offer_costs(offers)
    assert res == {"storage_cost": 0.15, "inet_up_cost": 0.003, "inet_down_cost": 0.001}

    # Zero is valid; None / bool / negative / NaN / inf / string are ignored
    mixed = [
        {"storage_cost": 0.0, "inet_up_cost": None, "inet_down_cost": True},
        {"storage_cost": -0.05, "inet_up_cost": float("nan"), "inet_down_cost": float("inf")},
        {"storage_cost": "0.10", "inet_up_cost": False},
        "not-a-dict",
    ]
    res2 = wg._vast_offer_costs(mixed)
    assert res2 == {"storage_cost": 0.0}

    assert wg._vast_offer_costs([]) == {}
    assert wg._vast_offer_costs(None) == {}


def test_vast_collector_wires_per_offer_costs_and_withholds_when_held():
    sample_offers = [
        {
            "gpu_name": "H100 SXM", "num_gpus": 1, "gpu_ram": 81920, "dph_total": 2.40,
            "machine_id": 100 + i, "storage_cost": 0.10 + 0.02 * i,
            "inet_up_cost": 0.001 * (i + 1), "inet_down_cost": 0.0005 * (i + 1),
        }
        for i in range(5)
    ] + [
        # Thin group (2 machines < 5): should be held and withhold costs
        {
            "gpu_name": "B200", "num_gpus": 1, "gpu_ram": 184320, "dph_total": 4.00,
            "machine_id": 900 + i, "storage_cost": 0.25, "inet_up_cost": 0.01, "inet_down_cost": 0.005,
        }
        for i in range(2)
    ]
    # Drive the pure per-GPU transform directly: other scout test modules replace wg.vast with a stub at import
    # time, so calling wg.vast() here would depend on collection order. vast() only fetches and delegates here.
    offers_by_gpu = {gn: (wg._vast_url(gn), [o for o in sample_offers if o["gpu_name"] == gn])
                     for gn in ("H100 SXM", "B200")}
    rows = wg.vast_rows(offers_by_gpu, "2026-12-24T12:15:00Z", min_machines=5)

    by_model = {r["gpu_model"]: r for r in rows}
    h100 = by_model["H100 SXM"]
    assert h100["feed_status"] is None
    assert h100["storage_cost"] == 0.14
    assert h100["inet_up_cost"] == 0.003
    assert h100["inet_down_cost"] == 0.0015

    b200 = by_model["B200"]
    assert b200["feed_status"] == "held_below_min_offers"
    assert b200["price_usd_hr"] is None
    assert "storage_cost" not in b200
    assert "inet_up_cost" not in b200
    assert "inet_down_cost" not in b200
