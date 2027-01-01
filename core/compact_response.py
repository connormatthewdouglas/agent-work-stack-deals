"""Astra Phase 2 (Review.md, "What would make me integrate the MCP"): opt-in compact decision response.

compact=false (default) leaves every response byte-for-byte as before. compact=true, on find_available_gpus and
compare_gpu_prices only, is applied AFTER contract.finalize, so it works the same in brief and full mode:

- rows keep only decision fields (rate_id, provider, GPU, memory, price, quantity, tier, stock state, stock scope
  and expiry, source_url, rent_url); null values are left off compact rows (absent means null in the full row);
- unknown rows are not listed: unknown=[] with unknown_rows_omitted, the counts by reason stay, and
  unknown_cursor says how to list them (compact=false, include_unknown=true);
- bulky forensic blocks (provider outage records and history, quantity pricing, distinct stock-check counts,
  per-row trend / 7-day availability history) are left out and named in compact_omitted with their counts;
- staleness stays visible: as_of / served_at / feed age fields and retrieval status are kept.

Nothing is dropped silently: every omitted list is counted in compact_omitted or unknown_rows_omitted.
Ranking, counts, quote math and receipts are never changed.
"""
from __future__ import annotations

import json

COMPACT_TOOLS = ("find_available_gpus", "compare_gpu_prices")

_FIND_ROW = (
    "rate_id", "advertiser", "gpu", "vram_gb", "tier", "hourly_usd", "min_gpus", "gpu_count",
    "requested_gpus", "instances_for_requested", "allocated_gpus_for_requested",
    "bill_for_requested_gpus_usd_per_hour", "serves_requested_gpus",
    "in_stock", "reason", "unknown_recoverability", "stock_read_state", "stock_read_outcome",
    "stock_age_hours", "stock_guard_hours", "availability_expires_at", "availability_expires_claim",
    "last_known_in_stock", "last_known_at", "checked_at", "source_url", "rent_url", "rent_here",
    "provider_outage_ref", "caller_cutoff_hours", "horizon_bucket",
)
_CMP_ROW = (
    "rank", "rate_id", "advertiser", "gpu", "vram_gb", "tier", "hourly_usd", "min_gpus",
    "in_stock", "availability_status", "availability_reason", "stock_read_outcome",
    "availability_expires_at", "availability_expires_claim", "last_known_in_stock", "last_known_at",
    "checked_at", "interruptible", "source_url", "rent_url", "rent_here", "provider_outage_ref",
)
_FIND_TOP = (
    "ok", "mode", "gpu", "gpus", "as_of", "availability_collected_at", "on_demand_only",
    "count", "available_total", "sold_out_total", "unknown_total",
    "available", "sold_out", "unknown",
    "unknown_by_reason", "unknown_recoverable_count", "unknown_unrecoverable_count",
    "unknown_recoverable_by_reason", "unknown_unrecoverable_by_reason",
    "include_unknown", "unknown_rows_included", "unknown_rows_omitted",
    "unknown_by_vendor",
    "needed_from", "needed_until", "available_past_horizon_total", "available_expires_before_horizon_total",
    "available_no_expiry_total",
    "max_stock_age_hours", "excluded_by_caller_cutoff", "caller_cutoff_note",
    "term", "term_filter_applied", "excluded_by_term", "term_filter_note",
    "served_at", "served_at_basis", "feed_age_seconds", "feed_age_minutes", "feed_age_null_reason",
    "newest_row_checked_at", "feed_lag_minutes", "feed_lag_null_reason",
    "referral_disclosure", "retrieval", "monitor_hint", "empty_reason",
)
_CMP_TOP = (
    "ok", "mode", "gpu", "gpus", "summary", "scope", "count", "total", "results",
    "unknown_count", "unknown_recoverable_count", "unknown_unrecoverable_count", "unknown_count_basis",
    "unknown_counts_null_reason",
    "constraints", "on_demand_only", "on_demand_fallback", "brief_trimmed",
    "excluded_non_on_demand", "excluded_reserved", "excluded_serverless", "excluded_stale", "stale_prices_in",
    "min_gpus_unmet", "usable_memory_filter",
    "term", "term_filter_applied", "excluded_by_term", "term_filter_note",
    "data_checked_at", "served_at", "served_at_basis", "feed_age_seconds", "feed_age_minutes",
    "feed_age_null_reason", "newest_row_checked_at", "feed_lag_minutes", "feed_lag_null_reason",
    "referral_disclosure", "retrieval", "monitor_hint",
)
_FIND_LISTS = ("available", "sold_out", "unknown")
_P126_COMPACT_ENTRY = (
    "advertiser", "count", "by_reason", "probe_attempted_at", "probe_attempted_at_null_reason",
    "stale_after", "stale_after_null_reason",
)
_HORIZON_LISTS = ("available_past_horizon", "available_expires_before_horizon", "available_no_expiry")


def _bytes(x) -> int:
    return len(json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _row(row, keys):
    if not isinstance(row, dict):
        return row
    return {k: row[k] for k in keys if k in row and row[k] is not None}


def _retrieval(r):
    """Keep retrieval health (status, stale cache) without per-feed timestamps."""
    if not isinstance(r, dict):
        return r
    out = {"status": r.get("status")}
    feeds = r.get("feeds")
    if isinstance(feeds, list):
        out["feeds"] = [{k: f.get(k) for k in ("feed", "retrieval", "stale_cache") if k in f}
                        for f in feeds if isinstance(f, dict)]
    return out


# last_known_* repeats the row's current stock read when the latest read is the last known one. On a compact row the
# repeat is left off only when it is identical, and the omission is declared in compact_omitted; a last-known value
# that differs from the current read (e.g. a stale or unknown row) is always kept.
_LAST_KNOWN_REPEAT = (("last_known_at", "checked_at"), ("last_known_in_stock", "in_stock"))


def _drop_repeated_last_known(row):
    if not isinstance(row, dict):
        return row, []
    dropped = []
    for lk, cur in _LAST_KNOWN_REPEAT:
        if lk in row and cur in row and row[lk] == row[cur] and type(row[lk]) is type(row[cur]):
            row = {k: v for k, v in row.items() if k != lk}
            dropped.append(lk)
    return row, dropped


def apply_compact(tool: str, out: dict) -> dict:
    """Return the compact decision view of a finalized find_available_gpus / compare_gpu_prices response."""
    if tool not in COMPACT_TOOLS or not isinstance(out, dict) or out.get("ok") is False or "error" in out:
        return out
    if "outcome" in out:
        # Build the compact view from the response without the additive annotations: a non-empty, non-truncated
        # compact answer is byte-identical to the view before those annotations. Errors return above unchanged.
        from . import outcome_envelope
        res = apply_compact(tool, outcome_envelope.strip_for_compact(tool, out))
        return outcome_envelope.slim_compact(tool, res, out)
    before = _bytes(out)
    omitted: dict = {}
    if tool == "find_available_gpus":
        res = {k: out[k] for k in _FIND_TOP if k in out}
        repeated: dict = {}
        rent_here_dropped = 0
        requested_dropped = 0
        claim_dropped = 0
        for k in _FIND_LISTS:
            if isinstance(res.get(k), list):
                trimmed = []
                for r in res[k]:
                    row, dropped = _drop_repeated_last_known(_row(r, _FIND_ROW))
                    # rent_here is the constant label "Rent here" next to rent_url; compact keeps rent_url only.
                    if row.get("rent_here") == "Rent here" and row.get("rent_url"):
                        row = {kk: v for kk, v in row.items() if kk != "rent_here"}
                        if k != "unknown":
                            rent_here_dropped += 1
                    # requested_gpus repeats the response's top-level gpus on every row.
                    if "requested_gpus" in row and "gpus" in res and row["requested_gpus"] == res["gpus"]:
                        row = {kk: v for kk, v in row.items() if kk != "requested_gpus"}
                        if k != "unknown":
                            requested_dropped += 1
                    # availability_expires_claim "checked_at" only says the expiry counts from checked_at, which the row keeps.
                    if row.get("availability_expires_claim") == "checked_at" and row.get("availability_expires_at") \
                            and row.get("checked_at"):
                        row = {kk: v for kk, v in row.items() if kk != "availability_expires_claim"}
                        if k != "unknown":
                            claim_dropped += 1
                    trimmed.append(row)
                    if k != "unknown":  # unknown rows are not listed in compact, so they are not counted here
                        for d in dropped:
                            repeated[d] = repeated.get(d, 0) + 1
                res[k] = trimmed
        if repeated or rent_here_dropped or requested_dropped or claim_dropped:
            omitted["repeated_row_fields"] = {
                **({"fields": {d: repeated[d] for d, _ in _LAST_KNOWN_REPEAT if d in repeated}} if repeated else {}),
                **({"rent_here": rent_here_dropped} if rent_here_dropped else {}),
                **({"requested_gpus": requested_dropped} if requested_dropped else {}),
                **({"availability_expires_claim": claim_dropped} if claim_dropped else {}),
                "rule": "repeats of checked_at / in_stock / top-level gpus, the constant rent_here label, and claim checked_at",
                "see": "compact=false (same arguments)",
            }
        # P126: compact keeps the per-vendor unknown roll-up, trimmed to the decision fields so the compact
        # byte budget holds. Null times keep their explicit null reason; compact=false has every field.
        if isinstance(res.get("unknown_by_vendor"), list):
            full_entries = res["unknown_by_vendor"]
            res["unknown_by_vendor"] = [
                {k: e[k] for k in _P126_COMPACT_ENTRY if k in e} if isinstance(e, dict) else e
                for e in full_entries
            ]
            dropped = sorted({k for e in full_entries if isinstance(e, dict) for k in e if k not in _P126_COMPACT_ENTRY})
            if dropped:
                omitted["unknown_by_vendor_fields"] = {"fields": dropped, "see": "compact=false (same arguments)"}
        unknown_listed = len(out.get("unknown") or []) if isinstance(out.get("unknown"), list) else 0
        already_omitted = out.get("unknown_rows_omitted") or 0
        res["unknown"] = []
        res["unknown_rows_included"] = False
        res["unknown_rows_omitted"] = unknown_listed + (already_omitted if isinstance(already_omitted, int) else 0)
        total = out.get("unknown_total")
        res["unknown_cursor"] = {
            "unknown_total": total,
            "unknown_rows_omitted": res["unknown_rows_omitted"],
            "list_with": {"compact": False, "include_unknown": True},
            "note": ("Compact mode lists no unknown rows. unknown_total and the counts by reason are unchanged. "
                     "Repeat this call with compact=false and include_unknown=true to list the unknown rows."),
        }
        for k in _HORIZON_LISTS:
            v = out.get(k)
            if isinstance(v, list) and v:
                omitted[k] = {"rows": len(v), "see": "compact=false (same arguments)"}
        if isinstance(out.get("excluded_min_gpus"), list) and out["excluded_min_gpus"]:
            omitted["excluded_min_gpus"] = {"rows": len(out["excluded_min_gpus"]), "see": "mode=full, compact=false"}
    else:
        res = {k: out[k] for k in _CMP_TOP if k in out}
        if isinstance(res.get("results"), list):
            res["results"] = [_row(r, _CMP_ROW) for r in res["results"]]
        if isinstance(out.get("excluded_min_gpus"), list) and out["excluded_min_gpus"]:
            omitted["excluded_min_gpus"] = {"rows": len(out["excluded_min_gpus"]), "see": "mode=full, compact=false"}
        if isinstance(out.get("stale_prices"), list) and out["stale_prices"]:
            omitted["stale_prices"] = {"rows": len(out["stale_prices"]), "see": "mode=full, compact=false"}
    if "retrieval" in res:
        res["retrieval"] = _retrieval(res["retrieval"])
    for k in ("provider_outages", "provider_partial_outages", "provider_outage_history"):
        v = out.get(k)
        if isinstance(v, list) and v:
            omitted[k] = {"records": len(v)}
        elif isinstance(v, dict) and v:
            omitted[k] = {"records": len(v)}
    for k in ("quantity_pricing", "distinct_stock_check_counts", "cheapest_per_stock_check",
              "cheapest_by_form_factor", "batch_due_ledger", "methodology", "model_identity"):
        if k in out and out[k] not in (None, [], {}):
            omitted[k] = "see compact=false"
    other = [k for k in out if k not in res and k not in omitted and k not in _HORIZON_LISTS
             and k not in ("excluded_min_gpus", "stale_prices")]
    if other:
        omitted["other_fields"] = sorted(other)
    res["compact"] = True
    res["compact_omitted"] = omitted
    res["compact_note"] = (
        "Compact decision view: rows keep decision fields only, and a field absent from a compact row was null "
        "or not part of the decision view. Unknown rows are counted, not listed (see unknown_cursor). "
        "compact_omitted names every block left out. Repeat with compact=false for the complete response.")
    if tool == "compare_gpu_prices":
        res["compact_note"] = res["compact_note"].replace(" Unknown rows are counted, not listed (see unknown_cursor).", "")
    res["compact_bytes_before"] = before
    res["compact_bytes"] = 0
    for _ in range(3):
        n = _bytes(res)
        if n == res["compact_bytes"]:
            break
        res["compact_bytes"] = n
    return res
