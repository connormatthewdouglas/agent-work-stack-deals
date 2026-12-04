"""CMEE-30: last-known sold-out and failure_reason sold_out rank after in-stock rows."""
from datetime import datetime, timedelta, timezone

from core.cost_per_job import estimate_job_cost
from core.deals import out_of_stock, sold_out_for_rank

NOW = datetime(2026, 12, 4, 7, 0, 6, tzinfo=timezone.utc)
FRESH = (NOW - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
LAST_KNOWN_AT = (NOW - timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
EXPIRES = (NOW - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _av(**kw):
    a = {
        "status": kw.pop("status", "unknown"),
        "in_stock": kw.pop("in_stock", None),
        "checked_at": kw.pop("checked_at", FRESH),
        "last_known_in_stock": kw.pop("last_known_in_stock", None),
        "last_known_at": kw.pop("last_known_at", LAST_KNOWN_AT),
        "availability_expires_at": kw.pop("availability_expires_at", EXPIRES),
    }
    a.update(kw)
    return a


def _job_row(vendor, price, av, gpu="H100 PCIe"):
    return {
        "advertiser": vendor, "gpu": gpu, "vram_gb": 80, "price_usd": price,
        "hourly_equiv_usd": price, "gpu_count": 1, "min_gpus": 1, "unit": "hour",
        "tier": "On-demand", "tier_class": "on-demand", "interruptible": False,
        "billing_unit": "hourly", "price_status": "listed",
        "verified_at": FRESH, "checked_at": FRESH,
        "source_url": f"https://{vendor.lower().replace(' ', '')}.example/pricing",
        "deal_id": None, "availability": av,
    }


def _feed(rows):
    return {"rates": rows, "feed_updated_at": NOW.strftime("%Y-%m-%dT%H:%M:%SZ")}


def _hyperstack_sold_out_shape():
    """Reported Trial shape: in_stock null, failure_reason sold_out, $2.70."""
    return _job_row("Hyperstack", 2.70, _av(
        in_stock=None, failure_reason="sold_out", status="sold out",
        last_known_in_stock=None,
    ))


def _in_stock(vendor, price, gpu="H100 SXM"):
    return _job_row(vendor, price, _av(
        in_stock=True, last_known_in_stock=True, status="available when checked",
        failure_reason=None,
        availability_expires_at=(NOW + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    ), gpu=gpu)


def test_hyperstack_sold_out_failure_reason_ranks_below_in_stock():
    data = _feed([_hyperstack_sold_out_shape(), _in_stock("Civo", 2.99)])
    out = estimate_job_cost(data, "H100", 1, job_hours=1, now=NOW, top_n=10)
    names = [r["vendor"] for r in out["results"]]
    assert names == ["Civo", "Hyperstack"]
    hs = out["results"][1]
    assert hs["hourly_usd_per_gpu"] == 2.7
    assert hs["in_stock"] is None
    assert "last known sold out" in hs["availability_note"]
    # Row stays visible; staleness is not stripped.
    assert hs["availability"]["checked_at"] == FRESH
    assert hs["availability"]["last_known_at"] == LAST_KNOWN_AT
    assert hs["availability"]["availability_expires_at"] == EXPIRES
    assert hs["data_age_hours"] == 2.0
    assert "stale" in hs and "degraded" in hs
    assert out_of_stock(_hyperstack_sold_out_shape()) is False
    assert sold_out_for_rank(_hyperstack_sold_out_shape()) is True


def test_last_known_in_stock_false_is_demoted():
    sold = _job_row("Oblivus", 1.50, _av(
        in_stock=None, last_known_in_stock=False, status="unknown",
    ), gpu="H100")
    live = _in_stock("Civo", 2.99, gpu="H100")
    out = estimate_job_cost(_feed([sold, live]), "H100", 1, job_hours=1, now=NOW)
    assert [r["vendor"] for r in out["results"]] == ["Civo", "Oblivus"]
    assert "last known sold out" in out["results"][1]["availability_note"]
    assert out["results"][1]["availability"]["last_known_in_stock"] is False
    assert out["results"][1]["availability"]["last_known_at"] == LAST_KNOWN_AT


def test_plain_in_stock_true_is_unaffected():
    cheap = _in_stock("Hyperstack", 2.70, gpu="H100 PCIe")
    dear = _in_stock("Civo", 2.99, gpu="H100 SXM")
    # last_known False must not demote a current in_stock True claim.
    cheap["availability"]["last_known_in_stock"] = False
    out = estimate_job_cost(_feed([cheap, dear]), "H100", 1, job_hours=1, now=NOW)
    assert [r["vendor"] for r in out["results"]] == ["Hyperstack", "Civo"]
    assert out["results"][0]["in_stock"] is True
    assert "availability_note" not in out["results"][0] or "last known sold out" not in (
        out["results"][0].get("availability_note") or ""
    )
    assert sold_out_for_rank(cheap) is False
    assert out_of_stock(cheap) is False


def test_note_text_is_last_known_sold_out():
    row = _hyperstack_sold_out_shape()
    out = estimate_job_cost(_feed([row, _in_stock("Civo", 2.99)]), "H100", 1, job_hours=1, now=NOW)
    note = out["results"][1]["availability_note"]
    assert note.startswith("last known sold out")
    assert "ranked after in-stock/unknown rows" in note
    assert "Cheaper but last known sold out" in out["summary"]
