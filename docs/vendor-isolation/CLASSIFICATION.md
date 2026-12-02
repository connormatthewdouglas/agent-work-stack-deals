# Job test classification (vendor isolation, 2026-12-02)

Every collected pytest nodeid is either **hard-gate** (job `tests()` / `LW_JOB_GATE=hard`) or **vendor-health** (`vendor_health.py` / `LW_JOB_GATE=vendor_health`).
CI and ad-hoc full runs leave `LW_JOB_GATE` unset and run both classes. Nothing is skipped, xfailed, or dropped.

- collected: 1858 (plus the usual `test_user_agent_sent` deselect)
- hard-gate: 1738
- vendor-health: 120

## Rules

### Vendor-health (whole file)
- `test_build_clore.py` — vendors: Clore.ai. Clore snapshot/parser tests tied to that vendor's live capture.
- `test_civo_probe.py` — vendors: Civo. Civo probe and live fixture/refresh tests.
- `test_cloudrift_l40s_alternate_quote.py` — vendors: CloudRift. CloudRift L40S live quote/recite.
- `test_cloudrift_rtx5090_alternate_quote.py` — vendors: CloudRift. CloudRift RTX 5090 live quote/recite.
- `test_cloudrift_rtx5090_recite_2026_11_28.py` — vendors: CloudRift. CloudRift 2026-11-28 recite against the official page.
- `test_cost_pages.py` — vendors: (unattributed / live pages). Reads generated live cost pages; a live vendor's claim or rank change must not reset the whole feed. Generate integrity stays in test_generated_pages_match (hard-gate).
- `test_e2e_inr_prefix_alternate_quote.py` — vendors: E2E Networks. E2E INR-prefix live quote/recite.
- `test_import_clore_snapshot.py` — vendors: Clore.ai. Clore snapshot import and thin-market holds.
- `test_job_cost_serverless.py` — vendors: Modal, Koyeb. Live Modal/Koyeb serverless rows in rates and compare/job-cost results. A vendor-health quarantine holds that vendor out of rates; these assertions must not reset the whole feed.
- `test_lambda_price_effective.py` — vendors: Lambda. Lambda price_effective_at parse and refresh.
- `test_sdpe30_providers.py` — vendors: Massed Compute. Massed official-page stamps and held-provider rules.
- `test_stack_cost_pages_serverless.py` — vendors: Modal, Koyeb. Live Modal/Koyeb presence in stack/cost-page serverless helpers. Same quarantine-vs-rates reason as test_job_cost_serverless.

### Vendor-health (nodeid prefix)

- `tests/test_gpu.py::test_records_schema_and_compat_fields` — vendors: Modal. Includes a live assertion that Modal per-second rows are present in rates; must not hard-gate a Modal quarantine.
- `tests/test_import_wider.py::test_modal_h100_per_second_never_ranked_in_any_pricing_mode` — vendors: Modal. Hardcoded/live Modal per-second amount; this assertion froze gpu-refresh for every vendor.
- `tests/test_p41_failed_probes.py::test_live_feed_lapsed_no_is_sold_out_and_no_source_is_null` — vendors: (unattributed, alert only). Live-feed content window for lapsed-sold H100 rows; must not block scout-import (unattributed: alert only).
- `tests/test_gpu.py::test_new_families_and_modal_per_second` — vendors: Modal. Asserts Modal per-second rows in the live catalog.
- `tests/test_gpu_model_json.py::test_modal_rows_carry_preemption_quote` — vendors: Modal. Live Modal preemption quote on generated model JSON.
- `tests/test_job_cost_serverless.py::test_real_modal_and_koyeb_rows_are_serverless` — vendors: Modal, Koyeb. Live Modal/Koyeb serverless classification from the feed.
- `tests/test_job_cost_serverless.py::test_koyeb_and_modal_held_out_of_l40s_job_cost_in_every_mode` — vendors: Modal, Koyeb. Live Modal/Koyeb hold behavior in job-cost results.
- `tests/test_check_gpu_sources.py::test_e2e_official_page_text` — vendors: E2E Networks. E2E official page USD text.
- `tests/test_e5_availability.py::test_verda_oos_demoted_not_dropped` — vendors: Verda (formerly DataCrunch). Live Verda out-of-stock demotion.
- `tests/test_f1_stack_availability.py::test_optimize_stack_skips_oos_verda` — vendors: Verda (formerly DataCrunch). Live Verda OOS in optimize_stack.
- `tests/test_f1_stack_availability.py::test_agent_stack_skips_oos_verda` — vendors: Verda (formerly DataCrunch). Live Verda OOS in agent_stack.
- `tests/test_gpu_availability.py::test_verda_auth_label_and_false_is_out_of_stock` — vendors: Verda (formerly DataCrunch). Live Verda auth/OOS label.
- `tests/test_gpu_history.py::test_verda_b300_vram_mapped_on_read` — vendors: Verda (formerly DataCrunch). Verda B300 vram mapping from live/history source.
- `tests/test_gpu_pricing_thin_market.py::test_clore_thin_markets_held_not_ranked` — vendors: Clore.ai. Clore thin-market hold against live/captured rows.
- `tests/test_gpu.py::test_families_threshold_and_runpod` — vendors: RunPod. Live RunPod family/threshold assertion.
- `tests/test_f3_find_available_gpus.py::test_live_feed_does_not_promote_unknown_or_stale` — vendors: (unattributed, alert only). Live-feed promotion rule against current gpu-prices.json (unattributed).

### Hard-gate (default)

Whole-feed integrity, schema/contract, fixtures, CI wiring, or generator/catalog rules that do not assert a particular vendor's live price, stamp, or feed-window content.

Includes schema/contract tests, `test_generated_pages_match` / restamp / `check_gpu_changes`, catalog structure, security, CI, MCP, fixture unit tests, `check_feed_integrity`, and these isolation tests themselves.

## Vendor-health nodeids

### (unattributed)
- `tests/test_cost_pages.py::test_twelve_pages_in_sitemap`
- `tests/test_cost_pages.py::test_eligibility_fails_closed`
- `tests/test_cost_pages.py::test_pages_math_and_exclusions`
- `tests/test_cost_pages.py::test_out_of_stock_ranked_last_and_excluded`
- `tests/test_cost_pages.py::test_unlabelled_and_nvlink_variants_named_not_mixed`
- `tests/test_cost_pages.py::test_ovh_marked_ex_tax_and_index_page_linked`
- `tests/test_cost_pages.py::test_rtx4090_has_cheapest_line_with_3_plus_vendors`
- `tests/test_cost_pages.py::test_h1_scoped_cheapest_and_page_lowest`
- `tests/test_cost_pages.py::test_h2_availability_wording_all_pages`
- `tests/test_cost_pages.py::test_i1_rtx4090_page_lowest_line_from_feed`
- `tests/test_cost_pages.py::test_j_site_wording`
- `tests/test_cost_pages.py::test_j3_page_ties_match_mcp_rule`
- `tests/test_cost_pages.py::test_j5_explainer_not_doubled`
- `tests/test_cost_pages.py::test_0327_new_h100_a100_rows_live_and_sourced`
- `tests/test_cost_pages.py::test_0327_old_note_cleared_and_tie_rule_shared`
- `tests/test_cost_pages.py::test_j7_regions_cite_supporting_urls`
- `tests/test_cost_pages.py::test_j8_cheapest_a100_summary_names_memory_sizes`
- `tests/test_cost_pages.py::test_index_a100_is_80gb_only`
- `tests/test_cost_pages.py::test_j8_80gb_clause_covers_every_variant_from_feed`
- `tests/test_cost_pages.py::test_k1_cheapest_pages_rank_out_of_stock_last`
- `tests/test_cost_pages.py::test_k2_cost_a100_any_variant_80gb_line_from_feed`
- `tests/test_cost_pages.py::test_scout_v25_lambda_clore_render`
- `tests/test_cost_pages.py::test_scout_v25_runpod_stale_label_follows_last_known_not_newer_checked_at`
- `tests/test_cost_pages.py::test_k2_mcp_a100_summary_names_cheapest_80gb`
- `tests/test_cost_pages.py::test_k2_mcp_a100_summary_pinned_fixture`
- `tests/test_cost_pages.py::test_0330_other_variants_intro_and_in_stock_time`
- `tests/test_cost_pages.py::test_0330_stale_guard_unit`
- `tests/test_cost_pages.py::test_0330_mcp_stale_rows_unknown_not_ranked_last`
- `tests/test_cost_pages.py::test_0330_import_refuses_old_snapshot`
- `tests/test_cost_pages.py::test_re17_expires_at_on_every_stock_claim`
- `tests/test_f3_find_available_gpus.py::test_live_feed_does_not_promote_unknown_or_stale`
- `tests/test_p41_failed_probes.py::test_live_feed_lapsed_no_is_sold_out_and_no_source_is_null`

### Civo
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[In stock-True]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[in stock-True]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[IN STOCK-True]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[  In   stock  -True]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[Out of stock-False]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[out of stock-False]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[OUT OF STOCK-False]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[  Out of stock -False]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[Available-None]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[Sold out-None]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[In-stock-None]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[in-stock-None]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[Limited-None]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[unknown-None]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[-None]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[None-None]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[True-None]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[1-None]`
- `tests/test_civo_probe.py::test_status_text_mapping_unknown_stays_unknown[raw18-None]`
- `tests/test_civo_probe.py::test_live_h100_fixture_in_stock_and_commitment_ladder`
- `tests/test_civo_probe.py::test_live_h100_html_flight_payload_parses`
- `tests/test_civo_probe.py::test_live_a100_fixture_both_sizes_in_stock`
- `tests/test_civo_probe.py::test_out_of_stock_maps_false`
- `tests/test_civo_probe.py::test_other_status_and_missing_status_stay_unknown`
- `tests/test_civo_probe.py::test_multi_gpu_rows_are_skipped`
- `tests/test_civo_probe.py::test_unmapped_gpu_is_not_emitted`
- `tests/test_civo_probe.py::test_availability_rows_cover_ondemand_and_6_12_24_month_tiers`
- `tests/test_civo_probe.py::test_commitment_price_matches_fixture_ladder`
- `tests/test_civo_probe.py::test_commitment_price_missing_cell_stays_unreadable`
- `tests/test_civo_probe.py::test_refresh_rereads_civo_reserved_from_pricing_visible_ladder`
- `tests/test_civo_probe.py::test_refresh_civo_reserved_miss_does_not_restamp`

### CloudRift
- `tests/test_cloudrift_l40s_alternate_quote.py::test_old_pricing_table_quote_is_gone_without_alternate`
- `tests/test_cloudrift_l40s_alternate_quote.py::test_l40_alternate_quote_parses_same_on_demand_and_reserved_prices`
- `tests/test_cloudrift_l40s_alternate_quote.py::test_refresh_adopts_l40_sentence_when_price_is_unchanged`
- `tests/test_cloudrift_rtx5090_alternate_quote.py::test_old_mo_quote_is_gone_without_the_new_sentence`
- `tests/test_cloudrift_rtx5090_alternate_quote.py::test_pricing_alternate_quote_parses_same_on_demand_and_reserved_prices`
- `tests/test_cloudrift_rtx5090_alternate_quote.py::test_refresh_adopts_month_labels_when_price_is_unchanged`
- `tests/test_cloudrift_rtx5090_alternate_quote.py::test_month_label_line_price_move_updates_each_tier_uniquely`
- `tests/test_cloudrift_rtx5090_alternate_quote.py::test_refresh_recites_moved_chart_prices_and_keeps_quote_ids`
- `tests/test_cloudrift_rtx5090_recite_2026_11_28.py::test_old_reserved_prices_are_gone_from_the_official_page`
- `tests/test_cloudrift_rtx5090_recite_2026_11_28.py::test_parse_listed_recites_new_on_demand_and_reserved_prices`
- `tests/test_cloudrift_rtx5090_recite_2026_11_28.py::test_refresh_applies_the_sub_50_percent_recitation_and_preserves_quote_id`
- `tests/test_cloudrift_rtx5090_recite_2026_11_28.py::test_live_checks_find_the_new_quote_tokens`

### Modal,Koyeb
- `tests/test_job_cost_serverless.py::test_real_modal_and_koyeb_rows_are_serverless`
- `tests/test_job_cost_serverless.py::test_koyeb_and_modal_held_out_of_l40s_job_cost_in_every_mode`
- `tests/test_job_cost_serverless.py::test_held_rows_match_compare_gpu_prices`
- `tests/test_job_cost_serverless.py::test_only_serverless_prices_is_a_clear_not_found`
- `tests/test_job_cost_serverless.py::test_mcp_brief_keeps_count_and_reasons`
- `tests/test_stack_cost_pages_serverless.py::test_gpu_options_never_include_modal_or_koyeb`
- `tests/test_stack_cost_pages_serverless.py::test_optimize_stack_lists_held_rows_and_never_picks_them`
- `tests/test_stack_cost_pages_serverless.py::test_agent_stack_plan_never_names_serverless_cheapest`
- `tests/test_stack_cost_pages_serverless.py::test_cost_pages_use_the_shared_rule_not_the_tier_word`
- `tests/test_stack_cost_pages_serverless.py::test_cost_pages_real_feed_has_no_serverless_rows`
- `tests/test_stack_cost_pages_serverless.py::test_owner_held_vendor_is_neither_an_option_nor_listed_as_held_serverless`

### Clore.ai
- `tests/test_build_clore.py::test_rtx_5090_d_is_not_counted_as_rtx_5090`
- `tests/test_build_clore.py::test_same_vram_laptop_and_d_still_excluded`
- `tests/test_build_clore.py::test_offline_cli_writes_the_importer_snapshot`
- `tests/test_build_clore.py::test_second_read_counts_available_listings_and_waits_60s`
- `tests/test_build_clore.py::test_failed_second_read_omits_the_fields`
- `tests/test_gpu_pricing_thin_market.py::test_clore_thin_markets_held_not_ranked`
- `tests/test_import_clore_snapshot.py::test_median_published_and_below_five_held`

### Lambda
- `tests/test_lambda_price_effective.py::test_parse_price_effective_at_from_vendor_sentence`
- `tests/test_lambda_price_effective.py::test_refresh_sets_price_effective_at_without_changing_price`
- `tests/test_lambda_price_effective.py::test_refresh_does_not_invent_a_date_when_the_page_has_none`
- `tests/test_lambda_price_effective.py::test_build_rates_holds_before_effective_and_ranks_after`
- `tests/test_lambda_price_effective.py::test_price_not_yet_effective_helpers`
- `tests/test_lambda_price_effective.py::test_pages_show_not_yet_effective_note`
- `tests/test_lambda_price_effective.py::test_effective_date_eligibility_follows_lw_avail_now`

### E2E Networks
- `tests/test_check_gpu_sources.py::test_e2e_official_page_text_matches_exact_usd_after_inr`
- `tests/test_check_gpu_sources.py::test_e2e_official_page_text_flags_when_usd_amount_does_not_match`
- `tests/test_e2e_inr_prefix_alternate_quote.py::test_old_quote_is_gone_without_the_inr_sentence`
- `tests/test_e2e_inr_prefix_alternate_quote.py::test_pricing_alternate_quote_parses_same_usd_prices`
- `tests/test_e2e_inr_prefix_alternate_quote.py::test_refresh_adopts_inr_prefix_when_usd_price_is_unchanged`

### Massed Compute
- `tests/test_sdpe30_providers.py::test_massed_compute_file_is_listed_on_demand_not_a_manual_snapshot`
- `tests/test_sdpe30_providers.py::test_massed_refresh_run_start_precedes_row_fetch_stamps`
- `tests/test_sdpe30_providers.py::test_massed_compute_rows_match_official_1x_quotes`
- `tests/test_sdpe30_providers.py::test_massed_compute_left_out_unpriced_or_unclassed_or_unstated_vram`
- `tests/test_sdpe30_providers.py::test_sdpe30_held_providers_have_no_vendor_file`

### Verda (formerly DataCrunch)
- `tests/test_e5_availability.py::test_verda_oos_demoted_not_dropped`
- `tests/test_f1_stack_availability.py::test_optimize_stack_skips_oos_verda`
- `tests/test_f1_stack_availability.py::test_agent_stack_skips_oos_verda`
- `tests/test_gpu_availability.py::test_verda_auth_label_and_false_is_out_of_stock`
- `tests/test_gpu_history.py::test_verda_b300_vram_mapped_on_read`

### Modal
- `tests/test_gpu.py::test_new_families_and_modal_per_second`
- `tests/test_gpu.py::test_records_schema_and_compat_fields`
- `tests/test_gpu_model_json.py::test_modal_rows_carry_preemption_quote`
- `tests/test_import_wider.py::test_modal_h100_per_second_never_ranked_in_any_pricing_mode`

### RunPod
- `tests/test_gpu.py::test_families_threshold_and_runpod`

