"""P149: additive node-identity coverage beyond Lium + per-pull coverage reporting.

Uses real captured vendor fixtures (no network, no secrets, no timestamp restamps).
"""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.node_identity import identity_fields
from scripts import import_scout_wider as ISW

ROOT = Path(__file__).resolve().parents[1]
SCOUT_DIR = ROOT / "scout"
FIXTURES = SCOUT_DIR / "fixtures"

if str(SCOUT_DIR) not in sys.path:
    sys.path.insert(0, str(SCOUT_DIR))
import wider_gpu as WG  # noqa: E402

_cl_spec = importlib.util.spec_from_file_location("collect_lium_p149", ROOT / "scripts" / "collect_lium.py")
CL = importlib.util.module_from_spec(_cl_spec)
_cl_spec.loader.exec_module(CL)


def _load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


NODE_KEYS = ("node_id", "node_id_kind", "node_id_source", "collection_presence")


def test_everxcloud_fixture_emits_offer_id_and_imports_cleanly():
    raw = _load_fixture("everxcloud_pricing_20261224.json")
    updated = datetime.fromisoformat(raw["updated_at"].replace("Z", "+00:00"))
    rows, st = WG.everxcloud_rows(raw, "2026-12-24T10:20:00Z", now=updated + timedelta(minutes=2))
    assert len(rows) == st["groups"] == 34
    raw_ids = {o["offer_id"].strip() for o in raw["offers"] if isinstance(o.get("offer_id"), str)}
    imported = 0
    for r in rows:
        assert isinstance(r["offer_id"], str) and r["offer_id"] in raw_ids
        assert r["offer_id_kind"] == "offer"
        assert r["offer_id_source"] == "offers[].offer_id"
        assert all(k not in r for k in NODE_KEYS)
        rec, why = ISW.normalize_ex(r)
        if rec is None:
            assert why and "unsupported GPU" in why
            continue
        imported += 1
        assert why is None
        assert rec["offer_id"] == r["offer_id"]
        assert rec["offer_id_kind"] == "offer"
        assert rec["offer_id_source"] == "offers[].offer_id"
        assert all(k not in rec for k in NODE_KEYS)
        idf = identity_fields(rec)
        assert idf["node_id"] is None and idf["collection_presence"] is None
    assert imported == 24

    # Blank/missing offer_id is rejected by everxcloud_rows and never fabricated by normalize_ex
    mut = copy.deepcopy(raw)
    mut["offers"][0]["offer_id"] = "   "
    rows2, st2 = WG.everxcloud_rows(mut, "2026-12-24T10:20:00Z", now=updated + timedelta(minutes=2))
    assert len(rows2) == 33 and st2["invalid"] == 1
    blank_row = dict(rows[0], offer_id="   ")
    rec_blank, why_blank = ISW.normalize_ex(blank_row)
    assert why_blank is None and rec_blank is not None
    assert all(k not in rec_blank for k in NODE_KEYS + ("offer_id", "offer_id_kind", "offer_id_source"))


def test_import_scout_wider_maps_legacy_everxcloud_offer_id_without_node_id():
    """Existing live wider_gpu_prices_latest.json rows carry offer_id before live collector sync."""
    raw = _load_fixture("everxcloud_pricing_20261224.json")
    updated = datetime.fromisoformat(raw["updated_at"].replace("Z", "+00:00"))
    rows, _ = WG.everxcloud_rows(raw, "2026-12-24T10:20:00Z", now=updated + timedelta(minutes=2))
    legacy = dict(rows[0])
    for k in NODE_KEYS + ("offer_id_kind", "offer_id_source"):
        legacy.pop(k, None)
    rec, why = ISW.normalize_ex(legacy)
    assert why is None and rec is not None
    assert rec["offer_id"] == legacy["offer_id"]
    assert rec["offer_id_kind"] == "offer"
    assert rec["offer_id_source"] == "offers[].offer_id"
    assert all(k not in rec for k in NODE_KEYS)

    # Even an older batch that copied the offer ID into node fields must not publish it as a machine ID.
    previous = dict(legacy, node_id=legacy["offer_id"], node_id_kind="offer",
                    node_id_source="offers[].offer_id", collection_presence="present")
    rec2, why2 = ISW.normalize_ex(previous)
    assert why2 is None and rec2 is not None
    assert rec2["offer_id"] == legacy["offer_id"]
    assert all(k not in rec2 for k in NODE_KEYS)
    cov = WG.node_id_coverage([previous])
    assert cov["rows_with_node_id"] == 0 and cov["rows_with_offer_id"] == 1
    icov = ISW.node_id_coverage({"EverXCloud": {"records": [dict(previous, batch="wider-gpu")]}})
    assert icov["rows_with_node_id"] == 0 and icov["rows_with_offer_id"] == 1


def test_vast_fixture_keeps_median_node_id_absent_and_sets_lowest_offer_node_id():
    raw = _load_fixture("vast_bundles_20261224.json")
    offers_by_gpu = {gn: (WG._vast_url(gn), offs) for gn, offs in raw["by_gpu"].items()}
    rows = WG.vast_rows(offers_by_gpu, "2026-12-24T11:15:00Z", min_machines=5)
    pub = [r for r in rows if not r.get("feed_status")]
    held = [r for r in rows if r.get("feed_status") == "held_below_min_offers"]
    assert pub, "expected at least one publishable Vast row in fixture"
    for r in pub:
        # Median-priced aggregate row must NOT pretend to be a single node_id
        assert "node_id" not in r
        assert isinstance(r.get("lowest_offer_node_id"), str) and r["lowest_offer_node_id"].isdigit()
        assert r["lowest_offer_node_id_kind"] == "machine"
        assert r["lowest_offer_node_id_source"] == "offers[].machine_id"
        rec, why = ISW.normalize_ex(r)
        assert why is None and rec is not None
        assert "node_id" not in rec
        assert rec["market_sample"]["lowest_offer_node_id"] == r["lowest_offer_node_id"]
        if (rec.get("gpu_count") or 1) == 1 and rec.get("lowest_offer_usd") is not None:
            assert rec["lowest_offer_node_id"] == r["lowest_offer_node_id"]
            assert rec["lowest_offer_node_id_kind"] == "machine"
            assert rec["lowest_offer_node_id_source"] == "offers[].machine_id"
    for r in held:
        assert "node_id" not in r and "lowest_offer_node_id" not in r


def test_clore_rows_keeps_median_node_id_absent_and_sets_lowest_offer_node_id():
    servers = [
        {"id": 128300 + i, "rented": False, "gpu_array": ["NVIDIA GeForce RTX 5090"],
         "specs": {"gpu": "1x NVIDIA GeForce RTX 5090", "gpuram": 32},
         "price": {"on_demand": {"USD-Blockchain": 12.0 + i * 2.4}}}
        for i in range(6)
    ]
    rows = WG.clore_rows(servers, "2026-12-29T12:00:00Z", min_machines=5)
    priced = [r for r in rows if r.get("price_usd_hr") is not None]
    assert len(priced) == 1
    r = priced[0]
    assert "node_id" not in r
    assert r["lowest_offer_node_id"] == "128300"
    assert r["lowest_offer_node_id_kind"] == "machine"
    assert r["lowest_offer_node_id_source"] == "servers[].id"
    rec, why = ISW.normalize_ex(r)
    assert why is None and rec is not None
    assert "node_id" not in rec
    assert rec["lowest_offer_node_id"] == "128300"
    assert rec["market_sample"]["lowest_offer_node_id"] == "128300"


def test_runcrate_fixture_never_fabricates_node_id():
    raw = _load_fixture("runcrate_gpu_pricing_20261214.json")
    fetched = datetime.fromisoformat(raw["fetched_at"].replace("Z", "+00:00"))
    rows, _ = WG.runcrate_rows(raw, "2026-12-14T14:25:00Z", now=fetched + timedelta(minutes=2))
    assert rows
    assert all("node_id" not in r and "lowest_offer_node_id" not in r for r in rows)


def test_lium_collector_adds_kind_source_and_prints_coverage():
    gen = "2026-12-29T15:00:00Z"
    now = datetime(2026, 12, 29, 15, 2, tzinfo=timezone.utc)
    nodes = [
        {"id": "uuid-a", "gpu_model": "RTX 5090", "tier": "secure", "available_now": True,
         "available_gpu_count": 4, "gpu_count": 8, "min_rentable_gpu_count": 2,
         "price_per_gpu_hour": 0.45, "city": "Paris", "country": "France", "gpu_memory_gb": 32,
         "rent_url": "https://lium.io/browse-pods/uuid-a", "last_verified_at": gen},
        {"id": "uuid-b", "gpu_model": "RTX 5090", "tier": "secure", "available_now": True,
         "available_gpu_count": 2, "gpu_count": 8, "min_rentable_gpu_count": 1,
         "price_per_gpu_hour": 0.55, "city": "Paris", "country": "France", "gpu_memory_gb": 32,
         "rent_url": "https://lium.io/browse-pods/uuid-b", "last_verified_at": gen},
    ]
    doc, log = CL.build({"generated_at": gen, "nodes": nodes}, None, now)
    assert len(doc["records"]) == 2
    for r in doc["records"]:
        assert r["node_id"] in ("uuid-a", "uuid-b")
        assert r["node_id_kind"] == "machine"
        assert r["node_id_source"] == "nodes[].id"
    assert any("Lium node_id coverage: 2/2 priced records" in ln for ln in log)


def test_node_id_coverage_helpers_for_collector_and_importer():
    ex_raw = _load_fixture("everxcloud_pricing_20261224.json")
    ex_upd = datetime.fromisoformat(ex_raw["updated_at"].replace("Z", "+00:00"))
    ex_rows, _ = WG.everxcloud_rows(ex_raw, "2026-12-24T10:20:00Z", now=ex_upd + timedelta(minutes=2))
    vast_raw = _load_fixture("vast_bundles_20261224.json")
    vast_rows = WG.vast_rows({gn: (WG._vast_url(gn), offs) for gn, offs in vast_raw["by_gpu"].items()},
                             "2026-12-24T11:15:00Z", min_machines=5)
    rc_raw = _load_fixture("runcrate_gpu_pricing_20261214.json")
    rc_fetched = datetime.fromisoformat(rc_raw["fetched_at"].replace("Z", "+00:00"))
    rc_rows, _ = WG.runcrate_rows(rc_raw, "2026-12-14T14:25:00Z", now=rc_fetched + timedelta(minutes=2))

    combined = ex_rows + vast_rows + rc_rows
    cov = WG.node_id_coverage(combined)
    assert cov["rows_with_node_id"] == 0
    assert cov["rows_with_offer_id"] == 34
    assert cov["by_kind"] == {}
    assert cov["by_vendor"]["EverXCloud"]["rows_with_node_id"] == 0
    assert cov["by_vendor"]["EverXCloud"]["rows_with_offer_id"] == 34
    assert cov["by_vendor"]["Runcrate"]["rows_with_node_id"] == 0
    assert cov["by_vendor"]["Runcrate"]["rows_with_offer_id"] == 0
    assert cov["by_vendor"]["Vast.ai"]["rows_with_node_id"] == 0
    assert cov["by_vendor"]["Vast.ai"]["rows_with_lowest_offer_node_id"] > 0
    line = WG.format_node_id_coverage(cov)
    node_line, offer_line = line.split("; offer_id coverage: ")
    assert node_line.startswith(f"node_id coverage (machine): 0/{len(combined)} rows")
    assert "EverXCloud=0/34" in node_line and "Runcrate=0/" in node_line
    assert offer_line.startswith(f"34/{len(combined)} rows") and "EverXCloud=34/34" in offer_line

    machine = {"vendor": "Lium", "node_id": "machine-1", "node_id_kind": "machine"}
    mixed = WG.node_id_coverage(combined + [machine])
    assert mixed["rows_with_node_id"] == 1 and mixed["rows_with_offer_id"] == 34
    assert mixed["by_kind"] == {"machine": 1}

    # Importer coverage helper over applied docs
    docs = {v: {"vendor": v, "records": []} for v in ("EverXCloud", "Vast.ai", "Runcrate")}
    new_docs, _unres, _tot = ISW.apply(docs, combined, names=[])
    icov = ISW.node_id_coverage(new_docs)
    assert icov["rows_with_node_id"] == 0
    assert icov["rows_with_offer_id"] == icov["by_vendor"]["EverXCloud"]["total_rows"] > 0
    assert icov["by_vendor"]["EverXCloud"]["rows_with_node_id"] == 0
    assert icov["by_vendor"]["EverXCloud"]["rows_with_offer_id"] == icov["rows_with_offer_id"]
    assert icov["by_vendor"]["Runcrate"]["rows_with_node_id"] == 0
    assert icov["by_vendor"]["Vast.ai"]["rows_with_lowest_offer_node_id"] > 0
    iline = ISW.format_node_id_coverage(icov)
    inode, ioffer = iline.split("; offer_id coverage: ")
    assert inode.startswith(f"node_id coverage (machine): 0/{icov['total_rows']} rows")
    n = icov["rows_with_offer_id"]
    assert f"EverXCloud=0/{n}" in inode and f"EverXCloud={n}/{n}" in ioffer
