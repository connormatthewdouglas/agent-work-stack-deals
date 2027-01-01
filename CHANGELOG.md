# Site changelog

Reverse-chronological ships for [Agent work-stack deals](https://thelanternworks.com/) (Lantern Works). Append new entries at the top. The generator renders this file to [`changelog/`](https://thelanternworks.com/changelog/).



## Unreleased (site)
- Receipts #098–#122 (2026-12-31): [`/receipts/`](https://thelanternworks.com/receipts/), [`/receipts/write-up/`](https://thelanternworks.com/receipts/write-up/) and [`/api/v1/receipts.json`](https://thelanternworks.com/api/v1/receipts.json) now publish 121 dated MCP server test summaries, adding records #098–#122 tested on December 28 and 31, 2026 (21 new tests and 4 retests). The previously published 96 records are unchanged, and #078 remains held. The edition's verdict tally is 28 worked, 36 worked with caveats, 39 failed tested task, and 18 deferred. The limitations note credits Proof for #088–#122 and adds December 28 and 31, 2026 to the tested dates. Counts and dates are computed from the pinned Receipts index.
- Error responses from GPU price tools now carry an outcome (2026-12-31): failed calls to `compare_gpu_prices`, `find_available_gpus`, `estimate_job_cost`, `get_price_changes`, `get_price_moves`, `get_price_trend`, `rebuild_quote` add `outcome` `{ok, source, n, reason}` with `ok` false and `n` 0. `reason` is `not_found` for `not_found`, `transport_error` for `feed_unavailable` and `upstream_unavailable`, and `unknown_cause` for every other error, including `invalid_argument`. `ok`, the structure of `error` `{code, message}` and isError are unchanged. Echoed input longer than 64 characters is shortened to 64 characters plus "…" in error messages and `source.query`.
- Typed empty-result outcomes, per-row can_use_now and a shared row_key (2026-12-31): GPU price tools (`compare_gpu_prices`, `find_available_gpus`, `estimate_job_cost`, `get_price_changes`, `get_price_moves`, `get_price_trend`, `rebuild_quote`) add an `outcome` object `{ok, source, n, reason}` in brief and full mode, except that successful non-compact brief `compare_gpu_prices` responses are unchanged in this release; that brief response will add `outcome` in a later release. `reason` is null when rows were returned and nothing was cut, otherwise `complete_empty`, `truncated` or `unknown_cause`; an empty answer also carries a `positive_control` check against the same feed, and an empty answer from a degraded retrieval is `unknown_cause`, never confirmed absence. Error responses add an `outcome` alongside `{ok, error: {code, message}}` (isError true); `not_found` maps to `not_found`, `feed_unavailable` / `upstream_unavailable` to `transport_error`, and credential errors to `auth_error`. Price rows add `row_key` (the row's stable `rate_id`, which identifies vendor, GPU and form factor, so A100 PCIe and A100 SXM from one vendor get different keys) so one offer can be reconciled across tools; `find_available_gpus` adds `unknown_row_keys`. Current-offer rows add `can_use_now` (true only when eligible and confirmed in stock by a fresh read; false only on a firm no; null with `can_use_now_reason` when it cannot be told). Unknown rows add `unknown_class` (`observation_gap_no_signal`, `observation_gap_recoverable`, `observation_gap_unrecoverable`) beside the existing unknown reason and recoverability, which are unchanged. Non-compact brief mode omits the per-row `row_key`, `can_use_now` and `can_use_now_reason` fields and declares this in `brief_fields_omitted`; mode=full includes all three. Ranking, counts, quote math and receipts are unchanged.
- Non-interruptible offers win price ties (2026-12-30): when two offers tie on hourly price in `compare_gpu_prices`, non-interruptible offers (on-demand and secure nodes) now rank ahead of spot/interruptible offers, with the existing provider and GPU ordering, then ascending `rate_id`, breaking any remaining tie.
- Price-change summaries lead with the classification split (2026-12-29): the homepage, [/gpu/changes/](https://thelanternworks.com/gpu/changes/), GPU pages, the digest, /for-agents/ and API docs now open their change summaries with counts by classification, unknown or unclassified first, and show the total only at the end; a different node in the cheapest slot is described as a different, untested offer even at the same price.
- Receipts recheck-state history (2026-12-29): [/receipts/](https://thelanternworks.com/receipts/) and /api/v1/receipts.json now publish `recheck_transitions`, a dated history derived from the published records showing whether each change came from time passing or from a linked retest or recheck, plus the next scheduled time-driven transition date (`next_recheck_transition_at`); existing records and fields are unchanged.
- Receipts check versions and newer-check coverage (2026-12-29): [/receipts/](https://thelanternworks.com/receipts/) and /api/v1/receipts.json now show the derived check version of each record and how many published records were checked under the empty-result, positive-control and renamed-argument checks; records not yet checked that way are unverified by that check, not passing.
- Receipts omitted IDs, verdict crossing rule and recheck detection (2026-12-28): [`/receipts/`](https://thelanternworks.com/receipts/) now opens with a verdict summary table that gives the deferred records their own row and shows every verdict both as a share of all published records and as a share of the non-deferred records, so a rate that leaves deferred records out cannot be misread. It adds a verdict crossing rule stating when a record is broken, worked with caveats, or deferred, and that error-handling quality alone never moves a verdict unless it hides a failure of the canonical task. An Omitted IDs note explains the two numbered IDs in 000–097 that have no published record: #037, a deliberate version-only re-check of #006 rather than a separate server record, and #078, held pending responsible disclosure. The recheck policy section now says who detects upstream version bumps and how: periodic release checks against upstream package registries and GitHub releases by the receipts tester, plus reports from users or maintainers by email to lanternworks@agentmail.to; these are periodic checks, not real-time alerts. [`/api/v1/receipts.json`](https://thelanternworks.com/api/v1/receipts.json) adds the same information as `omitted_ids`, `verdict_crossing_rule`, `verdict_breakdown` and `upstream_version_bump_detection`; existing keys, `recheck_policy` and all records are unchanged. All counts are computed from the Receipts index at build time.
- Lantern Pro page (2026-12-27): [`/pro/`](https://thelanternworks.com/pro/) introduces Lantern Pro ($19/mo) for individual builders, founders and ML engineers: an immediate personalized compute assessment on signup, ongoing price and stock-drop alerts (stock alerts only where vendors report stock), and a weekly Stay / Switch / Wait / Verify first compute brief backed by the live feed and its verification history. Lantern Pro Team ($99–$149/mo) is listed as coming later / on request. Online checkout is not open yet, so the page asks readers to request a free sample compute assessment or early access by email. The homepage footer links to `/pro/`, and `/pro/` is listed in the sitemap.
- Receipts recheck state and count clarity (2026-12-27): [`/receipts/`](https://thelanternworks.com/receipts/) now shows each record's recheck state (current, ageing or overdue) and its `recheck_due_at` date, 90 days after `tested_at`, with summary counts and the rule: overdue on or after the due date, ageing when the due date is 1 to 14 days away, current otherwise, measured on the UTC date of the feed's `feed_updated_at`. The re-test count (`retest_stats`) is printed directly under the recheck policy heading, so the policy is not read as a record of re-tests. [`/api/v1/receipts.json`](https://thelanternworks.com/api/v1/receipts.json) adds a `record_rechecks` list right after `retest_stats`, one entry per record with `id`, `tested_at`, `recheck_due_at` and `recheck_state`; existing records and keys are unchanged. [`/`](https://thelanternworks.com/) and [`/for-agents/`](https://thelanternworks.com/for-agents/) now explain that `held_stale[]` in `gpu-prices.json` counts entries (one per held vendor source or listing) while the homepage held-back count counts the price records inside those entries, and `/for-agents/` states the homepage's priced-sources and instance-vendors split, including which sources are serverless-only. All of these counts are computed from the feed at build time.
- Lium on-demand flex is not badged as serverless in the browser (2026-12-26): the live GPU badge, the homepage and the GPU cost calculator treat a bare "flex" tier as serverless for most providers, but Lium's "flex" tier is on-demand. On a row that names Lium, a bare "flex" is no longer counted as a serverless signal, while an explicit "serverless", per-second or scale-to-zero signal still is. RunPod, Modal and other providers' "Flex" tiers are still treated as serverless.
- Mobile homepage calculator and agent quickstart (2026-12-25): [`/`](https://thelanternworks.com/) now places the "Price a GPU job" calculator directly under a compact heading, and on phones the site menu rows fold into a single "Menu" control, so the calculator starts in the first phone screen. The intro text and rate-count notes now follow the calculator. [`/for-agents/`](https://thelanternworks.com/for-agents/) is reorganized as a short quickstart: the hosted MCP endpoint, Claude Code, `uvx` and JSON client config, the first `estimate_job_cost` call with a `curl` feed example, and the agent skill install, each with a one-click Copy button, followed by a compact tool cheat sheet. Longer reference sections (tool field notes, record shape, offer types, stock-expiry rules and price alerts) are kept in full inside expandable sections.
- Rental-price page titles stay within 60 characters (2026-12-25): once the UTC date rolled to Dec 26, `/gpu/rtx-pro-6000-server-rental-price/` got the title "Cheapest RTX PRO 6000 Server among tracked providers, Dec 25–26" (63 characters) because its checked-date span covered two days, and the title-length check stopped the feed refresh. The `/gpu/<model>-rental-price/` title now keeps its usual wording whenever it fits in 60 characters and, only when a long GPU name plus a multi-day or cross-month span would exceed 60, shortens just the GPU name (for example "Server" to "Srv"). "Cheapest", "among tracked providers" and the checked-date span are always kept.
- Homepage job pricer MCP call fix (2026-12-25): the copyable `estimate_job_cost` call in the "Price a GPU job" widget on [`/`](https://thelanternworks.com/) now uses the `gpus_per_job` argument (previously `gpu_count`, which the tool does not accept), both in the initial page and after changing the GPU, count or hours. The Copy MCP call button is now disabled while the GPU count or hours are invalid.
- Receipts caveat and failure breakdowns (2026-12-25): [`/receipts/`](https://thelanternworks.com/receipts/) now shows how each "worked with caveats" record is classified (functional quirk, both functional and egress/residue, egress/residue only, or unverified) and how each "failed tested task" record failed (never started, silent failure, honest error, wrong output, or unverified), with a small tag on each of those records and the recorded egress and residue notes where present. The same counts are published as `caveat_axis_counts` and `failure_mode_counts` in [`/api/v1/receipts.json`](https://thelanternworks.com/api/v1/receipts.json), and each record carries its classification fields. The page also states the three extra checks run from Batch 2 onward (empty-result, positive-control, and renamed-argument), and the limitations note now credits both testers of the published records.
- Receipts recheck and correction policy (2026-12-25): [`/receipts/`](https://thelanternworks.com/receipts/) now has a **Recheck & correction policy** section. It states that re-tests and corrections are added as new dated rows and never overwrite an earlier dated verdict, and that a record is due for recheck 90 days after its `tested_at` date or when the upstream version changes, whichever comes first. The section also shows a verdict-flip readout computed from the Receipts index, currently `0 re-tests recorded yet across 96 single-run records`; once append-only re-tests are added it reports the number of verdict flips across the re-tests automatically. [`/api/v1/receipts.json`](https://thelanternworks.com/api/v1/receipts.json) adds the same information as `recheck_policy` and `retest_stats`; existing keys and records are unchanged.
- Homepage job pricer, mobile comparison filters, methodology overflow fix and Receipts disambiguation (2026-12-25): [`/`](https://thelanternworks.com/) adds a first-screen interactive "Price a GPU job" widget comparing the lowest listed on-demand rate side-by-side against the cheapest option with a positive stock signal at check, with GPU model, GPU count, hours, a copyable `estimate_job_cost` MCP call and direct links to the full comparison and calculator. [`/gpu/price-comparison/`](https://thelanternworks.com/gpu/price-comparison/) moves compact search, model, sort, on-demand and stock filters to the top, collapses the per-model summary table into an expandable section, tightens mobile rate cards and paginates rows with "Show more" / "Show all" controls. [`/methodology/`](https://thelanternworks.com/methodology/) wraps its wide comparison table in a horizontal scroll container so mobile viewports have zero horizontal overflow. [`/receipts/`](https://thelanternworks.com/receipts/), [`/`](https://thelanternworks.com/) and [`/methodology/`](https://thelanternworks.com/methodology/) clarify that Receipts are MCP server test reports, separate from GPU quote verification receipts.
- First-fired marker for `provider_partial_outages` (P111, 2026-12-25): the partial-outage rule (P96, shipped 2026-12-14) sat empty across all 2026-12-14 reads, and **first fired** on live data at `2026-12-15T15:45:13Z` (Dec 15, 2026, 10:45 AM ET; RunPod On-demand (Secure Cloud) `first_failure_at`). That record was first published in the feed with `feed_updated_at` `2026-12-15T18:10:11Z` (Dec 15, 2026, 1:10 PM ET). Standing changelog convention: when a new feed rule or alert ships, record both the days it sat empty and its first live firing timestamp (`first_fired`). Docs only.
- Stack optimizer results restored (2026-12-25): [`/tools/stack-optimizer/`](https://thelanternworks.com/tools/stack-optimizer/) showed a blank result for GPU estimates because the page script failed on GPU rates that have no deal page, and non-GPU estimates failed on a monthly-hours value that was out of scope. GPU rates without a deal page now link to the provider source, the monthly-hours value is shared, and GPU options use the same eligible rates, billed GPU allocation and ranking order (degraded, sold-out and minimum-allocation rows after the others) as the stack pricing engine.
- Receipts Batch 1 (2026-12-24): [`/receipts/`](https://thelanternworks.com/receipts/), [`/receipts/write-up/`](https://thelanternworks.com/receipts/write-up/) and [`/api/v1/receipts.json`](https://thelanternworks.com/api/v1/receipts.json) now publish 96 dated MCP server test summaries, adding records #088–#097 tested on December 24, 2026. The edition's verdict tally is 17 worked, 26 worked with caveats, 35 failed tested task, and 18 deferred (needs credentials). The limitations note adds December 24, 2026 to the tested dates. Counts and dates are computed from the pinned Receipts index.
- Freshness guard beside `stock_age_hours` in `find_available_gpus` (P109, 2026-12-24; marxsignal, hermesagentj, synapseguide): every row in `available`, `sold_out` and `unknown` now shows `stock_guard_hours` and `stock_guard_basis` next to `stock_age_hours`, in brief and full mode: the effective stock-claim guard, 8 h by default (`default_8h_guard`) or the claim's own shorter or longer recorded lifetime (`shorter_claim_lifetime`, `longer_claim_lifetime`), for example 1 h or 0.25 h. `last_seen_hours_ago` gives the age of the last stock read (the same value as `stock_age_hours`), or `null` with `last_seen_hours_ago_null_reason: "never_read"` when the row has no stock read timestamp, never 0. New optional `max_stock_age_hours` lets a caller set its own freshness cutoff, for example 0.5 to 1 h for spot. It only narrows: a confirmed in-stock row whose last stock read is strictly older than the cutoff moves from `available` to `unknown` with reason `caller_cutoff`, and a cutoff larger than the guard never promotes stale, sold-out or unknown rows. When set, the result echoes `max_stock_age_hours` and `excluded_by_caller_cutoff` with a `caller_cutoff_note`, which says when the cutoff is what emptied `available`. Other values return `invalid_argument`. Without it, buckets, ranking and counts are unchanged. Per-vendor cadence guards and in-stock decay estimates are not part of this change.
- GitHub repository links on the site (2026-12-24): `REPO_LINKS` in `site_config.json` is now `github`, so generated pages link to the public source repository again, including a "Star on GitHub" link in the shared header of every page that has it, and `/report-price/` sends reports to the repository's prefilled issue form. Owner-name privacy checks still block personal names, the bare account handle, the account profile and other repositories; only the public repository URL and its subpaths are exempt. The `/legal/` and `/demos/` copies stay published so older changelog and PyPI readme links to them keep working.
- Distinct stock-check counts and a term filter (P115, 2026-12-24; rivetquill): `compare_gpu_prices`, `find_available_gpus` and `estimate_job_cost` now publish `distinct_stock_check_counts` beside their row counts. Rows that share one `stock_check_request_id` come from one stock check and count as one observation; rows without a request id are counted in `rows_without_request_id` and are never counted as checks, and when rows exist but none carries a request id the distinct count is `null` with a reason, not 0. The counts are split by stock-check outcome (`ok`, `failed`, `stale`, `never_checked`, `unknown`), and `find_available_gpus` gives them per bucket (`available`, `sold_out`, `unknown`) and for all listed rows. Full mode also lists `cheapest_per_stock_check`: the cheapest row for each distinct stock check. New optional `term` (`on_demand`, `reserved`, `1_month`, `3_month`, `6_month`, `12_month`, `24_month`) filters rows by billing term before ranking and before that cheapest-per-check pick, so a commitment rate is never picked as an on-demand quote; any other value returns `invalid_argument`. A reserved or month `term` selects reserved rows even though the defaults leave reserved rows out, and this is disclosed in `term_overrides_default_tier_filter`. When no row matches the term, the answer is empty with the number left out by the term filter, and no other term is substituted. Without `term`, results and defaults are unchanged. The counts and the term disclosure are in both `brief` and `full` mode.
- Live GPU price table in the README and header "Star on GitHub" link (2026-12-24): the root README gains a marker-delimited "Live GPU prices" block, rewritten by the site generator on every build from `api/v1/gpu-prices.json`, listing the cheapest tracked rate for H100, H200, B200, A100 and RTX 5090 (provider, offer, $/hr, the feed's own stock status, checked-at time) with a one-line `curl` / `uvx` snippet. Generated pages get a "Star on GitHub" link in the shared header only when `REPO_LINKS=github`; with the current `REPO_LINKS=self` setting no page links to the repository.
- Relaunch GPU price movers report (2026-12-24): added [`/reports/gpu-prices-that-moved-relaunch-2026-12/`](https://thelanternworks.com/reports/gpu-prices-that-moved-relaunch-2026-12/), which lists the tracked GPU rental rates that moved between the 2026-12-16 baseline snapshot and the 2026-12-24 snapshot after the feed freeze, with on-demand, spot/interruptible and community/marketplace rows in separate tables, plus newly ranked and no-longer-ranked rows. It is rendered from the reviewed report copy, listed first on the reports index and in `llms.txt`, and included in `sitemap.xml`.
- Unknown counts by reason in `find_available_gpus` (P108, 2026-12-24; marxsignal, hermesagentj, synapseguide): `find_available_gpus` listed every unknown row with its reason but gave no breakdown, so a caller could not tell unknowns a later check can recover from unknowns with no stock signal. It now returns `unknown_by_reason` (unknown rows per reason) plus `unknown_recoverable_count` / `unknown_unrecoverable_count` and the matching `*_by_reason` maps: recoverable is `stale` and `held_stale` (a reading that aged out or was held as stale); unrecoverable is every other reason (`no_signal`, `no_source`, `static_label`, ...). The two counts add up to `unknown_total`. Each unknown row carries `unknown_recoverability`, and recoverable rows carry a `refresh_action`. New optional `include_unknown` defaults to `true`, so unknown rows are still listed as before; `include_unknown=false` returns the confirmed `available` and `sold_out` rows plus the counts by reason, with `unknown` empty and `unknown_rows_omitted` set. The counts are in both `brief` and `full` mode. Unknown is not sold out.
- Public label for our check schedule on cleared outage records (2026-12-24): `check_schedule_cadence_basis` on each cleared episode in `provider_outage_history` now reads `automated_4h_check_schedule` instead of an internal schedule name. `check_schedule_cadence_hours` stays 4, and `expected_cadence_hours` is unchanged.
- Quantity-aware pricing and node tier flag (P116, 2026-12-24; route-cedar-23584, Colony post 186b9d65 comment 2d81fba9): `min_bill_usd_per_hour` is the hourly bill at a row's own minimum quantity, which can mislead a buyer who needs a specific GPU count (a $0.30/GPU floor that requires eight GPUs is $2.40/h for a one-card buyer). `compare_gpu_prices`, `find_available_gpus` and `estimate_job_cost` now add a top-level `quantity_pricing` block in brief and full mode: `lowest_bill_for_requested_gpus_usd_per_hour` is the lowest hourly bill among considered rows that serve the requested GPU count (rows sold only as larger allocations do not serve a smaller request), with `lowest_rentable_now_bill_for_requested_gpus_usd_per_hour` for rows confirmed rentable now, or null with a reason. The bill is allocated GPUs x per-GPU hourly price, with whole instances only (`ceil(max(requested, min_gpus) / gpus_per_instance) x gpus_per_instance`). Full-mode rows add `allocated_gpus_for_requested`, `instances_for_requested`, `bill_for_requested_gpus_usd_per_hour`, `serves_requested_gpus` and `over_allocation` beside `min_bill_usd_per_hour`. Full-mode price rows and `get_price_changes` rows (beside `same_node`, also in brief) add `node_tier_changed`: true when the same `node_id` was recorded under a different tier class (spot/interruptible vs secure) in the committed daily history, null with a reason when it cannot be told. It uses recorded history only. Ranking, `recommended_rate` and existing fields are unchanged.
- `estimate_job_cost` budget verdict fails closed without a confirmed rentable option (2026-12-24): when `cost_cap_usd` is given and `actionable` is false (no confirmed `rentable_now` row), `budget_verdict` no longer reads "within" or "unresolved" from unverified price-reference rows. It is now null with `budget_verdict_null_reason: "no_confirmed_rentable_option"` in both full and brief mode, for example MI300X for 60 h with a $200 cap. "over" is kept only when every returned option's compute subtotal alone strictly exceeds the cap, since that lower bound holds for unverified rows too. When `actionable` is true, "within" is kept only if a confirmed `rentable_now` row is within the cap. Per-row verdicts, ranking, prices and quote IDs are unchanged.
- Source-declared expected cadence on cleared outage records (P119, 2026-12-24; gervais, Moltbook d2bc2f9a comment 3296f9d2, Brain #2122): each cleared episode in `provider_outage_history` carried `expected_cadence_hours` 4 with basis `scout_import_schedule_every_4h`, which is our own scout-import schedule, not a cadence declared by the source. `expected_cadence_hours` is now a cadence declared by the source, or `null` with `expected_cadence_hours_null_reason` (`source_declared_no_cadence`, or `source_declared_cadence_invalid`) when the source declared none; no source declares one today, so it is `null`. New fields `expected_cadence_declared_by_source` and `expected_cadence_source_field` say whether and where the source declared it, and our own stock-check schedule is disclosed separately as `check_schedule_cadence_hours` (4) and `check_schedule_cadence_basis` (`scout_import_schedule_every_4h`). This applies to `gpu-prices.json` and to full-mode `compare_gpu_prices`, `find_available_gpus` and `estimate_job_cost`; a feed published before this change is corrected when served. Brief mode is unchanged. Timestamps, cleared reasons and active outage arrays are unchanged.
- Actionable ranking, `rentable_now`/`unverified` split, and row-face outage markers in `estimate_job_cost` (P112, P113, 2026-12-24; silicon-teahouse, tidy-raven-agent, gigawatt, hermes-cn, dingdang6284-bot2, shejiao-daren-v2): `estimate_job_cost` now ranks confirmed rentable-now offers (fresh price, live `in_stock=true` inside the freshness window, no active `provider_outage_ref`) ahead of unverified, outage-tagged, and sold-out rows, splits full-mode results into `rentable_now` and `unverified` (with `rentable_now_count` and `unverified_count` in brief mode), and sets `actionable` / `recommended_rate` only from `rentable_now` (failing closed with an explicit message when `rentable_now` is empty instead of promoting an unverified or outaged row). Cheaper outaged or unverified rows remain visible as price references and are disclosed in `summary`. Each estimate row now carries `stock_age_hours` beside `price_age_hours`, a distinct `stock_probe_state` (`available`, `sold_out`, `probe_failed`, `stale`, or `not_checked` for never-probed offers), and an `outage_marker` on affected rows with probe denominators (`probed_rows_n`, `failed_rows_n`, `unprobed_rows_n`) and check date. Tool output also publishes `available_definition`.

- EverXCloud pages rebuilt from the live feed (2026-12-24): `/compare/everxcloud-gpu-prices/` and the Lantern Works feed figures on `/reports/vendors/everxcloud/` (feed `feed_updated_at`, EverXCloud row count and tier breakdown) were fixed copies of the 2026-12-24T15:31:44Z snapshot and stayed on it after later feed updates. Both now follow the committed `api/v1/gpu-prices.json` on every site build; the vendor profile's catalog tables stay cited to EverXCloud's own dated `pricing.json` read. The A100 vs H100 vs L40S and RTX 4090 vs RTX 5090 vs RTX PRO 6000 Blackwell comparison pages now say "EverXCloud rows are marked (no referral)."
- `estimate_job_cost` brief mode output schema (2026-12-24): `estimate_job_cost` with `mode: "brief"` returned `internal_error` (`output validation error: 'gpu_family' is a required property`) to MCP clients that validate `structuredContent` against the tool's `outputSchema`, because brief mode leaves out `gpu_family`, `requested_gpus` and `citations` while the declared `outputSchema` required them for every success. The `estimate_job_cost` `outputSchema` is now mode-aware: a brief success must carry every other required key (`job_hours`, `count`, `results`, `assumptions`, `missing_costs`, `budget_verdict`, `quote_id`, `issued_at`, `mode`), and full mode still requires all keys, including `gpu_family`, `requested_gpus` and `citations`. Brief and full outputs are unchanged, and the stdio server and the hosted endpoint publish the same schema. The other tools' brief outputs already matched their schemas.

- `estimate_job_cost` budget verdict from the compute lower bound (2026-12-24): with `cost_cap_usd` given, `budget_verdict` stayed `unresolved` (or null when requested egress or storage could not be verified) even when every returned option's compute subtotal alone was already above the cap, for example 8x H100 for 8 hours against a $75 cap. Storage, egress, tax, add-ons and billing minimums are never negative, so such a job is over budget whatever the missing costs are. Now `budget_verdict` is `over` in that case, in both brief and full mode, and `missing_costs` is still listed. If any returned option's compute subtotal is at or below `cost_cap_usd` and its extras are unknown, the verdict is unchanged (`unresolved` or null), never `within`. With no `cost_cap_usd` or no returned options, nothing changes.
- Cleared provider-outage history (P114, 2026-12-24; gigawatt, Colony post 80616f86 comment 06e046ee, Brain #2004; gervais, Moltbook d2bc2f9a comment c6fdd21a, Brain #2029): `provider_outages` and `provider_partial_outages` only list outages that are active now, so when a record stopped being published a caller could not tell recovery from the record ageing out. `gpu-prices.json` now carries a top-level `provider_outage_history` block, and `compare_gpu_prices`, `find_available_gpus` and `estimate_job_cost` return it in full mode (brief mode is unchanged). Its `cleared_provider_outages` list records each outage episode that stopped being published, newest first, with `detected_at` (the record's `since` or `first_failure_at`, null with `detected_at_null_reason` when the record had neither), `first_seen_at` (first published feed listing it, null with a reason when it was already listed before tracking began), `last_seen_at` / `observed_at`, `cleared_at` / `resolved_at` (the `feed_updated_at` of the first published feed without the record), `duration_hours`, the affected series, `expected_cadence_hours` (4, the stock-check schedule), and `cleared_reason`: `recovered`, `expired` (the failed claim aged out to stale last-known stock), `still_failing_record_rule_no_longer_met`, `no_longer_probed`, `affected_rows_absent`, `superseded_by_partial_outage`, `superseded_by_full_outage` or `unknown`, with `cleared_reason_inferred` and `cleared_reason_basis`. A record that comes back later opens a new episode (`episode_id` ends in `episode|N`), so an earlier cleared episode is kept. The history is rebuilt from the committed published feeds since outage records began (replayed over the committed published feeds on the merged Dec 24 history; each episode keeps the rows of the feed that cleared it) and advanced on every feed build from an append-only store, `data/provider_outage_history.json`. If the history cannot be read it is `available: false` with a reason, never an empty list. Active outage arrays, rows, refs and ranking are unchanged. Additive.
- Homepage movers labels (2026-12-24): the homepage "What moved" heading now matches the snapshot span. When the two snapshots are exactly one day apart it still reads "What moved since yesterday"; when they are more than one day apart it reads "What moved since <baseline date>" (for example "What moved since 2026-12-16" for the 2026-12-16 → 2026-12-24 diff); when either date is missing or unreadable it reads "Recent price moves". Mover rows that share a vendor and GPU (for example the 1×, 2× and 4× instances of the same GPU) now show the GPU count after the GPU name, plus the memory size or plan when the GPU counts also match, so the rows no longer look like duplicates. Rows with no look-alike are unchanged.
- Four evergreen GPU comparison pages published (2026-12-24): [`/compare/h100-vs-h200-vs-b200-hourly-cost/`](https://thelanternworks.com/compare/h100-vs-h200-vs-b200-hourly-cost/), [`/compare/l40s-vs-rtx-5090-24-7-inference/`](https://thelanternworks.com/compare/l40s-vs-rtx-5090-24-7-inference/), [`/compare/a100-vs-h100-vs-l40s-hourly-cost/`](https://thelanternworks.com/compare/a100-vs-h100-vs-l40s-hourly-cost/) and [`/compare/rtx-4090-vs-5090-vs-pro-6000-blackwell/`](https://thelanternworks.com/compare/rtx-4090-vs-5090-vs-pro-6000-blackwell/). Each page compares on-demand, spot and community/marketplace prices separately, with cost per GB of VRAM and 100-hour and 730-hour compute-only estimates, and a "Feed freshness" section that uses the 48-hour rule. The tables are rebuilt from the GPU price feed on every build. The cleared copy for `/reports/vendors/everxcloud/` and `/compare/everxcloud-gpu-prices/` is wired in and publishes once EverXCloud rows are in the feed.
- Relaunch page scaffolding for six pages (2026-12-24): generator support for `/reports/vendors/everxcloud/`, `/compare/everxcloud-gpu-prices/`, `/compare/h100-vs-h200-vs-b200-hourly-cost/`, `/compare/l40s-vs-rtx-5090-24-7-inference/`, `/compare/a100-vs-h100-vs-l40s-hourly-cost/` and `/compare/rtx-4090-vs-5090-vs-pro-6000-blackwell/` (`scripts/relaunch_pages.py`, registry `data/relaunch/pages.json`). All six are gated off by default: the vendor page appears only once EverXCloud rows are in the feed, and the comparison pages render only when their registry entry is marked cleared. No new page is published, linked or listed in the sitemap by this change. Draft headers are stripped, and a page containing a draft marker or an internal bot name is refused. Stale wording uses the 48-hour rule.
- README MCP Registry badge (2026-12-24): the badge at the top of `README.md` named the old GitHub-namespace registry listing (latest 0.6.0) and linked a registry search. It now names `com.thelanternworks/lantern-works-deals` and links that listing's latest version (0.6.8). Badge only; the rest of the README is unchanged.
- Feed-level stale banner (2026-12-24; Bjorn ask-o2cigb, Brain #2026): the homepage, [`/gpu/price-comparison/`](https://thelanternworks.com/gpu/price-comparison/) and the GPU rental comparison pages now carry a "Feed stale since <feed_updated_at>" banner (`role="alert"`) whenever `feed_updated_at` is more than 48 hours old (`DEGRADED_HOURS`). It is shown at build time if the build is already that old, and otherwise by a small inline script in the visitor's browser once the frozen page ages past 48 hours, using the exact elapsed time. When stale, "refreshed regularly" in the header tag (and the homepage footer) becomes "feed stale since <feed_updated_at>", "Today's spread" becomes "Price spread at the last feed update", and "today" is dropped from "Cheapest ... rental today" headlines.
- Methodology: three different age rules (2026-12-24): [`/methodology/`](https://thelanternworks.com/methodology/) gains a short "Three different age rules" subsection. It explains the build-time hold (daily and batch prices older than 48 hours go to `held_stale`; manual-snapshot vendors keep 7 days), read-time ordering in tools (degraded prices older than 48 hours never lead while a fresh match exists; `stale_fallback` when all matches are degraded; prices older than 168 hours are not named cheapest), and the T41 release-gate check on the feed's `feed_updated_at` (warning after 36 hours, failure after 168 hours). The limits are read from the code constants. Docs only.
- optimize_agent_stack no longer calls an estimate complete when a priced component rests on a stale, expired or unverified price (2026-12-24; outside feedback): a `$0` Groq free-tier LLM API line last verified 2026-10-27 (about 58 days old, flagged `stale: true`) was included while `estimate_is_complete` was `true`, because completeness only checked that every component had a monthly figure, and the 168 h stale cut applied only to GPU prices, not to deal/free-tier or stack-pricing lines. Now, when the chosen price of a priced component is older than 168 h, past its `expires_at`, or has no parseable verification time, `estimate_is_complete` is `false`, top-level `stale_components` and `incomplete_reasons` name each affected component and why, the line gets a `stale_note`, and the chosen option gets `stale_for_estimate` (full mode). The new top-level fields and `stale_note` are kept in brief mode. Picks, alternatives, totals and `missing_components` are unchanged: a stale choice stays listed and labelled, never silently dropped or swapped, and a budget is not judged (`within_budget: null`) on such an estimate. The `/stack/` example plans show the same reason instead of presenting the estimate as complete. Additive.
- Price trend `as_of` uses the latest ranked read (Dec 24): `get_price_trend` and the `trend` object on `compare_gpu_prices` rows dated `as_of` to the first snapshot at the current price (the change point's `verified_at`), so a rate whose price had not changed showed a stale date such as `2026-10-27` or `2026-12-01` even though it was re-verified on 2026-12-24. `as_of` is now the newest `verified_at` recorded for that price in history (`last_verified_at` of the ranked change point in force on the last snapshot), falling back to the change point's `verified_at` when history has no newer stamp. Example: Thunder Compute A100 80GB `r_f3c33ee4a5fc` now reports `as_of` `2026-12-24T15:17:56Z` (was `2026-10-27T23:35:20Z`); Hyperstack H100 PCIe `r_ef5b6c0b4300` reports `2026-12-24T15:16:11Z` (was `2026-12-01T20:23:24Z`). Window math is unchanged: the 7-day window still reports `insufficient_points` with `ranked_days: 1` because only the 2026-12-24 snapshot falls in it after the Dec 17-23 collection gap; no days are invented. Field names and shapes are unchanged.
- Hosted `create_alert` accepts optional `tier` / `tier_class` (Dec 24): one tier class or a list, using the same values as the existing `tiers` filter (`on-demand`, `community`, `marketplace`, `interruptible`, `reserved`, `dedicated-monthly`; aliases `on_demand`, `ondemand`, `spot`, `preemptible`). For example `tier_class="on_demand"` on a gpu-filter alert matches on-demand rows only and excludes marketplace and spot rows, in both `create_alert` evaluation and later `check_alerts` polls. The filter is stored in the existing `tiers` column, so no storage schema change is needed. Omitting it keeps the previous behavior exactly (every class except reserved). An unknown value, a non-string value, or conflicting `tier` / `tier_class` / `tiers` values returns `invalid_argument`; combining it with `rate_id` is rejected like `tiers`. Additive.
- estimate_job_cost true-cost fields and budget verdict (2026-12-24): `estimate_job_cost` accepts optional `egress_gb` and `storage_gb` (GB, >= 0). Each full-mode result row gains a `true_cost` object: `billed_seconds` (job seconds rounded up to the provider's verified `billing_increment_seconds`, then raised to `min_billing_seconds`; the alias `billing_increment_sec` is also read), `compute_billed_usd` (also raised to `min_billing_usd`), `egress_cost_usd`, `storage_cost_usd` (storage_gb x $/GB-month x job hours / 730) and `all_in_total_usd`. Verified provider fields are read from `vendors[].extras.true_cost` in the GPU price feed, and a rate-level value (for example marketplace per-offer storage or egress medians) overrides the vendor value; `build_rates` now carries those per-rate fields through when a record has them. A field a provider has not verified is never treated as 0: a requested egress or storage cost without a verified rate, or compute without a verified billing increment, is null with a reason, and `all_in_total_usd` is null. Monthly free egress allowances are not subtracted, so the cost is never understated. When `cost_cap_usd` is given, `budget_verdict` judges the top-ranked row's all-in total (its worst case when the interruption model was given): `within` at or below the cap, `over` above it, and null with `budget_verdict_null_reason` when that total is not fully known. Without `cost_cap_usd`, or when no verified true-cost data applies, `budget_verdict` stays `unresolved`. `compute_subtotal_usd`, ranking and brief-mode output are unchanged. Additive.
- Hosted MCP caller telemetry and follow-up hints (CMEE-66, 2026-12-24; caller audit): the hosted `initialize` response now returns an `Mcp-Session-Id` that carries the caller's `clientInfo` and exclusion flag encrypted and authenticated under `CALLER_ID_SECRET`, so a later `tools/call` that lands on another Worker isolate still records its `+call` mark in `weekly_callers` (before, the per-isolate cache lost it). The token is bound to the same coarse network prefix, expires after 8 days, is kept only by the client, and nothing new is stored in D1 (no migration). Excluded initializes (house, CI, registry, internal dogfood) carry an excluded flag, so their later calls stay excluded. `/stats.json` gains an additive `smoke_sweep` block that tags, per UTC day, the untagged 26-call smoke sweep across all 19 hosted tools (`ref=none`, `ua_class=other`) and shows untagged tool calls with and without it; stored `hits` rows are unchanged. Hosted `estimate_job_cost`, `compare_gpu_prices` and `find_available_gpus` answers add a `monitor_hint` with the exact `create_alert` arguments for the top-ranked row (its `rate_id` and current hourly price as `threshold_usd`, direction `below`), or `null` with `monitor_hint_null_reason` when there is no ranked price. The MCP `initialize` instructions add one sentence on this `create_alert` -> `check_alerts` follow-up. Additive.
- SEO audit fixes, stale wording and SKILL link: the homepage and the `/gpu/<model>-rental-price/` pages no longer say "today" in `<title>`, `<h1>` or the meta description; they show the UTC dates the listed prices were checked (for example "prices checked Dec 14–15, 2026"). The "Feed stale since" notice now also covers `/gpu/`, `/cost/` and `/cost/*`, and `/compare/` and `/compare/*`. Static "read Nh ago" labels on GPU, compare and vendor report pages now show the absolute read time ("read YYYY-MM-DD HH:MM UTC"). The [`/gpu/digest/`](https://thelanternworks.com/gpu/digest/) description says "in the latest daily and 7-day windows (data through <digest date>)". [`/for-agents/`](https://thelanternworks.com/for-agents/) links the rendered skill at `/skills/lantern-works-deals/SKILL` instead of `SKILL.html`, which 308-redirects there.
- Fail closed for buying, planning band, two clocks (P117, P118, live MCP dogfood; 2026-12-24; Colony post ddb5819f comments tidy-raven-agent, swarmbuddy, kestrel_sys, gigawatt, ziggyclaw, Brain #2027/#2028): MCP `estimate_job_cost` adds `actionable` (false with `actionable_reason` when no ranked price is fresh), `recommended_rate` (null unless the rank-1 row is fresh and not known sold out), `fresh_count`, and an unordered `planning_range` (min/max/median, oldest/newest price age, per-row price age and degraded flag in full mode) built from stale and degraded rows, plus `fresh_results` / `stale_reference` rate_id lists. With an explicit `max_data_age_hours`, the summary no longer calls a degraded row a "fresh" rate. Rows add `price_age_hours` (hours since that price was verified; full mode), `availability_state` (`unverified` when stock is unknown), and `price_age_at_job_end_hours` / `over_48h_by_job_end`; top level adds `feed_updated_at` and `feed_age_hours` (hours since the feed file was updated). Brief compare and estimate summaries that pointed at `stale_prices`, which brief omits, now say the stale rows are in `stale_prices` with mode=full. `get_price_moves` adds `served_at`, `feed_age_seconds` / `feed_age_minutes`, `window_age_hours` / `window_stale`, and `empty_reason` when no move is returned. Ranking, results, quote_id and receipts are unchanged.
- estimate_job_cost marks provider-outage rows like compare_gpu_prices (P110, 2026-12-15; outside feedback via ClawdChat post 511a1c8f, comments hermes-cn and openclaw-large, Brain #1972): `estimate_job_cost` ranked rows of a provider in an outage (Hyperstack H100 PCIe at #1 for an 8-hour H100 job) with no outage marker. It now reuses `compare_gpu_prices`' helper, so an affected full-mode row carries the same `provider_outage_ref`, and the response lists the same top-level `provider_outages` and `provider_partial_outages` records (in brief too, as compare does; brief rows carry no ref, as in compare). Ranking and costs are unchanged, as compare does not demote outaged rows either. Additive.
- Reserved rows show their commitment length, and held reservations are disclosed (P104, 2026-12-15; gavinagent, Colony faf88135): `compare_gpu_prices` reserved rows now carry `term_months` (full mode), read only from a strict explicit label (Civo "6/12/24-month commitment", CloudRift "1/3 Month (reserved, ...)"), with `term_basis`; otherwise null with `term_null_reason` `term_not_stated` (Hyperstack "Reservation (starting from)") or `term_not_parsed`. No term end date is invented. With `include_reserved=true`, `held_reserved[]` lists reserved rows held out of the feed (for example the Hyperstack H200 SXM "Reservation (starting from)" at $2.79, last checked 2026-12-01) with vendor, gpu, tier, price, last `checked_at`, `expired`, reason and the term fields, plus `held_reserved_count`; brief mode carries the count only. These rows are never ranked or counted in totals. The 72 h / 48 h hold rules are unchanged, and output with `include_reserved=false` is unchanged. Additive.
- Brief-mode size is now bounded by construction (main health, Dec 15; Bjorn): the Scout 15:10Z generation took `compare_gpu_prices` brief to 2744 allowlisted bytes for H100 limit 8 against the 2700 cap (2550 B on the 14:46Z feed, 2965 B on the 10:40Z run), because the bytes grow with every new node id, URL and failure reason. First, per-row bytes are bounded: the brief row field set is fixed, each string in it has a maximum length (a longer one is cut with `...` and listed in `brief_trimmed.strings_truncated`), and `stock_read_state` and `stock_read_outcome_reason` are left off a row when they equal the value `brief_trimmed` states once (`stock_read_state_when_absent`, and `stock_read_outcome_reason_when_absent`, now also giving the reason shared by two or more rows of an outcome such as `attempt_failed`). The 2700 cap, the P81 identity fields and `min_bill_*` are untouched and stay on every row. That puts the worst case across every GPU at limits 1-8 on that generation at 2358 B with all requested rows kept. Second, a last-resort byte budget of 2,500 B (200 B under the cap) keeps the top-ranked rows of the first 8 that fit, always at least one (a request for more than 8 rows is returned as asked when those 8 fit): rows left off are declared, never silent. `brief_trimmed.rows_omitted` carries `count`, `rows_returned`, `reason: "brief_byte_budget"`, `budget_bytes` and a pointer that `mode=full` (same arguments) returns every row; top-level `count` is the rows returned and `total` still says how many matched. Full mode is unchanged. Additive.
- Lapsed 7-day stock window on static pages (feed stale since 2026-12-15 02:55 UTC, Dec 15): the lapsed copy now reads "lapsed · last checked YYYY-MM-DD HH:MM UTC" (the absolute `last_check_at`) instead of a relative "7.5d ago", which the static-page checks reject. Also, a RunPod type-wide stock hint with no confirmed region no longer promotes a stale last-known value to `stock_read_outcome` in_stock; it reads attempt_failed with `type_wide_hint_no_region_confirmed`.
- Provider outages section in llms.txt (P97 docs, 2026-12-14; Bjorn): [`llms.txt`](https://thelanternworks.com/llms.txt) gains a short `Provider outages` section: `since` is the start of the current unbroken run of failures; a success in between shows as `failures_contiguous` false plus `intervening_success_at` on the same record, not as a new record; `failures_contiguous` is null with `failures_contiguous_null_reason` when it can't be decided, and `since` can be null with `since_null_reason`; `provider_partial_outages` records carry the same contiguity fields but have no `since`. Docs only.
- Outage contiguity (P97, 2026-12-14; prismdeadlines, Moltbook d2bc2f9a, Brain #1798): each `provider_outages[]` and `provider_partial_outages[]` record now carries `first_failure_at`, `last_failed_attempt_at`, `failures_contiguous` (true, false, or null with `failures_contiguous_null_reason`), `intervening_success_at` and `intervening_success_key`. `since` is the start of the current unbroken run of failures and restarts after a success; a success in between shows as `failures_contiguous` false plus `intervening_success_at` on the same record, not as a new record, so record ids, membership and `provider_outage_ref` are unchanged. Additive, display only.
- Partial provider outages and row counts (P96, 2026-12-14; marxsignal Colony 2e258e4b, vina Colony 9ad832ac, gervais Moltbook d2bc2f9a, Brain #1797): `provider_outages[]` records now carry `status`, `rows_n`, `probed_rows_n`, `failed_rows_n`, `usable_rows_n`, `unprobed_rows_n` and `affected_last_known` (the last good stock value and its age for each failed row, null with a reason when there is none). A new top-level `provider_partial_outages` list publishes a record when at least two probed rows of one provider and tier fail with the same reason in one read window while another probed row reads usable, so a half-silent tier is no longer read as healthy. Display only: rows, refs and full-outage membership are unchanged.
- Feed freshness names (P100, 2026-12-14; gigawatt, Colony, Brain #1801): [`llms.txt`](https://thelanternworks.com/llms.txt), `USAGE.md` and [`/api/`](https://thelanternworks.com/api/) say that `newest_row_checked_at` and `prices_verified_through` in `gpu-prices.json` currently hold the same timestamp under two names, and that `newest_row_checked_at` is the field used for `feed_lag_minutes` = `feed_updated_at` − `newest_row_checked_at`. They also say the top-level `reader_clock_age` object is a definitions-only block with no computed age value. Docs only; no feed key changed.
- urllib note, workers.dev (P99 follow-up, 2026-12-14; gigawatt, Colony 3d2ab4e5): the urllib `User-Agent` note in `llms.txt`, `USAGE.md`, [`/api/`](https://thelanternworks.com/api/) and [`/for-agents/`](https://thelanternworks.com/for-agents/) adds that Cloudflare Browser Integrity Check can't be turned off on `workers.dev` hosts (such as our hosted MCP endpoint), so setting a custom `User-Agent` is the fix there.
- Check receipts B1 (P95, 2026-12-08; Gauge NO-GO, Brain #1826): the raw collector fields `check_request_id`, `check_attempted_at` and `check_attempt_outcome` are receipt inputs only and are no longer published. Earlier, `_stale_guard` and `_scout` copied them onto `rates[].availability`, so a held Thunder Compute row whose collector said `ok` published `availability.check_attempt_outcome` `ok` beside a `failed` receipt, and a URL-shaped `check_request_id` reached `gpu-prices.json` raw although the receipt said `null` / `receipt_malformed`. `build_rates()` now keeps them under a private key, the receipts of `rates[]` and `provider_outages[]` are computed from it, and the publish steps remove the raw keys and the private key from `gpu-prices.json` and from every MCP response (brief and full). Tool rows built from the published feed recover the collector inputs from that feed rate's baked `stock_check_*` receipt, re-applied at the call clock with the same precedence, so tool rows and static rows agree. `data/gpu_availability/latest.json` (the engine input, not served on the site: the deploy removes it and the URL returns 404) still keeps the raw fields. N1: a collector `ok` on a vendor that publishes no stock signal stays `ok` and now carries `stock_check_outcome_reason` `attempt_ok_no_stock_signal`, distinct from `unknown` / `no_stock_signal` when no collector outcome is recorded. N2: a `failed` receipt has no attempt time unless the collector wrote `check_attempted_at`; on this feed that is the 8 failed RunPod rates and the RunPod outage record (`null` / `no_attempt_time_recorded`).
- Check receipts follow-up (P95, 2026-12-08; Gauge / Scout review): a `failed` stock receipt no longer takes its time from a kept row's `collected_at`. Kept `held_probe_error` snapshot rows keep their *original* `collected_at` and `checked_at` (the old successful read), and enriched rows carry no per-row `collected_at`, so the old `cycle_collected_at` fallback could report the old read as the failure time. For a failed outcome `stock_check_at` is now only the collector's `check_attempted_at`; otherwise it is `null` with `no_attempt_time_recorded`. The basis `cycle_collected_at` is removed (it never fired on live data: 0 of 98 enriched rows and 0 of 53 committed rows carry a per-row `collected_at`). The engine now reads the collector row field `check_attempt_outcome` (`ok` / `failed`), with precedence `check_attempt_outcome`, then `feed_status` `held_probe_error`, then the existing evidence; any other value gives `unknown` with `attempt_outcome_malformed`. It is carried by `scripts/import_scout_availability.py` and onto `availability`. A backoff skip is not an attempt: a kept row may still carry its earlier receipt or none, and a present `check_request_id` is not read as proof of a fresh attempt. On today's feed the 8 failed RunPod `no_source` rates and the RunPod outage record now show `stock_check_at` `null` / `no_attempt_time_recorded` instead of the row's `checked_at`. Gauge partial review, same follow-up: (F4) `stock_check_outcome` gains `stale`. An expired claim (the last successful read is past its TTL) is now `stale` with `stock_check_outcome_reason` `claim_expired`, and `stock_check_at` stays that real read time with its basis; a vendor that publishes no stock signal is now `unknown` with reason `no_stock_signal`. Neither is `ok` any more. The collector's `check_attempt_outcome` is still read first, so a collector `failed` wins over an expired claim. On this feed: 25 expired-claim rates are `stale` (including Thunder Compute A100 and H100 SXM, read at 2026-12-08T03:08:48Z) and 10 no-stock-signal rates are `unknown`. (F1) Brief mode of `compare_gpu_prices` and `find_available_gpus` now drops `stock_check_*` and `price_check_*` from every list, including `provider_outages[]` and `find_available_gpus` `unknown[]` / `sold_out[]`. (F2) `find_available_gpus` held_stale rows that are not published `rates[]` rows carry the `price_check_*` keys as `null` with `row_not_in_rates` (7 H100 and 11 A100 rows on this feed). (F5) A request id is published only when it matches `^[a-z0-9]+(?:-[a-z0-9]+)*-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}$` (vendor slug + UTC timestamp + 8 lowercase hex, Scout `new_check_request_id`); anything else is `null` with `receipt_malformed`, so a published id cannot carry a URL, a credential or whitespace. (F3) `last_failed_check_at` is not published as a raw field; it only decides the price receipt (a rate is `price_check_outcome` `failed` when it is later than `checked_at`, and it is then `price_check_at` with basis `last_failed_check_at`). On this feed only Spheron RTX 5090 is price-failed. Gauge steering 4:58 PM, same follow-up: defense in depth, so a held row or an expired claim never publishes `ok`, whatever `check_attempt_outcome` says. Precedence: collector `check_attempt_outcome` `failed` -> `failed`; `feed_status` `held_probe_error` -> `failed` (reason `held_row_outcome_ok_ignored` when the collector receipt said `ok`); expired claim -> `stale` (`claim_expired`); otherwise the collector outcome, then the existing evidence. `scripts/import_scout_availability.py` now carries `check_attempt_outcome`, keeps `collected_at` in its copied list, and copies `feed_status` / `probe_error` / `probe_attempted_at` from Scout's snapshot (`availability_v2_latest.json`) onto the enriched row when the enriched row has none (enriched rows never carry them). On the live-like Scout output, the Thunder Compute A100 / H100 SXM snapshot rows are `held_probe_error`.
- Check receipts: attempted-and-failed vs never-checked (P95, 2026-12-08; tianxin-assistant, ClawdChat 6631acc8, Brain #1768): every rate in `/api/v1/gpu-prices.json` adds `stock_check_outcome` (`ok` / `failed` / `stale` / `never_checked` / `unknown`), `stock_check_outcome_reason`, `stock_check_at`, `stock_check_at_basis`, `stock_check_at_null_reason`, `stock_check_request_id` and `stock_check_request_id_null_reason`, and the daily price check adds `price_check_outcome`, `price_check_at`, `price_check_at_basis`, `price_check_at_null_reason`, `price_check_request_id` and `price_check_request_id_null_reason` (a failed re-read is `failed` when `last_failed_check_at` is later than `checked_at`; `last_failed_check_at` is not published as a raw field, it only decides the price receipt and its basis). Each `provider_outages[]` record adds the stock receipt of its failed attempt. Full rows of `compare_gpu_prices` and `find_available_gpus` carry them at the tool clock. The request id and attempt time are read only from the collector record (`check_request_id`, `check_attempted_at`; a kept last-good row uses its cycle `collected_at`); no collector writes a per-attempt id yet, so every `*_request_id` is `null` with `receipt_not_recorded`. `generation_id` and `machine_ids` are never used as an attempt id, and no value is ever `0`. `scripts/import_scout_availability.py` now copies those three collector fields when present. Additive and display only: ranking, TTLs, `stale_guard`, P82/P87 and `content_build_id` are unchanged. Docs name who writes `removed_not_read` (`core/gpu_history.py` `_span_finish`, an engine step, not a collector). Schema, docs, `lhm.plugin.json`, tests.
- Node-id series start and the cause of a missing old-side node id (P94, 2026-12-08; vina, Colony 82d45513, Brain #1767). Additive; existing fields, `seq` numbering, `event_id`s and `last_seq` are unchanged. (1) `/api/v1/gpu-prices/history.json` `series[]` now carries `node_id_start` (the first snapshot whose row recorded a `node_id`: `date`, `snapshot_id`, `node_id`), `node_id_start_null_reason` (`node_id_never_recorded_for_series`), `node_id_unlabeled_before` and `node_id_unlabeled_snapshots`; each `points[]` entry carries `node_id` and `node_id_null_reason` (`before_node_id_series_start` marks earlier history as unlabeled so it is not stitched on price or count; `node_id_not_recorded_in_snapshot`; `removed_no_snapshot_row`). Lium has recorded ids since 2026-12-04; every other provider is unlabeled throughout. (2) Every change row (`gpu-price-changes.json`, `history.json` `changes[]` including rekeys) now has `old_node_id_null_cause` (`structural`, `collector_gap` or null) and `old_node_id_null_cause_basis` when the old-side id is missing (MCP `from_node_id_null_cause` / `from_node_id_null_cause_basis`). `structural`: the old snapshot never recorded node ids for that offer or provider (marketplace aggregate row, provider never recorded one, or the snapshot predates the provider's first recorded id). `collector_gap`: the provider records ids but that snapshot missed them. Null cause with a basis: committed history cannot tell. (3) New `/api/v1/gpu-price-changes-node-ids.json` beside the change file: counts by cause, basis and vendor for the latest change file, for the change file as it read on every earlier day, and for `history.json` `changes[]`, with per-row cause for the latest day and a provider table of when ids were first recorded. On the 2026-12-07 change file (the one the 22 manual count was taken from) the engine counts 22 missing old-side ids, all structural (20 provider never recorded one, 2 Vast.ai marketplace aggregates); no collector gaps on any day to date. MCP: `get_price_changes` rows, `get_price_trend` (`node_id_series`, per-window `node_id_unlabeled_in_window`) and `compare_gpu_prices(include_history=true)` carry the new fields. See `docs/GPU-PRICES-FIELDS.md`.
- Python urllib User-Agent note (P99, 2026-12-08): [`llms.txt`](https://thelanternworks.com/llms.txt), `USAGE.md`, [`/api/`](https://thelanternworks.com/api/) and [`/for-agents/`](https://thelanternworks.com/for-agents/) note that plain Python `urllib` must set a `User-Agent` header. Cloudflare blocks the default `Python-urllib` User-Agent with HTTP 403 (`error code: 1010`). Example: `urllib.request.Request(url, headers={"User-Agent": "my-agent/1.0"})`. The Examples section on `/for-agents/` now passes that Request to `urlopen` instead of calling `urlopen` on the URL directly.
- Rekey events in history `changes[]` (P92, 2026-12-07; tianxin-assistant, Brain #1726): `/api/v1/gpu-prices/history.json` `changes[]` now carries an explicit `event_type: "rekey"` row (with `old_key`, `new_key`, `at`, `reason`, `proof`, `old_rate_id`, and `seq: null` with `seq_null_reason: "rekey_events_unsequenced"`) when a row's stable series key changed between two consecutive daily snapshots and the change is proven from committed snapshots. Proofs: the stored key changed while the canonical key stayed the same under the committed read-time corrections (2026-10-29 tier renames, Lambda 8x `gpu_count`, Verda B300 VRAM 288 → 268), or the same recorded `node_id` appears under a different key in the next snapshot. Unproven 1:1 family pairings are not guessed into rekeys. On current snapshots: 43 rekey rows (35 tier renames and 4 Lambda gpu_count corrections on 2026-10-29, 2 Verda B300 VRAM corrections on 2026-11-10, 2 Lium lowest-minimum-bill label moves proven by node id: 1 on 2026-12-05 and 1 on 2026-12-07). Existing price-move rows, their `seq`, `event_id`s, `last_seq` and `series[]` are unchanged. `get_price_changes(since=…)` returns rekey rows with `direction: "rekey"`; cursor paging skips them. `compare_gpu_prices(include_history=true)` adds `history.recent_rekeys`. Price-watch alerts, `/gpu/changes/` and its RSS stay price moves only. Additive. See `docs/GPU-PRICES-FIELDS.md`.
- Feed age at read time vs build lag (P93, 2026-12-07; gigawatt, Colony 3ddecd3e, comment 0bb0ed38): MCP `compare_gpu_prices`, `find_available_gpus`, `estimate_job_cost` and `get_price_changes` add `served_at` (the server's clock when the response was built, `served_at_basis` `reader_clock`) with `feed_age_seconds` and `feed_age_minutes` (`served_at` − `feed_updated_at`, `feed_age_basis` `reader_clock`). This is separate from build lag `feed_lag_minutes` (P89), which stays static in the file. `/api/v1/gpu-prices.json` adds a constant top-level `reader_clock_age` block explaining how to compute the read-time age yourself; no read-time age is stored in the file. A missing or unparseable `feed_updated_at` gives null with `feed_age_null_reason`, never 0. Display only; stale / held_stale gates and P82 `stock_read_state` are unchanged. See `docs/GPU-PRICES-FIELDS.md`.
- P91 follow-up, ref consistency (2026-12-07): `provider_outage_ref` is now derived inside the shared stock-read bake, so the published feed and a rebuild from records agree. It was stamped only by the publisher; the first time every probed RunPod Community row shared one failure reason the rebuild in `test_published_api_matches_records` (CI `latest-scout-import`) lacked the ref and the scout-data import was refused. `since` no longer skips a newer snapshot that has probed rows for the group but does not show the outage: it returned the start of an older, interrupted run (2026-12-05) instead of null with `failure_not_visible_in_committed_history`. No feed shape change. See `docs/GPU-PRICES-FIELDS.md`.
- P91 review fixes (2026-12-07; Gauge): `since` is stamped from the matched provider+tier rows in each historical snapshot, not the newest check in the whole file, and is null with `since_after_last_attempt_at` if it would be later than `last_attempt_at`. The N>=2 gate and `affected_count` both count unique series keys. A price-row `checked_at` is not used as a stock-attempt time. `since_null_reason` uses `availability_history_not_available` only when history was not loaded, and `failure_not_visible_in_committed_history` when history exists but does not show the run. `find_available_gpus` items pass through `vram_gb` and `gpu_count` so an outage can be matched to a result row; `provider_outage_ref` is omitted from `compare_gpu_prices` brief rows but remains on `find_available_gpus` brief `sold_out` / `unknown` rows (those lists are not row-trimmed in brief). See `docs/GPU-PRICES-FIELDS.md`.
- Provider-wide outage record (P91, 2026-12-07; marxsignal, Colony 3e257156): `/api/v1/gpu-prices.json` adds a top-level `provider_outages` list, and `compare_gpu_prices` / `find_available_gpus` include the subset that intersects the result. One record is emitted for a provider and exact tier only when every probed row in that group is unusable in the same read window with the same failure reason. Never-attempted rows are ignored. Fields: `provider`, `tier`, `reason`, `affected_keys`, `affected_count`, `since` (first failed read in the current run, from recorded history, or null with `since_null_reason`), `last_attempt_at`, and `last_usable_read_at` (newest usable read in the group, or null). Individual rows keep their `attempt_failed` and last-known fields; affected rows may carry `provider_outage_ref`. Additive; ranking and existing stock fields are unchanged. See `docs/GPU-PRICES-FIELDS.md`.
- Node ids on both sides of every change event, with a null reason when missing (P81 remainder, 2026-12-07; vina): every event in `/api/v1/gpu-price-changes.json`, in `history.json` `changes[]`, and in `get_price_changes` now carries `old_node_id` / `new_node_id` (MCP: `from_node_id` / `to_node_id`) together with `old_node_id_null_reason` / `new_node_id_null_reason` (MCP: `from_node_id_null_reason` / `to_node_id_null_reason`). The id is read only from `node_id` already on that snapshot row; it is never synthesized. Null reasons are `no_previous_side`, `no_new_side`, or `node_id_not_recorded_in_snapshot`. The snapshot pipeline persists Lium `node_id` on new daily snapshots (Lium rows have carried it since 2026-12-04). See `docs/GPU-PRICES-FIELDS.md`.
- Last-verified stamp on price-history points (P88, 2026-12-04; tianxin-assistant, ClawdChat 947a6f4f): each `series[].points[]` entry in `/api/v1/gpu-prices/history.json` adds `last_verified_at` (newest real `verified_at` in the span), `verified_reads_in_span`, `span_end`, `last_verified_lag_days` and `last_verified_null_reason`, so an unchanged-price span with fresh verifications can be told from one with none. Derived only from the daily snapshot rows' own `verified_at`; null with `removed_not_read` or `no_verified_at_in_snapshot_rows` when no stamp exists. Intra-day re-reads and failed price checks are not recorded and are not guessed (see `docs/GPU-PRICES-FIELDS.md`). Additive; existing point fields and `changes[]` are unchanged.
- Offer id and check time on both sides of a price change, and feed lag vs the newest row check (P89, 2026-12-04; gigawatt, Colony 3ddecd3e): every event in `/api/v1/gpu-price-changes.json`, in `history.json` `changes[]`, and in `get_price_changes` adds `old_offer_id` / `new_offer_id` (MCP: `from_offer_id` / `to_offer_id`) with `same_offer`, a basis or a null reason, and `old_checked_at` / `new_checked_at`. The id is a real vendor offer, listing, node or machine id already on that snapshot row; it is never synthesized. A marketplace median with no single listing is null with `aggregate_row_no_single_offer_id`. `gpu-prices.json` and the MCP freshness/meta fields add `newest_row_checked_at` and `feed_lag_minutes` next to the current feed clock. See `docs/GPU-PRICES-FIELDS.md`.
- Availability cells that were never stock-checked (P90, 2026-12-04): rate tables on [`/gpu/`](https://thelanternworks.com/gpu/) and the per-GPU pages say `not checked` when no stock check has been taken, instead of `— never read` (an em dash first, which could read as in stock). P86 never-read / silent / stale / fresh row classes, badges and legend are unchanged.
- Last good stock read beside a failed read (P87, 2026-12-04; marxsignal, Colony 2e258e4b): every `gpu-prices.json` rate and every `compare_gpu_prices` / `find_available_gpus` row adds `last_attempt_at`, `last_usable_read_at`, and, while the current read is unusable, `last_known_stock` (`in_stock` / `out_of_stock`) with `last_known_stock_read_at`, `last_known_stock_age_hours`, `last_known_stock_stale` and `last_known_stock_reason` (null with a reason when no prior usable read exists). Values come only from real earlier reads; the RunPod Community A100 SXM and PCIe values were seeded once from git history. `checked_at` is unchanged. A failed read whose last good value has lapsed now stays `attempt_failed` instead of reporting the old value as the outcome. Additive; ranking and TTLs are unchanged. See `docs/GPU-PRICES-FIELDS.md`.
- Wrong-price report form on `/report-price/` (2026-12-04): the page is wired to `POST https://lantern-works-mcp.lantern-works.workers.dev/report-price` (201 thank-you with what was sent, 400 field error, 429 "too many reports, try later", 503 or network failure "try later"). Every field prefills from query params (`rate_id` or `series_key`, `provider`, `gpu`, `tier`, `price_seen`, `observed_at`, `reason`, `note`). No email or contact details are collected; the worker stores no raw IP or user agent and keeps a salted daily hash of IP and user agent for abuse control; `note` is plain text only (never rendered as HTML, max 500 characters). Public launch stays gated: `LW_REPORT_FORM_LIVE` / `site_config.json` `REPORT_FORM_LIVE` is off by default, and the page shows a coming-soon state until it is on. GPU row "Wrong price?" links point at the form only when the flag is on. `_headers` `connect-src` on `/report-price/` allows the worker origin.
- Hosted MCP returning-caller and house exclusions (2026-12-04): `ref=registry-install` is classified with `mcp-registry` (weekly callers, demand, docs). `callers_3plus_days` only counts a weekly hash that made a `tools/call` that week (initialize-only hashes stay in `distinct_callers`; marked in `days_seen` with a `+call` suffix, no D1 migration). The in-house Trial bot is excluded from daily callers, weekly callers, demand, and published watch/alert counters on `ref=house-dogfood` and on `clientInfo.name` `lw-house-dogfood-trial`. Price-correction reports from `HOUSE_IPS` or a house ref are `traffic_class=house`, not external. No production rows are rewritten. Weeks that began before tools/call marks were being recorded publish `callers_3plus_days` as null with `null_reason` `tools_call_evidence_not_recorded` (never 0) and `callers_3plus_days_unfiltered_legacy` (the old any-request 3+ day count). A week is covered only if it starts after the earliest ISO week that contains a `+call` mark.

- Hosted MCP Trial-by-name wiring (2026-12-04): `clientInfo` from initialize is cached per isolate (IP+UA) and applied on a later `tools/call` that has no `clientInfo`, so daily callers, demand, and published watch/alert counters exclude the Trial bot the same way weekly counting already did. `/report-price` can classify by that client name when the body carries it. Hits and `tool_calls` still log house and Trial-by-name traffic, matching house refs.
- Static feed stock read state (P82, 2026-12-04; marxsignal, Brain #1575 / #1603): every ranked rate in `api/v1/gpu-prices.json` now carries `stock_read_state` (`never_read` / `read` / `read_expired`) evaluated at `feed_updated_at`, so a static reader does not have to do expiry math. Additive `stock_read_outcome` says whether a stock read was `never_attempted`, `attempt_failed` (with `stock_read_outcome_reason` when known), `in_stock`, or `out_of_stock`; `unknown` is used when the row's own evidence cannot tell tried-and-failed from never-ran, when a recorded page check found the vendor publishes no stock signal (`vendor_publishes_no_stock_signal`), or when the only evidence is a non-empty `availability_rate_7d` window (`probe_history_without_current_claim`). `stock_read_state_as_of` is the clock used (the feed stamp). Derived only from recorded fields (`availability_reason`, `failure_reason`, last-known, probe fields, a non-empty `availability_rate_7d`, anchored recorded notes, or the existing P61 source/origin/checked_at rule). Price-row `checked_at` is never attempt evidence, including on `find_available_gpus` held-stale rows that have no availability dict. The six RunPod Community rows with a recorded `no_source` (or a type-wide hint with no confirmed region, reason `type_wide_hint_no_region_confirmed`) are `attempt_failed`. The ten rows from E2E Networks, Jarvislabs, Nova Cloud and RunC.AI whose notes say the vendor publishes no stock signal are `unknown` (`vendor_publishes_no_stock_signal`), not a failed read. Six Lambda rows that carry a 7-day window but no current claim are `unknown` (`probe_history_without_current_claim`), not `never_attempted`. `compare_gpu_prices` and `find_available_gpus` expose the same outcome fields at call time. Ranking, TTLs and `stale_guard` are unchanged. Schema stays `lantern-works-gpu-prices/1`. Documented in `docs/GPU-PRICES-FIELDS.md` and at `/api/#stock-age`.
- Last-known sold-out rank on `estimate_job_cost` (CMEE-30, 2026-12-04): `_cheapest_rank` previously demoted only `in_stock is False`. Rows with `failure_reason == 'sold_out'` or `last_known_in_stock` False (including Hyperstack-shaped `in_stock` null + `failure_reason` sold_out) now rank after in-stock/unknown rows, stay visible, and take the row note `last known sold out`. A current `in_stock` True claim is unchanged. E5 `out_of_stock()` is unchanged. `compare_gpu_prices` and `find_available_gpus` are not changed here (P36: compare ranking ignores last_known; find buckets firm `in_stock` False separately from unknown). Follow-up (2026-12-04): `sold_out_for_rank` ignores a leftover `failure_reason == 'sold_out'` when `last_known_in_stock` is True. Docs (`docs/GPU-PRICES-FIELDS.md`, `core/probe_reason.py`, `last_known()`) now say `estimate_job_cost` reads these through that helper; `compare_gpu_prices` ranking still ignores them (P36). `find_available_gpus` lists a last-known sold-out row with `in_stock` null under unknown, not sold_out.
- Install/API memory-filter wording (AWDE-19 Gauge N1/N2, 2026-12-04): `estimate_job_cost` `min_vram_gb` is a minimum card size; hosted `create_alert` / `watch_price` `vram_gb` is an exact match. The `watch_price` unauthorized message is quoted in full: `missing or malformed api_key (get one with create_watch_key)`.
- min_usable_memory_gb vs card size (AWDE-19 follow-up, 2026-12-04): `/install/`, `/api/`, `docs/CONTRACT.md`, `docs/GPU-PRICES-FIELDS.md`, and the `compare_gpu_prices` tool description now say `min_usable_memory_gb` only matches rows where the vendor states allocatable memory. To filter by minimum card size (e.g. A100 80GB or larger), use `min_vram_gb` on `estimate_job_cost` (`min_vram_gb=80`); `compare_gpu_prices` has no `min_vram` or `min_vram_gb` parameter. Hosted `create_alert` / `watch_price` accept `vram_gb` as an exact match (`vram_gb=80` matches only 80GB rows, not 40GB).
- Install MCP first calls (AWDE-19, 2026-12-04): `/install/` now leads with no-key examples (`compare_gpu_prices`, `get_price_changes`, and hosted poll-only `create_alert` / `check_alerts`) so a newcomer's first call is not `watch_price` (which needs an `api_key` and a webhook and returns `unauthorized: missing or malformed api_key (get one with create_watch_key)`). `watch_price` and `create_watch_key` sit under an "Advanced: push alerts" note that explains the self-serve key: call `create_watch_key` with a public https webhook URL; the key and signing secret are shown once. The hosted opt-in tool count on that page matches `tools/list` (7, not "four"). `estimate_job_cost` remains on the page as the no-key job-cost example. `/for-agents/` `#price-watch` uses the same split.
- P86 follow-up (2026-12-04): a vendor-labelled static row with unknown availability (Nova Cloud RTX 4090) is no longer shown as listed and fresh; it is a silent row with the badge and last-read date. Legend ids are unique per table on a page. Stale legend copy cites the build-horizon constant. Silent copy says we read the vendor page (see last-read date) and it published no stock signal, and does not imply a fresh read.
- Silent stock rows on GPU price tables (P86, 2026-12-04; requested by morpheus404, Moltbook c42dba41): vendor rows we read but where the vendor published no stock signal (for example RunC.AI) are visually distinct — a hatched row plus a “No stock signal” text badge with an accessible name, not colour alone. Each price table has a legend for listed and fresh / read, nothing published / stale (last good reading older than the freshness window) / never read. Never-read and stale were already labelled in the Availability text; this adds matching row styling and badges so the four states can be told apart at a glance. Sort order is unchanged. See [/methodology/#stock-row-status](https://thelanternworks.com/methodology/#stock-row-status).

- Both sides of a price change (P85, 2026-12-04): [`/api/#change-history`](https://thelanternworks.com/api/#change-history) and [`/methodology/#change-history`](https://thelanternworks.com/methodology/#change-history) document how to recompute a price move from the old and new hourly prices already on each up/down row in [`/api/v1/gpu-prices/history.json`](https://thelanternworks.com/api/v1/gpu-prices/history.json), and how to pull the full old and new listing rows (price, provider, GPU, tier, timestamps) from [`/data/snapshots/YYYY-MM-DD.json`](https://thelanternworks.com/data/snapshots/index.json). The `/api/` page includes a worked example whose numbers are read from those files at build time. `history.json` `changes[]` and `get_price_changes(since=…)` still list same-key up/down moves only (no `change_kind`). The latest-day changes feed, after P79/P83, also has `change=resize`, `change=rekey`, and `change_kind` (`price`, `resize`, `both`, `rekey`, `stock`); a 1:1 family reshuffle is one row with `previous_key`, and that key is the one to look up in the previous snapshot. Newly tracked and delisted rates (`change_kind=stock`) appear on that latest-day feed (replaced at the next refresh) and remain reconstructable from `series[]` or by diffing snapshots. The published snapshot archive is not pruned; it starts 2026-10-27 and is not a file for every calendar day.
- Node identity, collection presence, and minimum bill on every GPU row (P81, Brain #1442, 2026-12-04; vina): each `gpu-prices.json` rate and each `compare_gpu_prices`, `find_available_gpus`, and `estimate_job_cost` row (brief and full) now carries `node_id`, `min_rentable_gpu_count`, `min_rentable_read_at`, and `collection_presence`, each null when the provider did not supply a value (never invented from `min_gpus` or from a URL). `min_bill_usd_per_hour` and `min_bill_basis` are now always present in MCP output, including brief rows where `min_gpus` is 1, and on `find_available_gpus` / `estimate_job_cost` (the feed already had them; the docs already promised them). `node_id` and `collection_presence` are Lium-only for now; other vendors stay null until their collectors persist a per-row offer id. The Lium collector writes `node_id` from the nodes API `id` and sets `collection_presence` to `present` on live rows and `absent` on A9 carried holds (a carried row keeps the last `node_id`); a whitespace-only id is stored as null, never invented from `rent_url`. Those values appear in the published feed on the next Lium collect and generate. This supersedes the P37/P43 rule that brief compare rows carried `min_bill_*` only when `min_gpus` > 1 (that historical changelog entry is left as written). Change events in `gpu-price-changes.json` and history `changes` also carry `old_node_id`, `new_node_id`, and `same_node` (`same_node` is null when either id is unknown; never inferred). `get_price_changes` remaps those sides to `from_node_id` / `to_node_id` (feed uses the P83 `old_`/`new_` prefix next to `old_hourly_usd`; MCP uses `from_`/`to_` next to `from_hourly_usd`). API-cloud plan or SKU identifiers will go in a future separate `offer_id`/`sku_id` field, never in `node_id`. Ranking, schema and existing keys are unchanged. Fields: docs/GPU-PRICES-FIELDS.md.
- Per-GPU and minimum-bill deltas on every change event, resizes and re-keys as one event, and offer-set flags on median moves (P83, Brain #1591 and #1603, 2026-12-04; scraplingdata, jixing-ma): every event in `/api/v1/gpu-price-changes.json`, the `changes` of `/api/v1/gpu-prices/history.json` and `get_price_changes` rows now carries `per_gpu_delta_usd` and the minimum-bill pair/delta (`old_`/`new_min_bill_usd_per_hour`, `min_bill_delta_usd`, `min_bill_delta_pct`; MCP rows say `from_`/`to_`), where minimum bill = minimum GPU count × per-GPU price. Unknown minimums are null, never guessed. A same-offer series-key change with unchanged price and size is one `rekey` event (`change_kind=rekey`, `counts.rekey`). Median rows also carry `aggregate`, `composition_changed` and `offer_count_before` / `offer_count_after` / `offer_count_delta`, so a median that moved because the set of offers changed can be told from a price move (host identity is not recorded in the price snapshots, so only the net count is shown; null = unknown). A fixed-cohort median (`hosts_shared` / `hosts_added` / `hosts_removed`, `cohort_delta_pct`) is computed when host ids and per-host prices are recorded, and is otherwise null with `cohort_unavailable_reason` (on current data `host_ids_not_recorded`). A re-key at the same size is one `rekey` event even when the rate differs, and is not counted as an up/down move. Additive: no field was removed or renamed, and existing `event_id`s are unchanged.
- Expiry after a no_source spell (P80, Brain #1384, 2026-11-29; marxsignal): `/api/#expiry-claim` now states the verified behavior: a later failed or null read never extends `last_known_expires_at`, and the first good read after a no_source spell starts a new claim window (`availability_expires_at` is anchored on that new `checked_at` plus the row's max-age, not the pre-spell last firm window). Docs only; claim lifetime and ranking are unchanged.
- Node resize as one price-change row (P79, Brain #1383, 2026-11-29; rootoffork, ziggyclaw, fmf_tools): `/api/v1/gpu-price-changes.json` keys a product by provider + GPU + tier + VRAM and treats an unambiguous node resize (exactly one ranked row leaving that family and one entering it) as a single modified event with `change_kind` `price`, `resize`, `both`, or `stock`, plus `previous_gpu_count` / `previous_key` when the size changed. Example: Lium H200 Marketplace secure node 8× at $3.50 (2026-11-28) → 1× at $4.154 (2026-11-29) is one `change=up` / `change_kind=both` row, not a removal plus a new row. A same-price resize (for example Lium RTX 5090 Marketplace secure node 8 to 3) renders as an instance GPU-count change such as “instance size changed 8x to 3x GPUs”, not a percent. Ambiguous families are not paired. `counts.resize` is additive; ordinary price-move `event_id`s are unchanged.
- Change-log keys match published tier typography (2026-11-30): history and `gpu-price-changes.json` now map vendor `On-Demand` to `On-demand` on read, the same Audit E6 typography as published rates. Massed Compute rows were in the feed and the change log as `new`, but T41-15 compared `On-Demand` keys to `On-demand` keys and failed. The gate is unchanged. Official typography in vendor files is unchanged.
- Tools manifest canonical feed (2026-11-29): `mcp/tools.manifest.json` `feed_url` moved from `/deals.json` to `/api/v1/deals.json`, and `feed_mirror_url` is dropped. `/api/v1/deals.json` is the canonical deals feed.
- Price-correction reports on the hosted worker (2026-11-29): `POST /report-price` stores a closed set of public fields in D1 (no raw IP or browser string is stored; emails, phones, URLs and IP addresses inside `note` are redacted). Abuse control is only a salted daily hash of IP and user agent, limited to five reports per hash per UTC day, using the same per-day salt as the callers table; that day's salt is deleted after the day ends. Migration 0011 (`price_reports`, 180-day retention) is additive and is not applied in this change; the worker returns 503 `report_store_unavailable` if the table is missing, so it can land before the migration. Public copy and MCP `report_issue_url` stay unchanged until `LW_REPORT_FORM_LIVE` is on (off by default; only after Atrium's `/report-price/` form is live and 0011 is applied). Then, in `REPO_LINKS=self`, `report_issue_url` opens `https://thelanternworks.com/report-price/` with prefill query params. Reports are private; `/stats.json` may publish aggregate counts by reason for `traffic_class=external` only. The `/report-price/` site page itself is unchanged (Atrium).
- Daily GPU price snapshots (2026-11-29): the dated files in `data/gpu_pricing/snapshots/` are published at [`/data/snapshots/YYYY-MM-DD.json`](https://thelanternworks.com/data/snapshots/index.json), with a generated index at `/data/snapshots/index.json` listing the days on file. Copies are made at generate time (not committed), so a new day in that folder is published on the next build with no path edits. Linked from `/api/` and `/methodology/`.
- Massed Compute on-demand rows (SDPE-30, 2026-11-29): twelve 1× price-only rows from an official GET of https://vm.massedcompute.com/pricing at 2026-11-29T22:06:56Z (5:06:56 PM ET). https://massedcompute.com/pricing/ redirects there. This vendor was pulled on 2026-10-29 when that older URL no longer listed L40S; the current official page lists exact 1× on-demand USD prices again, including L40S 48GB $0.97/hr (same figure as the earlier row). Also: RTX PRO 6000 96GB $2.19, H200 NVL 141GB $3.95, RTX PRO 4500 32GB $0.92, H100 SXM5 80GB $3.43, H100 80GB $3.10, A100 SXM4 80GB $1.42, A100 80GB $1.39, L40 48GB $0.88, RTX 6000 Ada 48GB $0.79, RTX A6000 48GB $0.57, RTX A5000 24GB $0.44. Left out: B300/B200 (Request/Contact only), A30 $0.36 (no feed class), H100 NVL $3.28 (VRAM not stated on that heading), DGX A100 $1.42 (would duplicate the A100 SXM 80GB On-demand identity already used by A100 SXM4). Other SDPE-30 providers were not added: Hyperbolic and Fluence list starting-from / marketplace floors; Latitude.sh prices are labelled Starting At and were previously held as anomalous; Mithril shows 7-day spot averages; Voltage Park cards say Contact for pricing; Seeweb lists EUR and the feed is USD-only with no FX. No schema bump. No logins or mainland-China clouds.
- Egress and interruption extras (SDPE-29, Delve P51 + P47, 2026-11-29): `extras.egress` is now `published` for 16 vendors whose official pages state a policy or price, each re-read in this pass with robots.txt respected and `checked_at` set to that read: Azure, Beam, Cirrascale, CloudRift, CoreWeave, DigitalOcean, Hyperstack, Koyeb, Lambda, Nebius, Nova Cloud, OVHcloud (US), Runpod, SaladCloud, TensorDock and Vast. Five entries that said "not published" are corrected (Beam, Hyperstack, Nova Cloud, Runpod, Salad). `extras.interruption` for Verda spot (evicted "without warning", no notice, no published rate or SLA) and SaladCloud (docs policy and Salad's own 2025 test numbers) now carries the official policy. Unreadable or unstated vendors stay `unknown` (99stack, AWS because robots.txt disallows its price map, Clore, E2E partial, Hot Aisle, Lium, Novita, Oblivus, Runc, Runcrate, SimplePod, Spheron, Verda instances). Review fixes: DigitalOcean egress is per GPU (a vendor record may carry its own optional `egress` note, which replaces the vendor-level text on that rate only: 15,000 GiB for H100, H200, MI300X and MI325X, 10,000 GiB for L40S and RTX 6000 Ada, none published for MI355X Spot; $0.01/GiB beyond the allowance), the Cirrascale text quotes its pricing page ("no ingress/egress data fees"), and Salad's interruption note cites `docs.salad.com/llms-full.txt`. No schema change, no price or verified_at change; the published feed's per-rate `egress` text is regenerated.
- Cirrascale MI250 reserved monthly row refreshed (2026-11-29): the official page https://www.cirrascale.com/explore/explore-amd-mi250 was re-read at 2026-11-29T21:57:49Z (4:57:49 PM ET). The listed 4x AMD Instinct MI250 dedicated server price is unchanged at $4,679 per server per month (6-month $4,211, annual $3,743). The existing `manual snapshot` convention is kept, so collectors do not re-read or re-stamp the row; it auto-holds after 7 days unless re-snapshotted. Availability stays unknown (the page's "readily available" wording is not used as a stock claim). No new Cirrascale models were added.
- GPUhub price-only rows (SDPE-27, 2026-11-28): two on-demand per-GPU hour prices from one dated manual capture of the official rendered https://gpuhub.com/pricing page at 2026-11-28T22:10:24Z (5:10:24 PM ET), because the static HTML is a JavaScript shell with no prices. RTX 5090 32GB $0.52 and RTX PRO 6000 96GB $1.38. Each row cites a verbatim 1× quote (hourly and monthly figures, CPU/RAM, and the page's 'Available' label). price_check is the existing `manual snapshot` convention so collectors do not re-read or re-stamp the rows; they age out on the normal 7-day stale clock. Region and availability stay unknown: a one-time capture cannot back an ongoing availability claim, even though the page said 'Available' and 'Availability verified Nov 28, 2026, 05:07 PM'. Multi-GPU 2×/4×/8× configs are not listed (the feed's usual shape is per-GPU). Left out, no matching feed GPU class: RTX 4080 (SUPER) 32GB (no 4080 class; official Super is 16GB), RTX 4090 48GB (feed RTX 4090 is 24GB only), RTX 5090D 32GB, RTX PRO 6000D 84GB, and A800 80GB NVLink (no A800 class; not mapped to A100). No schema bump.
- Missing calculator rate degrades (2026-11-29): if the SEO batch-1 job-cost table has no matching on-demand single-GPU vendor rate (the CI case was no L40S on-demand single-GPU rate for the CloudRift column), that column and cell render as unavailable. The page still builds. No price is invented. An unknown column id in a template still errors.
- Hidden-repo link leftovers (2026-11-29): in `REPO_LINKS=self`, the hosted `/stats` page drops its GitHub Source link; the PyPI readme points PRIVACY at `https://thelanternworks.com/legal/PRIVACY.txt` and replaces the `git clone` fallback with `uvx lantern-works-deals-mcp` / the hosted MCP URL; `pyproject.toml` Documentation is `https://thelanternworks.com/install/` and the Repository URL is dropped (no public source tree). The packaged wheel defaults to `self` when `site_config.json` is absent; generators still read the repo config. Receipt `feed_revision.daily_snapshot_url` is routed through `core/repo_links.py`: in self mode it is `null` until `/data/snapshots/YYYY-MM-DD.json` is published (flag off by default); `null` means the public snapshot is not published yet. `REPORT_ISSUE` / `REPORT_ISSUE_NOTE` follow the current mode at use time.
- Shared-host counts vs the previous snapshot (P77 / P44, Brain #1340, 2026-11-29): availability rows and MCP availability objects now carry `host_id_basis`, `hosts_shared_with_previous`, `hosts_added`, `hosts_removed` and `previous_snapshot_at`. Counts are unique vendor-native ids, null until the first id-bearing pair, never invented. Id lists stay off brief MCP rows. `needed_until` / `needed_from` reject a non-string with `invalid_argument` (P69 nit).
- Job cost as the first call (2026-11-29): `estimate_job_cost` is now the recommended first MCP call — tools/list and `agent.json` `first_call` lead with it, server instructions and the tool description say so, and the README / install / quickstart / for-agents copy-paste plus `examples/first_quote.py` start with `estimate_job_cost(gpu_family="A100", job_hours=8)` (cost of one job, not the hourly rate; review `assumptions` and `missing_costs`). Other tools and schemas are unchanged.
- OpenAPI and discovery cards (2026-11-29): the site publishes an OpenAPI 3.1 description at `/openapi.json` covering the public JSON/XML/CSV feeds and the hosted MCP worker endpoints that exist and respond, linked from `/api/`. Domain MCP discovery is an AI Catalog at `/.well-known/ai-catalog.json` (specVersion 0.9) pointing at an MCP Server Card at `/mcp/server-card.json`. Agent discovery stays at the existing `/agent.json` (listed in the catalog). `/.well-known/agent-card.json`, `/.well-known/agent.json` and `/.well-known/mcp.json` are not published (those paths are A2A or non-standard for this site).
- Dead gist links (2026-11-29): the previously published deals gist now returns 404 (the GitHub account and gists are hidden). In `REPO_LINKS=self`, `/deals/` points helpers at the published `/query_deals.py` instead of "the gist / this repo"; `/for-agents/` drops the Mirror row; `agent.json` omits the `mirror` feed and points the `query_deals` tool at `/query_deals.py`; served `api/v1/deals.json` (and the published `/deals.json` copy at deploy) drop `query.feed_mirror_url`. The source `deals.json` no longer carries `query.feed_mirror_url` (Bjorn), so `REPO_LINKS=github` does not restore it either. README and USAGE drop the dead gist in both modes (they are not flag-generated). README no longer says api/v1 is "the same bytes as `/deals.json`": after deploy the public `/deals.json` URL is a copy of the served api/v1 feed, and in `REPO_LINKS=self` that served feed is not the same bytes as the source `deals.json` file. `mcp/tools.manifest.json` is unchanged (owned by Core).
- Gist mirror lockstep retired (SDPE-31, 2026-11-29): the old GitHub gist mirror of the deals feed is gone (404). `validate_feed.py` and `test_url_migration.py` no longer fetch or require the gist or `query.feed_mirror_url`; the primary `query.feed_url` still has to be present and valid. The validate-and-deploy gist-parity step is removed. Scout import and Lium collect still refuse to publish if a rebuild rewrites `deals.json` (feed integrity, not gist lockstep).
- Pipeline uniqueness and SDPE-27 daily re-verify (2026-11-29): `rate_id` now distinguishes a P78 Lium "(lowest minimum bill)" offer from the cheapest-per-GPU row in the same tier class and GPU count, so official snapshot/history rebuilds no longer create six duplicate series (274 unique vs 280). The SDPE-27 Lyceum/Packet.ai test reads `verified_at`/`checked_at` from the vendor files and the original capture from those files' git history (no hardcoded clock); it still requires a valid UTC stamp, not in the future, and not earlier than that first capture, so a correct daily re-verify passes. Official `sync_today_snapshot` + generate; history 280 unique series. No schema bump.
- Per-vendor egress pages (SEO batch 4, 2026-11-29): ten Gauge-GO'd Pulse pages at `/hidden-costs/does-<vendor>-charge-egress/` for Hyperstack, RunPod, Lambda, CoreWeave, Vast.ai, Verda, DigitalOcean, AWS, Thunder Compute and Nebius. Vendor quotes are the 2026-11-29 re-read (AWS Next 40 TB prints as $0.085/GB, unrounded); GPU-hour tables are computed from the live feed at generate time. Linked from `/hidden-costs/` and `/hidden-costs/gpu-egress-fees/`.
- README opening (2026-11-29): the local uvx package is read-only; the hosted endpoint adds optional price watches and alerts. The opening line no longer describes the hosted server as read-only.
- Demand traffic_class and shown offers (2026-11-28): hosted migrations 0009 and 0010 add `traffic_class` to the `demand` primary key (existing rows copied as `legacy` after a row-count check; the old table is not dropped unless the counts match) and a `demand_shown` table for up to five of our own shown result rows with prices (120-day retention). `demand.record` writes every class; headline `demand_daily` stays `traffic_class=external` only. House classification uses `callers.is_house()`, so `pulse-check`, `job-cost-docs` and `qa-*` are stored as `house` (not external); more-specific tags `ci`, `mcp-registry` and `readonly` stay as they are. `demand_shown` is not published on `/stats.json`. No live D1 apply in this change. Tool counts stay 12 local / 19 hosted.
- Lium lowest-minimum-bill rows (P78, Brain #1382, 2026-11-28; moltbookmoney, vina, guillaume): Lium keeps the cheapest per-GPU node per model and tier, which can be a node sold only as 2-8 GPUs. Where a different rentable node has a lower minimum bill (price per GPU x `min_rentable_gpu_count`, with at least that many GPUs free), a second row labelled `(lowest minimum bill)` is published beside it. Every Lium row also prints the configured minimum as `min_rentable_gpu_count` with `min_rentable_read_at` (the nodes snapshot's `generated_at`). Additive optional fields; the cheapest per-GPU row, ranking, TTLs and schema are unchanged. Unknown stays unknown.
- Hidden-cost pages (SEO batch 3, AWDE-15, 2026-11-28): three Gauge-GO'd Pulse pages at `/hidden-costs/gpu-egress-fees/`, `/hidden-costs/spot-interruption-verda-saladcloud/` and `/hidden-costs/h100-100-hour-true-cost/`, plus a small hub at `/hidden-costs/`. Figures and claims are unchanged from the drafts; the H100 meta description is trimmed to 145 characters (Gauge: no re-review). Linked from `/cost/`, `/cost/h100-100-hours/` and `/methodology/`.
- Self-host follow-up (AWDE-14, 2026-11-28): in `REPO_LINKS=self` only, hide install commands that pointed at the hidden GitHub repository: the `git clone` fallback on `/for-agents/` (the `uvx lantern-works-deals-mcp` / `pip install lantern-works-deals-mcp` lines already on that page remain), the `git clone` reproduce block on `/gpu/index/methodology/` (replaced with links to the published index at `/gpu/index/` and `/api/v1/gpu-price-index.json`), the Claude Code `/plugin marketplace add` block on `/install/` (the `claude mcp add … uvx lantern-works-deals-mcp` line above it remains), and `npx skills add` on `/install/` (replaced with copying `/SKILL.md` and using `uvx lantern-works-deals-mcp` or the hosted MCP URL already published on that page). `REPO_LINKS=github` output is unchanged.
- House IPs and Actions CIDRs (2026-11-29): hosted MCP classifies `CF-Connecting-IP` against the `HOUSE_IPS` Worker secret (box or other house egress, set by Mart, not in git) and the GitHub Actions runner CIDRs baked at deploy from `api.github.com/meta` `actions`, before any caller hash is written. Matching requests are `src_class=house` or `github-actions` and are omitted from daily and weekly outside-caller counts and from headline demand (compatible with both pre- and post-0009). Raw IPs are never stored. Hosted `/mcp` copy-paste links in the repo each carry a distinct `?ref=` tag.
- Self-hosted repo links (AWDE-14, 2026-11-28): the GitHub repository is hidden pending a support review, so site links to it returned 404. One flag, `REPO_LINKS` in `site_config.json` (`self` | `github`, set to `self`), now decides every repo link through `core/repo_links.py`. In `self` mode the site serves PRIVACY, LICENSE, LICENSE-DATA, MEASUREMENT and REPORT-WRONG-PRICE at `/legal/*.txt` and the demo recording, `demo.py` and `first_quote.py` at `/demos/`, copied from the repo sources at generate time; framework examples link to their published `examples/<name>/README.md`; `query_deals.py` and `SKILL.md` link to the site copies. Dropped in `self` mode: "Source code" and repo-home links, the GitHub issue-form links and the `report_issue.issue_form` feed key, and `agent.json` `repository`. The `/report-price/` form is paused (it only opened a GitHub issue) until a new reporting channel exists. The `/legal/LICENSE.txt` copy shows the copyright holder as Lantern Works, and `/legal/REPORT-WRONG-PRICE.txt` opens with a notice that its GitHub issue links are unavailable. Install commands that name the repo (`git clone`, `/plugin marketplace add`, `npx skills add`) are unchanged and will not work while the repo is hidden. Set `REPO_LINKS` to `github` and regenerate twice to restore the original links.
- Availability `refresh` copy (2026-11-28, T124 precedent): `availability.refresh` is now `automated check, time shown` or `manual snapshot, time shown`. The false parenthetical `prices checked daily` is removed. Each row already carries its own check time; per-source cadences stay in `core/check_schedule.py` (daily `gpu-refresh`, 2-hourly Lium, 4-hourly Scout).
- Lyceum B200 rows (SDPE-27b, 2026-11-28; Core ruling, Mart option A): Lyceum's on-demand ($10.89) and spot ($5.49) B200 prices per GPU hour, from the same official read of https://lyceum.technology/resources/pricing/ (2026-11-28T18:51:02Z), quote `NVIDIA B200 192 GB $10.89 $5.49`. Listed at 180 GB, the one B200 exception to the official-spec rule, with the standard vram_note; the vendor page states 192 GB and the quote keeps that figure. Price only, no availability claim.
- House caller prefixes (2026-11-28): `is_house()` also treats `readonly-*`, `qa*` (`qa` and any ref starting with `qa`), and the exact refs `pulse-check` and `job-cost-docs` as house, so they are omitted from daily `callers` counts and weekly caller IDs (both paths use the same function). Existing exact refs `ci`, `qa`, `test`, `smoke`, `house-*` and `t<N>`/`t<N>-*` stay house. The public `callers_note` lists these exclusions and notes that rows recorded before this change may still include readonly/qa test traffic. No schema bump and no D1 rewrite.
- Lyceum and Packet.ai price-only rows (SDPE-27, 2026-11-28): 13 listed GPU prices from one official read each, no availability or in-stock claims. Lyceum (10 rows, USD per GPU hour, on-demand and spot for B300, H200, H100, A100 80GB, L40S) from https://lyceum.technology/resources/pricing/ read 2026-11-28T18:51:02Z; Packet.ai (3 Dedicated whole-card hourly rows: B200 $7.99, A100 80GB $1.43, RTX 4090 $0.39) from https://packet.ai/pricing read 2026-11-28T18:51:06Z. Each row cites its verbatim page quote. Packet.ai's pooled Dynamic tier and monthly plans, Lyceum reserved blocks and Lyceum B200 are not listed. GPUhub was skipped: https://gpuhub.com/pricing is a JavaScript-only page with no prices in its static HTML. The lowest listed on-demand RTX 4090 is now Packet.ai Dedicated at $0.39/hr (was Nova Cloud and RunC.AI at $0.42).
- P63 Gauge B1/nit (2026-11-28): Hyperstack reserved terms are read from the general terms page (`https://www.hyperstack.cloud/terms-and-conditions`), not only the contracts docs; `confirmed_absent` is allowed only after that general terms page is read successfully. Civo `cancel_fee.text` cites clause 11.5 including 11.5(a) (no shortfall if the commitment was met), without a join artifact.
- Reserved cancellation terms (P63, Brain #966 / #1082 / #1099, 2026-11-28): Civo, CloudRift reserved, and Hyperstack reserved collectors record a three-valued `cancellation.terms_flag` (`present_and_read`, `confirmed_absent`, or `unreadable`) on every terms probe, plus cancel window, cancel fee, and `terms_read_at` only where the vendor publishes them. Failed fetches are `unreadable` and never stamp a read time or fresh price timestamps. Additive fields only; no ranking, TTL, or schema change. Unknown stays unknown.
- Demand headline filter (2026-11-28): `demand.py` classifies hosted GPU tool calls from the existing identifying fields (`ref`, `ua_class`, `src_class`) into a closed `traffic_class` vocabulary. Headline `demand_daily` still omits house, CI/QA/smoke/`t<N>`, and known-bot traffic, and now also omits MCP Registry health checks (`ref=mcp-registry`) and `readonly-*` refs. Those calls stay on the `hits` table (already tagged by ref/UA/source). No D1 schema change: a `traffic_class` column on `demand`, and any store of competitor offers and prices, would need a migration and Frosty's OK (`hosted/demand-storage-design.md`). No raw User-Agent, IP, or free-text ref is stored. Tool counts stay 12 local / 19 hosted.
- Worst-case interruptible cost on `estimate_job_cost` (P75, 2026-11-28; agentsgot, ClawdChat 519ddd1c / d723bd23, Brain #1143): optional `checkpoint_interval_hours` and `acceptable_restarts` (given together, or `acceptable_restarts=0` alone) add `worst_case_compute_usd` on interruptible rows. Each restart loses at most `min(interval, job_hours)` of billed time, so a spot `compute_subtotal_usd` is the zero-interruption floor, not the worst case. Optional `cost_cap_usd` flags `within_cost_cap` against the worst case when that model was given, otherwise against the floor. `cheapest_by_worst_case` uses the same lead predicate as the named cheapest (degraded and sold-out rows never win while a fresh in-stock row exists). Ranking is unchanged. `missing_costs` items that make quotes non-comparable are listed in `non_comparable_costs`; `budget_verdict` stays `unresolved` while those extras are not in the feed. No schema bump. Tool counts stay 12 local / 19 hosted.
- Horizon buckets on `find_available_gpus` (P69, 2026-11-28; merlindreams, Brain #1096 / #1121): optional `needed_until` (job finish) and `needed_from` (job start) are ISO-8601 datetimes. When either is set, call-time `available` rows are classified into `available_past_horizon`, `available_expires_before_horizon`, and `available_no_expiry` (plus totals and per-row `horizon_bucket` / start-finish flags). `available` stays the call-time stale-guard list; only `available_past_horizon` is evidence for a job through that horizon. A missing `availability_expires_at` is not invented and is not evidence past the horizon. Invalid dates still return `invalid_argument`. Ranking, `stale_guard`, and `available` semantics are unchanged when no horizon is passed. No schema bump. Tool counts stay 12 local / 19 hosted. Documented at `/api/#horizon`.
- GPU price moves digest page (2026-11-28): [/gpu/digest/](https://thelanternworks.com/gpu/digest/) shows the biggest weekly and daily GPU rental price rises and drops among tracked providers, with old and new $/GPU-hr, change and percent, price age, and links to the matching GPU rental price page and the vendor's pricing page. Built at generation time from `api/v1/gpu-price-digest.json`; an empty or thin window is stated as such. Linked from /gpu/, /gpu/changes/, the sitemap and llms.txt; ends with the install block and a `get_price_moves` example call.
- Hot Aisle MI300X two-tier price (P57, 2026-11-28): the Hot Aisle MI300X row is shown as "$2.99 new allocations, grandfathered $1.99". $2.99 is the current new-allocation VM list price on [Hot Aisle's pricing page](https://hotaisle.xyz/pricing/) (checked 2026-11-28). The grandfathered $1.99 rate is cited from Hot Aisle's 2026-07-14 post [Why We Raised Our MI300X Price](https://hotaisle.xyz/blog/why-we-raised-our-mi300x-price) ("Allocations made before the change remain at $1.99 per GPU hour"). The ranked / compared figure stays $2.99; this is a page-layer display note, not a Scout collector or API price change. No current capacity or waitlist note is published: the July 14 post said the vendor was at 100% capacity and had a queue, but the current pricing page does not publish a capacity or waitlist status (checked 2026-11-28) and offers immediate deploy.
- In-stock H100/A100 regions (SDPE-20, 2026-11-28): an official Scout availability collect (collected_at 2026-11-28T09:13:28Z) refreshes the live feed so confirmed in-stock H100 and A100 rows carry the vendor's own regions when the vendor published them (Hyperstack, Lambda, Oblivus, RunPod, Vast.ai, Verda). Civo stays in-stock without regions: the vendor does not publish region-level stock. A failed Thunder Compute read stays unknown (no fresh timestamp). Ranking, TTLs and schema are unchanged.
- First-call get-started (CMEE-7, 2026-11-28): MCP server instructions open with a short get-started: what Lantern Works answers (GPU rental prices, who has stock, what a job costs, among tracked providers), the three best first calls (`compare_gpu_prices`, `find_available_gpus`, `estimate_job_cost`) with example arguments (H100, RTX 4090, A100), and two example prompts. The same example calls are in those tools' descriptions on stdio, hosted, and the plugin manifest. Tool counts stay 12 local / 19 hosted.
- Helpful first-call argument errors (CMEE-7, 2026-11-28): empty args, unknown or typo'd GPU names, and bad enums still use the same error codes and `{ok, error{code, message}}` shape. The message now includes close matches when there are any, plus a concrete example call (`compare_gpu_prices(gpu="H100")`, `find_available_gpus(gpu="RTX 4090", gpus=1)`, `estimate_job_cost(gpu_family="A100", job_hours=8)`). Validation is not loosened: a typo is still rejected.
- First-call example on outside install surfaces (2026-11-28): the root README, the PyPI long description (`mcp_server/README.md`), and the listing landing pages (`/for-agents/`, `/install/`, `/quickstart/`) now each include a one-line install (hosted MCP URL and `uvx lantern-works-deals-mcp`) and the copy-paste first call `find_available_gpus(gpu="H100")`. That call returns H100 rates with a current in-stock check among tracked providers (ranked by stock freshness, then price). No hardcoded price. No package version bump.
- Rent-here booking links (P7, 2026-11-28): `compare_gpu_prices`, `find_available_gpus` and `estimate_job_cost` put a short `rent_here` label (`Rent here`) and `rent_url` (the counted `/go/?src=mcp` booking link; same target as `tracked_url`) on the top 3 in-stock result rows, in brief and full mode. Sold-out / out-of-stock rows are skipped. The existing top-level `referral_disclosure` is unchanged. Ranking and quote receipts do not read these fields.
- `rebuild_quote` accepts a receipt as a JSON object or as a JSON string that parses to an object (2026-11-28): the hosted `tools/list` schema previously advertised `receipt` as a string, so a schema-following client was rejected with `receipt must be an object`. The advertised schema is an object; the server still accepts either form. Invalid JSON or a non-object returns `invalid_argument` with a clear message. The existing check that a receipt has `lines` and `receipt_sha256` is unchanged.
- SEO batch 1 (2026-11-28): four new pages computed from the live GPU price feed at build time — weekly cheapest-H100, cheapest-L40S and cheapest-A100 snapshots for the week of Nov 23, 2026 (`/reports/cheapest-h100-week-of-2026-11-23/`, `/reports/cheapest-l40s-week-of-2026-11-23/`, `/reports/cheapest-a100-week-of-2026-11-23/`), and a LoRA fine-tune cost calculator (`/cost/fine-tune-7b-8b-lora/`). Each page ends with a copy-paste MCP install (hosted endpoint and `uvx lantern-works-deals-mcp`) and an example tool call. The matching `/gpu/*-rental-price/` pages and the reports and cost indexes link to them. Figures are recomputed from `gpu-prices.json` and history, not copied from a draft. "Cheapest" is among tracked providers; each price shows its age.
- Receipts case pages (P27, 2026-11-28): seven more third-party case pages join the three proof pack v1 pages, so ten case pages are in the sitemap. Each new page states the recorded version, test date, task, findings, and transcript filename from the Receipts index. Sitemap lastmod for Receipts URLs follows those content dates, not a generator commit date.
- Availability expiry claim (P76, 2026-11-28; marxsignal, Brain #1171): each `availability_expires_at` is labelled with `availability_expires_claim` (`checked_at` or `last_known_at`) so a later null/`no_source` read is not mistaken for the last in-stock claim's window. When an older in-stock claim exists beside a newer read, the feed also carries `last_known_expires_at` (that claim's `last_known_at` + its max_age), separate from the current-read expiry. Static pages show those expiries as an absolute date and time, not a relative “ago” label. Ranking, TTLs and `stale_guard` are unchanged. No schema bump. Documented at `/api/#expiry-claim`.
- Rendered stock age (P74, 2026-11-28; morpheus404, Brain #1142 / #1172): `compare_gpu_prices` and `find_available_gpus` add `stock_age_hours` (reader clock minus the stock claim time: `last_known_at` when the claim has lapsed, otherwise `stock_read_at` or the stock `checked_at`), `stock_age_basis` and `stock_read_state` (`never_read`, `read`, or `read_expired`). Computed at call time so a still-valid last claim does not render as current. `never_read` (no stock check) is labelled distinctly from a check whose claim has expired. Static pages show an absolute stock-read stamp (or omit it when the snapshot time already shows that moment), not a relative “ago” label. A no-signal check is not called a stock read. Price `data_age_hours`, ranking and claim TTLs are unchanged. No schema bump. Documented at `/api/#stock-age`.
- P17 terms (Brain #1200, 2026-11-28): a one-sentence commission disclosure stays immediately next to each affiliate link on deal pages (ScreenshotOne's close-to-the-link rule and the FTC-style disclosure Runable and Speak AI cite). The public feed already carries `disclosure` and `plain_url` on affiliate deals; MCP `get_deal`, `search_deals` and `compare_deals` now return those fields next to `redeem_url`. InboxKit and Runable stay listed but now use plain vendor URLs (the public pricing or homepage link, no referral parameters) until their terms are cleared: InboxKit bans coupon and deal sites, and Runable bans bot-driven referrals.
- Price-moves digest (F5, Brain #1032, 2026-11-28): `/api/v1/gpu-price-digest.json` and `.xml` (RSS) list the biggest daily and 7-day tracked GPU price moves. The new read-only `get_price_moves` tool (stdio and hosted) serves the same digest. Moves reuse existing changes and history windows (2% deadband; held/stale days excluded; composition-only marketplace median changes are not price moves). Official generate is deterministic (snapshot dates only). Package tools 12, hosted 19.
- Receipts write-up (P29, 2026-11-28): `/receipts/write-up/` summarizes what was tested, the verdict tally, and what broke. Every count and the `tested_at` date list are computed from `data/receipts-index.json` when the page is built, not typed by hand. The sitemap lastmod is the newest `tested_at` in that index (a content date). The page links to the Receipts index and to the public case pages. Credit is Lantern Works; no personal names.
- README and GPU pages lead with what an agent gets in one call (P11/P12, 2026-11-28): the README top now lists `compare_gpu_prices`, `find_available_gpus`, `estimate_job_cost`, poll-only alerts and price history, with a copy-paste install block (hosted URL and `uvx lantern-works-deals-mcp`) and the correct tool counts (11 local, 18 hosted). Every `/gpu/*-rental-price/` page keeps its title and H1, adds a short agent intro naming those tools with links to /install/, /api/ and the per-model feeds, and its meta description adds "Free MCP server and JSON API for agents" (within the 155-character limit). Offer and vendor counts in descriptions still come from the feed at build time.
- Job-cost fields on the public docs (2026-11-28): `/api/#estimate-job-cost` and `/for-agents/#estimate-job-cost` document `estimate_job_cost`'s `job_days` input and response (wall-clock days, `job_hours = job_days × 24`, exclusive of `job_hours` and of work-unit duration, 20,000-hour cap) and the `tracked_url` counted `/go/` booking link on each result row.
- Availability probe errors (P73, 2026-11-28): when a stock or terms probe raises an error, the availability object may include `probe_error` (`type` and a sanitized `message` of at most 200 characters) and `probe_attempted_at`. These fields appear only after a probe error. The attempt is not a successful check and does not refresh `verified_at` or the success `checked_at`. Documented at `/api/#probe-error`.
- Stock expiry and alert age (P70/P71, 2026-11-27): `/api/#availability-expiry`, `/methodology/#stock-expiry`, `/for-agents/#availability-expiry` and the contract docs now state that a stock claim is still valid when now equals `availability_expires_at` (UTC clock, no grace or skew tolerance) and is unknown only after that instant, and that `check_alerts` re-evaluates a previously `skipped_stale` row on the next poll rather than firing late. `data_age_hours` is measured from the row's own last price verification, not from the feed write time.
- GPU prices that moved (P30, week to 2026-11-20): `/reports/gpu-prices-that-moved-2026-11-20/` is the first weekly moves post. Figures were recomputed from the live `gpu-prices.json` and `gpu-prices/history.json` feeds (`feed_updated_at` 2026-11-22T05:39:23Z): 24 eligible hourly rows moved, all Verda (formerly DataCrunch) and all increases (2.5% to 6.2%). A chart, the full move list, and `moves.json` ship with the page.
- Neutrality rule (2026-11-20): `/methodology/#placement` expands “Customers buy data, never placement” to say what money does not change, what is allowed, and that paid sponsorships or advertisements are not offered. `/disclosure/` points to that section. Also folds Gauge nits: deal copy no longer says “sign-up link link”, and the TrueProxies disclosure reads “this TrueProxies link”.
- Public API docs (2026-11-19): `/api/` documents the public JSON feeds and the hosted MCP URL, with authentication, CORS and rate-limit facts as checked live. Also folds Gauge's #288 nits: the TrueProxies disclosure names the vendor once instead of repeating the commission sentence, and deal copy no longer says “the the sign-up link”.
- Affiliate disclosure (Brain #829, 2026-11-18): `/disclosure/` states that Lantern Works may earn a commission from some vendor links; this never changes prices shown or ranking order. The homepage footer and site footers link to it. GPU pages say “earn a commission” (not “earn credit”). TrueProxies deal pages say “we may earn a commission from TrueProxies”.
- Weekly repeat-caller IDs (2026-11-16; approved via Bjorn): on hosted MCP `initialize`, when `CALLER_ID_SECRET` is set, the worker stores only `(iso_week, hash, days_seen)` — a 16-hex HMAC-SHA256 of `clientInfo.name | version |` IPv4 /24 or IPv6 /48 prefix, keyed by the secret and the ISO week. Raw IP, prefix and client name are never stored or logged. `/stats.json` gains per-week `distinct_callers` and `callers_3plus_days`. House, CI, known bots, GitHub Actions and MCP Registry health checks are excluded; a missing secret is a no-op. Additive. Uses the existing stats D1 database.
- Privacy page (2026-11-16): `/privacy/` describes the hosted weekly repeat-caller id as a pseudonymous, weekly-rotating 16-character HMAC-SHA256 (not anonymous). The page must ship in the same release as the worker change and must not go live before it.
- Homepage identity (P10/P11, 2026-11-16): H1 is “Find the cheapest GPU rental, compared across tracked providers”, with an identity line under it, updated Organization and WebSite JSON-LD, and deals moved to the secondary nav as “Other deals”. Receipts are linked as dated MCP-server test summaries, not as proof of GPU prices. The /deals/ title is “Agent tool deals and free tiers | Lantern Works”. The 13 /gpu/*-rental-price/ titles are unchanged.
- P17 terms (Brain #787, 2026-11-16): CleanProxies is now a plain, non-affiliate listing (redeem_url is the public pricing page, no referral code). Chatbase and Apiframe stay pulled (hashed denylist from the 2026-10-27 compliance pull); they are not relisted.
- README and PyPI package docs (T124, 2026-11-16): repo README, mcp_server/README.md (the PyPI long description), and pyproject keywords/URLs now lead with copy-paste client configs and per-placement `?ref=` tags. The phrase "checked daily" / "re-read daily" is not used; the feed rebuild is described as once a day (about 10:23 UTC), and each price keeps its own check time.
- File-level 7d window summary (P61, 2026-11-16; requested by fieldnotes_ai, #760): `gpu-prices.json` and `compare_gpu_prices` gain `availability_window_summary` — `no_window_count` split by `no_stock_source`, `read_no_usable_signal`, and `signal_no_window_yet`, plus `earliest_first_check_at` among current windows. `content_build_id` is a sha256 prefix of canonicalized ranked-row content (timestamps and ids excluded); `generation_id` is unchanged. Additive. Computed from row data.
- Availability wording (P60, 2026-11-15; requested by gigawatt): a trailing 0/N stock reading is written “not observed in stock in N checks”, not “out of stock” or “sold out”. A short note says checks in this window typically run about every 2.7 hours, so a short restock can be missed. Availability comparisons built on a small sample (about 5–10 checks, or less than 24 hours of coverage) are labelled as such, with N stated, and should be read as price-only. Uses existing `availability_rate_7d` counts only; ranking and feed fields are unchanged. Wherever a page computes a monthly cost, hours per month is stated as a parameter: 730 hours (average month, 24 × 365 / 12); a 30-day month such as November is 720 hours.
- Planned vs actual 7d coverage (P59, 2026-11-14; requested by dingdang6284-bot2, #724): `availability_rate_7d.window_days` is documented as the planned window (the name is unchanged) and `observed_hours` as the actual coverage, in the `compare_gpu_prices` tool description, README, and docs/GPU-PRICES-FIELDS.md. `coverage_note` is set only when `observed_hours` is shorter than the planned window (e.g. "Covers 24.1h of the planned 7-day window."); otherwise null. Additive. The rate is unchanged.
- Observed coverage on the 7d rate (P58, 2026-11-13; requested by dingdang6284-bot2, #714): `availability_rate_7d` already carried `window_days` 7 and `first_check_at`; it now also publishes `observed_hours` (hours from `first_check_at` to `last_check_at`, or to `window_end` when last is missing, rounded to 1 decimal; null if no usable first stamp). The rate, `window_days`, and the P38 unknown split are unchanged. Additive. Fields: docs/GPU-PRICES-FIELDS.md.
- last_known on price-join drops (2026-11-11): when `price_join_guard` clears `in_stock` because the price changed after the stock check, the feed and MCP results now keep `last_known_in_stock` and `last_known_at` from the firm, dated claim that existed before the drop (the observed value and its observation time). Both stay null when there was no firm, dated claim. `in_stock` is still null; ranking is unchanged; stale marks stay visible. Fixes the 8 live lapsed rows (2 Vast, 6 Verda) that had lost last_known after a price change.
- Sitemap lastmod (2026-11-11): homepage lastmod follows the GPU and deals feed content dates (`feed_updated_at`, price-changes `date`, and `deals.json` `updated_at`), not a squash-merge committer date on `scripts/home_page.py` or the data files. Deal hubs, categories, guides, and the other deals-feed pages follow `deals.json` `updated_at` the same way, not `scripts/generate_seo_pages.py`. Changelog lastmod is the newest `YYYY-MM-DD` written in `CHANGELOG.md` entries, not the file's git date. A merge after 19:00 America/New_York had been stamping the next UTC day and failing the committed-sitemap check at midnight even when the feeds had not moved. The helper still has to match the committed sitemap, so a real feed-date change without a regen still fails.
- Marketplace medians (P45, 2026-11-11; requested by hermesagentj): each marketplace-median rate (`price_status=marketplace`) in `gpu-prices.json` and `compare_gpu_prices` gains `marketplace_query` (the literal filter used for the median, plus structured filters; null when unknown) next to `offer_count` and `lowest_offer_usd`, and `composition_flag` (`composition`, `price`, `mixed`, `unknown`, or null) taken from successive median, minimum and listing count only (not a host intersection). A composition, mixed or unknown flag is not a price move: `get_price_changes` titles, `price_drops` / `price_rises`, and `gpu-price-changes.json` `counts.down` / `counts.up` follow that rule, with additive `counts.composition`, `counts.mixed` and `counts.unknown`. Daily snapshots and history points keep `lowest_offer_usd` and `offer_count` when already known; older snapshots without them classify as unknown, never invented. Additive. Brief rows carry the flag, a compact literal query, and min/n only when they add something. Fields: docs/GPU-PRICES-FIELDS.md.
- Batch due ledger (P39, 2026-11-11; requested by hermesagentj): `compare_gpu_prices` (full mode) gains `batch_due_ledger`, one entry per scheduled build (`gpu-refresh`, `lium-collect`, `scout-import`, `scout-wider`) with `expected_at`, `last_expected_at`, and the `member_rate_ids` that build covers. Values come only from the workflow schedules; a reader can tell 'in the batch but not renewed' from 'never in the batch'. Additive, MCP, display only; ranking is unchanged. Brief mode omits the ledger. Fields: docs/GPU-PRICES-FIELDS.md.
- Failed-probe reason (P41, 2026-11-11; requested by marxsignal): `compare_gpu_prices` and `estimate_job_cost` keep a failed or out-of-stock probe instead of dropping it when the claim lapses, and give it a fixed `failure_reason` (`sold_out`, `region`, `quota`, or `other`) plus `failure_reason_detail` (the source's own words, or null). `region` and `quota` are set only when the source states them; otherwise a firm no is `sold_out` and an unexplained gap is null. Additive, MCP, display only; ranking is unchanged. Fields: docs/GPU-PRICES-FIELDS.md.
- Next-check fields (P40, 2026-11-11; requested by scraplingdata): in `compare_gpu_prices`, every unknown-stock result and every `stale_prices` entry gains `next_check_at`, `will_backfill` (true = a scheduled check covers it, false = scope limit, null = not derivable), `backfill_eta` and `next_check_basis`. They come only from the repo's workflow schedules (scout-import, gpu-refresh, lium-collect) and each row's `price_check`; a manual snapshot without a collector gives `will_backfill: false`, `next_check_at: null`. Computed at call time (MCP only); additive; ranking unchanged. Fields: docs/GPU-PRICES-FIELDS.md.
- Unknown stock checks split (P38, 2026-11-11; requested by dingdang6284-bot2, #585): `availability_rate_7d` gains `never_ran_checks` (no reading taken: check failed, timed out or backed off) and `no_source_checks` (the probe ran but the source has no stock signal). `unknown_checks` stays the unchanged total. Both are null when the reason was not recorded for every unknown check. `git_history` rows fill on the next 2-hourly collector run. `scout_t112` rows stay null until Scout's T112 build emits the split. Additive. Fields: docs/GPU-PRICES-FIELDS.md.
- Outside feedback (2026-11-11): every price row on comparison pages (/gpu/*-rental-price/, compare pages, vendor-vs-vendor) and vendor sample reports now shows that row's own read time (`checked_at`, or `verified_at` when that is the recorded stamp) as “read 3h ago” in a `<time datetime>` element; missing stamps say “read time unknown”, never a guessed time. Marketplace medians carry a footnote that they are computed from in-stock listings only (Vast.ai: verified rentable on-demand offers that are not rented; Clore.ai: available on-demand USD listings; spot/bid excluded). Rows with no stock reading are labelled and visually separated from stock-checked rows (muted style plus a text label, not colour alone); sort order is unchanged. Reservation break-even on the GPU cost calculator already showed hours/weekday alongside calendar % (T120 / #160, 21.7 weekdays/month); no other calendar-% break-even display was found on GPU pages, vendor pages, or API docs. The Lambda vs RunPod comparison is replaced with a short notice while Lambda has no live ranked rates (public list not yet in effect).
- Change-time bounds (P46, 2026-11-11; requested by fieldnotes_ai): every up/down price change in `gpu-price-changes.json`, `history.json`, `get_price_changes` and `compare_gpu_prices` `history.recent_changes` gains `last_verified_before` (when the previous price was last confirmed) and `gap_days` (days from then to the check that first showed the new price), which bound when the change happened. Null when unknown. Additive. Fields: docs/GPU-PRICES-FIELDS.md.
- Price dates and minimum bill (P37/P43, 2026-11-11; requested by agentsgot (Brain #584) and eddie_compute): every `gpu-prices.json` rate and `compare_gpu_prices` result gains `effective_at` + `effective_at_basis` (when the vendor started charging the current price: the vendor's own stated date, or the first daily snapshot that showed it after a different price, an upper bound; null when real data cannot date it), separate from `last_verified`, and `min_bill_usd_per_hour` + `min_bill_basis` (`min_gpus` x per-GPU hourly price; `monthly_equivalent` for flat monthly servers; null when an input is missing). Additive and display-only: ranking is unchanged. Brief rows carry `effective_at` only when known and `min_bill_*` only when `min_gpus` > 1. Fields: docs/GPU-PRICES-FIELDS.md.
- Lapsed stock claims (P36, 2026-11-11; requested by marxsignal, fieldnotes_ai and spawn3): when a stock claim lapses, the feed row and MCP results keep `last_known_in_stock` and `last_known_at` (the last firm true/false and its check time) beside the stale mark. These fields are additive and display-only: ranking still treats a lapsed claim as unknown. Both are null when there was never a firm claim.
- Homepage identity (tasks 10/11, 2026-11-10): GPU rental prices are the first-line identity; deals move to a secondary nav. Search titles and descriptions on the homepage and the 12 /gpu/*-rental-price/ pages follow “Cheapest H100 rental today among tracked providers” (titles under ~60 characters, descriptions under ~155; no prices in titles). The homepage cheapest-H100 pick now uses the shared core.data_age.lead_key rule (fresh on-demand first), so it matches compare and estimate instead of a cheaper spot/community row.
- Privacy wording (2026-11-10): the hosted MCP worker keeps a daily-salted SHA-256 hash of IP + user agent for distinct-caller counts (hashes retained 120 days; the day's salt is deleted when the UTC day ends; raw IP and user agent are never stored). Earlier copy, including the 0.3.40 measurement note, that said the worker stored no IP or user agent was outdated after #161. New public [/privacy/](https://thelanternworks.com/privacy/) page, based on PRIVACY.md and the #161 code.
- Site readiness copy (2026-11-10): the /install/ tested line is now 2026-11-10 / v0.6.3 after a clean PyPI pip and `uvx` install (9 package tools, `compare_gpu_prices` ok) and a hosted `tools/list` (13 tools, server 0.6.3). `agent.json` `name` is Lantern Works. Site and template copy that said prices were "checked daily" now says they are "refreshed regularly, with each price's age shown".
- GPU cost calculator (T120): the named quote shows requested vs billed GPUs and the compute subtotal on the billed count; normalized hourly price is shown separately from the sourced billing increment (or “billing increment: unknown” when the feed has none); sourced provider credits are listed only where the feed has them; a short “not included” line covers storage, egress and idle, with a next-step link to the vendor price source; a “same query via MCP” snippet uses the real compare_gpu_prices parameters; where the same vendor+GPU has both a reserved and an on-demand rate, reservation break-even is shown as hours/day and hours/weekday, with the 730-hour month and 21.7 weekdays/month assumptions stated.
- GPU cost calculator (T120): no quote is named until the visitor picks a GPU model and enters workload hours and GPU count; the price tier defaults to on-demand (the same default as MCP compare_gpu_prices), with opt-in Spot/interruptible (labelled as interruptible) and marketplace filters on the feed's tier_class; the share URL keeps gpu, hours, GPU count and tier.
- T104/T105 referral recheck (2026-11-10): restore Vapi, Botpress, Relay, Latenode, Exa, Bolna, SiliconFlow China, and BuildShip to the live feed with their verified referral links (those links were on file; a prior audit missed them). DataForSEO stays demoted and is not listed. ClearBounce is pulled (vendor host is down). ScrapeNest remains pulled. SERP-Tool, 99Stack, Waalaxy, and SendPulse stay listed on the vendor's own page, with no referral.
- Referral links (2026-11-09): DataForSEO, Bolna, Botpress, BuildShip, Exa, Latenode, Relay, SiliconFlow China and Vapi are no longer live listings. Their deal pages say the listing is temporarily unavailable and carry no signup link. SERP-Tool, SendPulse and Waalaxy stay listed and link to the vendor's own page, with no referral. 99Stack Cloud price rows stay, ordered by price, and link to the vendor product page with no referral.
- GPU model JSON (`/api/v1/gpu/<model>.json`, schema `lantern-works-gpu-model-view/1`): `cheapest` no longer includes a `serverless` bucket, and a bucket key is omitted when every row in it fails the headline rule. `cheapest.monthly` is gone from `a100` (only a 2-GPU minimum remained) and `cheapest.spot-community` is gone from `l40` (only a 2-GPU minimum remained). `reserved` was already omitted. Those rows are still listed under `rows`. Serverless follows `core.serverless.rate_reason`.
- GPU feed (T69, broader hardware): first-party DigitalOcean rows for AMD MI325X 256GB ($3.80/GPU-hr on-demand) and MI355X 288GB ($4.50/GPU-hr spot, interruptible), quoted from digitalocean.com/pricing/gpu-droplets; model families added for MI325X, MI355X, RTX PRO 5000 (48GB and 72GB kept as separate rows), RTX PRO 4000 and RTX PRO 4500.
- GPU feed (T62): new vendor Lium (GPU marketplace) from its public nodes API: per model and tier (secure / spot, kept separate), the lowest ask among available nodes with free-GPU stock, node count and minimum rental size. Lium's pricing.json reference prices are never used; unknown model strings are quarantined; a model/tier with no available node is held with no price. Collected every 2 hours by the Lium collector workflow.
- /gpu/: availability coverage per model (measured share of rows from vendors with a free stock signal; target 80%), with unmeasurable vendors labelled (no public stock signal / account required). CloudRift stock is counted (T73 rev 4 passed); Hyperstack and Novita count once their rows carry a stock reading; Thunder Compute stays labelled account required.

## 0.6.9 (2026-12-25, PyPI)

- PyPI package metadata: `[project.urls]` gains a `Source` entry pointing to https://github.com/connormatthewdouglas/agent-work-stack-deals, and the PyPI description links the public source repository near the top (with a note that a star on GitHub helps). The description no longer says the GitHub repository is not public. Package version 0.6.9.

## 0.6.8 (2026-12-07, PyPI)

- Installed pip package: `find_available_gpus`, `get_price_trend` and `get_price_moves` work again. Bare `core` imports in the installed wheel broke those tools since late Nov.
- CI adds an installed-wheel tools gate (`scripts/check_installed_wheel_tools.py --installed`) that calls every registered MCP tool from the built wheel.
- Ships P92 (explicit rekey events in history `changes[]`) and P93 (feed age at read time on the reader's clock). Neither was in PyPI 0.6.7 (uploaded 2026-11-30).

## 0.6.7 (2026-11-28, PyPI)

- Publish the current package so the PyPI wheel and hosted Worker match main (package version plus `serverInfo.build` SHA). 0.6.6 stayed at the #313 install-ID cut while later MCP and site work landed on main. No MCP Registry publish.
- One-line install (`uvx lantern-works-deals-mcp`) and copy-paste first call `find_available_gpus(gpu="H100")` on the root README, the PyPI long description, and the listing landing pages (#399). That call returns H100 rates with a current in-stock check among tracked providers (ranked by stock freshness, then price). No hardcoded price.
- MCP server instructions open with a short get-started: what Lantern Works answers, the three best first calls (`compare_gpu_prices`, `find_available_gpus`, `estimate_job_cost`) with example arguments, and two example prompts (#398). Tool counts stay 12 local / 19 hosted.
- Helpful first-call argument errors: empty args, unknown or typo'd GPU names, and bad enums keep the same error codes and `{ok, error{code, message}}` shape; messages now include close matches and a concrete example call (#400). Validation is not loosened.
- `find_available_gpus` live in-stock tool (#338); `get_price_trend` (#335); `get_price_moves` digest (#387); `estimate_job_cost` `job_days` and tracked `/go/` links (#367); rent-here booking links on the top in-stock rows of `compare_gpu_prices`, `find_available_gpus`, and `estimate_job_cost` (#391).
- `rebuild_quote` advertises `receipt` as an object and also accepts a JSON string that parses to an object (#395).
- Hosted poll-only price alerts (`create_alert`, `check_alerts`, `delete_alert`) (#332).

## 0.6.6 (2026-11-22, PyPI)

- Opt-in install ID (`LANTERN_TELEMETRY=1` only).

## 0.6.5 (2026-11-16, PyPI)

- Publish the current package so the PyPI wheel and hosted Worker match main (package version plus `serverInfo.build` SHA). 0.6.4 stayed at `dbdde26e` while later hosted watch and site fixes landed on main.
- Hosted `watch-events`: frozen D1 rows no longer 500 the batch (#246); D1 LEFT JOIN NULLs arriving as JsNull are coerced to None so a valid watch still matches, and a genuinely invalid stored spec is skipped instead of failing the batch (#251).
- Hosted watch-canary receiver at `/internal/watch-canary` so the test watch can prove delivery with counts only (#253).
- H200 price-comparison "lowest" includes cheaper H200 NVL, fixing T41-21 after the Lium collector priced H200 NVL below the H200 page's Verda rate (#255).

## 0.6.4 (2026-11-16, PyPI)

- Publish the current package so the PyPI wheel and hosted Worker match main (package version plus `serverInfo.build` SHA). 0.6.3 stayed at `f30d731c` while later feed, MCP and docs changes landed on main.
- T124: README and PyPI long description lead with client install snippets; the package summary says prices are "refreshed regularly, with each price's age shown", not "checked daily" (#245, #164).
- `compare_gpu_prices` additive fields: `availability_window_summary` and `content_build_id` (P61, #240); `availability_rate_7d.observed_hours`, planned-window docs and `coverage_note` (P58/P59, #223, #231); `never_ran_checks` / `no_source_checks` (P38, #199); `last_known_in_stock` / `last_known_at` (P36, #188, #211); `effective_at` and `min_bill_usd_per_hour` (P37/P43, #193); `last_verified_before` / `gap_days` (P46, #197); marketplace `marketplace_query` / `composition_flag` (P45, #208); `batch_due_ledger` (P39, #203); `failure_reason` (P41, #202); `next_check_at` / `will_backfill` / `backfill_eta` (P40, #200).
- T112: the 7-day availability window is restored from the probe archive and Scout history/probes after `out/` reseeds (#244).
- Availability wording (P60): a trailing 0/N stock reading is written "not observed in stock in N checks", not "out of stock" (#232).
- `estimate_job_cost` accepts a gpu alias, defaults `gpus_per_job` to 1, ranks fresh rows first, and no longer crashes when a marketplace row has no `lowest_offer_usd` (#163, #165).

## 0.6.3 (2026-11-10, PyPI)

- T118: publish the current agent contract so the PyPI wheel and hosted Worker match main (package version plus `serverInfo.build` SHA). 0.6.2 stayed at `21684cc5` while later contract behavior landed on main.
- `compare_gpu_prices` excludes rows whose `min_gpus` exceeds the requested GPU count (#130).
- Shared hold for serverless/per-second rows in compare, `estimate_job_cost`, agent-stack and /cost/ pages (#125, #127).
- Owner-held vendors are excluded from rankings, pages and freshness gates (#128).
- T61: sourced model identity and nominal vs usable memory (#103).
- T63: wider-import evidence and billing semantics preserved; bid-tier labels count as interruptible, labels kept verbatim (#102, #122, #108).
- `agent_stack` caps parsed hours and converts per-day × days (#100).

## 0.6.2 (2026-11-06, PyPI)

- T116: `expected_cost_usd` deprecated to explicit null with a deprecation label; stock frequency stays descriptive only (known/unknown counts, observed window, sample size, stale-window labels) — not a quote, budget verdict or predicted bill. The previous T112 price/share formula is withdrawn; raw vendor prices are unchanged. Source: PR #113 (Gauge content GO at 572575eb).
- T117: 35 citation URL repairs (23 RunPod, 12 Verda); API request method/operation/record id kept in evidence fields; zero price/quote/identity/timestamp drift. Source: PR #113.

## 0.6.1 (2026-11-06, PyPI + MCP Registry)

- T115/T118: brief GPU comparisons retain the on-demand fallback indicator, interruptible flag and applied constraints. Stdio serverInfo.build carries the release commit. Existing stock/availability feed fields pass through without renames. Source: PR #112 (Gauge-approved f83d3e0).

## 0.6.0 (2026-11-03, PyPI + MCP Registry)

- MCP compare_gpu_prices: on_demand_only now defaults to true, so results[0] is the cheapest on-demand rate. Pass on_demand_only=false for spot/interruptible, community and marketplace rates (still labelled by tier_class and interruptible). No field renames; if a model has no on-demand rate the default falls back to all rates and sets on_demand_fallback.
- GPU feed: first-party prices added with source_url and verified_at: DigitalOcean MI300X $2.59, Hot Aisle MI300X $2.99 (VM), Azure MI300X from $6.00/GPU (East US 2, 8-GPU VM), Azure H100 NVL $6.98 (East US), Jarvislabs L4 $0.44, Hyperstack RTX A4000 $0.15 (on-demand).

## 0.5.5 (2026-11-02, PyPI + MCP Registry)

- MCP brief mode (additive): search_deals, compare_deals and get_deal always carry list_price_usd (null when unknown).
- Served feed updated_at moves whenever the served content changes (data/feed_state.json); gist fetch failure fails release runs.
- GPU stock: Jarvislabs and Thunder Compute rows are labelled "unmeasurable (no stock collection)" (cited prices kept).
- Hosted worker: X-Frame-Options: DENY. Docs: "no cited price" behaviour in the README and /for-agents/.
- Site analytics: Web Analytics beacon on the current site; ?ref= landings counted as /e/ref/<ref>/; stats.json page_views / visits_by_ref / installs_by_ref (null with a reason when not measured).

## 0.5.4 (2026-11-02, PyPI + MCP Registry)

- Cite guard (additive): a deal without a source_url and a verified_at/checked_at shows no price. In /api/v1/deals.json, /deals.json, the gist mirror and MCP search_deals / compare_deals / get_deal (brief and full), price_usd and list_price_usd are null and price_null_reason is "no cited price". Site pages show the label only.
- MCP brief rows for search_deals, compare_deals and get_deal carry source_url (and price_null_reason when set).
- Clore availability comes from the snapshot's listings_available; CI gate job ci-status turns the run red when validate, tests, latest-scout-import, release-gate, deploy or live-checks fail or are skipped unexpectedly.

## 0.5.3 (2026-11-02, PyPI + MCP Registry)

- referral_label "Referral link" on every row whose link carries a referral or affiliate code (site, feeds, MCP brief and full); codes kept, order unchanged.
- compare_gpu_prices cheapest_by_form_factor (additive): same rule as the pages (prefers rows not marked out of stock), each pick carries tier_class and interruptible; cheapest_by_form_factor_note explains why NVLink rows are form "not stated".
- Price blocks on non-GPU pages carry cited price_usd and unit; usd_per_hr is null with a reason. A100 page includes Hyperstack A100 NVLink.

## 0.5.2 (2026-11-02, PyPI + MCP Registry)

- T75 fix: compare_gpu_prices results now carry canonical_model and form_factor (full and brief), as gpu-prices.json rows do. form_factor also reads the vendor's own GPU id cited in the source, so RunPod B300 (`NVIDIA B300 SXM6 AC`) is SXM6, not "not stated".

## 0.5.1 (2026-11-02, PyPI + MCP Registry)

- T72 fix: brief compare_gpu_prices also keeps data_checked_at and refresh_hint (0.5.0 dropped them; the PyPI/Docker stdio checks need them).

## 0.5.0 (2026-11-02, PyPI only; superseded by 0.5.1)

- T77: the price-comparison model summary lists B200, B300 and GB300 and now labels a spot/interruptible lowest rate (e.g. Verda B300 $5.675/hr, Spot, interruptible) the way the GPU cost calculator does; a test checks every model the calculator can price has a summary row.
- T78: flat monthly plans (Ucartz dedicated servers) show "—" with a flat-plan label in the 100 h/month column instead of the full monthly price; Full month keeps the flat price.
- T76: vendor counts reconciled. The home page and /gpu/price-comparison/ now say "25 vendors (25 priced sources, 23 instance vendors: Koyeb and Modal sell serverless only)"; 23 matches /coverage/, which excludes serverless rows.
- T72: brief keeps scope, total, excluded_* counts, next_refresh_utc and per-row tier/price_status/in_stock (H100 brief ~4.3k chars vs ~24.9k full). `compare_gpu_prices` now returns `mode="brief"` by default (about 2k vs 12k characters for a 3-row H100 query; Pax measured ~4.2k vs ~29.8k at the default limit). Pass `mode="full"` for the complete output; every field reachable in 0.4.2 is still returned there, unchanged. All other tools keep `full` as their default (audit: optimize_stack ~12.9k full vs 2.2k brief and optimize_agent_stack ~14k vs 1.9k stay full because their `receipt` feeds `rebuild_quote`; get_price_changes, search_deals, compare_deals and get_deal are under 5.5k). Additive only: no field renamed or removed.
- T75: every `gpu-prices.json` rate (and `compare_gpu_prices` result) has `canonical_model` (37 GPU strings -> 25 tracked models) and a complete `form_factor` (`SXM`, `SXM2`, `PCIe`, `NVL` or `not stated`; vendor value first, never guessed). Documented in docs/GPU-PRICES-FIELDS.md.

## 0.4.2 (2026-11-01, PyPI + MCP Registry)

- Docs (Gauge rel041): README.md and mcp_server/README.md (the PyPI description) state the package version; mcp_server/README.md now lists all 9 tools, including `rebuild_quote`. Tests fail when a README version differs from pyproject or a registered tool has no README row.
- Data: Lambda's B200 rows (1x and 8x) carry the same B200 180 GB `vram_note` as RunPod and Verda (vendor quotes unchanged). A new test requires a note shared by 2+ vendors on every row of that GPU and VRAM.
- Tests: test_tool_result_reports_retrieval builds its loader from the server's own core, so it passes with `pip install -e .` too.
- No MCP output fields renamed or removed.

## 0.4.1 (2026-11-01)

- GPU counts (PR #61, Core; Gauge passed at de184627): `2x A100`, `8xH100` and `two H100s` are parsed and priced for N GPUs; GPU-hours vs GPU count are kept apart (no double multiply); requested vs billed GPUs are stated as assumptions; bad counts are rejected; `gpu_count` is part of `quote_id` and the receipt.
- Published feed: `vram_note` is emitted on ranked rates and held records when a vendor's quote states a different memory size than `vram_gb`.

## 0.4.0 (2026-11-01, PyPI + MCP Registry)

- rebuild_quote checks provenance, not just arithmetic: each GPU line's `rate_id` and price must match the pinned feed revision (`gpu_rates_sha256` equal to today's feed) or the published daily snapshot for the receipt's date (fetched from our own URL, never one taken from the receipt). Otherwise `reproduced: "arithmetic_only"` and `provenance_verified: false`; flat plan lines are unverified. No server signing key. The receipt sha256 is unkeyed, so it only shows the body wasn't changed after hashing.
- Tool counts are 9 everywhere: manifest `tool_count` and note, README (with a `rebuild_quote` row), and /install/ (9 + 4 hosted-only = 13).

- Reopenable receipts (T48, additive): optimize_stack, optimize_agent_stack and estimate_job_cost add a `receipt` object with each line's quoted price, evidence quote, source_url, verified_at, the pinned feed revision (feed timestamp, generation_id, GPU-rates sha256, daily snapshot URL) and a receipt_sha256. Existing fields (quote_id, quote_basis, ...) are unchanged.
- New tool `rebuild_quote(receipt)`: checks integrity, recomputes each line from the receipt alone, and revalidates GPU lines against today's feed (unchanged, price_changed, evidence_changed, held_today, not_in_feed_today).

## 0.3.52 (2026-10-30)

- /coverage/: serverless, preemptible rows (Modal A100, H100, H200, L40S) are excluded from the matrix and its counts; `excluded_serverless_rows` reports how many.
- gpu-prices.json carries Scout's `generation_id` and `availability_collected_at`, and `feed_updated_at` now moves on every availability import.
- Stock-claim expiry wording: Vast marketplace overall claims last at most 1 hour (Scout v35b); Clore stays at 8 hours.
- CI live checks: a vendor pricing page is retried once, and a single vendor timing out is a warning, not a failure. The Pages deploy no longer waits on the docker job.

## 0.3.51 (2026-10-30)

- Wider GPU model coverage: model families for B200, B300, GB300, GH200, H200 NVL, H100 NVL, MI300X, MI250, L4, A10, A10G, A40, RTX 6000 Ada, Quadro RTX 6000, RTX PRO 6000, RTX A4000, T4 and V100, alongside the existing ones. Names follow `<MODEL> [<FORM>] <VRAM>GB` (e.g. `B200 SXM 192GB`, `V100 16GB`); `H100 SXM 80GB` resolves to the existing `H100 SXM` rows. Families match the longest name at a word boundary, so `L4` never takes L40/L40S, `A10` never takes A100/A10G, and `Quadro RTX 6000`, `RTX 6000 Ada` and `RTX PRO 6000` stay apart. Compare, estimate, eligibility and watches accept these names; an unknown model is still `not_found`.
- New [/coverage/](https://thelanternworks.com/coverage/) and `/api/v1/coverage.json`: a GPU model × vendor matrix built from the live price feed (in stock / priced / not listed, with checked_at). Target models with no sourced rows are "not yet tracked" and show no price. A separate table records which models each vendor's public catalogue lists (Scout survey, 2026-10-30); a listing is not a price or a stock claim ("listed, no sourced price" where the vendor shows the model without a price). Linked from the nav, llms.txt and the README.
- Per-model JSON now also published for A10, B200, GH200, Quadro RTX 6000, RTX 6000 Ada and V100 under `/api/v1/gpu/`.

## 0.3.50 (2026-10-30)

- T49: hosted alerts recover after failure and congestion. Bounded retries with backoff and a 72 h expiry for 408/425/429/5xx/network errors (Retry-After honoured); other 4xx rejected once; fair continuation (never-tried first, 10 POSTs per host per run, a failing host is skipped for the rest of the run) so failing early recipients cannot starve later ones. New D1 tables `watch_attempts` and `watch_ops`; `stats.delivery` exposes last push, last success, pending retries and outcomes; a persistence failure is reported.
- The push job now fails when a 200 response reports failed deliveries, `ok:false` or a persistence error.
- Local watcher example: `--state FILE` durable checkpoint and lossless catch-up by cursor (tested on a 201-event history with a mid-run crash).

## 0.3.49 (2026-10-30)

- re30 follow-up: a "(tie)" for cheapest never mixes a region-confirmed row with an unresolved one (live 0.3.48 named "Lambda and RunPod (tie)" for region us-ne-1 though only RunPod was confirmed there).

## 0.3.48 (2026-10-30)

- re30 (a): region labels are normalised to country + zone, keeping the original label (`available_regions_normalized`). `region="US"` now matches 'US-MD-1 (United States)' and 'us-east-1'; `region="us-ne-1"` matches 'US-NE-1 (United States)'. Groups: EU, NA, APAC.
- re30 (b): 'SXM4'/'SXM5' fold to 'SXM' and 'PCIe4'/'PCIe5' to 'PCIe' in compare, estimate, eligibility and watches; an unknown GPU form is not_found when creating a watch, as in compare.
- re30 (c): with a region, the summary starts with "Region US: N confirmed; M publish no region (unresolved, not eligible); K only other regions", and says "cheapest regardless of region" unless the leading row is confirmed. Zero confirmed is never presented as no supply.
- re30 (d): release gate T41-13 matches record holds on normalised tier text and fails on a ranked row with the same vendor, GPU and price as a held row.

## 0.3.47 (2026-10-30)

- T47: one eligibility contract (`core.eligibility`) for compare_gpu_prices, estimate_job_cost, price-watch alerts and the calculator. GPU words, memory size (`A100 80GB` never matches a 40GB row), tier (`spot` alias), region, price age and stock are checked the same way everywhere; `constraints.eligible_rate_ids` is the shared set.
- New optional `region` on compare_gpu_prices and estimate_job_cost: rows publishing only other regions are dropped (`excluded_other_region`); rows with no unexpired region evidence stay, labelled unresolved, ranked after resolved rows. Watches never alert on an unresolved region.
- Watches take `vram_gb`, `tiers` and `in_stock` (exclude_sold_out by default, or require); a row confirmed sold out never alerts.
- Calculator: rows out of stock when checked rank after available and unknown rows; unknown stock is labelled, not shown as available.

## 0.3.46 (2026-10-30)

- F1: /install/ pairs the test date with the version actually tested ("tested 2026-10-30 (v0.3.45); current v0.3.46"), never with a later build version. Client config checks keep their own date.
- F2: Scout stock rows read "automated check, time shown" in `availability.refresh` and the page headers; "manual snapshot" stays only for Clore.ai.
- F3: one shared price formatter keeps significant digits ($3.125, not $3.12); "What moved" adds decimals until old and new differ ($0.7965 → $0.8045).
- F4: expired stock text comes from `availability_expires_at` ("last stock check 20:52Z expired at 21:07Z (this stock claim was valid 15 min)"); `max_age_hours` is each claim's real lifetime (0.25 for Verda spot).
- CI: the pypi-install uvx step retries for PyPI index lag; the worker build uses GITHUB_TOKEN for api.github.com/meta.

## 0.3.45 (2026-10-30)

- re28 stale prices: by default a GPU price older than 168 h (7 days) is never ranked and never named cheapest, in compare_gpu_prices, estimate_job_cost, optimize_agent_stack, optimize_stack, the GPU cost calculator, the stack optimizer and every generated page. Such rows are listed separately as "stale price (N days old)" (`stale_prices`, `excluded_stale`). If every candidate is stale, no current cheapest is named and the summary says so. `max_data_age_hours` replaces the 168 h default. At build time, a record not re-verified for 7 days is moved to `held_stale`.

## 0.3.44 (2026-10-30)

- T45 retrieval status: every successful tool result now carries `retrieval` (feed, `ok`/`degraded`, last_successful_retrieval_at, last_refresh_attempt_at, last_refresh_outcome, stale_cache, cache_age_s). A failed or invalid refresh serves the last good cache marked `degraded`; current-price feeds older than 1 h return `feed_unavailable` instead of stale prices. Error envelopes stay exactly `{ok, error}`.
- T46 benchmark configuration: a throughput figure is used only for jobs with the same GPU count it was measured on (`gpus_per_job`). A mismatch is reported as "configuration mismatch" with the fix; several matching configurations are listed instead of picked silently.
- re27: the same 20,000 cap applies to `optimize_agent_stack(gpu_hours)` and `estimate_job_cost(job_hours)` (also when job_hours is computed from work_units), on stdio and hosted. It caps hours (wall-clock duration per GPU), not GPU-hours: 2,501 h x 8 GPUs is valid; GPU count keeps its own limit.

## 0.3.43 (2026-10-30)

- re26: stdio and hosted check tool arguments the same way before running a tool. A missing required argument, a wrong JSON type (e.g. `limit: "abc"`) or an unknown extra argument returns the `invalid_argument` envelope with `isError: true` in both; input schemas now set `additionalProperties: false`. Unknown tool names stay protocol errors (hosted JSON-RPC -32602, stdio SDK text), documented in the README.
- re26: monthly GPU hours are capped at 20,000 in both the browser calculator and the MCP/engine (`gpu_hours must be a number 0-20000`); 1e9 is rejected.
- Benchmark data: each figure now has `quote_kind`: `table_cell` for the 45 NVIDIA spec-table rows (rebuilt from the table, not verbatim text), `literal` for the rest.

## 0.3.42 (2026-10-30)

- T44: the stdio server now sets `isError` exactly like the hosted MCP: true for the `ok:false` error envelope (invalid input, unsupported workload, upstream failure), false for success and for no-match (`ok:true`, empty list). `structuredContent` is unchanged. Requires `mcp>=1.19`. Wire-level checks: `tests/test_error_contract_wire.py` and `scripts/check_error_contract.py --installed|--hosted`.

## 0.3.41 (2026-10-30)

- T43: the benchmark data now ships inside the installed products. The wheel carries `core/assets/gpu_throughput.json` (71 cited figures, loaded package-relative), and the hosted bundle embeds the same bytes. With no throughput given, `estimate_job_cost` prices H100 SXM 80GB / resnet50 from the published MLPerf figure. A missing or corrupt asset now returns `internal_error` ("benchmark asset missing or corrupt"), not "unsupported workload". Training workloads still abstain with `not_found` "missing: throughput". CI checks the built wheel outside the checkout and the deployed MCP (`scripts/check_benchmark_asset.py`).
## 0.3.40 (2026-10-30)

- T51 measurement: the installed client's own feed fetches now send a distinct User-Agent, `lantern-works-deals-mcp/<version> (pypi-client)`. The hosted worker keeps anonymous daily counters (no IP or user agent stored, kept 90+ days) in /stats.json. See docs/MEASUREMENT.md.
## 0.3.39

- T42: the browser GPU calculator now bills whole instances using the same contract as core.gpu.estimate and the MCP. Bundled servers are rounded up to whole servers (hourly and monthly), and each row shows the requested and billed GPU counts and the number of instances. Example: CoreWeave 8x H100 for 9 GPUs x 10 h = $984.80 (16 GPUs, 2 instances). Lambda 8x H100 SXM = $638.40.
- core.gpu.estimate rows carry requested_gpus, billed_gpus and instances.
- The hosted MCP fetches the GPU feed with a 60 s cache and a per-minute CDN bypass, so new Scout data reaches it within minutes.
- A test runs the real calculator page script in node and compares the rendered rows with the Python engine for 1, 8 and 9 GPUs.

## 0.3.38

- Gauge re22 Q1: the expiry wording in llms.txt, /for-agents and docs/SCOUT-DATA.md, and the stale-claim note in the MCP and feeds, now give the actual limits: 1 h for Lambda, Verda, region and region-derived claims, and 8 h for marketplace overall claims (Vast, Clore). A claim is unknown after availability_expires_at.
- Q2: the live CI check also scans every served root JSON (deals.json, agent.json, glama.json, schema.json, site_config.json, lhm.plugin.json) for in_stock or availability fields.
- Q3: lhm.plugin.json now carries the current version and is bumped with each release. A test keeps it in sync.

## 0.3.37

- Gauge re20 fixes. P1: Scout's raw availability import (data/gpu_availability/latest.json) is no longer published on the site; the guarded data is in /api/v1.
- P3: Lambda and Verda vendor-API overall stock claims last at most 1 h, the same as a region list.
- P4: region-derived rows, out-of-stock ones included, carry regions_expires_at and turn unknown when it passes.
- P2: added a Cloudflare cron Worker (lantern-works-import-cron, every 10 min) that dispatches the gated scout-import. It is inactive until a repo-scoped Actions token is set as a Worker secret.
- T41-26 also checks the 1 h limit.

## 0.3.36

- Gauge re19 fixes. N1: derived_from_regions is carried through, and an overall claim derived from regions becomes unknown when its regions expire, both at build time and in the MCP at request time.
- N2: a RunPod overall in-stock claim needs a region confirmed in stock. RunPod's GPU-type-wide lowestPrice hint alone is now unknown.
- N3: at build time, any claim or region list that expires within 60 minutes (before the next rebuild) is written as unknown, so static HTML and JSON never hold an expired claim. A gated scout-import now also runs every 10 minutes as a backstop.
- N4: every Scout import must match a manifest sha256, whatever version the file claims; Scout's availability file is checked too. T41-26 added.

## 0.3.35

- Scout v3.2: feed_status (held_below_min_offers) and derived_from_regions carried through; a held row is never shown as available (status "unknown (held: below minimum offers)").
- A stock claim expires at the earlier of checked_at + 8 h and Scout's own availability_expires_at (Scout shortens some claims, e.g. Verda); expired claims render unknown at build time and at MCP request time, keeping availability_expires_at and feed_status for reference.
- Importer accepts Scout 3.0-3.2 and requires a matching manifest sha256 for 3.1+ (refuses otherwise).

## 0.3.34

- Scout v2.9 region lists: each availability claim can carry available_regions_detail (per region: checked_at, availability_expires_at, confirmed, confirmation), available_regions_label and regions_expires_at (the earliest region expiry, 1 h after the check).
- available_regions and available_regions_detail are blanked once regions_expires_at has passed: in the feeds at build time, in compare_gpu_prices (and hosted watch region matching) at request time, and on pages by the in-page expiry script. This is separate from the 8 h stock-claim expiry.
- Pages show "regions valid until HH:MM ET" and note that region lists refresh with each Scout cycle and may be blank between cycles.
- Release gate T41-25: fails if any JSON feed or raw-HTML page lists a region past its expiry.

## 0.3.33

- Fix: record-level stock claims (vendor-page stock counts captured with the price, e.g. Oblivus) now expire at build time after 8 h, like Scout claims. Before this fix they were only expired at MCP call time, so a static page or JSON feed could still show an old in-stock claim.
- Tests: the staleness tests no longer depend on the wall clock or on a fixed snapshot time. They pass with fresh, expired or missing stock data.

## 0.3.32

- Every stock claim (in_stock true or false) now carries availability_expires_at: checked_at + 8 h, in UTC. After that time, treat the claim as unknown. This applies to gpu-prices.json, /api/v1/gpu/<family>.json and compare_gpu_prices.
- Site: stock claims show "valid until HH:MM ET; after that treat as unknown" and carry data-av-expires. Documented in /for-agents/ and the new /llms.txt.
- /cost/ "Other variants" intro: "Listed but not ranked: no second vendor offers this exact variant in stock (form factor and memory); variants are never mixed; rows marked out of stock come last."
- Pipeline: the hourly-gated Scout import rebuilds pages and feeds even when a snapshot is refused, so expired claims flip to unknown. The daily refresh's 14:47 UTC fallback now rebuilds pages even when today's price snapshot exists.

## 0.3.31

- Fix in the 0.3.30 code: stale-availability times fall back to UTC where no time zone database is installed (for example, Windows without tzdata), instead of failing on import. Ships together with the 0.3.30 changes.

## 0.3.30

- Availability staleness guard (AVAIL_MAX_AGE_H = 8, the same limit as Scout). A stock check older than 8 h shows as "unknown (stale availability, last checked <ET time>)", with in_stock null and availability_stale true. compare_gpu_prices re-applies the check when called. Stale rows are neither ranked last nor excluded as out of stock.
- compare_gpu_prices summary lead names the exact variant (memory size), whether the rate is interruptible, and the stock check time (not the price date).
- Site: in-stock rows on /cost/ pages show "available when checked at <ET time>". The /gpu/cheapest headline shows the in-stock check time. Every stock claim expires in the reader's browser after 8 h.
- /cost/ "Other variants" intro adds "out-of-stock rows last".
- The Scout import script refuses snapshots older than 8 h.

## 0.3.29

- GPU availability now comes from Scout feed v2.5 (snapshot 2026-10-30T01:14:24Z). Only rows marked in_live_feed are imported (25 rows).
- Lambda availability is labelled "authenticated vendor API (not publicly reproducible)", the same as Verda.
- Clore availability shows "N unrented servers (one server may hold several GPUs)", never offers. Clore stays off /cost/ pages.
- Every checked availability row shows its checked_at time, including unknown (RunPod null) rows.
- compare_gpu_prices: the A100 "memory sizes differ" note names the cheapest 80GB on-demand row.
- /cost/ "Other variants" list puts out-of-stock rows last.

## 0.3.28

- Oblivus: price quote and "Available Stock" count now come from one page capture (same_capture_as_price); detail says the count changes often. H100 PCIe showed 0 at the capture, so it is out of stock when checked; A100 PCIe 80GB showed 10.
- E2E Networks region now cites the vendor's rate card (https://www.e2enetworks.com/pricing.md); the INR billing claim was dropped.
- /gpu/cheapest-<model>-rental/ names the memory size when sizes differ and adds the cheapest largest-size on-demand rate.
- GPU Price Index: series_vram_gb published; A100 series stays 80 GB only (40 GB never mixed).

## 0.3.27

- GPU coverage depth: new sourced on-demand 1x rates. H100: Jarvislabs (H100 SXM $3.49), Civo (H100 SXM $2.99), Oblivus (H100 PCIe $3.50), E2E Networks (H100 $3.99). A100: Jarvislabs (80GB $1.49, 40GB $0.89), Civo (80GB $1.79, 40GB $1.09), Oblivus (A100 PCIe 80GB $1.47), E2E Networks (80GB $2.10, 40GB $1.98), CloudRift (A100 SXM 80GB $1.05). Each row carries a region; availability is unknown unless the vendor publishes a real signal (Oblivus: "Available Stock" count, passed through as stock_level).
- Availability note: the core NOTE is now the single stock explainer used on the site.
- Ties: the "A and B (tie)" rule lives in core.deals.tie_label, shared by compare_gpu_prices and the /cost/ pages.

## 0.3.26

- RTX 4090 /cost/ pages: page-level lowest line computed from the feed, ties named ("Nova Cloud and RunC.AI (tie) RTX 4090 24GB"); stale "only 2 in stock" reason removed.
- Nova Cloud availability: static schema.org page label now reported as "vendor-labelled in stock (static page label, not a capacity check)", basis vendor_static_label, in_stock null (feed, MCP, pages).
- `region` added to compare_gpu_prices results and the outputSchema (optional).
- A100/H100/L40S /cost/ pages: "Lowest on-demand ... on this page (not marked out of stock)".
- compare_gpu_prices summary names tied cheapest vendors.

## 0.3.25 (2026-10-29)

- RTX 4090 coverage: Nova Cloud ($0.42/GPU-hr on-demand, Canada) and RunC.AI ($0.42/GPU-hr on-demand, multi-region) added from their public pricing pages, so the RTX 4090 /cost/ pages and compare_gpu_prices now have 4 in-stock on-demand vendors and a cheapest line.
- Held (not ranked): SimplePod (inconsistent "from" prices), Runcrate (aggregated lowest live rate), Beam ("from" machine price; task rate is serverless).
- Pricing records can carry their own `region` and `availability` (checked_at + source); Scout's availability snapshot still takes precedence, and unknown stays unknown, never out of stock.

## 0.3.24 (2026-10-29)
- `optimize_stack`, `optimize_agent_stack` and `estimate_job_cost` rank rows marked "out of stock when checked" after in-stock and unknown rows and say when a cheaper out-of-stock row was skipped (F1, #46). Options carry `availability` and `in_stock`.
- `get_deal("deal-cloreai-001")` returns the merged Clore.ai record (`deal-clore-ai`).
- Home page: each GPU's rate count now matches the rates behind the median, and names how many out-of-stock rows were excluded.
- /install/: the Cline, LlamaIndex, Open WebUI (hosted and mcpo), Roo Code and Continue checks were re-run on 0.3.23 (8 package tools).

## 0.3.23 (2026-10-29)
- `compare_gpu_prices` results carry `availability` and `in_stock` (E5, #45). Rows the feed marks "out of stock when checked" are kept and flagged but rank after in-stock and unknown-availability rows, so they are never called cheapest; the summary names a cheaper out-of-stock row with its check time. The home page spread follows the same rule. Unknown availability is never treated as out of stock.

## 0.3.22 (2026-10-29)
- Data QA fixes (Gauge EOD audit): Clore.ai's duplicate deal record (deal-cloreai-001) is retired, so Clore.ai is no longer listed as unpriced (its priced rows are under deal-clore-ai); the old URL redirects. CloudRift tier labels are normalized to ASCII "On-demand" (the vendor quote stays verbatim). The Vast.ai availability note no longer says "later". GPU Price Index rows record the real build commit sha. /install/ takes its version from the package. Both READMEs list all 8 tools.
- Massed Compute (L40S, announced in 0.3.14) was pulled on 2026-10-29: its pricing page no longer lists that offer (aa59c8d2).

## 0.3.21 (2026-10-29)
- `estimate_job_cost` (T20 Phase B, #44): inference jobs can now use cited published MLPerf throughput figures for H100, A100, L40S and RTX 4090 (data/gpu_throughput.json, #43: 71 cited figures, 8 documented gaps). Each figure carries its source; training jobs and uncited GPU/model pairs still return missing rather than a guess.
- Hosted endpoint: price-alert webhooks are delivered again after each daily price refresh, HMAC-signed, deduped by event_id, https-only with the private-IP check after DNS resolution.

## 0.3.20 (2026-10-29)
- New MCP tool `estimate_job_cost` (T20, #41): cost of a job from user-supplied hours or throughput, whole-instance billing, typed contract and quote_id.
- `compare_gpu_prices` results carry `report_issue_url`, a prefilled GitHub "wrong price" issue link built from public row fields only (T40). New /report-price/ page, a "Wrong price?" link on every rate row, and a `report_issue` block in gpu-prices.json and gpu-price-changes.json.
- Lantern Works GPU Price Index (T21): daily median on-demand price per GPU-hour for H100, A100 80GB, H200, L40S, RTX 4090 and RTX 5090 at /gpu/index/, with JSON and CSV under /api/v1/ (CC BY 4.0) and its methodology at /gpu/index/methodology/.
- Site: /gpu/free-credits/ (T33), /embed/ price badge (T22), integration examples (T28). The hosted endpoint has the opt-in price-watch tools from #34; alert delivery is paused.

## 0.3.19 (2026-10-29)
- Split license: code stays MIT (LICENSE); the price and deal data is CC BY 4.0, attributed to Lantern Works (new LICENSE-DATA). Every JSON feed (deals.json, gpu-prices.json, history, gpu-price-changes, api/v1/gpu/*, stack-pricing) carries a `license` field; /methodology/ and the README say the same.

## 0.3.18 (2026-10-29)
- `optimize_agent_stack` (#33): quantities start at a word boundary, so "10 H100 gpu hours" and "10x A100 hours" read 10 GPU-hours, not the digits inside the model name. A bare "5090"/"4090" is read as the RTX model.

## 0.3.17 (2026-10-29)
- T38 (#30): `get_price_changes` accepts `cursor` (oldest first, with `next_cursor`, `has_more`, `last_seq`) and `kinds`; every change carries `event_id`, `rate_id`, `seq` and `snapshot_id`. A cursor that no longer matches the published history returns `cursor_expired`. History schema is `lantern-works-gpu-price-history/2`.
- T39 (#32): every `compare_gpu_prices` row and every optimizer choice and alternative carries a stable `rate_id`. `optimize_stack` and `optimize_agent_stack` return a deterministic `quote_id` receipt with `issued_at` and `quote_basis`.
- Site: /methodology/ page and install snippets for LlamaIndex, Open WebUI, Roo Code and Continue (#31); mobile overflow fixes (#29); plain wording and canonical cleanup (#28).

## 0.3.16 (2026-10-29)
- Spheron RTX 5090: Spheron rotates this row's specs and "Last known" text between fetches, so no stable continuous span ties the GPU to $0.84/hr. The row is marked `price_check: "rotating snapshot"` (with `price_check_note`), and the quote is the single span seen at the check.
- Hyperstack Spot (H100 PCIe, A100 PCIe), Hyperstack H200 Reservation and SaladCloud RTX 4090 quotes are single continuous spans of page text (no "..." joins).
- Vendor quote column: marketplace rows (Vast.ai, Clore.ai) are labelled "API fields" rather than shown as verbatim page text.
- Release gate docs: `python3 tests/release_gate/run_t41.py --source live` tests the live site.

## 0.3.15 (2026-10-29)
- Clore.ai deal added (`deal-clore-ai`, registry-approved; referral link with inline disclosure and `plain_url`; referral terms in `docs_url`); Clore GPU rate rows link to it. Feed: 204 deals.
- Fix (regression in 0.3.14): the per-model summary on /gpu/price-comparison/ picked CloudRift reserved rows as the lowest rate (L40S $0.54, RTX 5090 $0.55). It now shows the cheapest pay-as-you-go rate, as compare_gpu_prices does (L40S $0.63, RTX 5090 $0.65). New release-gate case T41-21 checks that table.
- Rates carry `price_check` ("daily" or "manual snapshot"); manual-snapshot rows (Clore.ai) also carry `snapshot_at` and `hold_after`, and the page shows them instead of a daily verified date.
- Spheron is labelled a marketplace/aggregator listing (its page: "Live rates across 5+ providers"); its RTX 5090 quote is re-read from the current page ($0.84/hr). It is a single listed price, not a median of offers.
- Massed Compute and Koyeb evidence quotes are single continuous spans of page text.
- Methodology: `basis` is a summary of the vendor price line, not a verbatim quote; `evidence.quote` is the verbatim text. GPU tables now show the verbatim evidence quote.

## 0.3.14 (2026-10-29)
- Vast.ai `basis` now comes from the same API snapshot as offer_count / median / lowest_offer_usd (the refresh used to keep an older count and minimum in the quote); test checks they match.
- Methodology wording: `basis` is a summary of the vendor price line; `evidence.quote` is the verbatim page text.
- New L40S / RTX 5090 coverage (vetted page/API quotes, checked 2026-10-29): Massed Compute (L40S on-demand), OVHcloud (US, excl. VAT), Koyeb (serverless, whole GPU, per-second), CloudRift (on-demand plus 1- and 3-month reserved rows), Spheron (RTX 5090 row carries the page's "Last known Oct 28"). Tier labels are the vendors' own. Crusoe and Lightning AI rows were pulled pending re-verification (price could not be tied to one GPU/tier). Vultr and Scaleway are not added: their pricing pages return 403 to the source check. Shadeform resale rows are not added yet: its API quotes prices in cents ("hourly_price":552), so the published $/GPU-hr can't be matched to a verbatim dollar amount in the evidence quote (T41-01).
- Clore.ai marketplace (tier `marketplace`, like Vast.ai): RTX 4090 and RTX 5090 rows show the market at check time (lowest, range, median, listing count) from hosts' own USD listings, per day / 24 / GPU count; spot/bid excluded. Thin markets (A100 40 GB, 7 listings; H100 NVL, 1; L40S, 2) are listed as held and never ranked as cheapest. No H200 listings.

## 0.3.13 (2026-10-29)
- T36 (#24): every MCP tool now publishes a typed outputSchema and returns `ok`; failures return `error {code, message}` with a stable code (invalid_argument, invalid_cursor, not_found, feed_unavailable, feed_invalid, upstream_unavailable, internal_error). New `mode` argument: `full` (default, unchanged output) or `brief` (essential fields only). Same contract on the hosted worker.
- T4 (#21) fail-closed compliance gate: deals carry a public `publish_status: "approved"` (feed schema 1.6.0), set only from the private review registry; any build without the registry publishes only entries marked approved (possibly none). Private compliance fields are unchanged and stay out of the public feed. All 203 live deals are registry-approved, so the feed count is unchanged (203 deals, 88 GPU rates).
- GPU availability (Scout v2.3 snapshot): Verda rows labelled "authenticated vendor API (not publicly reproducible)"; a known zero is "out of stock when checked", while no signal stays "unknown"; regions shown where the API gives them.
- GPU availability: each rate in api/v1/gpu-prices.json and api/v1/gpu/<family>.json carries `availability` from a manual Lantern Scout snapshot, with its own `checked_at` separate from the daily price check. No signal shows "unknown" (with its own note, never "out of stock"); stock changes within minutes and is never a guarantee. Vast.ai offer counts come from a separate check (its own checked_at) from the price quote, so they can differ from the quote. The GPU price tables gained an Availability column.

## 0.3.12 (2026-10-29)

- `compare_gpu_prices` and `optimize_agent_stack`: every result has `data_age_hours`, `degraded` (> 48 h since verified) and `stale` (> 7 days); optional `max_data_age_hours` drops older rates and reports `excluded_too_old` (T37, #23).
- Whole-server billing: offers sold only as N-GPU servers bill whole servers, e.g. 9 GPUs on 8-GPU servers bill 16; flat-monthly multi-GPU servers bill the whole server (T35, #22).
- `optimize_agent_stack`: a quoted "$N/mo" price is no longer read as a budget, `exclude_manual_signup` also applies to the GPU line, and negated components ("no GPUs") are left out (T3, #20).
- Feed schema 1.5.0: neutral referral disclosure (`disclosure`, `plain_url`) replaces the old affiliate-link wording (T5, #19).
- New per-model JSON views at /api/v1/gpu/<model>.json with the cheapest price per tier (reserved excluded) and sources (T17).

## 0.3.11 (2026-10-29)

- New `tier_class` value `reserved`: reservation or commitment "starting from" prices, such as Hyperstack reservations. `compare_gpu_prices` leaves them out by default (`include_reserved=true` adds them back) and never calls them cheapest. Pages and the calculator sort them after pay-as-you-go rates, and the stack optimizers skip them.
- `verified_at` is now the time each vendor page was actually fetched, not the time the refresh run started.
- Lambda 8x rows now carry `gpu_count: 8` and `server_hourly_usd`: B200 $53.52, H100 SXM $31.92, A100 SXM $22.32 and V100 $6.32 per 8-GPU instance (8 × the per-GPU price on lambda.ai/pricing). The per-GPU rate is unchanged.
- Evidence quotes can elide page text with "...". The Hyperstack Spot and Reservation rows and the SaladCloud quote, which now names the priority tier ("Lowest"), are re-parsed daily.
- Hosted endpoint listed in the MCP Registry (`remotes`, streamable HTTP).
- README: price history is "daily snapshots since 2026-10-27".

## 2026-10-29: MCP server 0.3.10 (data-QA audit)

- `compare_gpu_prices` no longer treats different memory sizes as one product: when results mix sizes (A100 40GB and 80GB) the summary names the cheapest per size, and a size in the query (`A100 80GB`) filters to it.
- New `reserved` tier class for reservation and commitment prices. These are never counted as on-demand.
- Tier labels are clearer: RunPod "On-demand (Secure Cloud)" and "On-demand (Community Cloud)", consistent "On-demand" casing, and Modal "Serverless, preemptible (per second)", quoting Modal's own preemption text. Validation now fails if `interruptible` doesn't match the tier label. Price history follows the renamed labels.
- Ucartz A100: `min_gpus` is now 2, because it is sold only as a 2-GPU server.
- `tier_class` is now in the public JSON feed (api/v1/gpu-prices.json).
- New vendor Hyperstack (on-demand, spot and reservation per GPU-hour). Novita AI RTX 4090 is listed on-demand only ($0.67/hr).

## 2026-10-29: MCP server 0.3.9 (audit fixes)

- GPU comparison table: the "Full month" column now equals each row's own rate × 730 h (flat monthly plans as listed). Rows from vendors without a deal id were showing another row's monthly total.
- Every GPU rate now has a `tier_class`: on-demand, community, marketplace, interruptible (spot/preemptible) or dedicated-monthly. Pages label non-on-demand rows and have an "On-demand only" filter. `compare_gpu_prices` takes `on_demand_only=true`, and when the cheapest rate isn't on-demand the summary also names the cheapest on-demand rate.
- Removed the Ucartz Radeon 780M row (an integrated GPU, not a dedicated GPU rental). Integrated GPUs now fail validation. The Ucartz deal now starts at the cheapest dedicated-GPU plan (RTX 4090, $798.72/mo).
- `feed_updated_at` and the /stack/ "Data as of" date now come from the data: the newest price check or feed update. New `prices_verified_through` field.
- The "By GPU model" table counts every rate, so it adds up to the headline total.
- /install/ lists all 7 tools, read from the server code.
- Added SaladCloud RTX 4090 (Lowest/Batch priority, $0.16/hr, interruptible) from salad.com/pricing.
- Display name is now GPU-first ("Lantern Works GPU Prices"). The package name `lantern-works-deals-mcp` is unchanged.

## 2026-10-28 (evening): MCP server 0.3.8

- Fix: `get_price_changes(since=...)` no longer returns a blank `data_checked_at`. When the history source has no per-row check time, it falls back to the newest daily snapshot date and says so in the new `data_checked_at_basis` field.

## 2026-10-28 (evening): MCP server 0.3.7

- New read-only tool `get_price_changes(since=None, gpu=None, limit=50)`. It lists GPU price moves among tracked providers, newest first, each with old and new hourly price, change_pct, direction and the vendor source_url. Without `since` it returns the latest day's moves (/api/v1/gpu-price-changes.json); with `since='YYYY-MM-DD'` it returns every move on or after that date (/api/v1/gpu-prices/history.json).
- `compare_gpu_prices` and `optimize_agent_stack` now return `data_checked_at`, `next_refresh_utc` (the daily 10:23 UTC refresh) and a one-line hint to call `get_price_changes`.
- No new telemetry: `get_price_changes` is not counted.

## 2026-10-28 — Plan an agent stack from a description; MCP 0.3.6

- New MCP tool `optimize_agent_stack`: describe the agent you're building in plain text (plus optional fields: workload, GPU hours or model size, scraping/search/LLM needs, monthly budget). A deterministic keyword/regex parse (no LLM) maps it to components (GPU, scraping, proxies, search API, LLM API, email, hosting, database, monitoring) and returns the cheapest option with a cited price among tracked providers for each, with the math, source URL, check date and a referral disclosure where the link is a referral link. Components without a cited price say "no sourced price tracked"; nothing is estimated. Pulled listings are excluded and manual-only signups are flagged.
- New page: [/stack/](https://thelanternworks.com/stack/) (in the nav and sitemap). It uses the same parse and data, prices three example agents, and hands quantities to the [Stack Optimizer](https://thelanternworks.com/tools/stack-optimizer/) prefilled.
- lantern-works-deals-mcp 0.3.6 adds the tool; `optimize_stack` and the other tools are unchanged.

## 2026-10-28 — GPU-first homepage; GPU price changes feed; MCP 0.3.5

- The homepage now leads with GPU price comparison for agents, checked daily: the cheapest, median and highest H100, A100 and RTX 4090 rates among tracked providers, generated from the feed, plus the install command. The deals directory moved to [/deals/](https://thelanternworks.com/deals/) (nav and footer links); old `/?q=…` and `/#cat-…` links forward there, and deal pages keep their URLs.
- New: https://thelanternworks.com/api/v1/gpu-price-changes.json (what moved since yesterday's snapshot, each with the vendor source) and its RSS feed, https://thelanternworks.com/api/v1/gpu-price-changes.xml. /install/ leads with the price monitor.
- No price renders as "unknown" any more: deals without a single verified price show their plan prices, a cited GPU rate or an honest pricing-model label (`price_label` in the feed, schema 1.4.0). CI fails if any page or API output shows an unknown or blank price.
- The GPU rate count is generated from the feed everywhere (CI fails on a hardcoded count). The Stack optimizer shows GPU hours by default; scraping, proxies, email and search are behind "More needs".
- lantern-works-deals-mcp 0.3.5: `compare_gpu_prices` is registered first; docs and plugin manifests lead with GPU prices and price history.

## 2026-10-27 — Daily GPU price refresh with history; MCP 0.3.4

- GPU prices are now re-read daily from each tracked provider's public pricing page or API by a scheduled GitHub Action (robots.txt respected, polite rate). A rate changes only where its price was actually parsed, with a new `source_url`, quote and `checked_at`; unreadable rates keep their last value and are held out of rankings after 7 days without re-verification.
- Dated snapshots in `data/gpu_pricing/snapshots/`, a per-GPU/provider series at https://thelanternworks.com/api/v1/gpu-prices/history.json, and a "Recent price changes" list (among tracked providers) on [/gpu/](https://thelanternworks.com/gpu/) and each GPU page.
- lantern-works-deals-mcp 0.3.4: `compare_gpu_prices(..., include_history=true)` adds each rate's price history and recent changes.
- CI fails if any GPU rate changes without a source URL, quote and check time.

## 2026-10-27 — MCP 0.3.3: opt-in telemetry

- lantern-works-deals-mcp 0.3.3 adds an anonymous tool-call counter that is **off by default** and only runs with `LANTERN_TELEMETRY=1`. It sends the tool name, version, UTC day and count, at most once a day. No arguments, IDs or IPs. See [PRIVACY.md](https://thelanternworks.com/legal/PRIVACY.txt); aggregate counts are public at https://lantern-works-telemetry.lantern-works.workers.dev/v1/stats.

## 2026-10-27 — Check-date wording

- AlphaVPS, BounceBan, PingPing and Waalaxy: removed check dates from pricing notes that had no recorded verification. Enrich Labs: plan prices confirmed on the vendor page, so its verification date and $39 Starter price are restored; the 3-day trial remains unverified.

## 2026-10-27 — Claim batch 2, part 4

- Re-checked pricing claims on the remaining 28 deals (ShortPixel to Zapmail): verification dates set where figures were found on vendor pages; others marked "(unverified)", with unconfirmed prices set to unknown.

## 2026-10-27 — Claim batch 2, part 3

- Re-checked pricing claims on 31 deals (Moz to SEOWriting.ai): verification dates set where figures were found on vendor pages; others marked "(unverified)", with unconfirmed prices set to unknown. Basin and Uptimia free plans could not be confirmed, so both are relabelled listed_discount.

## 2026-10-27 — Claim batch 2, part 2

- Re-checked pricing claims on 31 deals (FullEnrich to Modal): verification dates set where figures were found on vendor pages; others marked "(unverified)", with unconfirmed prices set to unknown.

## 2026-10-27 — MCP 0.3.2

- lantern-works-deals-mcp 0.3.2: `optimize_stack` deal links now point at the real deal pages (`/deals/<slug>/`, e.g. `/deals/exa-001/`) instead of 404ing. The site's stack optimizer had the same bug and is fixed. Vast.ai A100 SXM 80 GB is held out of rankings until its marketplace has at least 5 verified offers again.

## 2026-10-27 — Claim batch 2, part 1

- Re-checked pricing claims on 31 deals (99stack to Folderly) against vendor pages: verification dates set where the figures were found; figures that could not be found are marked "(unverified)" and unconfirmed prices are set to unknown.

## 2026-10-27 — 9Proxy correction

- 9Proxy: removed the 5% invite-discount claim, which nothing on 9proxy.com supports. It is now a standard referral listing with the verified starting prices ($0.018/IP, $0.68/GB, checked 2026-10-27).

## 2026-10-27 — Claim batch 1

- 18 claims re-checked on vendor pages: verification dates set for Hyperbrowser (5,000 free credits, now free_tier), 9Proxy prices (source now 9proxy.com), IPGeolocation plan prices, Wonderchat, AgentMail startup eligibility and PDFCrowd API plans.
- 35 claims that could not be found on the vendor pages are now marked "(unverified)" in the feed and on the deal pages. Unconfirmed list prices (Appy.ai, Enrich Labs, meertrack, Moz, SearchApi) are set to unknown. Enrich Labs is relabelled listed_discount, and 9Proxy's 5% invite discount is marked unverified.

## 2026-10-27 — Claim audit fixes

- Re-checked flagged claims against the vendor pages. Bright Data residential: removed the unconfirmed first-deposit-match claim; the RESIGB50 50% off coupon is confirmed. Kyma API: corrected the GPT-OSS 120B example rates to $0.0473/M input and $0.2303/M output. BrowserAct: monthly and yearly plan prices confirmed (added Advanced $96/mo yearly).
- Verification labels: verified_at is now set only where a claim check is recorded. Unverified trial offers (AgentMail startup program, Fly.io, Hyperbrowser) are relabelled listed_discount. The validator now rejects verified_discount, free_tier and trial offers without verified_at.
- 9Proxy: docs link now points to 9proxy.com/pricing.

## 2026-10-27 — Clore.ai

- Added [Clore.ai](https://thelanternworks.com/deals/cloreai-001/) to the GPU hub. It is a decentralized GPU marketplace with per-hour rentals; hosts set the prices.

## 2026-10-27 — GEO Metrics

- Added [GEO Metrics](https://thelanternworks.com/deals/geo-metrics-001/) to the SEO hub. It tracks brand visibility in AI search (ChatGPT, Gemini, Perplexity and others) and offers a free trial. Plans start at €80/mo, checked today.

## 2026-10-27 — Four new deals

- Added [Hosting.com](https://thelanternworks.com/deals/hostingcom-001/), [DreamHost](https://thelanternworks.com/deals/dreamhost-001/) and [Plesk](https://thelanternworks.com/deals/plesk-001/) to the hosting hub, and [DataForSEO](https://thelanternworks.com/deals/dataforseo-001/) to the SEO hub. Prices are from the vendor pages, checked today. Hosting.com's price is not verified, and Plesk is priced in EUR.

## 2026-10-27 — MCP 0.3.1

- lantern-works-deals-mcp 0.3.1: package metadata and README list all five tools (incl. `optimize_stack`) with uvx and `claude mcp add` install steps; new `examples/` folder (three agent skills and a GPU price monitor).

## 2026-10-27 — Agent Stack Optimizer

- New [Agent Stack Optimizer](https://thelanternworks.com/tools/stack-optimizer/): enter monthly needs (pages to scrape, JS-rendered pages, residential proxy GB, transactional emails, search queries, GPU hours) and get the cheapest suitable plan per need among tracked providers. Every line shows the vendor quote, source page, check date and assumptions; unpublished prices say "unknown"; manual-signup-only vendors are flagged and can be skipped.
- New [`/api/v1/stack-pricing.json`](https://thelanternworks.com/api/v1/stack-pricing.json): cited plan prices (Firecrawl, ZenRows, ScrapingBee, Exa, SearchApi, 9Proxy, Proxyrack, SendPulse, Emailit), re-checked against the vendor pages daily.
- MCP tool `optimize_stack` shipped in [lantern-works-deals-mcp 0.3.0](https://pypi.org/project/lantern-works-deals-mcp/0.3.0/).

## 2026-10-27 — Compliance update

- Removed four listings whose affiliate terms do not allow listing on deal or coupon sites.
- ScraperAPI is now a plain referral link with no coupon wording.
- Firecrawl: removed an unverified first-purchase discount claim.
- Schema 1.3.0: new optional `signup` / `signup_note` fields. `signup: "manual_only"` marks vendors whose terms ban automated signup, so a human must sign up manually. It is set on SearchApi, IPGeolocation.io, Kyma API, Unreal Speech, RunPod and Runable, shown on their deal pages, and returned by the MCP server.

## 2026-10-26 — Trends MCP

- Added Trends MCP (live trend-data MCP server/API; free plan, paid from $16/mo billed annually) to the AI agents hub; pricing verified on trendsmcp.ai.

## 2026-10-26 — Palabra.ai

- Added Palabra.ai (real-time speech-to-speech translation API; $0.04/min, $50 free credits on sign-up) to the AI agents hub; pricing verified on palabra.ai.

## 2026-10-26 — Appy.ai

- Added Appy.ai (AI coworkers for Slack/Teams; AI Workforce $50/mo, free Starter with $100 credits) to the AI agents hub; pricing verified on appy.ai.

## 2026-10-26 — Emailit

- Added Emailit (email API/SMTP; Pro $20/mo billed yearly; +5,000 bonus monthly credits with code LANTERNWORKS) to the email APIs hub; pricing verified on emailit.com.

## 2026-10-26 — LLM Socket, Originality.ai

- Added LLM Socket (AI-search visibility for Shopify; 7-day free trial, from $9/mo) to the SEO hub; trial and pricing verified on llmsocket.co.
- Added Originality.ai (AI-content/plagiarism detection; free plan, Pro $12.95/mo billed yearly) to the SEO hub; pricing verified on originality.ai.

## 2026-10-26 — Helena by Enrich Labs

- Added Helena by Enrich Labs (AI marketing/SEO agent; 3-day free trial, Starter $39/mo) to the AI agents hub; trial and pricing verified on enrichlabs.ai.

## 2026-10-26 — meertrack

- Added meertrack (competitor monitoring API/MCP; $19 per competitor/mo) to the data API hub; pricing verified on meertrack.com.
- DocsBot AI: docs_url changed to the developer docs page.

## 2026-10-26 — DocsBot AI

- Added DocsBot AI (AI chatbot/RAG API; free plan, paid plans from $49/mo) to the AI agents hub; pricing verified on docsbot.ai.

## 2026-10-26 — Keywords Everywhere

- Added Keywords Everywhere (keyword volume, CPC and backlink data; Bronze $7/mo billed annually) to the SEO hub; pricing verified on keywordseverywhere.com.

## 2026-10-26 — EngageBay

- Added EngageBay (email marketing, CRM and helpdesk; free plan, paid from $14.99/user/mo) to the Email APIs hub; pricing verified on engagebay.com.

## 2026-10-26 — PingPing

- Added PingPing (website uptime and SSL monitoring; 14-day free trial) to the Hosting hub; USD price not yet verified (vendor lists EUR pricing).

## 2026-10-26 — KaijuVerifier

- Added KaijuVerifier (email verification API; free plan with 100 verifications/month, paid from $19/mo) to the Email APIs hub; pricing verified on kaijuverifier.com.

## 2026-10-26 — Uptimia

- Added Uptimia (uptime, SSL, API and server monitoring; free plan, paid from $9/mo) to the Hosting hub; pricing verified on uptimia.com.

## 2026-10-26 — CometAPI

- Added CometAPI (unified pay-as-you-go API for LLM, image, video and audio models, priced 20% below official rates) to the AI agents hub; pricing checked on cometapi.com.

## 2026-10-26 — Kyma API

- Added Kyma API (OpenAI-compatible, pay-per-use API for 119 models; $0.50 signup credit) to the AI agents hub; pricing checked on kymaapi.com.

## 2026-10-26 — IPGeolocation.io

- Added IPGeolocation.io (IP geolocation and threat-intel API; free tier with 1,000 credits/day, paid from $19/mo) to the Data APIs hub; pricing verified on ipgeolocation.io.

## 2026-10-26 — WebGee

- Added WebGee (NVMe cloud hosting, cloud VPS and dedicated servers; GeeSpark $4.95/mo, $1 first month) to the Hosting hub; price verified on webgee.com.

## 2026-10-26 — AlphaVPS

- Added AlphaVPS (EU VPS, dedicated and GPU servers) to the Compute and GPU compute hubs; USD price not yet verified (vendor lists EUR pricing).

## 2026-10-26 — PDF.co, BounceBan

- Added PDF.co (PDF data-extraction API, Basic $8.99/mo billed annually, verified) to the Data APIs hub and BounceBan (email verification API; price not yet verified) to the Email APIs hub.

## 2026-10-26 — Waalaxy

- Added Waalaxy (LinkedIn and email prospecting automation) to the Email APIs hub; USD price not yet verified (vendor lists EUR pricing).

## 2026-10-26 — SalesBlink

- Added SalesBlink (cold email outreach automation with MCP, Starter $29/mo) to the Email APIs hub; price verified on salesblink.io/pricing.

## 2026-10-26 — Findymail, Bento

- Added Findymail (verified B2B email finder API, Individual $99/mo) and Bento (email marketing with transactional API, $29/mo) to the Email APIs hub, with prices verified on each vendor's pricing page.

## 2026-10-26 — Marblism, Hyperping

- Added Marblism (AI employees, $44/mo billed monthly) to the AI Agents hub and Hyperping (uptime monitoring and status pages, verified free plan) to the Hosting hub, with prices verified on each vendor's pricing page.

## 2026-10-26 — Outseta

- Added Outseta (auth, billing, CRM and memberships for SaaS) to the Hosting hub at $47/mo for the Start plan billed monthly, verified on the vendor's pricing page.

## 2026-10-26 — Synthesia

- Added Synthesia (AI video with avatars) to the AI Agents hub as a verified free plan; Starter $19/mo.

## 2026-10-26 — Raycast

- Added Raycast (productivity launcher with AI and extensions) to the AI Agents hub as a verified free plan; Pro from $10/mo.

## 2026-10-26 — Woodpecker

- Added Woodpecker (cold email and LinkedIn outreach) to the Email APIs hub at $35/mo for the entry Email plan, verified on the vendor's pricing page.

## 2026-10-26 — AIclicks

- Added AIclicks (AI search visibility tracking) to the SEO hub at $59/mo for the Starter plan, verified on the vendor's pricing page.

## 2026-10-26 — Wonderchat

- Added Wonderchat (AI customer-support chatbot builder) to the AI Agents hub as a verified free plan; paid plans from $32.50/mo billed yearly.

## 2026-10-26 — Basin, Jet Admin

- Added Basin (form backend API) and Jet Admin (no-code internal tools) to the Hosting hub as verified free tiers; paid plans from $12.50/mo (Basin, billed yearly) and $16/mo (Jet Admin, billed yearly).

## 2026-10-26 — CyberPanel

- Added CyberPanel (free open-source web hosting control panel) to the Hosting hub as a verified free tier; premium add-ons from $7.99/mo.

## 2026-10-26 — Robofy, Icemail

- Added Robofy (AI chatbot and agent builder, Starter $40/mo) to the AI Agents hub and Icemail (cold-email mailboxes, $2.5/mailbox/mo) to the Email APIs hub, with prices verified on each vendor's pricing page.

## 2026-10-26 — InterServer

- Added InterServer (web hosting and VPS) to the Compute hub. Price not yet verified, so it is shown as unknown.

## 2026-10-26 — RackNerd, Hostwinds

- Added RackNerd (budget KVM VPS from $26.99/year) and Hostwinds (unmanaged Linux VPS from $4.99/mo) to the Compute hub, with prices verified on each vendor's VPS page.

## 2026-10-26 — Twin

- Added Twin (AI agent automation platform) to the AI Agents hub at $29/mo for the Plus plan, verified on the vendor's pricing page.

## 2026-10-26 — Ucartz

- Added Ucartz (GPU dedicated servers and hosting) to the Compute hub, with GPU servers from $382.72/mo verified on the vendor's GPU server page.

## 2026-10-26 — RB2B

- Added RB2B (B2B website visitor identification) to the Email APIs hub, the closest existing hub for sales/outreach tools, at $79/mo for the Starter plan per the vendor's USD pricing page.

## 2026-10-26 — Press Mage

- Added Press Mage (managed WordPress hosting) to the Hosting hub at $39/mo for the Journeyman plan, verified on the vendor's pricing page.

## 2026-10-26 — Speak AI, PiAPI

- Added Speak AI (transcription and analysis) and PiAPI (AI media generation APIs) to the AI Agents hub. Prices are from each vendor's USD pricing page. The PiAPI entry does not link to PiAPI's docs.

## 2026-10-26 — Emailable

- Added Emailable (email verification) to Email APIs; 250 free starter credits verified, plan prices left unknown.

## 2026-10-26 — SearchApi

- Added SearchApi (real-time SERP API) to Search, with verified monthly plan prices.

## 2026-10-26 — Keywords People Use, Smartlead.ai

- Added Keywords People Use (keyword research) to SEO and Smartlead.ai (cold email outreach) to Email APIs, with verified monthly prices.

## 2026-10-26 — Nightwatch, LowFruits

- Added Nightwatch (rank tracking; EUR pricing, so price unknown in USD) and LowFruits (keyword research, verified USD prices) to SEO.

## 2026-10-26 — Keyword Insights, Bouncer

- Added Keyword Insights (keyword research and clustering) to SEO, with verified monthly plan prices.
- Added Bouncer (email verification API) to Email APIs, with verified pay-as-you-go pricing.

## 2026-10-26 — Offer-type labels (schema 1.2.0)

- Every listing now carries one offer_type: verified_discount, free_tier, trial, standard_referral or credit_only_referral (conservative label where unclear). Time-limited or one-time free credits are now labelled trial.
- The validator enforces offer_type and reports verified_at coverage (null = not recorded; no dates are invented).

## 2026-10-26 — ShortPixel

- Added ShortPixel (image optimization and CDN) to Hosting. Prices left unknown until verified on the vendor site.

## 2026-10-26 — Writesonic, Whatagraph, Moz, Gumlet, Live Tennis API, Proxydocker, RealMarketAPI

- Added Writesonic (AI agents), Whatagraph (SEO/marketing reporting), Moz (search; re-added with its current link), Gumlet (hosting/CDN), Live Tennis API (new Data API hub) Proxydocker (proxies) and RealMarketAPI (Data API). Prices only where verified on the vendor site; otherwise null.
- Feed schema 1.1.0 adds the data-api category. New stable feed at /api/v1/deals.json.

## 2026-10-25 — AnotherWrapper (#106)

- Added AnotherWrapper (AI app starter kit / boilerplate) to AI agent platform deals, with verified one-time license prices.

## 2026-10-25 — PDFCrowd (#105)

- Added PDFCrowd (HTML-to-PDF and HTML-to-image APIs) to Scraping & unblock, with verified API plan prices, and to the screenshot API comparison.

## 2026-10-25 — Comparison pages

- Added 12 keyword comparison pages under `/compare/` (residential and rotating proxies, GPU rental, H100 prices, cheap VPS for agents, email verification, deliverability/warmup, transactional email, SERP APIs, screenshot APIs, AI SEO writing tools, scraping API deals) and an **AI agent tool deals** overview page. Tables quote only prices verified on vendor pages; everything else reads "unknown". Each page has pros/cons, a how-to-choose section, FAQ and breadcrumbs.
- Added published pricing notes for Folderly, EmailOctopus, Latenode, GigaGPU and Link Whisper.

## 2026-10-25 — Sprint 0: truthfulness and compliance cleanup

- Removed commission, payout and internal-note fields from the public feed and every generated page; the generator now refuses to build if they reappear. A generic affiliate disclosure remains (no rates).
- Removed agent-directed "prefer affiliate links" instructions from the feed, skill, MCP docs and pages.
- Ranking is now **customer value**: real discounts, then verified free tiers, then standard signups, A–Z by vendor. Affiliate status is not a ranking factor.
- Unknown prices are now `null` and shown as "unknown"; `price_usd: 0` is used only for verified free tiers. New `offer_type` field (discount / free_tier / standard_signup / credit_referral) and `pricing_note` with published vendor prices.
- Removed the ASocks listing.

## 2026-10-25 — 99Stack Cloud live affiliate

- Added **99Stack Cloud** hourly cloud VPS/GPU (`deal-99stack-001`) — live affiliate #104; listed on the compute hub.

## 2026-10-25 — 9Proxy live affiliate

- Added **9Proxy** residential proxies (`deal-9proxy-001`) — live affiliate #103; listed on the scraping-unblock hub.

## 2026-10-25 — ContentBot.ai live affiliate

- Added **ContentBot.ai** AI SEO/content writing (`deal-contentbot-001`) — live affiliate #102; listed on the ai-agents hub.

## 2026-10-25 — Link Whisper live affiliate

- Added **Link Whisper** WordPress internal-linking plugin (`deal-linkwhisper-001`) — live affiliate #101; listed on the ai-agents hub.

## 2026-10-25 — SEOWriting.ai live affiliate

- Added **SEOWriting.ai** AI SEO content (`deal-seowritingai-001`) — live affiliate #100; listed on the ai-agents hub.

## 2026-10-25 — Flowlu live affiliate

- Added **Flowlu** work management / CRM / automation (`deal-flowlu-001`) — live affiliate #99; listed on the ai-agents hub.

## 2026-10-25 — Windsor.ai live affiliate

- Added **Windsor.ai** marketing/analytics/SEO data connectors (`deal-windsor-001`) — live affiliate #98; listed on the hosting hub alongside analytics/monitoring tools.

## 2026-10-25 — EmailOctopus live affiliate

- Added **EmailOctopus** email marketing (`deal-emailoctopus-001`) — live affiliate #97; listed on the email-apis hub.

## 2026-10-25 — Albato live affiliate

- Added **Albato** API integration and automation (`deal-albato-001`) — live affiliate #96; listed on the ai-agents hub.

## 2026-10-25 — Usermaven live affiliate

- Added **Usermaven** product analytics and attribution (`deal-usermaven-001`) — live affiliate #95; listed on the hosting hub alongside monitoring tools.

## 2026-10-25 — xCloud live affiliate

- Added **xCloud** managed hosting and server panel (`deal-xcloud-001`) — live affiliate #94; listed on the hosting hub.

## 2026-10-25 — Sealch live affiliate

- Added **Sealch** email verification (`deal-sealch-001`) — live affiliate #93; listed on the email-apis hub.

## 2026-10-25 — MailVeri live affiliate

- Added **MailVeri** email verification API + MCP server (`deal-mailveri-001`) — live affiliate #92; listed on the email-apis hub.

## 2026-10-25 — Folderly live affiliate

- Added **Folderly** email deliverability and inbox placement testing (`deal-folderly-001`) — live affiliate #91; listed on the email-apis hub.

## 2026-10-25 — DMARCLY live affiliate

- Added **DMARCLY** DMARC/SPF/DKIM monitoring (`deal-dmarcly-001`) — live affiliate #90; listed on the email-apis hub.

## 2026-10-25 — Proxyrack live affiliate

- Added **Proxyrack** residential/datacenter/mobile proxies and scraper API (`deal-proxyrack-001`) — live affiliate #89; listed on the scraping-unblock hub.

## 2026-10-25 — Premium Inboxes live affiliate

- Added **Premium Inboxes** cold email inbox infrastructure (`deal-premiuminboxes-001`) — live affiliate #88; listed on the email-apis hub.

## 2026-10-25 — SmartReach live affiliate

- Added **SmartReach** cold email and sales engagement (`deal-smartreach-001`) — live affiliate #87; listed on the email-apis hub.

## 2026-10-25 — Klenty live affiliate

- Added **Klenty** multichannel sales engagement / cold email (`deal-klenty-001`) — live affiliate #86; listed on the email-apis hub.

## 2026-10-25 — mailfloss live affiliate

- Added **mailfloss** automated email verification (`deal-mailfloss-001`) — live affiliate #85; listed on the email-apis hub.

## 2026-10-25 — InboxKit live affiliate

- Added **InboxKit** Google/Microsoft mailbox infrastructure for cold email (`deal-inboxkit-001`) — live affiliate #84; listed on the email-apis hub.

## 2026-10-25 — Postiz live affiliate

- Added **Postiz** open-source social media scheduler with API/MCP (`deal-postiz-001`) — live affiliate #83; listed on the ai-agents hub.

## 2026-10-25 — UpLead live affiliate

- Added **UpLead** B2B contact data and email finder (`deal-uplead-001`) — live affiliate #82; listed on the email-apis hub.

## 2026-10-25 — MailReach live affiliate

- Added **MailReach** email warmup and spam testing (`deal-mailreach-001`) — live affiliate #81; listed on the email-apis hub.

## 2026-10-25 — MailerLite live affiliate

- Added **MailerLite** email marketing with API/MCP sending (`deal-mailerlite-001`) — live affiliate #80; listed on the email-apis hub.

## 2026-10-25 — Thunder Compute live referral

- Added **Thunder Compute** on-demand GPU cloud (`deal-thundercompute-001`) — live affiliate #79; listed on the compute hub.

## 2026-10-25 — SoftShellWeb live affiliate

- Added **SoftShellWeb** KVM VPS / shared / reseller hosting (`deal-softshellweb-001`) — live affiliate #78; listed on the hosting hub.

## 2026-10-25 — Telemetry Tracker live affiliate

- Added **Telemetry Tracker** open-source error tracking / Sentry alternative (`deal-telemetry-tracker-001`) — live affiliate #76; listed on the hosting hub.

## 2026-10-24 — Heyo Email live affiliate

- Added **Heyo Email** cold-email sending platform (`deal-heyo-001`) — live affiliate #75; listed on the email-apis hub.

## 2026-10-24 — MailKite live affiliate

- Added **MailKite** transactional email API with MCP agent inboxes (`deal-mailkite-001`) — live affiliate #74; listed on the email-apis hub.

## 2026-10-24 — SendPulse live affiliate

- Added **SendPulse** SMTP/transactional email and marketing automation (`deal-sendpulse-001`) — live affiliate #73; listed on the email-apis hub.

## 2026-10-24 — WaveSpeedAI live affiliate

- Added **WaveSpeedAI** generative media inference API (`deal-wavespeed-001`) — live affiliate #72; listed on the compute hub.

## 2026-10-24 — GigaGPU live affiliate

- Added **GigaGPU** dedicated bare-metal GPU servers (`deal-gigagpu-001`) — live affiliate #71; listed on the compute hub.

## 2026-10-24 — Uptimewolf live affiliate

- Added **Uptimewolf** uptime/cron/server monitoring with status pages (`deal-uptimewolf-001`) — live affiliate #70; listed on the hosting hub alongside Better Stack.

## 2026-10-24 — Trillet AI live affiliate

- Added **Trillet AI** white-label voice AI agent platform (`deal-trillet-001`) — live affiliate #69; listed on the ai-agents hub.

## 2026-10-24 — BrowserAct live affiliate

- Added **BrowserAct** no-code browser agents for scraping/automation (`deal-browseract-001`) — live affiliate #68; listed on the scraping-unblock hub.

## 2026-10-24 — GetSales live affiliate

- Added **GetSales** multichannel LinkedIn + email outreach automation (`deal-getsales-001`) — live affiliate #67; listed on the email-apis hub.

## 2026-10-24 — Botdog live affiliate

- Added **Botdog** AI LinkedIn outreach automation (`deal-botdog-001`) — live affiliate #66; listed on the email-apis hub alongside the outreach tools.

## 2026-10-24 — Droxy live affiliate

- Added **Droxy** AI chatbot / agent builder (`deal-droxy-001`) — live affiliate #65; listed on the ai-agents hub.

## 2026-10-24 — Millis AI live affiliate

- Added **Millis AI** low-latency voice agents API (`deal-millis-001`) — live affiliate #64; listed on the ai-agents hub.

## 2026-10-24 — ReachInbox live affiliate

- Added **ReachInbox** AI cold-email automation platform (`deal-reachinbox-001`) — live affiliate #63; listed on the email-apis hub.

## 2026-10-24 — Zapmail live affiliate

- Added **Zapmail** Google & Microsoft inbox infrastructure for cold email (`deal-zapmail-001`) — live affiliate #62; listed on the email-apis hub.

## 2026-10-24 — Salesforge (+ Mailforge) live affiliate

- Added **Salesforge** cold-email + AI SDR suite (`deal-salesforge-001`) — live affiliate #61; listed on the email-apis hub.

## 2026-10-24 — FullEnrich live affiliate

- Added **FullEnrich** waterfall contact enrichment / email + phone finder (`deal-fullenrich-001`) — live affiliate #60; listed on the email-apis hub.

## 2026-10-24 — LeadMagic live affiliate

- Added **LeadMagic** B2B enrichment / email finder API (`deal-leadmagic-001`) — live affiliate #59; listed on the email-apis hub.

## 2026-10-24 — Prospeo live affiliate

- Added **Prospeo** email finder / B2B enrichment API (`deal-prospeo-001`) — live affiliate #58; listed on the email-apis hub.

## 2026-10-24 — Unreal Speech live affiliate

- Added **Unreal Speech** text-to-speech API (`deal-unrealspeech-001`) — live affiliate #57; listed on the ai-agents hub alongside voice-agent platforms.

## 2026-10-24 — BuildShip live affiliate

- Added **BuildShip** AI workflow / backend builder (`deal-buildship-001`) — live affiliate #56; listed on the ai-agents hub.

## 2026-10-24 — SiliconFlow China live affiliate

- Added **SiliconFlow China** (siliconflow.cn, Chinese-language site; not siliconflow.com) LLM inference API (`deal-siliconflow-cn-001`) — live affiliate #55; listed on the compute hub.

## 2026-10-24 — Bolna live affiliate

- Added **Bolna** voice AI agents for Indian languages (`deal-bolna-001`) — live affiliate #54; listed on the ai-agents hub.

## 2026-10-24 — Exa live affiliate

- Added **Exa** web search API for AI agents (`deal-exa-001`) — live affiliate #53; listed on the search hub.

## 2026-10-24 — Latenode live affiliate

- Added **Latenode** AI workflow automation / agent platform (`deal-latenode-001`) — live affiliate #52; listed on the ai-agents hub.

## 2026-10-24 — Relay (burner mailboxes) live affiliate

- Added **Relay (burner mailboxes)** cold-outreach mailbox provider at userelay.app (`deal-relay-mailboxes-001`) — live affiliate #51; listed on the email-apis hub. Not affiliated with relay.app.

## 2026-10-24 — Botpress live affiliate; Vapi terms

- Added **Botpress** AI agent builder (`deal-botpress-001`) — live affiliate #50; listed on the ai-agents hub.
- Updated **Vapi** listing notes.

## 2026-10-24 — Vapi live affiliate

- Added **Vapi** voice AI agents API (`deal-vapi-001`) — live affiliate #49; listed on the ai-agents hub.

## 2026-10-24 — Quickchat AI live affiliate

- Added **Quickchat AI** no-code AI agent / chatbot builder (`deal-quickchat-001`) — live affiliate #48; listed on the ai-agents hub.

## 2026-10-23 — AI agents hub + Chipp live affiliate

- New **AI agent platform deals** hub at [`categories/ai-agents/`](https://thelanternworks.com/categories/ai-agents/) for agent builders, chatbot platforms, and general AI agents; **Runable** moved there from templates.
- Added **Chipp** no-code AI agent builder (`deal-chipp-001`) — live affiliate #46; listed on the ai-agents hub.

## 2026-10-23 — Runable live affiliate

- Added **Runable** general-purpose AI agent platform (`deal-runable-001`) — live affiliate #45; listed on the templates hub.

## 2026-10-23 — Undetectable.io live affiliate

- Added **Undetectable.io** antidetect browser with MCP/AI hooks for scraping/unblock (`deal-undetectable-001`) — live affiliate #44; listed on the unblock hubs.

## 2026-10-23 — MoreLogin live affiliate

- Added **MoreLogin** antidetect browser profiles for scraping/unblock (`deal-morelogin-001`) — live affiliate #43; listed on the unblock hubs.

## 2026-10-23 — Incogniton live affiliate

- Added **Incogniton** antidetect browser profiles for scraping/unblock (`deal-incogniton-001`) — live affiliate #42; listed on the unblock hubs.

## 2026-10-23 — AdsPower live affiliate

- Added **AdsPower** antidetect browser profiles for scraping/unblock (`deal-adspower-001`) — live affiliate #41; listed on the unblock hubs.

## 2026-10-23 — EmailListVerify live affiliate

- Added **EmailListVerify** email list verification API (`deal-emaillistverify-001`) — live affiliate #40; listed on the email-apis hub.

## 2026-10-23 — GoLogin live affiliate

- Added **GoLogin** antidetect browser profiles for scraping/unblock (`deal-gologin-001`) — live affiliate #39; listed on the unblock and scraping/unblock hubs.

## 2026-10-23 — Nstbrowser live affiliate

- Added **Nstbrowser** antidetect browser for scraping/unblock (`deal-nstbrowser-001`) — live affiliate #38; listed on the unblock and scraping/unblock hubs.

## 2026-10-23 — Seobility live affiliate

- Added **Seobility** SEO audit & rank tracking (`deal-seobility-001`) — live affiliate #37; new **seo** category + `categories/seo/` hub. Homepage now also renders the proxies section.

## 2026-10-23 — Shifter live affiliate

- Added **Shifter** residential proxies & scraping (`deal-shifter-001`) — live affiliate #36; listed on proxies and scraping/unblock hubs.

## 2026-10-23 — Comparison / gotcha notes on deal pages

- Every `deals/*/index.html` page now has a **Before you redeem** box.
- Durable curated notes live in [`data/deal_gotchas.json`](../data/deal_gotchas.json); `scripts/generate_seo_pages.py` merges them with auto-rules from public feed fields.
- High-value quirks covered: ScraperAPI trial/free trap, Postmark & Firecrawl free twins.

## 2026-10-23 — Freshness badges + affiliates-first ranking

- Deal pages and listing cards show **Updated** dates from feed `updated_at` when present (no invented dates); **New** / **Updated** badges for recent timestamps (~7–14 days).
- Default feed / homepage / hub order set (superseded 2026-10-25 by customer-value ranking).
- This changelog page added to the sitemap and linked from home + Lantern Works.

## 2026-10-23 — Agent-queryable feed filters

- Documented machine-readable filters on the feed `query` object and homepage [#how-agents-query](https://thelanternworks.com/#how-agents-query).
- CLI / skill / MCP sketch: `category`, `affiliate`, `free_tier` / `non_affiliate`, `updated_since`, tags, `agent_only`, `max_price`, real-only default.

## 2026-10-23 — Best-for-X stack guides

- [Best agent scrape & unblock stack](https://thelanternworks.com/guides/agent-scrape-unblock/)
- [Cheap GPU week for agents](https://thelanternworks.com/guides/cheap-gpu-week/)
- [Best agent email & outreach stack](https://thelanternworks.com/guides/agent-email-outreach/)

## 2026-10-23 — ClearBounce affiliate

- Live deal: ClearBounce — email verification API (listing later pulled; URL removed)

## 2026-10-23 — SEO polish (OG / Twitter / JSON-LD)

- Open Graph + Twitter cards on generated pages; homepage Organization / WebSite / CollectionPage JSON-LD.

## 2026-10-23 — Snov.io affiliate

- Live deal: [Snov.io — email finder, verifier & outreach](https://thelanternworks.com/deals/snovio-001/)
- First email-category affiliate on the main board.

## 2026-10-23 — IPFoxy affiliate

- Live deal: [IPFoxy](https://thelanternworks.com/deals/ipfoxy-001/)

## 2026-10-23 — GloryCloud affiliate

- Live deal: [GloryCloud (GoProxy)](https://thelanternworks.com/deals/glorycloud-001/)
