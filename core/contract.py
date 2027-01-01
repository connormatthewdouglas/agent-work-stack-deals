"""MCP output contract (T36): typed output schemas, a stable error envelope, and brief/full modes.

Every tool result has `ok` (bool). Success: ok=true, mode, plus the tool's fields (mode="full" is unchanged
output; mode="brief" keeps only the essential fields). Failure: ok=false and error={code, message} with code
from ERROR_CODES. Shared by the stdio server and the hosted worker (both import this module).
"""
from __future__ import annotations

import copy
import json

from . import arg_hints
from . import golinks
from . import node_identity
from . import node_series as _node_series
from .check_receipt import strip_raw_collector_fields  # P95 B1

ERROR_CODES = ("invalid_argument", "invalid_cursor", "cursor_expired", "not_found", "feed_unavailable", "feed_invalid",
               "upstream_unavailable", "internal_error")
MODES = ("brief", "full")

ERROR_SCHEMA = {"type": "object", "required": ["code", "message"], "additionalProperties": False,
                "properties": {"code": {"type": "string", "enum": list(ERROR_CODES)}, "message": {"type": "string"}}}

_num = {"type": ["number", "null"]}
_str = {"type": ["string", "null"]}
_bool = {"type": ["boolean", "null"]}

# Per tool: (required top-level success keys, list key with rows, required row keys, brief top-level keys, brief row keys)
SPEC = {
    "compare_gpu_prices": (["gpu", "summary", "count", "results"], "results",
                           ["advertiser", "gpu", "hourly_usd", "source_url", "rank", "rate_id"],
                           # T72 (brief is the default here): keep the counts, scope and refresh time a caller needs to
                           # trust the ranking, plus tier/price_status/in_stock per row; the bulky per-row detail stays full-only.
                           ["gpu", "summary", "scope", "count", "total", "excluded_non_on_demand", "excluded_reserved",
                            "next_refresh_utc", "data_checked_at", "refresh_hint", "results", "cheapest_by_form_factor", "cheapest_by_form_factor_note",
                            # T115 (additive): a relaxed hard constraint must stay visible in brief mode
                            "on_demand_only", "on_demand_fallback",
                            # T63 (additive): serverless/per-second rows are held in every mode; the count stays visible in brief
                            "excluded_serverless",
                            # T61 (additive): the usable-memory filter outcome when min_usable_memory_gb is given
                            "usable_memory_filter", "model_identity_note",
                            # #122 (additive): GPU count ranked for (no count = 1, stated in assumptions)
                            # Bjorn 1109: min_gpus_unmet = count of rows excluded because min_gpus > gpus (list in full mode: excluded_min_gpus)
                            "gpus", "assumptions", "min_gpus_unmet"],
                           ["rank", "rate_id", "advertiser", "gpu", "vram_gb", "tier", "hourly_usd", "tier_class", "price_status",
                            "in_stock", "interruptible", "canonical_model", "form_factor", "source_url", "checked_at",
                            # Brain #247 (additive): currency, FX date, last verification, disclosed referral link
                            "quote_currency", "fx_date", "last_verified", "referral_url", "referral_label",
                            # T116: observed stock share; legacy expected_cost_usd is deprecated/null.
                            "availability_rate_7d", "expected_cost_usd",
                            # Scout schema 3.2 (additive): Scout's own status (in_stock|out_of_stock|unknown) and reason
                            "availability_status", "availability_reason", "availability_reason_detail",
                            # #122 (additive): the row's allocation minimum (rows above the requested gpus are excluded, #130)
                            "min_gpus",
                            # P45 (additive): literal marketplace query + composition flag (brief helper may drop empties)
                            "marketplace_query", "composition_flag",
                            # F2 (additive): 7d/30d trend signal, or null with trend_reason
                            "trend", "trend_reason"]),
    "get_price_changes": (["total", "count", "changes"], "changes",
                          ["vendor", "gpu", "direction"],
                          ["summary", "total", "count", "changes", "next_cursor", "has_more"],
                          ["date", "event_id", "rate_id", "seq", "vendor", "gpu", "direction", "from_hourly_usd", "to_hourly_usd",
                           "change_pct", "source_url", "last_verified_before", "gap_days", "composition_flag",
                           "change_kind", "gpu_count", "previous_gpu_count", "previous_key",
                           # P83 (additive): per-GPU delta and minimum-bill delta on every change row
                           "per_gpu_delta_usd", "from_min_gpu_count", "to_min_gpu_count", "from_min_bill_usd_per_hour",
                           "to_min_bill_usd_per_hour", "min_bill_delta_usd", "min_bill_delta_pct",
                           # P83 (jixing-ma, additive): did the offers behind a median change between snapshots
                           "aggregate", "composition_changed", "offer_count_before", "offer_count_after", "offer_count_delta",
                           "host_cohort_basis", "hosts_shared", "hosts_added", "hosts_removed", "cohort_median_old_usd",
                           "cohort_median_new_usd", "cohort_delta_usd", "cohort_delta_pct", "cohort_unavailable_reason",
                           # P81: node identity on change rows (MCP from_/to_; feed uses old_/new_)
                           "from_node_id", "to_node_id", "from_node_id_null_reason", "to_node_id_null_reason",
                           "same_node",
                           # P94 (additive): cause of a missing old-side node id (structural / collector_gap / null) + the rule
                           "from_node_id_null_cause", "from_node_id_null_cause_basis",
                           # P89
                           "from_offer_id", "to_offer_id", "from_offer_id_basis", "to_offer_id_basis",
                           "from_offer_id_null_reason", "to_offer_id_null_reason",
                           "from_checked_at", "to_checked_at",
                           "from_checked_at_basis", "to_checked_at_basis", "same_offer"]),
    "get_price_moves": (["period", "as_of", "count", "results"], "results",
                        ["rank", "vendor", "gpu", "direction", "pct"],
                        # Trial live dogfood (additive): brief moves keep the read-time clock and window age
                        ["ok", "period", "as_of", "window_start", "window_end", "count", "considered", "results", "label",
                         "served_at", "served_at_basis", "feed_age_seconds", "feed_age_minutes", "feed_age_basis",
                         "feed_age_null_reason", "window_age_hours", "window_stale", "window_age_null_reason", "empty_reason"],
                        ["rank", "rate_id", "vendor", "gpu", "tier", "change", "direction", "start_usd", "end_usd",
                         "pct", "ranked_days", "start_at", "end_at", "source_url", "verified_at",
                         "in_stock", "availability_stale", "last_known_in_stock", "last_known_at"]),
    "get_price_trend": (["rate_id", "as_of", "first_snapshot", "last_snapshot"], "windows",
                        ["days"],
                        ["rate_id", "trend", "trend_reason", "windows", "as_of", "first_snapshot", "last_snapshot"],
                        ["days", "start_at", "end_at", "start_usd", "end_usd", "pct", "direction", "ranked_days", "reason"]),
    "find_available_gpus": (["gpu", "gpus", "as_of", "available", "sold_out", "unknown"], "available",
                            ["advertiser", "gpu", "rate_id", "in_stock"],
                            ["gpu", "gpus", "as_of", "availability_collected_at", "available", "sold_out", "unknown",
                             "available_total", "sold_out_total", "unknown_total", "count", "on_demand_only"],
                            ["advertiser", "gpu", "tier", "rate_id", "hourly_usd", "min_gpus", "in_stock", "checked_at",
                             "stock_level", "last_known_in_stock", "last_known_at", "source_url", "reason",
                             "availability_stale", "availability_expires_at", "max_age_hours",
                             "last_known_expires_at", "last_known_max_age_hours", "last_known_outside_window", "availability_expires_claim",
                             "host_id_basis", "hosts_shared_with_previous", "hosts_added", "hosts_removed", "previous_snapshot_at"]),
    "optimize_stack": (["lines", "total_monthly_usd", "total_is_complete", "quote_id", "issued_at"], "lines",
                       ["status"],
                       ["lines", "total_monthly_usd", "total_is_complete", "quote_id", "issued_at"],
                       ["need", "status", "monthly_cost_usd", "choice", "excluded_serverless"]),
    "optimize_agent_stack": (["lines", "monthly_estimate_usd", "estimate_is_complete", "quote_id", "issued_at"], "lines",
                             ["component", "status"],
                             ["lines", "monthly_estimate_usd", "estimate_is_complete", "missing_components", "budget",
                              "quote_id", "issued_at",
                              # stale-completeness (additive): why estimate_is_complete is false for a stale/expired/
                              # unverified chosen price stays visible in brief
                              "stale_components", "incomplete_reasons"],
                             ["component", "status", "monthly_cost_usd", "choice", "excluded_serverless", "stale_note"]),
    "search_deals": (["total", "count", "results"], "results",
                     ["id"],
                     ["total", "count", "results", "next_cursor"],
                     ["id", "advertiser", "title", "offer_type", "price_usd", "list_price_usd", "redeem_url", "source_url", "price_null_reason",
                      "disclosure", "plain_url"]),
    "compare_deals": (["deals"], "deals",
                      ["id"],
                      ["order", "deals"],
                      ["id", "advertiser", "offer_type", "price_usd", "list_price_usd", "redeem_url", "source_url", "price_null_reason",
                       "disclosure", "plain_url"]),
    "estimate_job_cost": (["gpu_family", "requested_gpus", "job_hours", "count", "results", "assumptions", "citations",
                           "missing_costs", "budget_verdict", "quote_id", "issued_at"], "results",
                          ["rank", "rate_id", "vendor", "allocated_gpus", "instances", "compute_subtotal_usd", "source_url"],
                          ["summary", "job_hours", "job_days", "count", "results", "assumptions", "missing_costs", "budget_verdict",
                           "quote_id", "issued_at",
                           # (additive) serverless/per-second rows are held out of cost ranking; count and reasons stay in brief
                           "excluded_serverless", "held_serverless"],
                          ["rank", "rate_id", "vendor", "gpu", "allocated_gpus", "instances", "compute_subtotal_usd",
                           "job_hours", "job_days", "source_url", "verified_at", "stale"]),
    "rebuild_quote": (["quote_id", "receipt_intact", "reproduced", "lines", "revalidation"], "lines",
                      ["line", "matches"],
                      ["quote_id", "receipt_intact", "reproduced", "lines", "revalidation"],
                      ["line", "rate_id", "recorded_subtotal_usd", "recomputed_subtotal_usd", "matches"]),
    "get_deal": (["id"], None, [],
                 ["id", "title", "advertiser", "offer_type", "price_usd", "list_price_usd", "unit", "redeem_url", "verified_at", "affiliate",
                  "source_url", "price_null_reason", "disclosure", "plain_url"], []),
}
# Optional typed fields beyond the required ones (T38 paging for get_price_changes).
EXTRA_PROPS = {
    "get_price_changes": {
        "next_cursor": _str, "has_more": _bool, "last_seq": {"type": ["integer", "null"]},
        "changes": {"type": "array", "items": {"type": "object", "required": ["vendor", "gpu", "direction"],
                                                "properties": {"event_id": _str, "rate_id": _str, "key": _str,
                                                               "seq": {"type": ["integer", "null"]}, "snapshot_id": _str,
                                                               # P46 (additive): bounds on when the change happened; null when unknown
                                                               "last_verified_before": {"type": ["string", "null"], "format": "date-time"},
                                                               "gap_days": {"type": ["number", "null"], "minimum": 0},
                                                               # P45 (additive): composition vs price from successive med/min/n
                                                               "composition_flag": {"type": ["string", "null"],
                                                                                    "enum": ["composition", "price", "mixed", "unknown", None]},
                                                               "change_kind": {"type": ["string", "null"],
                                                                               "enum": ["price", "resize", "both", "stock", "rekey", None]},
                                                               # P83 (additive): per-GPU delta and minimum-bill delta (min GPU count x per-GPU price); null when unknown
                                                               "per_gpu_delta_usd": _num,
                                                               "from_min_gpu_count": {"type": ["integer", "null"], "minimum": 1},
                                                               "to_min_gpu_count": {"type": ["integer", "null"], "minimum": 1},
                                                               "from_min_bill_usd_per_hour": _num,
                                                               "to_min_bill_usd_per_hour": _num,
                                                               "min_bill_delta_usd": _num,
                                                               "min_bill_delta_pct": _num,
                                                               "aggregate": _bool, "composition_changed": _bool,
                                                               "offer_count_before": {"type": ["integer", "null"], "minimum": 0},
                                                               "offer_count_after": {"type": ["integer", "null"], "minimum": 0},
                                                               "offer_count_delta": {"type": ["integer", "null"]},
                                                               "host_cohort_basis": _str,
                                                               "hosts_shared": {"type": ["integer", "null"], "minimum": 0},
                                                               "hosts_added": {"type": ["integer", "null"], "minimum": 0},
                                                               "hosts_removed": {"type": ["integer", "null"], "minimum": 0},
                                                               "cohort_median_old_usd": _num, "cohort_median_new_usd": _num,
                                                               "cohort_delta_usd": _num, "cohort_delta_pct": _num,
                                                               "cohort_unavailable_reason": {"type": ["string", "null"],
                                                                                             "enum": ["no_host_id_basis", "host_ids_not_recorded",
                                                                                                      "host_prices_not_recorded", "no_shared_hosts", None]},
                                                               "gpu_count": {"type": ["integer", "null"], "minimum": 1},
                                                               "previous_gpu_count": {"type": ["integer", "null"], "minimum": 1},
                                                               "previous_key": _str,
                                                               "min_gpus": {"type": ["integer", "null"], "minimum": 1},
                                                               "min_rentable_gpu_count": {"type": ["integer", "null"], "minimum": 1},
                                                               "min_bill_usd_per_hour": _num,
                                                               "previous_min_gpus": {"type": ["integer", "null"], "minimum": 1},
                                                               "previous_min_rentable_gpu_count": {"type": ["integer", "null"], "minimum": 1},
                                                               "previous_min_bill_usd_per_hour": _num,
                                                               "lowest_offer_usd": _num, "offer_count": {"type": ["integer", "null"], "minimum": 0},
                                                               "previous_lowest_offer_usd": _num,
                                                               "previous_offer_count": {"type": ["integer", "null"], "minimum": 0},
                                                               # P81: node identity on each side; same_node is null when either id is unknown
                                                               "from_node_id": {"type": ["string", "null"]},
                                                               "to_node_id": {"type": ["string", "null"]},
                                                               "from_node_id_null_reason": {"type": ["string", "null"],
                                                                                             "enum": ["no_previous_side", "no_new_side",
                                                                                                      "node_id_not_recorded_in_snapshot", None]},
                                                               "to_node_id_null_reason": {"type": ["string", "null"],
                                                                                           "enum": ["no_previous_side", "no_new_side",
                                                                                                    "node_id_not_recorded_in_snapshot", None]},
                                                               "same_node": {"type": ["boolean", "null"]},
                                                               # P94 (additive): why the old-side node_id is missing; cause null = not applicable or unknowable
                                                               "from_node_id_null_cause": {"type": ["string", "null"], "enum": ["structural", "collector_gap", None]},
                                                               "from_node_id_null_cause_basis": {"type": ["string", "null"], "enum": list(_node_series.BASES) + [None]},
                                                               # P89: offer id + checked_at on each side (MCP from_/to_; feed old_/new_)
                                                               "from_offer_id": {"type": ["string", "null"]},
                                                               "to_offer_id": {"type": ["string", "null"]},
                                                               "from_offer_id_basis": {"type": ["string", "null"], "enum": ["offer_id", "listing_id", "node_id", "machine_id", None]},
                                                               "to_offer_id_basis": {"type": ["string", "null"], "enum": ["offer_id", "listing_id", "node_id", "machine_id", None]},
                                                               "from_offer_id_null_reason": {"type": ["string", "null"], "enum": ["no_previous_side", "no_new_side", "offer_id_not_recorded_in_snapshot", "aggregate_row_no_single_offer_id", None]},
                                                               "to_offer_id_null_reason": {"type": ["string", "null"], "enum": ["no_previous_side", "no_new_side", "offer_id_not_recorded_in_snapshot", "aggregate_row_no_single_offer_id", None]},
                                                               "from_checked_at": {"type": ["string", "null"], "format": "date-time"},
                                                               "to_checked_at": {"type": ["string", "null"], "format": "date-time"},
                                                               "from_checked_at_basis": {"type": ["string", "null"], "enum": ["checked_at", "verified_at", None]},
                                                               "to_checked_at_basis": {"type": ["string", "null"], "enum": ["checked_at", "verified_at", None]},
                                                               "same_offer": {"type": ["boolean", "null"]},
                                                               # P92 (additive): explicit rekey events from history.json changes[]
                                                               "event_type": {"type": ["string", "null"], "enum": ["rekey", None]},
                                                               "old_key": _str, "new_key": _str, "at": _str, "reason": _str,
                                                               "proof": _str, "old_rate_id": _str,
                                                               "seq_null_reason": {"type": ["string", "null"]}}}},
    },
}
# T39: rate_id on every compared rate and optimizer option; quote_id receipt on optimize/estimate responses.
_RATE_ID = {"type": "string", "pattern": "^r_[0-9a-f]{12}$"}
_OPTION = {"type": ["object", "null"], "properties": {"rate_id": _RATE_ID}, "required": ["rate_id"]}
_QUOTE = {"quote_id": {"type": "string", "pattern": "^q_[0-9a-f]{20}$"}, "issued_at": {"type": "string", "format": "date-time"},
          "quote_basis": {"type": "object"}}
# E5: availability passed through from the feed as-is (null when the feed has none; never invented).
_AVAIL = {"type": ["object", "null"], "properties": {"status": _str, "in_stock": {"type": ["boolean", "null"]},
                                                     "checked_at": {"type": ["string", "null"]}, "note": _str,
                                                     "basis": _str, "source": {"type": ["string", "null"]},
                                                     # P36 (additive): last firm stock answer + its check time (display only)
                                                     **(_LAST_KNOWN := {"last_known_in_stock": {"type": ["boolean", "null"]},
                                                                        "last_known_at": {"type": ["string", "null"], "format": "date-time"},
                                                                        # P68 (additive): last firm claim's own window + flag
                                                                        "last_known_expires_at": {"type": ["string", "null"], "format": "date-time"},
                                                                        "availability_expires_claim": {"type": ["string", "null"], "enum": ["checked_at", "last_known_at"]},
                                                                        "last_known_max_age_hours": _num,
                                                                        "last_known_outside_window": _bool,
                                                                        "max_age_hours": _num,
                                                                        "availability_expires_at": {"type": ["string", "null"], "format": "date-time"}}),
                                                     **(_FAILURE_REASON := {  # P41 (additive): core.probe_reason; null when the source does not say
                                                         "failure_reason": {"type": ["string", "null"], "enum": ["sold_out", "region", "quota", "other", None]},
                                                         "failure_reason_detail": {"type": ["string", "null"]}}),
                                                     **(_SHARED_HOST := {  # P77 / P44 (additive): unique-host overlap vs previous id-bearing snapshot; counts only
                                                         "host_id_basis": {"type": ["string", "null"], "enum": ["vast_machine_id", "clore_listing_id", "lium_node_id", None]},
                                                         "hosts_shared_with_previous": {"type": ["integer", "null"], "minimum": 0},
                                                         "hosts_added": {"type": ["integer", "null"], "minimum": 0},
                                                         "hosts_removed": {"type": ["integer", "null"], "minimum": 0},
                                                         "previous_snapshot_at": {"type": ["string", "null"], "format": "date-time"}})}}
_AVAIL_PROPS = {"availability": _AVAIL, "in_stock": {"type": ["boolean", "null"]}, "availability_note": _str, **_LAST_KNOWN, **_FAILURE_REASON}
_OPTION = {**_OPTION, "properties": {**_OPTION["properties"], **_AVAIL_PROPS}}
_LINES = {"type": "array", "items": {"type": "object", "properties": {"choice": _OPTION, "availability_note": _str,
                                                                     "gpu_count": {"type": ["integer", "null"], "minimum": 1},
                                                                     "alternatives": {"type": "array", "items": _OPTION}}}}
EXTRA_PROPS["compare_gpu_prices"] = {"results": {"type": "array", "items": {
    "type": "object", "required": SPEC["compare_gpu_prices"][2], "properties": {"canonical_model": _str, "form_factor": _str, "rate_id": _RATE_ID, "report_issue_url": _str,
                                                                          "region": {"type": ["string", "null"]}, "availability": _AVAIL, "in_stock": {"type": ["boolean", "null"]},
                                                                          "min_gpus": {"type": ["integer", "null"]}, **_LAST_KNOWN, **_FAILURE_REASON, **(_RATE_DATES := {
                                                                              # Brain #584 / eddie_compute (additive): core.rate_dates; null when not known
                                                                              "effective_at": {"type": ["string", "null"], "format": "date-time"},
                                                                              "effective_at_basis": {"type": ["string", "null"], "enum": ["vendor_stated", "first_observed", None]},
                                                                              "min_bill_usd_per_hour": {"type": ["number", "null"], "minimum": 0},
                                                                              "min_bill_basis": {"type": ["string", "null"], "enum": ["hourly_rate", "per_second_rate", "monthly_equivalent", None]}}),
                                                                          # P45 (additive): literal query + composition flag on marketplace median rows
                                                                          **(_MKT := {
                                                                              "marketplace_query": {"type": ["object", "null"],
                                                                                                    "properties": {"literal": _str, "url": _str,
                                                                                                                   "filters": {"type": ["object", "null"]}}},
                                                                              "composition_flag": {"type": ["string", "null"],
                                                                                                   "enum": ["composition", "price", "mixed", "unknown", None]},
                                                                              "composition_previous": {"type": ["object", "null"],
                                                                                                       "properties": {"median_usd": _num, "lowest_offer_usd": _num,
                                                                                                                      "offer_count": {"type": ["integer", "null"], "minimum": 0},
                                                                                                                      "verified_at": {"type": ["string", "null"], "format": "date-time"}}}}),
                                                                          **(_NEXT_CHECK := {  # P40 (additive): core.check_schedule; only on stale/unknown rows
                                                                              "next_check_at": {"type": ["string", "null"], "format": "date-time"},
                                                                              "will_backfill": {"type": ["boolean", "null"]},
                                                                              "backfill_eta": {"type": ["string", "null"], "format": "date-time"},
                                                                              "next_check_basis": {"type": ["string", "null"]}})}}},
    # #130: GPU count ranked for; rows whose min_gpus exceeds it are excluded (count + full-mode list with reasons)
    "gpus": {"type": "integer", "minimum": 1}, "assumptions": {"type": "array", "items": {"type": "string"}},
    "min_gpus_unmet": {"type": "integer", "minimum": 0},
    "excluded_min_gpus": {"type": "array", "items": {"type": "object", "required": ["vendor", "gpu", "min_gpus", "reason"],
                          "properties": {"vendor": _str, "gpu": _str, "tier": _str, "min_gpus": {"type": "integer"},
                                         "gpu_count": {"type": ["integer", "null"]}, "hourly_usd": {"type": ["number", "null"]},
                                         "rate_id": _str, "source_url": _str, "checked_at": _str, "reason": _str,
                                         "min_bill_usd_per_hour": _RATE_DATES["min_bill_usd_per_hour"],
                                         "min_bill_basis": _RATE_DATES["min_bill_basis"],
                                         **node_identity.schema()}}}}
# P39 (additive): scheduled-build due ledger (core.batch_ledger); full mode only
_LEDGER_ITEM = {"type": "object", "required": ["build", "expected_at", "last_expected_at", "member_rate_ids", "member_count"],
                "properties": {"build": {"type": "string", "enum": ["gpu-refresh", "lium-collect", "scout-import", "scout-wider"]},
                               "expected_at": {"type": "string", "format": "date-time"},
                               "last_expected_at": {"type": "string", "format": "date-time"},
                               "fallback_expected_at": {"type": ["string", "null"], "format": "date-time"},
                               "member_count": {"type": "integer", "minimum": 0},
                               "member_rate_ids": {"type": "array", "items": _RATE_ID},
                               "schedule_basis": {"type": "string"}}}

# P81 (Brain #1442): node identity + collection presence on every compare / find / estimate GPU row
EXTRA_PROPS["compare_gpu_prices"]["results"]["items"]["properties"].update(node_identity.schema())
EXTRA_PROPS["compare_gpu_prices"]["batch_due_ledger"] = {"type": "array", "items": _LEDGER_ITEM}
# Brief byte budget (A100 SXM limit=8 allowlisted fields <= 2700 B, tests/test_p45_marketplace_query.py). P81 and P37/P43
# pin the identity quartet, min_bill_usd_per_hour and min_bill_basis on every brief row, so those stay. What brief drops
# instead, announced in brief_trimmed: stock_read_state_as_of (the same on every row, given once) and
# stock_read_outcome_reason when it is the fixed value for its outcome (given once per outcome). Absent on a row means
# that value; a row with any other value keeps its own. mode=full has every field on every row.
BRIEF_REASON_WHEN_ABSENT = {"never_attempted": "no_stock_attempt_recorded", "in_stock": "last_known_in_stock",
                            "out_of_stock": "last_known_in_stock"}
# Structural brief size bound (Bjorn 2026-12-15, after the allowlisted bytes grew 2550 -> 2744 -> 2965 B with the data):
# per-row bytes come first: the fields the p45 cap measures are a fixed set (BRIEF_BUDGET_KEYS), every string in them has a
# maximum length (BRIEF_STRING_MAX; a longer value is cut with "..." and declared in brief_trimmed.strings_truncated), and
# values a reader can restore from brief_trimmed are left off the row (see _trim_brief_tail). Only as a last-resort guard
# does brief keep top-ranked rows while their allowlisted bytes fit BRIEF_BUDGET_BYTES. The first row is always kept. Rows
# that do not fit are NOT silently dropped: brief_trimmed.rows_omitted says how many, why, and that mode=full has them.
# BRIEF_BUDGET_BYTES sits 200 B under the 2700 B cap in tests/test_p45_marketplace_query.py, and the bound is by
# construction: allowlisted bytes <= BRIEF_BUDGET_BYTES whenever the first row alone fits (pinned by tests/test_brief_byte_cap.py).
BRIEF_BUDGET_KEYS = (
    "rent_url", "rent_here",
    "node_id", "min_rentable_gpu_count", "min_rentable_read_at", "collection_presence",
    "min_bill_usd_per_hour", "min_bill_basis",
    "stock_read_state", "stock_read_outcome", "stock_read_outcome_reason", "stock_read_state_as_of",
    "last_attempt_at", "last_known_stock_stale",
)
BRIEF_STRING_MAX = {"rent_url": 160, "rent_here": 24, "node_id": 64, "min_rentable_read_at": 32, "collection_presence": 32,
                    "min_bill_basis": 32, "stock_read_state": 32, "stock_read_outcome": 32, "stock_read_outcome_reason": 96,
                    "stock_read_state_as_of": 32, "last_attempt_at": 32}
BRIEF_BUDGET_BYTES = 2500
# The budget covers the first BRIEF_BUDGET_ROWS rows, the scope the p45 cap pins (limit up to 8). A caller who asks for more
# than 8 rows in brief still gets what it asked for when those 8 fit (the T41 gate pins count == min(25, total)); brief is
# then not byte-bounded past row 8, and mode=full is the mode for long lists.
BRIEF_BUDGET_ROWS = 8
# stock_read_state of a never-attempted row is always never_read (a state with no read cannot be anything else), so brief
# gives it once per outcome like the reason above.
BRIEF_STATE_WHEN_ABSENT = {"never_attempted": "never_read"}
EXTRA_PROPS["compare_gpu_prices"]["brief_trimmed"] = {"type": ["object", "null"], "description": (
    "Null unless brief mode omitted something to stay compact (full mode never does). stock_read_state_as_of is the value "
    "of every row that lacks the field. stock_read_outcome_reason_when_absent gives, per stock_read_outcome, the reason of "
    "every row that lacks stock_read_outcome_reason (for an outcome with no fixed reason, such as attempt_failed, the reason "
    "shared by two or more rows of this response). stock_read_state_when_absent gives, per stock_read_outcome, the "
    "stock_read_state of every row that lacks stock_read_state. A row with a different value keeps its own. rows_omitted (present only "
    "when brief returned fewer rows than were ranked): count rows were left off the end of results (count = rows returned) "
    "because the first 8 rows' fields would pass budget_bytes, the brief size budget; they are the lowest-ranked rows and mode=full "
    "(same arguments) returns all of them. strings_truncated lists any brief string cut to its maximum length (rate_id, "
    "field, chars_omitted); mode=full has the whole value. mode=full carries every field on every row."),
    "properties": {"stock_read_state_as_of": {"type": ["string", "null"], "format": "date-time"},
                   "stock_read_outcome_reason_when_absent": {"type": "object", "additionalProperties": _str},
                   "stock_read_state_when_absent": {"type": "object", "additionalProperties": _str},
                   "rows_omitted": {"type": "object",
                                    "properties": {"count": {"type": "integer", "minimum": 1},
                                                   "rows_returned": {"type": "integer", "minimum": 1},
                                                   "reason": {"type": "string", "enum": ["brief_byte_budget"]},
                                                   "budget_bytes": {"type": "integer"},
                                                   "full_mode": _str}},
                   "strings_truncated": {"type": "array",
                                         "items": {"type": "object",
                                                   "properties": {"rate_id": _str, "field": _str,
                                                                  "chars_omitted": {"type": "integer", "minimum": 1}}}}}}
# P40 (additive): each stale price says when it is next re-read and whether that can fill it
EXTRA_PROPS["compare_gpu_prices"]["stale_prices"] = {"type": "array", "items": {"type": "object", "properties": dict(_NEXT_CHECK)}}
_TREND_WIN = {"type": "object", "required": ["days"],
              "properties": {"days": {"type": "integer"}, "start_at": _str, "end_at": _str, "start_usd": _num, "end_usd": _num,
                             "pct": _num, "direction": {"type": ["string", "null"], "enum": ["up", "down", "flat", None]},
                             "ranked_days": {"type": ["integer", "null"]}, "reason": _str,
                             # P94 (additive): true when the window includes history before the series' first recorded node id
                             "node_id_unlabeled_in_window": {"type": ["boolean", "null"]}}}
# P94 (additive): explicit node-id series start; history before node_id_start.date is unlabeled (never stitched by price or count)
_NODE_SERIES = {"type": ["object", "null"],
                "properties": {"node_id_start": {"type": ["object", "null"],
                                                 "properties": {"date": _str, "snapshot_id": _str, "node_id": _str}},
                               "node_id_start_null_reason": {"type": ["string", "null"], "enum": ["node_id_never_recorded_for_series", None]},
                               "node_id_unlabeled_before": _str,
                               "node_id_unlabeled_snapshots": {"type": ["integer", "null"], "minimum": 0}}}
_TREND = {"type": ["object", "null"],
          "properties": {"windows": {"type": "array", "items": _TREND_WIN}, "as_of": _str,
                         "first_snapshot": _str, "last_snapshot": _str}}
EXTRA_PROPS["compare_gpu_prices"]["results"]["items"]["properties"]["trend"] = _TREND
EXTRA_PROPS["compare_gpu_prices"]["results"]["items"]["properties"]["trend_reason"] = _str
# P94 (additive; include_history=true): node_id_series with a label per history point
EXTRA_PROPS["compare_gpu_prices"]["results"]["items"]["properties"]["node_id_series"] = {
    "type": ["object", "null"],
    "properties": {**_NODE_SERIES["properties"],
                   "points": {"type": "array", "items": {"type": "object", "properties": {
                       "date": _str, "node_id": _str,
                       "node_id_null_reason": {"type": ["string", "null"], "enum": [
                           "before_node_id_series_start", "node_id_not_recorded_in_snapshot", "removed_no_snapshot_row", None]}}}}}}
EXTRA_PROPS["compare_gpu_prices"]["results"]["items"]["properties"]["rent_url"] = _str
EXTRA_PROPS["compare_gpu_prices"]["results"]["items"]["properties"]["rent_here"] = _str
EXTRA_PROPS["get_price_moves"] = {
    "period": {"type": "string", "enum": ["daily", "weekly"]},
    "as_of": _str, "window_start": _str, "window_end": _str, "label": _str,
    "count": {"type": "integer"}, "considered": {"type": ["integer", "null"]},
    "results": {"type": "array", "items": {"type": "object",
        "required": ["rank", "vendor", "gpu", "direction", "pct"],
        "properties": {
            "rank": {"type": "integer"}, "rate_id": {"type": ["string", "null"], "pattern": "^r_[0-9a-f]{12}$"},
            "key": _str, "vendor": _str, "gpu": _str, "tier": _str,
            "vram_gb": {"type": ["integer", "null"]}, "gpu_count": {"type": ["integer", "null"]},
            "change": _str, "direction": {"type": "string", "enum": ["up", "down"]},
            "start_usd": _num, "end_usd": _num, "pct": {"type": "number"},
            "ranked_days": {"type": ["integer", "null"]},
            "start_at": _str, "end_at": _str, "source_url": _str, "verified_at": _str,
            "last_verified_before": _str, "gap_days": _num,
            "in_stock": {"type": ["boolean", "null"]}, "availability_stale": _bool,
            "last_known_in_stock": {"type": ["boolean", "null"]}, "last_known_at": _str,
            "availability": {"type": ["object", "null"]},
        }}},
}
EXTRA_PROPS["get_price_trend"] = {"windows": {"type": "array", "items": _TREND_WIN}, "trend": _TREND, "trend_reason": _str,
                                  "rate_id": {"type": "string"}, "vendor": _str, "gpu": _str, "tier": _str,
                                  "vram_gb": {"type": ["integer", "null"]}, "gpu_count": {"type": ["integer", "null"]},
                                  "as_of": _str, "first_snapshot": _str, "last_snapshot": _str,
                                  "node_id_series": _NODE_SERIES}
# P87 (additive, marxsignal): last good stock value and last attempt time beside an unusable read
_LAST_KNOWN_STOCK = {
    "last_attempt_at": {"type": ["string", "null"], "format": "date-time"},
    "last_usable_read_at": {"type": ["string", "null"], "format": "date-time"},
    "last_known_stock": {"type": ["string", "null"], "enum": ["in_stock", "out_of_stock", None]},
    "last_known_stock_read_at": {"type": ["string", "null"], "format": "date-time"},
    "last_known_stock_age_hours": {"type": ["number", "null"], "minimum": 0},
    "last_known_stock_stale": {"type": ["boolean", "null"]},
    "last_known_stock_reason": {"type": ["string", "null"], "enum": [
        "current_read_usable", "no_prior_usable_read_recorded", "no_stock_attempt_recorded", None]},
}
# P95 (additive, tianxin-assistant): check receipt beside the stock read state. Request id and attempt time come only
# from the collector record; null with a reason when it has none (never invented, never 0).
_CHECK_RECEIPT = {
    "stock_check_outcome": {"type": ["string", "null"], "enum": ["ok", "failed", "stale", "never_checked", "unknown", None]},
    "stock_check_outcome_reason": {"type": ["string", "null"]},
    "stock_check_at": {"type": ["string", "null"], "format": "date-time"},
    "stock_check_at_basis": {"type": ["string", "null"], "enum": [
        "collector_attempted_at", "probe_attempted_at", "stock_checked_at", None]},
    "stock_check_at_null_reason": {"type": ["string", "null"], "enum": ["never_checked", "no_attempt_time_recorded", None]},
    "stock_check_request_id": {"type": ["string", "null"]},
    "stock_check_request_id_null_reason": {"type": ["string", "null"], "enum": [
        "receipt_not_recorded", "receipt_malformed", "never_checked", None]},
    # the daily price check (checked_at = last success, last_failed_check_at = newest failure)
    "price_check_outcome": {"type": ["string", "null"], "enum": ["ok", "failed", "never_checked", None]},
    "price_check_at": {"type": ["string", "null"], "format": "date-time"},
    "price_check_at_basis": {"type": ["string", "null"], "enum": ["checked_at", "last_failed_check_at", None]},
    "price_check_at_null_reason": {"type": ["string", "null"], "enum": ["never_checked", "row_not_in_rates", None]},
    "price_check_request_id": {"type": ["string", "null"]},
    "price_check_request_id_null_reason": {"type": ["string", "null"], "enum": [
        "receipt_not_recorded", "receipt_malformed", "never_checked", "row_not_in_rates", None]},
}
_LIVE_ITEM = {"type": "object", "properties": {
    "advertiser": _str, "vendor": _str, "gpu": _str, "tier": _str, "tier_class": _str, "rate_id": _str,
    "hourly_usd": _num, "min_gpus": {"type": ["integer", "null"]}, "in_stock": _bool, "checked_at": _str,
    "stock_level": _str, "last_known_in_stock": _bool, "last_known_at": _str, "source_url": _str, "tracked_url": _str, "rent_url": _str, "rent_here": _str,
    "reason": _str, "availability_stale": _bool, "availability_expires_at": _str, "max_age_hours": _num,
    "last_known_expires_at": _str, "last_known_max_age_hours": _num, "last_known_outside_window": _bool,
     "availability_expires_claim": _str,
     "horizon_bucket": {"type": "string", "enum": ["valid_past_horizon", "expires_before_horizon", "no_expiry"]},
     "valid_at_call": _bool, "valid_past_start": _bool, "valid_past_finish": _bool,
     "host_id_basis": {"type": ["string", "null"], "enum": ["vast_machine_id", "clore_listing_id", "lium_node_id", None]},
     "hosts_shared_with_previous": {"type": ["integer", "null"], "minimum": 0},
     "hosts_added": {"type": ["integer", "null"], "minimum": 0},
     "hosts_removed": {"type": ["integer", "null"], "minimum": 0},
     "previous_snapshot_at": {"type": ["string", "null"], "format": "date-time"},
     **node_identity.schema(),
     "min_bill_usd_per_hour": {"type": ["number", "null"], "minimum": 0},
     "min_bill_basis": {"type": ["string", "null"], "enum": ["hourly_rate", "per_second_rate", "monthly_equivalent", None]},
     # P82 (additive): attempt/result at the tool clock
     "stock_read_state": {"type": ["string", "null"], "enum": ["never_read", "read", "read_expired", None]},
     "stock_read_outcome": {"type": ["string", "null"], "enum": ["never_attempted", "attempt_failed", "in_stock", "out_of_stock", "unknown", None]},
     "stock_read_outcome_reason": _str,
     "stock_read_state_as_of": {"type": ["string", "null"], "format": "date-time"},
     **_LAST_KNOWN_STOCK, **_CHECK_RECEIPT}}
EXTRA_PROPS["find_available_gpus"] = {
    "available": {"type": "array", "items": _LIVE_ITEM},
    "sold_out": {"type": "array", "items": _LIVE_ITEM},
    "unknown": {"type": "array", "items": _LIVE_ITEM},
    "as_of": _str, "availability_collected_at": _str, "available_total": {"type": "integer"},
    "sold_out_total": {"type": "integer"}, "unknown_total": {"type": "integer"},
    "needed_from": _str, "needed_until": _str,
    "available_past_horizon": {"type": "array", "items": _LIVE_ITEM},
    "available_expires_before_horizon": {"type": "array", "items": _LIVE_ITEM},
    "available_no_expiry": {"type": "array", "items": _LIVE_ITEM},
    "available_past_horizon_total": {"type": "integer"},
    "available_expires_before_horizon_total": {"type": "integer"},
    "available_no_expiry_total": {"type": "integer"},
}

EXTRA_PROPS["optimize_stack"] = {**_QUOTE, "lines": {**_LINES, "items": {**_LINES["items"], "required": ["status"]}}}
EXTRA_PROPS["optimize_agent_stack"] = {**_QUOTE, "lines": {**_LINES, "items": {**_LINES["items"], "required": ["component", "status"]}}}
EXTRA_PROPS["estimate_job_cost"] = {**_QUOTE, "job_days": _num, "results": {"type": "array", "items": {
    "type": "object", "required": SPEC["estimate_job_cost"][2],
    "properties": {"rate_id": _RATE_ID, "job_hours": _num, "job_days": _num, "tracked_url": _str, "rent_url": _str, "rent_here": _str,
                   "data_age_hours": _num, "degraded": _bool, "stale": _bool, **_AVAIL_PROPS,
                   **node_identity.schema(),
                   "min_bill_usd_per_hour": {"type": ["number", "null"], "minimum": 0},
                   "min_bill_basis": {"type": ["string", "null"], "enum": ["hourly_rate", "per_second_rate", "monthly_equivalent", None]},
                   "interruptible": _bool, "worst_case_compute_usd": _num, "worst_case_job_hours": _num,
                   "worst_case_extra_hours": _num, "within_cost_cap": _bool, "cost_cap_basis": _str,
                   "stock_age_hours": {"type": ["number", "null"], "minimum": 0},
                   "stock_age_basis": {"type": ["string", "null"]},
                   "stock_read_state": {"type": ["string", "null"], "enum": ["never_read", "read", "read_expired", None]},
                   "stock_probe_state": {"type": "string", "enum": ["available", "sold_out", "probe_failed", "stale", "not_checked"]},
                   "outage_marker": {"type": ["object", "null"], "properties": {
                       "ref": _str, "status": _str, "reason": _str,
                       "probed_rows_n": {"type": ["integer", "null"]}, "failed_rows_n": {"type": ["integer", "null"]},
                       "unprobed_rows_n": {"type": ["integer", "null"]}, "rows_n": {"type": ["integer", "null"]},
                       "usable_rows_n": {"type": ["integer", "null"]},
                       "checked_at": {"type": ["string", "null"]}}}}}},
    # null (with budget_verdict_null_reason) when a budget was given but the judged all-in total is not fully known
    "budget_verdict": {"type": ["string", "null"], "enum": ["unresolved", "within", "over", None]},
    "checkpoint_interval_hours": _num, "acceptable_restarts": {"type": "integer"}, "cost_cap_usd": _num,
    "worst_case_extra_hours": _num, "worst_case_job_hours": _num, "worst_case_note": _str,
    "non_comparable_costs": {"type": "array", "items": _str}, "quotes_comparable": _bool,
    "quotes_comparable_note": _str, "over_cost_cap_count": {"type": "integer"}, "cost_cap_basis": _str,
    "cheapest_by_worst_case": {"type": "object", "properties": {
        "vendor": _str, "gpu": _str, "rate_id": _RATE_ID, "tier_class": _str,
        "worst_case_compute_usd": _num, "compute_subtotal_usd": _num}},
    "rentable_now": {"type": "array", "items": {"type": "object"}},
    "unverified": {"type": "array", "items": {"type": "object"}},
    "rentable_now_count": {"type": "integer", "minimum": 0},
    "unverified_count": {"type": "integer", "minimum": 0},
    "available_definition": _str}
# T48 (0.4.0, additive): reopenable receipt on the three quoting tools.
# daily_snapshot_url may be null: the public snapshot path is not published yet (REPO_LINKS=self, flag off).
_FEED_REV = {"type": "object", "properties": {
    "gpu_prices_url": _str, "gpu_prices_feed_updated_at": {"type": ["string", "null"]},
    "generation_id": {"type": ["string", "null"]}, "gpu_rates_sha256": {"type": ["string", "null"]},
    "daily_snapshot_url": {"type": ["string", "null"]},  # null = public snapshot not published yet
    "stack_pricing_feed_updated_at": {"type": ["string", "null"]},
}}
_RECEIPT = {"receipt": {"type": "object",
                        "required": ["receipt_version", "tool", "quote_id", "lines", "feed_revision", "receipt_sha256"],
                        "properties": {"feed_revision": _FEED_REV}}}
for _t in ("optimize_stack", "optimize_agent_stack", "estimate_job_cost"):
    EXTRA_PROPS[_t] = {**EXTRA_PROPS[_t], **_RECEIPT}
# T136 (additive): the tagged /go/ link stays in brief rows, and the one referral line stays in brief results
for _t, (_req, _lk, _rr, _bk, _br) in list(SPEC.items()):
    SPEC[_t] = (_req, _lk, _rr, list(_bk) + ["referral_disclosure"], list(_br) + (["tracked_url"] if _lk else []))
for _t in ("compare_gpu_prices", "estimate_job_cost"):  # P36 (additive): brief GPU rows keep the last firm stock answer
    SPEC[_t] = SPEC[_t][:4] + (list(SPEC[_t][4]) + ["last_known_in_stock", "last_known_at"],)
for _t in ("compare_gpu_prices", "estimate_job_cost"):  # P41 (additive): brief rows carry a non-null failure reason only
    SPEC[_t] = SPEC[_t][:4] + (list(SPEC[_t][4]) + ["failure_reason", "failure_reason_detail"],)
for _t in ("compare_gpu_prices", "estimate_job_cost"):  # P68/P76 (additive): claim window + which claim on every brief row
    SPEC[_t] = SPEC[_t][:4] + (list(SPEC[_t][4]) + ["max_age_hours", "availability_expires_at",
                                                    "last_known_expires_at", "last_known_max_age_hours",
                                                    "last_known_outside_window", "availability_expires_claim"],)
# P89 (additive): feed lag next to current freshness stamps; brief keeps them where data_checked_at already lives,
# and on find_available_gpus / get_price_changes which show a current feed clock.
_FEED_LAG = {
    "newest_row_checked_at": {"type": ["string", "null"], "format": "date-time"},
    "feed_lag_minutes": {"type": ["number", "null"]},
    "feed_lag_null_reason": {"type": ["string", "null"], "enum": ["no_feed_updated_at", "no_row_checked_at", None]},
}
for _t in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost", "get_price_changes"):
    SPEC[_t] = (SPEC[_t][0], SPEC[_t][1], SPEC[_t][2], list(SPEC[_t][3]) + list(_FEED_LAG), SPEC[_t][4])
    EXTRA_PROPS.setdefault(_t, {}).update(_FEED_LAG)
# P93 (additive): age at read time on the reader's clock, next to build lag; kept in brief
_READER_CLOCK_AGE = {
    "served_at": {"type": ["string", "null"], "format": "date-time"},
    "served_at_basis": {"type": ["string", "null"], "enum": ["reader_clock", None]},
    "feed_age_seconds": {"type": ["integer", "null"]},
    "feed_age_minutes": {"type": ["number", "null"]},
    "feed_age_basis": {"type": ["string", "null"], "enum": ["reader_clock", None]},
    "feed_age_null_reason": {"type": ["string", "null"], "enum": [
        "no_feed_updated_at", "unparseable_feed_updated_at", "served_at_before_feed_updated_at", None]},
}
for _t in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost", "get_price_changes"):
    SPEC[_t] = (SPEC[_t][0], SPEC[_t][1], SPEC[_t][2], list(SPEC[_t][3]) + list(_READER_CLOCK_AGE), SPEC[_t][4])
    EXTRA_PROPS.setdefault(_t, {}).update(_READER_CLOCK_AGE)
# P104 (additive): brief says how many held reserved rows were dropped (the list itself stays full-only)
SPEC["compare_gpu_prices"] = (SPEC["compare_gpu_prices"][0], SPEC["compare_gpu_prices"][1], SPEC["compare_gpu_prices"][2],
                              list(SPEC["compare_gpu_prices"][3]) + ["held_reserved_count"], SPEC["compare_gpu_prices"][4])
# P91 (additive): provider-wide outage records stay in brief next to freshness meta
_PROVIDER_OUTAGES = {"provider_outages": {"type": "array", "items": {"type": "object"}},
                     "provider_partial_outages": {"type": "array", "items": {"type": "object"}}}  # P96
for _t in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost"):
    SPEC[_t] = (SPEC[_t][0], SPEC[_t][1], SPEC[_t][2], list(SPEC[_t][3]) + ["provider_outages", "provider_partial_outages"], SPEC[_t][4])  # P110: estimate_job_cost too
    EXTRA_PROPS.setdefault(_t, {}).update(_PROVIDER_OUTAGES)

# P116: the node tier flag sits beside same_node on brief change rows too (small; only when computed)
SPEC["get_price_changes"] = SPEC["get_price_changes"][:4] + (list(SPEC["get_price_changes"][4]) + [
    "node_tier_changed", "node_previous_tier", "node_tier_changed_null_reason"],)
# P116 (Brain #2013, route-cedar-23584): quantity-aware lowest bill stays in brief at the top level (rows unchanged)
for _t in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost"):
    SPEC[_t] = SPEC[_t][:3] + (list(SPEC[_t][3]) + ["quantity_pricing"],) + SPEC[_t][4:]
_P116_QP_SCHEMA = {"type": ["object", "null"], "description": (
    "P116: quantity-aware pricing for the requested GPU count, computed at read time. requested_gpus (1 when none was "
    "given; requested_gpus_given says which); lowest_bill_for_requested_gpus_usd_per_hour and "
    "lowest_bill_for_requested_gpus {rate_id, vendor, gpu, tier, allocated_gpus_for_requested, instances_for_requested, "
    "over_allocation, ...}: the lowest hourly bill among considered rows that serve the requested count "
    "(min_gpus <= requested), where the bill = allocated GPUs x per-GPU hourly price and allocated GPUs = "
    "ceil(max(requested, min_gpus) / gpus_per_instance) x gpus_per_instance. "
    "lowest_rentable_now_bill_for_requested_gpus(_usd_per_hour) is the same among rows confirmed rentable now. "
    "Null with a *_null_reason when no considered row serves the count or none is confirmed rentable now. "
    "A price reference: ranking, recommended_rate and availability are unchanged. min_bill_usd_per_hour stays the "
    "hourly bill at each row's own minimum quantity. Full-mode rows also carry requested_gpus, "
    "allocated_gpus_for_requested, instances_for_requested, bill_for_requested_gpus_usd_per_hour, serves_requested_gpus, "
    "serves_requested_gpus_reason and over_allocation beside min_bill_usd_per_hour. "
    "P124: each pick (lowest_bill_for_requested_gpus and lowest_rentable_now_bill_for_requested_gpus) also carries "
    "form_factor (PCIe, SXM, SXM6, NVL, ...; 'not stated' when the vendor does not state it, never guessed), "
    "last_stock_check_at (UTC time of that row's last stock read, same rule as stock_age_hours), "
    "last_stock_check_basis, last_stock_check_hours_ago, stock_read_state (read, read_expired, never_read) and "
    "last_stock_check_null_reason (never_read when the row has no stock read timestamp; the time is then null, never "
    "invented). A cheaper row of another form factor is not a saving when a specific form is required.")}
for _t in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost"):
    EXTRA_PROPS.setdefault(_t, {})["quantity_pricing"] = _P116_QP_SCHEMA
_P116_TIER_SCHEMA = {
    "node_tier_changed": {"type": ["boolean", "null"], "description": (
        "P116: true when this row's node_id was recorded under a different tier class (spot/interruptible vs secure) "
        "in the committed daily history; false when every recorded observation has the same class; null with "
        "node_tier_changed_null_reason when it cannot be told. From recorded history only, never inferred from price.")},
    "node_tier_class": {"type": ["string", "null"]},
    "node_previous_tier": {"type": ["string", "null"]},
    "node_previous_tier_class": {"type": ["string", "null"]},
    "node_previous_tier_snapshot": {"type": ["string", "null"]},
    "node_tier_changed_null_reason": {"type": ["string", "null"]},
}
for _t in ("compare_gpu_prices", "estimate_job_cost"):
    EXTRA_PROPS.setdefault(_t, {}).setdefault("results", {"type": "array", "items": {"type": "object"}})
    EXTRA_PROPS[_t]["results"].setdefault("items", {"type": "object"}).setdefault("properties", {}).update(_P116_TIER_SCHEMA)
for _l in ("available", "sold_out", "unknown"):
    EXTRA_PROPS.setdefault("find_available_gpus", {}).setdefault(_l, {"type": "array", "items": {"type": "object"}})
    EXTRA_PROPS["find_available_gpus"][_l].setdefault("items", {"type": "object"}).setdefault("properties", {}).update(_P116_TIER_SCHEMA)
EXTRA_PROPS.setdefault("get_price_changes", {}).setdefault("changes", {"type": "array", "items": {"type": "object"}})
EXTRA_PROPS["get_price_changes"]["changes"].setdefault("items", {"type": "object"}).setdefault("properties", {}).update(_P116_TIER_SCHEMA)
# P109 (a)-(c) (outside feedback: marxsignal, hermesagentj, synapseguide): freshness guard beside stock_age_hours on
# find_available_gpus rows, in brief and full. Brief available rows are projected onto the brief row keys, so the new
# keys are added there; brief sold_out / unknown rows keep their full keys.
SPEC["find_available_gpus"] = SPEC["find_available_gpus"][:3] + (
    list(SPEC["find_available_gpus"][3]) + ["max_stock_age_hours", "excluded_by_caller_cutoff", "caller_cutoff_note"],
    list(SPEC["find_available_gpus"][4]) + [
        "stock_age_hours", "stock_guard_hours", "stock_guard_basis", "last_seen_hours_ago",
        "last_seen_hours_ago_null_reason", "caller_cutoff_hours"],
)
_P109_ROW_SCHEMA = {
    "stock_guard_hours": {"type": ["number", "null"], "minimum": 0, "description": (
        "P109: effective stock-claim guard in hours for this row: 8 by default, or the claim's own recorded lifetime "
        "when shorter or longer. A claim older than its guard is shown unknown (stale), never in stock.")},
    "stock_guard_basis": {"type": ["string", "null"], "enum": [
        "default_8h_guard", "shorter_claim_lifetime", "longer_claim_lifetime", None]},
    "last_seen_hours_ago": {"type": ["number", "null"], "minimum": 0, "description": (
        "P109: hours since the last stock read, the same value as stock_age_hours. Null with "
        "last_seen_hours_ago_null_reason when the row has no stock read timestamp; never 0 for a missing read.")},
    "last_seen_hours_ago_null_reason": {"type": ["string", "null"], "enum": ["never_read", None]},
    "caller_cutoff_hours": {"type": "number", "exclusiveMinimum": 0, "description": (
        "P109: present on rows moved from available to unknown (reason caller_cutoff) by max_stock_age_hours.")},
    "stock_guard_basis_source": {"type": ["string", "null"], "enum": [
        "vendor_claim", "observed_recheck_gap", "default", "policy", None], "description": (
        "Provenance of stock_guard_hours: vendor_claim, observed_recheck_gap, default, or policy (a shorter or longer "
        "recorded expiry applied by the freshness policy). Null when a non-default claim lifetime has no recorded source.")},
    "stock_guard_basis_source_null_reason": {"type": ["string", "null"]},
    "guard_unproven_until": {"type": ["object", "null"], "description": (
        "Present on default_8h_guard rows: last_observed_recheck_gap_seconds (or null with reason) and n_rechecks.")},
    "stock_guard_sample_window": {"type": ["object", "null"], "description": (
        "When stock_guard_basis_source is observed_recheck_gap, the {from, to, n_rechecks} sample window; else null.")},
    "stock_guard_sample_window_null_reason": {"type": ["string", "null"]},
    "last_probe_failed_at": {"type": ["string", "null"], "format": "date-time", "description": (
        "On held_stale rows, the UTC Z timestamp when the last probe failed, or null with reason when not recorded.")},
    "last_probe_failed_at_null_reason": {"type": ["string", "null"]},
    "unknown_since": {"type": ["string", "null"], "format": "date-time", "description": (
        "On unknown-stock rows, the UTC Z timestamp since when the row has been unknown, or null with reason.")},
    "unknown_since_basis": {"type": ["string", "null"]},
    "unknown_since_null_reason": {"type": ["string", "null"]},
    "held_stale_until": {"type": ["string", "null"], "format": "date-time", "description": (
        "On held_stale rows, scheduled end timestamp if recorded; otherwise null (event-driven until re-verified).")},
    "held_stale_until_null_reason": {"type": ["string", "null"]},
    "held_stale_end_condition": {"type": ["string", "null"], "enum": [
        "scheduled_expiry", "reverified_price_check", None]},
    "held_stale_expired": {"type": ["boolean", "null"]},
}
for _l in ("available", "sold_out", "unknown"):
    EXTRA_PROPS["find_available_gpus"][_l].setdefault("items", {"type": "object"}).setdefault("properties", {}).update(_P109_ROW_SCHEMA)
EXTRA_PROPS["find_available_gpus"].update({
    "max_stock_age_hours": {"type": "number", "exclusiveMinimum": 0, "description": (
        "P109: echo of the caller's max_stock_age_hours cutoff (present only when given). It only narrows.")},
    "excluded_by_caller_cutoff": {"type": "integer", "minimum": 0},
    "caller_cutoff_note": {"type": "string"},
})

# P119 (gervais, Moltbook d2bc2f9a comment 3296f9d2, Brain #2122): cadence provenance on cleared outage episodes.
# Full mode only (brief never carries provider_outage_history). The block stays an open object; the description
# documents the new per-episode fields.
_OUTAGE_HISTORY_P119 = {"provider_outage_history": {
    "type": "object",
    "description": ("Cleared provider-outage history (full mode). Each cleared_provider_outages[] episode carries "
                     "expected_cadence_hours: a cadence declared by the source, or null with "
                     "expected_cadence_hours_null_reason (source_declared_no_cadence or source_declared_cadence_invalid) "
                     "when the source declared none; expected_cadence_basis (source_declared or null), "
                     "expected_cadence_declared_by_source, expected_cadence_source_field; and "
                     "check_schedule_cadence_hours / check_schedule_cadence_basis, our own stock-check schedule, "
                     "which is never published as the expected cadence."),
}}
for _t in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost"):
    EXTRA_PROPS.setdefault(_t, {}).update(_OUTAGE_HISTORY_P119)

for _t in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost"):  # P7: top-N Rent here line stays in brief
    SPEC[_t] = SPEC[_t][:4] + (list(SPEC[_t][4]) + ["rent_url", "rent_here"],)
# P81 (Brain #1442): node identity, collection presence, and min_bill stay in brief
for _t in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost"):
    SPEC[_t] = SPEC[_t][:4] + (list(SPEC[_t][4]) + list(node_identity.IDENTITY_KEYS) + ["min_bill_usd_per_hour", "min_bill_basis"],)
# P82 (additive): static-feed stock_read_state / outcome stay in brief
_STOCK_READ_OUTCOME = {
    "stock_read_state": {"type": ["string", "null"], "enum": ["never_read", "read", "read_expired", None]},
    "stock_read_outcome": {"type": ["string", "null"], "enum": ["never_attempted", "attempt_failed", "in_stock", "out_of_stock", "unknown", None]},
    "stock_read_outcome_reason": _str,
    "stock_read_state_as_of": {"type": ["string", "null"], "format": "date-time"},
}
# Brief already carries last_known_in_stock / last_known_at for a lapsed claim (P36). P87 adds last_attempt_at and
# last_known_stock_stale to brief only when the newest attempt is later than the last good read (response-size
# budget); full rows always carry all seven fields.
_LAST_KNOWN_BRIEF = ("last_attempt_at", "last_known_stock_stale")
for _t in ("compare_gpu_prices", "find_available_gpus"):
    SPEC[_t] = SPEC[_t][:4] + (list(SPEC[_t][4]) + [
        "stock_read_state", "stock_read_outcome", "stock_read_outcome_reason", "stock_read_state_as_of",
        *_LAST_KNOWN_BRIEF,
    ],)
EXTRA_PROPS["compare_gpu_prices"]["results"]["items"]["properties"].update(_STOCK_READ_OUTCOME)
EXTRA_PROPS["compare_gpu_prices"]["results"]["items"]["properties"].update(_LAST_KNOWN_STOCK)
EXTRA_PROPS["compare_gpu_prices"]["results"]["items"]["properties"].update(_CHECK_RECEIPT)  # P95
# P69 (additive): job-window horizon buckets stay in brief when a horizon is given
SPEC["find_available_gpus"] = (
    SPEC["find_available_gpus"][0],
    SPEC["find_available_gpus"][1],
    SPEC["find_available_gpus"][2],
    list(SPEC["find_available_gpus"][3]) + [
        "needed_from", "needed_until",
        "available_past_horizon", "available_expires_before_horizon", "available_no_expiry",
        "available_past_horizon_total", "available_expires_before_horizon_total",
        "available_no_expiry_total",
    ],
    list(SPEC["find_available_gpus"][4]) + [
        "horizon_bucket", "valid_at_call", "valid_past_start", "valid_past_finish",
    ],
)
# P115 (additive, rivetquill): distinct stock-check counts beside row counts, and the term filter disclosure, in brief
# and full. cheapest_per_stock_check (one cheapest row per stock check, after the term filter) is full-only.
P115_BRIEF_KEYS = [
    "distinct_stock_check_counts", "term", "term_filter_applied", "excluded_by_term", "term_filter_note",
]
for _t in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost"):
    SPEC[_t] = (SPEC[_t][0], SPEC[_t][1], SPEC[_t][2], list(SPEC[_t][3]) + P115_BRIEF_KEYS, SPEC[_t][4])
_P115_INT = {"type": "integer", "minimum": 0}
_P115_COUNTS = {
    "type": "object",
    "description": ("P115: row_count beside distinct_stock_checks (distinct stock_check_request_id values; rows sharing one "
                    "id are one observation). Rows without a request id are in rows_without_request_id and are not counted "
                    "as checks. distinct_stock_checks is null with distinct_stock_checks_null_reason when rows exist but none "
                    "carries a request id. distinct_stock_checks_by_outcome keeps ok, failed, stale, never_checked and "
                    "unknown apart; one check can appear under more than one outcome."),
    "properties": {
        "row_count": _P115_INT, "rows_with_request_id": _P115_INT, "rows_without_request_id": _P115_INT,
        "distinct_stock_checks": {"type": ["integer", "null"], "minimum": 0},
        "distinct_stock_checks_null_reason": {"type": ["string", "null"]},
        "distinct_stock_checks_complete": {"type": "boolean"},
        "distinct_stock_checks_by_outcome": {"type": "object", "additionalProperties": {"type": ["integer", "null"], "minimum": 0}},
        "distinct_stock_checks_by_outcome_null_reason": {"type": "object", "additionalProperties": {"type": "string"}},
        "rows_by_outcome": {"type": "object", "additionalProperties": _P115_INT},
        "rows_without_request_id_by_outcome": {"type": "object", "additionalProperties": _P115_INT},
        "basis": {"type": "string"},
    },
}
_P115_COMMON = {
    "distinct_stock_check_counts_rule": {"type": "string"},
    "cheapest_per_stock_check": {"type": "array", "description": (
        "P115, full mode: one cheapest row per distinct stock_check_request_id among the rows left after every filter, "
        "including term. Rows without a request id are not grouped."), "items": {"type": "object", "properties": {
            "stock_check_request_id": {"type": "string"}, "rows_in_check": _P115_INT,
            "vendor": {"type": ["string", "null"]}, "gpu": {"type": ["string", "null"]}, "tier": {"type": ["string", "null"]},
            "tier_class": {"type": "string"}, "term_months": {"type": ["integer", "null"]},
            "hourly_usd": {"type": ["number", "null"]}, "rate_id": {"type": "string"},
            "stock_check_outcome": {"type": ["string", "null"]}}}},
    "cheapest_per_stock_check_rows_without_request_id": _P115_INT,
    "term": {"type": ["string", "null"], "enum": ["on_demand", "reserved", "1_month", "3_month", "6_month", "12_month",
                                                   "24_month", None],
             "description": "P115: the term filter applied, or null when none was given."},
    "term_filter_applied": {"type": "boolean"},
    "excluded_by_term": _P115_INT,
    "excluded_term_length_unknown": {"type": "integer", "minimum": 0, "description": (
        "P115: reserved rows left out by a month term because their label states no commitment length.")},
    "term_overrides_default_tier_filter": {"type": "boolean", "description": (
        "P115: true when a reserved/month term selected reserved rows that the default on-demand/reserved exclusion "
        "would otherwise leave out.")},
    "supported_terms": {"type": "array", "items": {"type": "string"}},
    "term_filter_note": {"type": ["string", "null"]},
}
for _t in ("compare_gpu_prices", "estimate_job_cost"):
    EXTRA_PROPS[_t].update(_P115_COMMON)
    EXTRA_PROPS[_t]["distinct_stock_check_counts"] = _P115_COUNTS
EXTRA_PROPS["find_available_gpus"].update(_P115_COMMON)
EXTRA_PROPS["find_available_gpus"]["distinct_stock_check_counts"] = {
    "type": "object",
    "description": "P115: distinct stock-check counts per bucket (available, sold_out, unknown) and for all listed rows.",
    "properties": {k: _P115_COUNTS for k in ("available", "sold_out", "unknown", "all")},
}
# P108 (additive): unknown counts by reason, split recoverable vs unrecoverable, stay in brief
# (small fixed-size objects; the brief byte budget for compare_gpu_prices rows is unaffected).
P108_BRIEF_KEYS = [
    "unknown_by_reason", "unknown_recoverable_count", "unknown_unrecoverable_count",
    "unknown_recoverable_by_reason", "unknown_unrecoverable_by_reason",
    "include_unknown", "unknown_rows_included", "unknown_rows_omitted",
    "unknown_by_vendor",
]
SPEC["find_available_gpus"] = (
    SPEC["find_available_gpus"][0],
    SPEC["find_available_gpus"][1],
    SPEC["find_available_gpus"][2],
    list(SPEC["find_available_gpus"][3]) + P108_BRIEF_KEYS,
    SPEC["find_available_gpus"][4],
)
_P108_COUNTS = {"type": "object", "additionalProperties": {"type": "integer", "minimum": 0}}
EXTRA_PROPS["find_available_gpus"].update({
    "unknown_by_reason": {**_P108_COUNTS, "description": (
        "P108: unknown rows by reason (stale, held_stale, no_signal, no_source, static_label, quota, region, "
        "region_unresolved, owner_hold). Counted before include_unknown=false omits the unknown rows.")},
    "unknown_recoverable_count": {"type": "integer", "minimum": 0, "description": (
        "P108: unknown rows whose reason is recoverable (stale, held_stale): a reading that aged out or was held as stale.")},
    "unknown_unrecoverable_count": {"type": "integer", "minimum": 0, "description": (
        "P108: unknown rows with any other reason (no_signal, no_source, static_label, ...). "
        "unknown_recoverable_count + unknown_unrecoverable_count = unknown_total.")},
    "unknown_recoverable_by_reason": _P108_COUNTS,
    "unknown_unrecoverable_by_reason": _P108_COUNTS,
    "unknown_recoverability_rule": {"type": "string"},
    "include_unknown": {"type": "boolean", "description": "P108: whether unknown rows are listed. Default true."},
    "unknown_rows_included": {"type": "boolean"},
    "unknown_rows_omitted": {"type": "integer", "minimum": 0, "description": (
        "P108: unknown rows left out because include_unknown=false. Counts by reason are still reported.")},
})
_P126_COUNTS = {"type": "object", "additionalProperties": {"type": "integer", "minimum": 0}}
EXTRA_PROPS["find_available_gpus"].update({
    "unknown_by_vendor": {
        "type": "array",
        "description": (
            "P126: per-vendor roll-up of unknown stock, one entry per advertiser with at least one unknown row, "
            "sorted by advertiser (case-insensitive). Built from every unknown row before include_unknown=false or "
            "compact mode omits the rows, so it is identical either way and in brief and full mode. "
            "sum(count) = unknown_total, and for each reason the by_reason counts sum to unknown_by_reason. "
            "probe_attempted_at is the newest stock_check_at (stock-check receipt time) among that vendor's unknown "
            "rows, never the price checked_at and never the crashed-probe probe_attempted_at on availability rows; "
            "null with probe_attempted_at_null_reason when no unknown row of the vendor has a stock_check_at. "
            "stale_after is the earliest availability_expires_at among that vendor's unknown rows; null with "
            "stale_after_null_reason (never_read or no_expiry_recorded). No timestamp is invented. "
            "Unknown is not sold out. Empty array when unknown_total is 0."),
        "items": {"type": "object", "properties": {
            "advertiser": {"type": ["string", "null"]},
            "count": {"type": "integer", "minimum": 1},
            "by_reason": _P126_COUNTS,
            "by_read_state": {**_P126_COUNTS, "description": "Counts by stock_read_state (never_read, read, read_expired)."},
            "by_recoverability": {**_P126_COUNTS, "description": "Counts by unknown_recoverability (recoverable, unrecoverable)."},
            "probe_attempted_at": {"type": ["string", "null"], "format": "date-time", "description": (
                "Newest stock_check_at among this vendor's unknown rows (UTC Z), or null.")},
            "probe_attempted_at_basis": {"type": ["string", "null"], "description": (
                "stock_check_at_basis of the row that supplied probe_attempted_at; null when probe_attempted_at is null.")},
            "probe_attempted_at_null_reason": {"type": ["string", "null"], "enum": [
                "never_checked", "no_attempt_time_recorded", None]},
            "by_answer_class": {**_P126_COUNTS, "description": "Counts by stock_check_outcome (ok, failed, stale, never_checked, unknown)."},
            "by_stock_read_outcome": {**_P126_COUNTS, "description": (
                "Counts by stock_read_outcome (never_attempted, attempt_failed, in_stock, out_of_stock, unknown); "
                "shows whether a lapsed reading was in stock or out of stock.")},
            "stale_after": {"type": ["string", "null"], "format": "date-time", "description": (
                "Earliest availability_expires_at among this vendor's unknown rows (UTC Z), or null.")},
            "stale_after_null_reason": {"type": ["string", "null"], "enum": ["never_read", "no_expiry_recorded", None]},
            "rows_with_stock_check_at": {"type": "integer", "minimum": 0},
            "rows_with_availability_expires_at": {"type": "integer", "minimum": 0},
        }},
    },
    "unknown_by_vendor_rule": {"type": "string", "description": (
        "P126: how unknown_by_vendor is built (full mode; brief and compact keep unknown_by_vendor itself).")},
})

# P75 (additive): interruption worst-case, cap flags, and non-comparable missing costs stay in brief
SPEC["estimate_job_cost"] = (
    SPEC["estimate_job_cost"][0],
    SPEC["estimate_job_cost"][1],
    SPEC["estimate_job_cost"][2],
    list(SPEC["estimate_job_cost"][3]) + [
        "non_comparable_costs", "quotes_comparable", "quotes_comparable_note",
        "checkpoint_interval_hours", "acceptable_restarts", "cost_cap_usd",
        "worst_case_job_hours", "worst_case_extra_hours", "over_cost_cap_count",
        "cost_cap_basis", "cheapest_by_worst_case",
    ],
    list(SPEC["estimate_job_cost"][4]) + [
        "interruptible", "worst_case_compute_usd", "worst_case_job_hours",
        "worst_case_extra_hours", "within_cost_cap", "cost_cap_basis",
    ],
)
REFERRAL_DISCLOSURE_SCHEMA = {"type": "string", "description": "One-line referral disclosure, present whenever the result names a "
                              "provider; each provider-naming item then has tracked_url (tagged /go/ redirect)."}
BRIEF_CHOICE_KEYS = ("rate_id", "vendor", "plan", "monthly_cost_usd", "source_url", "verified_at", "checked_at", "tracked_url")


# Unknown-stock split in every compare mode: fixed-size top-level counts only.
SPEC["compare_gpu_prices"] = (
    SPEC["compare_gpu_prices"][:3]
    + (list(SPEC["compare_gpu_prices"][3]) + ["unknown_count", "unknown_recoverable_count",
                                              "unknown_unrecoverable_count", "unknown_count_basis",
                                              "unknown_counts_null_reason"],)
    + SPEC["compare_gpu_prices"][4:]
)
_COMPARE_UNKNOWN_POPULATION = (
    "Over every rate compare_gpu_prices ranked after all filters, before limit (the population named by total). "
    "Excludes held_stale, owner-held, serverless and stale-price rows and rows removed by filters, so it can differ "
    "from find_available_gpus' unknown_total. Null with unknown_counts_null_reason when it cannot be determined.")
EXTRA_PROPS["compare_gpu_prices"].update({
    "unknown_count": {"type": ["integer", "null"], "minimum": 0, "description": (
        "Rates without a firm current stock answer. " + _COMPARE_UNKNOWN_POPULATION)},
    "unknown_recoverable_count": {"type": ["integer", "null"], "minimum": 0, "description": (
        "Unknown-stock rates whose reason is stale or held_stale. " + _COMPARE_UNKNOWN_POPULATION)},
    "unknown_unrecoverable_count": {"type": ["integer", "null"], "minimum": 0, "description": (
        "Unknown-stock rates with any other reason. unknown_recoverable_count + unknown_unrecoverable_count = "
        "unknown_count. " + _COMPARE_UNKNOWN_POPULATION)},
    "unknown_count_basis": {"type": "string", "enum": ["compare_ranked_before_limit"],
                            "description": _COMPARE_UNKNOWN_POPULATION},
    "unknown_counts_null_reason": {"type": "string", "description": "Why the unknown-stock counts are null."},
})


def output_schema(tool: str) -> dict:
    req, list_key, row_req, _, _ = SPEC[tool]
    props = {"ok": {"type": "boolean"}, "mode": {"type": "string", "enum": list(MODES)}, "error": ERROR_SCHEMA}
    if list_key:
        props[list_key] = {"type": "array", "items": {"type": "object", "required": row_req}}
    props.update(EXTRA_PROPS.get(tool, {}))
    props["referral_disclosure"] = REFERRAL_DISCLOSURE_SCHEMA  # T136: one line whenever the result names a provider
    success = {"required": ["ok", "mode"] + req, "not": {"required": ["error"]}}
    omitted = BRIEF_OMITTED_REQUIRED.get(tool)
    if omitted:
        # estimate_job_cost brief mode deliberately drops gpu_family, requested_gpus and citations (they stay in
        # mode=full), so a brief success is only required to carry the full-mode required keys that brief keeps.
        # Full mode keeps every required key; the brief output itself is unchanged.
        brief_req = [k for k in req if k not in omitted]
        success = {
            "not": {"required": ["error"]},
            "if": {"required": ["mode"], "properties": {"mode": {"const": "brief"}}},
            "then": {"required": ["ok", "mode"] + brief_req},
            "else": {"required": ["ok", "mode"] + req},
        }
    return {
        "type": "object",
        "required": ["ok"],
        "properties": props,
        "additionalProperties": True,
        "if": {"properties": {"ok": {"const": False}}},
        "then": {"required": ["ok", "error"]},
        "else": success,
    }


# Tools whose brief success omits some full-mode required top-level keys (by design, to keep brief small).
BRIEF_OMITTED_REQUIRED = {"estimate_job_cost": ("gpu_family", "requested_gpus", "citations")}


def is_error(out) -> bool:
    """T44: the one isError rule for stdio and hosted. True iff the result is the error envelope (ok=false).

    No match is NOT an error: a valid query that matches nothing returns ok=true with an empty list (count 0),
    isError=false. not_found (ok=false) is reserved for a named thing that does not exist or is unsupported
    (unknown GPU/vendor/workload)."""
    return isinstance(out, dict) and out.get("ok") is False



def coerce_object_arg(name: str, value):
    """Accept a JSON object, or a JSON string that parses to an object.

    Returns (object, None) on success, or (None, error_envelope) when the value is
    not valid JSON, or is not an object. Used so rebuild_quote can take either form.
    """
    if isinstance(value, dict):
        return value, None
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return None, error("invalid_argument", f"{name} is not valid JSON")
        if isinstance(parsed, dict):
            return parsed, None
        return None, error("invalid_argument", f"{name} must be an object")
    return None, error("invalid_argument", f"{name} must be an object")


def check_args(fn, args) -> dict | None:
    """Argument check shared by stdio and hosted; price-tool errors also carry the typed outcome."""
    bad = _check_args(fn, args)
    if bad is not None:
        from . import outcome_envelope
        tool = getattr(fn, "__name__", "")
        with outcome_envelope.error_inputs(tool, args):
            return with_error_outcome(tool, bad)
    return None


def _check_args(fn, args) -> dict | None:
    """T44/re26: one argument check for stdio and hosted, run before the tool. Returns the invalid_argument
    envelope for a non-object, a missing required argument, an unknown (extra) argument, or a wrong JSON type;
    None when the arguments are acceptable. Range checks stay in the tools."""
    import inspect
    import typing
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return error("invalid_argument", "arguments must be an object")
    params = inspect.signature(fn).parameters
    extra = sorted(k for k in args if k not in params)
    if extra:
        return error("invalid_argument", arg_hints.format_hint(
            f"unknown argument(s): {', '.join(extra)}; valid: {', '.join(params)}",
            example=arg_hints.FIRST_CALL_EXAMPLES.get(getattr(fn, "__name__", "")),
        ))
    missing = [n for n, p in params.items() if p.default is inspect.Parameter.empty and n not in args]
    if missing:
        return error("invalid_argument", arg_hints.format_hint(
            f"missing required argument(s): {', '.join(missing)}",
            example=arg_hints.FIRST_CALL_EXAMPLES.get(getattr(fn, "__name__", "")),
        ))
    try:
        hints = typing.get_type_hints(fn)
    except Exception:  # noqa: BLE001
        hints = {}
    for k, v in args.items():
        t = hints.get(k)
        if t is None:
            continue
        opts = typing.get_args(t) if typing.get_origin(t) in (typing.Union, getattr(__import__("types"), "UnionType", None)) else (t,)
        if v is None and type(None) in opts:
            continue
        if any(_is_dict_type(o) for o in opts) and isinstance(v, str):
            obj, err = coerce_object_arg(k, v)
            if err is not None:
                return err
            args[k] = obj
            continue
        if not any(_type_ok(v, o) for o in opts if o is not type(None)):
            want = " or ".join(_type_name(o) for o in opts)
            return error("invalid_argument", f"{k} must be {want}")
    return None


def _is_dict_type(t) -> bool:
    import typing
    return t is dict or typing.get_origin(t) is dict


def _type_ok(v, t) -> bool:
    import typing
    if t is bool:
        return isinstance(v, bool)
    if t is int:
        return not isinstance(v, bool) and (isinstance(v, int) or (isinstance(v, float) and v.is_integer()))
    if t is float:
        return not isinstance(v, bool) and isinstance(v, (int, float))
    if t is str:
        return isinstance(v, str)
    if typing.get_origin(t) is list or t is list:
        inner = typing.get_args(t)
        return isinstance(v, list) and (not inner or all(_type_ok(x, inner[0]) for x in v))
    if t is dict or typing.get_origin(t) is dict:
        return isinstance(v, dict)
    return True


def _type_name(t) -> str:
    import typing
    names = {bool: "a boolean", int: "an integer", float: "a number", str: "a string", type(None): "null", dict: "an object"}
    if typing.get_origin(t) is list:
        return "an array"
    return names.get(t, getattr(t, "__name__", str(t)))


def error(code: str, message: str) -> dict:
    code = code if code in ERROR_CODES else "internal_error"
    return {"ok": False, "error": {"code": code, "message": str(message)}}


BRIEF_AVAIL_AUDIT_KEYS = ("stock_read_at", "price_read_at", "price_at_claim_usd", "first_read_at", "second_read_at",
                          "second_read_gap_s", "second_read_basis", "two_read_gap_ok", "price_join_failed",
                          # P36 (additive): last firm stock answer and its check time, kept beside a lapsed claim
                          "last_known_in_stock", "last_known_at",
                          # P68 (additive): the row's claim window, on every row so a client can check it
                          "max_age_hours", "availability_expires_at",
                          "last_known_expires_at", "last_known_max_age_hours", "last_known_outside_window", "availability_expires_claim",
                          # P77 / P44 (additive): shared-host counts; id lists stay out of brief
                          "host_id_basis", "hosts_shared_with_previous", "hosts_added", "hosts_removed", "previous_snapshot_at")


LAST_KNOWN_KEYS = ("last_known_in_stock", "last_known_at")  # same as core.gpu_availability.LAST_KNOWN_KEYS
LAST_KNOWN_WINDOW_KEYS = ("last_known_expires_at", "last_known_max_age_hours", "last_known_outside_window", "availability_expires_claim")
LIVE_CLAIM_WINDOW_KEYS = ("max_age_hours", "availability_expires_at")
DEAL_TOOLS = ("search_deals", "compare_deals", "get_deal")


def _brief_row(tool: str, row: dict, keys: list) -> dict:
    out = {k: row.get(k) for k in keys if k in row}
    if tool in DEAL_TOOLS and "price_usd" in out:  # Gauge rel054 #4 (additive): list_price_usd is always present, null when unknown
        out.setdefault("list_price_usd", None)
    if tool == "compare_gpu_prices" and (row.get("gpu_count") or 1) > 1:  # Gauge T73 fix7 #3 (additive): mark multi-GPU (8x) server rows; 1 is implied, keeps brief small
        out["gpu_count"] = row["gpu_count"]
    if tool == "compare_gpu_prices" and isinstance(row.get("availability"), dict):
        # Gauge T73 F1-F6 #3 (additive): brief rows carry the stock-claim audit fields that full rows hold in availability
        av = row["availability"]
        for k in BRIEF_AVAIL_AUDIT_KEYS:
            if k in av and k not in LAST_KNOWN_KEYS and k not in LAST_KNOWN_WINDOW_KEYS:
                out[k] = av[k]
    out.update(_brief_last_known(row.get("availability")))
    if tool in ("compare_gpu_prices", "find_available_gpus"):
        att, good = row.get("last_attempt_at"), row.get("last_known_stock_read_at")
        if not (row.get("last_known_stock") is not None and isinstance(att, str) and isinstance(good, str)
                and att > good):  # P87: both are UTC "...Z" stamps, so string order is time order
            for k in _LAST_KNOWN_BRIEF:
                out.pop(k, None)
    out.update(_brief_failure_reason(row))
    if not out.get("failure_reason"):
        out.pop("failure_reason", None)
        out.pop("failure_reason_detail", None)
    elif out.get("failure_reason_detail") is None:
        out.pop("failure_reason_detail", None)
    if tool == "compare_gpu_prices":
        out.update(_brief_rate_dates(row))
        out.update(_brief_marketplace(row))
        # P40 (additive): an unknown-stock row says when it is next checked and whether that can fill it (basis/eta: full)
        out.update({k: row[k] for k in ("next_check_at", "will_backfill") if k in row})
    if isinstance(out.get("choice"), dict):
        ch = out["choice"]
        out["choice"] = {k: ch[k] for k in BRIEF_CHOICE_KEYS if k in ch}
        if isinstance(ch.get("availability"), dict):
            out["choice"].update(_brief_last_known(ch["availability"]))
            out["choice"].update(_brief_failure_reason({"availability": ch["availability"], **ch}))
    return out


def _brief_last_known(av) -> dict:
    """P36 (additive): a brief GPU row carries last_known_in_stock / last_known_at only when they add something, i.e.
    the claim lapsed (in_stock null) after a firm answer. Absent means null or equal to in_stock / checked_at; full
    mode always has both inside availability. Keeps brief within its size budget."""
    if isinstance(av, dict) and av.get("in_stock") is None and isinstance(av.get("last_known_in_stock"), bool):
        keys = LAST_KNOWN_KEYS + LAST_KNOWN_WINDOW_KEYS
        return {k: av.get(k) for k in keys if k in av}
    return {}


def _fill_last_known(o) -> None:
    """P36 (additive, display only): give every availability dict in a tool result last_known_in_stock / last_known_at.
    A lapsed claim already carries them (core.gpu_availability.stale_guard); a current firm claim is its own last known
    value; anything else is null. Never invented, and ranking never reads them (it reads in_stock)."""
    from .gpu_availability import last_known, annotate_last_known_window
    if isinstance(o, dict):
        av = o.get("availability")
        if isinstance(av, dict):
            v, t = last_known(av)
            av["last_known_in_stock"], av["last_known_at"] = v, t
            av.update(annotate_last_known_window(av))
        for k, x in o.items():
            if k not in ("receipt", "error"):
                _fill_last_known(x)
    elif isinstance(o, list):
        for x in o:
            _fill_last_known(x)


def _brief_failure_reason(row) -> dict:
    """P41 (additive): a brief GPU row carries failure_reason (+ detail) only when the source gave a
    classified no or failure. Absent means null; full mode always has both inside availability."""
    from .probe_reason import classify
    src = row if isinstance(row, dict) else {}
    d = classify(src if src.get("availability") or "in_stock" in src or "availability_reason" in src else {"availability": src})
    out = {}
    if d.get("failure_reason"):
        out["failure_reason"] = d["failure_reason"]
        if d.get("failure_reason_detail"):
            out["failure_reason_detail"] = d["failure_reason_detail"]
    return out


def _fill_failure_reason(o, parent: dict | None = None) -> None:
    """P41 (additive, display only): give every availability dict failure_reason / failure_reason_detail.
    A lapsed out-of-stock claim keeps sold_out (or a source-stated region/quota) beside last_known_in_stock.
    Null when the source does not say. Never invented; ranking never reads these."""
    from .probe_reason import apply
    if isinstance(o, dict):
        av = o.get("availability")
        if isinstance(av, dict):
            apply(av, o if parent is None else {**parent, **o})
            for k in ("failure_reason", "failure_reason_detail"):
                o[k] = av.get(k)
        for k, x in o.items():
            if k not in ("receipt", "error"):
                _fill_failure_reason(x, o if "availability" in o or "advertiser" in o or "vendor" in o else parent)
    elif isinstance(o, list):
        for x in o:
            _fill_failure_reason(x, parent)


def _brief_rate_dates(row: dict) -> dict:
    """Brain #584 / eddie_compute / P81: a brief row carries effective_at (+ basis) only when it is known.
    min_bill_usd_per_hour (+ basis) is always present (equals hourly_usd when min_gpus is 1; null when an
    input is missing). Full mode always has all four."""
    out = {}
    if row.get("effective_at"):
        out.update({k: row.get(k) for k in ("effective_at", "effective_at_basis")})
    out["min_bill_usd_per_hour"] = row.get("min_bill_usd_per_hour")
    out["min_bill_basis"] = row.get("min_bill_basis")
    return out


def _brief_marketplace(row: dict) -> dict:
    """P45 (additive): brief marketplace rows carry composition_flag when set, a compact marketplace_query
    (literal only, not the long URL), and offer_count / lowest_offer_usd when present. Absent = not a
    marketplace median, or null/empty. Full mode always has the full objects. Keeps brief within 0.4x."""
    out = {}
    if row.get("composition_flag"):
        out["composition_flag"] = row["composition_flag"]
    q = row.get("marketplace_query")
    if isinstance(q, dict) and q.get("literal"):
        out["marketplace_query"] = {"literal": q["literal"]}
    if row.get("offer_count") is not None:
        out["offer_count"] = row["offer_count"]
    if row.get("lowest_offer_usd") is not None:
        out["lowest_offer_usd"] = row["lowest_offer_usd"]
    return out


def _strip_brief_receipts(b: dict) -> None:
    """P95 F1: remove stock_check_* / price_check_* from every list in a brief response (results, available, sold_out,
    unknown, provider_outages). Full mode is untouched. Mutates b."""
    def strip(o):
        if isinstance(o, dict):
            for k in [k for k in o if k.startswith(("stock_check_", "price_check_"))]:
                del o[k]
            for v in o.values():
                strip(v)
        elif isinstance(o, list):
            for v in o:
                strip(v)
    for k, v in b.items():
        if isinstance(v, (list, dict)):
            strip(v)


def _brief_row_bytes(row: dict) -> int:
    """Bytes the budgeted fields add to a serialized brief row: the p45 measure (key, value, and the ', ' joining it)."""
    return sum(len(json.dumps(k)) + 2 + len(json.dumps(row[k])) + 2 for k in BRIEF_BUDGET_KEYS if k in row)


def _bound_brief_strings(rows: list) -> list:
    """Cut any budgeted string past its maximum length (ASCII '...' marker); returns what was cut, for brief_trimmed."""
    cut = []
    for r in rows:
        for k, mx in BRIEF_STRING_MAX.items():
            v = r.get(k)
            if isinstance(v, str) and len(v) > mx:
                r[k] = v[:mx - 3] + "..."
                cut.append({"rate_id": r.get("rate_id"), "field": k, "chars_omitted": len(v) - (mx - 3)})
    return cut


def _trim_brief_tail(b: dict) -> None:
    """Brief byte budget: drop what a reader can restore from brief_trimmed, bound every budgeted string, then keep rows
    only while their budgeted fields fit BRIEF_BUDGET_BYTES (first row always kept). Nothing that differs from the stated
    value is dropped silently, so a row with a different as-of or reason keeps its own, and omitted rows are counted."""
    rows = [r for r in b["results"] if isinstance(r, dict)]
    as_of = next((r.get("stock_read_state_as_of") for r in rows if "stock_read_state_as_of" in r), None)
    reason_map, state_map = dict(BRIEF_REASON_WHEN_ABSENT), dict(BRIEF_STATE_WHEN_ABSENT)
    for field, fixed_map in (("stock_read_outcome_reason", reason_map), ("stock_read_state", state_map)):
        # an outcome with no fixed value gets the value shared by two or more of THIS response's rows (declared below)
        seen: dict = {}
        for r in rows:
            o, v = r.get("stock_read_outcome"), r.get(field)
            if isinstance(o, str) and o not in fixed_map and isinstance(v, str):
                seen.setdefault(o, {}).setdefault(v, 0)
                seen[o][v] += 1
        for o, counts in seen.items():
            v, n = max(counts.items(), key=lambda kv: kv[1])
            if n >= 2:
                fixed_map[o] = v
    trimmed = state_trimmed = False
    for r in rows:
        if as_of is not None and r.get("stock_read_state_as_of") == as_of:
            del r["stock_read_state_as_of"]
            trimmed = True
        fixed = reason_map.get(r.get("stock_read_outcome"))
        if fixed is not None and r.get("stock_read_outcome_reason") == fixed:
            del r["stock_read_outcome_reason"]
            trimmed = True
        fixed_state = state_map.get(r.get("stock_read_outcome"))
        if fixed_state is not None and r.get("stock_read_state") == fixed_state:
            del r["stock_read_state"]
            state_trimmed = True
    info = {}
    if trimmed:
        info = {"stock_read_state_as_of": as_of, "stock_read_outcome_reason_when_absent": reason_map}
    if state_trimmed:
        info["stock_read_state_when_absent"] = state_map
    cut = _bound_brief_strings(rows)
    keep, used = 0, 0
    for r in b["results"][:BRIEF_BUDGET_ROWS]:
        n = _brief_row_bytes(r) if isinstance(r, dict) else 0
        if keep and used + n > BRIEF_BUDGET_BYTES:
            break
        keep, used = keep + 1, used + n
    if keep == min(len(b["results"]), BRIEF_BUDGET_ROWS):
        keep = len(b["results"])  # the budgeted rows all fit: rows past BRIEF_BUDGET_ROWS (limit > 8) are returned as asked
    omitted = len(b["results"]) - keep
    if omitted:
        del b["results"][keep:]
        if isinstance(b.get("count"), int):
            b["count"] = keep  # count = rows returned; total still says how many matched
        info["rows_omitted"] = {"count": omitted, "rows_returned": keep, "reason": "brief_byte_budget",
                                "budget_bytes": BRIEF_BUDGET_BYTES,
                                "full_mode": "call again with mode=full (same arguments) to get every row"}
    kept_ids = {r.get("rate_id") for r in b["results"] if isinstance(r, dict)}
    cut = [c for c in cut if c["rate_id"] in kept_ids or c["rate_id"] is None]
    if cut:
        info["strings_truncated"] = cut
    if info:
        b["brief_trimmed"] = info


def finalize(tool: str, out, mode: str = "full") -> dict:
    """Wrap a raw tool result in the contract envelope."""
    if not isinstance(out, dict):
        return with_error_outcome(tool, error("internal_error", "tool returned a non-object result"))
    if isinstance(out.get("error"), dict) and set(out) <= {"error", "ok"}:
        e = out["error"]
        return with_error_outcome(tool, error(e.get("code") or "internal_error", e.get("message") or ""))
    _, list_key, _, brief_keys, brief_row = SPEC[tool]
    out = golinks.annotate(copy.deepcopy(out))
    # T136: tagged /go/ link per provider + one referral line (additive, both modes)
    out = golinks.add_rent_here(out, tool)  # P7: Rent here / rent_url on top N booking rows
    _fill_last_known(out)  # P36: every availability in a result says its last firm stock answer (null when never firm)
    _fill_failure_reason(out)  # P41: keep a failed/no probe's fixed reason (null when the source does not say)
    if mode == "full":
        if tool == "compare_gpu_prices":
            out["brief_trimmed"] = None  # full rows are never trimmed; same key set as brief (brief is a subset of full)
        full = {"ok": True, "mode": "full", **out}
        strip_raw_collector_fields(full)  # P95 B1: raw collector receipt fields are inputs only, never published
        return _annotate_price_outcome(tool, full, out)
    b = {k: copy.deepcopy(out[k]) for k in brief_keys if k in out}
    if tool in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost"):  # P110: estimate brief outage lists too
        _strip_brief_receipts(b)  # P95 F1: brief mode never carries check receipts
    if tool == "compare_gpu_prices" and isinstance(out.get("constraints"), dict) and "applied" in out["constraints"]:
        b["constraints"] = {"applied": copy.deepcopy(out["constraints"]["applied"])}  # T115: applied constraints stay in brief
    if tool == "get_deal" and "price_usd" in b:
        b.setdefault("list_price_usd", None)
    if list_key and isinstance(b.get(list_key), list):
        b[list_key] = [_brief_row(tool, r, brief_row) if isinstance(r, dict) else r for r in b[list_key]]
    if tool == "compare_gpu_prices" and isinstance(b.get("results"), list):
        b["brief_trimmed"] = None
        _trim_brief_tail(b)
    brief = {"ok": True, "mode": "brief", **b}
    strip_raw_collector_fields(brief)  # P95 B1
    if tool == "estimate_job_cost":  # P117/P118 (additive): decision fields + compact planning band stay in brief
        from . import stale_planning
        stale_planning.brief_estimate(brief, out)
    if tool in _STALE_POINTER_TOOLS:
        _brief_stale_pointer(tool, brief, out)
    return _annotate_price_outcome(tool, brief, out)


# Trial live dogfood (Dec 24): brief compare/estimate said the stale rows "are in stale_prices" / "See stale_prices",
# but brief drops stale_prices, so the summary pointed at a field the caller cannot see. Brief now says where they are.
_STALE_POINTER_TOOLS = ("compare_gpu_prices", "estimate_job_cost")


def _brief_stale_pointer(tool: str, brief: dict, full: dict) -> None:
    s = brief.get("summary")
    stale = full.get("stale_prices")
    if not isinstance(s, str) or "stale_prices" in brief or not isinstance(stale, list) or not stale:
        return
    n = len(stale)
    if "Stale rows are in stale_prices;" in s:
        brief["summary"] = s.replace(
            "Stale rows are in stale_prices;",
            f"The {n} stale row(s) are in stale_prices in mode=full (brief omits them);")
    elif "See stale_prices, or pass" in s:
        brief["summary"] = s.replace(
            "See stale_prices, or pass",
            f"See stale_prices with mode=full (brief omits them), or pass")
    brief["stale_prices_in"] = "full"
    brief.setdefault("excluded_stale", n)


def _annotate_price_outcome(tool: str, result: dict, full: dict) -> dict:
    """Additive outcome envelope, row_key, can_use_now and unknown_class on price tools (brief and full)."""
    from . import outcome_envelope
    if tool not in outcome_envelope.PRICE_TOOLS:
        return result
    try:
        outcome_envelope.save_before_annotation(result)
        return outcome_envelope.annotate(tool, result, full)
    except Exception:  # noqa: BLE001  additive annotations never turn an answer into an error
        return result


def error_inputs(tool: str, *args, **kwargs):
    from . import outcome_envelope
    return outcome_envelope.error_inputs(tool, *args, **kwargs)


def with_error_outcome(tool: str, out):
    """Additive outcome on public price-tool error responses; ok and error {code, message} stay as they are."""
    from . import outcome_envelope
    return outcome_envelope.attach_error_outcome(tool, out)


def capture_before_annotation(tool: str, compact=False):
    from . import outcome_envelope
    return outcome_envelope.capture_before_annotation(tool in outcome_envelope.PRICE_TOOLS and not compact, compact=bool(compact))


def finish_size_guard(result, holder):
    from . import outcome_envelope
    return outcome_envelope.finish_size_guard(result, holder)
