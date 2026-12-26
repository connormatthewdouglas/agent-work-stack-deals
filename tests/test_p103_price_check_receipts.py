"""P103: per-vendor-source price_check_request_id receipts for daily refresh, wider-GPU import, and Lium collector.

Contract (Core /workspace/core-plans/p103/answers-for-scout.txt & core/check_receipt.py):
- IDs match core.check_receipt.REQUEST_ID_RE and live on the record as check_request_id (never inside evidence).
- Prefixes: price-refresh-<vendor-slug>-..., wider-gpu-<vendor-slug>-..., lium-collect-...
- One ID shared per vendor-source price attempt in a run; distinct across distinct sources or real re-reads.
- scripts/refresh_gpu_prices.py skips price_check == "batch" rows completely (no fetch, no receipt id, no failure stamp).
- Failed checks never stamp a fresh check_request_id or fresh verified_at/checked_at; no backfill of untouched rows.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone

import pytest

from core.check_receipt import ID_KEY, REQUEST_ID_RE, price_check_fields
from core.gpu import record_problems
from scripts import collect_lium
from scripts import import_scout_wider as imp
from scripts import refresh_gpu_prices as rgp


NOW = datetime(2026, 12, 25, 22, 0, 0, tzinfo=timezone.utc)
NOW_ISO = "2026-12-25T22:00:00+00:00"
OLD_ISO = "2026-12-20T10:00:00+00:00"


class FakeFetcher:
    def __init__(self, responses: dict[str, tuple[int, str]], fetched_at: dict[str, datetime] | None = None):
        self.responses = responses
        self.fetched_at = fetched_at or {}
        self.calls: list[str] = []

    def get(self, url: str) -> tuple[int, str]:
        self.calls.append(url)
        return self.responses.get(url, (404, "not found"))


def _daily_record(
    gpu: str = "H100 SXM",
    price: float = 2.50,
    tier: str = "On-demand",
    url: str = "https://example.test/pricing",
    quote: str | None = None,
    **extra,
) -> dict:
    q = quote or f"{gpu} {tier} ${price:.2f}/hr"
    rec = {
        "vendor": "ExampleCloud",
        "gpu": gpu,
        "vram_gb": 80,
        "price_usd": price,
        "billing_unit": "hourly",
        "hourly_usd": price,
        "interruptible": False,
        "tier": tier,
        "quote": q,
        "source_url": url,
        "checked_at": OLD_ISO,
        "verified_at": OLD_ISO,
        "evidence": {"source_url": url, "quote": q, "checked_at": OLD_ISO},
    }
    rec.update(extra)
    return rec


def _vendor_doc(vendor: str, records: list[dict], url: str = "https://example.test/pricing") -> dict:
    return {
        "vendor": vendor,
        "deal_id": None,
        "source_url": url,
        "checked_at": OLD_ISO,
        "billing_granularity": "per-second",
        "records": records,
    }


# ---- 1. scripts/refresh_gpu_prices.py -------------------------------------------------------------------------

def test_refresh_stamps_one_shared_id_per_vendor_source_and_distinct_across_sources_and_runs():
    url_a = "https://example.test/pricing-a"
    url_b = "https://example.test/pricing-b"
    r1 = _daily_record("H100 SXM", 2.50, "On-demand", url=url_a)
    r2 = _daily_record("A100 SXM", 1.50, "On-demand", url=url_a)
    r3 = _daily_record("L40S", 0.90, "On-demand", url=url_b, vram_gb=48)
    doc = _vendor_doc("Example Cloud", [r1, r2, r3], url=url_a)

    fetcher = FakeFetcher(
        {
            url_a: (200, "<html><body>H100 SXM On-demand $2.50/hr. A100 SXM On-demand $1.50/hr.</body></html>"),
            url_b: (200, "<html><body>L40S On-demand $0.90/hr.</body></html>"),
        },
        fetched_at={url_a: NOW, url_b: NOW},
    )

    rep = rgp.refresh([doc], fetcher, NOW, confirmations=[])
    assert [x["result"] for x in rep] == ["unchanged", "unchanged", "unchanged"]

    id1, id2, id3 = r1[ID_KEY], r2[ID_KEY], r3[ID_KEY]
    assert id1 == id2, "same (vendor, source_url) in one run must share one check_request_id"
    assert id3 != id1, "distinct source_url must get a distinct check_request_id"
    for r in (r1, r2, r3):
        rid = r[ID_KEY]
        assert rid.startswith("price-refresh-example-cloud-20261225T220000Z-")
        assert REQUEST_ID_RE.fullmatch(rid)
        assert ID_KEY not in r["evidence"], "check_request_id must live on record, not in evidence"
        pcf = price_check_fields(r)
        assert pcf["price_check_outcome"] == "ok"
        assert pcf["price_check_request_id"] == rid
        assert pcf["price_check_request_id_null_reason"] is None

    # A second real re-read mints a fresh id
    doc2 = copy.deepcopy(doc)
    rgp.refresh([doc2], fetcher, NOW, confirmations=[])
    assert doc2["records"][0][ID_KEY] != id1
    assert REQUEST_ID_RE.fullmatch(doc2["records"][0][ID_KEY])


def test_refresh_skips_batch_rows_without_fetch_receipt_or_failure_stamp():
    daily_url = "https://example.test/daily"
    batch_url = "https://api.example.test/graphql"
    daily = _daily_record("H100 SXM", 2.50, "On-demand", url=daily_url)
    batch = _daily_record(
        "L4",
        0.59,
        "Community Cloud",
        url=batch_url,
        vram_gb=24,
        batch="wider-gpu",
        price_check="batch",
    )
    batch_before = copy.deepcopy(batch)
    doc = _vendor_doc("RunPod", [daily, batch], url=daily_url)

    fetcher = FakeFetcher(
        {
            daily_url: (200, "<html><body>H100 SXM On-demand $2.50/hr.</body></html>"),
            batch_url: (500, "should never be fetched"),
        },
        fetched_at={daily_url: NOW},
    )

    rep = rgp.refresh([doc], fetcher, NOW, confirmations=[])
    assert batch_url not in fetcher.calls, "refresh must not fetch price_check=='batch' rows"
    assert batch == batch_before, "batch row must remain completely untouched"
    assert ID_KEY not in batch
    assert "last_failed_check_at" not in batch
    assert "stale" not in batch
    assert rep[0]["result"] == "unchanged"
    assert rep[1]["result"] == "skipped (batch row, re-read only by Scout batch)"
    assert daily[ID_KEY].startswith("price-refresh-runpod-")
    assert REQUEST_ID_RE.fullmatch(daily[ID_KEY])


def test_refresh_failed_check_never_stamps_fresh_id_or_verified_timestamp():
    url = "https://example.test/pricing"
    prior_id = "price-refresh-examplecloud-20261220T100000Z-abcdef12"
    r_with_prior = _daily_record("H100 SXM", 2.50, "On-demand", url=url, check_request_id=prior_id)
    r_without_prior = _daily_record("A100 SXM", 1.50, "On-demand", url=url)
    doc = _vendor_doc("ExampleCloud", [r_with_prior, r_without_prior], url=url)

    fetcher = FakeFetcher({url: (503, "service unavailable")})
    rep = rgp.refresh([doc], fetcher, NOW, confirmations=[])
    assert all(x["result"].startswith("unreadable:") for x in rep)

    # Prior verified_at/checked_at and check_request_id are never bumped or overwritten on failure
    assert r_with_prior["checked_at"] == OLD_ISO
    assert r_with_prior["verified_at"] == OLD_ISO
    assert r_with_prior[ID_KEY] == prior_id
    assert r_with_prior["last_failed_check_at"] == NOW_ISO

    assert r_without_prior["checked_at"] == OLD_ISO
    assert r_without_prior["verified_at"] == OLD_ISO
    assert ID_KEY not in r_without_prior
    assert r_without_prior["last_failed_check_at"] == NOW_ISO
    pcf = price_check_fields(r_without_prior)
    assert pcf["price_check_outcome"] == "failed"
    assert pcf["price_check_request_id"] is None
    assert pcf["price_check_request_id_null_reason"] == "receipt_not_recorded"


# ---- 2. scripts/import_scout_wider.py -------------------------------------------------------------------------

def _wider_row(**kw) -> dict:
    base = {
        "vendor": "RunPod",
        "gpu_model": "L4",
        "vram_gb": 24,
        "tier": "Secure Cloud",
        "price_usd_hr": 0.59,
        "billing_unit": "hourly",
        "gpu_count": 1,
        "min_gpus": 1,
        "region": "US",
        "source_url": "https://api.runpod.io/graphql",
        "source_detail": "https://api.runpod.io/graphql",
        "price_basis": "RunPod GraphQL securePrice (list price, 1 GPU)",
        "verified_at": "2026-12-25T21:00:00Z",
        "batch": "wider-gpu",
    }
    base.update(kw)
    return base


def test_wider_import_stamps_valid_shared_id_per_vendor_source_and_preserves_curated():
    curated = _daily_record("H100 SXM", 2.50, "Secure Cloud", url="https://runpod.io/pricing")
    curated["vendor"] = "RunPod"
    curated_before = copy.deepcopy(curated)

    docs = {
        "RunPod": _vendor_doc("RunPod", [curated], url="https://runpod.io/pricing"),
        "99Stack Cloud": _vendor_doc("99Stack Cloud", [], url="https://www.99stack.com/"),
    }
    rows = [
        _wider_row(vendor="RunPod", gpu_model="L4", vram_gb=24, price_usd_hr=0.59, verbatim_quote="L4 $0.59/hr"),
        _wider_row(vendor="RunPod", gpu_model="L40S", vram_gb=48, price_usd_hr=1.14, verbatim_quote="L40S $1.14/hr"),
        # 99Stack Cloud uses distinct product-page source URLs per GPU
        _wider_row(
            vendor="99Stack Cloud",
            gpu_model="L4",
            vram_gb=24,
            tier="On-demand",
            price_usd_hr=0.55,
            source_url="https://www.99stack.com/products/nvme-vps-gpu-nvidia-l4",
            source_detail="https://www.99stack.com/products/nvme-vps-gpu-nvidia-l4",
            verbatim_quote="NVIDIA L4 $0.55/hr",
        ),
        _wider_row(
            vendor="99Stack Cloud",
            gpu_model="L40S",
            vram_gb=48,
            tier="On-demand",
            price_usd_hr=1.10,
            source_url="https://www.99stack.com/products/nvme-vps-gpu-nvidia-l40s",
            source_detail="https://www.99stack.com/products/nvme-vps-gpu-nvidia-l40s",
            verbatim_quote="NVIDIA L40S $1.10/hr",
        ),
    ]

    out, unresolved, total = imp.apply(docs, rows)
    assert unresolved == []
    assert total == 4

    # Curated row never backfilled or mutated
    rp_recs = out["RunPod"]["records"]
    assert rp_recs[0] == curated_before
    assert ID_KEY not in rp_recs[0]

    # RunPod wider rows share one valid wider-gpu-runpod-... id
    rp_wider = [r for r in rp_recs if r.get("batch") == "wider-gpu"]
    assert len(rp_wider) == 2
    assert rp_wider[0][ID_KEY] == rp_wider[1][ID_KEY]
    assert rp_wider[0][ID_KEY].startswith("wider-gpu-runpod-20261225T210000Z-")
    assert REQUEST_ID_RE.fullmatch(rp_wider[0][ID_KEY])
    for r in rp_wider:
        assert ID_KEY not in r["evidence"]
        pcf = price_check_fields(r)
        assert pcf["price_check_outcome"] == "ok"
        assert pcf["price_check_request_id"] == r[ID_KEY]
        assert pcf["price_check_request_id_null_reason"] is None

    # 99Stack Cloud rows from distinct source URLs get distinct ids
    ns_recs = out["99Stack Cloud"]["records"]
    assert len(ns_recs) == 2
    assert ns_recs[0][ID_KEY] != ns_recs[1][ID_KEY]
    for r in ns_recs:
        assert r[ID_KEY].startswith("wider-gpu-99stack-cloud-20261225T210000Z-")
        assert REQUEST_ID_RE.fullmatch(r[ID_KEY])

    # A real re-read (later collected_at) mints a distinct id
    rows_next = [{**r, "verified_at": "2026-12-25T23:00:00Z"} for r in rows[:2]]
    out_next, _, _ = imp.apply({"RunPod": out["RunPod"]}, rows_next)
    rp_next = [r for r in out_next["RunPod"]["records"] if r.get("batch") == "wider-gpu"]
    assert rp_next[0][ID_KEY] != rp_wider[0][ID_KEY]
    assert rp_next[0][ID_KEY].startswith("wider-gpu-runpod-20261225T230000Z-")


def test_wider_import_preserves_valid_incoming_id_and_leaves_failed_batch_vendor_untouched():
    collector_id = "wider-gpu-runpod-20261225T210000Z-1234abcd"
    existing_rc = _daily_record(
        "A10",
        1.85,
        "On-demand",
        url="https://www.runcrate.ai/api/gpu-pricing",
        vram_gb=24,
        batch="wider-gpu",
        price_check="batch",
    )
    existing_rc["vendor"] = "Runcrate"
    docs = {
        "RunPod": _vendor_doc("RunPod", [], url="https://runpod.io/pricing"),
        "Runcrate": _vendor_doc("Runcrate", [copy.deepcopy(existing_rc)], url="https://www.runcrate.ai/api/gpu-pricing"),
    }
    rows = [
        _wider_row(vendor="RunPod", gpu_model="L4", vram_gb=24, check_request_id=collector_id),
        # Unresolvable / failed Runcrate row (missing price): Runcrate has 0 importable rows -> file left untouched
        _wider_row(vendor="Runcrate", gpu_model="A10", vram_gb=24, price_usd_hr=None, verbatim_quote=""),
    ]

    out, unresolved, total = imp.apply(docs, rows)
    assert total == 1
    assert out["RunPod"]["records"][0][ID_KEY] == collector_id
    # Batch-only vendor with no importable rows is omitted from out (never restamped or marked failed)
    assert "Runcrate" not in out
    assert any(u["vendor"] == "Runcrate" and "left unchanged" in u["reason"] for u in unresolved)


# ---- 3. scripts/collect_lium.py -------------------------------------------------------------------------------

def _lium_payload(generated_at: str = "2026-12-25T21:55:00Z") -> dict:
    return {
        "generated_at": generated_at,
        "nodes": [
            {
                "id": "node-1",
                "gpu_model": "H100 80GB HBM3",
                "gpu_memory_gb": 80,
                "tier": "secure",
                "available_now": True,
                "available_gpu_count": 8,
                "min_rentable_gpu_count": 8,
                "price_per_gpu_hour": 2.10,
                "city": "Dallas",
                "country": "US",
                "rent_url": "https://lium.io/rent/node-1",
                "last_verified_at": generated_at,
            },
            {
                "id": "node-2",
                "gpu_model": "H100 80GB HBM3",
                "gpu_memory_gb": 80,
                "tier": "secure",
                "available_now": True,
                "available_gpu_count": 2,
                "min_rentable_gpu_count": 1,
                "price_per_gpu_hour": 2.50,
                "city": "Ashburn",
                "country": "US",
                "rent_url": "https://lium.io/rent/node-2",
                "last_verified_at": generated_at,
            },
            {
                "id": "node-3",
                "gpu_model": "RTX 4090",
                "gpu_memory_gb": 24,
                "tier": "spot",
                "available_now": True,
                "available_gpu_count": 4,
                "min_rentable_gpu_count": 1,
                "price_per_gpu_hour": 0.42,
                "city": "Frankfurt",
                "country": "DE",
                "rent_url": "https://lium.io/rent/node-3",
                "last_verified_at": generated_at,
            },
        ],
    }


def test_lium_collect_stamps_one_shared_id_per_attempt_and_distinct_across_runs():
    old_doc = {
        "records": [
            {
                "vendor": "Lium",
                "gpu": "A100 SXM",
                "vram_gb": 80,
                "price_usd": 1.20,
                "billing_unit": "hourly",
                "hourly_usd": 1.20,
                "interruptible": False,
                "tier": collect_lium.TIERS["secure"],
                "form_factor": "SXM",
                "quote": "Lium nodes API old quote $1.2",
                "source_url": collect_lium.NODES_URL,
                "checked_at": OLD_ISO,
                "verified_at": OLD_ISO,
                "evidence": {"source_url": collect_lium.NODES_URL, "quote": "Lium nodes API old quote $1.2", "checked_at": OLD_ISO},
            }
        ]
    }

    doc1, _ = collect_lium.build(_lium_payload(), old_doc, NOW)
    # Expect cheapest H100, lowmin H100, cheapest RTX 4090, and vanished A100 SXM (4 rows)
    assert len(doc1["records"]) == 4
    ids = {r[ID_KEY] for r in doc1["records"]}
    assert len(ids) == 1, "all rows decided by one Lium attempt must share one check_request_id"
    rid1 = next(iter(ids))
    assert rid1.startswith("lium-collect-20261225T215500Z-")
    assert REQUEST_ID_RE.fullmatch(rid1)
    for r in doc1["records"]:
        assert ID_KEY not in r["evidence"]
        pcf = price_check_fields(r)
        assert pcf["price_check_outcome"] == "ok"
        assert pcf["price_check_request_id"] == rid1
        assert pcf["price_check_request_id_null_reason"] is None

    # record_problems accepts check_request_id on live records
    live_doc = {**doc1, "records": [r for r in doc1["records"] if not r.get("stale")]}
    assert record_problems(live_doc) == []

    # Separate attempt mints a distinct id
    doc2, _ = collect_lium.build(_lium_payload(), None, NOW)
    rid2 = doc2["records"][0][ID_KEY]
    assert rid2 != rid1
    assert REQUEST_ID_RE.fullmatch(rid2)


def test_lium_collect_stale_payload_refuses_without_stamping():
    stale_payload = _lium_payload(generated_at="2026-12-25T20:00:00Z")  # 120 min old > MAX_AGE_MIN (60)
    with pytest.raises(SystemExit, match="refused"):
        collect_lium.build(stale_payload, None, NOW)


# ---- 4. Missing / malformed check_request_id handled honestly by price_check_fields ---------------------------

@pytest.mark.parametrize("bad_id", [0, 123, True, "", "   ", "bad-id", "price-refresh-runpod-20261225T220000Z-UPPER123", ["x"]])
def test_price_check_fields_handles_malformed_ids_honestly(bad_id):
    rec = {"checked_at": NOW_ISO, ID_KEY: bad_id}
    pcf = price_check_fields(rec)
    assert pcf["price_check_outcome"] == "ok"
    assert pcf["price_check_request_id"] is None
    assert pcf["price_check_request_id_null_reason"] == "receipt_malformed"


def test_price_check_fields_missing_and_never_checked():
    pre_p103 = price_check_fields({"checked_at": NOW_ISO})
    assert pre_p103["price_check_outcome"] == "ok"
    assert pre_p103["price_check_request_id"] is None
    assert pre_p103["price_check_request_id_null_reason"] == "receipt_not_recorded"

    never = price_check_fields({})
    assert never["price_check_outcome"] == "never_checked"
    assert never["price_check_request_id"] is None
    assert never["price_check_request_id_null_reason"] == "never_checked"
