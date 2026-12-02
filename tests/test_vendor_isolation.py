"""Vendor isolation: one vendor's health failure must not freeze the rest of the feed.

These tests use committed fixtures under tests/fixtures/vendor_isolation/.
They do not read live data/gpu_pricing or hard-code a clock that could appear in live data.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "vendor_isolation"

from core.gpu import build_rates  # noqa: E402
from core import gpu_history  # noqa: E402
from scripts.job_test_classes import classify  # noqa: E402
from scripts.vendor_isolation import (  # noqa: E402
    STABLE_REASON,
    apply_failures,
    check_feed_integrity,
    find_vendor_file,
    quarantine_vendor,
    resync_derived_stores,
)

# Distinct from any real collection stamp (tests must not depend on live clocks).
PLANT_STAMP = "1999-01-01T00:00:00+00:00"
BAD_MODAL = 0.999123
BAD_MASSED = 2.43
MODAL_TEST = "tests/test_import_wider.py::test_modal_h100_per_second_never_ranked_in_any_pricing_mode"
MASSED_TEST = "tests/test_sdpe30_providers.py::test_massed_compute_rows_match_official_1x_quotes"
P41_TEST = "tests/test_p41_failed_probes.py::test_live_feed_lapsed_no_is_sold_out_and_no_source_is_null"
OTHER_VENDOR = "RunPod"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _seed_tree(dest: Path, names=("modal.json", "runpod.json")) -> dict:
    """Copy fixture vendor files (not the live tree) plus a slim availability fixture."""
    (dest / "data/gpu_pricing").mkdir(parents=True, exist_ok=True)
    (dest / "data/gpu_availability").mkdir(parents=True, exist_ok=True)
    (dest / "data/gpu_pricing/snapshots").mkdir(parents=True, exist_ok=True)
    (dest / "api/v1/gpu-prices").mkdir(parents=True, exist_ok=True)
    copied = {}
    for name in names:
        src = FIXTURES / name
        doc = _load(src)
        doc.pop("stale", None)
        (dest / "data/gpu_pricing" / name).write_text(
            json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        copied[name] = doc
    avail = _load(FIXTURES / "latest.json")
    (dest / "data/gpu_availability/latest.json").write_text(
        json.dumps(avail, indent=2) + "\n", encoding="utf-8"
    )
    copied["availability"] = avail
    return copied


def _replace_price_in_text(text: str, old: float, new: float) -> str:
    if text is None:
        return text
    # Keep quote/evidence consistent with the new amount so check_gpu_changes can pass.
    variants = [
        (f"${old:.2f}", f"${new:.2f}"),
        (f"${old:.4f}", f"${new:.4f}"),
        (f"${old:.6f}", f"${new:.6f}"),
        (str(old), str(new)),
    ]
    out = text
    for a, b in variants:
        out = out.replace(a, b)
    return out


def _plant_consistent(tree: Path, filename: str, gpu: str, amount: float, stamp: str = PLANT_STAMP) -> float:
    """Write a new price whose quote and evidence.quote contain that price; return the previous amount."""
    path = tree / "data/gpu_pricing" / filename
    doc = _load(path)
    rec = next(r for r in doc["records"] if r.get("gpu") == gpu)
    old = rec["price_usd"]
    rec["price_usd"] = amount
    if rec.get("billing_unit") == "per-second":
        rec["hourly_usd"] = amount * 3600
    else:
        rec["hourly_usd"] = amount
    rec["quote"] = _replace_price_in_text(rec.get("quote") or "", old, amount)
    ev = dict(rec.get("evidence") or {})
    ev["quote"] = _replace_price_in_text(ev.get("quote") or rec["quote"], old, amount)
    ev["checked_at"] = stamp
    rec["evidence"] = ev
    rec["checked_at"] = stamp
    rec["verified_at"] = stamp
    doc["checked_at"] = stamp
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return old


def _docs(tree: Path) -> list[dict]:
    return [_load(p) for p in sorted((tree / "data/gpu_pricing").glob("*.json"))]


def _deals_for(docs: list[dict]) -> list[dict]:
    deals = json.loads((ROOT / "deals.json").read_text(encoding="utf-8"))["deals"]
    ids = {d.get("deal_id") for d in docs}
    return [d for d in deals if d.get("id") in ids]


def _clock(doc: dict) -> datetime:
    raw = str(doc.get("checked_at") or "2020-01-01T00:00:00+00:00").replace("Z", "+00:00")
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
    _plant_consistent(work, "modal.json", "H100 SXM", BAD_MODAL)
    dirty = build_rates(_deals_for(_docs(work)), _docs(work), now=_clock(last_good_modal))
    dirty_amounts = _amounts(dirty, "Modal")
    assert any(abs(a - BAD_MODAL) < 1e-9 or abs(a - BAD_MODAL * 3600) < 1e-6 for a in dirty_amounts), dirty_amounts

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
    assert rec["checked_at"] != PLANT_STAMP
    assert restored["stale"]["auto"] is False
    assert restored["stale"]["reason"] == STABLE_REASON
    assert MODAL_TEST not in restored["stale"]["reason"]

    clean = build_rates(_deals_for(_docs(work)), _docs(work), now=_clock(last_good_modal))
    assert not any(abs(a - BAD_MODAL) < 1e-9 or abs(a - BAD_MODAL * 3600) < 1e-6 for a in _amounts(clean, "Modal"))
    held = [h for h in clean["held_stale"] if h.get("vendor") == "Modal"]
    assert held and held[0]["reason"] == STABLE_REASON
    held_hourly = [r.get("hourly_usd") for r in held[0]["records"] if r.get("gpu") == "H100 SXM"]
    expected_hourly = next(r["hourly_usd"] for r in last_good_modal["records"] if r.get("gpu") == "H100 SXM")
    assert held_hourly == [expected_hourly]
    other_rates = [r for r in clean["rates"] if r.get("advertiser") == OTHER_VENDOR]
    other_held_vh = [h for h in clean["held_stale"] if h.get("vendor") == OTHER_VENDOR and "vendor-health" in (h.get("reason") or "")]
    assert other_rates and not other_held_vh
    assert _load(work / "data/gpu_pricing/runpod.json")["checked_at"] == seed["runpod.json"]["checked_at"]


def test_bad_scrape_never_reaches_built_feed(tmp_path: Path):
    """Same safety property, focused on the live-feed output of build_rates."""
    test_failing_modal_assertion_quarantines_modal_and_publishes_others(tmp_path)


def test_quarantined_price_absent_from_snapshot_and_history(tmp_path: Path):
    """B1: a consistent-quote Massed plant must not remain in today's snapshot or history.json."""
    pre, work = tmp_path / "pre", tmp_path / "work"
    seed = _seed_tree(pre, names=("massed-compute.json", "runpod.json"))
    shutil.copytree(pre, work)
    last_good = next(r for r in seed["massed-compute.json"]["records"] if r.get("gpu") == "H100 SXM")
    yesterday = "1998-12-31"
    today = "1999-01-01"
    # Yesterday's snapshot is last-good (as a refresh would have written before the bad scrape).
    gpu_history.write_snapshot(_docs(pre), yesterday, directory=work / "data/gpu_pricing/snapshots")
    _plant_consistent(work, "massed-compute.json", "H100 SXM", BAD_MASSED, stamp=PLANT_STAMP)
    # What refresh/sync_today_snapshot would write from the bad scrape:
    gpu_history.write_snapshot(_docs(work), today, directory=work / "data/gpu_pricing/snapshots")
    leak = json.loads((work / "data/gpu_pricing/snapshots" / f"{today}.json").read_text())
    leaked = [r for r in leak["rows"] if r.get("vendor") == "Massed Compute" and r.get("gpu") == "H100 SXM"
              and abs(float(r["price_usd"]) - BAD_MASSED) < 1e-9]
    assert leaked, "setup: planted Massed price should be in today's snapshot before quarantine"
    assert any(r.get("verified_at") == PLANT_STAMP for r in leaked)

    applied = apply_failures(work, [{"nodeid": MASSED_TEST, **classify(MASSED_TEST)}], pre)
    assert applied["quarantined"] and applied["quarantined"][0]["vendor"] == "Massed Compute"
    assert applied.get("derived") and applied["derived"]["day"]

    # Force resync onto the planted date so the test does not depend on the wall clock.
    resync_derived_stores(work, day=today)
    snap = json.loads((work / "data/gpu_pricing/snapshots" / f"{today}.json").read_text())
    hist = json.loads((work / "api/v1/gpu-prices/history.json").read_text())
    snap_rows = [r for r in snap["rows"] if r.get("vendor") == "Massed Compute" and r.get("gpu") == "H100 SXM"]
    assert snap_rows, "last-good Massed row should remain in the snapshot"
    assert all(abs(float(r["price_usd"]) - BAD_MASSED) >= 1e-9 for r in snap_rows)
    assert all(abs(float(r["price_usd"]) - last_good["price_usd"]) < 1e-9 for r in snap_rows)
    assert all(r.get("verified_at") != PLANT_STAMP for r in snap_rows)
    assert all(r.get("status") == "held" for r in snap_rows)
    # history.json: no point or change carries the planted amount or plant stamp
    blob = json.dumps(hist)
    assert "2.43" not in blob and PLANT_STAMP not in blob
    for series in hist.get("series") or []:
        if series.get("vendor") == "Massed Compute" and series.get("gpu") == "H100 SXM":
            for pt in series.get("points") or []:
                assert abs(float(pt["price_usd"]) - BAD_MASSED) >= 1e-9
                assert pt.get("verified_at") != PLANT_STAMP
    for ch in hist.get("changes") or []:
        if ch.get("vendor") == "Massed Compute" and ch.get("gpu") == "H100 SXM":
            for k in ("to_hourly_usd", "from_hourly_usd"):
                if ch.get(k) is not None:
                    assert abs(float(ch[k]) - BAD_MASSED) >= 1e-9


def test_stable_reason_does_not_churn_on_a_second_failure(tmp_path: Path):
    pre, work = tmp_path / "pre", tmp_path / "work"
    _seed_tree(pre)
    shutil.copytree(pre, work)
    _plant_consistent(work, "modal.json", "H100 SXM", BAD_MODAL)
    apply_failures(work, [{"nodeid": MODAL_TEST, **classify(MODAL_TEST)}], pre)
    first = (work / "data/gpu_pricing/modal.json").read_bytes()
    reason = _load(work / "data/gpu_pricing/modal.json")["stale"]["reason"]
    assert reason == STABLE_REASON
    # A later, different failing test against the same last-good PRE must not rewrite the file.
    other = "tests/test_gpu.py::test_new_families_and_modal_per_second"
    apply_failures(work, [{"nodeid": other, **classify(other)}], pre)
    second = (work / "data/gpu_pricing/modal.json").read_bytes()
    assert first == second
    assert _load(work / "data/gpu_pricing/modal.json")["stale"]["reason"] == STABLE_REASON


def test_schema_invalid_feed_is_hard_gate(tmp_path: Path):
    pre, work = tmp_path / "pre", tmp_path / "work"
    for tree in (pre, work):
        (tree / "api/v1").mkdir(parents=True)
        (tree / "api/v1/gpu-prices.json").write_text(
            json.dumps({"schema": "lantern-works-gpu-prices/1", "feed_updated_at": "2020-01-01T00:00:00Z",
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
            json.dumps({"schema": "lantern-works-gpu-prices/1", "feed_updated_at": "2020-01-01T00:00:00Z",
                        "rates": [{"gpu": "H100", "n": i} for i in range(n)], "held_stale": []}) + "\n",
            encoding="utf-8",
        )
    write(pre, 80)
    write(work, 20)
    problems = check_feed_integrity(work, pre, min_ratio=0.5, min_rates=25)
    assert problems and any("row-count collapse" in p for p in problems)
    write(work, 50)
    assert check_feed_integrity(work, pre, min_ratio=0.5, min_rates=25) == []


def test_unattributed_p41_failure_alerts_only_and_does_not_quarantine(tmp_path: Path):
    pre, work = tmp_path / "pre", tmp_path / "work"
    seed = _seed_tree(pre)
    shutil.copytree(pre, work)
    _plant_consistent(work, "modal.json", "H100 SXM", BAD_MODAL)
    meta = classify(P41_TEST)
    assert meta["gate"] == "vendor_health" and meta["vendors"] == []
    applied = apply_failures(work, [{"nodeid": P41_TEST, **meta}], pre)
    assert applied["quarantined"] == []
    assert applied["unattributed_failures"] and applied["unattributed_failures"][0]["outcome"] == "alert_only"
    assert "stale" not in _load(work / "data/gpu_pricing/modal.json")
    assert _load(work / "data/gpu_pricing/runpod.json")["checked_at"] == seed["runpod.json"]["checked_at"]


def test_new_vendor_without_last_good_is_not_published(tmp_path: Path):
    pre, work = tmp_path / "pre", tmp_path / "work"
    _seed_tree(pre)
    shutil.copytree(pre, work)
    newbie = {
        "vendor": "BrandNewCloud",
        "deal_id": "deal-brandnew-001",
        "source_url": "https://example.invalid/pricing",
        "checked_at": PLANT_STAMP,
        "extras": {
            "egress": {"status": "unknown", "text": "n", "source_url": "https://example.invalid/pricing"},
            "storage": {"status": "unknown", "text": "n", "source_url": "https://example.invalid/pricing"},
            "interruption": {"status": "unknown", "text": "n", "source_url": "https://example.invalid/pricing"},
        },
        "records": [{"vendor": "BrandNewCloud", "gpu": "H100 SXM", "vram_gb": 80, "price_usd": BAD_MODAL,
                     "billing_unit": "hour", "hourly_usd": BAD_MODAL, "interruptible": False, "tier": "On-demand",
                     "form_factor": "SXM", "quote": "bad scrape", "source_url": "https://example.invalid/pricing",
                     "checked_at": PLANT_STAMP, "evidence": {}, "verified_at": PLANT_STAMP}],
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
    _plant_consistent(work, "modal.json", "H100 SXM", BAD_MODAL)
    reports = tmp_path / "reports"
    import scripts.vendor_health as vh
    rc = vh.main(["--pre", str(pre), "--root", str(work), "--job", "gpu-refresh",
                  "--report-dir", str(reports), "--skip-pytest", "--inject-failures", MODAL_TEST])
    assert rc == 0
    latest = _load(reports / "vendor-health-gpu-refresh-latest.json")
    assert latest["quarantined"][0]["vendor"] == "Modal"
    alert = (reports / "ALERT-vendor-health-gpu-refresh.txt").read_text(encoding="utf-8")
    assert "Modal" in alert and MODAL_TEST in alert
    assert "delete the vendor-level stale object" in alert
    restored = _load(work / "data/gpu_pricing/modal.json")
    assert restored["checked_at"] == seed["modal.json"]["checked_at"]
    assert restored["stale"]["reason"] == STABLE_REASON
    assert MODAL_TEST not in restored["stale"]["reason"]
