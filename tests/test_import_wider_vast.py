"""Tests for importing Vast.ai per-GPU / per-allocation wider-gpu rows (SDPE-62)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scout"))

import wider_gpu as w
from core import gpu_history as h
from core.gpu import record_problems
from scripts import import_scout_wider as imp

FIXTURE = ROOT / "scout" / "fixtures" / "vast_bundles_20261224.json"


def _fixture_rows():
    fx = json.loads(FIXTURE.read_text())
    by_gpu = {gn: (w._vast_url(gn), offs) for gn, offs in fx["by_gpu"].items()}
    return w.vast_rows(by_gpu, "2026-12-24T11:15:00Z", min_machines=5)


def test_vast_fixture_imports_cleanly_and_validates():
    rows = _fixture_rows()
    vast_doc = json.loads((ROOT / "data" / "gpu_pricing" / "vast.json").read_text())
    curated_before = [r for r in vast_doc["records"] if r.get("batch") != "wider-gpu"]

    out, unresolved, total = imp.apply({"Vast.ai": vast_doc}, rows)
    assert total == 8
    assert len(unresolved) == 4
    assert all("thin market" in u["reason"] for u in unresolved)

    doc = out["Vast.ai"]
    assert record_problems(doc) == []

    # Curated rows untouched
    curated_after = [r for r in doc["records"] if r.get("batch") != "wider-gpu"]
    assert curated_after == curated_before

    wider = {(r["gpu"], r.get("gpu_count") or 1): r for r in doc["records"] if r.get("batch") == "wider-gpu"}
    assert set(wider) == {
        ("A40", 1), ("B200", 1), ("B200", 2), ("B200", 4),
        ("B300", 1), ("RTX PRO 4000", 1), ("RTX PRO 5000", 1), ("RTX PRO 5000", 2),
    }

    # 1x row: marketplace status, lowest_offer_usd, offer_count, api_field quote
    b1 = wider[("B200", 1)]
    assert b1["price_status"] == "marketplace" and b1["lowest_offer_usd"] == 7.8 and b1["offer_count"] == 5
    assert b1["price_usd"] == 8.2 and b1["hourly_usd"] == 8.2 and b1["evidence_kind"] == "api_field"
    assert "$8.2" in b1["evidence"]["quote"] and "server =" not in b1["evidence"]["quote"]

    # Multi-GPU row: whole-server price_usd + per-GPU hourly_usd + both amounts in evidence.quote
    b2 = wider[("B200", 2)]
    assert b2["price_status"] == "listed" and "offer_count" not in b2
    assert b2["gpu_count"] == 2 and b2["min_gpus"] == 2
    assert b2["price_usd"] == 16.1 and b2["server_hourly_usd"] == 16.1 and b2["hourly_usd"] == 8.05
    assert "$8.05" in b2["evidence"]["quote"] and "$16.1/hr" in b2["evidence"]["quote"]
    assert b2["evidence_kind"] == "api_field"

    # Idempotent re-import
    out2, unresolved2, total2 = imp.apply({"Vast.ai": doc}, rows)
    assert total2 == total and out2["Vast.ai"] == doc and unresolved2 == unresolved


def test_vast_multigpu_passes_check_gpu_changes():
    rows = _fixture_rows()
    vast_doc = json.loads((ROOT / "data" / "gpu_pricing" / "vast.json").read_text())
    out, _, total = imp.apply({"Vast.ai": vast_doc}, rows)
    assert total == 8
    cur = out["Vast.ai"]

    prev = json.loads(json.dumps(cur))
    for r in prev["records"]:
        if r.get("batch") == "wider-gpu":
            r["price_usd"] = round(r["price_usd"] + 0.05, 4)
            r["hourly_usd"] = round(r["hourly_usd"] + 0.05, 4)
            r["checked_at"] = "2026-12-23T00:00:00Z"
            r["verified_at"] = "2026-12-23T00:00:00Z"
            r["evidence"]["checked_at"] = "2026-12-23T00:00:00Z"

    probs = h.change_problems(h.base_from_docs([prev]), [cur], "simulated-prev")
    assert probs == [], probs
