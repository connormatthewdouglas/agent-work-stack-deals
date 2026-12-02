"""Vendor isolation: one vendor's health failure must not freeze the rest of the feed.

These tests use tmp trees. They do not edit the live worktree data files.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

from core.gpu import build_rates  # noqa: E402
from scripts.job_test_classes import classify  # noqa: E402
from scripts.vendor_isolation import (  # noqa: E402
    apply_failures,
    check_feed_integrity,
    find_vendor_file,
    quarantine_vendor,
)

BAD_PRICE = 0.999123
MODAL_TEST = "tests/test_import_wider.py::test_modal_h100_per_second_never_ranked_in_any_pricing_mode"
P41_TEST = "tests/test_p41_failed_probes.py::test_live_feed_lapsed_no_is_sold_out_and_no_source_is_null"
OTHER_VENDOR = "RunPod"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _seed_tree(dest: Path) -> dict:
    """Copy Modal + RunPod pricing and a slim availability file into dest."""
    (dest / "data/gpu_pricing").mkdir(parents=True, exist_ok=True)
    (dest / "data/gpu_availability").mkdir(parents=True, exist_ok=True)
    (dest / "api/v1").mkdir(parents=True, exist_ok=True)
    copied = {}
    for name in ("modal.json", "runpod.json"):
        src = ROOT / "data/gpu_pricing" / name
        shutil.copy2(src, dest / "data/gpu_pricing" / name)
        doc = _load(src)
        doc.pop("stale", None)  # hermetic: do not inherit a mid-job quarantine flag from the worktree
        (dest / "data/gpu_pricing" / name).write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        copied[name] = doc
    # slim availability: one row per vendor
    avail_src = _load(ROOT / "data/gpu_availability/latest.json")
    rows = []
    for vendor in ("Modal", OTHER_VENDOR):
        hit = next((r for r in avail_src.get("rows") or [] if r.get("vendor") == vendor), None)
        if hit:
            rows.append(hit)
        else:
            rows.append({"vendor": vendor, "gpu": "H100 SXM", "in_stock": True,
                         "availability_checked_at": "2026-12-01T20:00:00Z"})
    avail = {"schema": avail_src.get("schema"), "source": "test-seed", "generation_id": "test",
             "collected_at": avail_src.get("collected_at") or "2026-12-01T20:00:00Z",
             "imported_rows": len(rows), "owner_hold_carried": [], "rows": rows}
    (dest / "data/gpu_availability/latest.json").write_text(json.dumps(avail, indent=2) + "\n", encoding="utf-8")
    copied["availability"] = avail
    return copied


def _plant_bad_modal(tree: Path, amount: float = BAD_PRICE) -> None:
    path = tree / "data/gpu_pricing/modal.json"
    doc = _load(path)
    rec = next(r for r in doc["records"] if r.get("gpu") == "H100 SXM")
    rec["price_usd"] = amount
    rec["hourly_usd"] = amount * 3600 if rec.get("billing_unit") == "per-second" else amount
    rec["checked_at"] = "2026-12-02T03:00:00+00:00"
    rec["verified_at"] = "2026-12-02T03:00:00+00:00"
    doc["checked_at"] = "2026-12-02T03:00:00+00:00"
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _docs(tree: Path) -> list[dict]:
    docs = []
    for p in sorted((tree / "data/gpu_pricing").glob("*.json")):
        docs.append(_load(p))
    return docs


def _deals_for(docs: list[dict]) -> list[dict]:
    deals = json.loads((ROOT / "deals.json").read_text(encoding="utf-8"))["deals"]
    ids = {d.get("deal_id") for d in docs}
    out = [d for d in deals if d.get("id") in ids]
    # build_rates needs the deal present or deal_id null
    return out


def _clock(doc: dict) -> datetime:
    raw = str(doc.get("checked_at") or "2026-12-01T20:22:32+00:00").replace("Z", "+00:00")
    c = datetime.fromisoformat(raw)
    return c if c.tzinfo else c.replace(tzinfo=timezone.utc)


def _amounts(data: dict, vendor: str) -> list[float]:
    found = []
    for section in ("rates", "held_stale"):
        for row in data.get(section) or []:
            if row.get("vendor") == vendor or row.get("advertiser") == vendor:
                if row.get("price_usd") is not None:
                    found.append(float(row["price_usd"]))
                if row.get("price_per_second_usd") is not None:
                    found.append(float(row["price_per_second_usd"]))
                for rec in row.get("records") or []:
                    if rec.get("hourly_usd") is not None:
                        found.append(float(rec["hourly_usd"]))
                    if rec.get("price_usd") is not None:
                        found.append(float(rec["price_usd"]))
    return found


def test_failing_modal_assertion_quarantines_modal_and_publishes_others(tmp_path: Path):
    pre, work = tmp_path / "pre", tmp_path / "work"
    seed = _seed_tree(pre)
    shutil.copytree(pre, work)
    last_good_modal = seed["modal.json"]
    last_good_amount = next(r["price_usd"] for r in last_good_modal["records"] if r.get("gpu") == "H100 SXM")
    last_good_checked = last_good_modal["checked_at"]
    _plant_bad_modal(work)
    assert _load(work / "data/gpu_pricing/modal.json")["records"]
    # Mutation check: without isolation, the bad scrape would enter the built feed.
    dirty = build_rates(_deals_for(_docs(work)), _docs(work), now=_clock(last_good_modal))
    dirty_amounts = _amounts(dirty, "Modal")
    assert any(abs(a - BAD_PRICE) < 1e-9 or abs(a - BAD_PRICE * 3600) < 1e-6 for a in dirty_amounts), dirty_amounts

    classified = [{"nodeid": MODAL_TEST, **classify(MODAL_TEST)}]
    assert classified[0]["vendors"] == ["Modal"]
    applied = apply_failures(work, classified, pre)
    assert applied["quarantined"] and applied["quarantined"][0]["action"] == "last_good_held"
    assert not applied["unattributed_failures"]

    restored = _load(work / "data/gpu_pricing/modal.json")
    assert restored["checked_at"] == last_good_checked
    rec = next(r for r in restored["records"] if r.get("gpu") == "H100 SXM")
    assert rec["price_usd"] == last_good_amount
    assert rec["verified_at"] == next(
        r["verified_at"] for r in last_good_modal["records"] if r.get("gpu") == "H100 SXM"
    )
    assert rec["checked_at"] != "2026-12-02T03:00:00+00:00"
    assert restored["stale"]["auto"] is False
    assert "vendor-health check failed" in restored["stale"]["reason"]
    assert MODAL_TEST in restored["stale"]["reason"]

    clean = build_rates(_deals_for(_docs(work)), _docs(work), now=_clock(last_good_modal))
    assert not any(abs(a - BAD_PRICE) < 1e-9 or abs(a - BAD_PRICE * 3600) < 1e-6 for a in _amounts(clean, "Modal"))
    held = [h for h in clean["held_stale"] if h.get("vendor") == "Modal"]
    assert held and "vendor-health check failed" in held[0]["reason"]
    # Last-good amount is retained on the held records (hourly form of the per-second price).
    held_hourly = [r.get("hourly_usd") for r in held[0]["records"] if r.get("gpu") == "H100 SXM"]
    expected_hourly = next(r["hourly_usd"] for r in last_good_modal["records"] if r.get("gpu") == "H100 SXM")
    assert held_hourly == [expected_hourly]
    # The other vendor is still published (ranked), not held for vendor-health.
    other_rates = [r for r in clean["rates"] if r.get("advertiser") == OTHER_VENDOR]
    other_held_vh = [h for h in clean["held_stale"] if h.get("vendor") == OTHER_VENDOR and "vendor-health" in (h.get("reason") or "")]
    assert other_rates and not other_held_vh
    # RunPod file bytes besides path are the last-good (untouched) copy.
    assert _load(work / "data/gpu_pricing/runpod.json")["checked_at"] == seed["runpod.json"]["checked_at"]


def test_bad_scrape_never_reaches_built_feed(tmp_path: Path):
    """Same safety property, focused on the live-feed output of build_rates."""
    test_failing_modal_assertion_quarantines_modal_and_publishes_others(tmp_path)


def test_schema_invalid_feed_is_hard_gate(tmp_path: Path):
    pre, work = tmp_path / "pre", tmp_path / "work"
    for tree in (pre, work):
        (tree / "api/v1").mkdir(parents=True)
        (tree / "api/v1/gpu-prices.json").write_text(
            json.dumps({"schema": "lantern-works-gpu-prices/1", "feed_updated_at": "2026-12-01T00:00:00Z",
                        "rates": [{"gpu": "H100"}] * 40, "held_stale": []}) + "\n",
            encoding="utf-8",
        )
    (work / "api/v1/gpu-prices.json").write_text("{this is not json", encoding="utf-8")
    problems = check_feed_integrity(work, pre, min_ratio=0.5, min_rates=25)
    assert problems and any("invalid JSON" in p or "unreadable" in p for p in problems)


def test_row_count_collapse_is_hard_gate(tmp_path: Path):
    pre, work = tmp_path / "pre", tmp_path / "work"
    def write(tree: Path, n: int):
        (tree / "api/v1").mkdir(parents=True, exist_ok=True)
        (tree / "api/v1/gpu-prices.json").write_text(
            json.dumps({"schema": "lantern-works-gpu-prices/1", "feed_updated_at": "2026-12-01T00:00:00Z",
                        "rates": [{"gpu": "H100", "n": i} for i in range(n)], "held_stale": []}) + "\n",
            encoding="utf-8",
        )
    write(pre, 80)
    write(work, 20)  # 20 < max(25, 40)
    problems = check_feed_integrity(work, pre, min_ratio=0.5, min_rates=25)
    assert problems and any("row-count collapse" in p for p in problems)
    # A modest drop that stays above the floor is not a collapse.
    write(work, 50)
    assert check_feed_integrity(work, pre, min_ratio=0.5, min_rates=25) == []


def test_unattributed_p41_failure_alerts_only_and_does_not_quarantine(tmp_path: Path):
    pre, work = tmp_path / "pre", tmp_path / "work"
    seed = _seed_tree(pre)
    shutil.copytree(pre, work)
    _plant_bad_modal(work)  # even if Modal data is dirty, p41 is unattributed so we must not quarantine anyone
    meta = classify(P41_TEST)
    assert meta["gate"] == "vendor_health" and meta["vendors"] == []
    applied = apply_failures(work, [{"nodeid": P41_TEST, **meta}], pre)
    assert applied["quarantined"] == []
    assert applied["unattributed_failures"] and applied["unattributed_failures"][0]["outcome"] == "alert_only"
    # Modal scrape is left as-is (caller does not roll back the whole tree); p41 does not hold Modal.
    assert "stale" not in _load(work / "data/gpu_pricing/modal.json")
    # And we did not wipe other vendors.
    assert _load(work / "data/gpu_pricing/runpod.json")["checked_at"] == seed["runpod.json"]["checked_at"]


def test_new_vendor_without_last_good_is_not_published(tmp_path: Path):
    pre, work = tmp_path / "pre", tmp_path / "work"
    _seed_tree(pre)
    shutil.copytree(pre, work)
    newbie = {
        "vendor": "BrandNewCloud",
        "deal_id": "deal-brandnew-001",
        "source_url": "https://example.invalid/pricing",
        "checked_at": "2026-12-02T03:00:00+00:00",
        "extras": {
            "egress": {"status": "unknown", "text": "n", "source_url": "https://example.invalid/pricing"},
            "storage": {"status": "unknown", "text": "n", "source_url": "https://example.invalid/pricing"},
            "interruption": {"status": "unknown", "text": "n", "source_url": "https://example.invalid/pricing"},
        },
        "records": [{"vendor": "BrandNewCloud", "gpu": "H100 SXM", "vram_gb": 80, "price_usd": BAD_PRICE,
                     "billing_unit": "hour", "hourly_usd": BAD_PRICE, "interruptible": False, "tier": "On-demand",
                     "form_factor": "SXM", "quote": "bad scrape", "source_url": "https://example.invalid/pricing",
                     "checked_at": "2026-12-02T03:00:00+00:00", "evidence": {}, "verified_at": "2026-12-02T03:00:00+00:00"}],
    }
    (work / "data/gpu_pricing/brandnew.json").write_text(json.dumps(newbie, indent=2) + "\n", encoding="utf-8")
    out = quarantine_vendor(work, "BrandNewCloud", "tests/test_x.py::test_brandnew", pre)
    assert out["action"] == "dropped_new_vendor"
    assert find_vendor_file(work, "BrandNewCloud") is None
    assert not (work / "data/gpu_pricing/brandnew.json").exists()


def test_vendor_health_cli_injects_modal_failure_and_writes_alert(tmp_path: Path):
    pre, work = tmp_path / "pre", tmp_path / "work"
    seed = _seed_tree(pre)
    shutil.copytree(pre, work)
    _plant_bad_modal(work)
    reports = tmp_path / "reports"
    import scripts.vendor_health as vh
    rc = vh.main(["--pre", str(pre), "--root", str(work), "--job", "gpu-refresh",
                  "--report-dir", str(reports), "--skip-pytest", "--inject-failures", MODAL_TEST])
    assert rc == 0
    latest = _load(reports / "vendor-health-gpu-refresh-latest.json")
    assert latest["quarantined"][0]["vendor"] == "Modal"
    assert (reports / "ALERT-vendor-health-gpu-refresh.txt").is_file()
    alert = (reports / "ALERT-vendor-health-gpu-refresh.txt").read_text(encoding="utf-8")
    assert "Modal" in alert and "did not block publishing other vendors" in alert
    restored = _load(work / "data/gpu_pricing/modal.json")
    assert restored["checked_at"] == seed["modal.json"]["checked_at"]
    assert "vendor-health check failed" in restored["stale"]["reason"]
