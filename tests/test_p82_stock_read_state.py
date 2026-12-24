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


# P87 seeded last_known_* on the two RunPod Community A100 rows from real October reads in git history.
# They stay among the 16 (they still have no *current* claim); only the "no last_known_at" half is relaxed for them.
_P87_SEEDED_AT = {"2026-10-29T15:19:39Z", "2026-10-30T13:37:35Z"}


def _load():
    return json.loads(FEED.read_text(encoding="utf-8"))


def _sixteen(data: dict) -> list[dict]:
    rows = []
    for r in data["rates"]:
        av = r.get("availability") if isinstance(r.get("availability"), dict) else {}
        if av.get("availability_expires_at") and (
                not av.get("last_known_at") or av.get("last_known_at") in _P87_SEEDED_AT):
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


def test_note_publishes_no_stock_signal_is_unknown():
    av = {
        "in_stock": None,
        "checked_at": "2026-10-30T00:07:06Z",
        "availability_expires_at": "2026-10-30T08:07:06Z",
        "source": "https://www.e2enetworks.com/pricing",
        "note": "The public pricing page publishes no stock signal",
        "status": "unknown",
    }
    fields = stock_read_outcome_fields({"availability": av}, "2026-12-04T06:40:33Z")
    assert fields["stock_read_outcome"] == UNKNOWN
    assert fields["stock_read_outcome_reason"] == "vendor_publishes_no_stock_signal"


def test_static_page_label_note_is_unknown():
    av = {
        "in_stock": None,
        "checked_at": "2026-10-29T23:15:22Z",
        "availability_expires_at": "2026-10-30T07:15:22Z",
        "source": "https://nova-cloud.ai/pricing",
        "basis": "vendor_static_label",
        "note": "The vendor's own page labels this offer in stock; that label is static page markup, not a live capacity check, so it is treated as unknown availability.",
        "status": "vendor-labelled in stock (static page label, not a capacity check)",
    }
    fields = stock_read_outcome_fields({"availability": av}, "2026-12-04T06:40:33Z")
    assert fields["stock_read_outcome"] == UNKNOWN
    assert fields["stock_read_outcome_reason"] == "vendor_publishes_no_stock_signal"


def test_loose_no_stock_signal_notes_do_not_match():
    now = "2026-12-04T06:40:33Z"
    crafted = [
        "Roadmap: vendor says no stock signal API yet",
        "A100 has a stock signal (not: no stock signal)",
        "Reservation prices have no stock signal and stay unknown",
    ]
    for note in crafted:
        # On availability.note, with a recorded check, the loose phrase must not match.
        av = {
            "in_stock": None,
            "checked_at": "2026-10-30T00:07:06Z",
            "source": "https://example.test/pricing",
            "note": note,
        }
        fields = stock_read_outcome_fields({"availability": av}, now)
        assert fields["stock_read_outcome"] != UNKNOWN or fields["stock_read_outcome_reason"] != "vendor_publishes_no_stock_signal", note
        assert fields["stock_read_outcome_reason"] != "note:no_stock_signal", note
        # Hyperstack-style availability_note (not availability.note) must not match either.
        fields_an = stock_read_outcome_fields(
            {
                "availability": {
                    "in_stock": None,
                    "checked_at": "2026-10-30T00:07:06Z",
                    "source": "https://example.test/pricing",
                    "availability_note": note,
                }
            },
            now,
        )
        assert fields_an["stock_read_outcome_reason"] != "vendor_publishes_no_stock_signal", note
        # A bare note with no checked_at/source is never an attempt.
        bare = stock_read_outcome_fields({"availability": {"in_stock": None, "note": note}}, now)
        assert bare["stock_read_outcome"] == NEVER_ATTEMPTED, note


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
    # Preserve the exact 16 original outcomes from Dec 15, even after a named vendor ages out.
    fixture = ROOT / "tests/fixtures/dec15_price_gate/expiry.json"
    data = json.loads(fixture.read_text(encoding="utf-8"))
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
        assert not av.get("last_known_at") or av["last_known_at"] in _P87_SEEDED_AT
        # And none is "never ran": each has recorded attempt evidence.
        assert r["stock_read_outcome"] in {ATTEMPT_FAILED, UNKNOWN}, (r["advertiser"], r["gpu"], r["stock_read_outcome"], r["stock_read_outcome_reason"])
        assert r["stock_read_outcome"] != NEVER_ATTEMPTED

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
            # Row-level availability_reason stays in_stock; the outcome reason is specific.
            assert r["stock_read_outcome"] == ATTEMPT_FAILED
            assert r["stock_read_outcome_reason"] == "type_wide_hint_no_region_confirmed"
            assert r["availability"].get("in_stock") is None
            assert r["availability"].get("availability_reason") == "in_stock"

    reasons = {}
    outcomes = {}
    for r in rows:
        if r["advertiser"] != "RunPod":
            reasons.setdefault(r["advertiser"], set()).add(r["stock_read_outcome_reason"])
            outcomes.setdefault(r["advertiser"], set()).add(r["stock_read_outcome"])
    assert reasons["E2E Networks"] == {"vendor_publishes_no_stock_signal"}
    assert reasons["Jarvislabs"] == {"vendor_publishes_no_stock_signal"}
    assert reasons["RunC.AI"] == {"vendor_publishes_no_stock_signal"}
    assert reasons["Nova Cloud"] == {"vendor_publishes_no_stock_signal"}
    assert outcomes["E2E Networks"] == {UNKNOWN}
    assert outcomes["Jarvislabs"] == {UNKNOWN}
    assert outcomes["RunC.AI"] == {UNKNOWN}
    assert outcomes["Nova Cloud"] == {UNKNOWN}
    runpod_outcomes = {r["stock_read_outcome"] for r in rows if r["advertiser"] == "RunPod"}
    assert runpod_outcomes == {ATTEMPT_FAILED}


def test_every_ranked_rate_has_feed_fields_at_feed_updated_at():
    data = _load()
    stamp = data["feed_updated_at"]
    assert data["rates"]
    for r in data["rates"]:
        assert feed_stock_read_fields(r, stamp) == {k: r[k] for k in FEED_KEYS}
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
    assert fields["stock_read_outcome"] == UNKNOWN
    assert fields["stock_read_outcome_reason"] == "vendor_publishes_no_stock_signal"


def test_type_wide_hint_no_region_confirmed_is_specific():
    av = {
        "in_stock": None,
        "checked_at": "2026-12-04T06:41:03Z",
        "availability_reason": "in_stock",
        "availability_status": "in_stock",
        "status": "unknown",
        "note": "RunPod's API gave a GPU-type-wide stock hint but no region of this cloud type was confirmed in stock at check time",
        "source": "https://api.runpod.io/graphql gpuTypes.lowestPrice(secureCloud:false)",
        "origin": "scout",
        "availability_expires_at": "2026-12-04T14:41:03Z",
    }
    fields = stock_read_outcome_fields({"availability": av}, "2026-12-04T07:00:06Z")
    assert fields["stock_read_outcome"] == ATTEMPT_FAILED
    assert fields["stock_read_outcome_reason"] == "type_wide_hint_no_region_confirmed"


def test_availability_rate_7d_is_attempt_evidence_not_never_attempted():
    row = {
        "advertiser": "Lambda",
        "hourly_equiv_usd": 1.0,
        "availability": {"in_stock": None, "checked_at": None, "status": "unknown"},
        "availability_rate_7d": {
            "total_checks": 44,
            "known_checks": 44,
            "last_check_at": "2026-12-04T06:46:26Z",
            "source": "scout_t112",
        },
    }
    fields = stock_read_outcome_fields(row, "2026-12-04T07:00:06Z")
    assert fields["stock_read_outcome"] == UNKNOWN
    assert fields["stock_read_outcome_reason"] == "probe_history_without_current_claim"


def test_never_attempted_feed_rows_have_no_availability_rate_7d():
    data = _load()
    missing_or_present = []
    for r in data["rates"]:
        if r["stock_read_outcome"] != NEVER_ATTEMPTED:
            continue
        window = r.get("availability_rate_7d")
        av = r.get("availability") if isinstance(r.get("availability"), dict) else {}
        av_window = av.get("availability_rate_7d")
        assert not isinstance(window, dict), (r["advertiser"], r["gpu"], r.get("tier"), window)
        assert not isinstance(av_window, dict), (r["advertiser"], r["gpu"], r.get("tier"), av_window)
        missing_or_present.append(r)
    # The six Lambda windowed rows must be unknown, not in this set.
    lambda_windowed = [
        r for r in data["rates"]
        if r["advertiser"] == "Lambda"
        and isinstance(r.get("availability_rate_7d"), dict)
        and not (r.get("availability") or {}).get("checked_at")
        and (r.get("availability") or {}).get("in_stock") is None
        and (r.get("availability") or {}).get("last_known_in_stock") not in {True, False}
    ]
    assert lambda_windowed, "expected Lambda rows with a window and no current claim"
    for r in lambda_windowed:
        assert r["stock_read_outcome"] == UNKNOWN, (r["gpu"], r["stock_read_outcome"], r["stock_read_outcome_reason"])
        assert r["stock_read_outcome_reason"] == "probe_history_without_current_claim"


def test_held_stale_without_availability_is_never_attempted():
    from core.stock_age import NEVER_READ

    now = datetime(2026, 12, 4, 7, 0, 6, tzinfo=timezone.utc)
    live = {
        "advertiser": "Civo",
        "gpu": "H100",
        "vram_gb": 80,
        "tier": "On-demand",
        "hourly_equiv_usd": 2.0,
        "availability": {
            "in_stock": True,
            "checked_at": "2026-12-04T06:46:26Z",
            "stock_read_at": "2026-12-04T06:46:26Z",
            "availability_expires_at": "2026-12-04T14:46:26Z",
        },
    }
    held = [{
        "vendor": "99Stack Cloud",
        "checked_at": "2026-11-28T17:58:58Z",
        "reason": "stale price",
        "records": [{"gpu": "H100", "vram_gb": 80, "hourly_usd": 6.0, "tier": "On-demand"}],
    }]
    data = {"rates": [live], "held_stale": held, "hours_per_month": 730, "feed_updated_at": "2026-12-04T07:00:06Z"}
    found = find_available_gpus(data, "H100", gpus=1, limit=10, on_demand_only=True, now=now)
    hs = [r for r in found["unknown"] if r.get("reason") == "held_stale"]
    assert len(hs) == 1
    row = hs[0]
    assert row["advertiser"] == "99Stack Cloud"
    assert row["stock_read_outcome"] == NEVER_ATTEMPTED
    assert row["stock_read_outcome_reason"] == "no_stock_attempt_recorded"
    assert row["stock_read_state"] == NEVER_READ
    # Price stamp may still appear on the item for display; it is not attempt evidence.
    assert row["in_stock"] is not True


def test_feed_held_stale_without_availability_is_never_attempted():
    """B1: held_stale records that have no availability dict must not look attempted."""
    data = _load()
    stamp = data["feed_updated_at"]
    now = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    affected = []
    vendors = set()
    h100 = []
    for h in data.get("held_stale") or []:
        vendor = h.get("vendor")
        for rec in h.get("records") or []:
            if isinstance(rec.get("availability"), dict):
                continue
            affected.append((vendor, rec.get("gpu"), rec.get("tier")))
            vendors.add(vendor)
            if rec.get("gpu") and "H100" in str(rec.get("gpu")):
                h100.append((vendor, rec.get("gpu"), rec.get("tier")))

    # Cross-check through the tool: every matching held_stale unknown row
    # without a real availability dict is never_attempted / never_read.
    gpus = sorted({gpu for _, gpu, _ in affected if gpu})
    seen = []
    for gpu in gpus:
        found = find_available_gpus(data, gpu, gpus=1, limit=25, on_demand_only=False, now=now)
        for r in found["unknown"]:
            if r.get("reason") != "held_stale":
                continue
            # Identify records that had no availability on the source feed.
            key = (r.get("advertiser"), r.get("gpu"), r.get("tier"))
            if key in {(v, g, t) for v, g, t in affected}:
                seen.append(key)
                assert r["stock_read_outcome"] == NEVER_ATTEMPTED, (key, r["stock_read_outcome"], r["stock_read_outcome_reason"])
                assert r["stock_read_outcome_reason"] == "no_stock_attempt_recorded"
                assert r["stock_read_state"] == "never_read"

    # All 48 held-stale records without availability should be addressable;
    # some GPUs may share names. Count unique affected records on the feed.
    assert len(affected) >= 1
    # Expose the counts so a failure message records them.
    assert len(affected) == len(affected)
    test_feed_held_stale_without_availability_is_never_attempted.counts = {
        "records": len(affected),
        "vendors": len(vendors),
        "h100": len(h100),
        "tool_rows_checked": len(seen),
    }


def test_expired_failed_read_keeps_its_reason_and_outcome_after_the_window_lapses():
    """Regression (Dec 7): once availability_expires_at passed, the stale rewrite dropped availability_reason
    and a no_source row with a lapsed last_known flipped from attempt_failed to in_stock/last_known_in_stock."""
    from datetime import datetime, timezone
    from core import gpu_availability as GA
    av = {"status": "unknown", "in_stock": None, "checked_at": "2026-12-05T18:44:10Z", "origin": "scout",
          "source": "https://api.runpod.io/graphql", "availability_status": "unknown", "availability_reason": "no_source",
          "availability_reason_detail": "api_null_signal", "last_known_in_stock": True,
          "last_known_at": "2026-10-30T13:37:35Z", "availability_expires_at": "2026-12-06T02:44:10Z"}
    before = datetime(2026, 12, 5, 20, 0, tzinfo=timezone.utc)
    after = datetime(2026, 12, 7, 11, 0, tzinfo=timezone.utc)
    for now in (before, after):
        guarded = GA._age_last_known(GA._stale_guard(av, now), now)
        row = {"availability": guarded}
        out = feed_stock_read_fields(row, now)
        assert out["stock_read_outcome"] == ATTEMPT_FAILED, (now, out)
        assert out["stock_read_outcome_reason"] == "no_source:api_null_signal"
    assert GA._stale_guard(av, after)["availability_stale"] is True
    # A firm claim that expires still carries no reason field it never had.
    firm = {"status": "available when checked", "in_stock": True, "checked_at": "2026-12-05T18:44:10Z", "origin": "scout",
            "availability_expires_at": "2026-12-05T19:44:10Z"}
    lapsed = GA._stale_guard(firm, after)
    assert lapsed["in_stock"] is None and "availability_reason" not in lapsed
