"""P80: after a no_source spell, the next firm read starts a new claim window.

Documents existing behavior (Brain #1384); does not change stale_guard or TTLs.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from core.gpu_availability import (
    annotate_last_known_window,
    annotate_max_age,
    apply_probe,
    availability_expires_claim,
)

# T0 firm in-stock, T1 no_source, T2 first good read after the spell.
T0 = "2026-11-25T12:00:00Z"
T0_EXPIRES = "2026-11-25T20:00:00Z"  # T0 + 8h policy
T1 = "2026-11-26T12:00:00Z"
T1_EXPIRES = "2026-11-26T20:00:00Z"
T2 = "2026-11-27T12:00:00Z"
T2_EXPIRES = "2026-11-27T20:00:00Z"
NOW0 = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
NOW1 = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
NOW2 = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)


def _publish(av, now):
    return annotate_last_known_window(annotate_max_age(av), now)


def test_no_source_read_does_not_extend_the_last_known_window():
    firm = apply_probe(None, {
        "in_stock": True, "checked_at": T0, "origin": "scout",
        "status": "available when checked", "availability_expires_at": T0_EXPIRES,
    }, now=NOW0)
    firm = _publish(firm, NOW0)
    assert firm["availability_expires_at"] == T0_EXPIRES
    assert firm["last_known_at"] == T0

    unknown = apply_probe(firm, {
        "in_stock": None, "checked_at": T1, "origin": "scout",
        "status": "unknown", "availability_reason": "no_source",
    }, now=NOW1)
    unknown = _publish(unknown, NOW1)
    assert unknown["in_stock"] is None
    assert unknown["last_known_in_stock"] is True
    assert unknown["last_known_at"] == T0
    assert unknown["last_known_expires_at"] == T0_EXPIRES
    # Live expiry may move with the current (failed) checked_at; that is not an extension of last_known.
    assert unknown["last_known_expires_at"] < unknown["availability_expires_at"]
    assert unknown["availability_expires_claim"] == "checked_at"


def test_first_firm_read_after_no_source_restarts_availability_expires_at():
    firm = _publish(apply_probe(None, {
        "in_stock": True, "checked_at": T0, "origin": "scout",
        "status": "available when checked", "availability_expires_at": T0_EXPIRES,
    }, now=NOW0), NOW0)
    unknown = _publish(apply_probe(firm, {
        "in_stock": None, "checked_at": T1, "origin": "scout",
        "status": "unknown", "availability_reason": "no_source",
    }, now=NOW1), NOW1)

    good = apply_probe(unknown, {
        "in_stock": True, "checked_at": T2, "origin": "scout",
        "status": "available when checked", "availability_expires_at": T2_EXPIRES,
    }, now=NOW2)
    good = _publish(good, NOW2)
    # New claim window starts at the new checked_at; the pre-spell last_known window is not kept as the live expiry.
    assert good["in_stock"] is True
    assert good["checked_at"] == T2
    assert good["availability_expires_at"] == T2_EXPIRES
    assert good["availability_expires_at"] != T0_EXPIRES
    assert good["availability_expires_claim"] == "checked_at"
    assert availability_expires_claim(good) == "checked_at"
    assert good["last_known_at"] == T2
    assert good["last_known_expires_at"] == T2_EXPIRES


def test_expiry_claim_docs_state_the_restart():
    text = (ROOT / "scripts" / "api_docs_page.py").read_text(encoding="utf-8")
    html = (ROOT / "api" / "index.html").read_text(encoding="utf-8")
    for blob in (text, html):
        assert 'id="expiry-claim"' in blob
        assert "never extends the last-known window" in blob
        assert "first good read after a" in blob
        assert "no_source" in blob
        assert "starts a new claim window" in blob
        assert "does not keep the pre-spell last firm window" in blob
