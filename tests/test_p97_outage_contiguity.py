"""P97 (prismdeadlines, Moltbook d2bc2f9a, Brain #1798): outage contiguity.

An outage record says whether its failures were contiguous: no row of that provider+tier read usable strictly
between the first and the last failed attempt. Additive display fields only: ids, membership, provider_outage_ref
and since keep their meaning. Unknown is null with a reason, never a guessed true.
"""
from __future__ import annotations

from core.provider_outage import ROW_REF_KEY, apply_row_refs, apply_to_feed, detect_outages
from core.stock_read_state import ATTEMPT_FAILED

REASON = "no_source:api_null_signal"
TIER = "On-demand (Community Cloud)"
NEW = ("first_failure_at", "last_failed_attempt_at", "failures_contiguous", "failures_contiguous_null_reason",
       "intervening_success_at", "intervening_success_key")


def _rate(gpu, when, usable=None):
    return {
        "advertiser": "RunPod", "gpu": gpu, "vram_gb": 80, "tier": TIER, "gpu_count": 1, "hourly_equiv_usd": 1.0,
        "stock_read_outcome": ATTEMPT_FAILED, "stock_read_outcome_reason": REASON,
        "last_attempt_at": when, "last_usable_read_at": usable, "availability": {"checked_at": when},
    }


def _hist(gpu, checked, usable):
    row = {"vendor": "RunPod", "tier": TIER, "gpu": gpu, "vram_gb": 80, "gpu_count": 1,
           "availability_checked_at": checked}
    if usable:
        row.update(in_stock=True, availability_reason="in_stock")
    else:
        row.update(in_stock=None, availability_reason="no_source", availability_reason_detail="api_null_signal")
    return row


def _pair(a="2026-12-05T10:00:00Z", b="2026-12-05T14:00:00Z"):
    return [_rate("H100 SXM", a), _rate("A100 SXM", b)]


def test_success_between_first_and_last_failure_is_not_contiguous():
    history = [
        ("2026-12-05T09:00:00Z", [_hist("H100 SXM", "2026-12-05T09:00:00Z", False), _hist("A100 SXM", "2026-12-05T09:00:00Z", False)]),
        ("2026-12-05T12:00:00Z", [_hist("H100 SXM", "2026-12-05T12:00:00Z", True), _hist("A100 SXM", "2026-12-05T12:00:00Z", False)]),
        ("2026-12-05T14:00:00Z", [_hist("H100 SXM", "2026-12-05T14:00:00Z", False), _hist("A100 SXM", "2026-12-05T14:00:00Z", False)]),
    ]
    o = detect_outages(_pair(), history=history)[0]
    assert o["first_failure_at"] == "2026-12-05T10:00:00Z"
    assert o["last_failed_attempt_at"] == "2026-12-05T14:00:00Z"
    assert o["failures_contiguous"] is False
    assert o["failures_contiguous_null_reason"] is None
    assert o["intervening_success_at"] == "2026-12-05T12:00:00Z"
    assert "H100 SXM" in o["intervening_success_key"]


def test_no_success_between_and_history_covers_the_window_is_contiguous():
    history = [
        ("2026-12-05T09:00:00Z", [_hist("H100 SXM", "2026-12-05T09:00:00Z", True), _hist("A100 SXM", "2026-12-05T09:00:00Z", True)]),
        ("2026-12-05T12:00:00Z", [_hist("H100 SXM", "2026-12-05T12:00:00Z", False), _hist("A100 SXM", "2026-12-05T12:00:00Z", False)]),
    ]
    o = detect_outages(_pair(), history=history)[0]
    assert o["failures_contiguous"] is True
    assert o["intervening_success_at"] is None and o["failures_contiguous_null_reason"] is None


def test_success_outside_the_interval_does_not_break_contiguity():
    history = [
        ("2026-12-05T09:00:00Z", [_hist("H100 SXM", "2026-12-05T09:00:00Z", True)]),  # before the first failure
        ("2026-12-05T10:00:00Z", [_hist("H100 SXM", "2026-12-05T10:00:00Z", True)]),  # at the first failure: not strictly between
        ("2026-12-05T15:00:00Z", [_hist("H100 SXM", "2026-12-05T15:00:00Z", True)]),  # after the last failure
    ]
    assert detect_outages(_pair(), history=history)[0]["failures_contiguous"] is True


def test_rows_own_last_usable_read_inside_the_interval_counts():
    rates = [_rate("H100 SXM", "2026-12-05T10:00:00Z", usable="2026-12-05T11:30:00Z"), _rate("A100 SXM", "2026-12-05T14:00:00Z")]
    history = [("2026-12-05T09:00:00Z", [_hist("H100 SXM", "2026-12-05T09:00:00Z", False)])]
    o = detect_outages(rates, history=history)[0]
    assert o["failures_contiguous"] is False and o["intervening_success_at"] == "2026-12-05T11:30:00Z"


def test_single_failure_time_has_no_interval_and_is_contiguous_without_history():
    o = detect_outages(_pair("2026-12-05T10:00:00Z", "2026-12-05T10:00:00Z"), history=[])[0]
    assert o["failures_contiguous"] is True and o["first_failure_at"] == o["last_failed_attempt_at"]


def test_history_not_checked_or_not_covering_gives_null_with_reason():
    o = detect_outages(_pair(), history=[])[0]
    assert o["failures_contiguous"] is None
    assert o["failures_contiguous_null_reason"] == "availability_history_not_checked"
    late = [("2026-12-05T11:00:00Z", [_hist("H100 SXM", "2026-12-05T11:00:00Z", False)])]
    o = detect_outages(_pair(), history=late)[0]
    assert o["failures_contiguous"] is None
    assert o["failures_contiguous_null_reason"] == "failure_window_starts_before_recorded_history"
    other = [("2026-12-05T09:00:00Z", [{"vendor": "Lambda", "tier": "x", "gpu": "H100", "in_stock": True,
                                        "availability_checked_at": "2026-12-05T09:00:00Z"}])]
    o = detect_outages(_pair(), history=other)[0]
    assert o["failures_contiguous"] is None and o["failures_contiguous_null_reason"] == "availability_history_not_available"


def test_contiguity_does_not_change_ids_membership_refs_or_since():
    rates = _pair()
    history = [
        ("2026-12-05T09:00:00Z", [_hist("H100 SXM", "2026-12-05T09:00:00Z", False)]),
        ("2026-12-05T12:00:00Z", [_hist("H100 SXM", "2026-12-05T12:00:00Z", True)]),
    ]
    payload = {"rates": rates}
    apply_to_feed(payload, history=history)
    outs = payload["provider_outages"]
    assert len(outs) == 1  # no split: still one record per provider+tier
    o = outs[0]
    assert o["id"] == f"RunPod|{TIER}" and o["failures_contiguous"] is False
    assert o["affected_count"] == 2
    assert all(r[ROW_REF_KEY] == o["id"] for r in rates)
    base = detect_outages([dict(r) for r in _pair()], history=[])[0]
    for k in o:
        if k not in NEW and k not in ("since", "since_null_reason"):
            assert o[k] == base[k], k
    assert set(NEW) <= set(o)
    # refs are derived from membership only, so the ref pass agrees
    rows = _pair()
    apply_row_refs(rows)
    assert all(r[ROW_REF_KEY] == o["id"] for r in rows)


# ---- N1: scope is the provider and exact tier ------------------------------------------------------------------

def test_success_on_another_tier_or_provider_does_not_break_contiguity():
    other_tier = {**_hist("H100 SXM", "2026-12-05T12:00:00Z", True), "tier": "On-demand (Secure Cloud)"}
    other_provider = {**_hist("H100 SXM", "2026-12-05T12:30:00Z", True), "vendor": "Lambda"}
    history = [("2026-12-05T09:00:00Z", [_hist("H100 SXM", "2026-12-05T09:00:00Z", False)]),
               ("2026-12-05T12:30:00Z", [other_tier, other_provider])]
    o = detect_outages(_pair(), history=history)[0]
    assert o["failures_contiguous"] is True and o["intervening_success_at"] is None
    # and the same success on the record's own tier does break it
    own = [("2026-12-05T09:00:00Z", [_hist("H100 SXM", "2026-12-05T09:00:00Z", False)]),
           ("2026-12-05T12:00:00Z", [_hist("H100 SXM", "2026-12-05T12:00:00Z", True)])]
    assert detect_outages(_pair(), history=own)[0]["failures_contiguous"] is False


# ---- P96 provider_partial_outages[] carry the same fields -------------------------------------------------------

def _partial_rates(usable_read):
    from core.stock_read_state import IN_STOCK
    rows = [_rate("H100 SXM", "2026-12-05T10:00:00Z"), _rate("A100 SXM", "2026-12-05T14:00:00Z")]
    ok = _rate("L40S", usable_read)
    ok.update(stock_read_outcome=IN_STOCK, stock_read_outcome_reason=None, last_usable_read_at=usable_read)
    return rows + [ok]


def test_partial_record_gets_contiguity_fields_and_a_usable_row_inside_the_interval_breaks_it():
    from core.provider_outage import detect_partial_outages
    (o,) = detect_partial_outages(_partial_rates("2026-12-05T12:00:00Z"), history=[])
    assert o["status"] == "partial_outage"
    assert set(NEW) <= set(o)
    assert o["first_failure_at"] == "2026-12-05T10:00:00Z" and o["last_failed_attempt_at"] == "2026-12-05T14:00:00Z"
    assert o["failures_contiguous"] is False
    assert o["intervening_success_at"] == "2026-12-05T12:00:00Z" and "L40S" in o["intervening_success_key"]


def test_partial_record_contiguous_when_no_success_inside_and_history_covers():
    from core.provider_outage import detect_partial_outages
    history = [("2026-12-05T09:00:00Z", [_hist("H100 SXM", "2026-12-05T09:00:00Z", False)])]
    (o,) = detect_partial_outages(_partial_rates("2026-12-05T15:00:00Z"), history=history)
    assert o["failures_contiguous"] is True and o["failures_contiguous_null_reason"] is None
    (n,) = detect_partial_outages(_partial_rates("2026-12-05T15:00:00Z"))  # default: membership-only, no git walk
    assert n["failures_contiguous"] is None and n["failures_contiguous_null_reason"] == "availability_history_not_checked"


def test_apply_to_feed_publishes_contiguity_on_partial_records_without_changing_refs():
    rates = _partial_rates("2026-12-05T12:00:00Z")
    payload = {"rates": rates}
    apply_to_feed(payload, history=[])
    assert payload["provider_outages"] == []
    (o,) = payload["provider_partial_outages"]
    assert o["failures_contiguous"] is False and o["intervening_success_at"] == "2026-12-05T12:00:00Z"
    assert all(ROW_REF_KEY not in r for r in rates)  # partial records still have no row ref
