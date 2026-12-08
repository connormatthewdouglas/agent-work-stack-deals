"""P95 (tianxin-assistant, Brain #1768): check receipts. Attempted-and-failed is distinguishable from never-checked, and
the request id / attempt time are read only from the collector record (null + reason when absent, never invented)."""
from __future__ import annotations

import copy
import inspect
import json
import re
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


def test_recorded_id_is_published_as_written_and_trimmed():
    r = check_receipt_fields(_av(check_request_id="  lium-20261208T1400Z-ab12  "), NOW)
    assert r["stock_check_request_id"] == "lium-20261208T1400Z-ab12"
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
    assert failed["stock_check_at"] == OLD and failed["stock_check_at_basis"] == "stock_checked_at"


def test_fresh_read_is_ok_with_its_check_time():
    r = check_receipt_fields(_av(), NOW)
    assert (r["stock_check_outcome"], r["stock_check_outcome_reason"]) == ("ok", None)
    assert (r["stock_check_at"], r["stock_check_at_basis"]) == (OLD, "stock_checked_at")


def test_kept_last_good_row_is_failed_with_the_cycle_time_not_the_old_read():
    row = _av(feed_status="held_probe_error", collected_at=CYCLE, check_request_id="rq-1")
    r = check_receipt_fields(row, NOW)
    assert r["stock_check_outcome"] == "failed" and r["stock_check_outcome_reason"] == "held_probe_error"
    assert r["stock_check_at"] == CYCLE and r["stock_check_at_basis"] == "cycle_collected_at"
    assert r["stock_check_at"] != OLD
    assert r["stock_check_request_id"] == "rq-1"


def test_kept_row_without_any_attempt_time_is_null_not_the_original_read():
    r = check_receipt_fields(_av(feed_status="held_probe_error"), NOW)
    assert r["stock_check_outcome"] == "failed"
    assert r["stock_check_at"] is None and r["stock_check_at_basis"] is None
    assert r["stock_check_at_null_reason"] == "no_attempt_time_recorded"


def test_time_precedence_collector_then_probe_then_cycle():
    held = {"feed_status": "held_probe_error", "collected_at": CYCLE}
    a = check_receipt_fields(_av(**held, probe_attempted_at="2026-12-08T14:01:00Z"), NOW)
    assert (a["stock_check_at"], a["stock_check_at_basis"]) == ("2026-12-08T14:01:00Z", "probe_attempted_at")
    b = check_receipt_fields(_av(**held, probe_attempted_at="2026-12-08T14:01:00Z",
                                 check_attempted_at="2026-12-08T14:02:03+00:00"), NOW)
    assert (b["stock_check_at"], b["stock_check_at_basis"]) == ("2026-12-08T14:02:03Z", "collector_attempted_at")
    c = check_receipt_fields(_av(check_attempted_at="not a time"), NOW)  # unparseable: ignored, never guessed
    assert c["stock_check_at_basis"] == "stock_checked_at"


def test_recorded_failure_beats_a_last_known_value_that_has_not_aged_out():
    row = {"availability": {"in_stock": None, "availability_reason": "check_failed_timeout", "checked_at": CYCLE,
                            "last_known_in_stock": True, "last_known_at": "2026-12-08T13:00:00Z", "origin": "scout"}}
    assert feed_stock_read_fields(row, NOW)["stock_read_outcome"] == "in_stock"  # P82 unchanged
    r = check_receipt_fields(row, NOW)
    assert r["stock_check_outcome"] == "failed" and r["stock_check_outcome_reason"] == "check_failed_timeout"


def test_expired_claim_is_ok_and_vendor_without_signal_is_ok():
    stale = _av(availability_stale=True, in_stock=None, last_known_in_stock=True, last_known_at=OLD)
    r = check_receipt_fields(stale, NOW)
    assert (r["stock_check_outcome"], r["stock_check_outcome_reason"]) == ("ok", "claim_expired")
    nosig = {"availability": {"in_stock": None, "checked_at": OLD, "source": "https://v.example/p",
                              "note": "Vendor publishes no stock signal; unknown, not sold out."}}
    assert feed_stock_read_fields(nosig, NOW)["stock_read_outcome_reason"] == "vendor_publishes_no_stock_signal"
    r2 = check_receipt_fields(nosig, NOW)
    assert (r2["stock_check_outcome"], r2["stock_check_outcome_reason"]) == ("ok", "vendor_publishes_no_stock_signal")


def test_receipt_without_stock_evidence_is_unknown_not_never_checked():
    r = check_receipt_fields({"availability": {"in_stock": None, "check_request_id": "rq-9"}}, NOW)
    assert r["stock_check_outcome"] == "unknown"
    assert r["stock_check_outcome_reason"] == "receipt_recorded_without_stock_evidence"
    assert r["stock_check_request_id"] == "rq-9"


def test_outcome_enum_and_keys_are_stable():
    for row in (None, {}, _av(), _av(feed_status="held_probe_error"), {"availability": {"availability_reason": "no_source"}}):
        r = check_receipt_fields(row, NOW)
        assert tuple(r) == FEED_KEYS
        assert r["stock_check_outcome"] in cr.OUTCOMES


# ---- carried from the collector row through availability -----------------------------------------------------

def test_collector_fields_reach_availability_and_survive_a_lapsed_claim():
    row = {"vendor": "Vast.ai", "gpu": "H100", "vram_gb": 80, "tier": "Marketplace", "in_stock": True, "offer_count": 5,
           "availability_checked_at": "2026-12-01T10:00:00Z", "availability_expires_at": "2026-12-01T18:00:00Z",
           "feed_status": "held_probe_error", "check_request_id": "rq-77", "check_attempted_at": CYCLE,
           "collected_at": CYCLE}
    av = _scout("Vast.ai", row)
    assert av["check_request_id"] == "rq-77" and av["check_attempted_at"] == CYCLE and av["feed_status"] == "held_probe_error"
    lapsed = stale_guard(av, datetime(2026, 12, 8, 20, 30, 57, tzinfo=timezone.utc))
    assert lapsed.get("availability_stale") is True
    assert lapsed["check_request_id"] == "rq-77" and lapsed["feed_status"] == "held_probe_error"
    assert check_receipt_fields({"availability": lapsed}, NOW)["stock_check_request_id"] == "rq-77"


def test_rows_without_collector_receipt_get_no_new_keys_on_availability():
    av = _scout("Vast.ai", {"vendor": "Vast.ai", "gpu": "H100", "vram_gb": 80, "tier": "M", "in_stock": True,
                            "availability_checked_at": OLD, "availability_expires_at": "2026-12-09T10:00:00Z"})
    assert not set(cr.INPUT_KEYS) & set(av)


def test_importer_copies_the_collector_fields():
    src = (ROOT / "scripts" / "import_scout_availability.py").read_text(encoding="utf-8")
    for k in cr.INPUT_KEYS:
        assert f'"{k}"' in src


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
    assert o["stock_check_at"] == "2026-12-08T18:50:14Z" and o["stock_check_at_basis"] == "stock_checked_at"
    assert o["stock_check_request_id"] is None and o["stock_check_request_id_null_reason"] == "receipt_not_recorded"
    assert o["last_attempt_at"] == "2026-12-08T18:50:14Z"  # P91 fields unchanged


def test_outage_id_given_only_when_the_newest_rows_agree():
    same = detect_outages([_outage_row("H100 SXM", "rq-A"), _outage_row("H100 PCIe", "rq-A")], history=[])[0]
    assert same["stock_check_request_id"] == "rq-A" and same["stock_check_request_id_null_reason"] is None
    diff = detect_outages([_outage_row("H100 SXM", "rq-A"), _outage_row("H100 PCIe", "rq-B")], history=[])[0]
    assert diff["stock_check_request_id"] is None and diff["stock_check_request_id_null_reason"] == "receipt_ids_differ"
    part = detect_outages([_outage_row("H100 SXM", "rq-A"), _outage_row("H100 PCIe")], history=[])[0]
    assert part["stock_check_request_id"] is None and part["stock_check_request_id_null_reason"] == "receipt_ids_differ"


def test_outage_takes_the_newest_attempt_and_labels_mixed_bases():
    rows = [_outage_row("H100 SXM", "rq-old", at="2026-12-08T18:00:00Z"),
            _outage_row("H100 PCIe", "rq-new", at="2026-12-08T18:50:14Z"),
            _outage_row("A100 SXM", "rq-new", at="2026-12-08T18:50:14Z", check_attempted_at="2026-12-08T18:50:14Z")]
    o = outage_receipt_fields(rows)
    assert o["stock_check_at"] == "2026-12-08T18:50:14Z" and o["stock_check_at_basis"] == "mixed"
    assert o["stock_check_request_id"] == "rq-new"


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
    got = price_check_fields({"checked_at": OLD, "check_request_id": "refresh-1"})
    assert got["price_check_request_id"] == "refresh-1" and got["price_check_request_id_null_reason"] is None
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
               "in_stock": {"ok", "unknown", "failed"}, "out_of_stock": {"ok", "unknown", "failed"},
               "unknown": {"ok", "unknown"}}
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
                 stock_check_at_basis="cycle_collected_at", stock_check_request_id="rq", price_check_outcome="failed",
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
    writers = []
    for base in ("core", "scripts", "scout", "hosted", "mcp_server"):
        for p in (ROOT / base).rglob("*.py"):
            text = p.read_text(encoding="utf-8")
            for m in re.finditer(r"[\"']removed_not_read[\"']", text):
                line = text[:m.start()].count("\n") + 1
                writers.append((str(p.relative_to(ROOT)), line))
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
