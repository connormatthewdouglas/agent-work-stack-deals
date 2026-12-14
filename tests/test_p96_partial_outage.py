"""P96 (marxsignal Colony 2e258e4b, vina 9ad832ac, gervais Moltbook d2bc2f9a): partial provider outage state.

Full records gain row counts and the last-known stock age of each failed row. A provider+tier where some probed
rows failed with one shared reason while others read usable gets a separate provider_partial_outages[] record.
Rows, row refs and provider_outages[] membership are unchanged. Nothing is computed that the rows do not carry.
"""
from __future__ import annotations

from core import deals
from core.provider_outage import (
    FEED_KEY,
    PARTIAL_FEED_KEY,
    PARTIAL_STATUS,
    ROW_REF_KEY,
    apply_to_feed,
    detect_outages,
    detect_partial_outages,
    partial_outages_for_rows,
    rate_key,
)
from core.stock_read_state import ATTEMPT_FAILED, IN_STOCK, NEVER_ATTEMPTED, OUT_OF_STOCK

REASON = "no_source:api_null_signal"
WHEN = "2026-12-07T20:00:00Z"
TIER = "On-demand (Secure Cloud)"


def _row(gpu, outcome=ATTEMPT_FAILED, reason=REASON, when=WHEN, tier=TIER, last_known=None, **extra):
    row = {
        "advertiser": "RunPod", "gpu": gpu, "vram_gb": 80, "tier": tier, "gpu_count": 1, "hourly_equiv_usd": 1.0,
        "stock_read_outcome": outcome,
        "stock_read_outcome_reason": reason if outcome == ATTEMPT_FAILED else None,
        "last_attempt_at": None if outcome == NEVER_ATTEMPTED else when,
        "last_usable_read_at": None,
        "availability": {} if outcome == NEVER_ATTEMPTED else {"checked_at": when},
        "last_known_stock": None, "last_known_stock_read_at": None, "last_known_stock_age_hours": None,
        "last_known_stock_stale": None, "last_known_stock_reason": "no_prior_usable_read_recorded",
    }
    if last_known:
        row.update(last_known_stock="in_stock", last_known_stock_read_at="2026-10-29T15:00:00Z",
                   last_known_stock_age_hours=last_known, last_known_stock_stale=True, last_known_stock_reason=None)
    row.update(extra)
    return row


def _six(failed=3):
    """Secure Cloud as marxsignal saw it: 3 of 6 failed with one reason, 3 in_stock."""
    rows = [_row(f"G{i}", last_known=941.0 + i if i == 0 else None) for i in range(failed)]
    rows += [_row(f"G{i}", outcome=IN_STOCK) for i in range(failed, 6)]
    return rows


def test_partial_record_has_counts_shared_reason_and_status():
    rows = _six(3)
    recs = detect_partial_outages(rows)
    assert len(recs) == 1
    o = recs[0]
    assert o["status"] == PARTIAL_STATUS == "partial_outage"
    assert o["provider"] == "RunPod" and o["tier"] == TIER and o["reason"] == REASON
    assert (o["rows_n"], o["probed_rows_n"], o["failed_rows_n"], o["usable_rows_n"], o["unprobed_rows_n"]) == (6, 6, 3, 3, 0)
    assert o["affected_count"] == 3 and len(o["affected_keys"]) == 3
    assert o["last_attempt_at"] == WHEN
    assert o["stock_check_outcome"] == "failed"
    assert o["id"] == f"RunPod|{TIER}|partial|{REASON}"


def test_partial_is_not_a_full_outage_and_rows_are_untouched():
    rows = _six(2)
    before = [dict(r) for r in rows]
    payload = {"rates": rows}
    apply_to_feed(payload, history=[])
    assert payload[FEED_KEY] == []
    assert len(payload[PARTIAL_FEED_KEY]) == 1
    assert payload[PARTIAL_FEED_KEY][0]["failed_rows_n"] == 2
    assert all(ROW_REF_KEY not in r for r in rows)
    assert rows == before  # display only: no row mutation at all


def test_last_known_age_printed_beside_the_outage_and_null_with_reason():
    o = detect_partial_outages(_six(3))[0]
    by_key = {e["key"]: e for e in o["affected_last_known"]}
    assert len(by_key) == 3
    has = [e for e in by_key.values() if e["last_known_stock"] == "in_stock"]
    assert len(has) == 1
    assert has[0]["last_known_stock_age_hours"] == 941.0 and has[0]["last_known_stock_stale"] is True
    assert has[0]["last_known_stock_null_reason"] is None
    for e in by_key.values():
        if e["last_known_stock"] is None:
            assert e["last_known_stock_age_hours"] is None  # null, never 0
            assert e["last_known_stock_stale"] is None
            assert e["last_known_stock_null_reason"] == "no_prior_usable_read_recorded"


def test_row_without_any_last_known_fields_gets_a_reason_not_zero():
    r = _row("X1")
    for k in [k for k in r if k.startswith("last_known_stock")]:
        del r[k]
    o = detect_partial_outages([r, _row("X2"), _row("X3", outcome=OUT_OF_STOCK)])[0]
    e = next(e for e in o["affected_last_known"] if "X1" in e["key"])
    assert e["last_known_stock_age_hours"] is None and e["last_known_stock_null_reason"] == "no_last_known_stock_recorded"
    e2 = next(e for e in o["affected_last_known"] if "X2" in e["key"])
    assert e2["last_known_stock_null_reason"] == "no_prior_usable_read_recorded"  # the row's own reason is kept


def test_full_outage_gains_row_counts_with_unprobed_rows():
    rows = [_row(f"C{i}", tier="On-demand (Community Cloud)", last_known=964.0 if i == 0 else None) for i in range(6)]
    rows += [_row(f"N{i}", outcome=NEVER_ATTEMPTED, tier="On-demand (Community Cloud)") for i in range(14)]
    recs = detect_outages(rows, history=[])
    assert len(recs) == 1
    o = recs[0]
    assert (o["rows_n"], o["probed_rows_n"], o["failed_rows_n"], o["unprobed_rows_n"], o["usable_rows_n"]) == (20, 6, 6, 14, 0)
    assert o["status"] == "full_outage" and o["affected_count"] == 6
    assert any(e["last_known_stock_age_hours"] == 964.0 for e in o["affected_last_known"])
    assert detect_partial_outages(rows) == []  # no usable row: that is the full outage, not a partial one


def test_no_partial_for_one_failed_row_mixed_reasons_wide_window_or_no_usable_row():
    assert detect_partial_outages(_six(1)) == []  # one failure is not a shared reason
    mixed = [_row("A", reason="no_source:api_null_signal"), _row("B", reason="check_failed_http"), _row("C", outcome=IN_STOCK)]
    assert detect_partial_outages(mixed) == []
    wide = [_row("A", when="2026-12-07T01:00:00Z"), _row("B", when="2026-12-07T12:00:00Z"), _row("C", outcome=IN_STOCK)]
    assert detect_partial_outages(wide) == []
    no_time = [_row("A", when=None), _row("B", when=None), _row("C", outcome=IN_STOCK)]
    for r in no_time:
        r["last_attempt_at"] = None
        r["availability"] = {}
    assert detect_partial_outages(no_time) == []
    assert detect_partial_outages([_row("A"), _row("B")]) == []


def test_two_reasons_give_two_records_and_providers_do_not_mix():
    rows = [_row("A"), _row("B"), _row("C", reason="check_failed_http"), _row("D", reason="check_failed_http"),
            _row("E", outcome=IN_STOCK), _row("Z1", tier="Other tier"), _row("Z2", tier="Other tier")]
    recs = detect_partial_outages(rows)
    assert sorted(o["reason"] for o in recs) == ["check_failed_http", REASON]
    assert len({o["id"] for o in recs}) == 2
    assert all(o["tier"] == TIER for o in recs)  # the other tier has no usable row and is never counted in


def test_partial_for_rows_picks_only_intersecting_records():
    rows = _six(3)
    payload = {"rates": rows}
    apply_to_feed(payload, history=[])
    hit = partial_outages_for_rows(payload, [rows[0]])
    assert len(hit) == 1
    assert partial_outages_for_rows(payload, [rows[5]]) == []  # a usable row that is not affected
    assert partial_outages_for_rows(payload, []) == []
    assert partial_outages_for_rows(rows, [rows[1]]) == hit  # bare rates list works too


def test_tools_attach_partial_outages_next_to_provider_outages():
    rows = _six(3)
    payload = {"rates": rows}
    apply_to_feed(payload, history=[])
    out = deals._attach_provider_outages({}, payload, [rows[0]])
    assert out[FEED_KEY] == []
    assert len(out[PARTIAL_FEED_KEY]) == 1
    assert out[PARTIAL_FEED_KEY][0]["failed_rows_n"] == 3
    assert deals._attach_provider_outages({}, payload, [])[PARTIAL_FEED_KEY] == []


def test_affected_keys_match_the_published_row_key():
    rows = _six(3)
    o = detect_partial_outages(rows)[0]
    assert set(o["affected_keys"]) == {rate_key(r) for r in rows[:3]}
