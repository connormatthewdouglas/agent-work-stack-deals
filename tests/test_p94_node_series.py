"""P94 (vina, Colony 82d45513, Brain #1767): node-id series start, and the structural vs collector_gap cause split
for missing old-side node ids. Built output must equal the published files."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import contract  # noqa: E402
from core import gpu_changes as GC  # noqa: E402
from core import gpu_history as H  # noqa: E402
from core import node_series as NS  # noqa: E402
from core.deals import gpu_history_view, price_changes  # noqa: E402
from core.rekey_events import is_rekey  # noqa: E402

NOT_REC = "node_id_not_recorded_in_snapshot"


def _row(vendor="Lium", gpu="H100", price=1.0, node=None, tier="Marketplace secure node", **extra):
    r = {"key": f"{vendor}|{gpu}|{tier}|80|1", "vendor": vendor, "gpu": gpu, "tier": tier, "vram_gb": 80,
         "gpu_count": 1, "billing_unit": "hourly", "price_usd": price, "hourly_usd": price, "status": "ranked",
         "verified_at": "2026-12-01T00:00:00Z", "source_url": "https://example.com/p"}
    if node:
        r["node_id"] = node
    r.update(extra)
    return r


def _snap(day, *rows):
    return {"schema": "x", "date": day, "rows": list(rows)}


def _hist_series(h, vendor="Lium", gpu="H100"):
    return next(s for s in h["series"] if s["vendor"] == vendor and s["gpu"] == gpu)


# ---- series start ----------------------------------------------------------------------------------------------

def test_series_start_is_first_snapshot_that_recorded_a_node_id_and_earlier_history_is_unlabeled():
    snaps = [_snap("2026-12-01", _row(price=1.0)),
             _snap("2026-12-02", _row(price=1.2)),
             _snap("2026-12-03", _row(price=1.5, node="n1")),
             _snap("2026-12-04", _row(price=1.5)),            # after the start: this snapshot recorded none
             _snap("2026-12-05", _row(price=1.7, node="n2"))]
    h = H.build_history(snaps)
    s = _hist_series(h)
    assert s["node_id_start"] == {"date": "2026-12-03", "snapshot_id": h["snapshot_ids"][2], "node_id": "n1"}
    assert s["node_id_start_null_reason"] is None
    assert s["node_id_unlabeled_before"] == "2026-12-03" and s["node_id_unlabeled_snapshots"] == 2
    pts = {p["date"]: p for p in s["points"]}
    assert (pts["2026-12-01"]["node_id"], pts["2026-12-01"]["node_id_null_reason"]) == (None, "before_node_id_series_start")
    assert (pts["2026-12-02"]["node_id"], pts["2026-12-02"]["node_id_null_reason"]) == (None, "before_node_id_series_start")
    assert (pts["2026-12-03"]["node_id"], pts["2026-12-03"]["node_id_null_reason"]) == ("n1", None)
    assert "2026-12-04" not in pts  # no price change, so no point; the series-level start is authoritative
    assert (pts["2026-12-05"]["node_id"], pts["2026-12-05"]["node_id_null_reason"]) == ("n2", None)


def test_series_that_never_recorded_an_id_is_null_with_a_reason_not_zero_or_a_guess():
    h = H.build_history([_snap("2026-12-01", _row("Verda", price=1.0)), _snap("2026-12-02", _row("Verda", price=1.1))])
    s = _hist_series(h, "Verda")
    assert s["node_id_start"] is None and s["node_id_start_null_reason"] == "node_id_never_recorded_for_series"
    assert s["node_id_unlabeled_before"] is None and s["node_id_unlabeled_snapshots"] == 2
    assert all(p["node_id"] is None and p["node_id_null_reason"] == NOT_REC for p in s["points"])


def test_series_present_from_its_first_day_with_an_id_has_nothing_unlabeled():
    h = H.build_history([_snap("2026-12-01", _row(node="n1")), _snap("2026-12-02", _row(price=2.0, node="n1"))])
    s = _hist_series(h)
    assert s["node_id_start"]["date"] == "2026-12-01"
    assert s["node_id_unlabeled_before"] is None and s["node_id_unlabeled_snapshots"] == 0


def test_removed_point_has_no_snapshot_row_reason():
    h = H.build_history([_snap("2026-12-01", _row(node="n1"), _row("Other", price=1.0)),
                         _snap("2026-12-02", _row("Other", price=1.0))])
    pts = _hist_series(h)["points"]
    assert pts[-1]["status"] == "removed"
    assert (pts[-1]["node_id"], pts[-1]["node_id_null_reason"]) == (None, "removed_no_snapshot_row")


def test_node_id_is_read_only_from_the_snapshot_row():
    # a node id inside a URL or on another series is never used
    r = _row(price=1.0, rent_url="https://lium.ai/node/zzz")
    h = H.build_history([_snap("2026-12-01", r), _snap("2026-12-02", _row("Lium", "A100", node="other"), r)])
    assert _hist_series(h)["node_id_start"] is None


# ---- cause classification --------------------------------------------------------------------------------------

def _profiles(*snaps):
    return NS.provider_profiles(list(snaps))


def test_classify_every_basis():
    ids_d2 = _snap("2026-12-02", _row(node="n"))
    miss_d1 = _snap("2026-12-01", _row(price=1.0), _row(gpu="A100"))
    miss_d3 = _snap("2026-12-03", _row(price=1.0))
    miss_d4 = _snap("2026-12-04", _row(price=1.0))
    ids_d5 = _snap("2026-12-05", _row(node="n"))
    pr = _profiles(miss_d1, ids_d2, miss_d3, miss_d4, ids_d5)
    row = _row()
    # before the provider's first id date: structural
    assert NS.classify_old_side(row, "2026-12-01", pr) == ("structural", "before_provider_node_id_start")
    # a snapshot that recorded ids on other rows of the provider but not this one: collector gap
    both = _snap("2026-12-06", _row(node="n"), _row(gpu="A100"))
    pr2 = _profiles(miss_d1, ids_d2, both)
    assert NS.classify_old_side(_row(gpu="A100"), "2026-12-06", pr2) == ("collector_gap", "snapshot_has_ids_on_other_rows")
    # no ids in the snapshot, but ids on an earlier and a later one: collector gap
    assert NS.classify_old_side(row, "2026-12-03", pr) == ("collector_gap", "provider_recorded_ids_before_and_after")
    assert NS.classify_old_side(row, "2026-12-04", pr) == ("collector_gap", "provider_recorded_ids_before_and_after")
    # ids earlier, none at or after: unknowable, cause null with a basis
    pr3 = _profiles(ids_d2, miss_d3, miss_d4)
    assert NS.classify_old_side(row, "2026-12-03", pr3) == (None, "provider_recorded_ids_earlier_not_later")
    # a provider that never recorded an id: structural
    assert NS.classify_old_side(_row("Verda"), "2026-12-03", pr) == ("structural", "provider_never_recorded_node_id")
    # a marketplace aggregate has no single node, even for a provider that records ids
    agg = _row(price_status="marketplace", offer_count=12)
    assert NS.classify_old_side(agg, "2026-12-06", pr2) == ("structural", "aggregate_row_no_single_node")
    # not applicable: no old row, or the old row recorded an id
    assert NS.classify_old_side(None, "2026-12-03", pr) == (None, None)
    assert NS.classify_old_side(_row(node="x"), "2026-12-02", pr) == (None, None)


def test_every_basis_maps_to_exactly_one_cause_in_the_definitions():
    assert set(NS.DEFINITIONS["bases"]) == set(NS.BASES)
    assert {c for c in NS.BASES.values()} == {"structural", "collector_gap", None}


def test_provider_that_starts_recording_later_does_not_turn_earlier_misses_into_gaps():
    pr = _profiles(_snap("2026-12-01", _row(price=1.0)), _snap("2026-12-02", _row(node="n")))
    assert NS.classify_old_side(_row(), "2026-12-01", pr)[0] == "structural"


# ---- change rows, history rows, rekeys -------------------------------------------------------------------------

def _gap_snaps():
    """Lium records ids on 12-01 and 12-03; on 12-02 the collector missed them. Verda never records one."""
    return [_snap("2026-12-01", _row(price=1.0, node="n"), _row("Verda", price=1.0)),
            _snap("2026-12-02", _row(price=1.0), _row("Verda", price=1.0)),
            _snap("2026-12-03", _row(price=2.0, node="n"), _row("Verda", price=2.0)),
            _snap("2026-12-04", _row(price=3.0, node="n"), _row("Verda", price=3.0))]


def test_history_rows_carry_cause_and_basis():
    h = H.build_history(_gap_snaps())
    by = {(c["vendor"], c["date"]): c for c in h["changes"]}
    gap = by[("Lium", "2026-12-03")]  # old row is the 12-02 snapshot, which missed the id
    assert gap["old_node_id_null_reason"] == NOT_REC
    assert (gap["old_node_id_null_cause"], gap["old_node_id_null_cause_basis"]) == ("collector_gap", "provider_recorded_ids_before_and_after")
    ok = by[("Lium", "2026-12-04")]  # old row recorded an id: not applicable
    assert ok["old_node_id"] == "n" and ok["old_node_id_null_cause"] is None and ok["old_node_id_null_cause_basis"] is None
    verda = by[("Verda", "2026-12-03")]
    assert (verda["old_node_id_null_cause"], verda["old_node_id_null_cause_basis"]) == ("structural", "provider_never_recorded_node_id")


def test_feed_events_carry_cause_for_up_removed_new_and_structural():
    a = _snap("2026-12-02", _row(price=1.0), _row("Verda", gpu="B", price=1.0), _row(gpu="Gone", price=1.0))
    b = _snap("2026-12-03", _row(price=2.0, node="n"), _row("Verda", gpu="B", price=2.0), _row(gpu="Fresh", price=1.0, node="m"))
    pr_extra = _snap("2026-12-01", _row(price=1.0, node="n"))
    d = GC.build_changes([pr_extra, a, b])
    ev = {(e["vendor"], e["gpu"], e["change"]): e for e in d["changes"]}
    up = ev[("Lium", "H100", "up")]
    assert (up["old_node_id_null_cause"], up["old_node_id_null_cause_basis"]) == ("collector_gap", "provider_recorded_ids_before_and_after")
    removed = ev[("Lium", "Gone", "removed")]
    assert removed["old_node_id_null_reason"] == NOT_REC
    assert (removed["old_node_id_null_cause"], removed["old_node_id_null_cause_basis"]) == ("collector_gap", "provider_recorded_ids_before_and_after")
    new = ev[("Lium", "Fresh", "new")]
    assert new["old_node_id_null_reason"] == "no_previous_side"
    assert new["old_node_id_null_cause"] is None and new["old_node_id_null_cause_basis"] is None
    verda = ev[("Verda", "B", "up")]
    assert verda["old_node_id_null_cause"] == "structural"


def test_rekey_rows_carry_cause_fields():
    old_key = "RunPod|A100 PCIe|Community Cloud|80|1"
    new_key = "RunPod|A100 PCIe|On-demand (Community Cloud)|80|1"
    a = {"date": "2026-10-28", "rows": [{**_row("RunPod", "A100 PCIe", tier="Community Cloud"), "key": old_key, "stored_key": old_key}]}
    b = {"date": "2026-10-29", "rows": [{**_row("RunPod", "A100 PCIe", tier="On-demand (Community Cloud)"), "key": new_key, "stored_key": new_key}]}
    # mimic load_snapshots canonicalisation of the old tier label
    a["rows"][0]["tier"] = H.TIER_ALIASES.get("Community Cloud", "Community Cloud")
    a["rows"][0]["key"] = H.series_key("RunPod", "A100 PCIe", a["rows"][0]["tier"], 80, 1)
    h = H.build_history([a, b])
    rk = [c for c in h["changes"] if is_rekey(c)]
    assert len(rk) == 1
    assert rk[0]["old_node_id_null_reason"] == NOT_REC
    assert (rk[0]["old_node_id_null_cause"], rk[0]["old_node_id_null_cause_basis"]) == ("structural", "provider_never_recorded_node_id")


def test_node_ids_never_change_seq_event_id_or_last_seq():
    """Additive only: the same snapshots with node ids stripped number every price move identically."""
    snaps = _gap_snaps()
    stripped = copy.deepcopy(snaps)
    for s in stripped:
        for r in s["rows"]:
            r.pop("node_id", None)
    a, b = H.build_history(snaps), H.build_history(stripped)
    pick = lambda h: [(c["event_id"], c["seq"], c["from_hourly_usd"], c["to_hourly_usd"]) for c in h["changes"]]
    assert pick(a) == pick(b) and a["last_seq"] == b["last_seq"]


# ---- split document --------------------------------------------------------------------------------------------

def test_split_doc_counts_and_unknowable_are_never_fabricated():
    snaps = _gap_snaps()
    doc = NS.build_split_doc(snaps)
    lat = doc["latest"]
    assert lat["events_total"] == 2 and lat["old_node_id_missing_total"] == 1   # Verda (old row has no id); Lium's old row has one
    assert lat["old_node_id_missing_by_cause"] == {"structural": 1, "collector_gap": 0, "unknowable": 0}
    assert sum(lat["old_node_id_missing_by_cause"].values()) == lat["old_node_id_missing_total"]
    assert [r["vendor"] for r in lat["rows"]] == ["Verda"] and lat["rows"][0]["cause"] == "structural"
    day = doc["change_file_by_day"]["2026-12-03"]
    assert day["old_node_id_missing_by_cause"] == {"structural": 1, "collector_gap": 1, "unknowable": 0}
    # a stopped collector cannot be told from a miss: counted as unknowable with a null cause, not guessed
    stopped = NS.build_split_doc([_snap("2026-12-01", _row(price=1.0, node="n")), _snap("2026-12-02", _row(price=1.0)),
                                  _snap("2026-12-03", _row(price=2.0))])
    d2 = stopped["change_file_by_day"]["2026-12-03"]
    assert d2["old_node_id_missing_by_cause"] == {"structural": 0, "collector_gap": 0, "unknowable": 1}
    assert stopped["latest"]["rows"][0]["cause"] is None
    assert stopped["latest"]["rows"][0]["cause_basis"] == "provider_recorded_ids_earlier_not_later"
    assert {p["vendor"]: p["first_recorded_date"] for p in doc["providers"]} == {"Lium": "2026-12-01", "Verda": None}
    assert next(p for p in doc["providers"] if p["vendor"] == "Verda")["first_recorded_null_reason"] == "provider_never_recorded_node_id"


# ---- published files equal the engine's output ------------------------------------------------------------------

def _enveloped(out):
    """The typed envelope the MCP wrapper adds (ok, mode), so the output schema can be applied to a core result."""
    return json.loads(json.dumps({**out, "ok": True, "mode": "full"}))


def _published(name):
    return json.loads((ROOT / "api" / "v1" / name).read_text(encoding="utf-8"))


def test_published_split_equals_built_from_committed_snapshots():
    snaps = H.load_snapshots()
    pub = _published("gpu-price-changes-node-ids.json")
    built = NS.build_split_doc(snaps)
    built["source"] = pub["source"]
    built["history"]["source"] = pub["history"]["source"]
    assert built == pub
    assert pub["schema"] == NS.SCHEMA


def test_published_change_file_and_history_equal_built_and_counts_reconcile():
    snaps = H.load_snapshots()
    pub_changes = _published("gpu-price-changes.json")
    built_changes = GC.build_changes(snaps)
    assert built_changes["changes"] == pub_changes["changes"]
    hist = _published("gpu-prices/history.json")
    built_hist = H.build_history(snaps)
    assert built_hist["series"] == hist["series"] and built_hist["changes"] == hist["changes"]
    split = _published("gpu-price-changes-node-ids.json")
    # the split recounts exactly what the published files say
    missing = [c for c in pub_changes["changes"] if c["old_node_id_null_reason"] == NOT_REC]
    assert split["latest"]["old_node_id_missing_total"] == len(missing)
    assert [r["key"] for r in split["latest"]["rows"]] == [c["key"] for c in missing]
    hm = [c for c in hist["changes"] if c.get("old_node_id_null_reason") == NOT_REC]
    assert split["history"]["old_node_id_missing_total"] == len(hm)
    by = {"structural": 0, "collector_gap": 0, "unknowable": 0}
    for c in hm:
        by[c["old_node_id_null_cause"] or "unknowable"] += 1
    assert split["history"]["old_node_id_missing_by_cause"] == by
    # every missing old-side id has a cause field pair; unknowable is the only null cause and has a basis
    for c in missing + hm:
        assert "old_node_id_null_cause" in c and c["old_node_id_null_cause_basis"] is not None
        assert c["old_node_id_null_cause"] in ("structural", "collector_gap") or c["old_node_id_null_cause_basis"] == "provider_recorded_ids_earlier_not_later"


def test_published_series_labels_are_consistent_with_snapshots():
    hist = _published("gpu-prices/history.json")
    snaps = H.load_snapshots()
    first_id = {}
    for sn in snaps:
        for r in sn["rows"]:
            if r.get("node_id") and r["key"] not in first_id:
                first_id[r["key"]] = (sn["date"], r["node_id"])
    for s in hist["series"]:
        got = (s["node_id_start"] or {}).get("date"), (s["node_id_start"] or {}).get("node_id")
        assert got == (first_id.get(s["key"]) or (None, None))
        if s["node_id_start"] is None:
            assert s["node_id_start_null_reason"] == "node_id_never_recorded_for_series"
        for p in s["points"]:
            if p["node_id"]:
                assert p["node_id_null_reason"] is None and p["date"] >= s["node_id_start"]["date"]
            else:
                assert p["node_id_null_reason"] in ("before_node_id_series_start", "node_id_not_recorded_in_snapshot", "removed_no_snapshot_row")
                if p["node_id_null_reason"] == "before_node_id_series_start":
                    assert s["node_id_start"] and p["date"] < s["node_id_start"]["date"]
    # non-Lium providers have never recorded a node id in the committed snapshots
    assert all(s["node_id_start"] is None for s in hist["series"] if s["vendor"] != "Lium")


def test_2026_12_07_change_file_reconciles_with_the_manual_count_of_22():
    """The 22 old-side ids missing from the 2026-12-07 change file (Verda 14, Spheron 2, Vast.ai 2, Lyceum 1, GPUhub 2,
    Cirrascale 1) are all structural: no non-Lium provider has ever recorded a node id, and Vast.ai's two rows are aggregates."""
    snaps = [s for s in H.load_snapshots() if s["date"] <= "2026-12-07"]
    d = GC.build_changes(snaps)
    assert (d["date"], d["previous_date"]) == ("2026-12-07", "2026-12-06")
    missing = [e for e in d["changes"] if e["old_node_id_null_reason"] == NOT_REC]
    assert len(missing) == 22
    assert {e["old_node_id_null_cause"] for e in missing} == {"structural"}
    by = {}
    for e in missing:
        by[e["vendor"]] = by.get(e["vendor"], 0) + 1
    assert by == {"Verda (formerly DataCrunch)": 14, "Spheron": 2, "Vast.ai": 2, "Lyceum": 1, "GPUhub": 2, "Cirrascale": 1}
    assert not [e for e in missing if e["vendor"] == "Lium"]
    pub = _published("gpu-price-changes-node-ids.json")["change_file_by_day"]["2026-12-07"]
    assert pub["old_node_id_missing_total"] == 22
    assert pub["old_node_id_missing_by_cause"] == {"structural": 22, "collector_gap": 0, "unknowable": 0}


# ---- MCP surfaces -----------------------------------------------------------------------------------------------

def test_get_price_changes_rows_carry_cause_on_every_path_and_validate_against_the_contract():
    hist = _published("gpu-prices/history.json")
    latest = _published("gpu-price-changes.json")
    schema = contract.output_schema("get_price_changes")
    since = price_changes(latest, hist, since=hist["first_snapshot"], limit=200)
    assert since["changes"] and all("from_node_id_null_cause" in r and "from_node_id_null_cause_basis" in r for r in since["changes"])
    jsonschema.validate(_enveloped(since), schema)
    cur = price_changes(None, hist, cursor=price_changes(None, hist, since=hist["last_snapshot"])["next_cursor"], limit=200)
    assert all("from_node_id_null_cause" in r for r in cur["changes"])
    jsonschema.validate(_enveloped(cur), schema)
    # Data-robust (latest-scout-import CI 48195260339): the published latest-day changes list can legitimately be
    # empty after the UTC day rolls with no price change. The latest-day path is always checked on the pinned
    # committed snapshot pair 2026-12-07 -> 2026-12-08 (its rows and its missing old-side ids), plus the published
    # file when it has rows; an empty published list must still validate against the contract and be consistent
    # with the snapshots and the other published surfaces.
    from tests._published_changes_support import assert_published_changes_consistent, pinned_changes_doc

    assert_published_changes_consistent()
    # The tool pages at limit (default 50, max 200) and reports the full total; a day that adds a whole vendor (Runcrate:
    # 73 new rows on 2026-12-15) has more than 50 rows, so the test asks for the maximum page and also pins total/count.
    day = price_changes(latest, None, limit=200)
    assert day["total"] == len(latest["changes"])  # the tool reports every published latest-day row in total
    assert len(day["changes"]) == day["count"] == min(len(latest["changes"]), 200)  # and returns them up to the page limit
    assert day["window"] == {"from": latest["previous_date"], "to": latest["date"]}
    assert all("from_node_id_null_cause" in r for r in day["changes"])
    jsonschema.validate(_enveloped(day), schema)
    for label, doc in (("pinned", pinned_changes_doc()), ("published", latest)):
        if label == "published" and not doc["changes"]:
            continue
        d = price_changes(doc, None, limit=200)
        assert d["changes"] and all("from_node_id_null_cause" in r for r in d["changes"]), label
        jsonschema.validate(_enveloped(d), schema)
        miss = [r for r in d["changes"] if r["from_node_id_null_reason"] == NOT_REC]
        # The pinned pair always has missing old-side ids, so the structural-cause check always runs on real rows.
        # A published latest-day list can have changes but none with a missing old-side id (lium-collect 00:45Z:
        # 19 changes, 0 with node_id_not_recorded_in_snapshot); then every published row must still carry a cause
        # field consistent with its null reason, and the split file must agree that none are missing.
        if label == "pinned":
            assert miss, label
        assert all(r["from_node_id_null_cause"] == "structural" for r in miss), label
        assert all("from_node_id_null_cause" in r for r in d["changes"]), label
        if label == "published":
            split = _published("gpu-price-changes-node-ids.json")
            assert split["latest"]["old_node_id_missing_total"] == len(miss), (split["latest"]["old_node_id_missing_total"], len(miss))
    # rekey rows
    rk = price_changes(None, hist, since=hist["first_snapshot"], kinds=["rekey"], limit=200)
    assert rk["changes"] and all(r["direction"] == "rekey" and "from_node_id_null_cause" in r for r in rk["changes"])


def test_price_trend_carries_node_id_series_and_window_flag():
    hist = _published("gpu-prices/history.json")
    lium = next(s for s in hist["series"] if s["vendor"] == "Lium" and s["node_id_unlabeled_before"])
    tr = H.price_trend(lium, history=hist, live=None, windows=[7, 30])
    assert tr["node_id_series"] == {k: lium[k] for k in ("node_id_start", "node_id_start_null_reason",
                                                         "node_id_unlabeled_before", "node_id_unlabeled_snapshots")}
    for w in tr["windows"]:
        if "start_at" in w:
            assert w["node_id_unlabeled_in_window"] is (w["start_at"][:10] < lium["node_id_start"]["date"])
    other = next(s for s in hist["series"] if s["vendor"] != "Lium")
    t2 = H.price_trend(other, history=hist, live=None, windows=[7])
    assert t2["node_id_series"]["node_id_start"] is None
    assert t2["node_id_series"]["node_id_start_null_reason"] == "node_id_never_recorded_for_series"
    assert all(w["node_id_unlabeled_in_window"] is True for w in t2["windows"] if "start_at" in w)
    assert H.price_trend(None, history=hist, live=None)["node_id_series"] is None
    jsonschema.validate(_enveloped({**tr, "rate_id": lium["rate_id"]}), contract.output_schema("get_price_trend"))


def test_compare_history_view_points_and_series_block():
    hist = _published("gpu-prices/history.json")
    lium = next(s for s in hist["series"] if s["vendor"] == "Lium" and s["node_id_unlabeled_before"])
    res = [{"advertiser": lium["vendor"], "gpu": lium["gpu"], "tier": lium["tier"], "vram_gb": lium["vram_gb"],
            "gpu_count": lium["gpu_count"]}]
    gpu_history_view(hist, lium["gpu"], res)
    r = res[0]
    assert r["node_id_series"]["node_id_unlabeled_before"] == lium["node_id_unlabeled_before"]
    assert [(p["date"], p["node_id"], p["node_id_null_reason"]) for p in r["node_id_series"]["points"]] == \
        [(p["date"], p["node_id"], p["node_id_null_reason"]) for p in lium["points"]]
    assert any(p["node_id_null_reason"] == "before_node_id_series_start" for p in r["node_id_series"]["points"])
    jsonschema.validate(json.loads(json.dumps(r["node_id_series"])),
                        contract.EXTRA_PROPS["compare_gpu_prices"]["results"]["items"]["properties"]["node_id_series"])
    # the existing price_history shape is unchanged (no node fields)
    assert all(set(p) <= {"date", "hourly_usd", "status", "lowest_offer_usd", "offer_count"} for p in r["price_history"])
