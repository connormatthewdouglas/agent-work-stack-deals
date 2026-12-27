"""on_demand_only keeps non-interruptible Lium flex/secure nodes (site parity) without changing tier_class or rate_ids.

Lium flex and secure nodes are non-interruptible on-demand rentals on the site pages, but their tier label says
"Marketplace", so tier_class stays "marketplace" (rate_ids, history series and stored JSON unchanged). The
on_demand_only filter uses on_demand_for_filter instead: tier_class "on-demand", or a Lium flex/secure node whose
interruptible flag is explicitly False. Lium spot, Lium rows with unknown interruptible, and other marketplaces stay out.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import deals  # noqa: E402
from core.deals import on_demand_for_filter, tier_class  # noqa: E402
from core.ids import rate_id  # noqa: E402

FEED = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
FLEX = ("Marketplace flex node (on-demand; provider cannot reclaim it; may move to other GPUs of the same model "
        "and count, with a short break)")

# Every Lium rate_id published in api/v1/gpu-prices.json (35 rows), pinned so a tier-class change cannot slip through.
PUBLISHED_LIUM_RATE_IDS = [
    "r_0192cfe6ed16", "r_039b97f0dccf", "r_03edaac33526", "r_0672c2c2bd8d", "r_087b4320c8bd", "r_0d0e2420307f",
    "r_12fc3f199e4b", "r_17ae3aa6a411", "r_18aea031d46b", "r_19538ed15621", "r_2e8ea80f4ad3", "r_31c2372284cb",
    "r_48386026457b", "r_4aa94355acfa", "r_5a4e2bd9de8d", "r_654d0d82c847", "r_7492969d55f7", "r_7e06711583ea",
    "r_83e699302558", "r_89e9d35a5af7", "r_948ce97540fb", "r_949aab69f80f", "r_9b6c41e948a4", "r_a8fec348e5cd",
    "r_b3e1b7a41e82", "r_b6152c9139fc", "r_bb13fdf4589d", "r_cde4d13ac9ff", "r_d2eecc5bf8f1", "r_e07546c137e6",
    "r_e676d68938e6", "r_e7ee3f441bf0", "r_f31e52a8d762", "r_f44ef5a6c96b", "r_f92fa7fcb7dc",
]


def _size(x) -> int:
    return len(json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _srv():
    from mcp_server import server
    return server


# ---- truth table ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("row, expected", [
    ({"advertiser": "Lium", "tier": "Marketplace secure node", "interruptible": False}, True),
    ({"advertiser": "Lium", "tier": "Marketplace secure node (lowest minimum bill)", "interruptible": False}, True),
    ({"advertiser": "Lium", "tier": FLEX, "interruptible": False}, True),
    ({"advertiser": "Lium", "tier": "Marketplace spot node (interruptible)", "interruptible": True}, False),
    ({"advertiser": "Lium", "tier": "Marketplace spot node (interruptible)", "interruptible": False}, False),
    ({"advertiser": "Lium", "tier": "Marketplace secure node", "interruptible": True}, False),
    ({"advertiser": "Lium", "tier": "Marketplace secure node", "interruptible": None}, False),
    ({"advertiser": "Lium", "tier": "Marketplace secure node"}, False),
    ({"advertiser": "Lium", "tier": FLEX}, False),
    ({"advertiser": "Lium", "tier": "Marketplace node", "interruptible": False}, False),
    ({"advertiser": "Vast.ai", "tier": "Marketplace (median)", "interruptible": False, "price_status": "marketplace"}, False),
    ({"advertiser": "Vast.ai", "tier": "Marketplace secure node", "interruptible": False}, False),
    ({"advertiser": "RunPod", "tier": "Community Cloud", "interruptible": False}, False),
    ({"advertiser": "RunPod", "tier": "On-demand (Secure Cloud)", "interruptible": False}, True),
    ({"advertiser": "Lambda", "tier": "On-demand instance (1x GPU)"}, True),
    ({"advertiser": "Lambda", "tier": "Spot", "interruptible": True}, False),
])
def test_on_demand_for_filter_truth_table(row, expected):
    assert on_demand_for_filter(row) is expected


def test_published_lium_rows_follow_the_truth_table():
    lium = [r for r in FEED["rates"] if r.get("advertiser") == "Lium"]
    assert lium
    for r in lium:
        tier = r["tier"].lower()
        want = r.get("interruptible") is False and "spot" not in tier and ("secure" in tier or "flex" in tier)
        assert on_demand_for_filter(r) is want, (r["gpu"], r["tier"])


# ---- tier_class and rate_ids unchanged -----------------------------------------------------------------------

def test_tier_class_stays_marketplace_and_published_lium_rate_ids_are_unchanged():
    lium = [r for r in FEED["rates"] if r.get("advertiser") == "Lium"]
    for r in lium:
        if "secure" in r["tier"].lower() or "flex" in r["tier"].lower():
            assert tier_class(r) == "marketplace", (r["gpu"], r["tier"])
    assert tier_class({"advertiser": "Lium", "tier": FLEX, "interruptible": False}) == "marketplace"
    assert sorted(rate_id(r) for r in lium) == PUBLISHED_LIUM_RATE_IDS
    stored = [r.get("tier_class") for r in lium if "tier_class" in r]
    assert all(tc == tier_class(r) for tc, r in zip(stored, [r for r in lium if "tier_class" in r]))


# ---- compare_gpu_prices / find_available_gpus default on_demand_only=True ------------------------------------

def _lium_live_secure_or_flex(gpu_prefix: str, gpus: int) -> set:
    out = set()
    for r in FEED["rates"]:
        if r.get("advertiser") != "Lium" or not str(r.get("gpu", "")).upper().startswith(gpu_prefix):
            continue
        if on_demand_for_filter(r) and (r.get("min_gpus") or 1) <= gpus:
            av = r.get("availability")
            if isinstance(av, dict) and av.get("in_stock") is False:
                continue
            out.add(rate_id(r))
    return out


@pytest.mark.parametrize("gpu, gpus", [("H200", 1), ("L40S", 1), ("A100", 1), ("B300", 8), ("H100", 1)])
def test_compare_default_includes_lium_secure_flex_and_excludes_lium_spot(gpu, gpus):
    out = deals.compare_gpu_prices(FEED, gpu, 25, on_demand_only=True, gpus=gpus)
    ids = {r["rate_id"] for r in out["results"]}
    expected = _lium_live_secure_or_flex(gpu, gpus)
    assert expected, "feed fixture should carry live Lium secure/flex rows for this model"
    assert expected <= ids, (expected - ids)
    for r in out["results"]:
        assert on_demand_for_filter(r)
        if r["advertiser"] == "Lium":
            assert "spot" not in r["tier"].lower() and r["interruptible"] is False
            assert r["tier_class"] == "marketplace"
    lium_spot = {rate_id(r) for r in FEED["rates"] if r.get("advertiser") == "Lium" and "spot" in r["tier"].lower()}
    assert not (ids & lium_spot)


@pytest.mark.parametrize("gpu, gpus", [("H200", 1), ("L40S", 1), ("A100", 1), ("B300", 8)])
def test_find_available_default_includes_live_lium_secure_flex(gpu, gpus):
    S = _srv()
    out = S.find_available_gpus(gpu, gpus=gpus, mode="full")
    assert out["ok"] is True and out["on_demand_only"] is True
    listed = out["available"] + out["sold_out"]
    lium = [r for r in listed if r.get("advertiser") == "Lium"]
    # find_available_gpus rows do not carry interruptible; judge each listed row by its source feed row (same rate_id)
    by_id = {rate_id(r): r for r in FEED["rates"]}
    listed = [by_id.get(r["rate_id"], r) for r in listed]
    assert out["available"], (gpu, "expected live available rows")
    assert any(r.get("advertiser") == "Lium" for r in out["available"]), (gpu, "live Lium stock missing")
    for r in listed:
        assert on_demand_for_filter(r), (r.get("advertiser"), r.get("tier"))
        if r.get("advertiser") == "Lium":
            assert "spot" not in r["tier"].lower()
    assert lium


def test_explicit_on_demand_only_false_still_lists_lium_spot():
    out = deals.compare_gpu_prices(FEED, "H100", 25, on_demand_only=False)
    assert any(r["advertiser"] == "Lium" and "spot" in r["tier"].lower() for r in out["results"])


# ---- compact byte caps ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["brief", "full"])
def test_find_compact_h100_4gpu_stays_under_12000_bytes_and_keeps_every_row(mode):
    S = _srv()
    base = S.find_available_gpus("H100", gpus=4, mode=mode)
    comp = S.find_available_gpus("H100", gpus=4, mode=mode, compact=True)
    assert _size(comp) < 12000, (mode, _size(comp))
    for k in ("available", "sold_out"):
        assert [r["rate_id"] for r in comp[k]] == [r["rate_id"] for r in base[k]]
    assert any(r["advertiser"] == "Lium" for r in comp["available"])
    # repeated last-known fields are left off only when identical; the omission is declared
    rep = comp["compact_omitted"].get("repeated_row_fields")
    assert rep and "see" in rep
    for c, b in zip(comp["available"] + comp["sold_out"], base["available"] + base["sold_out"]):
        for lk, cur in (("last_known_at", "checked_at"), ("last_known_in_stock", "in_stock")):
            if lk in b and b[lk] != b.get(cur):
                assert c.get(lk) == b[lk]
            if lk in c:
                assert c[lk] == b[lk]
        if "rent_url" in c:
            assert c["rent_url"] == b["rent_url"]


def test_brief_compare_stays_under_2700_byte_cap():
    from tests.test_p45_marketplace_query import _BRIEF_ALLOWLISTED_CAP, _brief_without_allowlisted
    S = _srv()
    brief = S.compare_gpu_prices("A100 SXM", limit=8, mode="brief")
    allowlisted = len(json.dumps(brief)) - len(json.dumps(_brief_without_allowlisted(brief)))
    assert allowlisted <= _BRIEF_ALLOWLISTED_CAP == 2700, allowlisted
    for mode in ("brief", "full"):
        comp = S.find_available_gpus("H100", gpus=4, mode=mode, compact=True)
        assert _size(comp) < 12000, (mode, _size(comp))
