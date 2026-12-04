"""P83: every change event carries the per-GPU delta and the minimum-bill delta; resizes and re-keys are ONE event;
median/aggregate events say whether the set of offers behind the median changed (composition_changed)."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from core import gpu_history
from core.contract import EXTRA_PROPS, SPEC
from core.deals import CHANGE_KINDS, price_changes
from core.gpu_changes import build_changes, change_title, count_changes

ROOT = Path(__file__).resolve().parents[1]
DELTA_KEYS = ("per_gpu_delta_usd", "old_min_gpu_count", "new_min_gpu_count", "old_min_bill_usd_per_hour",
              "new_min_bill_usd_per_hour", "min_bill_delta_usd", "min_bill_delta_pct")
AGG_KEYS = ("aggregate", "composition_changed", "offer_count_before", "offer_count_after", "offer_count_delta")


def _row(vendor, gpu, tier, vram, n, price, key=None, **kw):
    r = {"vendor": vendor, "gpu": gpu, "tier": tier, "vram_gb": vram, "gpu_count": n, "hourly_usd": price,
         "status": "ranked", "source_url": "https://x.example/p", "verified_at": kw.pop("verified_at", "2026-11-29T00:00:00Z")}
    r["key"] = key or f"{vendor}|{gpu}|{tier}|{vram}|{n}"
    r.update(kw)
    return r


def _snaps(prev, cur):
    return [{"date": "2026-11-28", "rows": prev}, {"date": "2026-11-29", "rows": cur}]


def test_plain_price_move_has_both_deltas():
    prev = [_row("A", "H100", "On-demand", 80, 1, 2.0)]
    cur = [_row("A", "H100", "On-demand", 80, 1, 1.5)]
    d = build_changes(_snaps(prev, cur))
    assert len(d["changes"]) == 1
    c = d["changes"][0]
    assert c["change"] == "down" and c["change_kind"] == "price"
    assert c["per_gpu_delta_usd"] == -0.5
    assert c["old_min_gpu_count"] == c["new_min_gpu_count"] == 1
    assert (c["old_min_bill_usd_per_hour"], c["new_min_bill_usd_per_hour"]) == (2.0, 1.5)
    assert c["min_bill_delta_usd"] == -0.5 and c["min_bill_delta_pct"] == -25.0
    assert c["aggregate"] is False and c["composition_changed"] is None


def test_plain_price_move_on_whole_node_row_scales_min_bill():
    prev = [_row("Lium", "H100", "Marketplace secure node", 80, 4, 1.0, min_gpus=4)]
    cur = [_row("Lium", "H100", "Marketplace secure node", 80, 4, 1.25, min_gpus=4)]
    c = build_changes(_snaps(prev, cur))["changes"][0]
    assert c["change_kind"] == "price"
    assert c["per_gpu_delta_usd"] == 0.25
    assert (c["old_min_bill_usd_per_hour"], c["new_min_bill_usd_per_hour"]) == (4.0, 5.0)
    assert c["min_bill_delta_usd"] == 1.0 and c["min_bill_delta_pct"] == 25.0


def test_resize_is_one_event_with_zero_per_gpu_delta_and_min_bill_delta():
    # Colony/scraplingdata example shape: RTX PRO 6000 Server spot $1.70 x4 -> $1.70 x2
    prev = [_row("Lium", "RTX PRO 6000 Server", "Marketplace spot node", 96, 4, 1.7, min_gpus=4, min_rentable_gpu_count=4)]
    cur = [_row("Lium", "RTX PRO 6000 Server", "Marketplace spot node", 96, 2, 1.7, min_gpus=2, min_rentable_gpu_count=2)]
    d = build_changes(_snaps(prev, cur))
    assert len(d["changes"]) == 1, "a resize must not be a new row plus a removed row"
    c = d["changes"][0]
    assert c["change"] == "resize" and c["change_kind"] == "resize"
    assert c["per_gpu_delta_usd"] == 0.0
    assert (c["old_min_gpu_count"], c["new_min_gpu_count"]) == (4, 2)
    assert (c["old_min_bill_usd_per_hour"], c["new_min_bill_usd_per_hour"]) == (6.8, 3.4)
    assert c["min_bill_delta_usd"] == -3.4 and c["min_bill_delta_pct"] == -50.0
    assert c["previous_gpu_count"] == 4 and c["gpu_count"] == 2 and c["previous_key"].endswith("|4")
    assert d["counts"]["resize"] == 1 and d["counts"]["new"] == d["counts"]["removed"] == d["counts"]["rekey"] == 0
    assert "minimum bill $6.80/hr → $3.40/hr" in change_title(c)


def test_resize_with_price_move_keeps_both_kind_and_both_deltas():
    # H100 SXM spot lowest-min-bill $2.00 x2 -> $4.60 x1: per-GPU up, minimum bill up less
    prev = [_row("Lium", "H100 SXM", "Marketplace spot node", 80, 2, 2.0, min_gpus=2)]
    cur = [_row("Lium", "H100 SXM", "Marketplace spot node", 80, 1, 4.6)]
    d = build_changes(_snaps(prev, cur))
    assert len(d["changes"]) == 1
    c = d["changes"][0]
    assert c["change"] == "up" and c["change_kind"] == "both"
    assert c["per_gpu_delta_usd"] == 2.6
    assert (c["old_min_bill_usd_per_hour"], c["new_min_bill_usd_per_hour"]) == (4.0, 4.6)
    assert c["min_bill_delta_usd"] == 0.6 and c["min_bill_delta_pct"] == 15.0
    assert "minimum bill $4.00/hr → $4.60/hr" in change_title(c)


def test_unknown_minimum_is_null_never_guessed():
    # A multi-GPU row with no recorded minimum (older snapshot format): min bill is unknown, not n x price.
    prev = [_row("Lium", "H200", "Marketplace secure node", 141, 8, 3.5)]
    cur = [_row("Lium", "H200", "Marketplace secure node", 141, 1, 4.154)]
    c = build_changes(_snaps(prev, cur))["changes"][0]
    assert c["per_gpu_delta_usd"] == 0.654
    assert c["old_min_gpu_count"] is None and c["old_min_bill_usd_per_hour"] is None
    assert c["min_bill_delta_usd"] is None and c["min_bill_delta_pct"] is None
    assert c["new_min_bill_usd_per_hour"] == 4.154
    assert "minimum bill" not in change_title(c)


def test_rekey_same_offer_new_series_key_is_one_rekey_event():
    # Same offer (provider/GPU/tier/size/price), recorded under a different raw series key.
    prev = [_row("RunPod", "H100", "Secure Cloud", 80, 1, 2.5, key="RunPod|H100|Secure Cloud|80|1")]
    cur = [_row("RunPod", "H100", "On-demand (Secure Cloud)", 80, 1, 2.5, key="RunPod|H100|On-demand (Secure Cloud)|80|1")]
    d = build_changes(_snaps(prev, cur))
    assert len(d["changes"]) == 1
    c = d["changes"][0]
    assert c["change"] == "rekey" and c["change_kind"] == "rekey"
    assert c["previous_key"] == "RunPod|H100|Secure Cloud|80|1" and c["key"].endswith("|80|1")
    assert "previous_gpu_count" not in c
    assert c["per_gpu_delta_usd"] == 0.0 and c["min_bill_delta_usd"] == 0.0
    assert d["counts"]["rekey"] == 1 and d["counts"]["resize"] == d["counts"]["new"] == d["counts"]["removed"] == 0
    assert d["counts"]["up"] == d["counts"]["down"] == 0
    assert "re-keyed" in change_title(c)


def test_rekey_with_price_difference_is_still_one_rekey_event_with_previous_key():
    prev = [_row("RunPod", "H100", "Secure Cloud", 80, 1, 2.5, key="RunPod|H100|Secure Cloud|80|1")]
    cur = [_row("RunPod", "H100", "On-demand (Secure Cloud)", 80, 1, 2.0, key="RunPod|H100|On-demand (Secure Cloud)|80|1")]
    d = build_changes(_snaps(prev, cur))
    assert len(d["changes"]) == 1
    c = d["changes"][0]
    assert c["change"] == "rekey" and c["change_kind"] == "rekey" and c["previous_key"] == "RunPod|H100|Secure Cloud|80|1"
    assert c["old_hourly_usd"] == 2.5 and c["new_hourly_usd"] == 2.0 and c["pct"] == -20.0
    assert c["per_gpu_delta_usd"] == -0.5 and c["min_bill_delta_usd"] == -0.5
    assert d["counts"]["rekey"] == 1 and d["counts"]["down"] == d["counts"]["up"] == 0
    assert "not classified as a price move" in change_title(c)


def test_bjorn_shape_b200_6_00_vs_6_45_is_one_rekey_not_add_plus_remove():
    # Fixture modeled on the reported shape (B200 $6.00 vs $6.45, same offer family and size, different series key).
    prev = [_row("Lium", "B200", "Marketplace secure node", 192, 1, 6.0, key="Lium|B200|Marketplace secure node|192|1|a")]
    cur = [_row("Lium", "B200", "Marketplace secure node", 192, 1, 6.45, key="Lium|B200|Marketplace secure node|192|1|b")]
    d = build_changes(_snaps(prev, cur))
    assert [c["change"] for c in d["changes"]] == ["rekey"]
    c = d["changes"][0]
    assert c["change_kind"] == "rekey" and c["previous_key"].endswith("|a") and c["key"].endswith("|b")
    assert c["per_gpu_delta_usd"] == 0.45 and c["min_bill_delta_usd"] == 0.45
    assert d["counts"]["new"] == d["counts"]["removed"] == 0 and d["counts"]["rekey"] == 1
    row = price_changes(d, None, since=None)["changes"][0]
    assert row["direction"] == "rekey" and row["change_kind"] == "rekey" and row["previous_key"].endswith("|a")


def test_bjorn_shape_lium_rtx5090_secure_8x_min_4_00_to_3x_min_1_50_is_one_resize():
    # per-GPU $0.50 on both days: 8 x 0.50 = $4.00/h minimum, 3 x 0.50 = $1.50/h minimum.
    t = "Marketplace secure node"
    prev = [_row("Lium", "RTX 5090", t, 32, 8, 0.5, min_gpus=8, min_rentable_gpu_count=8)]
    cur = [_row("Lium", "RTX 5090", t, 32, 3, 0.5, min_gpus=3, min_rentable_gpu_count=3)]
    d = build_changes(_snaps(prev, cur))
    assert len(d["changes"]) == 1
    c = d["changes"][0]
    assert c["change"] == "resize" and c["change_kind"] == "resize"
    assert c["per_gpu_delta_usd"] == 0.0
    assert (c["old_min_bill_usd_per_hour"], c["new_min_bill_usd_per_hour"]) == (4.0, 1.5)
    assert c["min_bill_delta_usd"] == -2.5 and c["min_bill_delta_pct"] == -62.5
    assert d["counts"]["resize"] == 1 and d["counts"]["new"] == d["counts"]["removed"] == 0
    row = price_changes(d, None, since=None)["changes"][0]
    assert row["direction"] == "resize" and row["min_bill_delta_usd"] == -2.5 and row["per_gpu_delta_usd"] == 0.0


def test_ambiguous_pairs_and_true_new_removed_still_not_paired_and_carry_nulls():
    prev = [_row("Lium", "H100", "Marketplace secure node", 80, 1, 1.0), _row("Lium", "H100", "Marketplace secure node", 80, 8, 0.9, min_gpus=8)]
    cur = [_row("Lium", "H100", "Marketplace secure node", 80, 4, 1.1, min_gpus=4)]
    d = build_changes(_snaps(prev, cur))
    assert sorted(c["change"] for c in d["changes"]) == ["new", "removed", "removed"]
    new = next(c for c in d["changes"] if c["change"] == "new")
    assert new["per_gpu_delta_usd"] is None and new["old_min_bill_usd_per_hour"] is None
    assert new["new_min_bill_usd_per_hour"] == 4.4 and new["min_bill_delta_usd"] is None


def test_region_in_family_key_keeps_regions_apart():
    a = _row("V", "H100", "On-demand", 80, 1, 2.0, region="us")
    b = _row("V", "H100", "On-demand", 80, 2, 2.0, region="eu")
    from core.gpu_changes import family_key
    assert family_key(a) != family_key(b)
    d = build_changes(_snaps([a], [b]))
    assert sorted(c["change"] for c in d["changes"]) == ["new", "removed"]


def test_history_events_carry_both_deltas():
    prev = [_row("Lium", "H100", "Marketplace secure node", 80, 4, 1.0, min_gpus=4)]
    cur = [_row("Lium", "H100", "Marketplace secure node", 80, 4, 1.25, min_gpus=4)]
    for r in prev + cur:
        r.update(price_usd=r["hourly_usd"], billing_unit="hourly")
    h = gpu_history.build_history(_snaps(prev, cur))
    c = h["changes"][0]
    assert c["per_gpu_delta_usd"] == 0.25 and c["min_bill_delta_usd"] == 1.0
    rows = price_changes(None, h, since="2026-11-01")["changes"]
    assert rows[0]["per_gpu_delta_usd"] == 0.25 and rows[0]["from_min_bill_usd_per_hour"] == 4.0
    assert rows[0]["to_min_bill_usd_per_hour"] == 5.0 and rows[0]["min_bill_delta_usd"] == 1.0
    cur_page = price_changes(None, h, cursor=None or "eyJ2IjoxLCJzZXEiOjAsImVpZCI6bnVsbH0")["changes"]
    assert cur_page[0]["min_bill_delta_usd"] == 1.0


def test_mcp_rows_serializers_and_schema_expose_fields():
    prev = [_row("Lium", "H100", "Marketplace spot node", 80, 4, 1.7, min_gpus=4),
            _row("RunPod", "A100", "Secure Cloud", 80, 1, 1.0, key="RunPod|A100|Secure Cloud|80|1")]
    cur = [_row("Lium", "H100", "Marketplace spot node", 80, 2, 1.7, min_gpus=2),
           _row("RunPod", "A100", "On-demand (Secure Cloud)", 80, 1, 1.0, key="RunPod|A100|On-demand (Secure Cloud)|80|1")]
    latest = build_changes(_snaps(prev, cur))
    rows = price_changes(latest, None, since=None)["changes"]
    by = {r["gpu"]: r for r in rows}
    assert by["H100"]["direction"] == "resize" and by["H100"]["change_kind"] == "resize"
    assert by["H100"]["from_min_bill_usd_per_hour"] == 6.8 and by["H100"]["to_min_bill_usd_per_hour"] == 3.4
    assert by["H100"]["min_bill_delta_usd"] == -3.4 and by["H100"]["per_gpu_delta_usd"] == 0.0
    assert by["H100"]["from_min_gpu_count"] == 4 and by["H100"]["to_min_gpu_count"] == 2
    assert by["A100"]["direction"] == "rekey" and by["A100"]["change_kind"] == "rekey"
    assert "rekey" in CHANGE_KINDS
    assert [r["gpu"] for r in price_changes(latest, None, since=None, kinds=["rekey"])["changes"]] == ["A100"]
    props = EXTRA_PROPS["get_price_changes"]["changes"]["items"]["properties"]
    mcp_keys = ("per_gpu_delta_usd", "from_min_gpu_count", "to_min_gpu_count", "from_min_bill_usd_per_hour",
                "to_min_bill_usd_per_hour", "min_bill_delta_usd", "min_bill_delta_pct") + AGG_KEYS
    for k in mcp_keys:
        assert k in props, k
        assert k in SPEC["get_price_changes"][4], k
    assert "rekey" in props["change_kind"]["enum"]
    # every MCP row key we emit for these fields is typed in the schema
    for r in rows:
        for k in mcp_keys:
            assert k in r


def test_feed_json_and_rss_are_serializable_with_new_fields():
    from core.gpu_changes import rss
    prev = [_row("Lium", "H100", "Marketplace spot node", 80, 4, 1.7, min_gpus=4)]
    cur = [_row("Lium", "H100", "Marketplace spot node", 80, 2, 1.7, min_gpus=2)]
    doc = build_changes(_snaps(prev, cur))
    assert json.loads(json.dumps(doc))["changes"][0]["min_bill_delta_usd"] == -3.4
    assert "minimum bill" in rss(doc, "https://example.test")
    assert count_changes(doc["changes"])["resize"] == 1


# --- composition_changed (jixing-ma, Brain #1603: Vast.ai median +8.1% may be hosts newly verified) -----------------

def _med(n, price, lo, **kw):
    return _row("Vast.ai", "RTX 4090", "On-demand (median of verified listings)", 24, 1, price,
                key="Vast.ai|RTX 4090|median|24|1", price_status="marketplace", offer_count=n, lowest_offer_usd=lo, **kw)


def test_median_move_with_changed_host_count_is_flagged_composition_changed():
    # +8.1%: median 0.40 -> 0.4324 while 4 more offers were counted (denominator change)
    d = build_changes(_snaps([_med(10, 0.40, 0.30)], [_med(14, 0.4324, 0.30)]))
    c = d["changes"][0]
    assert c["change"] == "up" and c["pct"] == 8.1
    assert c["aggregate"] is True and c["composition_changed"] is True
    assert (c["offer_count_before"], c["offer_count_after"], c["offer_count_delta"]) == (10, 14, 4)
    assert c["composition_flag"] == "mixed"
    assert d["counts"]["mixed"] == 1 and d["counts"]["up"] == 0


def test_median_move_with_same_count_and_matching_min_is_not_composition_changed():
    c = build_changes(_snaps([_med(10, 0.40, 0.30)], [_med(10, 0.43, 0.32)]))["changes"][0]
    assert c["composition_flag"] == "price"
    assert c["aggregate"] is True and c["composition_changed"] is False
    assert c["offer_count_delta"] == 0


def test_median_move_with_unrecorded_previous_count_is_unknown_never_guessed():
    prev = _med(10, 0.40, 0.30)
    del prev["offer_count"], prev["lowest_offer_usd"]
    c = build_changes(_snaps([prev], [_med(10, 0.43, 0.32)]))["changes"][0]
    assert c["aggregate"] is True and c["composition_changed"] is None
    assert c["offer_count_before"] is None and c["offer_count_after"] == 10 and c["offer_count_delta"] is None


def test_non_aggregate_rows_report_aggregate_false_and_null_composition():
    c = build_changes(_snaps([_row("A", "H100", "On-demand", 80, 1, 2.0)], [_row("A", "H100", "On-demand", 80, 1, 2.2)]))["changes"][0]
    assert (c["aggregate"], c["composition_changed"], c["offer_count_delta"]) == (False, None, None)


def test_history_and_mcp_rows_carry_composition_changed():
    prev, cur = _med(10, 0.40, 0.30), _med(14, 0.4324, 0.30)
    for r in (prev, cur):
        r.update(price_usd=r["hourly_usd"], billing_unit="hourly")
    h = gpu_history.build_history(_snaps([prev], [cur]))
    assert h["changes"][0]["composition_changed"] is True and h["changes"][0]["offer_count_delta"] == 4
    row = price_changes(None, h, since="2026-11-01")["changes"][0]
    assert row["composition_changed"] is True and row["offer_count_before"] == 10 and row["offer_count_after"] == 14
    latest = build_changes(_snaps([prev], [cur]))
    row = price_changes(latest, None, since=None)["changes"][0]
    assert row["composition_changed"] is True and row["offer_count_delta"] == 4


def test_watch_prices_prints_min_bill_for_resize():
    spec = importlib.util.spec_from_file_location("wp83", ROOT / "examples" / "gpu-price-watcher" / "watch_prices.py")
    pytest.importorskip("mcp")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    row = {"from_hourly_usd": 1.7, "to_hourly_usd": 1.7, "change_pct": None, "direction": "resize",
           "previous_gpu_count": 4, "gpu_count": 2, "from_min_bill_usd_per_hour": 6.8, "to_min_bill_usd_per_hour": 3.4}
    assert m.format_move(row) == "$1.7 -> $1.7/hr (instance size changed 4x to 2x GPUs, minimum bill $6.8 -> $3.4/hr)"
    assert "re-keyed" in m.format_move({"from_hourly_usd": 1.0, "to_hourly_usd": 1.0, "change_pct": None, "direction": "rekey"})
    assert "rate +7.5%" in m.format_move({"from_hourly_usd": 6.0, "to_hourly_usd": 6.45, "change_pct": 7.5, "direction": "rekey"})
    old = {k: v for k, v in row.items() if "min_bill" not in k}  # older rows: format unchanged
    assert m.format_move(old) == "$1.7 -> $1.7/hr (instance size changed 4x to 2x GPUs)"


# --- fixed host cohort for median events (Bjorn: Vast verified hosts 33 -> 37, median $0.4326 -> $0.4678) ----------

COHORT_NONE = ("host_cohort_basis", "hosts_shared", "hosts_added", "hosts_removed", "cohort_median_old_usd",
               "cohort_median_new_usd", "cohort_delta_usd", "cohort_delta_pct")


def test_bjorn_vast_33_to_37_median_flags_composition_and_says_cohort_not_computable():
    # Modeled on the reported shape. The daily price snapshots record the median, lowest offer and listing count only,
    # so the fixed-cohort delta cannot be computed: explicit nulls plus a reason, never an estimate.
    d = build_changes(_snaps([_med(33, 0.4326, 0.30)], [_med(37, 0.4678, 0.30)]))
    c = d["changes"][0]
    assert c["pct"] == 8.1 and c["composition_changed"] is True and c["composition_flag"] == "mixed"
    assert (c["offer_count_before"], c["offer_count_after"], c["offer_count_delta"]) == (33, 37, 4)
    assert c["host_cohort_basis"] == "vast_machine_id"
    assert c["hosts_added"] is None and c["hosts_removed"] is None and c["hosts_shared"] is None
    assert c["cohort_median_old_usd"] is None and c["cohort_delta_pct"] is None
    assert c["cohort_unavailable_reason"] == "host_ids_not_recorded"
    assert d["counts"]["up"] == 0 and d["counts"]["mixed"] == 1  # not counted as a price rise
    assert "not classified as a price move" in change_title(c)


def _hosts(ids, prices):
    return {"machine_ids": list(ids), "host_prices_usd": dict(zip(map(str, ids), prices))}


def test_fixed_cohort_headline_when_ids_and_prices_are_recorded():
    # Synthetic fixture (no live data): 4 hosts stay at the same prices, 2 pricier hosts join, so the snapshot median
    # moves while the fixed-cohort median does not.
    old = _med(4, 0.40, 0.30, **_hosts([1, 2, 3, 4], [0.30, 0.38, 0.42, 0.50]))
    new = _med(6, 0.44, 0.30, **_hosts([1, 2, 3, 4, 5, 6], [0.30, 0.38, 0.42, 0.50, 0.60, 0.70]))
    c = build_changes(_snaps([old], [new]))["changes"][0]
    assert c["pct"] == 10.0 and c["composition_changed"] is True
    assert (c["hosts_shared"], c["hosts_added"], c["hosts_removed"]) == (4, 2, 0)
    assert (c["cohort_median_old_usd"], c["cohort_median_new_usd"]) == (0.4, 0.4)
    assert c["cohort_delta_usd"] == 0.0 and c["cohort_delta_pct"] == 0.0 and c["cohort_unavailable_reason"] is None
    assert (c["offer_count_before"], c["offer_count_after"]) == (4, 6)


def test_cohort_real_repricing_on_shared_hosts_shows_in_cohort_delta():
    old = _med(3, 0.40, 0.30, **_hosts([1, 2, 3], [0.30, 0.40, 0.50]))
    new = _med(3, 0.44, 0.33, **_hosts([1, 2, 3], [0.33, 0.44, 0.55]))
    c = build_changes(_snaps([old], [new]))["changes"][0]
    assert c["composition_flag"] == "price" and c["composition_changed"] is False
    assert (c["hosts_added"], c["hosts_removed"]) == (0, 0)
    assert c["cohort_delta_usd"] == 0.04 and c["cohort_delta_pct"] == 10.0


def test_cohort_ids_without_prices_gives_added_removed_but_null_cohort_median():
    old = _med(3, 0.40, 0.30, machine_ids=[1, 2, 3])
    new = _med(3, 0.44, 0.30, machine_ids=[2, 3, 9])
    c = build_changes(_snaps([old], [new]))["changes"][0]
    assert (c["hosts_shared"], c["hosts_added"], c["hosts_removed"]) == (2, 1, 1)
    assert c["composition_changed"] is True  # the host set differs even though the count did not
    assert c["cohort_delta_pct"] is None and c["cohort_unavailable_reason"] == "host_prices_not_recorded"


def test_cohort_no_shared_hosts_and_non_aggregates():
    old = _med(2, 0.40, 0.30, **_hosts([1, 2], [0.3, 0.5]))
    new = _med(2, 0.50, 0.40, **_hosts([7, 8], [0.4, 0.6]))
    c = build_changes(_snaps([old], [new]))["changes"][0]
    assert c["cohort_unavailable_reason"] == "no_shared_hosts" and c["hosts_shared"] == 0 and c["cohort_delta_pct"] is None
    plain = build_changes(_snaps([_row("A", "H100", "On-demand", 80, 1, 2.0)], [_row("A", "H100", "On-demand", 80, 1, 2.2)]))["changes"][0]
    assert all(plain[k] is None for k in COHORT_NONE) and plain["cohort_unavailable_reason"] is None


def test_cohort_fields_in_history_mcp_rows_and_schema():
    old = _med(3, 0.40, 0.30, **_hosts([1, 2, 3], [0.30, 0.40, 0.50]))
    new = _med(3, 0.44, 0.33, **_hosts([1, 2, 3], [0.33, 0.44, 0.55]))
    for r in (old, new):
        r.update(price_usd=r["hourly_usd"], billing_unit="hourly")
    h = gpu_history.build_history(_snaps([old], [new]))
    assert h["changes"][0]["cohort_delta_pct"] == 10.0
    row = price_changes(None, h, since="2026-11-01")["changes"][0]
    assert row["cohort_delta_pct"] == 10.0 and row["hosts_shared"] == 3
    row = price_changes(build_changes(_snaps([old], [new])), None, since=None)["changes"][0]
    assert row["cohort_delta_usd"] == 0.04 and row["cohort_unavailable_reason"] is None
    props = EXTRA_PROPS["get_price_changes"]["changes"]["items"]["properties"]
    for k in COHORT_NONE + ("cohort_unavailable_reason",):
        assert k in props and k in SPEC["get_price_changes"][4], k
    assert set(props["cohort_unavailable_reason"]["enum"]) == {"no_host_id_basis", "host_ids_not_recorded",
                                                              "host_prices_not_recorded", "no_shared_hosts", None}
