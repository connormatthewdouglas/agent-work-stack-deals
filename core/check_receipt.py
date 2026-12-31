"""P95 (tianxin-assistant, ClawdChat 6631acc8, Brain #1768): a check receipt beside the stock read state.

"A check was attempted and failed" must be distinguishable from "never checked". Each rate in gpu-prices.json (and
each tool row, at the tool clock) carries:

  stock_check_outcome             ok | failed | never_checked | unknown
  stock_check_outcome_reason      null for a plain ok; otherwise why (the failure reason, never_checked reason, ...)
  stock_check_at                  UTC 'Z' time of that check, or null
  stock_check_at_basis            which collector or row stamp stock_check_at came from (null when stock_check_at is null)
  stock_check_at_null_reason      null when stock_check_at is given; otherwise never_checked or no_attempt_time_recorded
  stock_check_request_id          the collector's per-attempt request id, or null
  stock_check_request_id_null_reason
                                 null when an id is given; otherwise receipt_not_recorded (the collector record has no
                                 id), receipt_malformed (it has a value that is not a non-blank string), or never_checked

The same shape exists for the daily price check, as price_check_* (price_check_outcome, price_check_at,
price_check_at_basis, price_check_at_null_reason, price_check_request_id, price_check_request_id_null_reason), derived
from the vendor record: checked_at is the last successful check, last_failed_check_at (written by
scripts/refresh_gpu_prices.py when a re-read fails) is the newest failed one.

Nothing is invented. The request id and attempt time are read only from the collector record
(availability.check_request_id and availability.check_attempted_at, see docs/GPU-PRICES-FIELDS.md "P95"). Until the
collector writes them every id is null with receipt_not_recorded. generation_id identifies a publish, and machine_ids /
listing_ids identify offers; neither is an attempt id and neither is ever used as one. No value is ever 0.

The outcome mirrors stock_read_outcome (P82) so the two never disagree, with two additions: a kept last-good row
(feed_status held_probe_error) is a failed check even though its old in_stock is still shown, and a recorded failure
reason beats a last-known value that has not yet aged out. Display only. Ranking, TTLs and stale_guard do not read it.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone


OK = "ok"
FAILED = "failed"
NEVER_CHECKED = "never_checked"
UNKNOWN = "unknown"
STALE = "stale"
OUTCOMES = (OK, FAILED, STALE, NEVER_CHECKED, UNKNOWN)

FEED_KEYS = (
    "stock_check_outcome",
    "stock_check_outcome_reason",
    "stock_check_at",
    "stock_check_at_basis",
    "stock_check_at_null_reason",
    "stock_check_request_id",
    "stock_check_request_id_null_reason",
)

# Collector record fields the engine reads (on a data/gpu_availability/latest.json row and on availability).
ID_KEY = "check_request_id"
ATTEMPT_KEY = "check_attempted_at"
OUTCOME_KEY = "check_attempt_outcome"
HELD_PROBE_ERROR = "held_probe_error"
# Carried from the collector row onto availability and kept when a stock claim lapses (core.gpu_availability).
INPUT_KEYS = (ID_KEY, ATTEMPT_KEY, OUTCOME_KEY)

BASIS_COLLECTOR = "collector_attempted_at"
BASIS_PROBE = "probe_attempted_at"
BASIS_STOCK_CHECKED = "stock_checked_at"

NULL_NOT_RECORDED = "receipt_not_recorded"
NULL_MALFORMED = "receipt_malformed"
NULL_NEVER = "never_checked"
NULL_NO_TIME = "no_attempt_time_recorded"
NULL_INCONSISTENT = "receipt_ids_differ"
ROW_NOT_IN_RATES = "row_not_in_rates"
BASIS_MIXED = "mixed"

REASON_HELD = HELD_PROBE_ERROR
REASON_HELD_OK_IGNORED = "held_row_outcome_ok_ignored"
REASON_CLAIM_EXPIRED = "claim_expired"
REASON_LAST_KNOWN_KEPT = "current_read_unusable_last_known_kept"
REASON_NO_ATTEMPT = "no_stock_attempt_recorded"
REASON_RECEIPT_ONLY = "receipt_recorded_without_stock_evidence"
REASON_COLLECTOR_FAILED = "check_attempt_outcome_failed"
REASON_ATTEMPT_OUTCOME_MALFORMED = "attempt_outcome_malformed"
REASON_NO_STOCK_SIGNAL = "no_stock_signal"
REASON_ATTEMPT_OK_NO_SIGNAL = "attempt_ok_no_stock_signal"


def _z(raw) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    from .stock_age import _parse_ts  # lazy: stock_age -> data_age -> gpu -> gpu_availability imports this module
    ts = _parse_ts(raw)
    if ts is None:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# P95 B1 (Gauge NO-GO #1826): the raw collector receipt fields are receipt INPUTS only. They are never published.
# build_rates() attaches the collector inputs of the joined Scout row here, under a private key that the publish steps
# remove (strip_raw_collector_fields) once every receipt (rates and provider_outages) is computed.
RAW_INPUTS_KEY = "_p95_collector_inputs"


def _raw_inputs(src: dict) -> dict:
    ri = src.get(RAW_INPUTS_KEY)
    return ri if isinstance(ri, dict) else {}


def _record_value(src: dict | None, key: str):
    """The collector value from availability, else from the row itself, else from the private collector inputs that
    build_rates() attached (after the raw keys were stripped from availability). Does not touch price-row stamps."""
    from .stock_read_state import _availability
    if not isinstance(src, dict):
        return None
    av = _availability(src)
    if av.get(key) is not None:
        return av[key]
    if src.get(key) is not None:
        return src[key]
    return _raw_inputs(src).get(key)


def strip_raw_collector_fields(obj, _seen: set | None = None) -> None:
    """Remove the raw collector receipt fields (check_request_id, check_attempted_at, check_attempt_outcome) and the
    private inputs key from every dict in obj, recursively. Mutates obj. Call only after receipts are computed."""
    if isinstance(obj, (dict, list)):
        if _seen is None:
            _seen = set()
        if id(obj) in _seen:  # shared container already stripped
            return
        _seen.add(id(obj))
    if isinstance(obj, dict):
        for k in (*INPUT_KEYS, RAW_INPUTS_KEY, BAKED_RECEIPT_KEY):
            obj.pop(k, None)
        for v in obj.values():
            strip_raw_collector_fields(v, _seen)
    elif isinstance(obj, list):
        for v in obj:
            strip_raw_collector_fields(v, _seen)


# Scout's id format (collect_v2.new_check_request_id): <vendor-slug>-<YYYYMMDDTHHMMSSZ>-<8 lowercase hex>. The slug is
# lowercase letters, digits and hyphens, so an id can never carry a URL, a query string, a credential or whitespace.
REQUEST_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}$")


def request_id_fields(src: dict | None) -> tuple[str | None, str | None]:
    """(id, null_reason). A non-blank string is published as the collector wrote it. Anything else is null: a missing
    value is receipt_not_recorded; a wrong type, a blank string, or a bool/number (including 0) is receipt_malformed."""
    raw = _record_value(src, ID_KEY)
    if raw is None:
        # P95 B1: raw inputs are stripped from published rows; the baked receipt keeps the validated id (or its
        # receipt_malformed reason) for tool rows and outages built from the published feed.
        baked = _baked_receipt(src)
        if baked is not None:
            bid = baked.get("stock_check_request_id")
            if isinstance(bid, str) and REQUEST_ID_RE.fullmatch(bid):
                return bid, None
            if baked.get("stock_check_request_id_null_reason") == NULL_MALFORMED:
                return None, NULL_MALFORMED
        return None, NULL_NOT_RECORDED
    if isinstance(raw, str) and REQUEST_ID_RE.fullmatch(raw):
        return raw, None
    return None, NULL_MALFORMED


# P95 B1: a tool row built from a published feed rate keeps that rate's baked receipt under this private key, so the
# receipt can be recomputed at the tool clock with the collector inputs the published row no longer carries. The key
# is removed before the response is published (strip_raw_collector_fields).
BAKED_RECEIPT_KEY = "_p95_baked_receipt"


def attach_baked_receipt(item: dict, source: dict | None) -> dict:
    """Remember the baked stock receipt of the feed rate a tool row was built from (private; stripped on publish)."""
    if isinstance(item, dict) and isinstance(source, dict) and "stock_check_outcome" in source:
        item[BAKED_RECEIPT_KEY] = {k: source.get(k) for k in FEED_KEYS}
    return item


def _baked_receipt(src) -> dict | None:
    """The receipt already baked on a published rate, when the raw collector inputs are not visible on src."""
    if isinstance(src, dict) and isinstance(src.get(BAKED_RECEIPT_KEY), dict):
        return src[BAKED_RECEIPT_KEY]  # the feed rate's receipt, remembered privately for a tool row
    if isinstance(src, dict) and "stock_check_outcome" in src:
        return src
    return None


def _collector_attempt_outcome(src: dict | None):
    """(value, present, malformed) for the collector's check_attempt_outcome on a row that carries a receipt."""
    raw = _record_value(src, OUTCOME_KEY)
    if raw is None:
        return None, False, False
    if isinstance(raw, str) and raw.strip() in (OK, FAILED):
        return raw.strip(), True, False
    return None, True, True


_COLLECTOR_ABSENT = (None, False, False)


def _row_outcome(src: dict | None, now, collector=None) -> tuple[str, str | None]:
    """The row's own outcome (precedence below), with the collector outcome supplied explicitly when known."""
    from .stock_read_state import (ATTEMPT_FAILED, IN_STOCK, NEVER_ATTEMPTED, OUT_OF_STOCK, _failed_reason,
                                   stock_read_outcome_fields)
    from .stock_read_state import _availability
    av = _availability(src)
    # Precedence (P95 Gauge steering 4:58 PM, defense in depth):
    #   1. collector check_attempt_outcome == "failed"            -> failed
    #   2. feed_status == held_probe_error                          -> failed (a collector "ok" on a held row is ignored:
    #                                                                  reason held_row_outcome_ok_ignored)
    #   3. expired claim (last successful read past its TTL)        -> stale
    #   4. otherwise the collector check_attempt_outcome, then the existing P82-based logic.
    # Scout's exception path can leave a stale "ok" receipt on a held row, so a held row or an expired claim never reads ok.
    stated, present, malformed = _collector_attempt_outcome(src) if collector is None else collector
    if present and not malformed and stated == FAILED:
        return FAILED, REASON_COLLECTOR_FAILED
    if _record_value(src, "feed_status") == HELD_PROBE_ERROR:
        # Scout keeps the last good row with its original checked_at. The row is a kept value, not a fresh read.
        if present and not malformed and stated == OK:
            return FAILED, REASON_HELD_OK_IGNORED
        return FAILED, REASON_HELD
    out = stock_read_outcome_fields(src, now)
    kind, reason = out["stock_read_outcome"], out["stock_read_outcome_reason"]
    if kind == ATTEMPT_FAILED:
        return FAILED, reason
    expired = False
    if kind in (IN_STOCK, OUT_OF_STOCK) and isinstance(av, dict):
        # receipt-expiry-1214: an expired claim is expired whatever the read reason. The old test required a last-known
        # reason AND no recorded failure reason, so a lapsed claim whose latest read had no signal
        # (availability_reason no_source, e.g. RunPod H100 PCIe Secure, scout-data f7fd44612) skipped this step and a
        # collector/baked "ok" published it as ok while stock_read_state was read_expired. Same expiry rule as
        # stock_read_state (stock_age.claim_expired: availability_stale, or availability_expires_at before the clock),
        # evaluated at the feed stamp (publish) or the tool clock (serve).
        from .stock_age import claim_expired
        from .stock_read_state import _as_of_dt
        expired = claim_expired(av, _as_of_dt(now))
    if expired:
        # P95 F4: the last successful read is past its TTL. Not a fresh usable read, so not ok.
        return STALE, REASON_CLAIM_EXPIRED
    if present:
        if malformed:
            return UNKNOWN, REASON_ATTEMPT_OUTCOME_MALFORMED
        if kind == UNKNOWN and reason == "vendor_publishes_no_stock_signal":
            # P95 N1: the attempt succeeded, but the vendor publishes no stock signal. ok, labelled so it is distinct.
            return OK, REASON_ATTEMPT_OK_NO_SIGNAL
        return OK, None
    if kind in (IN_STOCK, OUT_OF_STOCK):
        if reason is None:
            return OK, None
        # P82 keeps a last-known value as the outcome while it is inside its max age. A recorded failure is still a
        # failed check.
        failed = _failed_reason(src)
        if failed and not failed.startswith("type_wide_hint"):
            return FAILED, failed
        return UNKNOWN, REASON_LAST_KNOWN_KEPT
    if kind == NEVER_ATTEMPTED:
        return NEVER_CHECKED, reason or REASON_NO_ATTEMPT
    if reason == "vendor_publishes_no_stock_signal":
        # P95 F4: the page was read but the vendor publishes no stock signal, so there is no usable stock read.
        return UNKNOWN, REASON_NO_STOCK_SIGNAL
    return UNKNOWN, reason


def _as_collector(outcome_tuple) -> tuple:
    o, why = outcome_tuple
    if o == FAILED and why == REASON_COLLECTOR_FAILED:
        return FAILED, True, False
    if o == FAILED and why == REASON_HELD_OK_IGNORED:
        return OK, True, False
    if o == OK and why in (None, REASON_ATTEMPT_OK_NO_SIGNAL):
        # Plain ok (reason null) is the collector's ok carried by the baked receipt: same precedence as a raw
        # check_attempt_outcome "ok" (scout-data eac3742ab: Oblivus/Verda no_source:unconfirmed_two_reads rows).
        return OK, True, False
    if o == UNKNOWN and why == REASON_ATTEMPT_OUTCOME_MALFORMED:
        return None, True, True
    return _COLLECTOR_ABSENT


def _outcome(src: dict | None, now) -> tuple[str, str | None]:
    """Receipt outcome. P95 B1: the published stock_check_* receipt is the engine's record of the collector inputs.
    Where those inputs are no longer visible (a tool row built from the published feed, provider_outages[] built from
    baked rows), the collector outcome is recovered from the row's baked receipt and re-applied with the same
    precedence, so a held row whose collector said ok still reads held_row_outcome_ok_ignored, and a request-time
    expiry of an ok receipt still turns it stale."""
    base = _row_outcome(src, now)
    baked_receipt = _baked_receipt(src)
    if _collector_attempt_outcome(src)[1] or baked_receipt is None:
        return base
    baked = (baked_receipt.get("stock_check_outcome"), baked_receipt.get("stock_check_outcome_reason"))
    col = _as_collector(baked)
    if col[1]:
        return _row_outcome(src, now, col)
    if baked[0] == OK and base[0] in (UNKNOWN, NEVER_CHECKED):
        return OK, baked[1]
    return base


def _stamp(src: dict | None, outcome: str) -> tuple[str | None, str | None]:
    """(time, basis) of the newest attempt on the row.

    Only the collector's own attempt stamp, check_attempted_at, is trusted for a failed attempt. A row's collected_at
    and checked_at are NOT used for a failed outcome:
      * a kept last-good row (feed_status held_probe_error, or check_attempt_outcome "failed") keeps its ORIGINAL
        collected_at and checked_at, the time of the old successful read (Scout's kept-row rule), so either one would
        report the old read as the failure time;
      * a row kept after a failed refresh_multi run keeps its earlier stamps the same way;
      * an enriched row has no collected_at at all.
    A failed row with no check_attempted_at therefore gets null with no_attempt_time_recorded. For ok / unknown rows the
    row's own stock checked_at is the time of that read and is used (probe_attempted_at first when it is recorded)."""
    from .stock_read_state import _availability, _get
    av = _availability(src)
    rec = _z(_record_value(src, ATTEMPT_KEY))
    if not rec and _record_value(src, ATTEMPT_KEY) is None:
        baked = _baked_receipt(src)
        if baked is not None and baked.get("stock_check_at_basis") == BASIS_COLLECTOR:
            rec = _z(baked.get("stock_check_at"))  # P95 B1: collector attempt time kept by the baked receipt
    if rec:
        return rec, BASIS_COLLECTOR
    if outcome == FAILED:
        return None, None
    probe = _z(_get(src, "probe_attempted_at"))
    if probe:
        return probe, BASIS_PROBE
    checked = _z(av.get("checked_at")) if isinstance(av, dict) else None
    if checked and outcome in (OK, UNKNOWN, STALE):
        return checked, BASIS_STOCK_CHECKED
    return None, None


def tool_stock_receipt(item: dict, source: dict | None, src: dict | None, now=None, from_rates: bool = True) -> dict:
    """P95 B1: stock receipt for a tool row. The published feed rate (source) keeps the collector inputs only as its
    baked stock_check_* receipt; remember it privately while computing, then drop the private key and any raw collector
    field, so the tool row publishes only stock_check_*."""
    receipt_src = dict(src) if isinstance(src, dict) else {}
    if from_rates:
        attach_baked_receipt(receipt_src, source)
    out = check_receipt_fields(receipt_src, now)
    for k in (*INPUT_KEYS, RAW_INPUTS_KEY, BAKED_RECEIPT_KEY):
        item.pop(k, None)
    return out


def check_receipt_fields(src: dict | None, now: datetime | str | None = None) -> dict:
    """The P95 receipt for one rate or tool row. Safe to call with None. Never invents an id or a time."""
    outcome, reason = _outcome(src, now)
    rid, rid_reason = request_id_fields(src)
    at, basis = _stamp(src, outcome)
    if outcome == NEVER_CHECKED and (rid or at):
        # The collector recorded an attempt but the row shows no stock evidence: say so rather than never_checked.
        outcome, reason = UNKNOWN, REASON_RECEIPT_ONLY
    if at is not None:
        at_reason = None
    else:
        basis = None
        at_reason = NULL_NEVER if outcome == NEVER_CHECKED else NULL_NO_TIME
    if rid is None and outcome == NEVER_CHECKED:
        rid_reason = NULL_NEVER
    return {
        "stock_check_outcome": outcome,
        "stock_check_outcome_reason": reason,
        "stock_check_at": at,
        "stock_check_at_basis": basis,
        "stock_check_at_null_reason": at_reason,
        "stock_check_request_id": rid,
        "stock_check_request_id_null_reason": rid_reason,
    }


def feed_check_receipt_fields(row: dict | None, now: datetime | str | None = None) -> dict:
    return check_receipt_fields(row, now)


def outage_receipt_fields(rows: list[dict]) -> dict:
    """Provider+tier receipt for a provider_outages[] record, from the affected rows' own receipts.

    stock_check_outcome is failed (an outage exists only when every probed row failed). stock_check_at is the newest
    row receipt time and its basis (mixed when the newest rows disagree). The request id is given only when every
    row at that newest time carries the same id; otherwise it is null with receipt_not_recorded (none carries one)
    or receipt_ids_differ (some do, or they conflict)."""
    receipts = [r if "stock_check_outcome" in r else {**r, **check_receipt_fields(r)} for r in rows if isinstance(r, dict)]
    timed = [(r["stock_check_at"], r) for r in receipts if r.get("stock_check_at")]
    if timed:
        newest = max(t for t, _r in timed)
        top = [r for t, r in timed if t == newest]
        bases = {r.get("stock_check_at_basis") for r in top}
        at, basis, at_reason = newest, (bases.pop() if len(bases) == 1 else BASIS_MIXED), None
    else:
        top, at, basis, at_reason = receipts, None, None, NULL_NO_TIME
    ids = {r.get("stock_check_request_id") for r in top}
    if ids == {None} or not ids:
        rid, rid_reason = None, NULL_NOT_RECORDED
        if any(r.get("stock_check_request_id_null_reason") == NULL_MALFORMED for r in top):
            rid_reason = NULL_MALFORMED
    elif len(ids) == 1:
        rid, rid_reason = next(iter(ids)), None
    else:
        rid, rid_reason = None, NULL_INCONSISTENT
    return {
        "stock_check_outcome": FAILED,
        "stock_check_at": at,
        "stock_check_at_basis": basis,
        "stock_check_at_null_reason": at_reason,
        "stock_check_request_id": rid,
        "stock_check_request_id_null_reason": rid_reason,
    }


# ---- price check (daily refresh) --------------------------------------------------------------------------------

PRICE_FEED_KEYS = (
    "price_check_outcome",
    "price_check_at",
    "price_check_at_basis",
    "price_check_at_null_reason",
    "price_check_request_id",
    "price_check_request_id_null_reason",
)
PRICE_BASIS_FAILED = "last_failed_check_at"
PRICE_BASIS_OK = "checked_at"


def price_check_fields(record: dict | None) -> dict:
    """Receipt for the daily price check of one vendor record (data/gpu_pricing/<vendor>.json record).

    checked_at is the last successful check and is never moved by a failed one. last_failed_check_at is the newest
    failed attempt. The newer stamp decides the outcome: a failed attempt later than the last success is failed, so a
    row that was last checked ok yesterday and failed today reads failed with today's time, and the older success
    stays visible as checked_at. A request id is read from the record's check_request_id (the collector's id for that
    newest attempt); the price refresh does not write one today, so it is null with receipt_not_recorded."""
    rec = record if isinstance(record, dict) else {}
    ok_at = _z(rec.get("checked_at"))
    failed_at = _z(rec.get("last_failed_check_at"))
    rid, rid_reason = request_id_fields({ID_KEY: rec.get(ID_KEY)})
    if failed_at and (not ok_at or failed_at > ok_at):
        outcome, at, basis = FAILED, failed_at, PRICE_BASIS_FAILED
    elif ok_at:
        outcome, at, basis = OK, ok_at, PRICE_BASIS_OK
    else:
        outcome, at, basis = NEVER_CHECKED, None, None
    if at is None and rid is None:
        rid_reason = NULL_NEVER
    return {
        "price_check_outcome": outcome,
        "price_check_at": at,
        "price_check_at_basis": basis,
        "price_check_at_null_reason": None if at else NULL_NEVER,
        "price_check_request_id": rid,
        "price_check_request_id_null_reason": rid_reason,
    }
