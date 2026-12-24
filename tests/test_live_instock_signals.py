"""SDPE-65 offline unit + importer tests for live in_stock signals (Lium, Runcrate, CloudRift, RunPod)
and two-read out_of_stock confirmation. No network calls."""
from __future__ import annotations

import importlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCOUT_DIR = ROOT / "scout"
for p in (str(ROOT), str(SCOUT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ["LANTERN_VENDOR_OVERRIDES"] = "off"

import collect_v2 as c  # noqa: E402
import enrich_feed_v2 as e  # noqa: E402
from core.gpu import family_of  # noqa: E402
import scripts.import_scout_availability as imp  # noqa: E402

G = 2**30
NOW_ISO = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _run_two_reads(rows, monkeypatch):
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    for v in {r["vendor"] for r in rows}:
        c.FIRST_READ[v] = 0
    log = c.second_reads(rows, first_read_at=0, sleep=lambda s: None, clock=lambda: 10**9)
    c.add_claim_fields(rows)
    return rows, log


# ---- 1. Lium: strict stale === false + two-read confirmation ----

def _lium_doc(stale=False, models=None):
    return {
        "generated_at": NOW_ISO,
        "stale": stale,
        "age_budget_seconds": 900,
        "models": models if models is not None else [
            {"gpu_model": "H100 80GB HBM3", "vram_gb": 80, "available_gpus": 4, "available_nodes": 1, "listed_gpus": 36, "min_price_usd_per_gpu_hour": 2.6},
            {"gpu_model": "B200", "vram_gb": 180, "available_gpus": 0, "available_nodes": 0, "listed_gpus": 71, "min_price_usd_per_gpu_hour": 5.6},
            {"gpu_model": "H100 NVL", "vram_gb": 94, "available_gpus": 0, "available_nodes": 0, "listed_gpus": 0, "min_price_usd_per_gpu_hour": 1.11},
        ],
    }


def test_lium_stale_false_in_stock_and_two_read_out_of_stock(monkeypatch):
    doc = _lium_doc(stale=False)
    monkeypatch.setattr(c, "_lium_get", lambda: doc)
    rows = c.lium()
    rows, log = _run_two_reads(rows, monkeypatch)
    assert log == []
    by = {(r["gpu_model"], r["vram_gb"]): r for r in rows}
    assert by[("H100 SXM", 80)]["in_stock"] is True
    assert by[("H100 SXM", 80)]["confirmed"] is True
    assert by[("H100 SXM", 80)]["checked_at"] is not None
    assert by[("H100 SXM", 80)]["source_url"] == c.LIUM_URL
    assert by[("B200", 180)]["in_stock"] is False
    assert by[("B200", 180)]["zero_capacity_two_reads"] is True
    assert by[("B200", 180)]["checked_at"] is not None
    # listed_gpus == 0 -> unknown, never out_of_stock, no fresh timestamp
    assert by[("H100 NVL", 94)]["in_stock"] is None
    assert by[("H100 NVL", 94)]["checked_at"] is None
    assert by[("H100 NVL", 94)]["availability_expires_at"] is None
    assert "out of stock" not in (by[("H100 NVL", 94)].get("observation") or "").lower()


@pytest.mark.parametrize("bad_stale", [True, None, "false", 0])
def test_lium_stale_not_strictly_false_stays_unknown(monkeypatch, bad_stale):
    doc = _lium_doc(stale=bad_stale)
    if bad_stale is None:
        doc.pop("stale", None)
    monkeypatch.setattr(c, "_lium_get", lambda: doc)
    rows = c.lium()
    rows, _ = _run_two_reads(rows, monkeypatch)
    assert rows
    for r in rows:
        assert r["in_stock"] is None
        assert r["checked_at"] is None
        assert r["availability_expires_at"] is None
        assert "out of stock" not in (r.get("availability_note") or "").lower()


def test_lium_two_read_empty_then_stocked_is_in_stock(monkeypatch):
    d1 = _lium_doc(stale=False, models=[
        {"gpu_model": "B200", "vram_gb": 180, "available_gpus": 0, "available_nodes": 0, "listed_gpus": 71, "min_price_usd_per_gpu_hour": 5.6},
    ])
    d2 = _lium_doc(stale=False, models=[
        {"gpu_model": "B200", "vram_gb": 180, "available_gpus": 8, "available_nodes": 1, "listed_gpus": 71, "min_price_usd_per_gpu_hour": 5.6},
    ])
    seq = iter([d1, d2])
    monkeypatch.setattr(c, "_lium_get", lambda: next(seq))
    rows = c.lium()
    rows, log = _run_two_reads(rows, monkeypatch)
    assert log == []
    assert rows[0]["in_stock"] is True
    assert rows[0]["available_gpus"] == 8
    assert rows[0]["zero_capacity_two_reads"] is False


def test_lium_two_read_empty_then_error_is_unknown_no_timestamp(monkeypatch):
    d1 = _lium_doc(stale=False, models=[
        {"gpu_model": "B200", "vram_gb": 180, "available_gpus": 0, "available_nodes": 0, "listed_gpus": 71, "min_price_usd_per_gpu_hour": 5.6},
    ])
    calls = [0]
    def getter():
        calls[0] += 1
        if calls[0] == 1:
            return d1
        raise OSError("network timeout")
    monkeypatch.setattr(c, "_lium_get", getter)
    rows = c.lium()
    rows, log = _run_two_reads(rows, monkeypatch)
    assert len(log) == 1 and log[0]["source"] == "Lium"
    assert rows[0]["in_stock"] is None
    assert rows[0]["checked_at"] is None
    assert rows[0]["availability_expires_at"] is None
    meta = {}
    after = c.after_second_reads(list(rows), meta, log)
    assert after == []
    assert meta["nonfatal_errors"]["Lium"] == "second read failed"


# ---- 2. Runcrate: live stock mapping + two-read confirmation + freshness guard ----

def _rc_doc(fetched_at=None, offers=None, gpus=None):
    return {
        "fetched_at": fetched_at or NOW_ISO,
        "offers": offers if offers is not None else [
            {"gpu": "H100 SXM", "vram_gb": 80, "gpu_count": 1, "pricing": "on_demand", "price_per_gpu_hour": 3.72, "region": "Dallas, TX"},
            {"gpu": "L40S", "vram_gb": 48, "gpu_count": 1, "pricing": "on_demand", "price_per_gpu_hour": 0.86, "region": "Atlanta, GA"},
        ],
        "gpus": gpus if gpus is not None else [
            {"gpu_type": "H100", "available_options": 18, "regions": ["Dallas, TX"]},
            {"gpu_type": "L40S", "available_options": 12, "regions": ["Atlanta, GA"]},
            {"gpu_type": "A5000", "available_options": 0, "regions": [], "last_in_stock_at": "2026-12-23T23:52:40Z"},
        ],
    }


def test_runcrate_live_stock_and_two_read_out_of_stock(monkeypatch):
    doc = _rc_doc()
    monkeypatch.setattr(c, "_rc_get", lambda: doc)
    rows = c.runcrate()
    rows, log = _run_two_reads(rows, monkeypatch)
    assert log == []
    by = {(r["gpu_model"], r["vram_gb"]): r for r in rows}
    assert by[("H100 SXM", 80)]["in_stock"] is True
    assert by[("L40S", 48)]["in_stock"] is True
    assert by[("RTX A5000", 24)]["in_stock"] is False
    assert by[("RTX A5000", 24)]["zero_capacity_two_reads"] is True
    assert by[("RTX A5000", 24)]["checked_at"] == NOW_ISO


def test_runcrate_two_read_empty_then_stocked_and_error(monkeypatch):
    d_empty = _rc_doc(offers=[], gpus=[{"gpu_type": "A5000", "available_options": 0, "regions": []}])
    d_stock = _rc_doc(offers=[{"gpu": "A5000", "vram_gb": 24, "gpu_count": 1, "pricing": "on_demand", "price_per_gpu_hour": 0.29, "region": "US"}],
                      gpus=[{"gpu_type": "A5000", "available_options": 1, "regions": ["US"]}])
    seq = iter([d_empty, d_stock])
    monkeypatch.setattr(c, "_rc_get", lambda: next(seq))
    rows = c.runcrate()
    rows, log = _run_two_reads(rows, monkeypatch)
    assert log == []
    assert rows[0]["gpu_model"] == "RTX A5000" and rows[0]["in_stock"] is True

    # 1st read empty + 2nd read error -> unknown, no timestamp
    calls = [0]
    def boom():
        calls[0] += 1
        if calls[0] == 1:
            return d_empty
        raise TimeoutError("timed out")
    monkeypatch.setattr(c, "_rc_get", boom)
    rows2 = c.runcrate()
    rows2, log2 = _run_two_reads(rows2, monkeypatch)
    assert len(log2) == 1 and log2[0]["source"] == "Runcrate"
    assert rows2[0]["in_stock"] is None
    assert rows2[0]["checked_at"] is None


def test_runcrate_stale_or_missing_fetched_at_raises():
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with pytest.raises(ValueError):
        c._rc_state(_rc_doc(fetched_at=old_ts))
    with pytest.raises(ValueError):
        c._rc_state({"offers": [], "gpus": []})


# ---- 3. CloudRift: widened CR_GPU + family_of check + two-read confirmation ----

def _cr_variant(gb, avail, nodes, dcs, cph, pol="Dedicated", mig=None):
    return {"name": "v.1", "gpu_count": 1, "vram": gb * G, "available_nodes": avail, "nodes": nodes,
            "available_nodes_per_dc": dcs, "cost_per_hour": cph, "cpu_sharing_policy": pol, "mig_profile": mig}


def test_cloudrift_widened_cr_gpu_all_supported_by_core_family_of():
    assert len(c.CR_GPU) > 1
    for (_, _), (gpu_name, _) in c.CR_GPU.items():
        assert family_of(gpu_name) is not None, f"{gpu_name} not in core.gpu.family_of()"


def test_cloudrift_widened_mapping_and_two_read_out_of_stock(monkeypatch):
    doc1 = {"data": {"instance_types": [
        {"brand_short": "L40S", "variants": [_cr_variant(48, 2, 4, {"ap-east-tw-kn-2": 2}, 65)]},
        {"brand_short": "RTX 5090", "variants": [
            _cr_variant(32, 0, 5, {}, 65),
            _cr_variant(32, 0, 4, {}, 89),
        ]},
        {"brand_short": "A100 SXM4", "variants": [_cr_variant(80, 0, 0, {}, 105)]},  # nodes=0 -> unknown
        {"brand_short": "MI350X", "variants": [_cr_variant(288, 1, 1, {"eu": 1}, 400)]},  # not in family_of -> skipped
    ]}}
    doc2 = json.loads(json.dumps(doc1))
    monkeypatch.setattr(c, "_cr_get", lambda: doc1)
    rows = c.cloudrift()
    monkeypatch.setattr(c, "_cr_get", lambda: doc2)
    rows, log = _run_two_reads(rows, monkeypatch)
    assert log == []
    ov = {r["gpu_model"]: r for r in rows if r["region"] == "all"}
    assert "MI350X" not in ov
    assert ov["L40S"]["in_stock"] is True
    assert ov["RTX 5090"]["in_stock"] is False and ov["RTX 5090"]["zero_capacity_two_reads"] is True
    assert ov["A100 SXM"]["in_stock"] is None  # nodes == 0 -> unknown, not out_of_stock

    # Enrich joins L40S (48GB, $0.65) and RTX 5090 (32GB, $0.65 in price_candidates)
    feed = [{"vendor": "CloudRift", "records": [
        {"gpu": "L40S", "vram_gb": 48, "tier": "On-demand", "hourly_usd": 0.65, "source_url": "u", "checked_at": NOW_ISO},
        {"gpu": "RTX 5090", "vram_gb": 32, "tier": "On-demand", "hourly_usd": 0.65, "source_url": "u", "checked_at": NOW_ISO},
        {"gpu": "L40S", "vram_gb": 24, "tier": "On-demand", "hourly_usd": 0.65, "source_url": "u", "checked_at": NOW_ISO},  # VRAM mismatch
    ]}]
    enr, _ = e.enrich(feed, {"rows": rows, "meta": {}}, None)
    by = {(r["gpu"], r["vram_gb"]): r for r in enr}
    assert by[("L40S", 48)]["in_stock"] is True
    assert by[("RTX 5090", 32)]["in_stock"] is False
    assert by[("L40S", 24)]["in_stock"] is None


def test_cloudrift_two_read_empty_then_stocked_and_error(monkeypatch):
    d_empty = {"data": {"instance_types": [{"brand_short": "L40S", "variants": [_cr_variant(48, 0, 2, {}, 65)]}]}}
    d_stock = {"data": {"instance_types": [{"brand_short": "L40S", "variants": [_cr_variant(48, 1, 2, {"dc-1": 1}, 65)]}]}}
    seq = iter([d_empty, d_stock])
    monkeypatch.setattr(c, "_cr_get", lambda: next(seq))
    rows = c.cloudrift()
    rows, log = _run_two_reads(rows, monkeypatch)
    assert log == []
    assert rows[0]["in_stock"] is True

    calls = [0]
    def boom():
        calls[0] += 1
        if calls[0] == 1:
            return d_empty
        raise OSError("503")
    monkeypatch.setattr(c, "_cr_get", boom)
    rows2 = c.cloudrift()
    rows2, log2 = _run_two_reads(rows2, monkeypatch)
    assert len(log2) == 1 and rows2[0]["in_stock"] is None


# ---- 4. RunPod: null -> unknown (never out_of_stock) + valid stock values ----

def test_runpod_null_maps_to_unknown_never_out_of_stock(monkeypatch):
    assert c.RUNPOD_OUT_LEVELS == frozenset()
    assert c._runpod_in_stock(None) is None
    assert c._runpod_in_stock("") is None
    assert c._runpod_in_stock("OutOfStock") is None
    for lvl in ("High", "Medium", "Low"):
        assert c._runpod_in_stock(lvl) is True

    def fake_get(url, data=None):
        q = json.loads(data.decode())["query"]
        if "dataCenters" in q:
            return {"data": {"dataCenters": []}}
        return {"data": {"gpuTypes": [
            {"id": "NVIDIA H100 80GB HBM3", "lowestPrice": {"stockStatus": "High", "uninterruptablePrice": 4.39}},
            {"id": "NVIDIA L40S", "lowestPrice": {"stockStatus": None, "uninterruptablePrice": 1.09}},
        ]}}

    monkeypatch.setattr(c, "get", fake_get)
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    rows, obs = c.runpod()
    assert None in obs and "High" in obs
    by = {(r["gpu_model"], r["tier"]): r for r in rows if r["region"] == "all"}
    assert by[("H100 SXM", "On-demand (Secure Cloud)")]["in_stock"] is True
    assert by[("L40S", "On-demand (Secure Cloud)")]["in_stock"] is None
    assert "out of stock" not in (by[("L40S", "On-demand (Secure Cloud)")].get("availability_note") or "").lower()


# ---- 5. Failed fetch never stamps fresh timestamps ----

def test_failed_fetch_produces_unknown_no_fresh_timestamp():
    snap = {"rows": [], "errors": {}, "meta": {"nonfatal_errors": {"Lium": "URLError: down", "Runcrate": "TimeoutError: slow"}}}
    feed = [
        {"vendor": "Lium", "records": [{"gpu": "H100 SXM", "vram_gb": 80, "tier": "Marketplace secure node", "hourly_usd": 2.6, "source_url": "u", "checked_at": NOW_ISO}]},
        {"vendor": "Runcrate", "records": [{"gpu": "L40S", "vram_gb": 48, "tier": "On-demand instance (1x GPU)", "hourly_usd": 0.86, "source_url": "u", "checked_at": NOW_ISO}]},
    ]
    enr, _ = e.enrich(feed, snap, None)
    for r in enr:
        assert r["in_stock"] is None
        assert r["availability_checked_at"] is None
        assert r["checked_at"] is None
        assert r["availability_expires_at"] is None
        assert r["availability_reason"] in ("check_failed_http", "check_failed_timeout")


# ---- 6. End-to-end importer test (scripts/import_scout_availability.py) ----

def test_importer_end_to_end_and_runpod_null_guard(tmp_path, monkeypatch):
    enr_doc = {
        "version": "3.2",
        "generation_id": "test-gen-1",
        "rows": [
            {
                "vendor": "Lium", "gpu": "H100 SXM", "vram_gb": 80, "tier": "Marketplace secure node",
                "in_live_feed": True, "in_stock": True, "available_gpus": 5,
                "availability_source": c.LIUM_URL, "availability_source_type": "public no-auth API",
                "availability_checked_at": NOW_ISO, "availability_expires_at": NOW_ISO,
                "availability_status": "in_stock", "availability_reason": "in_stock",
            },
            {
                "vendor": "Runcrate", "gpu": "RTX A5000", "vram_gb": 24, "tier": "On-demand instance (1x GPU)",
                "in_live_feed": True, "in_stock": False, "offer_count": 0,
                "availability_source": c.RUNCRATE_URL, "availability_source_type": "public no-auth API",
                "availability_checked_at": NOW_ISO, "availability_expires_at": NOW_ISO,
                "availability_status": "out_of_stock", "availability_reason": "out_of_stock",
            },
            {
                "vendor": "RunPod", "gpu": "L40S", "vram_gb": 48, "tier": "On-demand (Secure Cloud)",
                "in_live_feed": True, "in_stock": False, "stock_level": None,
                "availability_source": c.RPURL, "availability_source_type": "public no-auth API",
                "availability_checked_at": NOW_ISO, "availability_expires_at": NOW_ISO,
            },
        ],
    }
    src = tmp_path / "feed_enriched_v2_latest.json"
    out = tmp_path / "latest.json"
    raw = json.dumps(enr_doc).encode("utf-8")
    src.write_bytes(raw)
    import hashlib
    man = tmp_path / "latest_manifest.json"
    man.write_text(json.dumps({"files": {"feed_enriched_v2_latest.json": {"sha256": hashlib.sha256(raw).hexdigest()}}}), encoding="utf-8")
    monkeypatch.setenv("LW_SCOUT_MANIFESTS", str(man))
    monkeypatch.setattr(imp, "SRC", src)
    monkeypatch.setattr(imp, "OUT", out)
    monkeypatch.setattr(imp, "published_feed_keys", lambda _doc: {
        ("Lium", "H100 SXM", 80, "Marketplace secure node"),
        ("Runcrate", "RTX A5000", 24, "On-demand instance (1x GPU)"),
        ("RunPod", "L40S", 48, "On-demand (Secure Cloud)"),
    })
    imp.main()
    res = json.loads(out.read_text(encoding="utf-8"))
    by = {(r["vendor"], r["gpu"]): r for r in res["rows"]}
    assert by[("Lium", "H100 SXM")]["in_stock"] is True
    assert by[("Runcrate", "RTX A5000")]["in_stock"] is False
    # Defensive RunPod guard: null stock_level never becomes in_stock=False
    assert by[("RunPod", "L40S")]["in_stock"] is None
    assert by[("RunPod", "L40S")]["availability_expires_at"] is None
