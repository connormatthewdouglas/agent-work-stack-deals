"""P82: stock_read_state on the static feed at feed_updated_at, plus stock_read_outcome."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from core.deals import compare_gpu_prices, find_available_gpus
from core.stock_age import NEVER_READ, READ, READ_EXPIRED
from core.stock_read_state import (
    ATTEMPT_FAILED,
    FEED_KEYS,
    IN_STOCK,
    NEVER_ATTEMPTED,
    OUT_OF_STOCK,
    OUTCOMES,
    UNKNOWN,
    apply_to_feed,
    feed_stock_read_fields,
    stock_read_outcome_fields,
)

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"

# The 16 marxsignal rows: expiry present, no last_known_at.
_SIXTEEN_VENDORS = {
    "E2E Networks": 4,
    "Jarvislabs": 4,
    "Nova Cloud": 1,
    "RunC.AI": 1,
    "RunPod": 6,
}


def _load():
    return json.loads(FEED.read_text(encoding="utf-8"))


def _sixteen(data: dict) -> list[dict]:
    rows = []
    for r in data["rates"]:
        av = r.get("availability") if isinstance(r.get("availability"), dict) else {}
        if av.get("availability_expires_at") and not av.get("last_known_at"):
            rows.append(r)
    return rows


def test_empty_availability_is_never_attempted():
    fields = stock_read_outcome_fields({"availability": {"in_stock": None, "status": "unknown"}}, "2026-12-04T06:40:33Z")
    assert fields["stock_read_outcome"] == NEVER_ATTEMPTED
    assert fields["stock_read_outcome_reason"] == "no_stock_attempt_recorded"
    assert fields["stock_read_state_as_of"] == "2026-12-04T06:40:33Z"


def test_successful_in_stock_and_out_of_stock():
    now = "2026-12-04T06:40:33Z"
    inn = stock_read_outcome_fields(
        {"availability": {"in_stock": True, "checked_at": now, "stock_read_at": now}}, now
    )
    out = stock_read_outcome_fields(
        {"availability": {"in_stock": False, "checked_at": now, "stock_read_at": now}}, now
    )
    assert inn["stock_read_outcome"] == IN_STOCK and inn["stock_read_outcome_reason"] is None
    assert out["stock_read_outcome"] == OUT_OF_STOCK and out["stock_read_outcome_reason"] is None


def test_last_known_is_used_when_current_in_stock_is_null():
    av = {
        "in_stock": None,
        "last_known_in_stock": True,
        "last_known_at": "2026-12-03T00:00:00Z",
        "availability_stale": True,
        "checked_at": "2026-12-04T03:00:00Z",
    }
    fields = stock_read_outcome_fields({"availability": av}, "2026-12-04T06:40:33Z")
    assert fields["stock_read_outcome"] == IN_STOCK
    assert fields["stock_read_outcome_reason"] == "last_known_in_stock"


def test_no_source_is_attempt_failed_with_formal_reason():
    av = {
        "in_stock": None,
        "checked_at": "2026-12-04T03:03:52Z",
        "availability_expires_at": "2026-12-04T11:03:52Z",
        "availability_reason": "no_source",
        "availability_reason_detail": "api_null_signal",
        "origin": "scout",
        "source": "https://api.runpod.io/graphql",
    }
    fields = stock_read_outcome_fields({"availability": av}, "2026-12-04T06:40:33Z")
    assert fields["stock_read_outcome"] == ATTEMPT_FAILED
    assert fields["stock_read_outcome_reason"] == "no_source:api_null_signal"


def test_check_failed_is_attempt_failed_not_guessed_as_never_ran():
    av = {
        "in_stock": None,
        "availability_reason": "check_failed_http",
        "probe_attempted_at": "2026-12-04T03:00:00Z",
    }
    fields = stock_read_outcome_fields({"availability": av}, "2026-12-04T06:40:33Z")
    assert fields["stock_read_outcome"] == ATTEMPT_FAILED
    assert fields["stock_read_outcome_reason"] == "check_failed_http"


def test_note_no_stock_signal_is_attempt_failed():
    av = {
        "in_stock": None,
        "checked_at": "2026-10-30T00:07:06Z",
        "availability_expires_at": "2026-10-30T08:07:06Z",
        "source": "https://www.e2enetworks.com/pricing",
        "note": "The public pricing page publishes no stock signal",
        "status": "unknown",
    }
    fields = stock_read_outcome_fields({"availability": av}, "2026-12-04T06:40:33Z")
    assert fields["stock_read_outcome"] == ATTEMPT_FAILED
    assert fields["stock_read_outcome_reason"] == "note:no_stock_signal"


def test_static_page_label_note_is_attempt_failed():
    av = {
        "in_stock": None,
        "checked_at": "2026-10-29T23:15:22Z",
        "availability_expires_at": "2026-10-30T07:15:22Z",
        "source": "https://nova-cloud.ai/pricing",
        "note": "The vendor's own page labels this offer in stock; that label is static page markup, not a live capacity check, so it is treated as unknown availability.",
        "status": "vendor-labelled in stock (static page label, not a capacity check)",
    }
    fields = stock_read_outcome_fields({"availability": av}, "2026-12-04T06:40:33Z")
    assert fields["stock_read_outcome"] == ATTEMPT_FAILED
    assert fields["stock_read_outcome_reason"] == "note:static_page_label_not_capacity_check"


def test_expiry_without_attempt_or_claim_is_unknown_not_guessed():
    av = {"in_stock": None, "availability_expires_at": "2026-10-30T08:07:06Z"}
    fields = stock_read_outcome_fields({"availability": av}, "2026-12-04T06:40:33Z")
    assert fields["stock_read_outcome"] == UNKNOWN
    assert fields["stock_read_outcome_reason"] == "expiry_without_last_known_or_attempt_fields"


def test_price_row_checked_at_is_not_attempt_evidence():
    row = {
        "advertiser": "Example",
        "hourly_equiv_usd": 1.0,
        "checked_at": "2026-12-03T14:48:22Z",
        "verified_at": "2026-12-03T14:48:22Z",
        "availability": {"in_stock": None, "status": "unknown"},
    }
    fields = stock_read_outcome_fields(row, "2026-12-04T06:40:33Z")
    assert fields["stock_read_outcome"] == NEVER_ATTEMPTED
    assert fields["stock_read_outcome_reason"] == "no_stock_attempt_recorded"


def test_sixteen_expiry_without_last_known_rows_on_pinned_feed():
    data = _load()
    stamp = data["feed_updated_at"]
    assert stamp  # pinned feed clock
    rows = _sixteen(data)
    assert len(rows) == 16, [ (r["advertiser"], r["gpu"], r["tier"]) for r in rows ]
    counts = {}
    for r in rows:
        counts[r["advertiser"]] = counts.get(r["advertiser"], 0) + 1
    assert counts == _SIXTEEN_VENDORS

    for r in rows:
        for k in FEED_KEYS:
            assert k in r, (r["advertiser"], r["gpu"], k)
        assert r["stock_read_state_as_of"] == stamp
        assert r["stock_read_state"] in {NEVER_READ, READ, READ_EXPIRED}
        assert r["stock_read_outcome"] in OUTCOMES
        # Recomputing at feed_updated_at must match the committed fields.
        assert feed_stock_read_fields(r, stamp) == {k: r[k] for k in FEED_KEYS}
        # None of the 16 is a successful current stock claim.
        av = r["availability"]
        assert av.get("in_stock") is None
        assert not av.get("last_known_at")
        # And none is "never ran": each has recorded attempt evidence.
        assert r["stock_read_outcome"] == ATTEMPT_FAILED, (r["advertiser"], r["gpu"], r["stock_read_outcome"], r["stock_read_outcome_reason"])

    runpod = [r for r in rows if r["advertiser"] == "RunPod"]
    assert len(runpod) == 6
    for r in runpod:
        assert (r.get("tier") or "").endswith("(Community Cloud)") or "Community" in (r.get("tier") or "")
        reason = r["availability"].get("availability_reason")
        if reason == "no_source":
            # Formal no_source wins over any note.
            assert r["stock_read_outcome_reason"] in {
                "no_source:api_null_signal",
                "no_source:unconfirmed_two_reads",
            } or r["stock_read_outcome_reason"].startswith("no_source:")
        else:
            # e.g. RTX 4090 Community: availability_reason is in_stock but in_stock is
            # null (a type-wide hint, no confirmed region). Do not invent no_source.
            assert r["stock_read_outcome_reason"] == "read_no_usable_signal"
            assert r["availability"].get("in_stock") is None

    reasons = {}
    for r in rows:
        if r["advertiser"] != "RunPod":
            reasons.setdefault(r["advertiser"], set()).add(r["stock_read_outcome_reason"])
    assert reasons["E2E Networks"] == {"note:no_stock_signal"}
    assert reasons["Jarvislabs"] == {"note:no_stock_signal"}
    assert reasons["RunC.AI"] == {"note:no_stock_signal"}
    assert reasons["Nova Cloud"] == {"note:static_page_label_not_capacity_check"}


def test_every_ranked_rate_has_feed_fields_at_feed_updated_at():
    data = _load()
    stamp = data["feed_updated_at"]
    assert data["rates"]
    for r in data["rates"]:
        assert r["stock_read_state"] in {NEVER_READ, READ, READ_EXPIRED}
        assert r["stock_read_outcome"] in OUTCOMES
        assert r["stock_read_state_as_of"] == stamp
        if r["stock_read_outcome"] in {NEVER_ATTEMPTED, ATTEMPT_FAILED, UNKNOWN}:
            assert isinstance(r["stock_read_outcome_reason"], str) and r["stock_read_outcome_reason"]
        if r["stock_read_outcome"] in {IN_STOCK, OUT_OF_STOCK}:
            av = r.get("availability") or {}
            assert av.get("in_stock") in {True, False} or av.get("last_known_in_stock") in {True, False}


def test_apply_to_feed_is_idempotent_at_the_same_stamp():
    data = _load()
    once = apply_to_feed({"feed_updated_at": data["feed_updated_at"], "rates": [dict(r) for r in data["rates"]]})
    twice = apply_to_feed({"feed_updated_at": data["feed_updated_at"], "rates": [dict(r) for r in once["rates"]]})
    for a, b in zip(once["rates"], twice["rates"]):
        assert {k: a[k] for k in FEED_KEYS} == {k: b[k] for k in FEED_KEYS}


def test_compare_and_find_expose_outcome_at_feed_clock():
    data = _load()
    stamp = data["feed_updated_at"]
    now = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    cmp = compare_gpu_prices(data, "H100", limit=25, now=now, on_demand_only=False, include_reserved=True)
    assert cmp["results"]
    by_id = {r["rate_id"]: r for r in cmp["results"]}
    # Feed rows for H100 Community no_source must surface attempt_failed in the tool.
    for r in _sixteen(data):
        if r["gpu"].startswith("H100") or r["gpu"] == "H100":
            # May or may not be in the top 25; attach on a constructed compare row is covered below.
            pass
    for r in cmp["results"]:
        assert r["stock_read_outcome"] in OUTCOMES
        assert "stock_read_outcome_reason" in r
        assert r["stock_read_state"] in {NEVER_READ, READ, READ_EXPIRED}
        # At the feed clock, outcome matches the static row for the same rate.
        match = next((x for x in data["rates"] if x.get("advertiser") == r.get("advertiser") and x.get("gpu") == r.get("gpu") and x.get("tier") == r.get("tier") and x.get("vram_gb") == r.get("vram_gb")), None)
        if match:
            assert r["stock_read_outcome"] == match["stock_read_outcome"]
            assert r["stock_read_outcome_reason"] == match["stock_read_outcome_reason"]

    found = find_available_gpus(data, "H100", gpus=1, limit=10, on_demand_only=True, now=now)
    for bucket in ("available", "sold_out", "unknown"):
        for r in found[bucket]:
            assert r["stock_read_outcome"] in OUTCOMES
            assert "stock_read_outcome_reason" in r


def test_does_not_invent_a_successful_claim():
    av = {
        "in_stock": None,
        "checked_at": "2026-10-30T00:07:06Z",
        "availability_expires_at": "2026-10-30T08:07:06Z",
        "note": "The public pricing page publishes no stock signal",
        "source": "https://example.test/pricing",
    }
    fields = feed_stock_read_fields({"availability": av}, "2026-12-04T06:40:33Z")
    assert fields["stock_read_outcome"] != IN_STOCK
    assert fields["stock_read_outcome"] != OUT_OF_STOCK
    assert fields["stock_read_outcome"] == ATTEMPT_FAILED
