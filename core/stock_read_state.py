"""P82: stock_read_state on the static GPU price feed, computed at feed_updated_at.

stock_read_state is the P74 value (never_read / read / read_expired) frozen at
feed_updated_at so a static reader does not have to do expiry math.

stock_read_outcome is the attempt/result distinction marxsignal asked for
(Brain #1575 / #1603): never_attempted, attempt_failed (with a reason when
known), in_stock, out_of_stock, or unknown. Derived only from evidence already
on the row (availability_reason, failure_reason, last_known_*, probe fields,
a non-empty availability_rate_7d window, anchored recorded notes, and the
P61 read-no-usable-signal rule: source, origin, or stock checked_at with
in_stock null). Price-row checked_at is never attempt evidence. Nothing is
guessed: if that evidence cannot distinguish tried-and-failed from never-ran,
the outcome is unknown with a reason. A recorded page check that the vendor
publishes no stock signal is unknown, not attempt_failed.

These fields are display only. Ranking, TTLs and stale_guard do not read them.
Availability objects are not modified.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .check_receipt import FEED_KEYS as CHECK_RECEIPT_FEED_KEYS, check_receipt_fields
from .data_age import _clock
from .last_known_stock import FEED_KEYS as LAST_KNOWN_FEED_KEYS, last_known_stock_fields
from .stock_age import stock_age_fields

NEVER_ATTEMPTED = "never_attempted"
ATTEMPT_FAILED = "attempt_failed"
IN_STOCK = "in_stock"
OUT_OF_STOCK = "out_of_stock"
UNKNOWN = "unknown"

OUTCOMES = (NEVER_ATTEMPTED, ATTEMPT_FAILED, IN_STOCK, OUT_OF_STOCK, UNKNOWN)

FEED_KEYS = (
    "stock_read_state",
    "stock_read_outcome",
    "stock_read_outcome_reason",
    "stock_read_state_as_of",
) + LAST_KNOWN_FEED_KEYS + CHECK_RECEIPT_FEED_KEYS  # P87: last good stock value and last attempt time; P95: check receipt

# P38 / Scout T113: a probe started but produced no usable in_stock reading.
_NO_SOURCE = "no_source"
_CHECK_FAILED = ("check_failed_http", "check_failed_timeout", "check_failed_stale")


def _as_of_z(now: datetime | str | None) -> str:
    if isinstance(now, str) and now.strip():
        raw = now.strip()
        try:
            ts = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return raw if raw.endswith("Z") else raw
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    clock = _clock(now)
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=timezone.utc)
    return clock.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _as_of_dt(now: datetime | str | None) -> datetime:
    if isinstance(now, str) and now.strip():
        ts = datetime.fromisoformat(now.strip().replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc)
    clock = _clock(now)
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=timezone.utc)
    return clock.astimezone(timezone.utc)


def _availability(src: dict | None) -> dict:
    if not isinstance(src, dict):
        return {}
    av = src.get("availability")
    if isinstance(av, dict):
        return av
    # Bare availability object (no price-row wrapper). Price identity fields
    # mean this is a rate; do not treat the price-row checked_at as a stock attempt.
    if any(k in src for k in ("advertiser", "hourly_usd", "hourly_equiv_usd", "price_usd")):
        return {}
    if any(k in src for k in ("in_stock", "availability_reason", "stock_read_at", "availability_expires_at")):
        return src
    return {}


def _get(src: dict | None, key: str):
    if not isinstance(src, dict):
        return None
    av = _availability(src)
    if key in av and av.get(key) is not None:
        return av.get(key)
    if key in src and src.get(key) is not None and key not in ("checked_at", "verified_at", "note"):
        # Price-row checked_at / verified_at are not stock-attempt evidence.
        return src.get(key)
    return av.get(key)


# Anchored phrases the pipeline itself writes onto availability.note.
# A loose substring "no stock signal" is not enough: Hyperstack's
# "Reservation prices have no stock signal and stay unknown" and crafted
# notes such as "vendor says no stock signal API yet" must not match.
_PUBLISHES_NO_STOCK_SIGNAL = "publishes no stock signal"
_STATIC_PAGE_MARKUP = "static page markup, not a live capacity check"
_STATIC_PAGE_LABEL = "static page label, not a capacity check"


def _availability_note(src: dict | None) -> str:
    """Only availability.note. Row status and availability_note are not used."""
    av = _availability(src)
    note = av.get("note")
    if isinstance(note, str) and note.strip():
        return note.strip()
    return ""


def _has_recorded_check(src: dict | None) -> bool:
    av = _availability(src)
    source = av.get("source")
    checked = av.get("checked_at")
    return bool((isinstance(checked, str) and checked.strip()) or (isinstance(source, str) and source.strip()))


def _vendor_publishes_no_stock_signal(src: dict | None) -> bool:
    """True when a recorded check found the vendor publishes no usable stock signal.

    Requires a stock checked_at or source so a bare note cannot invent an attempt.
    """
    if not _has_recorded_check(src):
        return False
    av = _availability(src)
    if av.get("basis") == "vendor_static_label":
        return True
    text = _availability_note(src).lower()
    if not text:
        return False
    if _PUBLISHES_NO_STOCK_SIGNAL in text:
        return True
    if _STATIC_PAGE_MARKUP in text or _STATIC_PAGE_LABEL in text:
        return True
    return False


def _availability_rate_7d(src: dict | None) -> dict | None:
    """Window object may live on the rate or inside availability."""
    if not isinstance(src, dict):
        return None
    av = _availability(src)
    for d in (av, src):
        obj = d.get("availability_rate_7d") if isinstance(d, dict) else None
        if isinstance(obj, dict) and obj:
            return obj
    return None


def _has_window_attempt(src: dict | None) -> bool:
    obj = _availability_rate_7d(src)
    if not obj:
        return False
    last = obj.get("last_check_at")
    if isinstance(last, str) and last.strip():
        return True
    checks = obj.get("total_checks")
    if isinstance(checks, (int, float)) and not isinstance(checks, bool) and checks > 0:
        return True
    return False


def _failed_reason(src: dict | None) -> str | None:
    """Machine reason for an attempted-but-unusable read. Formal fields first."""
    reason = _get(src, "availability_reason")
    detail = _get(src, "availability_reason_detail")
    if reason == _NO_SOURCE:
        if isinstance(detail, str) and detail.strip():
            return f"no_source:{detail.strip()}"
        return "no_source"
    if isinstance(reason, str) and reason.strip():
        r = reason.strip()
        if r in _CHECK_FAILED or r.startswith("check_failed"):
            if isinstance(detail, str) and detail.strip():
                return f"{r}:{detail.strip()}"
            return r
    failure = _get(src, "failure_reason")
    if isinstance(failure, str) and failure.strip():
        detail = _get(src, "failure_reason_detail")
        if isinstance(detail, str) and detail.strip():
            return f"failure_reason:{failure.strip()}:{detail.strip()}"
        return f"failure_reason:{failure.strip()}"
    av = _availability(src)
    err = av.get("probe_error") if isinstance(av.get("probe_error"), dict) else (
        src.get("probe_error") if isinstance(src, dict) and isinstance(src.get("probe_error"), dict) else None
    )
    if err:
        typ = err.get("type")
        if isinstance(typ, str) and typ.strip():
            return f"probe_error:{typ.strip()}"
        return "probe_error"
    if _get(src, "probe_attempted_at"):
        return "probe_attempted"
    # Type-wide in_stock hint with no confirmed region (RunPod RTX 4090 Community).
    # availability_reason/status may say in_stock while in_stock itself is null.
    # Do not invent no_source; give a specific reason instead of the P61 fallback.
    if _get(src, "in_stock") is None:
        hinted = _get(src, "availability_reason") or _get(src, "availability_status")
        if hinted == "in_stock":
            return "type_wide_hint_no_region_confirmed"
    return None


def _has_attempt_evidence(src: dict | None) -> bool:
    av = _availability(src)
    if av.get("source") or av.get("origin") or av.get("checked_at"):
        return True
    if _get(src, "stock_read_at") or _get(src, "probe_attempted_at"):
        return True
    reason = _get(src, "availability_reason")
    if isinstance(reason, str) and reason.strip():
        return True
    if isinstance(av.get("probe_error"), dict) or (
        isinstance(src, dict) and isinstance(src.get("probe_error"), dict)
    ):
        return True
    return False


def stock_read_outcome_fields(src: dict | None, now: datetime | str | None = None) -> dict:
    """Attempt/result fields. Safe to call with None. Does not invent stock."""
    as_of = _as_of_z(now)
    if not isinstance(src, dict) and not _availability(src):
        return {
            "stock_read_outcome": NEVER_ATTEMPTED,
            "stock_read_outcome_reason": "no_stock_attempt_recorded",
            "stock_read_state_as_of": as_of,
        }
    in_stock = _get(src, "in_stock")
    last = _get(src, "last_known_in_stock")

    if in_stock is True:
        return {"stock_read_outcome": IN_STOCK, "stock_read_outcome_reason": None, "stock_read_state_as_of": as_of}
    if in_stock is False:
        return {"stock_read_outcome": OUT_OF_STOCK, "stock_read_outcome_reason": None, "stock_read_state_as_of": as_of}
    # P87: a recorded failed read (no_source, check_failed*, failure_reason, probe_error) whose last good value
    # has lapsed stays attempt_failed with its reason. That value is kept beside it as last_known_stock, marked
    # stale with its age, and is not promoted to the outcome. A last-known value still inside its max age keeps
    # the P82 outcome (the claim has not expired; last_attempt_at shows the newer failed attempt).
    if last in (True, False):
        reason = _failed_reason(src)
        # A type-wide hint with no confirmed region is an unusable read too (P82 labels it attempt_failed when the row
        # has no last known), so once the last good value is stale it is not promoted to in_stock/out_of_stock either.
        if (reason and not reason.startswith("probe_attempted")
                and last_known_stock_fields(src, now)["last_known_stock_stale"]):
            return {"stock_read_outcome": ATTEMPT_FAILED, "stock_read_outcome_reason": reason,
                    "stock_read_state_as_of": as_of}
    if last is True:
        return {"stock_read_outcome": IN_STOCK, "stock_read_outcome_reason": "last_known_in_stock", "stock_read_state_as_of": as_of}
    if last is False:
        return {"stock_read_outcome": OUT_OF_STOCK, "stock_read_outcome_reason": "last_known_in_stock", "stock_read_state_as_of": as_of}

    reason = _failed_reason(src)
    if reason:
        return {
            "stock_read_outcome": ATTEMPT_FAILED,
            "stock_read_outcome_reason": reason,
            "stock_read_state_as_of": as_of,
        }
    if _vendor_publishes_no_stock_signal(src):
        return {
            "stock_read_outcome": UNKNOWN,
            "stock_read_outcome_reason": "vendor_publishes_no_stock_signal",
            "stock_read_state_as_of": as_of,
        }
    # Same evidence P61 uses for read_no_usable_signal. Applied after formal
    # failures and after a vendor-publishes-no-stock-signal note, so a page
    # that has source/checked_at but no usable claim is not called a failed read
    # when the recorded note says the vendor publishes no stock signal.
    av = _availability(src)
    if av.get("source") or av.get("origin") or av.get("checked_at"):
        return {
            "stock_read_outcome": ATTEMPT_FAILED,
            "stock_read_outcome_reason": "read_no_usable_signal",
            "stock_read_state_as_of": as_of,
        }
    if _has_attempt_evidence(src):
        return {
            "stock_read_outcome": UNKNOWN,
            "stock_read_outcome_reason": "attempt_evidence_without_classifiable_reason",
            "stock_read_state_as_of": as_of,
        }
    if _has_window_attempt(src):
        return {
            "stock_read_outcome": UNKNOWN,
            "stock_read_outcome_reason": "probe_history_without_current_claim",
            "stock_read_state_as_of": as_of,
        }
    av = _availability(src)
    if av.get("availability_expires_at") or (isinstance(src, dict) and src.get("availability_expires_at")):
        return {
            "stock_read_outcome": UNKNOWN,
            "stock_read_outcome_reason": "expiry_without_last_known_or_attempt_fields",
            "stock_read_state_as_of": as_of,
        }
    return {
        "stock_read_outcome": NEVER_ATTEMPTED,
        "stock_read_outcome_reason": "no_stock_attempt_recorded",
        "stock_read_state_as_of": as_of,
    }


def feed_stock_read_fields(row: dict | None, now: datetime | str | None = None) -> dict:
    """Static-feed fields: P74 state plus P82 outcome, evaluated at now (feed_updated_at)."""
    av = _availability(row)
    clock = _as_of_dt(now)
    age = stock_age_fields(av, clock)
    out = stock_read_outcome_fields(row, clock)
    return {
        "stock_read_state": age["stock_read_state"],
        "stock_read_outcome": out["stock_read_outcome"],
        "stock_read_outcome_reason": out["stock_read_outcome_reason"],
        "stock_read_state_as_of": out["stock_read_state_as_of"],
        **last_known_stock_fields(row, clock),
        **check_receipt_fields(row, clock),  # P95: outcome, time and request id of the last check
    }


def attach_stock_read_outcome(row: dict, now: datetime | str | None = None) -> dict:
    """Add outcome fields on a tool row. Availability is passed through unchanged."""
    out = dict(row)
    out.update(stock_read_outcome_fields(row, now))
    out.update(last_known_stock_fields(row, now))
    out.update(check_receipt_fields(row, now))  # P95
    return out


def apply_to_feed(payload: dict) -> dict:
    """Write FEED_KEYS onto each ranked rate at payload['feed_updated_at']. Mutates payload."""
    if not isinstance(payload, dict):
        return payload
    stamp = payload.get("feed_updated_at")
    for r in payload.get("rates") or []:
        if not isinstance(r, dict):
            continue
        # Compute first, while the row still carries its previously baked stock_check_* receipt (and any private
        # collector inputs). Popping the receipt keys before computing made a re-bake of a published feed lose the
        # collector request id (scout-data fea618954: Civo, Hyperstack, ... -> null / receipt_not_recorded).
        new = feed_stock_read_fields(r, stamp)
        for k in FEED_KEYS:
            r.pop(k, None)
        r.update(new)
    # P91: provider_outage_ref is derived from the fields just baked, so it is re-derived (or cleared) here.
    # Without this a path that re-bakes P82/P87 fields but not the ref disagrees with the published file.
    from .provider_outage import apply_row_refs
    apply_row_refs(payload.get("rates"))
    return payload
