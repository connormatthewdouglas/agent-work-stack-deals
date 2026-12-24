"""SDPE-67 offline unit + importer tests for Wave 2 live in_stock signals (Vast.ai per-GPU eq queries, EverXCloud marketplace)
and two-read out_of_stock confirmation. No network calls."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.parse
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
import scout_io  # noqa: E402
from core.gpu import family_of  # noqa: E402
import scripts.import_scout_availability as imp  # noqa: E402

NOW_ISO = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _q(url):
    return json.loads(urllib.parse.unquote(url.split("q=", 1)[1]))


def offer(name, vram_gb=80, loc="US", ng=1, price=2.0):
    return {"gpu_name": name, "num_gpus": ng, "gpu_ram": vram_gb * 1024, "geolocation": f"Somewhere, {loc}", "dph_total": price * ng,
            "rentable": True, "rented": False, "machine_id": 1}


class VastFake:
    """fake c.get: per gpu_name scripted filtered reads (list per call) and listed reads. Records every query."""
    def __init__(self, filtered, listed=None):
        self.filtered, self.listed, self.calls, self.queries = filtered, listed or {}, {}, []

    def __call__(self, url, data=None):
        q = _q(url); name = q["gpu_name"]["eq"]; self.queries.append(q)
        is_filtered = "rentable" in q
        key = (name, is_filtered)
        n = self.calls[key] = self.calls.get(key, 0) + 1
        seq = (self.filtered if is_filtered else self.listed).get(name, [])
        if not is_filtered and name not in self.listed:
            seq = [{ "offers": [] }]
        item = seq[min(n, len(seq)) - 1] if seq else {"offers": []}
        if isinstance(item, Exception):
            raise item
        return item


def _w2(monkeypatch, fake, models):
    monkeypatch.setattr(c, "get", fake)
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    c.FIRST_READ.clear()
    rows, errs = c.vast_wave2(models={m: c.VAST_WAVE2[m] for m in models}, sleep=lambda s: None)
    return rows, errs


def _second(rows):
    return c.vast_wave2_second(rows, sleep=lambda s: None, clock=lambda: 10**9)


# ---- Vast.ai ----

def test_vast_wave2_models_supported_by_core_family_and_disjoint_from_original_five():
    assert not (set(c.VAST_WAVE2) & set(c.VAST))
    assert all(family_of(m) is not None for m in c.VAST_WAVE2)
    assert c.VAST == {"H100 SXM": "H100 SXM", "H100 PCIe": "H100 PCIE", "A100 SXM": "A100 SXM4", "A100 PCIe": "A100 PCIE", "RTX 4090": "RTX 4090"}
    assert c.VAST_CONFIRM == tuple(c.VAST)


def test_vast_wave2_uses_per_gpu_eq_queries(monkeypatch):
    fake = VastFake({"H200": [{"offers": [offer("H200", 140)]}]})
    rows, errs = _w2(monkeypatch, fake, ["H200"])
    assert errs == {}
    assert fake.queries == [{"gpu_name": {"eq": "H200"}, "rentable": {"eq": True}, "rented": {"eq": False}, "verified": {"eq": True},
                             "type": "on-demand", "limit": 1000}]
    by = {(r["gpu_model"], r["region"]): r for r in rows}
    assert by[("H200", "all")]["in_stock"] is True and by[("H200", "US")]["in_stock"] is True
    assert by[("H200", "all")]["offer_count"] == 1 and by[("H200", "all")]["collected_at"]


def test_vast_wave2_two_read_empty_then_empty_listed_is_out_of_stock(monkeypatch):
    fake = VastFake({"L40S": [{"offers": []}]}, {"L40S": [{"offers": [dict(offer("L40S", 45), rentable=False)]}]})
    rows, _ = _w2(monkeypatch, fake, ["L40S"])
    assert len(rows) == 1 and rows[0]["in_stock"] is False and rows[0]["offer_count"] == 0
    log = _second(rows)
    assert log == []
    assert rows[0]["in_stock"] is False and rows[0]["zero_capacity_two_reads"] is True and rows[0]["confirmation"] == "two_reads"
    # survives scout_io re-derivation (Vast overall rows are derived from regions; zero-offer rows have none)
    c.add_claim_fields(rows)
    snap = {"rows": rows}
    scout_io.rederive_overall(snap, set(), datetime.now(timezone.utc))
    assert rows[0]["in_stock"] is False


def test_vast_wave2_two_read_empty_then_stocked_is_in_stock(monkeypatch):
    fake = VastFake({"B200": [{"offers": []}, {"offers": [offer("B200", 179, "DE")]}]}, {"B200": [{"offers": [offer("B200", 179)]}]})
    rows, _ = _w2(monkeypatch, fake, ["B200"])
    assert rows[0]["in_stock"] is False
    _second(rows)
    assert not any(r.get("_drop") for r in rows)
    ov = [r for r in rows if r["region"] == "all"]
    assert len(ov) == 1 and ov[0]["in_stock"] is True and ov[0]["vram_gb"] == 179
    reg = [r for r in rows if r["region"] == "DE"]
    assert len(reg) == 1 and reg[0]["confirmed"] is True
    assert not any(r["vram_gb"] is None for r in rows)
    c.add_claim_fields(rows)
    scout_io.rederive_overall({"rows": rows}, set(), datetime.now(timezone.utc))
    assert ov[0]["in_stock"] is True


def test_vast_wave2_two_read_empty_then_error_is_unknown_no_timestamp(monkeypatch):
    fake = VastFake({"B300": [{"offers": []}, OSError("boom")]}, {"B300": [{"offers": [offer("B300", 269)]}]})
    rows, _ = _w2(monkeypatch, fake, ["B300"])
    assert rows[0]["in_stock"] is False
    log = _second(rows)
    assert len(log) == 1 and log[0]["source"] == "VastWave2"  # never "Vast.ai": original Vast rows are not dropped
    assert rows[0]["in_stock"] is None and rows[0]["collected_at"] is None
    c.add_claim_fields(rows)
    assert rows[0]["checked_at"] is None and rows[0]["availability_expires_at"] is None


def test_vast_wave2_unlisted_gpu_name_zero_offers_stays_unknown(monkeypatch):
    fake = VastFake({"GH200": [{"offers": []}]}, {"GH200": [{"offers": []}]})
    rows, _ = _w2(monkeypatch, fake, ["GH200"])
    assert rows[0]["in_stock"] is None and rows[0]["collected_at"] is None and rows[0]["offer_count"] is None
    _second(rows)
    assert rows[0]["in_stock"] is None


def test_vast_wave2_failed_fetch_unknown_no_fresh_timestamp_and_other_models_continue(monkeypatch):
    fake = VastFake({"H200": [TimeoutError("t")], "L40": [{"offers": [offer("L40", 45)]}]})
    rows, errs = _w2(monkeypatch, fake, ["H200", "L40"])
    assert "H200" in errs
    h = [r for r in rows if r["gpu_model"] == "H200"]
    assert len(h) == 1 and h[0]["in_stock"] is None and h[0]["collected_at"] is None
    assert any(r["gpu_model"] == "L40" and r["in_stock"] is True for r in rows)


HLF = [{"offers": [offer("RTX 5090", 32)] * 64}]


def test_vast_wave2_malformed_or_truncated_or_capped_unusable_is_unknown(monkeypatch):
    for bad in ({}, {"offers": None}, {"offers": [], "truncated": True},
                {"offers": [{"gpu_name": "Other"}] * 64}):
        fake = VastFake({"RTX 5090": [bad]})
        rows, _ = _w2(monkeypatch, fake, ["RTX 5090"])
        assert rows[0]["in_stock"] is None and rows[0]["collected_at"] is None, bad
    fake = VastFake({"RTX 5090": HLF})
    rows, _ = _w2(monkeypatch, fake, ["RTX 5090"])
    assert rows[0]["in_stock"] is True  # capped but stocked is still in stock


def test_vast_wave2_ignores_offers_of_other_gpu_names(monkeypatch):
    fake = VastFake({"L4": [{"offers": [offer("L40S", 45)]}]}, {"L4": [{"offers": []}]})
    rows, _ = _w2(monkeypatch, fake, ["L4"])
    assert rows[0]["in_stock"] is None  # foreign offers are not stock, and L4 is not listed -> unknown


def test_vast_wave2_stocked_region_needs_two_read_confirmation(monkeypatch):
    fake = VastFake({"A40": [{"offers": [offer("A40", 45, "US"), offer("A40", 45, "DE")]},
                             {"offers": [offer("A40", 45, "US")]}]})
    rows, _ = _w2(monkeypatch, fake, ["A40"])
    _second(rows)
    by = {r["region"]: r for r in rows}
    assert by["US"]["confirmed"] is True and by["DE"]["confirmed"] is False


# ---- EverXCloud ----

def _ex(offers, updated_at=None, **kw):
    d = {"provider": "EverXCloud", "currency": "USD", "updated_at": updated_at or datetime.now(timezone.utc).isoformat(), "offers": offers}
    d.update(kw)
    return d


def _exo(oid, model, vram, tier="marketplace", kind="full_gpu", ptype="on-demand", av="in_stock", oc=1, price=1.0, region="US East"):
    o = {"offer_id": oid, "model": model, "vram_gb": vram, "tier": tier, "kind": kind, "pricing_type": ptype,
         "availability": av, "price_usd_per_gpu_hour": price, "region": region, "rental_type": "dedicated_gpu" if kind == "full_gpu" else "mig_slice"}
    if oc is not None:
        o["offer_count"] = oc
    return o


def _everx_rows(monkeypatch, docs):
    it = iter(docs)
    def g():
        d = next(it)
        if isinstance(d, Exception):
            raise d
        return d
    monkeypatch.setattr(c, "_everx_get", g)
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    rows = c.everxcloud()
    c.FIRST_READ["EverXCloud"] = 0
    log = c.second_reads(rows, first_read_at=0, sleep=lambda s: None, clock=lambda: 10**9)
    c.add_claim_fields(rows)
    return rows, log


BASE = [
    _exo("b300-us", "B300", 288, oc=2, price=7.7),
    _exo("b300-de", "B300", 288, av="out_of_stock", oc=0, region="Europe Central"),
    _exo("4090-de", "RTX 4090", 24, av="out_of_stock", oc=0),
    _exo("5090-de", "RTX 5090", 32, av="out_of_stock", oc=0),
    _exo("pro-sg", "RTX PRO 6000 Blackwell", 96, oc=4, price=1.29),
    _exo("h100-prem", "H100 SXM", 80, tier="premium", oc=None, region="Premium (location on request)"),
    _exo("b300-spot", "B300", 288, ptype="spot", oc=None),
    _exo("mig", "B300 288 GB, MIG 1g.34gb slice", None, kind="gpu_share", oc=2),
]


def test_everxcloud_marketplace_mapping_premium_and_fractional_excluded(monkeypatch):
    rows, log = _everx_rows(monkeypatch, [_ex(BASE), _ex(BASE)])
    assert log == []
    by = {(r["gpu_model"], r["vram_gb"]): r for r in rows}
    assert set(by) == {("B300", 288), ("RTX 4090", 24), ("RTX 5090", 32), ("RTX PRO 6000", 96)}
    assert by[("B300", 288)]["in_stock"] is True and by[("B300", 288)]["offer_count"] == 2  # one region in stock -> model in stock
    assert by[("RTX PRO 6000", 96)]["in_stock"] is True
    assert by[("RTX 4090", 24)]["in_stock"] is False and by[("RTX 4090", 24)]["zero_capacity_two_reads"] is True
    assert by[("RTX 5090", 32)]["in_stock"] is False
    assert all(r["tier"] == "On-demand (Marketplace)" and r["region"] == "all" for r in rows)
    assert ("H100 SXM", 80) not in by  # premium on-request: never a stock signal


def test_everxcloud_contradictory_or_missing_counts_stay_unknown(monkeypatch):
    docs = [_ex([_exo("a", "RTX 4090", 24, av="in_stock", oc=0), _exo("b", "RTX 5090", 32, av="out_of_stock", oc=None)])] * 2
    rows, _ = _everx_rows(monkeypatch, docs)
    assert all(r["in_stock"] is None and r["collected_at"] is None for r in rows)
    assert all(r["checked_at"] is None and r["availability_expires_at"] is None for r in rows)


def test_everxcloud_two_read_empty_then_stocked_is_in_stock(monkeypatch):
    d1 = _ex([_exo("a", "RTX 4090", 24, av="out_of_stock", oc=0)])
    d2 = _ex([_exo("a", "RTX 4090", 24, av="in_stock", oc=3)])
    rows, _ = _everx_rows(monkeypatch, [d1, d2])
    assert rows[0]["in_stock"] is True and rows[0]["offer_count"] == 3


def test_everxcloud_two_read_empty_then_error_is_unknown_and_dropped(monkeypatch):
    d1 = _ex([_exo("a", "RTX 4090", 24, av="out_of_stock", oc=0)])
    rows, log = _everx_rows(monkeypatch, [d1, OSError("down")])
    assert len(log) == 1 and log[0]["source"] == "EverXCloud"
    assert rows[0]["in_stock"] is None and rows[0]["checked_at"] is None
    meta = {}
    assert c.after_second_reads(list(rows), meta, log) == []


def test_everxcloud_stale_future_or_missing_updated_at_raises_and_enrich_stays_unknown():
    now = datetime.now(timezone.utc)
    for bad in ((now - timedelta(hours=3)).isoformat(), (now + timedelta(hours=1)).isoformat(), None, "garbage"):
        d = _ex(BASE, updated_at=bad)
        if bad is None:
            d.pop("updated_at")
        with pytest.raises(ValueError):
            c._everx_state(d)
    snap = {"rows": [], "errors": {}, "meta": {"nonfatal_errors": {"EverXCloud": "URLError: down"}}}
    feed = [{"vendor": "EverXCloud", "records": [{"gpu": "B300", "vram_gb": 288, "tier": "On-demand (Marketplace)", "hourly_usd": 7.7,
                                                 "source_url": "u", "checked_at": NOW_ISO}]}]
    enr, _ = e.enrich(feed, snap, None)
    assert enr[0]["in_stock"] is None and enr[0]["availability_checked_at"] is None and enr[0]["checked_at"] is None
    assert enr[0]["availability_reason"] in ("check_failed_http", "check_failed_timeout")


def test_everxcloud_collected_at_is_feed_updated_at(monkeypatch):
    t = (datetime.now(timezone.utc) - timedelta(minutes=4)).replace(microsecond=0)
    rows, _ = _everx_rows(monkeypatch, [_ex(BASE, updated_at=t.isoformat()), _ex(BASE, updated_at=t.isoformat())])
    assert rows[0]["collected_at"] == t.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_enrich_joins_everxcloud_and_vast_wave2_rows(monkeypatch):
    rows, _ = _everx_rows(monkeypatch, [_ex(BASE), _ex(BASE)])
    fake = VastFake({"H200": [{"offers": [offer("H200", 140)]}, {"offers": [offer("H200", 140)]}]})
    vrows, _ = _w2(monkeypatch, fake, ["H200"])
    _second(vrows)
    allrows = rows + vrows
    c.add_claim_fields(allrows)
    scout_io.rederive_overall({"rows": allrows}, set(), datetime.now(timezone.utc))
    feed = [
        {"vendor": "EverXCloud", "records": [
            {"gpu": "B300", "vram_gb": 288, "tier": "On-demand (Marketplace)", "hourly_usd": 7.7, "source_url": "u", "checked_at": NOW_ISO},
            {"gpu": "RTX 4090", "vram_gb": 24, "tier": "On-demand (Marketplace)", "hourly_usd": 0.35, "source_url": "u", "checked_at": NOW_ISO}]},
        {"vendor": "Vast.ai", "records": [
            {"gpu": "H200", "vram_gb": 140, "tier": "Marketplace on-demand (verified)", "hourly_usd": 2.0, "source_url": "u", "checked_at": NOW_ISO}]},
    ]
    enr, _ = e.enrich(feed, {"rows": allrows, "errors": {}, "meta": {}}, None)
    by = {(r["vendor"], r["gpu"]): r for r in enr}
    assert by[("EverXCloud", "B300")]["in_stock"] is True
    assert by[("EverXCloud", "RTX 4090")]["in_stock"] is False
    assert by[("Vast.ai", "H200")]["in_stock"] is True


# ---- importer ----

def test_importer_end_to_end_wave2(tmp_path, monkeypatch):
    enr_doc = {"version": "3.2", "generation_id": "w2", "rows": [
        {"vendor": "EverXCloud", "gpu": "B300", "vram_gb": 288, "tier": "On-demand (Marketplace)", "in_live_feed": True, "in_stock": True,
         "offer_count": 2, "availability_source": c.EVERX_URL, "availability_source_type": "public no-auth API",
         "availability_checked_at": NOW_ISO, "availability_expires_at": NOW_ISO, "availability_status": "in_stock"},
        {"vendor": "EverXCloud", "gpu": "RTX 4090", "vram_gb": 24, "tier": "On-demand (Marketplace)", "in_live_feed": True, "in_stock": False,
         "offer_count": 0, "availability_source": c.EVERX_URL, "availability_source_type": "public no-auth API",
         "availability_checked_at": NOW_ISO, "availability_expires_at": NOW_ISO, "availability_status": "out_of_stock"},
        {"vendor": "Vast.ai", "gpu": "H200", "vram_gb": 140, "tier": "Marketplace on-demand (verified)", "in_live_feed": True, "in_stock": True,
         "offer_count": 4, "availability_source": "https://console.vast.ai/api/v0/bundles/", "availability_source_type": "public no-auth API",
         "availability_checked_at": NOW_ISO, "availability_expires_at": NOW_ISO, "availability_status": "in_stock"},
        {"vendor": "EverXCloud", "gpu": "RTX 5090", "vram_gb": 32, "tier": "On-demand (Marketplace)", "in_live_feed": True, "in_stock": None,
         "availability_source": None, "availability_checked_at": None, "availability_status": "unknown"},
    ]}
    src = tmp_path / "feed_enriched_v2_latest.json"
    out = tmp_path / "latest.json"
    raw = json.dumps(enr_doc).encode()
    src.write_bytes(raw)
    man = tmp_path / "m.json"
    man.write_text(json.dumps({"files": {"feed_enriched_v2_latest.json": {"sha256": hashlib.sha256(raw).hexdigest()}}}))
    monkeypatch.setenv("LW_SCOUT_MANIFESTS", str(man))
    monkeypatch.setattr(imp, "SRC", src)
    monkeypatch.setattr(imp, "OUT", out)
    monkeypatch.setattr(imp, "published_feed_keys", lambda _d: set())
    imp.main()
    by = {(r["vendor"], r["gpu"]): r for r in json.loads(out.read_text())["rows"]}
    assert by[("EverXCloud", "B300")]["in_stock"] is True
    assert by[("EverXCloud", "RTX 4090")]["in_stock"] is False
    assert by[("Vast.ai", "H200")]["in_stock"] is True
    assert by.get(("EverXCloud", "RTX 5090"), {"in_stock": None})["in_stock"] is None  # unknown is never imported as a stock claim
