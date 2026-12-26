"""SDPE-74: Hyperstack outage recovery-state regression.

On Dec 25 the Hyperstack On-demand full outage (check_failed_http:http_401, 6 affected rows) was published through
feed_updated_at 2026-12-25T21:10:06Z. The next Scout import (generation 20261225T212350Z) carried Hyperstack rows
labelled stale/backoff because the 4h cycle skipped Hyperstack under T73 backoff, and the published rows fell back to
last-known stock. provider_outages[] lost the record and data/provider_outage_history.json closed episode 2 as
"expired" at 2026-12-25T21:25:30Z. Later multi-refresh probes really ran and failed with HTTP 401 (receipts
check_attempt_outcome failed at 21:30:53Z and 22:11:06Z), but the rows stayed stale/backoff, so the outage never
came back while 6 published rows recorded stock_check_outcome failed.
"""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

from core import outage_history as OH
from core.provider_outage import detect_outages
from core.stock_read_state import stock_read_outcome_fields

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("import_scout_availability", ROOT / "scripts" / "import_scout_availability.py")
IMP = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(IMP)

GPUS = [("A100 NVLink", False), ("A100 PCIe", True), ("A100 SXM", True),
        ("H100 NVLink", False), ("H100 PCIe", True), ("H100 SXM", False)]
KEYS = sorted(f"Hyperstack|{g}|On-demand|80|1" for g, _ in GPUS)


def _prev_failed_row(gpu, last):
    return {"vendor": "Hyperstack", "gpu": gpu, "vram_gb": 80, "tier": "On-demand", "region": None, "in_stock": None,
            "availability_status": "unknown", "availability_reason": "check_failed_http",
            "availability_reason_detail": "http_401", "last_known_in_stock": last,
            "last_known_at": "2026-12-15T03:50:39Z"}


def _backoff_row(gpu, last, receipt=None):
    row = {"vendor": "Hyperstack", "gpu": gpu, "vram_gb": 80, "tier": "On-demand", "region": None, "in_stock": None,
           "availability_status": "unknown", "availability_reason": "stale", "availability_reason_detail": "backoff",
           "last_known_in_stock": last, "last_known_at": "2026-12-15T03:50:39Z"}
    if receipt:
        row.update(check_attempted_at=receipt, check_attempt_outcome="failed",
                   check_request_id="hyperstack-" + receipt.replace("-", "").replace(":", "") + "-4ef0bd11")
    return row


SKIP_SNAPSHOT = {"errors": {}, "meta": {"nonfatal_errors": {"Hyperstack": "RuntimeError: backoff: skipped (0 more runs after this)"}}}
PROBE_FAILED_SNAPSHOT = {"errors": {}, "meta": {
    "nonfatal_errors": {"Hyperstack": "RuntimeError: backoff: skipped (0 more runs after this)"},
    "multi_refresh_errors": {"Hyperstack": "_KeyedHTTPError: Hyperstack HTTP 401"}}}


def _feed_row(av, gpu):
    """A published rate carrying the imported availability row, with the P87 stock-read fields the builder writes."""
    src = dict(av, origin="scout", checked_at=av.get("availability_checked_at"))
    row = {"advertiser": "Hyperstack", "gpu": gpu, "vram_gb": 80, "tier": "On-demand", "gpu_count": 1,
           "availability": {"status": "unknown", "in_stock": None, "checked_at": av.get("last_known_at")},
           "availability_reason": av.get("availability_reason"),
           "availability_reason_detail": av.get("availability_reason_detail"),
           "last_attempt_at": av.get("last_known_at"), "last_usable_read_at": av.get("last_known_at"),
           "last_known_stock": "in_stock" if av.get("last_known_in_stock") else "out_of_stock",
           "last_known_stock_stale": True}
    row.update(stock_read_outcome_fields(src, "2026-12-25T22:20:06Z"))
    if av.get("check_attempt_outcome") == "failed":
        row["stock_check_outcome"], row["stock_check_outcome_reason"] = "failed", "check_attempt_outcome_failed"
    return row


def test_backoff_skip_after_failed_check_keeps_the_failed_check_label():
    for gpu, last in GPUS:
        row = _backoff_row(gpu, last)
        IMP.keep_failed_check_through_backoff(row, _prev_failed_row(gpu, last), SKIP_SNAPSHOT)
        assert (row["availability_reason"], row["availability_reason_detail"]) == ("check_failed_http", "http_401")
        assert row["last_known_at"] == "2026-12-15T03:50:39Z"  # nothing restamped


def test_backoff_label_with_failed_receipt_takes_the_recorded_401_from_the_snapshot():
    # Current main state: previous import already stale/backoff, receipt says the newest attempt failed.
    for gpu, last in GPUS:
        prev = _backoff_row(gpu, last)
        row = _backoff_row(gpu, last, receipt="2026-12-25T22:11:06Z")
        IMP.keep_failed_check_through_backoff(row, prev, PROBE_FAILED_SNAPSHOT)
        assert (row["availability_reason"], row["availability_reason_detail"]) == ("check_failed_http", "http_401")
        assert row["check_attempted_at"] == "2026-12-25T22:11:06Z"


def test_backoff_without_any_failed_check_evidence_stays_backoff():
    row = _backoff_row("H100 SXM", False)
    IMP.keep_failed_check_through_backoff(row, _backoff_row("H100 SXM", False), SKIP_SNAPSHOT)
    assert (row["availability_reason"], row["availability_reason_detail"]) == ("stale", "backoff")
    ok = dict(_backoff_row("H100 SXM", True), in_stock=True, availability_reason="in_stock", availability_reason_detail=None)
    IMP.keep_failed_check_through_backoff(ok, _prev_failed_row("H100 SXM", True), PROBE_FAILED_SNAPSHOT)
    assert ok["availability_reason"] == "in_stock"


def test_hyperstack_outage_stays_detected_through_backoff_and_later_failed_probes():
    restored = []
    for gpu, last in GPUS:
        row = _backoff_row(gpu, last, receipt="2026-12-25T22:11:06Z")
        IMP.keep_failed_check_through_backoff(row, _backoff_row(gpu, last), PROBE_FAILED_SNAPSHOT)
        restored.append(_feed_row(row, gpu))
    assert all(r["stock_read_outcome"] == "attempt_failed" for r in restored)
    assert all(r["stock_check_outcome"] == "failed" for r in restored)
    outages = detect_outages(restored, history=[])
    assert [o["id"] for o in outages] == ["Hyperstack|On-demand"]
    assert sorted(outages[0]["affected_keys"]) == KEYS

    # Without the fix the same rows read last-known stock and no outage is detected (the bug).
    unfixed = [_feed_row(_backoff_row(g, last, receipt="2026-12-25T22:11:06Z"), g) for g, last in GPUS]
    assert detect_outages(unfixed, history=[]) == []


def test_history_keeps_hyperstack_episode_open_while_rows_record_failed_checks():
    before = []
    for gpu, last in GPUS:
        before.append(_feed_row(_prev_failed_row(gpu, last), gpu))
    active = detect_outages(before, history=[])
    assert [o["id"] for o in active] == ["Hyperstack|On-demand"]
    prev_feed = {"feed_updated_at": "2026-12-25T21:10:06Z", "rates": before, "provider_outages": active,
                 "provider_partial_outages": []}
    store = OH.empty_store()
    OH.advance(store, None, prev_feed)
    assert [e["status"] for e in store["episodes"]] == ["active"]

    restored = []
    for gpu, last in GPUS:
        row = _backoff_row(gpu, last)
        IMP.keep_failed_check_through_backoff(row, _prev_failed_row(gpu, last), SKIP_SNAPSHOT)
        restored.append(_feed_row(row, gpu))
    new_active = detect_outages(restored, history=[])
    new_feed = {"feed_updated_at": "2026-12-25T21:25:30Z", "rates": restored, "provider_outages": new_active,
                "provider_partial_outages": []}
    OH.advance(store, prev_feed, new_feed)
    ep = store["episodes"][0]
    assert ep["status"] == "active" and ep.get("cleared_reason") is None
    assert ep["last_seen_at"] == "2026-12-25T21:25:30Z"

    # Recovery: a later usable read on the affected rows ends the outage, and only then is the episode cleared.
    recovered = []
    for gpu, last in GPUS:
        r = copy.deepcopy(restored[0])
        r.update(gpu=gpu, availability_reason="in_stock" if last else "out_of_stock", availability_reason_detail=None,
                 stock_read_outcome="in_stock" if last else "out_of_stock", stock_read_outcome_reason=None,
                 last_attempt_at="2026-12-26T03:00:00Z", stock_check_outcome="ok")
        recovered.append(r)
    assert detect_outages(recovered, history=[]) == []
    rec_feed = {"feed_updated_at": "2026-12-26T03:05:00Z", "rates": recovered, "provider_outages": [],
                "provider_partial_outages": []}
    OH.advance(store, new_feed, rec_feed)
    ep = store["episodes"][0]
    assert ep["status"] == "cleared" and ep["cleared_reason"] == "recovered"
