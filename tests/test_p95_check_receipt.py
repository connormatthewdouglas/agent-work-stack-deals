"""P95 (tianxin-assistant, Brain #1768): check receipts. Attempted-and-failed is distinguishable from never-checked, and
the request id / attempt time are read only from the collector record (null + reason when absent, never invented)."""
from __future__ import annotations

import copy
import inspect
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core import check_receipt as cr
from core import contract
from core.check_receipt import (FEED_KEYS, PRICE_FEED_KEYS, check_receipt_fields, outage_receipt_fields,
                                price_check_fields, request_id_fields)
from core.gpu_availability import _scout, stale_guard
from core.ids import content_build_id
from core.provider_outage import detect_outages
from core.stock_read_state import attach_stock_read_outcome, feed_stock_read_fields

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"
NOW = "2026-12-08T20:30:57Z"
OLD = "2026-12-08T10:00:00Z"
CYCLE = "2026-12-08T14:00:00Z"


def _av(**kw):
    base = {"origin": "scout", "checked_at": OLD, "in_stock": True, "status": "available when checked"}
    base.update(kw)
    return {"availability": base}


# ---- request id: read from the record only -------------------------------------------------------------------

def test_no_record_id_is_null_with_receipt_not_recorded():
    r = check_receipt_fields(_av(), NOW)
    assert r["stock_check_request_id"] is None
    assert r["stock_check_request_id_null_reason"] == "receipt_not_recorded"


def test_recorded_id_is_published_as_written():
    r = check_receipt_fields(_av(check_request_id="lium-20261208T140000Z-ab12cd34"), NOW)
    assert r["stock_check_request_id"] == "lium-20261208T140000Z-ab12cd34"
    # P95 F5: surrounding whitespace is outside the documented pattern, so it is not published.
    padded = check_receipt_fields(_av(check_request_id="  lium-20261208T140000Z-ab12cd34  "), NOW)
    assert padded["stock_check_request_id"] is None and padded["stock_check_request_id_null_reason"] == "receipt_malformed"
    assert r["stock_check_request_id_null_reason"] is None


@pytest.mark.parametrize("bad", [0, 1, 12345, True, False, "", "   ", ["x"], {"id": "x"}, 0.0])
def test_malformed_id_is_null_never_zero(bad):
    rid, reason = request_id_fields(_av(check_request_id=bad))
    assert rid is None and reason == "receipt_malformed"
    assert check_receipt_fields(_av(check_request_id=bad), NOW)["stock_check_request_id"] is None


def test_generation_id_and_machine_ids_are_never_an_attempt_id():
    row = _av(generation_id="20261208T185721Z-70a57231", machine_ids=["m1"], listing_ids=[7])
    row["generation_id"] = "20261208T185721Z-70a57231"
    row["machine_ids"] = ["m1"]
    r = check_receipt_fields(row, NOW)
    assert r["stock_check_request_id"] is None
    assert r["stock_check_request_id_null_reason"] == "receipt_not_recorded"


# ---- outcome ---------------------------------------------------------------------------------------------------

def test_never_checked_is_distinct_from_failed():
    never = check_receipt_fields({"availability": {"status": "unknown", "in_stock": None, "checked_at": None}}, NOW)
    assert never["stock_check_outcome"] == "never_checked"
    assert never["stock_check_at"] is None and never["stock_check_at_null_reason"] == "never_checked"
    assert never["stock_check_request_id_null_reason"] == "never_checked"
    assert check_receipt_fields(None, NOW)["stock_check_outcome"] == "never_checked"
    failed = check_receipt_fields({"availability": {"in_stock": None, "availability_reason": "check_failed_http",
                                                    "checked_at": OLD}}, NOW)
    assert failed["stock_check_outcome"] == "failed"
    assert failed["stock_check_outcome_reason"] == "check_failed_http"
    # a failed row takes its time only from the collector's check_attempted_at; the row's checked_at is not borrowed
    assert failed["stock_check_at"] is None and failed["stock_check_at_null_reason"] == "no_attempt_time_recorded"


def test_fresh_read_is_ok_with_its_check_time():
    r = check_receipt_fields(_av(), NOW)
    assert (r["stock_check_outcome"], r["stock_check_outcome_reason"]) == ("ok", None)
    assert (r["stock_check_at"], r["stock_check_at_basis"]) == (OLD, "stock_checked_at")


def test_kept_last_good_row_ignores_its_original_collected_at_and_checked_at():
    """Scout keeps a held_probe_error row's ORIGINAL collected_at and checked_at (the old successful read). Neither may
    be reported as the failure time."""
    row = _av(feed_status="held_probe_error", collected_at=OLD, check_request_id="lium-20261208T100000Z-00000001")
    r = check_receipt_fields(row, NOW)
    assert r["stock_check_outcome"] == "failed" and r["stock_check_outcome_reason"] == "held_probe_error"
    assert r["stock_check_at"] is None and r["stock_check_at_basis"] is None
    assert r["stock_check_at_null_reason"] == "no_attempt_time_recorded"
    assert r["stock_check_request_id"] == "lium-20261208T100000Z-00000001"


def test_kept_row_uses_the_collectors_attempt_time_when_recorded():
    row = _av(feed_status="held_probe_error", collected_at=OLD, check_attempted_at=CYCLE)
    r = check_receipt_fields(row, NOW)
    assert r["stock_check_outcome"] == "failed"
    assert (r["stock_check_at"], r["stock_check_at_basis"]) == (CYCLE, "collector_attempted_at")


def test_failed_row_that_is_not_held_also_does_not_borrow_checked_at():
    row = {"availability": {"in_stock": None, "availability_reason": "check_failed_http", "checked_at": OLD,
                            "collected_at": OLD}}
    r = check_receipt_fields(row, NOW)
    assert r["stock_check_outcome"] == "failed"
    assert r["stock_check_at"] is None and r["stock_check_at_null_reason"] == "no_attempt_time_recorded"
    with_attempt = {"availability": {**row["availability"], "check_attempted_at": CYCLE}}
    assert check_receipt_fields(with_attempt, NOW)["stock_check_at"] == CYCLE


def test_fresh_ok_row_keeps_its_own_check_time():
    r = check_receipt_fields(_av(collected_at=CYCLE), NOW)
    assert (r["stock_check_outcome"], r["stock_check_at"], r["stock_check_at_basis"]) == ("ok", OLD, "stock_checked_at")


def test_kept_row_without_any_attempt_time_is_null_not_the_original_read():
    r = check_receipt_fields(_av(feed_status="held_probe_error"), NOW)
    assert r["stock_check_outcome"] == "failed"
    assert r["stock_check_at"] is None and r["stock_check_at_basis"] is None
    assert r["stock_check_at_null_reason"] == "no_attempt_time_recorded"


def test_time_precedence_collector_first_and_no_cycle_fallback():
    held = {"feed_status": "held_probe_error", "collected_at": CYCLE}
    a = check_receipt_fields(_av(**held, probe_attempted_at="2026-12-08T14:01:00Z"), NOW)
    assert a["stock_check_at"] is None and a["stock_check_at_null_reason"] == "no_attempt_time_recorded"
    b = check_receipt_fields(_av(**held, probe_attempted_at="2026-12-08T14:01:00Z",
                                 check_attempted_at="2026-12-08T14:02:03+00:00"), NOW)
    assert (b["stock_check_at"], b["stock_check_at_basis"]) == ("2026-12-08T14:02:03Z", "collector_attempted_at")
    c = check_receipt_fields(_av(check_attempted_at="not a time"), NOW)  # unparseable: ignored, never guessed
    assert c["stock_check_at_basis"] == "stock_checked_at"


# ---- collector check_attempt_outcome -------------------------------------------------------------------------------

def test_collector_attempt_outcome_failed_on_a_kept_refresh_multi_row():
    """refresh_multi rows kept after a vendor failure are NOT marked held_probe_error; without the collector's outcome
    they would read as a stale ok."""
    kept = _av(check_attempt_outcome="failed", check_request_id="verda-20261208T140000Z-1a2b3c4d", check_attempted_at=CYCLE)
    r = check_receipt_fields(kept, NOW)
    assert (r["stock_check_outcome"], r["stock_check_outcome_reason"]) == ("failed", "check_attempt_outcome_failed")
    assert (r["stock_check_at"], r["stock_check_at_basis"]) == (CYCLE, "collector_attempted_at")
    assert r["stock_check_request_id"] == "verda-20261208T140000Z-1a2b3c4d"
    without = _av()
    assert check_receipt_fields(without, NOW)["stock_check_outcome"] == "ok"  # same row, no collector outcome: stale ok


def test_collector_attempt_outcome_failed_without_attempt_time_is_null():
    r = check_receipt_fields(_av(check_attempt_outcome="failed", collected_at=OLD), NOW)
    assert r["stock_check_outcome"] == "failed"
    assert r["stock_check_at"] is None and r["stock_check_at_null_reason"] == "no_attempt_time_recorded"


def test_collector_attempt_outcome_precedence_over_held_and_existing_logic():
    # Gauge steering 4:58 PM: a held row never publishes ok, even when the collector receipt says ok.
    ok_on_held = _av(feed_status="held_probe_error", check_attempt_outcome="ok")
    r = check_receipt_fields(ok_on_held, NOW)
    assert (r["stock_check_outcome"], r["stock_check_outcome_reason"]) == ("failed", "held_row_outcome_ok_ignored")
    failed_over_ok = _av(check_attempt_outcome="failed")
    assert check_receipt_fields(failed_over_ok, NOW)["stock_check_outcome"] == "failed"
    # held_probe_error still wins over the existing P82 logic when no collector outcome is present
    assert check_receipt_fields(_av(feed_status="held_probe_error"), NOW)["stock_check_outcome"] == "failed"


@pytest.mark.parametrize("bad", ["maybe", "OK", "Failed ", "", 0, 1, True, ["ok"], {"o": "ok"}])
def test_other_collector_attempt_outcome_values_are_malformed_unknown(bad):
    if isinstance(bad, str) and bad.strip() in ("ok", "failed"):
        pytest.skip("valid value")
    r = check_receipt_fields(_av(check_attempt_outcome=bad), NOW)
    if bad == "":
        # an empty string is present-but-not-ok/failed: malformed
        pass
    assert r["stock_check_outcome"] == "unknown"
    assert r["stock_check_outcome_reason"] == "attempt_outcome_malformed"


@pytest.mark.parametrize("form", ["earlier_receipt", "cleared"])
def test_backoff_skip_is_not_an_attempt(form):
    """A backoff skip mints no id. The kept row may still carry the receipt of its earlier successful attempt, or none
    (Scout has been asked to clear it). A present request id alone is not proof of a fresh attempt: the time is the
    receipt's own check_attempted_at, never 'now' and never feed freshness."""
    if form == "earlier_receipt":
        row = _av(check_request_id="cloudrift-20261208T100000Z-aaaaaaaa", check_attempted_at=OLD, check_attempt_outcome="ok")
    else:
        row = _av()
    r = check_receipt_fields(row, NOW)  # NOW is later than the earlier attempt
    if form == "earlier_receipt":
        assert r["stock_check_request_id"] == "cloudrift-20261208T100000Z-aaaaaaaa"
        assert r["stock_check_at"] == OLD and r["stock_check_at"] != NOW
        assert r["stock_check_outcome"] == "ok"
    else:
        assert r["stock_check_request_id"] is None
        assert r["stock_check_request_id_null_reason"] == "receipt_not_recorded"
        assert r["stock_check_at"] == OLD  # the row's own stock read time, not the call clock
        assert r["stock_check_at"] != NOW



def test_recorded_failure_beats_a_last_known_value_that_has_not_aged_out():
    row = {"availability": {"in_stock": None, "availability_reason": "check_failed_timeout", "checked_at": CYCLE,
                            "last_known_in_stock": True, "last_known_at": "2026-12-08T13:00:00Z", "origin": "scout"}}
    assert feed_stock_read_fields(row, NOW)["stock_read_outcome"] == "in_stock"  # P82 unchanged
    r = check_receipt_fields(row, NOW)
    assert r["stock_check_outcome"] == "failed" and r["stock_check_outcome_reason"] == "check_failed_timeout"


def test_expired_claim_is_stale_and_vendor_without_signal_is_unknown():
    # P95 F4 (Gauge): an expired claim or a vendor with no stock signal is never "ok".
    stale = _av(availability_stale=True, in_stock=None, last_known_in_stock=True, last_known_at=OLD)
    r = check_receipt_fields(stale, NOW)
    assert (r["stock_check_outcome"], r["stock_check_outcome_reason"]) == ("stale", "claim_expired")
    nosig = {"availability": {"in_stock": None, "checked_at": OLD, "source": "https://v.example/p",
                              "note": "Vendor publishes no stock signal; unknown, not sold out."}}
    assert feed_stock_read_fields(nosig, NOW)["stock_read_outcome_reason"] == "vendor_publishes_no_stock_signal"
    r2 = check_receipt_fields(nosig, NOW)
    assert (r2["stock_check_outcome"], r2["stock_check_outcome_reason"]) == ("unknown", "no_stock_signal")


def test_receipt_without_stock_evidence_is_unknown_not_never_checked():
    r = check_receipt_fields({"availability": {"in_stock": None, "check_request_id": "lium-20261208T100000Z-00000009"}}, NOW)
    assert r["stock_check_outcome"] == "unknown"
    assert r["stock_check_outcome_reason"] == "receipt_recorded_without_stock_evidence"
    assert r["stock_check_request_id"] == "lium-20261208T100000Z-00000009"


def test_outcome_enum_and_keys_are_stable():
    for row in (None, {}, _av(), _av(feed_status="held_probe_error"), {"availability": {"availability_reason": "no_source"}}):
        r = check_receipt_fields(row, NOW)
        assert tuple(r) == FEED_KEYS
        assert r["stock_check_outcome"] in cr.OUTCOMES


# ---- carried from the collector row through availability -----------------------------------------------------

def test_collector_fields_are_receipt_inputs_only_and_survive_a_lapsed_claim():
    # P95 B1 (Gauge NO-GO #1826): the raw collector fields never land on published availability; they reach the receipt
    # through the private inputs key that build_rates() attaches, and that key is stripped before publishing.
    row = {"vendor": "Vast.ai", "gpu": "H100", "vram_gb": 80, "tier": "Marketplace", "in_stock": True, "offer_count": 5,
           "availability_checked_at": "2026-12-01T10:00:00Z", "availability_expires_at": "2026-12-01T18:00:00Z",
           "feed_status": "held_probe_error", "check_request_id": "lium-20261208T100000Z-00000077", "check_attempted_at": CYCLE,
           "collected_at": CYCLE}
    av = _scout("Vast.ai", row)
    assert not set(cr.INPUT_KEYS) & set(av) and av["feed_status"] == "held_probe_error"
    lapsed = stale_guard(av, datetime(2026, 12, 8, 20, 30, 57, tzinfo=timezone.utc))
    assert lapsed.get("availability_stale") is True
    assert not set(cr.INPUT_KEYS) & set(lapsed) and lapsed["feed_status"] == "held_probe_error"
    private = {k: row[k] for k in cr.INPUT_KEYS if row.get(k) is not None}
    rate = {"availability": lapsed, cr.RAW_INPUTS_KEY: private}
    assert check_receipt_fields(rate, NOW)["stock_check_request_id"] == "lium-20261208T100000Z-00000077"
    published = copy.deepcopy(rate)
    cr.strip_raw_collector_fields(published)
    assert cr.RAW_INPUTS_KEY not in published and not set(cr.INPUT_KEYS) & set(published["availability"])


def test_rows_without_collector_receipt_get_no_new_keys_on_availability():
    av = _scout("Vast.ai", {"vendor": "Vast.ai", "gpu": "H100", "vram_gb": 80, "tier": "M", "in_stock": True,
                            "availability_checked_at": OLD, "availability_expires_at": "2026-12-09T10:00:00Z"})
    assert not set(cr.INPUT_KEYS) & set(av)


def test_importer_copies_the_collector_fields():
    import importlib.util
    spec = importlib.util.spec_from_file_location("imp_p95", ROOT / "scripts" / "import_scout_availability.py")
    imp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(imp)
    for k in ("check_request_id", "check_attempted_at", "check_attempt_outcome"):
        assert k in imp.KEEP, k
    assert set(cr.INPUT_KEYS) <= set(imp.KEEP)
    src = {"vendor": "Vast.ai", "gpu": "H100 SXM", "vram_gb": 80, "tier": "Marketplace", "region": "all", "in_stock": True,
           "check_request_id": "vast-ai-20261208T200003Z-9f3a1c2e", "check_attempted_at": "2026-12-08T20:00:03Z",
           "check_attempt_outcome": "failed"}
    row = {k: src.get(k) for k in imp.KEEP}  # the copy the importer makes for each enriched row
    assert row["check_request_id"] == "vast-ai-20261208T200003Z-9f3a1c2e"
    assert row["check_attempted_at"] == "2026-12-08T20:00:03Z"
    assert row["check_attempt_outcome"] == "failed"
    missing = {k: {"vendor": "Civo", "gpu": "H100", "tier": "On-demand"}.get(k) for k in imp.KEEP}
    assert all(missing[k] is None for k in ("check_request_id", "check_attempted_at", "check_attempt_outcome"))


# ---- tool rows ---------------------------------------------------------------------------------------------------

def test_tool_row_gets_the_receipt_and_stays_additive():
    row = {"advertiser": "X", "gpu": "H100", **_av()}
    out = attach_stock_read_outcome(row, NOW)
    assert set(FEED_KEYS) <= set(out)
    assert out["stock_read_outcome"] == "in_stock"  # P82 untouched


# ---- provider outage ---------------------------------------------------------------------------------------------

def _outage_row(gpu, rid=None, at="2026-12-08T18:50:14Z", **extra):
    av = {"checked_at": at, "availability_reason": "no_source", "availability_reason_detail": "api_null_signal",
          "in_stock": None, "origin": "scout"}
    if rid is not None:
        av["check_request_id"] = rid
    av.update(extra)
    row = {"advertiser": "RunPod", "gpu": gpu, "vram_gb": 80, "tier": "On-demand (Community Cloud)", "gpu_count": 1,
           "availability": av}
    row.update(feed_stock_read_fields(row, NOW))
    return row


def test_outage_record_carries_the_receipt_with_null_reason_until_recorded():
    rows = [_outage_row("H100 SXM"), _outage_row("H100 PCIe")]
    (o,) = detect_outages(rows, history=[])
    assert o["stock_check_outcome"] == "failed"
    assert o["stock_check_at"] is None and o["stock_check_at_null_reason"] == "no_attempt_time_recorded"
    assert o["stock_check_request_id"] is None and o["stock_check_request_id_null_reason"] == "receipt_not_recorded"
    assert o["last_attempt_at"] == "2026-12-08T18:50:14Z"  # P91 fields unchanged


def test_outage_id_given_only_when_the_newest_rows_agree():
    same = detect_outages([_outage_row("H100 SXM", "runpod-20261208T185014Z-0000000a"), _outage_row("H100 PCIe", "runpod-20261208T185014Z-0000000a")], history=[])[0]
    assert same["stock_check_request_id"] == "runpod-20261208T185014Z-0000000a" and same["stock_check_request_id_null_reason"] is None
    diff = detect_outages([_outage_row("H100 SXM", "runpod-20261208T185014Z-0000000a"), _outage_row("H100 PCIe", "runpod-20261208T185014Z-0000000b")], history=[])[0]
    assert diff["stock_check_request_id"] is None and diff["stock_check_request_id_null_reason"] == "receipt_ids_differ"
    part = detect_outages([_outage_row("H100 SXM", "runpod-20261208T185014Z-0000000a"), _outage_row("H100 PCIe")], history=[])[0]
    assert part["stock_check_request_id"] is None and part["stock_check_request_id_null_reason"] == "receipt_ids_differ"


def test_outage_takes_the_newest_attempt_and_labels_mixed_bases():
    rows = [_outage_row("H100 SXM", "runpod-20261208T180000Z-00000001", at="2026-12-08T18:00:00Z", check_attempted_at="2026-12-08T18:00:00Z"),
            _outage_row("H100 PCIe", "runpod-20261208T185014Z-00000002", at="2026-12-08T18:50:14Z"),  # no attempt stamp: its checked_at is not borrowed
            _outage_row("A100 SXM", "runpod-20261208T185014Z-00000002", at="2026-12-08T18:50:14Z", check_attempted_at="2026-12-08T18:50:14Z")]
    o = outage_receipt_fields(rows)
    assert o["stock_check_at"] == "2026-12-08T18:50:14Z" and o["stock_check_at_basis"] == "collector_attempted_at"
    assert o["stock_check_request_id"] == "runpod-20261208T185014Z-00000002"


# ---- price check -------------------------------------------------------------------------------------------------

def test_price_check_failed_only_when_the_failed_attempt_is_newer():
    ok = price_check_fields({"checked_at": "2026-12-08T14:47:11+00:00"})
    assert (ok["price_check_outcome"], ok["price_check_at"], ok["price_check_at_basis"]) == (
        "ok", "2026-12-08T14:47:11Z", "checked_at")
    older_fail = price_check_fields({"checked_at": "2026-12-08T14:47:11+00:00", "last_failed_check_at": "2026-11-26T19:42:37+00:00"})
    assert older_fail["price_check_outcome"] == "ok"
    failed = price_check_fields({"checked_at": "2026-11-28T17:58:58Z", "last_failed_check_at": "2026-12-08T14:47:07+00:00"})
    assert (failed["price_check_outcome"], failed["price_check_at"], failed["price_check_at_basis"]) == (
        "failed", "2026-12-08T14:47:07Z", "last_failed_check_at")
    never = price_check_fields({})
    assert never["price_check_outcome"] == "never_checked" and never["price_check_at"] is None
    assert never["price_check_at_null_reason"] == "never_checked"
    assert tuple(failed) == PRICE_FEED_KEYS


def test_price_check_id_is_read_from_the_record_only():
    assert price_check_fields({"checked_at": OLD})["price_check_request_id_null_reason"] == "receipt_not_recorded"
    got = price_check_fields({"checked_at": OLD, "check_request_id": "refresh-20261208T144707Z-00000001"})
    assert got["price_check_request_id"] == "refresh-20261208T144707Z-00000001" and got["price_check_request_id_null_reason"] is None
    bad = price_check_fields({"checked_at": OLD, "check_request_id": 0})
    assert bad["price_check_request_id"] is None and bad["price_check_request_id_null_reason"] == "receipt_malformed"


# ---- the published feed -----------------------------------------------------------------------------------------

def _feed():
    return json.loads(FEED.read_text(encoding="utf-8"))


def test_every_published_rate_carries_both_receipts_and_no_invented_ids():
    feed = _feed()
    rates = feed["rates"]
    assert rates
    for r in rates:
        assert set(FEED_KEYS) <= set(r) and set(PRICE_FEED_KEYS) <= set(r)
        for k in ("stock_check_request_id", "price_check_request_id"):
            v = r[k]
            assert v is None or (isinstance(v, str) and v.strip()), (k, v)
            assert v != 0 and v is not False
            reason = r[k.replace("request_id", "request_id_null_reason")]
            assert (reason is None) == (v is not None)
        assert r["stock_check_request_id"] != feed.get("generation_id")
    # until a collector writes ids, the only reason is that none was recorded (or the row was never checked)
    reasons = {r["stock_check_request_id_null_reason"] for r in rates if r["stock_check_request_id"] is None}
    assert reasons <= {"receipt_not_recorded", "never_checked"}


def test_published_stock_receipt_agrees_with_p82():
    mapping = {"never_attempted": {"never_checked"}, "attempt_failed": {"failed"},
               "in_stock": {"ok", "unknown", "failed", "stale"}, "out_of_stock": {"ok", "unknown", "failed", "stale"},
               "unknown": {"unknown"}}
    for r in _feed()["rates"]:
        assert r["stock_check_outcome"] in mapping[r["stock_read_outcome"]], (r["advertiser"], r["gpu"], r["stock_read_outcome"], r["stock_check_outcome"])
        if r["stock_check_outcome"] == "never_checked":
            assert r["stock_check_at"] is None and r["stock_check_at_null_reason"] == "never_checked"
        elif r["stock_check_at"] is None:
            assert r["stock_check_at_null_reason"] == "no_attempt_time_recorded"
        else:
            assert r["stock_check_at_basis"] and r["stock_check_at_null_reason"] is None
            assert r["stock_check_at"].endswith("Z")


def test_published_outages_carry_the_receipt():
    for o in _feed()["provider_outages"]:
        assert o["stock_check_outcome"] == "failed"
        assert o["stock_check_request_id"] is None or isinstance(o["stock_check_request_id"], str)
        assert (o["stock_check_request_id"] is None) == bool(o["stock_check_request_id_null_reason"])


def test_failed_price_checks_in_the_feed_match_the_vendor_records():
    feed = _feed()
    failed = [r for r in feed["rates"] if r["price_check_outcome"] == "failed"]
    for r in failed:
        assert r["price_check_at_basis"] == "last_failed_check_at"
        assert r["price_check_at"] > r["checked_at"]  # both UTC Z
    recs = {}
    for f in (ROOT / "data" / "gpu_pricing").glob("*.json"):
        doc = json.loads(f.read_text(encoding="utf-8"))
        for rec in doc.get("records", []):
            if rec.get("last_failed_check_at"):
                recs[(doc.get("vendor"), rec["gpu"], rec["tier"])] = rec
    # every failed rate has a real last_failed_check_at stamp behind it
    stamps = {cr._z(rec["last_failed_check_at"]) for rec in recs.values()}
    for r in failed:
        assert r["price_check_at"] in stamps


def test_receipts_do_not_move_content_build_id():
    rates = copy.deepcopy(_feed()["rates"])
    before = content_build_id(rates)
    for r in rates:
        r.update(stock_check_outcome="failed", stock_check_outcome_reason="x", stock_check_at="2030-01-01T00:00:00Z",
                 stock_check_at_basis="collector_attempted_at", stock_check_request_id="rq", price_check_outcome="failed",
                 price_check_at="2030-01-01T00:00:00Z", price_check_at_basis="last_failed_check_at",
                 price_check_request_id="p", stock_check_request_id_null_reason=None, price_check_request_id_null_reason=None,
                 stock_check_at_null_reason=None, price_check_at_null_reason=None)
    assert content_build_id(rates) == before


# ---- schema, plugin, docs ----------------------------------------------------------------------------------------

def test_contract_plugin_and_docstrings_carry_the_receipt():
    keys = set(FEED_KEYS) | set(PRICE_FEED_KEYS)
    assert keys <= set(contract.output_schema("compare_gpu_prices")["properties"]["results"]["items"]["properties"])
    assert keys <= set(contract.output_schema("find_available_gpus")["properties"]["available"]["items"]["properties"])
    plugin = json.loads((ROOT / "lhm.plugin.json").read_text())
    tool = next(t for t in plugin["tools"] if t["name"] == "compare_gpu_prices")
    assert keys <= set(tool["outputSchema"]["properties"]["results"]["items"]["properties"])
    from mcp_server import server
    for t in ("compare_gpu_prices", "find_available_gpus"):
        doc = inspect.getdoc(getattr(server, t))
        assert "stock_check_outcome" in doc and "receipt_not_recorded" in doc and "(P95)" in doc
    assert inspect.cleandoc(tool["description"]).strip() == inspect.getdoc(server.compare_gpu_prices).strip()


def test_docs_name_the_fields_the_collector_contract_and_the_removed_not_read_writer():
    doc = (ROOT / "docs" / "GPU-PRICES-FIELDS.md").read_text(encoding="utf-8")
    start = doc.index("## Check receipts: stock_check_* and price_check_*")
    sec = doc[start:doc.index("\n## ", start + 5)]
    for k in tuple(FEED_KEYS) + tuple(PRICE_FEED_KEYS) + cr.INPUT_KEYS + ("receipt_not_recorded", "held_probe_error",
                                                                          "_span_finish", "core/gpu_history.py"):
        assert k in sec, k
    assert "generation_id" in sec and "machine_ids" in sec  # named as things that are NOT attempt ids
    assert "CHANGELOG" not in sec
    assert "P95" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def test_removed_not_read_is_written_only_by_the_engine_in_gpu_history():
    """The doc says the engine's _span_finish writes it; no collector or other script does."""
    # Only git-tracked files: hosted/build.sh copies core/ into the gitignored hosted/src/core/ (and mcp_server/), and
    # that build copy is not a second writer. Tracked files stay checked strictly.
    import subprocess
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--", "core", "scripts", "scout", "hosted",
                              "mcp_server", "examples", "demos", "docs", "query_deals.py"],
                             capture_output=True, text=True, check=True).stdout.split("\0")
    tracked = [t for t in tracked if t.endswith(".py")]
    assert "core/gpu_history.py" in tracked
    # Gauge #1831 N2: the scan also covers tracked .py under examples/, demos/, docs/ and the root query_deals.py.
    for rel in ("query_deals.py",):
        assert rel in tracked, rel
    for d in ("examples/", "demos/", "docs/"):
        assert any(t.startswith(d) for t in tracked), d
    writers = []
    for rel in tracked:
        text = (ROOT / rel).read_text(encoding="utf-8")
        for m in re.finditer(r"[\"']removed_not_read[\"']", text):
            line = text[:m.start()].count("\n") + 1
            writers.append((rel, line))
    files = {w[0] for w in writers}
    assert files == {"core/gpu_history.py"}, writers
    src = (ROOT / "core" / "gpu_history.py").read_text(encoding="utf-8")
    i = src.index("def _span_finish")
    assert i < src.index('"removed_not_read"', i) < src.index("def build_history")


# ---- tools ---------------------------------------------------------------------------------------------------------

def test_compare_and_find_rows_carry_both_receipts_at_the_feed_clock():
    from core.deals import compare_gpu_prices, find_available_gpus
    data = _feed()
    now = datetime.fromisoformat(data["feed_updated_at"].replace("Z", "+00:00"))
    cmp = compare_gpu_prices(data, "H100", limit=25, now=now, on_demand_only=False, include_reserved=True)
    assert cmp["results"]
    for r in cmp["results"]:
        assert set(FEED_KEYS) <= set(r) and set(PRICE_FEED_KEYS) <= set(r)
        match = next(x for x in data["rates"] if (x["advertiser"], x["gpu"], x["tier"], x["vram_gb"]) ==
                     (r["advertiser"], r["gpu"], r["tier"], r["vram_gb"]))
        for k in FEED_KEYS + PRICE_FEED_KEYS:  # at the feed clock the tool and the static row agree
            assert r[k] == match[k], k
    found = find_available_gpus(data, "H100", gpus=1, limit=25, on_demand_only=False, now=now)
    seen = 0
    for bucket in ("available", "sold_out", "unknown"):
        for r in found[bucket]:
            seen += 1
            assert set(FEED_KEYS) <= set(r), (bucket, r.get("advertiser"))
    assert seen


def test_tool_receipt_works_on_a_feed_that_predates_p95():
    """An older published feed has no check_receipt fields; the stock receipt is derived from availability at call time
    and the price receipt is simply absent (never derived from stamps the feed does not carry)."""
    from core.deals import compare_gpu_prices
    data = _feed()
    for r in data["rates"]:
        for k in PRICE_FEED_KEYS + FEED_KEYS:
            r.pop(k, None)
    now = datetime.fromisoformat(data["feed_updated_at"].replace("Z", "+00:00"))
    cmp = compare_gpu_prices(data, "H100", limit=5, now=now, on_demand_only=False, include_reserved=True)
    for r in cmp["results"]:
        assert set(FEED_KEYS) <= set(r)
        assert not (set(PRICE_FEED_KEYS) & set(r))


# ---- Gauge partial review F1/F2/F4/F5 --------------------------------------------------------------------------

HELD_OR_EXPIRED_REASONS = {"claim_expired", "held_probe_error"}


def test_no_held_or_expired_published_row_shows_ok():
    _check_published_stock_rows(_feed()["rates"])


def _check_published_stock_rows(rates):
    # A successful import may refresh the last expired claim. Test the invariant
    # per row. The clock-controlled fixtures below always cover the expired case.
    assert rates, "expected a nonempty price feed"
    stale = [r for r in rates if r.get("stock_check_outcome") == "stale"]
    for r in rates:
        if r.get("stock_check_outcome_reason") in HELD_OR_EXPIRED_REASONS or r.get("stock_read_state") == "read_expired":
            assert r["stock_check_outcome"] != "ok", (r["advertiser"], r["gpu"], r["stock_check_outcome"])
        if (r.get("availability") or {}).get("feed_status") == "held_probe_error":
            assert r["stock_check_outcome"] == "failed"
    for r in stale:
        assert r["stock_check_outcome_reason"] == "claim_expired"
        if r["stock_check_at"] is not None:
            assert r["stock_check_at_basis"]  # the real read time, with its basis


def test_fresh_only_feed_and_expired_receipts():
    good = {"advertiser": "Example", "gpu": "H100", "stock_check_outcome": "ok",
            "stock_read_state": "read"}
    expired = {**good, "stock_read_state": "read_expired", "stock_check_outcome": "stale",
               "stock_check_outcome_reason": "claim_expired", "stock_check_at": OLD,
               "stock_check_at_basis": "checked_at"}
    _check_published_stock_rows([good])
    _check_published_stock_rows([good, expired])
    for broken in ({**good, "stock_read_state": "read_expired"},
                   {**good, "availability": {"feed_status": "held_probe_error"}},
                   {**expired, "stock_check_outcome": "ok"},
                   {**expired, "stock_check_at_basis": None}):
        with pytest.raises(AssertionError):
            _check_published_stock_rows([broken])
    with pytest.raises(AssertionError):
        _check_published_stock_rows([])


def test_stale_in_documented_enum():
    enum = contract.RECEIPT_SCHEMA["stock_check_outcome"]["enum"] if hasattr(contract, "RECEIPT_SCHEMA") else None
    if enum is None:
        import core.contract as c
        found = []
        def walk(o):
            if isinstance(o, dict):
                for k, v in o.items():
                    if k == "stock_check_outcome" and isinstance(v, dict) and "enum" in v:
                        found.append(v["enum"])
                    walk(v)
        walk(vars(c))
        assert found and all("stale" in e for e in found)
    else:
        assert "stale" in enum
    doc = (ROOT / "docs" / "GPU-PRICES-FIELDS.md").read_text(encoding="utf-8")
    assert "`stale`" in doc and "`claim_expired`" in doc and "`no_stock_signal`" in doc


def test_collector_failed_beats_expired_claim_and_no_signal():
    stale = _av(availability_stale=True, in_stock=None, last_known_in_stock=True, last_known_at=OLD,
                check_attempt_outcome="failed", check_request_id="thunder-compute-20261208T200003Z-12904032",
                check_attempted_at="2026-12-08T20:00:03Z")
    r = check_receipt_fields(stale, NOW)
    assert r["stock_check_outcome"] == "failed" and r["stock_check_outcome_reason"] == "check_attempt_outcome_failed"
    assert r["stock_check_at"] == "2026-12-08T20:00:03Z" and r["stock_check_at_basis"] == "collector_attempted_at"
    held = _av(feed_status="held_probe_error")
    assert check_receipt_fields(held, NOW)["stock_check_outcome"] == "failed"


@pytest.mark.parametrize("bad", [
    "https://vendor.example/api?token=abc", "runpod-20261208T200003Z-94F49280", "runpod 20261208T200003Z-94f49280",
    "runpod-2026120T200003Z-94f49280", "runpod--20261208T200003Z-94f49280", "Bearer abc", "runpod-20261208T200003Z-94f49280\n",
    "user:pass@host-20261208T200003Z-94f49280", "runpod-20261208T200003Z-94f492801",
])
def test_request_id_outside_documented_pattern_is_null_malformed(bad):
    rid, reason = request_id_fields({"check_request_id": bad})
    assert rid is None and reason == "receipt_malformed"


@pytest.mark.parametrize("good", [
    "thunder-compute-20261208T200003Z-12904032", "runpod-20261208T200003Z-94f49280", "vast-ai-20261208T200003Z-9f3a1c2e",
])
def test_request_id_matching_pattern_is_published(good):
    assert request_id_fields({"check_request_id": good}) == (good, None)


def _collect_receipt_paths(o, path, acc):
    if isinstance(o, dict):
        if any(k.startswith(("stock_check_", "price_check_")) for k in o):
            acc.append(path)
        for k, v in o.items():
            _collect_receipt_paths(v, f"{path}.{k}", acc)
    elif isinstance(o, list):
        for v in o:
            _collect_receipt_paths(v, path + "[]", acc)


def _tool_out(tool, args):
    import asyncio
    import os
    from mcp_server import server
    # The loader reads LANTERN_GPU_PRICES_FILE once at import and caches the feed; an earlier test may have imported
    # the server without it (live feed). Point it at the env file and drop the cache so the test is order-independent.
    f = os.environ.get("LANTERN_GPU_PRICES_FILE")
    if f and getattr(server.gpu_loader, "file", None) != f:
        server.gpu_loader.file = f
        server.gpu_loader._cache = None
    r = asyncio.run(server.mcp.call_tool(tool, args))
    out = r[1] if isinstance(r, tuple) else r
    if not isinstance(out, dict):
        out = json.loads(r[0][0].text)
    return out


@pytest.mark.parametrize("tool", ["compare_gpu_prices", "find_available_gpus"])
@pytest.mark.parametrize("gpu", ["H100", "A100"])
def test_brief_mode_never_carries_receipts_and_full_does(tool, gpu, monkeypatch):
    monkeypatch.setenv("LANTERN_GPU_PRICES_FILE", str(FEED))
    brief = _tool_out(tool, {"gpu": gpu, "mode": "brief", "on_demand_only": False})
    acc = []
    _collect_receipt_paths(brief, "", acc)
    assert acc == [], acc
    full = _tool_out(tool, {"gpu": gpu, "mode": "full", "on_demand_only": False})
    acc = []
    _collect_receipt_paths(full, "", acc)
    assert acc, "full mode carries receipts"


def _row_key(x):
    """Row identity used to match find_available_gpus rows to gpu-prices.json rates[]: vendor, GPU, exact tier, VRAM.
    rate_id is not unique enough here (Lambda H100 SXM 8x and 1x GPU instances share one rate_id)."""
    return (x.get("advertiser") or x.get("vendor"), x.get("gpu"), x.get("tier"), x.get("vram_gb"))


def _feed_row_sets(feed):
    """(keys of published rates[], keys of held_stale records) read from the feed file itself."""
    rates = {_row_key(r) for r in feed.get("rates") or []}
    held = set()
    for h in feed.get("held_stale") or []:
        for rec in (h.get("records") or [{}]):
            held.add((h.get("vendor") or rec.get("advertiser"), rec.get("gpu"), rec.get("tier") or "On-demand",
                      rec.get("vram_gb")))
    return rates, held


def _is_row_not_in_rates(x):
    return "row_not_in_rates" in (x.get("price_check_at_null_reason"), x.get("price_check_request_id_null_reason"))


@pytest.mark.parametrize("gpu", ["H100", "A100"])
def test_find_available_rows_not_in_rates_carry_null_price_receipt(gpu, monkeypatch):
    """P95 F2, data-independent (CI 48188812823: the old hard-coded 7 broke when data commits moved Lium H100 PCIe
    spot out of rates[]). The expected set is computed from the current feed: the find_available_gpus rows whose
    (vendor, GPU, tier, VRAM) key is not a published rates[] key."""
    monkeypatch.setenv("LANTERN_GPU_PRICES_FILE", str(FEED))
    feed = _feed()
    rates, held = _feed_row_sets(feed)
    assert rates and not (held & rates), sorted(held & rates)  # held_stale records are the rows outside rates[]
    out = _tool_out("find_available_gpus", {"gpu": gpu, "mode": "full", "on_demand_only": False, "limit": 25})
    rows = [x for b in ("available", "sold_out", "unknown") for x in out.get(b, [])]
    assert rows, f"find_available_gpus returned no {gpu} rows"
    # Expected set, computed from the feed alone (not from the tool output): held_stale records matching the GPU
    # query the way find_available_gpus matches (every query token is a token of the GPU name), minus rates[] keys.
    from core.deals import _tokens
    q = set(_tokens(gpu))
    expected = {k for k in held - rates if q <= set(_tokens(k[1] or ""))}
    if not expected:
        # Gauge #1831 N1: no skip. With nothing expected, no returned row may be flagged row_not_in_rates, and every
        # returned row must be a published rates[] row; then the per-row checks below still run on every row.
        flagged_empty = {_row_key(x) for x in rows if _is_row_not_in_rates(x)}
        assert not flagged_empty, {"flagged row_not_in_rates but the feed expects none": sorted(flagged_empty)}
        not_in_rates = {_row_key(x) for x in rows} - rates
        assert not not_in_rates, {"returned rows that are not in gpu-prices.json rates[]": sorted(not_in_rates)}
    returned = {_row_key(x) for x in rows}
    assert expected <= returned, {"not returned by find_available_gpus": sorted(expected - returned)}

    flagged = {_row_key(x) for x in rows if _is_row_not_in_rates(x)}
    assert flagged == expected, {"missing": sorted(expected - flagged), "unexpected": sorted(flagged - expected)}
    for x in rows:
        key = _row_key(x)
        assert "price_check_outcome" in x, key  # every full row states its price receipt, value or null with a reason
        if key in expected:
            for k in PRICE_FEED_KEYS:
                if k not in ("price_check_at_null_reason", "price_check_request_id_null_reason"):
                    assert x[k] is None, (key, k, x[k])
            assert x["price_check_at_null_reason"] == "row_not_in_rates", key
            assert x["price_check_request_id_null_reason"] == "row_not_in_rates", key
        else:
            assert key in rates
            assert not _is_row_not_in_rates(x), (key, x.get("price_check_at_null_reason"),
                                                 x.get("price_check_request_id_null_reason"))
            assert x["price_check_outcome"] in ("ok", "failed", "never_checked"), (key, x["price_check_outcome"])


# ---- Gauge steering 4:58 PM: defense in depth, snapshot held state ---------------------------------------------

THUNDER_SNAP_TWIN = {"vendor": "Thunder Compute", "gpu_model": "A100", "vram_gb": 80, "tier": "On-demand", "region": "all",
                     "feed_status": "held_probe_error",
                     "probe_error": {"type": "RuntimeError", "message": "backoff: skipped (0 more runs after this)"},
                     "checked_at": "2026-12-08T03:08:48Z", "collected_at": "2026-12-08T03:08:48Z"}
THUNDER_ENRICHED = {"vendor": "Thunder Compute", "gpu": "A100", "vram_gb": 80, "tier": "On-demand", "region": "all",
                    "in_stock": True, "availability_reason": "stale", "availability_checked_at": "2026-12-08T03:08:48Z",
                    "availability_expires_at": "2026-12-08T07:08:48Z"}


def _imp():
    import importlib.util
    spec = importlib.util.spec_from_file_location("imp_p95b", ROOT / "scripts" / "import_scout_availability.py")
    imp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(imp)
    return imp


def test_importer_keeps_collected_at_and_carries_outcome():
    imp = _imp()
    for k in ("collected_at", "check_request_id", "check_attempted_at", "check_attempt_outcome"):
        assert k in imp.KEEP, k


def test_importer_carries_held_state_from_snapshot_twin():
    imp = _imp()
    row = {k: THUNDER_ENRICHED.get(k) for k in imp.KEEP}
    assert row.get("feed_status") is None  # enriched rows never carry feed_status
    ov, _ = imp._raw_for(row, [dict(THUNDER_SNAP_TWIN)])
    imp._carry_held_state(row, ov)
    assert row["feed_status"] == "held_probe_error"
    assert row["probe_error"]["message"].startswith("backoff: skipped")


def test_importer_does_not_overwrite_enriched_held_state():
    imp = _imp()
    row = {k: THUNDER_ENRICHED.get(k) for k in imp.KEEP}
    row["feed_status"] = "held_price_on_request"
    imp._carry_held_state(row, dict(THUNDER_SNAP_TWIN))
    assert row["feed_status"] == "held_price_on_request"


@pytest.mark.parametrize("outcome", [None, "ok", "failed"])
def test_live_like_thunder_held_row_is_never_ok(outcome):
    imp = _imp()
    src = dict(THUNDER_ENRICHED)
    if outcome:
        src["check_attempt_outcome"] = outcome
    row = {k: src.get(k) for k in imp.KEEP}
    ov, _ = imp._raw_for(row, [dict(THUNDER_SNAP_TWIN)])
    imp._carry_held_state(row, ov)
    av = _scout("Thunder Compute", row)
    assert not set(cr.INPUT_KEYS) & set(av)  # P95 B1: raw collector fields are not on published availability
    private = {k: row[k] for k in cr.INPUT_KEYS if row.get(k) is not None}
    r = check_receipt_fields({"availability": av, **({cr.RAW_INPUTS_KEY: private} if private else {})}, NOW)
    assert r["stock_check_outcome"] == "failed", r
    if outcome == "ok":
        assert r["stock_check_outcome_reason"] == "held_row_outcome_ok_ignored"


def _expired(**kw):
    return _av(availability_stale=True, in_stock=None, last_known_in_stock=True, last_known_at=OLD, **kw)


@pytest.mark.parametrize("row,expected", [
    (_av(feed_status="held_probe_error", check_attempt_outcome="ok"), ("failed", "held_row_outcome_ok_ignored")),
    (_av(feed_status="held_probe_error", check_attempt_outcome="failed"), ("failed", "check_attempt_outcome_failed")),
    (_av(feed_status="held_probe_error", check_attempt_outcome="weird"), ("failed", "held_probe_error")),
    (_av(feed_status="held_probe_error"), ("failed", "held_probe_error")),
    (_expired(check_attempt_outcome="ok"), ("stale", "claim_expired")),
    (_expired(check_attempt_outcome="failed"), ("failed", "check_attempt_outcome_failed")),
    (_expired(feed_status="held_probe_error", check_attempt_outcome="ok"), ("failed", "held_row_outcome_ok_ignored")),
    (_expired(), ("stale", "claim_expired")),
    (_av(check_attempt_outcome="ok"), ("ok", None)),
    (_av(check_attempt_outcome="failed"), ("failed", "check_attempt_outcome_failed")),
])
def test_precedence_held_and_expired_never_publish_ok(row, expected):
    r = check_receipt_fields(row, NOW)
    assert (r["stock_check_outcome"], r["stock_check_outcome_reason"]) == expected


# ---- P95 B1 (Gauge NO-GO #1826): raw collector receipt fields are inputs only, never published ----------------

B1_FIXTURES = ROOT / "tests" / "fixtures" / "p95_b1"
RAW_KEYS = ("check_request_id", "check_attempted_at", "check_attempt_outcome", cr.RAW_INPUTS_KEY,
            cr.BAKED_RECEIPT_KEY)
GAUGE_URL_ID = "https://x.example/?token=FAKE-NOT-A-SECRET"
GAUGE_THUNDER_ID = "thunder-compute-20261208T200003Z-12904032"


def _raw_key_hits(o, path=""):
    hits = []
    if isinstance(o, dict):
        for k, v in o.items():
            if k in RAW_KEYS:
                hits.append(f"{path}.{k}")
            hits += _raw_key_hits(v, f"{path}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            hits += _raw_key_hits(v, f"{path}[{i}]")
    return hits


def _url_id_hits(o, path=""):
    hits = []
    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(k, str) and k.endswith("_id") and isinstance(v, str) and ("http" in v or "://" in v):
                hits.append(f"{path}.{k}={v}")
            hits += _url_id_hits(v, f"{path}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            hits += _url_id_hits(v, f"{path}[{i}]")
    return hits


@pytest.fixture(scope="module")
def gauge_b1_repro(tmp_path_factory):
    """Gauge's two repro cases (review-p95-1208 RESULTS.md B1), run through the real importer and the feed bake:
    (a) Thunder Compute A100 / H100 SXM enriched rows carry check_attempt_outcome ok plus an id and attempt time, and
        the snapshot marks them held_probe_error; (b) Civo on-demand rows carry a URL-shaped check_request_id."""
    import importlib.util
    import shutil
    tmp = tmp_path_factory.mktemp("p95_b1")
    latest = tmp / "latest.json"
    shutil.copy(ROOT / "data" / "gpu_availability" / "latest.json", latest)
    spec = importlib.util.spec_from_file_location("imp_p95_b1", ROOT / "scripts" / "import_scout_availability.py")
    imp = importlib.util.module_from_spec(spec)
    saved_argv = list(sys.argv)
    mp = pytest.MonkeyPatch()
    try:
        sys.argv = ["import_scout_availability.py", str(B1_FIXTURES / "feed_enriched_v2_latest.json")]
        spec.loader.exec_module(imp)
        mp.setenv("LW_SCOUT_MANIFESTS", str(B1_FIXTURES / "latest_manifest.json"))
        mp.delenv("LW_SCOUT_AVAIL", raising=False)
        # The committed fixture snapshot is fixed in time, so its age must not depend on the live clock (or the job's
        # LW_AVAIL_NOW pin, which follows the live feed stamp): judge it at the moment Scout wrote it. Test-only; the
        # importer's 8h refusal is untouched (test_0330_import_refuses_old_snapshot covers it).
        clock = json.loads((B1_FIXTURES / "latest_manifest.json").read_text(encoding="utf-8"))["written_at"]
        mp.setenv("LW_AVAIL_NOW", clock)
        imp.OUT = latest
        imp.main()
    finally:
        sys.argv = saved_argv
    imported = json.loads(latest.read_text(encoding="utf-8"))

    sys.path.insert(0, str(ROOT / "scripts"))
    import generate_seo_pages as gen  # noqa: E402
    import gpu_calculator as gc  # noqa: E402
    from core import gpu_availability as ga
    from core.deals import apply_utc_z
    from core.provider_outage import apply_to_feed as apply_outages
    from core.stock_read_state import apply_to_feed
    mp.setattr(ga, "PATH", latest)
    mp.setattr(ga, "_CACHE", None)
    deals = json.loads((ROOT / "deals.json").read_text(encoding="utf-8"))["deals"]
    prev = json.loads(gc.API_PATH.read_text(encoding="utf-8"))
    # receipt-expiry-1214: build and stamp this fixed-in-time fixture at the moment Scout wrote it (the fixture clock),
    # as the importer above already is. It used the committed feed's stamp, which moves with every publish: once the
    # receipt judges claim expiry at the publish stamp (stock_age.claim_expired), the fixture's Dec 8 Civo claims read
    # stale in the baked feed while the tool rows, judged at the fixture clock, read ok.
    payload = gc.build_payload(gen, deals, clock)
    before_strip = json.dumps(payload)
    gc._finalize_feed_updated_at(payload, None, clock, rows_at=lambda s: gc.build_payload(gen, deals, clock))
    payload["feed_updated_at"] = clock
    apply_utc_z(payload)
    apply_to_feed(payload)
    apply_outages(payload)
    cr.strip_raw_collector_fields(payload)  # the publish step of gpu_calculator.write()
    mp.undo()
    ga._CACHE = None
    return {"clock": clock, "imported": imported, "payload": payload, "private_inputs_before_strip": "_p95_collector_inputs" in before_strip}


def _rates(payload, vendor, gpu=None, tier="On-demand"):
    return [r for r in payload["rates"] if r["advertiser"] == vendor and r["tier"] == tier and (gpu is None or r["gpu"] == gpu)]


def test_b1_importer_keeps_raw_collector_fields_in_its_input_file(gauge_b1_repro):
    rows = gauge_b1_repro["imported"]["rows"]
    thunder = [r for r in rows if r.get("vendor") == "Thunder Compute" and r.get("gpu") in ("A100", "H100 SXM")
               and r.get("region") == "all"]
    assert len(thunder) == 2
    for r in thunder:  # the engine input file keeps the raw values; it is not served on the site
        assert r["feed_status"] == "held_probe_error" and r["check_attempt_outcome"] == "ok"
        assert r["check_request_id"] == GAUGE_THUNDER_ID
    assert any(r.get("check_request_id") == GAUGE_URL_ID for r in rows if r.get("vendor") == "Civo")
    assert gauge_b1_repro["private_inputs_before_strip"]  # build_rates carried them privately into the bake


def test_b1_repro_a_held_thunder_row_with_collector_ok_publishes_failed_and_no_raw_ok(gauge_b1_repro):
    payload = gauge_b1_repro["payload"]
    rows = _rates(payload, "Thunder Compute", "A100") + _rates(payload, "Thunder Compute", "H100 SXM")
    assert len(rows) == 2
    for r in rows:
        assert (r["stock_check_outcome"], r["stock_check_outcome_reason"]) == ("failed", "held_row_outcome_ok_ignored")
        assert r["stock_check_request_id"] == GAUGE_THUNDER_ID
        assert (r["stock_check_at"], r["stock_check_at_basis"]) == ("2026-12-08T20:00:03Z", "collector_attempted_at")
        assert _raw_key_hits(r) == []


def test_b1_repro_b_url_shaped_id_is_null_malformed_and_never_published(gauge_b1_repro):
    payload = gauge_b1_repro["payload"]
    rows = _rates(payload, "Civo")
    assert rows
    for r in rows:
        assert r["stock_check_request_id"] is None
        assert r["stock_check_request_id_null_reason"] == "receipt_malformed"
    assert GAUGE_URL_ID not in json.dumps(payload)
    assert "FAKE-NOT-A-SECRET" not in json.dumps(payload)


def test_b1_published_feed_and_outages_carry_no_raw_collector_keys(gauge_b1_repro):
    payload = gauge_b1_repro["payload"]
    assert _raw_key_hits(payload) == []
    assert _url_id_hits(payload) == []


@pytest.mark.parametrize("tool", ["compare_gpu_prices", "find_available_gpus"])
@pytest.mark.parametrize("mode", ["full", "brief"])
@pytest.mark.parametrize("gpu", ["A100", "H100"])
def test_b1_tool_rows_match_feed_receipt_and_carry_no_raw_keys(gauge_b1_repro, tool, mode, gpu, monkeypatch):
    from core import deals
    payload = gauge_b1_repro["payload"]
    now = datetime.fromisoformat(gauge_b1_repro["clock"].replace("Z", "+00:00"))  # the fixture clock, not the live feed stamp
    if tool == "compare_gpu_prices":
        res = deals.compare_gpu_prices(payload, gpu, limit=25, now=now, on_demand_only=False, include_reserved=True)
    else:
        res = deals.find_available_gpus(payload, gpu, gpus=1, limit=25, on_demand_only=False, now=now)
    out = contract.finalize(tool, res, mode)
    assert _raw_key_hits(out) == []
    assert _url_id_hits(out) == []
    assert GAUGE_URL_ID not in json.dumps(out)
    if mode == "brief":
        return
    feed = {(r["advertiser"], r["gpu"], r["tier"], r["vram_gb"]): r for r in payload["rates"]}
    seen = 0
    lists = [out.get("results") or []] + [out.get(b) or [] for b in ("available", "sold_out", "unknown")]
    for rows in lists:
        for x in rows:
            key = (x.get("advertiser") or x.get("vendor"), x.get("gpu"), x.get("tier"), x.get("vram_gb"))
            m = feed.get(key)
            if m is None or not (("Thunder" in key[0]) or key[0] == "Civo"):
                continue
            seen += 1
            for k in FEED_KEYS:
                assert x.get(k) == m.get(k), (key, k, x.get(k), m.get(k))
    assert seen


def _published_files():
    skip = {".git", "__pycache__", ".pytest_cache", "build", "dist", "tests", "core", "scripts", "docs", "node_modules"}
    exts = {".json", ".html", ".js", ".xml", ".txt", ".csv", ".svg"}
    for p in ROOT.rglob("*"):
        rel = p.relative_to(ROOT)
        if not p.is_file() or p.suffix not in exts or set(rel.parts) & skip:
            continue
        if rel.parts[:2] in (("data", "gpu_availability"), ("data", "gpu_pricing")):
            continue  # the engine's input file, removed from the site at deploy
        yield p


def test_b1_every_published_output_in_the_tree_has_no_raw_collector_keys_or_url_ids():
    raw_pat = re.compile(r'(?<![a-z_])(check_request_id|check_attempted_at|check_attempt_outcome|_p95_collector_inputs|_p95_baked_receipt)\b')
    raw, urls, n = [], [], 0
    for p in _published_files():
        n += 1
        text = p.read_text(encoding="utf-8", errors="replace")
        if p.suffix == ".json":
            try:
                d = json.loads(text)
            except ValueError:
                d = None
            if d is not None:
                raw += [f"{p.relative_to(ROOT)}{h}" for h in _raw_key_hits(d)]
                urls += [f"{p.relative_to(ROOT)}{h}" for h in _url_id_hits(d)]
                continue
        # Text/HTML: a raw key counts only where it is used as data (a JSON key or an attribute), not where the
        # changelog or the API docs describe the collector's input fields in prose or <code>.
        for m in raw_pat.finditer(text):
            after = text[m.end():m.end() + 3]
            if re.match(r'"?\s*[:=]', after):
                raw.append(f"{p.relative_to(ROOT)}: {m.group(1)}")
    assert n > 100
    assert raw == [], raw
    assert urls == [], urls


# ---- P95 N1: collector ok on a vendor with no stock signal -----------------------------------------------------

def test_n1_collector_ok_on_no_stock_signal_vendor_is_ok_with_distinct_reason():
    nosig = {"in_stock": None, "checked_at": OLD, "source": "https://v.example/p",
             "note": "Vendor publishes no stock signal; unknown, not sold out."}
    without = check_receipt_fields({"availability": dict(nosig)}, NOW)
    assert (without["stock_check_outcome"], without["stock_check_outcome_reason"]) == ("unknown", "no_stock_signal")
    with_ok = check_receipt_fields({"availability": {**nosig, "check_attempt_outcome": "ok"}}, NOW)
    assert (with_ok["stock_check_outcome"], with_ok["stock_check_outcome_reason"]) == ("ok", "attempt_ok_no_stock_signal")
    with_failed = check_receipt_fields({"availability": {**nosig, "check_attempt_outcome": "failed"}}, NOW)
    assert (with_failed["stock_check_outcome"], with_failed["stock_check_outcome_reason"]) == ("failed", "check_attempt_outcome_failed")


# ---- baked plain-ok receipt re-derived without the raw collector inputs (scout-data eac3742ab) ---------------------

def _unconfirmed_two_reads_row(**extra):
    """Oblivus/Verda shape from scout-data eac3742ab: the collector attempt was ok, but the claim is no_source
    (unconfirmed_two_reads) and a last-known value is kept."""
    row = {
        "advertiser": "Oblivus", "gpu": "H100 PCIe", "tier": "On-demand", "vram_gb": 80,
        "availability": {"status": "unknown", "in_stock": None, "checked_at": "2026-12-09T18:51:43Z",
                         "availability_reason": "no_source", "availability_reason_detail": "unconfirmed_two_reads",
                         "last_known_in_stock": False, "last_known_at": "2026-12-09T18:51:43Z", "max_age_hours": 8.0},
    }
    row.update(extra)
    return row


def test_baked_plain_ok_receipt_survives_rederivation_without_raw_collector_inputs():
    now = "2026-12-09T19:06:42Z"
    raw = _unconfirmed_two_reads_row(check_attempt_outcome="ok", check_request_id="oblivus-20261209T185143Z-1894b3f4",
                                     check_attempted_at="2026-12-09T18:51:43Z")
    baked = cr.check_receipt_fields(raw, now)
    assert (baked["stock_check_outcome"], baked["stock_check_outcome_reason"]) == ("ok", None)
    # the published row keeps only the baked stock_check_* receipt; the raw collector inputs are stripped
    published = _unconfirmed_two_reads_row(**baked)
    assert (published["stock_check_outcome"], published["stock_check_outcome_reason"]) == ("ok", None)
    again = cr.check_receipt_fields(published, now)
    assert again == baked, (again, baked)  # idempotent: a re-bake / tool row reads the same receipt
    # a tool row that remembers the feed rate's receipt privately (_p95_baked_receipt) agrees too
    tool_row = cr.attach_baked_receipt(_unconfirmed_two_reads_row(), published)
    assert cr.check_receipt_fields(tool_row, now) == baked


def test_baked_plain_ok_receipt_does_not_override_a_held_row():
    held = _unconfirmed_two_reads_row(feed_status="held_probe_error", stock_check_outcome="ok",
                                      stock_check_outcome_reason=None)
    r = cr.check_receipt_fields(held, "2026-12-09T19:20:00Z")
    assert r["stock_check_outcome"] == "failed"
