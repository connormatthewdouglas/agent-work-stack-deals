"""Self-contained synthetic tests for Dec 30 core release:
- stock-guard receipts (stock_guard_basis_source, guard_unproven_until, stock_guard_sample_window, last_probe_failed_at)
- unknown-stock timing (unknown_since, held_stale_until, held_stale_end_condition)
- extended ranking_basis (delta_usd, delta_pct, ranking_basis_version, reason_enum, outage_until, basis_coverage)
- classification-first get_price_changes summaries (windowed and cursor-paged)
- non-interruptible price tie-breaking in compare_gpu_prices (RTX 5090 $0.50, RTX 3090 $0.16, cross-vendor)
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import contract, cost_per_job, deals, freshness_guard as FG
from core.ids import rate_id
from core.stale_planning import brief_estimate

NOW = datetime(2026, 12, 30, 18, 0, 0, tzinfo=timezone.utc)
NOW_Z = "2026-12-30T18:00:00Z"
FRESH_Z = "2026-12-30T17:30:00Z"
STALE_READ_Z = "2026-12-30T06:00:00Z"
STALE_EXP_Z = "2026-12-30T14:00:00Z"


def _rate(vendor: str, gpu: str, hourly: float, *, tier: str = "On-demand",
          interruptible: bool = False, vram_gb: int = 80, av: dict | None = None,
          node_id: str | None = None, tier_class: str | None = None) -> dict:
    r = {
        "advertiser": vendor,
        "vendor": vendor,
        "gpu": gpu,
        "vram_gb": vram_gb,
        "gpu_count": 1,
        "min_gpus": 1,
        "tier": tier,
        "hourly_equiv_usd": hourly,
        "price_usd": hourly,
        "unit": "hour",
        "interruptible": interruptible,
        "verified_at": FRESH_Z,
        "checked_at": FRESH_Z,
        "source_url": f"https://example.com/{vendor.lower().replace(' ', '-')}",
    }
    if av is not None:
        r["availability"] = av
    if node_id is not None:
        r["node_id"] = node_id
    if tier_class is not None:
        r["tier_class"] = tier_class
    return r


def _validate(tool: str, payload: dict, mode: str = "full") -> dict:
    if tool == "estimate_job_cost":
        payload = {**payload, "quote_id": "q_0123456789abcdef0123", "issued_at": NOW_Z}
    out = contract.finalize(tool, payload, mode)
    jsonschema.validate(json.loads(json.dumps(out)), contract.output_schema(tool))
    return out


# ---------- 1 & 2: Stock-guard receipts and unknown/held_stale timing ----------

def test_stock_guard_basis_source_and_unproven_and_sample_window():
    rates = [
        _rate("DefaultNoGap", "H100", 2.10, av={
            "in_stock": True, "checked_at": FRESH_Z, "stock_read_at": FRESH_Z,
            "availability_status": "in_stock", "max_age_source": "fallback",
        }),
        _rate("DefaultWithGap", "H100", 2.20, av={
            "in_stock": True, "checked_at": FRESH_Z, "stock_read_at": FRESH_Z,
            "availability_status": "in_stock", "max_age_source": "fallback",
            "first_read_at": "2026-12-30T17:20:00Z",
            "second_read_at": FRESH_Z,
            "second_read_gap_s": 600.0,
        }),
        _rate("VendorClaim", "H100", 2.30, av={
            "in_stock": True, "checked_at": FRESH_Z, "stock_read_at": FRESH_Z,
            "availability_status": "in_stock", "max_age_hours": 1.0,
            "max_age_source": "provider", "availability_expires_at": "2026-12-30T18:30:00Z",
        }),
        _rate("PolicyClaim", "H100", 2.35, av={
            "in_stock": True, "checked_at": FRESH_Z, "stock_read_at": FRESH_Z,
            "availability_status": "in_stock", "max_age_hours": 1.0,
            "max_age_source": "policy", "availability_expires_at": "2026-12-30T18:30:00Z",
        }),
        _rate("UnsourcedClaim", "H100", 2.36, av={
            "in_stock": True, "checked_at": FRESH_Z, "stock_read_at": FRESH_Z,
            "availability_status": "in_stock", "max_age_hours": 1.0,
            "availability_expires_at": "2026-12-30T18:30:00Z",
        }),
        _rate("RecheckBound", "H100", 2.40, av={
            "in_stock": True, "checked_at": FRESH_Z, "stock_read_at": FRESH_Z,
            "availability_status": "in_stock", "max_age_hours": 2.0,
            "max_age_source": "observed_recheck_gap",
            "recheck_sample_window": {"from": "2026-12-29T18:00:00Z", "to": FRESH_Z, "n_rechecks": 12},
        }),
        _rate("RecheckBoundNoWin", "H100", 2.50, av={
            "in_stock": True, "checked_at": FRESH_Z, "stock_read_at": FRESH_Z,
            "availability_status": "in_stock", "max_age_hours": 3.0,
            "max_age_source": "observed_recheck_gap",
        }),
    ]
    feed = {"feed_updated_at": NOW_Z, "rates": rates, "held_stale": []}
    out = _validate("find_available_gpus", deals.find_available_gpus(feed, "H100", now=NOW), "full")
    by_v = {r["advertiser"]: r for r in out["available"]}

    r0 = by_v["DefaultNoGap"]
    assert r0["stock_guard_basis"] == FG.BASIS_DEFAULT
    assert r0["stock_guard_basis_source"] == "default"
    assert r0["guard_unproven_until"]["last_observed_recheck_gap_seconds"] is None
    assert r0["guard_unproven_until"]["last_observed_recheck_gap_null_reason"] == "no_recheck_gap_recorded"
    assert r0["guard_unproven_until"]["n_rechecks"] is None
    assert r0["guard_unproven_until"]["n_rechecks_null_reason"] == "no_recheck_count_recorded"
    assert r0["stock_guard_sample_window"] is None

    r1 = by_v["DefaultWithGap"]
    assert r1["stock_guard_basis_source"] == "default"
    assert r1["guard_unproven_until"]["last_observed_recheck_gap_seconds"] == 600.0
    assert r1["guard_unproven_until"]["last_observed_recheck_gap_null_reason"] is None
    assert r1["guard_unproven_until"]["n_rechecks"] == 1

    r2 = by_v["VendorClaim"]
    assert r2["stock_guard_basis"] == FG.BASIS_SHORTER
    assert r2["stock_guard_basis_source"] == "vendor_claim"
    assert r2["guard_unproven_until"] is None
    assert r2["stock_guard_sample_window"] is None

    assert by_v["PolicyClaim"]["stock_guard_basis_source"] == "policy"
    assert by_v["UnsourcedClaim"]["stock_guard_basis_source"] is None
    assert by_v["UnsourcedClaim"]["stock_guard_basis_source_null_reason"] == "claim_lifetime_source_not_recorded"

    r3 = by_v["RecheckBound"]
    assert r3["stock_guard_basis_source"] == "observed_recheck_gap"
    assert r3["guard_unproven_until"] is None
    assert r3["stock_guard_sample_window"] == {
        "from": "2026-12-29T18:00:00Z", "to": FRESH_Z, "n_rechecks": 12
    }

    r4 = by_v["RecheckBoundNoWin"]
    assert r4["stock_guard_basis_source"] == "observed_recheck_gap"
    assert r4["stock_guard_sample_window"] is None
    assert r4["stock_guard_sample_window_null_reason"] == "no_sample_window_recorded"


def test_unknown_since_and_held_stale_timing():
    rates = [
        _rate("StaleRow", "H100", 2.00, av={
            "origin": "scout", "in_stock": True, "checked_at": STALE_READ_Z, "stock_read_at": STALE_READ_Z,
            "availability_expires_at": STALE_EXP_Z, "availability_status": "in_stock",
        }),
        _rate("NeverReadRow", "H100", 2.10, av={}),
        _rate("CutoffRow", "H100", 2.20, av={
            "in_stock": True, "checked_at": "2026-12-30T16:00:00Z",
            "stock_read_at": "2026-12-30T16:00:00Z", "availability_status": "in_stock",
        }),
    ]
    held_stale = [
        {
            "vendor": "HeldWithFailTs",
            "source_url": "https://example.com/held-fail",
            "checked_at": "2026-12-28T10:00:00Z",
            "expired": True,
            "reason": "Cited price $2.50 no longer listed at 2026-12-29T15:10:00+00:00; held until re-cited.",
            "records": [{"gpu": "H100", "vram_gb": 80, "hourly_usd": 2.50, "tier": "On-demand"}],
        },
        {
            "vendor": "HeldNoFailTs",
            "source_url": "https://example.com/held-no-ts",
            "checked_at": "2026-12-20T10:00:00Z",
            "expired": False,
            "reason": "Manual snapshot not re-verified for > 2 days",
            "records": [{"gpu": "H100", "vram_gb": 80, "hourly_usd": 2.60, "tier": "On-demand"}],
        },
        {
            "vendor": "HeldScheduled",
            "source_url": "https://example.com/held-sched",
            "checked_at": "2026-12-29T10:00:00Z",
            "held_since": "2026-12-29T11:00:00Z",
            "last_probe_failed_at": "2026-12-30T12:00:00Z",
            "held_stale_until": "2026-12-31T00:00:00Z",
            "expired": False,
            "reason": "Held for scheduled re-check",
            "records": [{"gpu": "H100", "vram_gb": 80, "hourly_usd": 2.70, "tier": "On-demand"}],
        },
    ]
    feed = {"feed_updated_at": NOW_Z, "rates": rates, "held_stale": held_stale}
    out = _validate(
        "find_available_gpus",
        deals.find_available_gpus(feed, "H100", now=NOW, max_stock_age_hours=1.0),
        "full",
    )
    by_v = {r["advertiser"]: r for r in out["unknown"]}

    # Stale row: unknown since expiry
    assert by_v["StaleRow"]["reason"] == "stale"
    assert by_v["StaleRow"]["unknown_since"] == STALE_EXP_Z
    assert by_v["StaleRow"]["unknown_since_basis"] == "stock_claim_expired_at"

    # Never read row: null with honest reason
    assert by_v["NeverReadRow"]["unknown_since"] is None
    assert by_v["NeverReadRow"]["unknown_since_null_reason"] == "never_had_firm_stock_read"

    # Caller cutoff row: unknown since read + cutoff
    assert by_v["CutoffRow"]["reason"] == "caller_cutoff"
    assert by_v["CutoffRow"]["unknown_since"] == "2026-12-30T17:00:00Z"
    assert by_v["CutoffRow"]["unknown_since_basis"] == "caller_cutoff_elapsed_at"

    # A timestamp in free-text reason is not evidence of a failed probe or of when the hold began.
    hf = by_v["HeldWithFailTs"]
    assert hf["reason"] == "held_stale"
    assert hf["last_probe_failed_at"] is None
    assert hf["last_probe_failed_at_null_reason"] == "no_probe_failure_timestamp_recorded"
    assert hf["unknown_since"] is None
    assert hf["unknown_since_null_reason"] == "held_stale_start_not_recorded"
    assert hf["held_stale_until"] is None
    assert hf["held_stale_until_null_reason"] == "event_driven_until_reverified"
    assert hf["held_stale_end_condition"] == "reverified_price_check"
    assert hf["held_stale_expired"] is True

    # held_stale without failure timestamp: never invents from price checked_at
    hn = by_v["HeldNoFailTs"]
    assert hn["last_probe_failed_at"] is None
    assert hn["last_probe_failed_at_null_reason"] == "no_probe_failure_timestamp_recorded"
    assert hn["unknown_since"] is None
    assert hn["unknown_since_null_reason"] == "held_stale_start_not_recorded"
    assert hn["held_stale_until"] is None
    assert hn["held_stale_expired"] is False

    # held_stale with explicit scheduled expiry
    hs = by_v["HeldScheduled"]
    assert hs["last_probe_failed_at"] == "2026-12-30T12:00:00Z"
    assert hs["unknown_since"] == "2026-12-29T11:00:00Z"
    assert hs["unknown_since_basis"] == "held_since"
    assert hs["held_stale_until"] == "2026-12-31T00:00:00Z"
    assert hs["held_stale_end_condition"] == "scheduled_expiry"


# ---------- 3: Extended ranking_basis on estimate_job_cost ----------

def test_ranking_basis_deltas_version_enum_outage_until_and_coverage():
    # Rank 1: confirmed on-demand at $3.00/hr -> $24.00 for 8h
    # Cheaper unverified rows (2 of them -> coverage is partial when both in top_n)
    # Cheaper active outage with published outage_until and one without
    r_top = _rate("AlphaCloud", "H100", 3.00, tier="On-demand", av={
        "in_stock": True, "checked_at": FRESH_Z, "stock_read_at": FRESH_Z,
    })
    r_unver_1 = _rate("BetaCloud", "H100", 2.00, tier="On-demand", av={})
    r_unver_2 = _rate("GammaCloud", "H100", 2.50, tier="On-demand", av={})
    r_oos = _rate("DeltaCloud", "H100", 1.50, tier="On-demand", av={
        "in_stock": False, "checked_at": FRESH_Z, "stock_read_at": FRESH_Z,
    })
    r_cut = _rate("EpsilonCloud", "H100", 2.75, tier="On-demand", av={"in_stock": False, "checked_at": FRESH_Z, "stock_read_at": FRESH_Z})

    feed = {"feed_updated_at": NOW_Z, "rates": [r_top, r_unver_1, r_unver_2, r_oos, r_cut]}
    full = _validate("estimate_job_cost", cost_per_job.estimate_job_cost(feed, "H100", job_hours=8, top_n=4, now=NOW), "full")
    brief = _validate("estimate_job_cost", cost_per_job.estimate_job_cost(feed, "H100", job_hours=8, top_n=4, now=NOW), "brief")

    rb = full["ranking_basis"]
    assert rb["ranking_basis_version"] == cost_per_job.RANKING_BASIS_VERSION == "1.1"
    assert rb["reason_enum"] == list(cost_per_job.RANKING_REASON_ENUM)
    # GammaCloud ($20.00) is cheaper than rank 1 ($24.00) and in note_rows, not listed separately -> partial
    assert rb["basis_coverage"] == "partial"
    assert brief["ranking_basis"]["ranking_basis_version"] == "1.1"
    assert brief["ranking_basis"]["reason_enum"] == rb["reason_enum"]
    assert brief["ranking_basis"]["basis_coverage"] == "partial"

    # Check exact delta_usd and delta_pct on full entries
    by_reason = {e["reason"]: e for e in rb["cheaper_ranked_lower"]}
    assert "stock_unverified" in by_reason and "sold_out" in by_reason
    # BetaCloud: $16.00 vs $24.00 -> delta_usd = -8.0, delta_pct = -33.33
    assert by_reason["stock_unverified"]["delta_usd"] == -8.0
    assert by_reason["stock_unverified"]["delta_pct"] == -33.33
    # DeltaCloud: $12.00 vs $24.00 -> delta_usd = -12.0, delta_pct = -50.0
    assert by_reason["sold_out"]["delta_usd"] == -12.0
    assert by_reason["sold_out"]["delta_pct"] == -50.0

    # Excluded entry (cut_by_top_n) also carries delta_usd and delta_pct in full mode
    assert len(full["cheaper_excluded"]) == 1
    ex = full["cheaper_excluded"][0]
    assert ex["reason"] == "cut_by_top_n"
    assert ex["delta_usd"] == -2.0
    assert ex["delta_pct"] == -8.33

    # Complete coverage when every cheaper row is accounted for
    feed_complete = {"feed_updated_at": NOW_Z, "rates": [r_top, r_unver_1, r_oos]}
    full_c = _validate("estimate_job_cost", cost_per_job.estimate_job_cost(feed_complete, "H100", job_hours=8, top_n=5, now=NOW), "full")
    assert full_c["ranking_basis"]["basis_coverage"] == "complete"


def test_ranking_basis_active_outage_outage_until():
    from core.provider_outage import outage_id, rate_key
    r_top = _rate("AlphaCloud", "H100", 3.00, tier="On-demand", av={
        "in_stock": True, "checked_at": FRESH_Z, "stock_read_at": FRESH_Z,
    })
    r_out = _rate("OutageCloud", "H100", 1.80, tier="On-demand", av={
        "in_stock": True, "checked_at": FRESH_Z, "stock_read_at": FRESH_Z,
    })
    oid = outage_id("OutageCloud", "On-demand")
    r_out["provider_outage_ref"] = oid

    # Case A: outage has no published end time -> outage_until is None with reason
    feed_no_end = {
        "feed_updated_at": NOW_Z,
        "rates": [r_top, r_out],
        "provider_outages": [{
            "id": oid, "vendor": "OutageCloud", "tier": "On-demand",
            "status": "active", "affected_keys": [rate_key(r_out)],
            "detected_at": "2026-12-30T15:00:00Z", "reason": "API 503",
        }],
    }
    out_a = cost_per_job.estimate_job_cost(feed_no_end, "H100", job_hours=8, top_n=5, now=NOW)
    e_a = out_a["ranking_basis"]["cheaper_ranked_lower"][0]
    assert e_a["reason"] == "active_outage"
    assert e_a["outage_until"] is None
    assert e_a["outage_until_null_reason"] == "no_end_time_published"

    # Case B: outage publishes expected_end_at -> normalized to UTC Z
    feed_with_end = {
        "feed_updated_at": NOW_Z,
        "rates": [r_top, r_out],
        "provider_outages": [{
            "id": oid, "vendor": "OutageCloud", "tier": "On-demand",
            "status": "active", "affected_keys": [rate_key(r_out)],
            "detected_at": "2026-12-30T15:00:00Z",
            "expected_end_at": "2026-12-30T22:00:00+00:00",
            "reason": "Scheduled maintenance",
        }],
    }
    out_b = cost_per_job.estimate_job_cost(feed_with_end, "H100", job_hours=8, top_n=5, now=NOW)
    e_b = out_b["ranking_basis"]["cheaper_ranked_lower"][0]
    assert e_b["reason"] == "active_outage"
    assert e_b["outage_until"] == "2026-12-30T22:00:00Z"
    assert "outage_until_null_reason" not in e_b


# ---------- 4: Classification-first get_price_changes summary ----------

def test_price_changes_summary_leads_with_classification_split_unknowns_first_total_last():
    changes = [
        {"date": "2026-12-30", "seq": 1, "event_id": "e1", "advertiser": "V1", "gpu": "H100",
         "tier": "On-demand", "change": "down", "old_hourly_usd": 3.0, "new_hourly_usd": 2.5,
         "from_hourly_usd": 3.0, "to_hourly_usd": 2.5,
         "same_node": True, "verified_at": FRESH_Z, "source_url": "https://example.com/1"},
        {"date": "2026-12-30", "seq": 2, "event_id": "e2", "advertiser": "V2", "gpu": "H100",
         "tier": "On-demand", "change": "up", "old_hourly_usd": 2.0, "new_hourly_usd": 2.4,
         "from_hourly_usd": 2.0, "to_hourly_usd": 2.4,
         "same_node": False, "verified_at": FRESH_Z, "source_url": "https://example.com/2"},
        {"date": "2026-12-30", "seq": 3, "event_id": "e3", "advertiser": "V3", "gpu": "H100",
         "tier": "On-demand", "change": "down", "old_hourly_usd": 2.9, "new_hourly_usd": 2.7,
         "from_hourly_usd": 2.9, "to_hourly_usd": 2.7,
         "same_node": None, "verified_at": FRESH_Z, "source_url": "https://example.com/3"},
        {"date": "2026-12-30", "seq": 4, "event_id": "e4", "advertiser": "V4", "gpu": "H100",
         "tier": "On-demand", "change": "new", "new_hourly_usd": 2.2, "to_hourly_usd": 2.2,
         "verified_at": FRESH_Z, "source_url": "https://example.com/4"},
    ]
    latest = {"date": "2026-12-30", "previous_date": "2026-12-29", "changes": changes}
    history = {"first_snapshot": "2026-12-29", "last_snapshot": "2026-12-30", "changes": changes}

    # Windowed summary
    win = _validate("get_price_changes", deals.price_changes(latest, None, limit=50), "full")
    s_win = win["summary"]
    assert s_win.startswith("1 unknown or unclassified, 1 new offers or listings, 1 replacements (different node), 1 same-node price down ")
    assert s_win.endswith("(4 tracked GPU change(s) between 2026-12-29 and 2026-12-30 in total).")
    # Structured fields unchanged
    assert win["total"] == 4
    assert win["price_drops"] == 2
    assert win["price_rises"] == 1
    assert win["newly_tracked"] == 1

    # Cursor-paged summary
    first_page = deals.price_changes(None, history, since="2026-12-29", limit=2)
    cur = _validate("get_price_changes", deals.price_changes(None, history, cursor=first_page["next_cursor"], limit=2), "full")
    s_cur = cur["summary"]
    assert s_cur.startswith("0 unknown or unclassified, 1 replacements (different node), 1 same-node price down ")
    assert "tracked GPU change(s) after the cursor in total)." in s_cur
    assert "More available: call again with next_cursor." in s_cur


# ---------- 5: Non-interruptible tie-break in compare_gpu_prices ----------

def test_non_interruptible_wins_rtx_5090_050_tie():
    # Give spot a lexicographically smaller rate_id via node_id/tier so only the tie-break fixes order
    spot = _rate("Lium", "RTX 5090", 0.50, tier="Marketplace spot node (interruptible)",
                 interruptible=True, vram_gb=32, node_id="00000000-0000-0000-0000-000000000001",
                 tier_class="interruptible")
    secure = _rate("Lium", "RTX 5090", 0.50, tier="Marketplace secure node",
                   interruptible=False, vram_gb=32, node_id="ffffffff-ffff-ffff-ffff-ffffffffffff",
                   tier_class="marketplace")
    for order in ([spot, secure], [secure, spot]):
        out = _validate("compare_gpu_prices", deals.compare_gpu_prices({"feed_updated_at": NOW_Z, "rates": order}, "RTX 5090", on_demand_only=False, now=NOW), "full")
        assert out["results"][0]["tier"] == "Marketplace secure node"
        assert out["results"][0]["interruptible"] is False
        assert out["results"][1]["tier"] == "Marketplace spot node (interruptible)"
        assert out["results"][1]["interruptible"] is True


def test_non_interruptible_wins_rtx_3090_016_tie_and_rate_id_breaks_remaining_tie():
    spot = _rate("Lium", "RTX 3090", 0.16, tier="Marketplace spot node (interruptible)",
                 interruptible=True, vram_gb=24, node_id="00000000-0000-0000-0000-000000000001",
                 tier_class="interruptible")
    sec_a = _rate("Lium", "RTX 3090", 0.16, tier="Marketplace secure node",
                  interruptible=False, vram_gb=24, node_id="aaaa", tier_class="marketplace")
    sec_b = _rate("Lium", "RTX 3090", 0.16, tier="Marketplace secure node (lowest minimum bill)",
                  interruptible=False, vram_gb=24, node_id="bbbb", tier_class="marketplace")
    want_sec_ids = sorted([rate_id(sec_a), rate_id(sec_b)])

    for order in ([spot, sec_b, sec_a], [sec_a, spot, sec_b], [sec_b, sec_a, spot]):
        out = deals.compare_gpu_prices({"feed_updated_at": NOW_Z, "rates": order}, "RTX 3090", on_demand_only=False, now=NOW)
        ids = [r["rate_id"] for r in out["results"]]
        assert ids[:2] == want_sec_ids
        assert ids[2] == rate_id(spot)
        assert out["results"][0]["interruptible"] is False
        assert out["results"][1]["interruptible"] is False
        assert out["results"][2]["interruptible"] is True


def test_non_interruptible_beats_spot_across_vendors_on_price_tie():
    # Vendor "AlphaSpot" sorts alphabetically before "ZetaOnDemand", but on-demand must still win the tie
    spot = _rate("AlphaSpot", "H100", 1.99, tier="Spot (interruptible)", interruptible=True)
    od = _rate("ZetaOnDemand", "H100", 1.99, tier="On-demand", interruptible=False)
    for order in ([spot, od], [od, spot]):
        out = deals.compare_gpu_prices({"feed_updated_at": NOW_Z, "rates": order}, "H100", on_demand_only=False, now=NOW)
        assert out["results"][0]["advertiser"] == "ZetaOnDemand"
        assert out["results"][1]["advertiser"] == "AlphaSpot"
