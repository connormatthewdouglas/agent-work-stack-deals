"""P112 (Brain #2002, #2123) + P113 (Brain #2003): actionable ranking, rentable_now/unverified split,
stock age beside price age, distinct not_checked state, outage_marker denominators/date on row face,
and available_definition in tool output.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"


def _clock() -> datetime:
    v = os.environ.get("LW_AVAIL_NOW")
    now = datetime.fromisoformat(v.replace("Z", "+00:00")) if v else datetime.now(timezone.utc)
    return now.astimezone(timezone.utc).replace(microsecond=0)


def _ts(now: datetime, hours_ago: float) -> str:
    return (now - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rate(vendor: str, price: float, now: datetime, *, gpu: str = "H100 PCIe", tier: str = "On-demand",
          tier_class: str = "on-demand", price_hours_old: float = 2.0, availability: dict | None = None,
          provider_outage_ref: str | None = None) -> dict:
    pts = _ts(now, price_hours_old)
    r = {
        "advertiser": vendor,
        "gpu": gpu,
        "vram_gb": 80,
        "tier": tier,
        "tier_class": tier_class,
        "price_usd": price,
        "hourly_equiv_usd": price,
        "unit": "hour",
        "gpu_count": 1,
        "source_url": f"https://example.test/{vendor.lower().replace(' ', '-')}",
        "verified_at": pts,
        "checked_at": pts,
        "availability": availability if availability is not None else {
            "status": "unknown", "in_stock": None, "checked_at": None,
            "last_known_in_stock": None, "last_known_at": None,
            "failure_reason": None, "failure_reason_detail": None,
        },
    }
    if provider_outage_ref:
        r["provider_outage_ref"] = provider_outage_ref
    return r


def _load_custom_feed(tmp_path, monkeypatch, rates, *, provider_outages=None, provider_partial_outages=None, now=None):
    now = now or _clock()
    doc = {
        "feed_updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "hours_per_month": 730,
        "held_stale": [],
        "rates": rates,
        "provider_outages": provider_outages or [],
        "provider_partial_outages": provider_partial_outages or [],
    }
    p = tmp_path / "gpu-prices.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    from core.deals import GpuPricesLoader
    from mcp_server import server
    monkeypatch.setattr(server, "gpu_loader", GpuPricesLoader(file=str(p)))
    return server, now


def _outage_record(provider: str, tier: str, affected_keys: list[str], checked_at: str, *,
                   status: str = "full_outage", reason: str = "check_failed_http:http_401",
                   rows_n: int = 8, probed_rows_n: int = 6, failed_rows_n: int = 6,
                   unprobed_rows_n: int = 2, usable_rows_n: int = 0) -> dict:
    return {
        "id": f"{provider}|{tier}",
        "provider": provider,
        "tier": tier,
        "status": status,
        "reason": reason,
        "affected_keys": affected_keys,
        "affected_count": len(affected_keys),
        "last_attempt_at": checked_at,
        "rows_n": rows_n,
        "probed_rows_n": probed_rows_n,
        "failed_rows_n": failed_rows_n,
        "unprobed_rows_n": unprobed_rows_n,
        "usable_rows_n": usable_rows_n,
    }


def test_mixed_healthy_outaged_not_checked_stale_and_sold_out(tmp_path, monkeypatch):
    """P112 + P113 core contract: healthy rentable_now ranks #1 and is recommended_rate; cheaper outaged and
    never-probed rows are demoted to unverified (never hidden), with stock_age_hours, stock_probe_state, and
    outage_marker denominators/date on the row face."""
    now = _clock()
    outage_ts = _ts(now, 48.0)
    avail_ts = _ts(now, 1.5)
    stale_ts = _ts(now, 6.0)
    sold_ts = _ts(now, 1.0)

    rates = [
        # Cheaper but actively outaged
        _rate("OutageCloud", 1.80, now, availability={
            "status": "unknown (stale)", "in_stock": None, "checked_at": outage_ts,
            "last_known_in_stock": True, "last_known_at": outage_ts,
            "availability_stale": True, "failure_reason": "other", "failure_reason_detail": "http_401",
            "availability_reason": "check_failed_http",
        }, provider_outage_ref="OutageCloud|On-demand"),
        # Cheaper but never probed (new vendor price reference only)
        _rate("NewVendor", 2.00, now),
        # Healthy, confirmed available inside freshness window -> must be rank 1 & recommended_rate
        _rate("HealthyCloud", 2.50, now, availability={
            "status": "available when checked", "in_stock": True, "checked_at": avail_ts,
            "stock_read_at": avail_ts, "origin": "scout", "max_age_hours": 8.0,
            "availability_expires_at": _ts(now, -6.5),
            "failure_reason": None, "failure_reason_detail": None,
        }),
        # Expired stock check (not failed, not currently usable)
        _rate("ExpiredCloud", 2.30, now, availability={
            "status": "unknown (stale availability)", "in_stock": None, "checked_at": stale_ts,
            "stock_read_at": stale_ts, "last_known_in_stock": True, "last_known_at": stale_ts,
            "availability_stale": True, "max_age_hours": 1.0, "last_known_outside_window": True,
            "failure_reason": None, "failure_reason_detail": None,
        }),
        # Known sold out
        _rate("SoldCloud", 1.50, now, availability={
            "status": "out of stock when checked", "in_stock": False, "checked_at": sold_ts,
            "stock_read_at": sold_ts, "origin": "scout", "max_age_hours": 8.0,
            "availability_expires_at": _ts(now, -7.0),
            "failure_reason": None, "failure_reason_detail": None,
        }),
    ]
    outage = _outage_record(
        "OutageCloud", "On-demand", ["OutageCloud|H100 PCIe|On-demand|80|1"], outage_ts,
        rows_n=8, probed_rows_n=6, failed_rows_n=6, unprobed_rows_n=2, usable_rows_n=0,
    )
    server, _ = _load_custom_feed(tmp_path, monkeypatch, rates, provider_outages=[outage], now=now)

    out = server.estimate_job_cost(gpu_family="H100", job_hours=8, top_n=10, mode="full")
    assert out["ok"] is True
    assert out["actionable"] is True
    assert out["results"][0]["vendor"] == "HealthyCloud"
    assert out["recommended_rate"] == out["results"][0]["rate_id"]

    # Split into rentable_now and unverified
    assert out["rentable_now_count"] == 1
    assert [r["vendor"] for r in out["rentable_now"]] == ["HealthyCloud"]
    assert out["unverified_count"] == 3
    assert [r["vendor"] for r in out["unverified"]] == ["OutageCloud", "NewVendor", "ExpiredCloud"]
    # Sold-out is ranked last and not in rentable_now or unverified
    assert out["results"][-1]["vendor"] == "SoldCloud"

    by_v = {r["vendor"]: r for r in out["results"]}
    # Distinct stock_probe_state values (P113)
    assert by_v["HealthyCloud"]["stock_probe_state"] == "available"
    assert by_v["OutageCloud"]["stock_probe_state"] == "probe_failed"
    assert by_v["NewVendor"]["stock_probe_state"] == "not_checked"
    assert by_v["ExpiredCloud"]["stock_probe_state"] == "stale"
    assert by_v["SoldCloud"]["stock_probe_state"] == "sold_out"

    # Stock age beside price age (P112)
    assert by_v["HealthyCloud"]["price_age_hours"] == pytest.approx(2.0, abs=0.1)
    assert by_v["HealthyCloud"]["stock_age_hours"] == pytest.approx(1.5, abs=0.1)
    assert by_v["NewVendor"]["stock_age_hours"] is None
    assert by_v["NewVendor"]["stock_read_state"] == "never_read"
    assert by_v["OutageCloud"]["stock_age_hours"] == pytest.approx(48.0, abs=0.1)

    # P113 outage_marker on row face with denominators + check date
    m = by_v["OutageCloud"]["outage_marker"]
    assert m == {
        "ref": "OutageCloud|On-demand",
        "status": "full_outage",
        "reason": "check_failed_http:http_401",
        "probed_rows_n": 6,
        "failed_rows_n": 6,
        "unprobed_rows_n": 2,
        "rows_n": 8,
        "usable_rows_n": 0,
        "checked_at": outage_ts,
    }
    assert "outage_marker" not in by_v["HealthyCloud"]
    assert "outage_marker" not in by_v["NewVendor"]

    # Summary discloses cheaper unverified/outaged price reference without promoting it
    assert "HealthyCloud" in out["summary"]
    assert "OutageCloud" in out["summary"]
    assert "active outage OutageCloud|On-demand" in out["summary"]

    # P113 fresh-read definition of 'available' in tool output
    assert "in_stock=true" in out["available_definition"]
    assert "not_checked" in out["available_definition"]

    # Schema validation in both full and brief modes
    from core import contract
    schema = contract.output_schema("estimate_job_cost")
    jsonschema.validate(out, schema)
    brief = server.estimate_job_cost(gpu_family="H100", job_hours=8, top_n=10, mode="brief")
    jsonschema.validate(brief, schema)
    assert brief["actionable"] is True
    assert brief["recommended_rate"] == out["recommended_rate"]
    assert brief["rentable_now_count"] == 1
    assert brief["unverified_count"] == 3
    assert brief["available_definition"] == out["available_definition"]
    assert all("outage_marker" not in r and "provider_outage_ref" not in r for r in brief["results"])


def test_empty_rentable_now_all_outaged_and_not_checked_fails_closed(tmp_path, monkeypatch):
    """When rentable_now is empty, NEVER promote an unverified or outaged row to recommended_rate, and say so in words."""
    now = _clock()
    outage_ts = _ts(now, 24.0)
    rates = [
        _rate("OutageOnly", 2.10, now, availability={
            "status": "unknown (stale)", "in_stock": None, "checked_at": outage_ts,
            "last_known_in_stock": True, "last_known_at": outage_ts,
            "availability_stale": True, "failure_reason": "other", "failure_reason_detail": "http_503",
        }, provider_outage_ref="OutageOnly|On-demand"),
        _rate("NeverChecked", 2.40, now),
    ]
    outage = _outage_record("OutageOnly", "On-demand", ["OutageOnly|H100 PCIe|On-demand|80|1"], outage_ts)
    server, _ = _load_custom_feed(tmp_path, monkeypatch, rates, provider_outages=[outage], now=now)

    out = server.estimate_job_cost(gpu_family="H100", job_hours=8, mode="full")
    assert out["rentable_now"] == []
    assert out["rentable_now_count"] == 0
    assert out["unverified_count"] == 2
    assert out["actionable"] is False
    assert out["recommended_rate"] is None
    assert "No confirmed rentable-now option" in out["summary"]
    assert "Not a purchase quote" in out["actionable_reason"]

    brief = server.estimate_job_cost(gpu_family="H100", job_hours=8, mode="brief")
    assert brief["actionable"] is False
    assert brief["recommended_rate"] is None
    assert brief["rentable_now_count"] == 0
    assert brief["unverified_count"] == 2


def test_only_never_probed_new_vendor_is_price_reference_only(tmp_path, monkeypatch):
    """silicon-teahouse (Brain #2123): a new vendor price with no stock read counts for price reference only,
    not rentable_now or recommended_rate."""
    now = _clock()
    rates = [_rate("BrandNewCloud", 1.99, now)]
    server, _ = _load_custom_feed(tmp_path, monkeypatch, rates, now=now)

    out = server.estimate_job_cost(gpu_family="H100", job_hours=8, mode="full")
    assert out["rentable_now"] == []
    assert out["rentable_now_count"] == 0
    assert out["unverified_count"] == 1
    assert out["actionable"] is False
    assert out["recommended_rate"] is None
    assert out["results"][0]["stock_probe_state"] == "not_checked"
    assert out["results"][0]["stock_age_hours"] is None
    assert "not_checked" in out["actionable_reason"]
    assert "No confirmed rentable-now option" in out["summary"]


def test_degraded_in_stock_row_is_not_rentable_now_even_with_max_age_override(tmp_path, monkeypatch):
    """A degraded price (>48 h old) is never in rentable_now or recommended_rate even if in_stock is True."""
    now = _clock()
    avail_ts = _ts(now, 1.0)
    rates = [_rate("OldPriceCloud", 2.00, now, price_hours_old=72.0, availability={
        "status": "available when checked", "in_stock": True, "checked_at": avail_ts,
        "stock_read_at": avail_ts, "origin": "scout", "max_age_hours": 8.0,
        "availability_expires_at": _ts(now, -7.0),
    })]
    server, _ = _load_custom_feed(tmp_path, monkeypatch, rates, now=now)
    out = server.estimate_job_cost(gpu_family="H100", job_hours=8, max_data_age_hours=200, mode="full")
    assert out["rentable_now"] == []
    assert out["actionable"] is False
    assert out["recommended_rate"] is None


def test_partial_outage_carries_outage_marker_without_provider_outage_ref(tmp_path, monkeypatch):
    """P96 + P113: partial outage carries outage_marker with denominators/date on row face without provider_outage_ref."""
    now = _clock()
    ts = _ts(now, 2.0)
    rates = [_rate("PartialCloud", 2.20, now, availability={
        "status": "unknown", "in_stock": None, "checked_at": ts,
        "failure_reason": "other", "failure_reason_detail": "http_502",
    })]
    po = _outage_record(
        "PartialCloud", "On-demand", ["PartialCloud|H100 PCIe|On-demand|80|1"], ts,
        status="partial_outage", reason="check_failed_http:http_502",
        rows_n=6, probed_rows_n=4, failed_rows_n=2, unprobed_rows_n=2, usable_rows_n=2,
    )
    server, _ = _load_custom_feed(tmp_path, monkeypatch, rates, provider_partial_outages=[po], now=now)
    out = server.estimate_job_cost(gpu_family="H100", job_hours=8, mode="full")
    row = out["results"][0]
    assert "provider_outage_ref" not in row
    assert row["outage_marker"]["status"] == "partial_outage"
    assert row["outage_marker"]["probed_rows_n"] == 4
    assert row["outage_marker"]["failed_rows_n"] == 2
    assert row["outage_marker"]["unprobed_rows_n"] == 2
    assert row["outage_marker"]["checked_at"] == ts


def test_live_feed_h100_does_not_recommend_outaged_row(monkeypatch):
    """Live Dec 24 feed regression: estimate_job_cost(H100, 8) must never put an actively outaged row at rank 1
    or recommended_rate while a healthy confirmed-available row exists."""
    from mcp_server import server
    monkeypatch.setattr(server.gpu_loader, "file", str(FEED))
    monkeypatch.setattr(server.gpu_loader, "_cache", None)

    full = server.estimate_job_cost(gpu_family="H100", job_hours=8, mode="full")
    brief = server.estimate_job_cost(gpu_family="H100", job_hours=8, mode="brief")
    assert full["ok"] is True and brief["ok"] is True
    assert "available_definition" in full and "available_definition" in brief

    if full["rentable_now"]:
        top = full["results"][0]
        assert top["availability_state"] == "available"
        assert top["stock_probe_state"] == "available"
        assert not top.get("provider_outage_ref")
        assert full["actionable"] is True
        assert full["recommended_rate"] == top["rate_id"]
        assert brief["recommended_rate"] == top["rate_id"]
        for r in full["rentable_now"]:
            assert r["availability_state"] == "available"
            assert not r.get("provider_outage_ref")
    else:
        assert full["actionable"] is False
        assert full["recommended_rate"] is None

    for r in full["results"]:
        assert "stock_age_hours" in r and "price_age_hours" in r
        assert r["stock_probe_state"] in ("available", "sold_out", "probe_failed", "stale", "not_checked")
        if r.get("provider_outage_ref"):
            assert r["outage_marker"]["ref"] == r["provider_outage_ref"]
            assert "probed_rows_n" in r["outage_marker"]
            assert "failed_rows_n" in r["outage_marker"]
            assert "unprobed_rows_n" in r["outage_marker"]
            assert "checked_at" in r["outage_marker"]

    from core import contract
    schema = contract.output_schema("estimate_job_cost")
    jsonschema.validate(full, schema)
    jsonschema.validate(brief, schema)


def test_compare_and_find_available_also_publish_available_definition(monkeypatch):
    from mcp_server import server
    monkeypatch.setattr(server.gpu_loader, "file", str(FEED))
    monkeypatch.setattr(server.gpu_loader, "_cache", None)
    cmp_ = server.compare_gpu_prices(gpu="H100", limit=5, mode="full")
    fav = server.find_available_gpus(gpu="H100", mode="full")
    assert "in_stock=true" in cmp_["available_definition"]
    assert "in_stock=true" in fav["available_definition"]
