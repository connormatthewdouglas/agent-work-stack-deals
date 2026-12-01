"""Scout live_key / feed keys: held_stale counts, On-Demand matches On-demand."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scout"))

import enrich_feed_v2 as e  # noqa: E402


def test_on_demand_spelling_and_held_stale_count_as_live():
    assert e.live_key("Massed Compute", "A100", 80, "On-Demand") == e.live_key("Massed Compute", "A100", 80, "On-demand")
    doc = {
        "rates": [{"advertiser": "Lium", "gpu": "RTX 4090", "vram_gb": 24, "tier": "Marketplace spot node (interruptible)"}],
        "held_stale": [
            {"vendor": "RunPod", "records": [
                {"gpu": "H100 PCIe", "vram_gb": 80, "tier": "On-demand (Secure Cloud)"},
            ]},
        ],
    }
    keys = e.keys_from_feed_doc(doc)
    assert e.live_key("Lium", "RTX 4090", 24, "Marketplace spot node (interruptible)") in keys
    assert e.live_key("RunPod", "H100 PCIe", 80, "On-demand (Secure Cloud)") in keys
    assert e.live_key("Massed Compute", "A100", 80, "On-Demand") not in keys
