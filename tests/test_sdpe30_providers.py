"""SDPE-30: Massed Compute re-add from the official public pricing page; other named providers held."""
from __future__ import annotations

import copy
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MASSED = ROOT / "data/gpu_pricing/massed-compute.json"
URL = "https://vm.massedcompute.com/pricing"

# 1x on-demand rows added from the official page (left-outs are asserted separately).
EXPECTED = {
    ("RTX PRO 6000", 96, 2.19): "RTX PRO 6000 Blackwell (96GB) × 1 $2.19 /hr vCPU 16 RAM 144 GB Storage 725",
    ("H200 NVL", 141, 3.95): "H200 NVL (141GB) × 1 $3.95 /hr vCPU 16 RAM 180 GB Storage 750",
    ("RTX PRO 4500", 32, 0.92): "RTX PRO 4500 Blackwell (32GB) × 1 $0.92 /hr vCPU 16 RAM 74 GB Storage 700",
    ("H100 SXM", 80, 3.43): "H100 SXM5 (80GB) × 1 $3.43 /hr vCPU 14 RAM 122 GB Storage 350",
    ("H100", 80, 3.10): "H100 (80GB) × 1 $3.10 /hr vCPU 20 RAM 128 GB Storage 1250",
    ("A100 SXM", 80, 1.42): "A100 SXM4 (80GB) × 1 $1.42 /hr vCPU 14 RAM 100 GB Storage 625",
    ("A100", 80, 1.39): "A100 (80GB) × 1 $1.39 /hr vCPU 16 RAM 96 GB Storage 512",
    ("L40S", 48, 0.97): "L40S (48GB) × 1 $0.97 /hr vCPU 12 RAM 72 GB Storage 625",
    ("L40", 48, 0.88): "L40 (48GB) × 1 $0.88 /hr vCPU 14 RAM 72 GB Storage 625",
    ("RTX 6000 Ada", 48, 0.79): "RTX 6000 ADA (48GB) × 1 $0.79 /hr vCPU 12 RAM 72 GB Storage 350",
    ("RTX A6000", 48, 0.57): "RTX A6000 (48GB) × 1 $0.57 /hr vCPU 6 RAM 48 GB Storage 256",
    ("RTX A5000", 24, 0.44): "RTX A5000 (24GB) × 1 $0.44 /hr vCPU 10 RAM 32 GB Storage 256",
}


def _utc(stamp: str):
    from datetime import datetime, timezone
    dt = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def test_massed_compute_file_is_listed_on_demand_not_a_manual_snapshot():
    """Listed on-demand (not a manual snapshot). Timestamps must come from a real re-check.

    refresh_gpu_prices restamps file checked_at only when every attempted row was
    re-verified, and restamps each row's verified_at / checked_at / evidence.checked_at
    to the fetch time (or the run start if the fetcher has no fetched_at). A successful
    re-read that leaves prices unchanged is still a real check, so these stamps may
    move. Pinning them to a constant made the 2026-11-30 14:47Z fallback fail after
    all 12 Massed rows were logged unchanged.
    """
    doc = json.loads(MASSED.read_text())
    assert doc["vendor"] == "Massed Compute"
    assert doc["source_url"] == URL
    assert "manual_snapshot" not in doc
    assert len(doc["records"]) == 12
    file_checked = _utc(doc["checked_at"])
    row_stamps = set()
    for r in doc["records"]:
        assert r["tier"] == "On-Demand"
        assert r["interruptible"] is False
        assert r["billing_unit"] == "hourly"
        assert r["source_url"] == URL
        assert r["evidence"]["quote"] == r["quote"]
        assert r["evidence"]["source_url"] == URL
        ev_at = _utc(r["evidence"]["checked_at"])
        ver_at = _utc(r["verified_at"])
        row_at = _utc(r["checked_at"])
        # Successful re-read restamps evidence and row times together.
        assert ev_at == ver_at == row_at
        # File-level checked_at is the run start (stamp=_iso(now)) once every row
        # succeeded; row stamps are the fetch time, which is never earlier than
        # the run start, and the gap stays well under two hours.
        assert file_checked <= ev_at
        assert ev_at - file_checked <= timedelta(hours=2)
        row_stamps.add(ev_at)
    # One source URL: one successful re-check stamp for all 12 rows.
    assert len(row_stamps) == 1


# Last committed Massed Compute file before the Dec 24 vendor-health hold (b5ee106d3f^, byte-identical to the
# live file except the added "stale" block). Tests only.
MASSED_PRE_HOLD = ROOT / "tests/fixtures/pre_vendor_health_1224/massed-compute.json"


def _refresh_massed(src: dict):
    """refresh() on a scratch copy with the evidence quotes as the page body (no data/ writes, no network)."""
    doc = copy.deepcopy(src)
    body = "\n".join((r.get("evidence") or {}).get("quote") or r.get("quote") or "" for r in doc["records"])
    assert body.strip(), "scratch copy has no evidence quotes to re-read"
    now = datetime(2026, 11, 30, 21, 0, 0, tzinfo=timezone.utc)
    fetched = now + timedelta(seconds=45)

    class F:
        def __init__(self):
            self.fetched_at = {}

        def get(self, url):
            self.fetched_at[url] = fetched
            return 200, body

    spec = importlib.util.spec_from_file_location(
        "refresh_gpu_prices", ROOT / "scripts" / "refresh_gpu_prices.py"
    )
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.refresh([doc], F(), now), doc, now, fetched


def test_massed_refresh_run_start_precedes_row_fetch_stamps():
    """refresh() on a scratch Massed copy: file checked_at is the run start; rows use fetched_at.

    Dec 24: the live Massed file carries a vendor-health hold ("vendor-health check failed; last-good
    retained, not re-stamped"), and refresh() leaves a vendor-level held doc untouched by design, so the
    stamp check is pinned to the captured pre-hold file. When the live file is held, the hold itself is
    checked: refresh() must leave it untouched and not re-stamp it.
    """
    live = json.loads(MASSED.read_text())
    if live.get("stale"):
        report, held_doc, _, _ = _refresh_massed(live)
        assert report and all(row.get("result") == "held (vendor-level, untouched)" for row in report), report
        assert held_doc == live, "vendor-level held Massed doc was modified by refresh()"
    src = live if not live.get("stale") else json.loads(MASSED_PRE_HOLD.read_text())
    assert not src.get("stale"), "captured pre-hold Massed fixture must not be vendor-held"
    report, doc, now, fetched = _refresh_massed(src)
    results = {row.get("result") for row in report}
    assert report and all("unreadable" not in str(row.get("result") or "") for row in report), report
    assert not any(str(row.get("result") or "").startswith("unreachable") for row in report), report
    file_checked = _utc(doc["checked_at"])
    assert file_checked == now
    evs = set()
    for r in doc["records"]:
        ev_at = _utc(r["evidence"]["checked_at"])
        assert ev_at == fetched
        assert file_checked <= ev_at
        assert ev_at - file_checked <= timedelta(hours=2)
        evs.add(ev_at)
    assert evs == {fetched}


def test_massed_compute_rows_match_official_1x_quotes():
    doc = json.loads(MASSED.read_text())
    found = {(r["gpu"], r["vram_gb"], r["price_usd"]): r["quote"] for r in doc["records"]}
    for key, quote in EXPECTED.items():
        matches = [q for (g, v, p), q in found.items() if g == key[0] and v == key[1] and abs(p - key[2]) < 1e-9]
        assert matches == [quote], (key, matches)


def test_massed_compute_left_out_unpriced_or_unclassed_or_unstated_vram():
    doc = json.loads(MASSED.read_text())
    gpus = {r["gpu"] for r in doc["records"]}
    assert "B200" not in gpus and "B300" not in gpus
    assert "A30" not in gpus
    assert not any(r["gpu"] == "H100 NVL" for r in doc["records"])
    assert not any("DGX A100" in r["quote"] for r in doc["records"])
    note = doc["source_note"]
    assert "B300 SXM6" in note and "Request" in note
    assert "A30" in note and "no A30 class" in note
    assert "H100 NVL" in note and "does not state VRAM" in note
    assert "DGX A100" in note and "duplicate" in note


def test_sdpe30_held_providers_have_no_vendor_file():
    names = {p.stem.lower() for p in (ROOT / "data/gpu_pricing").glob("*.json")}
    # Held this pass: Hyperbolic (starting-from marketplace), Fluence (marketplace from-prices),
    # Latitude.sh (Starting At / prior anomalous hold), Mithril (7-day spot averages),
    # Voltage Park (contact for pricing), Seeweb (EUR, feed is USD-only).
    for stem in ("hyperbolic", "fluence", "latitude", "latitude-sh", "mithril", "voltage-park", "voltagepark", "seeweb"):
        assert stem not in names
