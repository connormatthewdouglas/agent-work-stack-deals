"""Runcrate offers[] change (SDPE-50): the Scout collector's rows import into data/gpu_pricing/runcrate.json as single concrete on-demand offers,
the aggregator hold is gone from the published data, and a failed or empty batch never empties or restamps the vendor file."""
import copy
import re
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scout"))
sys.path.insert(0, str(ROOT / "scripts"))
import import_scout_wider as imp  # noqa: E402
import wider_gpu as w  # noqa: E402
from core.gpu import load_vendor_files, record_problems  # noqa: E402

from tests.feed_presence import assert_runcrate_coverage  # noqa: E402

RAW = json.loads((ROOT / "scout" / "fixtures" / "runcrate_gpu_pricing_20261214.json").read_text())
FETCHED = datetime.fromisoformat(RAW["fetched_at"].replace("Z", "+00:00"))
SEEN = "2026-12-14T14:23:05Z"
OFFERS = RAW["offers"]


def _doc():
    """The vendor file as it stood with the aggregator hold: curated gpus[]-summary row + vendor-level stale, no wider-gpu rows."""
    return {"vendor": "Runcrate", "deal_id": None, "source_url": "https://www.runcrate.ai/api/gpu-pricing", "checked_at": "2026-10-29T23:14:39+00:00",
            "billing_granularity": None, "records": [],
            "extras": {k: {"status": "unknown", "text": "Not published on the pricing page.", "source_url": "https://www.runcrate.ai/api/gpu-pricing",
                           "checked_at": "2026-10-29T23:14:39+00:00"} for k in ("egress", "storage", "interruption")}}


def _batch(payload=RAW):
    rows, _ = w.runcrate_rows(payload, "2026-12-14T14:25:00Z", now=FETCHED + timedelta(minutes=2))
    return rows


def test_runcrate_is_an_importable_vendor_file():
    assert imp.FILES["Runcrate"] == "runcrate.json" and "Runcrate" in imp.BATCH_ONLY_VENDORS


def test_batch_rows_import_as_single_on_demand_offers_with_evidence():
    out, unresolved, total = imp.apply({"Runcrate": _doc()}, _batch())
    doc = out["Runcrate"]
    assert record_problems(doc) == [] and total == len(doc["records"]) == 73
    assert [u["gpu_model"] for u in unresolved] == ["GAUDI2"]  # no family in the repo: held with a reason, not guessed
    by_idx = {}
    for r in doc["records"]:
        assert r["batch"] == "wider-gpu" and r["tier"].startswith("On-demand instance (") and not r["interruptible"] and "tier_class" not in r
        assert r["region"] not in ("", "unknown", "all"), r  # every row states its own region
        n = r.get("gpu_count", 1)
        o = next(x for x in OFFERS if x["price_per_gpu_hour"] == r["hourly_usd"] and x["gpu_count"] == n and x["region"] == r["region"] and x["vram_gb"] == r["vram_gb"])  # a real offers[] entry (vram tells the 16GB/32GB and 40GB/80GB variants apart)
        assert r["tier"] == f"On-demand instance ({n}x GPU)" and o["pricing"] == "on_demand"
        assert (r.get("min_gpus", 1) == n) and (n == 1 or r["server_hourly_usd"] == round(o["price_per_gpu_hour"] * n, 4))
        assert r["checked_at"] == r["verified_at"] == r["evidence"]["checked_at"] == SEEN  # the feed's own time, not the import time
        assert r["source_url"] == r["evidence"]["source_url"] == "https://www.runcrate.ai/api/gpu-pricing"
        assert r["evidence_kind"] == "verbatim" and r["quote"] == r["evidence"]["quote"]
        verbatim = f"Runcrate offers[]: {o['gpu']} {o['gpu_count']}x, region {o['region']}, on_demand, " + "$" + f"{o['price_per_gpu_hour']}/GPU-hr"
        if n == 1:
            assert r["quote"] == verbatim  # 1x: the verbatim per-GPU quote, ending "/GPU-hr"
        else:
            # SDPE-61 (Bjorn OK 2026-12-24): multi-GPU rows keep the unchanged verbatim per-GPU quote, immediately followed by the
            # labelled importer-derived instance total (= published price_usd), so check_gpu_changes can see the new price
            assert verbatim.endswith("/GPU-hr")
            assert r["quote"] == verbatim + f" ({n} GPUs = $" + f"{r['price_usd']}" + f"/hr, importer-derived: price_per_gpu_hour x {n})"
            assert r["price_usd"] == round(o["price_per_gpu_hour"] * n, 6)
        assert len(r["quote"]) <= 200
        amts = {float(x) for x in re.findall(r"\$\s*([0-9][0-9,]*\.?[0-9]*)", r["evidence"]["quote"])}
        assert r["hourly_usd"] in amts  # T41-01: the published per-GPU price is a $ amount in evidence.quote
        assert ("min_gpus = gpu_count is an inference" in r["source_detail"]) == (r.get("gpu_count", 1) > 1)
        assert "payload sha256" in r["source_detail"] and "offers[" in r["source_detail"]
        by_idx[r["source_detail"].split("offers[")[1].split("]")[0]] = r
    assert len(by_idx) == len(doc["records"])  # one record per distinct offers[] position
    assert not any("Aggregated" in str(r.get("tier")) or "min_price_hr" in r["quote"] for r in doc["records"])


def test_import_is_idempotent_and_keeps_the_feed_time():
    first, _, _ = imp.apply({"Runcrate": _doc()}, _batch())
    again, _, _ = imp.apply(first, _batch())
    assert again["Runcrate"] == first["Runcrate"]


def test_empty_or_held_batch_leaves_the_runcrate_file_untouched():
    base, _, _ = imp.apply({"Runcrate": _doc()}, _batch())
    old = copy.deepcopy(base["Runcrate"])
    # the vendor probe failed: its kept last-good rows arrive marked held_probe_error and are never imported
    held = [dict(r, feed_status="held_probe_error", probe_error="URLError") for r in _batch()]
    for rows in ([], held):
        out, unresolved, total = imp.apply({"Runcrate": copy.deepcopy(old)}, rows)
        assert "Runcrate" not in out and total == 0, "the file must not be rewritten (no empty records, no new stamps)"
        assert any(u["vendor"] == "Runcrate" and "left unchanged" in u["reason"] for u in unresolved)
    # other vendors keep the original behaviour: an emptied file is still returned (unchanged contract)
    odoc = {"vendor": "Oblivus", "deal_id": None, "source_url": "https://oblivus.com/", "checked_at": "2026-12-14T00:00:00+00:00", "records": [], "extras": {}}
    out, _, _ = imp.apply({"Oblivus": odoc}, [])
    assert out["Oblivus"]["records"] == []


def test_failed_collection_never_creates_a_fresh_timestamp():
    rows = _batch()
    # a feed older than the payload age limit is a failed read: no rows
    with pytest.raises(ValueError):
        w.runcrate_rows(RAW, "x", now=FETCHED + timedelta(hours=w.RUNCRATE_MAX_PAYLOAD_AGE_H, seconds=1))
    assert {r["verified_at"] for r in rows} == {SEEN}


def test_published_runcrate_file_has_no_aggregator_hold():
    docs = {d["vendor"]: d for d in load_vendor_files()}
    d = docs["Runcrate"]
    assert "stale" not in d, "vendor-level aggregator hold must be gone"
    assert record_problems(d) == []
    assert d["records"] and all(r["batch"] == "wider-gpu" and not r.get("stale") for r in d["records"])
    assert not any("Aggregated" in str(r.get("tier")) for r in d["records"])
    # SDPE-61 (Bjorn OK 2026-12-24): 1x quotes end "/GPU-hr"; multi-GPU quotes are the verbatim per-GPU quote (ending "/GPU-hr")
    # immediately followed by the labelled importer-derived instance total. Pre-fix committed multi-GPU quotes are still bare verbatim.
    def _quote_ok(r):
        q, n = r["quote"], r.get("gpu_count") or 1
        if ", on_demand, $" not in q:
            return False
        if n == 1:
            return q.endswith("/GPU-hr")
        suffix = f" ({n} GPUs = $" + f"{r['price_usd']}" + f"/hr, importer-derived: price_per_gpu_hour x {n})"
        return q.endswith("/GPU-hr") or (q.endswith(suffix) and q[:-len(suffix)].endswith("/GPU-hr"))
    assert all(_quote_ok(r) for r in d["records"])
    # the extras (egress/storage/interruption) are untouched by this change: unknown stays unknown
    assert d["extras"]["egress"]["status"] == "unknown" and d["extras"]["storage"]["status"] == "unknown"


def test_published_feed_ranks_runcrate_instead_of_holding_it():
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())
    assert_runcrate_coverage(feed, next(d for d in load_vendor_files() if d["vendor"] == "Runcrate"))


def test_each_of_73_runcrate_offers_is_accounted_for_at_expiry(monkeypatch):
    from core.gpu import build_rates
    docs, _, _ = imp.apply({"Runcrate": _doc()}, _batch())
    doc = docs["Runcrate"]
    boundary = datetime.fromisoformat(SEEN.replace("Z", "+00:00")) + timedelta(hours=48)
    for offset, expected_count in [(0, 73), (1, 0)]:
        clock = boundary + timedelta(seconds=offset)
        monkeypatch.setenv("LW_AVAIL_NOW", clock.isoformat())
        built = build_rates([], vendor_docs=[doc], now=clock)
        assert not built["problems"] and len(built["rates"]) == expected_count
        built["feed_updated_at"] = clock.isoformat()
        assert_runcrate_coverage(built, doc)
        if expected_count:
            built["rates"].pop()
        else:
            built["held_stale"].pop()
        with pytest.raises(AssertionError):
            assert_runcrate_coverage(built, doc)
