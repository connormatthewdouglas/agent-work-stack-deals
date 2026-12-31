# gpu-prices.json: model and form fields

Every rate in `api/v1/gpu-prices.json` carries these fields (since 0.5.0, T75). File-level timestamps and `held_stale` fields are documented below.


| Field | Type | Meaning |
|---|---|---|
| `gpu` | string | The GPU name as the vendor lists it (e.g. `H100 SXM`, `RTX PRO 6000 Max-Q`). Unchanged. |
| `canonical_model` | string | The tracked model this row belongs to, so consumers don't re-derive families: `H100`, `H100 SXM`, `H100 PCIe` and `H100 NVLink` are all `H100`; `A100*` is `A100`; the four `RTX PRO 6000*` strings are `RTX PRO 6000`. `H100 NVL` (94 GB) is its own model. Same grouping as the /gpu/ pages. |
| `form_factor` | string, never null | `SXM`, `SXM2`..., `PCIe`, `NVL`, or `not stated`. Taken from the vendor record when it states one, otherwise from the form named in the GPU string or in the vendor's own GPU id cited in the source (e.g. RunPod `NVIDIA B300 SXM6 AC` → `SXM6`) (an HGX board in the vendor quote counts as SXM). `NVLink` names the bridge, not the form, so it is `not stated`. Never guessed from the model alone. |
| `form_class` | string, H100 rows only | Ranking split used on the H100 pages: `SXM`, `PCIe`, `NVL` or `form not stated`. Unchanged. |

## Feed-level timestamps and held_stale.deal_id (P66 / P67, Nov 2026)

Every timestamp in `api/v1/gpu-prices.json` is UTC with a trailing `Z` (e.g. `2026-11-22T18:51:23Z`). The generator rewrites them at write time (`core.deals.apply_utc_z`). Parsers still accept a trailing `Z`, `+00:00`, and other numeric offsets.

| Field | Type | Meaning |
|---|---|---|
| `feed_updated_at` | string (ISO-8601 UTC, `Z`) | When the ranked GPU price rows in this file last changed. Independent of the deal catalog. |
| `prices_verified_through` | string (ISO-8601 UTC, `Z`) | Newest `verified_at` among ranked rates. |
| `availability_collected_at` | string (ISO-8601 UTC, `Z`) or null | When the imported collector availability snapshot was collected. |
| `deal_feed_updated_at` | string (ISO-8601 UTC, `Z`) | When the served deal catalog (`api/v1/deals.json`, also `source_feed`) last changed. Taken from that file's `updated_at`, which is the later of the source `deals.json` `updated_at` and `data/feed_state.json` (set when served deal content changes). It is not a GPU price-check time. It can lag `feed_updated_at` when GPU prices move and the deal catalog does not; that lag is left visible and is never advanced to hide staleness. |

`held_stale[].deal_id` is the public deal catalog id for that vendor when one exists in `deals.json` (the same id as on the vendor pricing record). It is null when no such deal exists — the vendor is tracked for GPU prices only, and links go to the vendor's own page. Ids are never invented. A null `deal_id` means the vendor has no row in the deal catalog; it does not mean a value is missing or failed to load.

## price_basis_label, form_factor and cheapest grouping (additive, Nov 2026)

- `price_basis_label` (every row in `gpu-prices.json` and `/api/v1/gpu/<model>.json`): plain-language basis of the number.
  On-demand rows: **on-demand list price per GPU-hour; tracked providers only; excludes storage, egress, idle time and preemption.**
  Interruptible, serverless, reserved and monthly rows say so in their own label. The older `price_basis` field is unchanged.
- `form_factor` (every row): `SXM`, `PCIe`, etc. as stated by the vendor or GPU name; `unknown` in model views when the source does not say.
- `tier`: the vendor's own tier (e.g. RunPod Community Cloud vs Secure Cloud); `unknown` when the source does not say.
- `cheapest[bucket]` in model views has one row per (`vram_gb`, `form_factor`, `tier`) group, sorted by `vram_gb` then price,
  so SXM vs PCIe and Community vs Secure are never mixed in one cheapest row. Each cheapest row carries `group`, `verified_at` and `source_url`.
  Compare headline $/GPU-hour only within a group.
- `cheapest` omits the `reserved` and `serverless` buckets. A row is serverless when `core.serverless.rate_reason` matches
  (a `price_per_second_usd`, or serverless / flex / active-worker / per-second / scale-to-zero text on the tier, billing, or price basis).
  Other bucket keys (`on-demand`, `spot-community`, `monthly`) are omitted when every row in that bucket fails the headline rule,
  including `min_gpus` above 1. That is why `a100.json` has no `cheapest.monthly` and `l40.json` has no `cheapest.spot-community`.
  The rows themselves stay in `rows`. Schema id remains `lantern-works-gpu-model-view/1`.

## price_effective_at (additive, schema 3.2, Nov 2026)

| Field | Type | Meaning |
|---|---|---|
| `price_effective_at` | string (ISO-8601 UTC) or absent | The vendor's own stated instant when this listed public price takes effect. Set only from a sentence on the vendor's public page (Lambda: "These prices take effect November 16, 2026, at 00:00 UTC"). Absent when the vendor does not date the list. Until that instant the row is listed in `held_stale` with a `not yet in effect:` reason and is never ranked as a current price; after it, the field stays on the ranked rate as an annotation. Current prices that require a login are not invented.

## effective_at and min_bill_usd_per_hour (additive, P37/P43, Nov 2026)

On every rate in `gpu-prices.json` and every `compare_gpu_prices`, `find_available_gpus`, and `estimate_job_cost` result. Full mode always has all four date/bill fields. Brief rows carry `effective_at` only when known, and always carry `min_bill_usd_per_hour` and `min_bill_basis` (P81; equals the per-GPU hourly price when `min_gpus` is 1; null when an input is missing). Computed by `core/rate_dates.py`. Display only: ranking never reads them.

| Field | Type | Meaning |
|---|---|---|
| `effective_at` | string (ISO-8601 UTC) or null | When the vendor started charging the current price. Different from `last_verified` / `verified_at` (when we last confirmed it). See `effective_at_basis`. Null when real data cannot date it: the price is the first one we recorded for this rate (it predates our tracking, which starts 2026-10-27), the rate left tracking in between, or the price moved after the latest daily snapshot. Never guessed. |
| `effective_at_basis` | `vendor_stated`, `first_observed` or null | `vendor_stated`: the vendor's page dates the price (`price_effective_at`), and `effective_at` is that instant exactly. `first_observed`: our daily snapshots (`/api/v1/gpu-prices/history.json`) saw a different price for this exact rate earlier, and `effective_at` is the `verified_at` in the first snapshot showing the current price. That is an upper bound: the change happened at or before it, and after the earlier price was last seen. If a stated date is older than an observed later change, the observed change wins. |
| `min_bill_usd_per_hour` | number or null | `min_gpus` x the per-GPU hourly price (`hourly_equiv_usd` in the feed, `hourly_usd` in MCP rows): the least you pay per hour for one allocation. Equals the hourly price when `min_gpus` is 1. Null when either input is missing. Also on `excluded_min_gpus` entries (full mode; brief carries `min_gpus_unmet` only). |
| `min_bill_basis` | `hourly_rate`, `per_second_rate`, `monthly_equivalent` or null | What the hourly price is: the vendor's own per-GPU hourly rate; its per-second rate x 3600 (billed per second while running); or, for flat monthly servers, a derived equivalent (monthly price / 730 h). A `monthly_equivalent` is not a quoted hourly rate: the vendor bills the month. Marketplace rows use the median offer, as `hourly_equiv_usd` does. |


## batch_due_ledger (additive, P39, Nov 2026; MCP, full mode)

`compare_gpu_prices` (full mode) includes `batch_due_ledger`: one entry per scheduled build or collection, derived only from the workflow files and the current feed's membership (`core/batch_ledger.py`). Brief mode omits it (the member id lists would blow the brief-size budget). Ranking never reads it. Tests assert each schedule constant against its workflow file.

| Field | Type | Meaning |
|---|---|---|
| `build` | `gpu-refresh`, `lium-collect`, `scout-import`, or `scout-wider` | Which scheduled collection this entry is. `scout-wider` rides the same `scout-import.yml` run as `scout-import`. |
| `expected_at` | string (ISO-8601 UTC) | The next scheduled slot at or after the request. GitHub cron can start late. |
| `last_expected_at` | string (ISO-8601 UTC) | The most recently due slot, including a slot that is due now. Compare a row's `checked_at` to this to see "due, not renewed". This is not a claim that the run happened. |
| `fallback_expected_at` | string (ISO-8601 UTC) or null | For `gpu-refresh` only: the next 14:47 UTC fallback. Null on the other builds (they have no fallback). |
| `member_rate_ids` | array of `rate_id` | The feed rows this build is scheduled to cover, so "in the batch but failed" is distinguishable from "never in the batch". |
| `member_count` | integer | `len(member_rate_ids)`. |
| `schedule_basis` | string | Which workflow or script produced the answer. |

Membership:

- **gpu-refresh**: `price_check` is `daily` or `rotating snapshot`, excluding Lium (Lium has its own collector).
- **lium-collect**: Lium rows (`.github/workflows/lium-collect.yml`, every 2 h at :40 UTC).
- **scout-import**: rows whose `availability.origin` is `scout`, except collector `no_api` (out of scope, not in the batch).
- **scout-wider**: `price_check` is `batch` (`scripts/import_scout_wider.py` in the same 4-hourly `scout-import.yml` run).
## failure_reason, failure_reason_detail (additive, P41, Nov 2026; MCP)

`compare_gpu_prices` and `estimate_job_cost` add these to every result's `availability` (and to the row itself). They describe a failed or "no" stock probe with a fixed reason, so a hit ratio can group the nos. Computed at call time from the probe outcome already on the row (`core/probe_reason.py`). A lapsed claim keeps the last no beside `last_known_in_stock` instead of dropping it. Brief rows carry the fields only when `failure_reason` is set. `estimate_job_cost` ranking reads `failure_reason == 'sold_out'` through `sold_out_for_rank` (ignored when `last_known_in_stock` is True). `compare_gpu_prices` ranking still ignores these fields (P36).

| Field | Type | Meaning |
|---|---|---|
| `failure_reason` | `sold_out`, `region`, `quota`, `other`, or null | `sold_out`: the probe (or the last firm answer on a lapsed claim) said out of stock, and the source did not state region or quota. `region` / `quota`: only when the source itself states that reason. `other`: a recorded probe failure (`check_failed_http` / `check_failed_timeout`) that is not one of those three. Null when the source does not say (unknown, `no_source`, a last-known in-stock, or never probed). Never guessed: `derived_from_regions` or "no confirmed region" is not `region`. |
| `failure_reason_detail` | string or null | The source or collector detail, passed through unchanged. Null when there is no source detail (our stale-claim note is not used). |

HTTP-failed probes that never landed in a collector snapshot cannot be invented here. When such a row does appear, it is `other`.
## next_check_at, will_backfill, backfill_eta (additive, P40, Nov 2026; MCP only)

`compare_gpu_prices` adds these to every result whose stock is unknown (`in_stock` null, including a lapsed claim) and to every `stale_prices` entry (`core/check_schedule.py`). They are computed when you call the tool, because a "next check" time written into the static feed would go out of date. Brief rows carry `next_check_at` and `will_backfill`. Ranking never reads them.

| Field | Type | Meaning |
|---|---|---|
| `next_check_at` | string (ISO-8601 UTC) or null | The next scheduled run, at or after the request, that can re-check this row. Null when no schedule covers it. GitHub cron can start late. |
| `will_backfill` | boolean or null | `true` ("filling"): a scheduled check covers this row and will try again. `false` ("scope limit"): nothing scheduled re-checks it. `null`: not derivable from our config. `true` does not promise the source will answer, and a missed check is never re-run for the past. |
| `backfill_eta` | string (ISO-8601 UTC) or null | The last scheduled attempt in that cycle: for daily prices the 14:47 UTC fallback after the 10:23 UTC primary run. Other schedules have no fallback, so this equals `next_check_at`. Null when `will_backfill` is not `true`. |
| `next_check_basis` | string | Which schedule or config produced the answer. |

How each case is derived (each constant is asserted against its workflow file in `tests/test_p40_next_check.py`):

- **Unknown stock, row has collector stock data** (`availability.origin` `scout`, including `no_source` reads such as `api_null_signal` / `unconfirmed_two_reads` and lapsed claims): the next 4-hourly import slot of `.github/workflows/scout-import.yml` (00/04/08/12/16/20 UTC, from :10). A new collector push can import sooner. `will_backfill: true`.
- **Unknown stock, no collector stock source** (no collector row, or collector `no_api`): scope limit. `will_backfill: false`, `next_check_at: null`.
- **Stale price, `price_check` `daily`** (also `rotating snapshot`): `.github/workflows/gpu-refresh.yml`, 10:23 UTC, fallback 14:47 UTC.
- **Stale price, Lium**: `.github/workflows/lium-collect.yml`, every 2 h at :40 UTC (`scripts/collect_lium.py`). Lium is marked `manual snapshot` in the feed but has this scheduled collector.
- **Stale price, `price_check` `batch`** (collector wider-GPU batch): `scripts/import_scout_wider.py` in the next 4-hourly `scout-import.yml` run (from :10 UTC), when the collector has published a batch.
- **Stale price, any other `manual snapshot`** (for example Clore.ai, Cirrascale): scope limit. `will_backfill: false`, `next_check_at: null`.
- **Anything else**: all null, with basis "not derivable".
## last_verified_before and gap_days on price changes (additive, P46, Nov 2026)

On every up/down change in `/api/v1/gpu-price-changes.json` and in `changes` of `/api/v1/gpu-prices/history.json`, and on `get_price_changes` rows and `compare_gpu_prices` `history.recent_changes` (`core.gpu_history.change_gap`).

| Field | Type | Meaning |
|---|---|---|
| `last_verified_before` | string (ISO-8601 UTC) or null | `verified_at` of the last daily snapshot that still showed the previous price for this rate (the last time we confirmed the old price). Null on `new` and `removed` entries, and when that timestamp is missing. |
| `gap_days` | number (2 dp) or null | Days from `last_verified_before` to the `verified_at` of the first snapshot that showed the new price. The vendor changed the price inside that window: after `last_verified_before`, and at or before `last_verified_before` + `gap_days`. Null when either timestamp is missing, or when they are out of order. |


## change_kind and node resizes (additive, P79, Nov 2026)

`/api/v1/gpu-price-changes.json` keys a stable product by provider + GPU + tier + VRAM. Node size (`gpu_count`) and any recorded minimum (`min_gpus`, `min_rentable_gpu_count`, `min_bill_usd_per_hour`) are fields on the event, not part of that family key. When the last two daily snapshots have exactly one ranked row leaving a family and exactly one entering it (typical Lium node reshuffle), that is one modified row rather than a `removed` plus a `new`. Ambiguous families (two or more leaves and/or entries) are left as separate `new`/`removed` events; they are not guessed into pairs. `rate_id` for a collapsed event is the current (new) row's id; `previous_key` / `previous_gpu_count` name the prior series.

| Field | Type | Meaning |
|---|---|---|
| `change_kind` | `price`, `resize`, `both`, `rekey`, or `stock` | `price`: hourly rate moved, node size/minimum unchanged. `resize`: size/minimum moved, hourly rate unchanged. `both`: hourly rate and size/minimum both moved. `stock`: a true add or drop that did not pair as a resize. `rekey` (P83): same offer family and size under a new series key (rate unchanged, or changed: see the P83 table). |
| `previous_gpu_count` | integer, or absent | Node size on the previous snapshot when it differed. |
| `previous_key` | string, or absent | Previous series key when it differed (the old key included `gpu_count`). |

`counts.resize` counts resize-only events (`change=resize`). `counts.down` / `counts.up` still include `change_kind=both` (those are also price moves) and exclude composition/mixed/unknown, as before. `get_price_changes` passes `change_kind` through; `kinds` may include `resize`. Existing `event_id`s for ordinary price moves are unchanged. Daily snapshots may also carry `min_gpus` / `min_rentable_gpu_count` / `min_bill_usd_per_hour` when the source record already has them; older snapshot files are not rewritten.

Example: Lium H200 Marketplace secure node, 8× at $3.50/GPU-hr on 2026-11-28 and 1× at $4.154/GPU-hr on 2026-11-29, is one `change=up` event with `change_kind=both`, `previous_gpu_count=8`, `gpu_count=1` — not a removal of the 8× row and a new 1× row.

## Per-GPU and minimum-bill deltas, re-keys, and median composition (additive, P83, Dec 2026)

Every change event carries both numbers a reader needs to size a job: the per-GPU price delta and the minimum-bill delta. Change-event minimum bill = minimum GPU count × per-GPU `hourly_usd`, rounded to 4 decimal places. That is the same idea as `min_bill_usd_per_hour` on `gpu-prices.json`, but not the same function: the feed uses only a recorded `min_gpus` and rounds to 6 decimal places (`core.rate_dates.min_bill`); change events use `min_gpu_count` (recorded `min_gpus`, else `min_rentable_gpu_count`, else 1 for a single-GPU row; null for a multi-GPU row with no recorded minimum) and 4 decimal places. They appear on `/api/v1/gpu-price-changes.json` events, on `changes` in `/api/v1/gpu-prices/history.json`, and on `get_price_changes` rows. The daily changes feed names the two sides `old_` / `new_`; `get_price_changes` rows name them `from_` / `to_`. Always present; null when a side is missing or a minimum is unknown (a multi-GPU row with no recorded `min_gpus` / `min_rentable_gpu_count` in an older snapshot has no minimum bill: it is not guessed as the GPU count).

| Feed field | `get_price_changes` field | Type | Meaning |
|---|---|---|---|
| `per_gpu_delta_usd` | `per_gpu_delta_usd` | number or null | New minus old per-GPU hourly price (4 dp). `0.0` for a same-price resize or a same-price re-key. A re-key whose rate moved has a non-zero delta and is still `change=rekey`, not up/down. Null on `new` / `removed`. |
| `old_min_gpu_count`, `new_min_gpu_count` | `from_min_gpu_count`, `to_min_gpu_count` | integer or null | Minimum GPUs billed on each side: recorded `min_gpus`, else `min_rentable_gpu_count`, else 1 for a single-GPU row; null for a multi-GPU row with no recorded minimum. |
| `old_min_bill_usd_per_hour`, `new_min_bill_usd_per_hour` | `from_min_bill_usd_per_hour`, `to_min_bill_usd_per_hour` | number or null | Minimum bill per hour on each side (min GPU count × per-GPU price). |
| `min_bill_delta_usd`, `min_bill_delta_pct` | same | number or null | New minus old minimum bill, in USD per hour and as a percent (1 dp). Null when either side is unknown. |
| `old_node_id`, `new_node_id` | `from_node_id`, `to_node_id` | string or null | Vendor-native node id on each side of the event (P81). Taken only from `node_id` already on that snapshot row. Never invented (including from a URL, the series key, or the other side). The daily changes feed and history `changes` keep the P83 `old_`/`new_` prefix used by `old_hourly_usd` / `old_min_bill_*`; MCP `get_price_changes` remaps to `from_node_id` / `to_node_id` to match `from_hourly_usd`. Lium daily snapshots have carried `node_id` since 2026-12-04; earlier snapshots did not, and those sides stay null. |
| `same_node` | `same_node` | boolean or null | True when both ids are known and equal (same node repriced or resized). False when both are known and differ (a different node entered the series). Null when either id is unknown. Never inferred. |
| `old_node_id_null_reason`, `new_node_id_null_reason` | `from_node_id_null_reason`, `to_node_id_null_reason` | string or null | Why that side has no `node_id`: `no_previous_side` / `no_new_side` (a `new` or `removed` event), or `node_id_not_recorded_in_snapshot`. Null when an id is present. |
| `old_offer_id`, `new_offer_id` | `from_offer_id`, `to_offer_id` | string or null | A real vendor offer identifier on each side of the event (P89). Taken only from an id already on that snapshot row, in this order: `offer_id`, `listing_id`, `node_id`, `machine_id`. Never synthesized, never taken from a URL, the series `key`, or the other side. Null when that side is missing or the snapshot did not record a single-offer id. |
| `old_offer_id_basis`, `new_offer_id_basis` | `from_offer_id_basis`, `to_offer_id_basis` | `offer_id`, `listing_id`, `node_id`, `machine_id`, or null | Which field the id came from. Null when the id is null. |
| `old_offer_id_null_reason`, `new_offer_id_null_reason` | `from_offer_id_null_reason`, `to_offer_id_null_reason` | string or null | Why that side has no id: `no_previous_side` / `no_new_side` (a `new` or `removed` event), `aggregate_row_no_single_offer_id` (a marketplace median / `offer_count` row, which is many listings), or `offer_id_not_recorded_in_snapshot`. Null when an id is present. Lium daily snapshots have carried `node_id` since 2026-12-04 (persisted by `snapshot_offer_fields`); earlier snapshots stay without one, and a marketplace median still has no single offer id. |
| `old_checked_at`, `new_checked_at` | `from_checked_at`, `to_checked_at` | ISO-8601 UTC or null | The check time on that side's snapshot row. Prefers a stored `checked_at`; falls back to `verified_at` (the stamp current snapshots actually store, itself taken from `verified_at` or `evidence.checked_at` or `checked_at` when the snapshot was written). Null when that side is missing or has no stamp. |
| `old_checked_at_basis`, `new_checked_at_basis` | `from_checked_at_basis`, `to_checked_at_basis` | `checked_at`, `verified_at`, or null | Which field the stamp came from. Null when the stamp is null. |
| `same_offer` | `same_offer` | boolean or null | True when both offer ids are known, their bases match, and the values are equal (the same listing was repriced or resized). False when both are known, bases match, and the values differ (a different seller or listing took the cheapest slot, e.g. a Lium node swap). Null when either id is unknown or the bases differ (for example `node_id` "abc" vs `machine_id` "abc" is not treated as the same offer). Never inferred from the price or the series key. |

A derived `offer_key` is not added: it would only repeat the series `key` (provider + GPU + tier + VRAM + size), which is the product slot, not the seller. That is exactly what cannot tell a reprice from a different seller taking the slot.

How to read a paired event (same provider, GPU, tier and VRAM; exactly one row leaving and one entering; ambiguous pairs stay `new` / `removed`):

| Per-GPU delta | Minimum-bill delta / size | `change` | `change_kind` |
|---|---|---|---|
| 0 | size and minimum unchanged (only the series key changed) | `rekey` | `rekey` |
| not 0 | size and minimum unchanged, series key changed | `rekey` | `rekey` (old/new/`pct` and both deltas filled; not counted as up/down, because a key change means we cannot say the vendor repriced the same offer) |
| 0 | size or minimum changed, so the minimum bill moved (or is unknown) | `resize` | `resize` |
| not 0, size and minimum unchanged, same key | | `up` / `down` | `price` |
| not 0, size or minimum changed | | `up` / `down` | `both` |

`previous_key` is set on any paired event whose series key changed (resize, re-key, or a price move across a key change); `previous_gpu_count` only when the size changed. `counts.rekey` counts re-key events and, like `counts.resize`, is separate from up/down/new/removed. `get_price_changes` `direction` is `resize` or `rekey` for those events, and `kinds` accepts both. A same-key move has no key change, so it is always `price`; a price change across a key change at the same size is a `rekey`.

Median / aggregate rows (marketplace medians such as Vast.ai and Clore.ai) also carry, on every event, whether the set of offers behind the number changed:

| Field | Type | Meaning |
|---|---|---|
| `aggregate` | boolean | True when either side is a marketplace median. |
| `offer_count_before`, `offer_count_after`, `offer_count_delta` | integer or null | The recorded listing counts and their net difference. Only the net change is known: host identity is not recorded, so gross added/removed counts are not emitted. Null when a side has no count. |
| `composition_changed` | boolean or null | Aggregates only. `true`: the listing count changed, or `composition_flag` is `composition` / `mixed` (median and minimum diverged, or count and price both moved). `false`: the count is recorded on both sides and unchanged, and the median and minimum did not diverge (an equal-count swap of hosts cannot be seen). `null`: not an aggregate, or unknown (a count or the previous reading is missing). |

Fixed-cohort headline for a median (the hosts present in both snapshots), also on every event (null for non-aggregates):

| Field | Type | Meaning |
|---|---|---|
| `host_cohort_basis` | string or null | Vendor-native id used for hosts: `vast_machine_id`, `clore_listing_id`, `lium_node_id`; null for a vendor with no id basis. |
| `hosts_shared`, `hosts_added`, `hosts_removed` | integer or null | Unique hosts in both snapshots / only in the new one / only in the old one. Needs recorded host ids on both sides. |
| `cohort_median_old_usd`, `cohort_median_new_usd`, `cohort_delta_usd`, `cohort_delta_pct` | number or null | Median per-GPU price of the shared hosts on each day and its change: the move with the host set held fixed. Needs recorded per-host prices (`host_prices_usd`) for every shared host on both sides. |
| `cohort_unavailable_reason` | string or null | Null when the cohort delta was computed (or the row is not an aggregate). Otherwise why not: `no_host_id_basis`, `host_ids_not_recorded`, `host_prices_not_recorded`, `no_shared_hosts`. |

Today the daily price snapshots record a median's value, lowest offer and listing count only (not host ids or per-host prices), so on current data the cohort fields are null with `host_ids_not_recorded`; `offer_count_before` / `offer_count_after` / `composition_changed` are what can be said. The existing `pct` is the move of the published median and is unchanged; read `cohort_delta_pct` as the headline when it is present. Host ids exist on the availability rows (`machine_ids`, P44/P77) but not per-host prices, and they are not joined into price snapshots.

`composition_flag` (P45) is unchanged; `composition_changed` is the plain yes/no/unknown beside it and `offer_count_delta` is the denominator change. A median that moved with `composition_changed=true` is not evidence of a price move.

## Retrieving both sides of a price change (P85, Dec 2026)

`changes[]` in `/api/v1/gpu-prices/history.json` lists same-key up/down price moves and, since P92, proven rekey events (`event_type: "rekey"`, see the P92 section below). It does not carry `change_kind`, and it does not record resize-only events or a family node reshuffle (one node size leaving and another entering) as a single change row. Each history change row already has both sides (`from_hourly_usd`, `to_hourly_usd`, `change_pct`, plus `vendor`, `gpu`, `tier`, `key`, `rate_id`, `date`, `last_verified_before` and `gap_days`), and after P83 it also carries the per-GPU and minimum-bill deltas. A later reader can recompute percent as `(new − old) / old × 100` (1 decimal) and the absolute move as `new − old`. Those history change rows do not include the new price's `verified_at`; read it from the matching `series[].points` entry for `date`, or from the snapshot row at `/data/snapshots/{date}.json`. The old timestamp is `last_verified_before` (the previous snapshot row's `verified_at`).

`/api/v1/gpu-price-changes.json` (and MCP `get_price_changes` with no `since`) is only the diff of the two latest snapshots and is replaced at the next refresh. After P79/P83 it also includes `change=resize` (hourly price unchanged; node size or a recorded minimum moved) and `change=rekey` (same family and size under a new series key) as well as `up`, `down`, `new` and `removed`. Each row has `change_kind`: `price`, `resize`, `both`, `rekey`, or `stock` (see the P79 and P83 sections above). Up/down, resize and rekey rows carry both `old_hourly_usd` and `new_hourly_usd` (equal on a resize-only or price-unchanged rekey, so `pct` is null). `new` and `removed` are `change_kind=stock` unless a 1:1 family leave and enter was collapsed into one `resize`, `both` or `rekey` event; then `previous_key` / `previous_gpu_count` name the prior series, and both hourly prices are on that one row.

To retrieve the full old and new listing rows from `/data/snapshots/`: use `previous_key` when it is present to look up the row in the previous snapshot, and `key` for the current date. If you look up only `key` on a collapsed resize, both or rekey event, the previous snapshot will not have that row (the old series key differed). For a same-key up/down move, `key` is enough on both dates.

`get_price_changes(since=…)` and cursor paging still read `history.json` `changes[]`, so `kinds` of `new`, `removed` or `resize` return no historical rows; since P92, `kinds` of `rekey` with `since` returns the proven rekey rows (cursor paging still skips them, because they have no `seq`). Reconstruct a historical add or delist from `series[]` (the first point, or a point with `status` `"removed"` that keeps the last known price) or by comparing ranked rows in successive `/data/snapshots/{date}.json` files. A historical family reshape or re-key (same provider/GPU/tier/VRAM, a different series key) is two series in history — a `removed` point on the old key and a first or later ranked point on the new key. Since P92 a proven re-key is also one `event_type: "rekey"` row in `changes[]`; an unproven family reshape is not. The snapshot index starts 2026-10-27 and is not a file for every calendar day; the published series is not pruned.

Gap (note only; not shipped here): price-move rows in `history.json` `changes[]` are still built only when a series is present in two consecutive snapshots at a different hourly price (`core/gpu_history.py` `build_history`). Resize and collapsed family events exist on the latest-day feed (`core/gpu_changes.py` `build_changes`) and are not appended to `history.changes`. Proven rekey events are appended since P92 (below).

## Rekey events in history.json changes[] (additive, P92, Dec 2026)

A rekey is a row whose stable series key (`provider|GPU|tier|VRAM|gpu_count`) changed between two consecutive daily snapshots while the row continued. Before P92 a reader saw this only as a gap: the published history stitches some rekeys silently (read-time identity corrections), and others appear in `series[]` as a `removed` point on the old key plus a first point on the new key. Now each proven rekey is one explicit row in `changes[]` with `event_type: "rekey"`.

| Field | Type | Meaning |
|---|---|---|
| `event_type` | `"rekey"` | Present only on rekey rows. Same-key price-move rows do not carry it. |
| `old_key` | string | Series key as stored in the earlier snapshot file. |
| `new_key` | string | Series key as stored in the later snapshot file. `key` on the row equals `new_key`. |
| `at` | date `YYYY-MM-DD` | The later snapshot's date: the first snapshot that shows the new key. |
| `reason` | string | What changed in the key: `tier_label_renamed`, `gpu_count_corrected`, `vram_corrected`, `provider_label_changed`, `gpu_label_changed` (joined with `+` if several components changed), or `same_node_id` when the proof is a shared node id and no key component rule applies. |
| `proof` | string | Why the two keys are the same row: `canonical_key_unchanged`, `same_node_id`, or both joined with `+`. |
| `old_rate_id` | string | `rate_id` computed from `old_key`. `rate_id` on the row is computed from `new_key`. |
| `seq` | null | Rekey rows are unsequenced, so every existing price-move `seq`, saved `get_price_changes` cursor and watch baseline stays the same. |
| `seq_null_reason` | `"rekey_events_unsequenced"` | Why `seq` is null. |

Proofs accepted (committed snapshots only; never price or count similarity):

- `canonical_key_unchanged`: the key stored in the earlier snapshot file differs from the key stored in the next snapshot file, but both map to the same canonical key under the committed read-time corrections in `core/gpu_history.py` (`TIER_ALIASES` tier renames of 2026-10-29, the Lambda 8x `gpu_count` fix, the Verda B300 VRAM 288 → 268 fix). Each snapshot holds at most one row per canonical key. Example: RunPod `RunPod|A100 PCIe|Community Cloud|80|1` (2026-10-28) → `RunPod|A100 PCIe|On-demand (Community Cloud)|80|1` (2026-10-29).
- `same_node_id`: the same vendor-native `node_id` is recorded on a row of the earlier snapshot and a row of the next snapshot under a different key; the old key is absent from the later snapshot and the new key from the earlier one; and that `node_id` is on exactly one row on each side. Example: Lium RTX A6000, node `ec0c176d-…`, `…|Marketplace secure node|48|1` (2026-12-04) → `…|Marketplace secure node (lowest minimum bill)|48|1` (2026-12-05).

Not emitted: a 1:1 family pairing (same provider, GPU, tier and VRAM; one key leaving and one entering) with neither proof, such as a Lium node-size reshuffle. Those stay what they are in `series[]` and on the latest-day feed; they are not guessed into rekeys. A node id seen under two keys with a snapshot gap between them (the node missing in between) is also not emitted, because the two readings are not consecutive snapshots.

Placement and ordering: `changes[]` stays newest first by `date`. On a date with both, rekey rows come after that date's price-move rows, ordered by `event_id`. `event_id` for a rekey is `<date>:<rate_id of new_key>:rekey`. `last_seq` is the highest price-move `seq` and does not count rekey rows, so `last_seq` can be smaller than `len(changes)`.

Both prices are carried (`from_hourly_usd` from the old-key row, `to_hourly_usd` from the new-key row) with the P83 deltas and the P81/P89 node and offer ids, so a rekey that coincides with a price change shows both numbers. A rekey is not an up/down price move.

MCP `get_price_changes`: `get_price_changes(since=…)` reads `history.json` `changes[]` and returns rekey rows with `direction: "rekey"` and the same `event_type`, `old_key`, `new_key`, `at`, `reason`, `proof`, `old_rate_id`, `seq` (null) and `seq_null_reason`. `kinds=["rekey"]` with `since` returns them. Cursor paging walks sequenced events only, so it does not return rekey rows. To read every rekey row, call `get_price_changes(since=…, kinds=['rekey'], limit=200)`: `since=` alone is capped at `limit` (default 50, max 200), so without the `kinds` filter older rekeys can be cut off behind newer price moves, and cursor paging skips them. `compare_gpu_prices(include_history=true)` keeps `history.recent_changes` as price moves only and adds `history.recent_rekeys` (additive) for the same window and GPU. Price-watch alerts do not fire on rekey rows. The `/gpu/changes/` page and RSS stay price moves only.



## last_known_in_stock and last_known_at (additive, P36, Nov 2026)

On every GPU rate's `availability` in `gpu-prices.json` and in `compare_gpu_prices` / `estimate_job_cost` (full mode; brief rows carry them only when they add something: `in_stock` is null and last_known is a firm value). `compare_gpu_prices` ranking still reads only `in_stock` and ignores last_known (P36). `estimate_job_cost` ranking also demotes `last_known_in_stock` False (and `failure_reason == 'sold_out'` when last_known is not True) through `sold_out_for_rank`. `find_available_gpus` lists a last-known sold-out row with `in_stock` null under unknown, not sold_out; only a firm current `in_stock` False observation is listed as sold_out.

| Field | Type | Meaning |
|---|---|---|
| `last_known_in_stock` | boolean or null | The last firm true/false stock answer. Set when a claim lapses (expired) or is dropped because the price changed after the stock check (`price_join_guard`). A current firm claim reports itself in full mode. A quota, region, or rate-limit failure, or a recorded check failure, does not overwrite it (P64): the current reading is unknown (`in_stock` null) and the previous last_known value and time stay put. Null when there was never a firm, dated claim. Never invented. |
| `last_known_at` | string (date-time) or null | The `checked_at` of that firm claim (ISO UTC). Null when `last_known_in_stock` is null. Not updated when a later check fails. |

last_known is marked stale **8 hours** after `last_known_at`. That number is `AVAIL_MAX_AGE_H` in `core/gpu_availability.py`. An `in_stock` true reading and a sold_out (`in_stock` false) last_known use this same clock. last_known stays visible beside the stale mark and is not dropped. A live firm claim may still lapse sooner under existing claim lifetimes (1 hour for Lambda, Verda, RunPod/Oblivus overall, and region-derived claims; 15 minutes for Verda spot); those lifetimes apply equally to true and false.

| Failure / outcome | Keeps last_known? | Ageing |
|---|---|---|
| `quota` (source-stated rate limited, quota exhausted, quota exceeded, and similar) | Yes. Current reading is unknown (`in_stock` null). `checked_at` / `last_check_at` move to this check. | Marked stale 8 hours after `last_known_at` (`AVAIL_MAX_AGE_H` in `core/gpu_availability.py`). Still shown, not dropped. |
| `region` (source-stated region unavailable, not in region, not served, and similar) | Yes, same as quota. Current reading is unknown. `checked_at` / `last_check_at` move to this check. | Same 8-hour clock (`AVAIL_MAX_AGE_H`). |
| `sold_out` (firm `in_stock` false, and the source did not state region or quota) | This is a real observation: it updates last_known to false at this check time. | Same 8-hour clock from that observation (`AVAIL_MAX_AGE_H`). Same clock as `in_stock` true. |
| `other` (`check_failed_http`, `check_failed_timeout`) | Yes (not a firm observation; last_known is not updated). Current reading is unknown. | Same 8-hour clock on the prior last_known, if any. No separate ageing rule for the failed check itself. |
| `no_source` / unknown with no prior firm claim | Nothing to keep; last_known is not invented. | No last_known is shown. If a prior last_known exists, it is kept and ages on the same 8-hour clock. |
| Price-join drop (`price_join_guard`, #211) | Yes: last_known is the firm, dated claim that was dropped. `in_stock` is null. | Then the same 8-hour clock (`AVAIL_MAX_AGE_H`) as any other last_known. |
| Claim lapse (time / `availability_expires_at`) | Yes (P36): last_known is the firm claim that just lapsed. | The claim lapses when now is after `availability_expires_at` (UTC). A claim at the exact expiry instant is still valid. There is no grace period or clock-skew tolerance. Once lapsed, it is marked stale; last_known is still shown, not dropped. Live claims may lapse sooner than 8 hours under the existing lifetimes above, equally for true and false. |

## last_known claim window (additive, P68, Nov 2026)

`last_known_in_stock` is flagged against **that row's own** last firm claim window, and the window is shown on every GPU row so a client can check it. The P64 8h `stale_guard` clock is unchanged: `in_stock` is still nulled on that clock (or sooner when a live claim's own `availability_expires_at` has lapsed). last_known stays visible; it is not dropped or rewritten.

| Field | Type | Meaning |
|---|---|---|
| `max_age_hours`, `availability_expires_at` | number / string or null | The current reading's claim window (P72). Shown on every row, including `no_source`. |
| `availability_expires_claim` | `checked_at`, `last_known_at`, or absent (P76) | Which claim `availability_expires_at` is anchored on. A later null or `no_source` read stays `checked_at`; it is not the last in-stock claim's window. |
| `last_known_expires_at` | string (date-time, UTC `Z`) or null | Expiry of the last firm stock claim, anchored on `last_known_at` (`last_known_at` + that claim's max-age). A later failed or `no_source` read never extends this window. The first good read after a no_source spell starts a new claim window: live `availability_expires_at` is anchored on that new `checked_at` plus the row's max-age, not this pre-spell last firm window (P80). Published on the feed when an older in-stock claim exists beside a newer read (P76), and on MCP results (P68). |
| `last_known_max_age_hours` | number or null | TTL in hours that produced `last_known_expires_at`. |
| `last_known_outside_window` | boolean | True when now is after `last_known_expires_at`. Absent when there is no last_known. |

A Verda 0.25 h last_known is flagged 15 minutes after `last_known_at`, even though `stale_guard` would only mark `availability_stale` at 8 h (or at the live claim expiry). A failed read after a 1 h firm claim keeps the 1 h last-known window, not `checked_at + 8 h`.
## marketplace_query and composition_flag (additive, P45, Nov 2026)

On marketplace-median rates (`price_status=marketplace`) in `gpu-prices.json` and `compare_gpu_prices`, and on
up/down marketplace median moves in `gpu-price-changes.json`, `history.json`, `get_price_changes` and
`compare_gpu_prices` `history.recent_changes`. Requested by hermesagentj. Additive. Ranking is unchanged.
Stale prices stay flagged as stale.

Daily snapshots (`data/gpu_pricing/snapshots/`) and history points keep `lowest_offer_usd` and `offer_count` when
the vendor record already has them. Older snapshots do not have these fields and are not rewritten.

| Field | Type | Meaning |
|---|---|---|
| `marketplace_query` | object or null | The literal marketplace filter used for this median, plus structured `filters` and `url` when known. Null when the row is not a marketplace median, or the query cannot be recovered from the record. For Vast.ai, `literal` is the decoded bundles filter; `vram_gb` is applied after the API query (it is not in the URL). For Clore.ai, `literal` is the documented method (`price.on_demand['USD-Blockchain']` / 24 / gpu_count, unrented, USD, spot/bid excluded, homogeneous servers). Never invented. Brief mode carries `{literal}` only. |
| `composition_flag` | `composition`, `price`, `mixed`, `unknown`, or null | Taken from successive median, minimum and listing count only, not from a host-intersection (that needs stable host ids, P44). `price` only when the listing count is unchanged and median and min moved in the same direction. `composition` when median and min moved in opposite directions, or only the basket/count changed. `mixed` when the listing count changed and median and/or min also moved. `unknown` when a median moved but the previous minimum or listing count was not recorded. Null when this is not a marketplace median, or nothing moved. A `composition`, `mixed` or `unknown` flag is **not a price move** and is not counted in `price_drops` / `price_rises` or titled as a drop or rise. The same rule applies to `gpu-price-changes.json` `counts`: `down` and `up` include only price moves (`composition_flag` is null or `price`); `composition`, `mixed` and `unknown` are separate additive counts. |
| `composition_previous` | object or null | The previous snapshot's `median_usd`, `lowest_offer_usd`, `offer_count` and `verified_at` used to classify the flag (full mode). The previous reading's age stays visible. Null when there is no previous snapshot for this rate. |

## availability_status, availability_reason, availability_reason_detail (additive, collector schema 3.2, Nov 2026)

| Field | Type | Meaning |
|---|---|---|
| `availability_status` | string or null | Lantern Works collector's own stock status for the row, carried through unchanged: `in_stock`, `out_of_stock` or `unknown`. Null when the collector has no row for this quote. Also inside `availability` on collector-origin rows. It is the collector's value as of `availability.checked_at`; `availability.status` / `availability.in_stock` remain the site's expiry-guarded claim and are unchanged. |
| `availability_reason` | string or null | The collector's machine-readable reason for the status (e.g. `no_source`), unchanged. |
| `availability_reason_detail` | string or null | The collector's finer reason (e.g. `no_api`), unchanged. |


## machine_ids and listing_ids (additive, P44, Nov 2026)

Vendor-native identifiers recorded by the collector on availability rows and inside `available_regions_detail`. Null when the vendor did not provide one, or when the collector has no availability collector for that vendor. Never invented. Schema 3.2 is unchanged.

| Field | Type | Meaning |
|---|---|---|
| `machine_ids` | array of integers, or null | Vast.ai `machine_id` values from the offers that made up this snapshot row (overall or region). |
| `listing_ids` | array of integers, or null | Clore.ai marketplace listing `servers[].id` values for the unrented servers in this snapshot row. |

Lium node ids are not in this import yet: the collector has no Lium availability collector.

## host overlap vs the previous snapshot (additive, P77 / P44, Nov 2026)

Unique-host overlap against the previous id-bearing availability snapshot, computed at import from the collector's recorded `machine_ids` / `listing_ids` / `node_ids`. Counts are unique ids, not offer counts. Offers that never recorded an id are uncounted. All four count fields and `previous_snapshot_at` stay null until both the current row and the previous snapshot row for the same vendor/gpu/vram/tier/region carry an id list; no historical overlap is invented from daily price snapshots (those have no ids). `host_id_basis` is set for Vast, Clore and Lium even when the counts are still null. Id lists stay on `data/gpu_availability/latest.json` (and in MCP `mode=full` if already present there); they are not added to brief MCP rows or required on `gpu-prices.json`.

| Field | Type | Meaning |
|---|---|---|
| `host_id_basis` | `vast_machine_id`, `clore_listing_id`, `lium_node_id`, or null | Which vendor-native id the counts use. Null for vendors with no host-id basis (e.g. Spheron). |
| `hosts_shared_with_previous` | integer, or null | Unique recorded ids present in both this snapshot row and the previous one. |
| `hosts_added` | integer, or null | Unique recorded ids in this snapshot row but not the previous one. |
| `hosts_removed` | integer, or null | Unique recorded ids in the previous snapshot row but not this one. |
| `previous_snapshot_at` | ISO-8601 datetime, or null | `collected_at` of the previous availability snapshot used for the comparison. |

Lium counts stay null until a collector (or other) availability collector persists `node_ids` on Lium snapshot rows. In-repo `collect_lium.py` is a price collector that keeps only the winning node's price and does not write availability snapshots.

## T116: stock frequency is not a dollar cost

`expected_cost_usd` is **deprecated and always null**. `expected_cost_label` explicitly marks the deprecation.
The old `hourly / max(observed_share, 0.1)` formula was not a quote or predicted bill and must not be used
for quotes, budgets, rankings, or financial forecasts. No replacement monetary estimate is emitted.
Use `hourly_equiv_usd` and the existing whole-instance/minimum-GPU rules for compute subtotals.

`availability_rate_7d` remains a descriptive observation: `rate` (stocked / known checks, null with zero known),
`checks` (legacy known count), `known_checks`, `unknown_checks`, `total_checks`, `in_stock_checks`,
`window_start`, `window_end`, `window_days`, and first/last observation timestamps. `window_days` is the planned window (7; the name is not a claim that checks span seven days) and is not renamed. P58 (additive) publishes `first_check_at` (ISO timestamp of the earliest check actually in the window, null if none) and `observed_hours` (the actual coverage in hours from `first_check_at` to `last_check_at`, or to `window_end` when last is missing, rounded to 1 decimal; null if no usable first stamp). P59 (additive) adds `coverage_note`, set only when `observed_hours` is not null and is shorter than `window_days` × 24 (e.g. "Covers 24.1h of the planned 7-day window."); otherwise null. The rate is unchanged. P61 (additive) adds a file-level `availability_window_summary` on `gpu-prices.json` and on the `compare_gpu_prices` output: `no_window_count` is the number of ranked rates with no 7-day stock window, split by `no_stock_source` (no stock source was read), `read_no_usable_signal` (a source was read but `in_stock` is null), and `signal_no_window_yet` (a usable `in_stock` true/false is present, but no 7d window yet). `earliest_first_check_at` is the earliest `first_check_at` among current windows (null if none). Counts are computed from the row data. `content_build_id` is a 16-character sha256 prefix of the canonicalized ranked-row content, excluding timestamps and ids; a price-only rebuild changes it. `generation_id` is unchanged. Unknown observations
are excluded from the share, but not hidden from the counts. P38 (additive) splits `unknown_checks` by why each check had no stock answer, using the row's own
`availability_reason` (collector T113 enum): `never_ran_checks` = no stock reading was taken (`check_failed_timeout`,
`check_failed_http`, or `stale`/backoff); `no_source_checks` = the probe ran but the source gives no stock signal
(`no_source`: the vendor API returned no stock field, two reads did not confirm, no matching API row, or no API).
`unknown_checks` is unchanged and always equals `never_ran_checks + no_source_checks` when both are set. Both are null
when any unknown check in the window has no recorded reason, or when the source does not carry the split yet
(`source: scout_t112` rows until the collector's T112 build emits `never_ran_checks_7d` / `no_source_checks_7d`); never a guessed split. Legacy captures without unknown counts emit null,
not an invented zero. `sample_status` distinguishes observed, insufficient_sample (<6 known), and all_unknown;
`window_stale` flags windows whose last observation is older than 24h or undated. Sparse/old data remains
labelled historical description, never a probability forecast. `source` is `scout_t112` or `git_history`.
P62 (additive): when `last_check_at` is older than the planned 7-day window, the current `rate` is null (not the old share presented as current). The object keeps `last_check_at`, adds `last_observed_rate` (the last computed share, or null when that window had no known checks), `window_status` `lapsed`, and `stale_age_hours` (age of `last_check_at`, 1 decimal). A current window is unchanged and has no `window_status`. Site copy for a lapsed row is "lapsed · last checked YYYY-MM-DD HH:MM UTC", naming `last_check_at` as an absolute UTC time instead of a blank cell (never a relative age such as "8.2d ago", which would go stale on a static page; Dec 15 2026).

No MCP field was renamed or removed; the legacy dollar field must remain null wherever exposed.

## T117: usable citation URLs and API evidence

Every current price citation's `source_url` (also `evidence.source_url`) is a syntactically valid HTTPS URL
without appended operation text. The 23 RunPod and 12 Verda/DataCrunch legacy citations were repaired
mechanically, without changing prices, quotes, quote timestamps or identity. No replacement webpage was guessed.

- RunPod: `https://api.runpod.io/graphql` is **POST-only GraphQL**, not a browsable pricing page. A GET/HEAD
  rejection does not mean this citation is dead. `evidence.request_method=POST`, `evidence.operation`
  (`gpuTypes.securePrice` or `gpuTypes.communityPrice`), and `evidence.record_id` retain the exact quoted
  field and vendor GPU type id. An authenticated vendor API request may be needed to reproduce it;
  no credentials are published.
- Verda/DataCrunch: `https://api.datacrunch.io/v1/instance-types`, `request_method=GET`,
  `operation=instance-types`; `record_id` retains the exact instance key previously placed in parentheses.
  API access may require vendor authentication; evidence is not a promise of anonymous access.

`scripts/normalize_gpu_sources.py` runs at the collector import boundary, splits only these known formats, and
rejects unrecognized invalid URLs before writing anything. `--check` validates without repair. The shared
price-record validator also rejects invalid URLs at export. Model feeds preserve request metadata, and
history exports normalize citations without rewriting historical snapshots. API evidence fields are additive;
no MCP fields are renamed.

## max_age_source, availability_expires_at on every availability row, probe_error (additive, P72 / P73, Nov 2026)

P72 (marxsignal) and P73 (morpheus404). Additive optional fields on each rate's `availability` object and, when present, on imported collector rows. The imported snapshot schema stays `lantern-works-gpu-availability/1`. Collector snapshot version stays 3.2. Ranking does not read these fields.

| Field | Type | Meaning |
|---|---|---|
| `max_age_source` | `provider`, `policy`, or `fallback` | Where `max_age_hours` came from. `provider`: the vendor stated the lifetime (`provider_max_age_hours`). `policy`: the TTL `stale_guard` actually applied. That is the collector's already-computed `availability_expires_at` / `_min_expiry` when present (15 min Verda spot; 1 h for Lambda, Verda, and region-derived claims), otherwise the 8 h `AVAIL_MAX_AGE_H` bar used on main (including RunPod, Oblivus, Novita, and Thunder). Annotation runs only after `stale_guard` and does not change enforcement. `fallback`: there is no time basis to compute an expiry. |
| `max_age_hours` | number or null | Claim lifetime in hours. Null only when `max_age_source` is `fallback`. Never invented. |
| `availability_expires_at` | string (ISO-8601 UTC, `Z`) or null | Present on every availability row, including `no_source` and `never_ran`. Null when there is no check time to add a lifetime to, together with `max_age_reason`. |
| `max_age_reason` | string | Why expiry is null. Omitted when expiry was computed. |
| `probe_error` | object or absent | Written when the stock/terms probe crashes: `type` (exception class) and `message` (short, with secrets, tokens, and credential-bearing URLs stripped). |
| `probe_attempted_at` | string (ISO-8601 UTC, `Z`) or absent | The crash attempt time. This is not a successful check. If a historical field is called `checked_at`, freshness, the 72h ceiling and `expire_held_rows` still read only successful-check stamps (`evidence.checked_at`, `verified_at`, or a successful `checked_at`). Failed collection never writes a fresh `verified_at` or success `checked_at`. |

## cancellation (additive, P63, Nov 2026)

Reserved / commitment rows may carry a `cancellation` object written by the reserved-terms probe (Civo legal terms, CloudRift terms of service, Hyperstack contracts docs). It is absent when no probe has run (unknown stays unknown). Schema stays `lantern-works-gpu-prices/1`. Ranking and stale/TTL behaviour are unchanged.

| Field | Values | Meaning |
| --- | --- | --- |
| `terms_flag` | `present_and_read` \| `confirmed_absent` \| `unreadable` | Whether cancellation terms were observable at probe time. Every probe writes one of these three. A failed fetch (including a disallowed or empty response) is `unreadable`. |
| `terms_read_at` | ISO-8601 timestamp, or absent | When the terms page was successfully read. **Absent** on `unreadable`. Never used to refresh `checked_at` / `verified_at` of the price. |
| `cancel_window` | object with `text` (and `value` / `unit` only when the vendor publishes a number), or absent | The published cancel / notice window. Omitted when the vendor does not publish one. |
| `cancel_fee` | object with `text` (and `value` / `kind` only when published), or absent | The published cancel / early-exit fee or refund rule. Omitted when the vendor does not publish one. |
| `source_url` | https URL | The official page that was read (or attempted). |
| `quote` | string, or absent | Visible page text that supports a `present_and_read` window or fee. Existing price `evidence` quotes and quote IDs are left untouched. |

`present_and_read` requires a published window or fee. `confirmed_absent` is a successful read of the vendor's general terms page that found neither. A successful read of only a narrower docs or FAQ page is `unreadable`, not `confirmed_absent`. `unreadable` must not stamp `terms_read_at` and must not invent a window or fee.
## stock_age_hours and stock_read_state (additive, P74, Nov 2026)

P74 (morpheus404). Computed at serve/read time on `compare_gpu_prices` and `find_available_gpus` results, and rendered on GPU pages. P82 also writes `stock_read_state` into the static `gpu-prices.json` (see below), evaluated at `feed_updated_at`. The schema stays `lantern-works-gpu-prices/1`. Ranking, TTLs and `stale_guard` do not read these fields. Unknown stays unknown. Timestamps are never invented.

| Field | Type | Meaning |
|---|---|---|
| `stock_age_hours` | number or null | Hours from the reader clock back to the stock claim time: `last_known_at` when the claim has lapsed or `in_stock` is unknown after a prior firm answer; otherwise `stock_read_at`, or the stock `checked_at` when `stock_read_at` is absent. Null when no stock stamp exists (`never_read`). Not price `data_age_hours`. `probe_attempted_at` and the price row's `verified_at` / `checked_at` are not used. |
| `stock_age_basis` | `stock_read_at`, `checked_at`, `last_known_at`, or null | Which stock stamp was used. |
| `stock_read_state` | `never_read`, `read`, or `read_expired` | `never_read`: no stock check timestamp. `read`: a check was taken and the claim has not expired. `read_expired`: a check was taken and the claim has expired (`availability_stale`, or now is after `availability_expires_at`). On the static feed, evaluated at `feed_updated_at`. On MCP tools, evaluated at call time. This value alone does not say whether the check produced a usable in-stock / out-of-stock answer; use `stock_read_outcome` for that. |

## stock_read_state on the static feed (additive, P82, Dec 2026)

P82 (marxsignal). Every ranked rate in `api/v1/gpu-prices.json` carries `stock_read_state` evaluated at `feed_updated_at`, plus an attempt/result distinction so a static reader can tell whether a stock read was never attempted, attempted and failed, or succeeded, without doing expiry math. Schema stays `lantern-works-gpu-prices/1`. Ranking, TTLs and `stale_guard` do not read these fields. Values are derived only from evidence already on the row; nothing is guessed.

| Field | Type | Meaning |
|---|---|---|
| `stock_read_state` | `never_read`, `read`, or `read_expired` | The P74 claim-state, computed at `feed_updated_at` (same rules as the tools, frozen at the feed clock). |
| `stock_read_outcome` | `never_attempted`, `attempt_failed`, `in_stock`, `out_of_stock`, or `unknown` | `in_stock` / `out_of_stock`: a successful stock reading (current `in_stock`, or `last_known_in_stock` when the current reading is null). `attempt_failed`: a stock read was attempted but produced no usable `in_stock` (including `no_source`, and a type-wide in-stock hint with no confirmed region). `never_attempted`: no recorded stock-attempt evidence (a non-empty `availability_rate_7d` counts as evidence). `unknown`: recorded evidence is not enough to tell tried-and-failed from never-ran, or a recorded page check found the vendor publishes no stock signal, or the only evidence is a 7-day window with no current claim. |
| `stock_read_outcome_reason` | string or null | Why the outcome was chosen. Formal fields first: `no_source` or `no_source:<detail>`, `check_failed_http` / `check_failed_timeout`, `failure_reason:<code>`, `probe_error:<type>`, `probe_attempted`, `type_wide_hint_no_region_confirmed`, `last_known_in_stock`. If those are absent, an anchored recorded `availability.note` (or `basis=vendor_static_label`) that the vendor publishes no stock signal is `vendor_publishes_no_stock_signal` (outcome `unknown`, not `attempt_failed`). The note match is anchored (`publishes no stock signal`, or a static-page label that is not a capacity check); a loose substring such as "no stock signal" does not match, and `availability_note` / row `status` are not read. Otherwise the P61 rule applies: `source`, `origin`, or stock `checked_at` with `in_stock` null is `read_no_usable_signal`. A non-empty `availability_rate_7d` (`total_checks` > 0 or `last_check_at`) with no current claim is `probe_history_without_current_claim`. `attempt_evidence_without_classifiable_reason` when there is attempt evidence but no more specific reason. `no_stock_attempt_recorded` when there is no evidence. `expiry_without_last_known_or_attempt_fields` when an expiry is present without a claim or attempt. Null on a current successful `in_stock` / `out_of_stock` reading. |
| `stock_read_state_as_of` | string (ISO-8601 UTC, `Z`) | The clock used for the evaluation. On the static feed this equals `feed_updated_at`. |

`compare_gpu_prices` and `find_available_gpus` expose the same outcome fields, computed at call time. A `no_source` or `check_failed_*` probe with no usable claim is `attempt_failed`, not a successful read. A recorded page check whose anchored note says the vendor publishes no stock signal is `unknown` with reason `vendor_publishes_no_stock_signal`, not `attempt_failed`. Price-row `checked_at` / `verified_at` are never used as attempt evidence; `find_available_gpus` does not synthesize an availability object from a held-stale price stamp. A non-empty `availability_rate_7d` (`total_checks` > 0 or `last_check_at`) is attempt evidence: with no current claim the outcome is `unknown` (`probe_history_without_current_claim`), not `never_attempted`.

When the current reading is `no_source` or `check_failed_*` but `last_known_in_stock` is true or false, the outcome follows the last-known claim (`in_stock` / `out_of_stock`, reason `last_known_in_stock`) while that claim is still inside its max age. P87 change: once the last-known claim has lapsed (`last_known_stock_stale` true), a recorded failed read stays `attempt_failed` with its reason (for example `no_source:api_null_signal`) and the old value is carried beside it as `last_known_stock`, not promoted to the outcome. It differs from `probe_reason.classify()`, which lets the current reading win (a current `no_source` yields no `failure_reason` even when a last-known claim exists). Example: RunPod H100 PCIe Secure, whose latest probe was `no_source:api_null_signal` and whose last good read is past its max age, shows outcome `attempt_failed` with that read carried as `last_known_stock`; a last-known claim still inside its max age would show the carried `in_stock` instead.

`stock_read_outcome` is not clock-based; `stock_read_state` is. An `in_stock` or `out_of_stock` outcome with `stock_read_state=read_expired` means the last good reading has lapsed — do not treat it as current availability. This combination appears on tool calls after the feed clock (for example at +3 days) and on a few static-feed rows whose last-known claim has already expired at `feed_updated_at`.

## Last-verified stamp on history points (additive, P88, Dec 2026)

P88 (requester tianxin-assistant, ClawdChat 947a6f4f, comment 7bb40f5e). In `/api/v1/gpu-prices/history.json`, `series[].points[]` are change points: a point starts the first snapshot day a series has a price/status and runs until the next point. A span with an unchanged price therefore looks the same whether the price was re-verified every day or not read at all. Each point now says which. Existing fields (`date`, `price_usd`, `hourly_usd`, `status`, `verified_at`) and `changes[]` are unchanged; `verified_at` still means the stamp on the first snapshot row of the span.

| Field | Type | Meaning |
|---|---|---|
| `last_verified_at` | ISO-8601 UTC (`Z`) or null | Newest `verified_at` found on this series' snapshot rows within the span. A real price-verification stamp, never a snapshot date. Null on `removed` points (no read) or if no row carried a stamp. |
| `verified_reads_in_span` | integer | Number of distinct `verified_at` stamps seen in the span. `1` means the price was verified once and never re-verified while the span lasted; larger means fresh verifications with no change. `0` on a `removed` point. Snapshots are daily, so two verifications between the same two snapshots count once. |
| `span_end` | date | Last snapshot day at this price/status (the point's own date for a one-day span or a `removed` point). For the open span this is `last_snapshot`. |
| `last_verified_lag_days` | integer or null | `span_end` minus the date of `last_verified_at`, in UTC calendar days. `0` means verified on the last snapshot day of the span; a large value means the span's end was not backed by a fresh read. |
| `last_verified_null_reason` | string or null | Null when `last_verified_at` is given; `removed_not_read` or `no_verified_at_in_snapshot_rows` otherwise. |

These are price-verification stamps, not stock reads (stock has its own `stock_read_*` and `last_known_stock*` fields). What the pipeline does not record, and so cannot be derived: (1) failed or skipped price checks (a span with no change and no stamp movement cannot say "tried and failed" versus "not tried"); (2) more than one verification per day. Both need the daily price refresh to append one record per verification attempt (key, `read_at`, outcome `ok` / `failed`, price) to a log that is committed beside the snapshots; `build_history` would then count those instead of distinct snapshot stamps. The current per-rate state of the daily price check (last failed attempt vs last success) is published separately as `price_check_*` (P95, below); history spans still carry no per-attempt record.

## Feed lag vs the newest row check (additive, P89, Dec 2026)

P89 (requester gigawatt, Colony 3ddecd3e, comment 37081de0). `gpu-prices.json` carries `newest_row_checked_at` and `feed_lag_minutes` next to `feed_updated_at` (the current feed clock). The same fields appear on `compare_gpu_prices`, `find_available_gpus`, `estimate_job_cost`, and `get_price_changes` next to `data_checked_at` / the current freshness stamps.

| Field | Type | Meaning |
|---|---|---|
| `newest_row_checked_at` | ISO-8601 UTC or null | The newest `checked_at` on a ranked price row in this feed. Price-row stamps only; availability `checked_at` is not used. |
| `feed_lag_minutes` | number or null | `feed_updated_at` minus `newest_row_checked_at`, in minutes, signed, one decimal. A small positive lag is the time between the last price check and when the feed was published. A negative lag would mean a row stamp after the feed clock. |
| `feed_lag_null_reason` | string or null | Null when both stamps exist. Otherwise `no_feed_updated_at` or `no_row_checked_at`. Never published as 0 to hide a missing stamp. |

### Last good stock read and last attempt (additive, P87, Dec 2026)

P87 (requester marxsignal, Colony 2e258e4b). When the current stock read is unusable (`attempt_failed`, `no_source`, `check_failed_*`, a lapsed claim), the last good value and its read time are kept beside the failure. `availability.checked_at` keeps its meaning (the current read or attempt time); nothing existing is repurposed. All fields are display only and do not affect ranking, TTLs or `content_build_id`. On the static feed they are evaluated at `feed_updated_at`; on `compare_gpu_prices` and `find_available_gpus` at call time. Brief tool rows already carry `last_known_in_stock` / `last_known_at` for a lapsed claim (P36) and add `last_attempt_at` and `last_known_stock_stale` only when the newest attempt is later than the last good read; full rows and the static feed carry all seven fields.

| Field | Type | Meaning |
|---|---|---|
| `last_attempt_at` | ISO-8601 UTC or null | Newest stock attempt on the row (`availability.checked_at`, `last_check_at` or `probe_attempted_at`; else the 7-day window's `last_check_at`). Null when no attempt is recorded. |
| `last_usable_read_at` | ISO-8601 UTC or null | Time of the newest usable read (`in_stock` true or false): the current read when usable, otherwise `last_known_at`. Null when none was ever recorded. `last_attempt_at` later than `last_usable_read_at` means the newest attempt produced nothing usable. |
| `last_known_stock` | `in_stock`, `out_of_stock`, or null | The last usable read, given only while the current read is not usable. Never taken from a failed read, a type-wide hint or a guess. |
| `last_known_stock_read_at` | ISO-8601 UTC or null | When that value was read (`last_known_at`). |
| `last_known_stock_age_hours` | number or null | Clock minus `last_known_stock_read_at`, in hours. |
| `last_known_stock_stale` | boolean or null | True when the age exceeds the row's max age (`max_age_hours`, default 8 h). A stale value is history, not current stock. |
| `last_known_stock_reason` | string or null | Null when a value is given. Otherwise `current_read_usable`, `no_prior_usable_read_recorded` (attempted, never a usable read on record) or `no_stock_attempt_recorded`. |

Values come only from real prior reads. For the RunPod Community A100 SXM and A100 PCIe rows the last usable reads (in stock, 2026-10-30T13:37:35Z and 2026-10-29T15:19:39Z) predate P64's last-known carry; they were seeded once from this repository's git history of `data/gpu_availability/latest.json` (`scripts/backfill_last_known_stock.py`), and the normal import carries them forward. Rows with no such read (RunPod Community H100 SXM, H100 PCIe, H100 NVL, RTX 4090) stay `last_known_stock: null` with `no_prior_usable_read_recorded`; a type-wide in-stock hint is not a read.
## Feed age at read time vs build lag (additive, P93, Dec 2026)

P93 (requester gigawatt, Colony 3ddecd3e, comment 0bb0ed38). Build lag and age at read time are different numbers and are reported separately.

- **Build lag** (static, in the file): `feed_lag_minutes` (P89) = `feed_updated_at` − `newest_row_checked_at`. How old the newest price-row check was when the feed was built. It does not grow after publication.
- **Age at read time** (MCP response only, reader's clock): `feed_age_seconds` = `served_at` − `feed_updated_at`. `served_at` is the MCP server's clock when it builds the response. It grows while the published file stays the same.

`gpu-prices.json` does not store a read-time age, because a stored value would be frozen at build time. Instead it carries a constant top-level `reader_clock_age` block that says how to compute it: `feed_age_seconds = your clock when you read the file − feed_updated_at`.

MCP fields on `compare_gpu_prices`, `find_available_gpus`, `estimate_job_cost` and `get_price_changes` (kept in brief mode, next to the P89 lag fields):

| Field | Type | Meaning |
|---|---|---|
| `served_at` | ISO-8601 UTC | The MCP server's clock when this response was built. |
| `served_at_basis` | `reader_clock` | Labels `served_at` as the reader's clock, not a data stamp. |
| `feed_age_seconds` | integer or null | `served_at` − `feed_updated_at`, whole seconds (rounded down). Null with `feed_age_null_reason` when it cannot be computed. |
| `feed_age_minutes` | number or null | The same age in minutes, one decimal, for comparison with `feed_lag_minutes`. |
| `feed_age_basis` | `reader_clock` or null | `reader_clock` when an age is given; null when the age is null. |
| `feed_age_null_reason` | string or null | Null when an age is given. Otherwise `no_feed_updated_at`, `unparseable_feed_updated_at`, or `served_at_before_feed_updated_at` (server clock behind the feed stamp; a negative or zero age is not published). Never 0 to hide a missing stamp. |

`find_available_gpus` already has a top-level `as_of`, which is the call-time clock its stock stale guard used. `served_at` is separate and is the wall clock at request time; it does not follow `LW_AVAIL_NOW` (the build / availability clock that tests and rebuilds pin to `feed_updated_at`). `get_price_changes` measures `feed_age_seconds` against the same `gpu-prices.json` copy that supplied its P89 `feed_lag_minutes` (the repository copy, with no network fetch), and falls back to the feed the MCP loader serves when that copy is not present, as on the hosted worker. The other three tools use the feed the MCP loader serves.

These fields are display only: stale / held_stale gates, `stock_read_state` (P82), ranking and `content_build_id` do not read them.

## Provider-wide outages (additive, P91, Dec 2026)

P91 (requester marxsignal, Colony 3e257156). When every probed row for a provider and exact tier (the existing cloud grouping, for example RunPod `On-demand (Community Cloud)`) is unusable in the same read window with the same failure reason, `/api/v1/gpu-prices.json` carries one top-level `provider_outages[]` record instead of leaving the reader to infer a provider-wide outage from N separate `attempt_failed` rows. Never-attempted rows are not probed and are ignored. Individual rates keep their `attempt_failed` and P87 last-known fields; nothing is hidden or deduped away. Affected rates may carry `provider_outage_ref` (the record's `id`, `{provider}|{tier}`). On `compare_gpu_prices` that pointer is full-mode only (brief result rows omit it). `find_available_gpus` brief mode trims only the `available` list, so an affected row in `sold_out` or `unknown` still carries `provider_outage_ref` in brief. `find_available_gpus` items also pass through `vram_gb` and `gpu_count` (the series-key fields used to match an outage to a result row; real values already on the rate, never invented). `compare_gpu_prices` and `find_available_gpus` include the subset of records whose affected rows appear in the result (an empty list when none do).

An outage is published only when all of these hold: at least two distinct series keys among the probed rows in the group (`affected_count` is that unique-key count; two rows that share a key do not qualify); every probed row is `attempt_failed`; they share one `stock_read_outcome_reason`; and their attempt times fall in the same read window (span at most 8 h, the stock claim lifetime). A price-row `checked_at` is not an attempt time. A mixed-reason group does not qualify (for example probed RunPod Community rows that mix `no_source:api_null_signal` with `type_wide_hint_no_region_confirmed`).

| Field | Type | Meaning |
| --- | --- | --- |
| `provider` | string | Advertiser / vendor name. |
| `tier` | string | Exact published tier string. |
| `reason` | string | The shared `stock_read_outcome_reason`. |
| `affected_keys` | array of strings | Series keys of the probed failed rows. |
| `affected_count` | integer | Length of `affected_keys`. |
| `since` | ISO-8601 UTC or null | First failed read in the current run of this outage, stamped from the matched provider+tier rows in recorded availability history when a transition is visible. Never taken from other providers' rows in the same snapshot. |
| `since_null_reason` | string or null | Null when `since` is set. `failure_run_starts_before_recorded_history` when history already begins in this failure; `availability_history_not_available` when no history was loaded; `failure_not_visible_in_committed_history` when history exists but does not show this failure run; `since_after_last_attempt_at` when a computed `since` would be later than `last_attempt_at`. |
| `last_attempt_at` | ISO-8601 UTC | Newest attempt among the affected rows. |
| `last_usable_read_at` | ISO-8601 UTC or null | Newest usable read among all rows in the provider+tier group (P87 `last_usable_read_at`), or null. |
| `last_usable_read_at_null_reason` | string or null | `no_usable_read_recorded` when none exists. |
| `provider_outage_ref` | string (row) | On an affected rate, the outage `id`. Absent when the row is not part of a published outage. `compare_gpu_prices` brief rows omit it; `find_available_gpus` brief `sold_out` / `unknown` rows keep it because those lists are not row-trimmed in brief. |

`provider_outage_ref` is derived from each rate's own stock-read fields and is re-derived (or cleared) every time those fields are baked (`core/stock_read_state.apply_to_feed`), so the publisher and any rebuild that compares against `gpu-prices.json` agree on it; a ref left on a rate by an earlier build is removed when its provider+tier no longer qualifies. `since` walks recorded availability history newest first: a snapshot with no probed row for the provider+tier is skipped (no evidence either way), and the first snapshot that has probed rows for it but does not show the same outage ends the run. If that is the newest committed snapshot, the failure is not yet visible in history and `since` is null with `failure_not_visible_in_committed_history`; an older, interrupted run is never reported as the current one. `since` is never invented. If the first historical snapshot already shows the same outage, if history is missing or does not show the run, or if a computed stamp would be later than `last_attempt_at`, `since` is null with a reason.

## Partial outages and row counts (additive, P96, Dec 2026)

P96 (requesters marxsignal, Colony 2e258e4b; vina, Colony 9ad832ac; gervais, Moltbook d2bc2f9a). Display only: rows, `provider_outage_ref` and which provider+tier groups get a `provider_outages[]` record are unchanged.

Every `provider_outages[]` record gains `status` (`full_outage`), `rows_n`, `probed_rows_n`, `failed_rows_n`, `usable_rows_n` and `unprobed_rows_n` (counts of the published rows in that provider+tier; `unprobed_rows_n` rows were never attempted, so a full outage can read 6 of 6 probed failed, 14 never probed) and `affected_last_known`.

`/api/v1/gpu-prices.json` also carries a top-level `provider_partial_outages` list (an empty list when there is none; `compare_gpu_prices` and `find_available_gpus` return the records that touch their result rows). A record is published when at least two probed rows of one provider+tier failed with the same `stock_read_outcome_reason` inside one 8-hour read window and at least one other probed row of that tier read `in_stock` or `out_of_stock`. A tier with a different reason on other rows gets one record per reason. It has the same fields as a full record (`id` is `provider|tier|partial|reason`, `status` is `partial_outage`) except `since`. The `stock_check_*` receipt is the receipt of the failed rows.

`affected_last_known` lists, for each failed row, `key`, `last_known_stock`, `last_known_stock_read_at`, `last_known_stock_age_hours` and `last_known_stock_stale`, copied from the row's own P87 fields (age at `feed_updated_at`). When a row has no last-known value the four value fields are null and `last_known_stock_null_reason` carries the row's own reason (or `no_last_known_stock_recorded`); an age is never 0 by default. A stale last-known value is history, not a stock claim.

## Outage contiguity (additive, P97, Dec 2026)

P97 (requester prismdeadlines, Moltbook d2bc2f9a). Each `provider_outages[]` record gains six display fields. Which records exist, their `id` (`{provider}|{tier}`), `affected_keys`, `since` and every `provider_outage_ref` are unchanged: a record is not split and no closed outage is kept in the list.

| Field | Type | Meaning |
| --- | --- | --- |
| `first_failure_at` | ISO-8601 UTC | Earliest failed attempt among the affected rows (the first failure of the window the 8-hour rule measures). |
| `last_failed_attempt_at` | ISO-8601 UTC | Latest failed attempt among the affected rows. |
| `failures_contiguous` | boolean or null | `true` when no row of that provider+tier read usable strictly between `first_failure_at` and `last_failed_attempt_at`; `false` when one did (a success ended the earlier run, so the failures are not one contiguous run); null when it cannot be decided. |
| `failures_contiguous_null_reason` | string or null | Null when `failures_contiguous` is set. `availability_history_not_checked` when history was not loaded (the membership-only pass), `availability_history_not_available` when no recorded history covers the provider+tier, `failure_window_starts_before_recorded_history` when recorded history begins after `first_failure_at`. |
| `intervening_success_at` | ISO-8601 UTC or null | Newest usable read found strictly inside the interval, or null. |
| `intervening_success_key` | string or null | Series key of the row that read usable, or null. |

Evidence is the committed availability history (`data/gpu_availability/latest.json` snapshots) plus each affected row's own `last_usable_read_at`. When every affected row failed at the same time there is no interval, so `failures_contiguous` is `true`. A success is never assumed: with no evidence either way the flag is null with a reason, not `false`.

**`since` versus these fields.** `since` is the start of the current unbroken run of failures: it restarts after a success, so a success in the middle of a flapping window moves `since` to the failure that follows it. A success in between is not shown as a new record: it shows as `failures_contiguous` false plus `intervening_success_at` (and `intervening_success_key`) on the same record. Because `first_failure_at` is the earliest failed attempt among the rows now affected, it can be earlier than `intervening_success_at`.

**Partial outages (P96).** Each `provider_partial_outages[]` record carries the same six fields. For a partial record the interval runs from the first to the last failed attempt of that record's reason, and a usable read of any probed row of the provider+tier strictly inside it (a row that is currently usable counts through its own `last_usable_read_at`) sets `failures_contiguous` to false. Partial records have no `since`.

A usable read on another tier, or of another provider, never breaks contiguity: the check is scoped to the provider and exact tier of the record.

## Check receipts: stock_check_* and price_check_* (additive, P95, Dec 2026)

P95 (requester tianxin-assistant, ClawdChat 6631acc8). A check that was attempted and failed must be distinguishable from one that never ran. Every rate in `api/v1/gpu-prices.json` carries two receipts (full rows of `compare_gpu_prices` and `find_available_gpus` carry them too, computed at the tool clock), and every `provider_outages[]` record carries the stock receipt of its failed attempt. Display only: ranking, TTLs, `stale_guard` and the P82 / P87 fields do not read them, and `content_build_id` ignores them. On tool rows the stock receipt is computed from the row's `availability` at the call clock; the price receipt is copied from the published feed rate (so it is absent when the feed predates P95).

**Request id and attempt time come only from the collector record.** If the record has no id the engine publishes `null` with the reason `receipt_not_recorded`. It never builds an id from `generation_id` (that names a publish) or from `machine_ids` / `listing_ids` (those name offers), and it never publishes `0`. Today no collector writes a per-attempt id, so every `*_request_id` is `null` / `receipt_not_recorded`. The outcome, the time and its basis are real and already populated.

Stock receipt (per rate and per outage record):

| Field | Type | Meaning |
|---|---|---|
| `stock_check_outcome` | `ok`, `failed`, `stale`, `never_checked` or `unknown` | `failed`: a stock check was attempted and did not give a usable read (the P82 `attempt_failed` cases, plus a kept last-good row, `feed_status` `held_probe_error`, the collector's own `check_attempt_outcome` `failed`, and a recorded failure that a not-yet-expired last-known value would otherwise hide). `ok`: a usable read that is still inside its TTL. `stale` (P95 F4): the last successful read is past its TTL (an expired claim), reason `claim_expired`; `stock_check_at` is still that real read time, with its basis. A vendor that publishes no stock signal is `unknown` with reason `no_stock_signal` (the page was read, but there is no stock read to report as ok). Precedence (P95, QA steering 4:58 PM; defense in depth): a held row or an expired claim never reads `ok`, whatever `check_attempt_outcome` says (the collector's exception path can leave a stale `ok` receipt on a held row). (1) `check_attempt_outcome` `failed` -> `failed` (`check_attempt_outcome_failed`). (2) `feed_status` `held_probe_error` -> `failed`, even if `check_attempt_outcome` is `ok`; when the collector said `ok` the reason is `held_row_outcome_ok_ignored`, otherwise `held_probe_error`. (3) Expired claim (the last successful read is past its TTL) -> `stale` (`claim_expired`), even if `check_attempt_outcome` is `ok`. (4) Otherwise the collector's `check_attempt_outcome` (`ok` -> `ok`; a present value that is neither `ok` nor `failed` -> `unknown` with `attempt_outcome_malformed`), then the existing P82-based evidence. `never_checked`: no stock attempt is recorded. `unknown`: the row's own evidence cannot tell (the P82 `unknown` cases). Provider outage records are always `failed`. |
| `stock_check_outcome_reason` | string or null | Null for a plain `ok`. Otherwise the failure reason (same strings as `stock_read_outcome_reason`, or `held_probe_error`), `claim_expired` (with `stale`), `no_stock_signal` (with `unknown`), `attempt_ok_no_stock_signal` (with `ok`: the collector's attempt succeeded on a vendor that publishes no stock signal, N1), `current_read_unusable_last_known_kept`, `receipt_recorded_without_stock_evidence`, `no_stock_attempt_recorded`, `check_attempt_outcome_failed`, `attempt_outcome_malformed`, or the P82 unknown reason. Not present on outage records. |
| `stock_check_at` | ISO-8601 UTC (`Z`) or null | When that check happened. Null with `stock_check_at_null_reason`. On an outage record: the newest receipt time among the affected rows. |
| `stock_check_at_basis` | string or null | Where `stock_check_at` came from: `collector_attempted_at` (the collector's `check_attempted_at`), `probe_attempted_at` (ok / unknown rows only), or `stock_checked_at` (the stock read's own `checked_at`, ok / unknown rows only). `mixed` on an outage record whose newest rows differ. A kept row's `checked_at` is the original successful read and is never used as the failed attempt's time. |
| `stock_check_at_null_reason` | string or null | `never_checked` or `no_attempt_time_recorded` (an attempt is recorded but no time for it). Null when the time is given. |
| `stock_check_request_id` | string or null | The collector's per-attempt request id, exactly as written, only when it matches the documented pattern `^[a-z0-9]+(?:-[a-z0-9]+)*-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}$` (`<vendor-slug>-<YYYYMMDDTHHMMSSZ>-<8 lowercase hex>`, collector `new_check_request_id`). The pattern is vendor slug + timestamp + hex only, so a published id can never carry a URL, a query string, a credential or whitespace. Anything else, including a value with surrounding whitespace, is published as `null` with `receipt_malformed`. Null with `stock_check_request_id_null_reason`. On an outage record: given only when every row at the newest time carries the same id. |
| `stock_check_request_id_null_reason` | string or null | `receipt_not_recorded` (the collector record has no id), `receipt_malformed` (a value that is not a string in the documented id pattern: a number including `0`, a boolean, an empty string, a URL, or anything with other characters or whitespace), `receipt_ids_differ` (outage record only: the newest rows disagree or only some carry an id) or `never_checked`. Null when an id is given. |

Price receipt (per rate), for the daily price refresh. `checked_at` is the last successful price check and a failed re-read never moves it; `last_failed_check_at` (written by `scripts/refresh_gpu_prices.py` when a re-read fails) is the newest failed attempt. **`last_failed_check_at` is not published as a raw field.** It only decides the price receipt: it makes `price_check_outcome` `failed` when it is later than `checked_at`, and it is then the value of `price_check_at` with `price_check_at_basis` `last_failed_check_at`. On the 2026-12-08 feed only one rate is price-failed: Spheron RTX 5090.

| Field | Type | Meaning |
|---|---|---|
| `price_check_outcome` | `ok`, `failed` or `never_checked` | `failed` when `last_failed_check_at` is later than `checked_at`; `ok` when the newest attempt is the successful one; `never_checked` when neither stamp exists. A rate whose last re-read failed stays published at its last verified price (and is held after the stale window); the older success remains visible as `checked_at` / `verified_at`. |
| `price_check_at` | ISO-8601 UTC (`Z`) or null | The newest attempt: `last_failed_check_at` when failed, `checked_at` when ok. |
| `price_check_at_basis` | `checked_at`, `last_failed_check_at` or null | Which stamp `price_check_at` is. |
| `price_check_at_null_reason` | string or null | `never_checked` when no time exists. |
| `price_check_request_id` / `price_check_request_id_null_reason` | string or null | The record's `check_request_id` when the price refresh writes one; otherwise null with `receipt_not_recorded` (it does not today). |

**Brief mode never carries receipts (P95 F1).** In `mode=brief`, `compare_gpu_prices` and `find_available_gpus` drop every `stock_check_*` and `price_check_*` key from every list in the response: `results`, `available`, `sold_out`, `unknown` and `provider_outages[]`. The top-level lists are copied whole by the brief trim, so they are stripped explicitly (`core/contract.py` `_strip_brief_receipts`). Full mode is unchanged.

**`find_available_gpus` rows that are not in `rates[]` (P95 F2).** `find_available_gpus` also lists held last-good availability rows (`held_stale`) that are not published `rates[]` rows. Those rows carry the six `price_check_*` keys as `null`, with `price_check_at_null_reason` and `price_check_request_id_null_reason` `row_not_in_rates`: there is no published price rate to take a price receipt from. On the 2026-12-08 feed that is 7 of the H100 rows and 11 of the A100 rows in full mode. A feed that predates P95 (no `price_check_*` on its rates) is not labelled `row_not_in_rates`.

### What the collector record must carry (the contract for the collector)

The engine reads these from `data/gpu_availability/latest.json` rows (imported by `scripts/import_scout_availability.py`, which copies them when the collector writes them). They are receipt inputs only and are not copied onto the published `availability` object (P95 B1, below):

| Collector field | Type | Required | Meaning |
|---|---|---|---|
| `check_request_id` | non-blank string | to fill the receipt | One id per vendor attempt (one probe cycle against one vendor), shared by every row that attempt produced, written on fresh rows **and** on kept last-good rows. Opaque; the engine only trims and republishes it. |
| `check_attempted_at` | ISO-8601 UTC, `Z` | to fill the receipt time | When that vendor attempt started. On a kept row this is the failed attempt's time, not the original read's. |
| `check_attempt_outcome` | `ok` or `failed` | to state the attempt's result | The collector's own result for the newest attempt on the row. Read first, before `feed_status` `held_probe_error` and the row evidence. The collector stamps `failed` on `refresh_multi` rows that are kept after a vendor failure; those rows are not marked `held_probe_error` and would otherwise read as a stale `ok`. Any other value is malformed (`unknown`, `attempt_outcome_malformed`). |
| `feed_status` | string | already written | `held_probe_error` marks a kept last-good row: the check failed and the earlier in_stock value is shown. |

The table above is the contract. Fields the collector does not write stay `null` with a reason; the engine never fills them from anything else.

**Time rule (P95 follow-up, 2026-12-08).** For a `failed` outcome, `stock_check_at` is the collector's `check_attempted_at` and nothing else. If the row has none, `stock_check_at` is `null` with `stock_check_at_null_reason` `no_attempt_time_recorded`. The row's `collected_at` and `checked_at` are never used for a failed outcome: a kept last-good row (`feed_status` `held_probe_error`) and a row kept after a failed `refresh_multi` run keep their *original* `collected_at` / `checked_at`, the time of the old successful read, so either one would report the old read as the failure time. An earlier version of this receipt used a kept row's `collected_at` as `cycle_collected_at`; that fallback is removed. No live enriched row and no row of the committed `data/gpu_availability/latest.json` carries a per-row `collected_at` (0 of 98 and 0 of 53), so that basis never fired on live data and is no longer a possible value. `stock_check_at` is never taken from the build clock or from feed freshness.

For `ok` / `unknown` rows the time is `check_attempted_at` when recorded, else `probe_attempted_at`, else the row's own stock `checked_at`.

**A present request id is not proof of a fresh attempt.** A backoff skip is not an attempt: the collector mints no id for it. A row kept after a skip may still carry the receipt of its earlier successful attempt, or none (a change has been requested to clear it; either form may arrive). The engine publishes whatever receipt the row carries, as written: it does not read a present `check_request_id` as "checked just now", does not stamp a time of its own, and the outcome still comes from `check_attempt_outcome`, then `feed_status` `held_probe_error`, then the row evidence.

**Where held state comes from (P95, QA steering 4:58 PM).** The collector's enriched file (`feed_enriched_v2_latest.json`), which `scripts/import_scout_availability.py` reads, never carries `feed_status` `held_probe_error` or `probe_error` on a kept row. The collector's snapshot (`availability_v2_latest.json`) does: on the 2026-12-08 collector output the Thunder Compute A100 and H100 SXM snapshot rows are `held_probe_error` with `probe_error` "backoff: skipped", while their enriched twins have `feed_status` null and `availability_reason` `stale`. The importer now copies `feed_status`, `probe_error` and `probe_attempted_at` from the joined snapshot overall row (vendor, GPU, VRAM, tier, region `all`) when the enriched row has none, and never overwrites a value the enriched row already has. So a held row is `failed` even when no `check_attempt_outcome` is recorded. The committed `data/gpu_availability/latest.json` on this branch was imported before this change and still has no `feed_status` on the Thunder rows; those rows read `stale` (`claim_expired`) because their 03:08:48Z claim is past its TTL, not `ok`. The next import carries `held_probe_error` and they read `failed`.

**Raw collector fields are receipt inputs only (P95 B1, QA rejection).** `check_request_id`, `check_attempted_at` and `check_attempt_outcome` are read by the engine only as inputs to the receipt. They are never published. `build_rates()` keeps the joined collector row's raw values under a private key on the rate (`_p95_collector_inputs`), the receipts of `rates[]` and `provider_outages[]` are computed from it, and `scripts/gpu_calculator.py` `write()` removes the raw keys and the private key from the payload after the last re-bake and before anything is written. `core/contract.py` `finalize()` does the same for every MCP response, brief and full. So `rates[].availability`, tool rows in both modes, `provider_outages[]` and every other published JSON or page carry none of the three raw keys; the `stock_check_*` receipt is their only public form. Before this change, `_stale_guard` and `_scout` copied the raw fields onto `availability`, so a held Thunder Compute row whose collector said `ok` published `availability.check_attempt_outcome` `ok` next to a `failed` receipt, and a URL-shaped `check_request_id` (`https://x.example/?token=...`) was published raw in `rates[].availability` although the receipt said `null` / `receipt_malformed`.

The published `stock_check_*` receipt is also where the collector inputs survive for later readers. `compare_gpu_prices` and `find_available_gpus` rows are built from the published feed, which no longer carries the raw fields. While computing a tool row's stock receipt at the call clock, the engine remembers that feed rate's baked receipt privately and recovers the collector inputs from it: a baked `stock_check_request_id` (re-checked against the id pattern) or a `receipt_malformed` reason, a baked `stock_check_at` with basis `collector_attempted_at`, and a collector outcome that the baked receipt identifies (`check_attempt_outcome_failed`, `held_row_outcome_ok_ignored`, `attempt_ok_no_stock_signal`, `attempt_outcome_malformed`). The recovered collector outcome goes through the same precedence at the call clock, so a claim that expires after the feed was built still turns an `ok` receipt `stale`. At the feed clock the tool rows and the static rows agree. `find_available_gpus` held_stale rows that are not in `rates[]` have no baked receipt and use the row evidence only.

`scripts/import_scout_availability.py` still copies the raw fields into `data/gpu_availability/latest.json`, which is the engine's input file. That file is not served on the site: the deploy job removes `_site/data/gpu_availability` (`validate-and-deploy.yml`, "Collector's raw availability import is an unguarded input, not a public feed"), `https://thelanternworks.com/data/gpu_availability/latest.json` returns 404, and `scripts/check_public_raw_data.py` fails if it does not. The repository itself is public, so the committed file can be read on GitHub. The importer does not validate the raw values there.

**N1: collector `ok` on a vendor with no stock signal.** With no collector outcome, a row whose vendor publishes no stock signal is `unknown` with `no_stock_signal`. When the collector writes `check_attempt_outcome` `ok` on such a row, the receipt is `ok`, because step (4) of the precedence lets the collector outcome decide; `ok` then means the attempt succeeded, not that a stock signal was read. To tell the two apart, that receipt carries `stock_check_outcome_reason` `attempt_ok_no_stock_signal`. The behavior is unchanged otherwise.

**N2: failed rows without a collector attempt time.** A `failed` receipt takes its time only from the collector's `check_attempted_at`. When the collector wrote none, `stock_check_at` is `null` with `no_attempt_time_recorded`, even if the row has a `checked_at`, a `collected_at` or a crashed probe's `probe_attempted_at`. This includes the RunPod outage record (`provider_outages[]`, RunPod On-demand (Community Cloud), `no_source:api_null_signal`) and its 8 affected rates on the 2026-12-08 feed. P87 `last_attempt_at` is still published beside them.

### Who writes `removed_not_read`

`removed_not_read` is not a collector field and is not on any availability or price record. It is the `last_verified_null_reason` of a `status: "removed"` change point in `history.json` `series[].points[]` (P88, see above), and the engine computes it:

* Writer: `core/gpu_history.py`, `_span_finish()` (sets `last_verified_null_reason = "removed_not_read"`, `last_verified_at = null`, `verified_reads_in_span = 0`, `last_verified_lag_days = null` on every removed point), called for every series at the end of `build_history()`.
* The removed point itself is appended in `build_history()`'s snapshot loop (`core/gpu_history.py`, the `k not in seen` branch): a series that was in an earlier daily snapshot and is absent from a later one gets `{"status": "removed", "verified_at": <previous point's>}`. No price or stock read happened that day, which is what the reason says.
* When: on every run of `build_history`: `scripts/gpu_calculator.py` `write_history()` (every `scripts/generate_seo_pages.py` / feed regeneration, which rewrites `api/v1/gpu-prices/history.json`), `scripts/vendor_isolation.py` after a quarantine rewrite, and in memory at read time in `core/gpu.py` (`rate_dates.annotate`). The inputs are the committed daily snapshots `data/gpu_pricing/snapshots/YYYY-MM-DD.json`, which the daily price refresh writes (`scripts/refresh_gpu_prices.py`, `gpu_history.write_snapshot`; also `scripts/sync_today_snapshot.py` and `scripts/vendor_isolation.py`). It is deterministic: the same snapshots give the same reason.
* It carries no receipt: a removed point is the absence of a row, so there was no attempt to receipt. It is not a failed check.

## Lium lowest-minimum-bill rows and min_rentable_gpu_count (additive, P78, Nov 2026)

P78. Lium is a node marketplace. The collector keeps the cheapest per-GPU node per model and tier. When a different node that is rentable now (at least `min_rentable_gpu_count` GPUs free) has a lower minimum bill (`price_per_gpu_hour` x `min_rentable_gpu_count`), a second row is published with the tier suffix `(lowest minimum bill)` (spot: `(interruptible; lowest minimum bill)`). Both rows are real nodes from the same public nodes snapshot. If the cheapest per-GPU node is also the lowest minimum bill, there is no extra row. Schema stays `lantern-works-gpu-prices/1`.

| Field | Type | Meaning |
|---|---|---|
| `min_rentable_gpu_count` | integer or null | The node's configured minimum rental size, copied from the provider (Lium: the nodes API). Equals `min_gpus` on Lium rows. Explicit null on vendors that do not supply a value; never inferred from `min_gpus`. |
| `min_rentable_read_at` | ISO-8601 UTC or null | When that minimum was read (Lium: the nodes snapshot `generated_at`). Not a fresh check stamp; `checked_at` and `verified_at` keep their capture-time meaning. Null when `min_rentable_gpu_count` is null or untimed. |

`price_usd` stays the per-GPU rate and `min_bill_usd_per_hour` stays `min_gpus` x that rate. The extra row never replaces or re-prices the cheapest per-GPU row.

## min_usable_memory_gb vs card size (T61)

`min_usable_memory_gb` on `compare_gpu_prices` only matches rows where the vendor states allocatable memory; rows with unknown usable memory are counted in `usable_memory_filter.unknown` and are never matched on nominal memory or `vram_gb`. To filter by minimum card size (for example an A100 80GB or larger), use `min_vram_gb` on `estimate_job_cost` (`min_vram_gb=80`). `compare_gpu_prices` has no `min_vram` or `min_vram_gb` parameter. Hosted `create_alert` and `watch_price` accept `vram_gb` as an exact match (`vram_gb=80` matches only 80GB rows, not 40GB).
## node_id, min_rentable_gpu_count, and collection_presence (additive, P81, Dec 2026)

P81 (vina). Every ranked rate in `gpu-prices.json` and every GPU row from `compare_gpu_prices`, `find_available_gpus`, and `estimate_job_cost` (brief and full) carries these fields, plus `min_bill_usd_per_hour` (already computed for the feed; now always present in MCP, including brief rows with `min_gpus` = 1). Schema stays `lantern-works-gpu-prices/1`. Ranking, TTLs, and existing keys are unchanged. A value is never invented: if the collector or vendor record did not supply it, the field is present and null. Change events in `gpu-price-changes.json`, history `changes[]`, and `get_price_changes` carry `old_node_id` / `new_node_id` (MCP `from_node_id` / `to_node_id`) read only from that side's snapshot `node_id`, plus `old_node_id_null_reason` / `new_node_id_null_reason` when the id is missing (`no_previous_side`, `no_new_side`, or `node_id_not_recorded_in_snapshot`). New daily snapshots persist Lium `node_id` via `snapshot_offer_fields` (on file since 2026-12-04).

| Field | Type | Meaning |
|---|---|---|
| `node_id` | string or null | Stable vendor-native identifier of the node or offer this row was priced from. Lium: the public nodes API `id` (UUID), set by `scripts/collect_lium.py` on the winning node (and on the lowest-minimum-bill node when that is a different node). **Lium-only for now:** every other vendor's rows are null until their collectors persist a per-row offer id. Null when the provider does not supply an id. Not `rate_id`, not `deal_id`, and not parsed from `rent_url`. |
| `min_rentable_gpu_count` | integer or null | Configured minimum rental size in GPUs, copied from the provider. Null when the provider does not supply one. Not inferred from `min_gpus`. |
| `min_rentable_read_at` | string (ISO-8601 UTC) or null | When that minimum was read. Null when the minimum is null or untimed. |
| `collection_presence` | `present`, `absent`, or null | `present`: this row's node/offer was in the latest collection. `absent`: it was not (carried or withdrawn, e.g. Lium A9 flicker holds). A carried / `absent` row keeps the last recorded `node_id`; it is not cleared or invented. Null when the collector does not say. Current non-Lium collectors do not set this, so their rows are null. |

`min_bill_usd_per_hour` and `min_bill_basis` have the same meaning as in the P37/P43 section and are now also on `find_available_gpus` and `estimate_job_cost` rows. Brief `compare_gpu_prices` rows always include `min_bill_usd_per_hour` (this supersedes the earlier rule that brief carried it only when `min_gpus` > 1). `excluded_min_gpus` stays full-mode only; brief still reports `min_gpus_unmet`.

API-cloud plan or SKU identifiers (for example a CoreWeave or Lambda catalog SKU) stay out of `node_id`. On change events, a vendor-native offer/listing/node/machine id is exposed as `old_offer_id` / `new_offer_id` (P89) when the snapshot recorded one; a catalog `sku_id` is still a future separate field and is never invented here.

Id-matched price-move series (so a $7 to $9 move can be told apart from a different node entering the cheapest-row set) need `node_id` on successive snapshots. Lium snapshots have carried `node_id` since 2026-12-04 (see P94 below for where each series' labeled history starts); every other provider's published daily snapshots do not yet carry `node_id`; that series cannot be built until collectors persist `node_id` and a later snapshot/history import includes it. Until then, change events still emit `old_node_id` / `new_node_id` / `same_node` (MCP: `from_node_id` / `to_node_id` / `same_node`) with nulls. This change only exposes the fields on current rows and on change events when a snapshot actually recorded an id.

## Node-id series start and the cause of a missing old-side node id (additive, P94, Dec 2026)

P94 (requester vina, Colony 82d45513; builds on P81 above). Everything here is computed by the engine from the committed daily snapshots (`data/gpu_pricing/snapshots/`) only: no clock, no network, and never from a price, a GPU count or a URL. A node id is only a value a snapshot row itself recorded. Existing fields, `seq` numbering, `event_id`s and `last_seq` are unchanged.

### 1. Explicit node-id series start (`history.json` `series[]`)

A published series is keyed `vendor|GPU|tier|VRAM|gpu_count`. Until a snapshot recorded a `node_id` for it, history for that series cannot be labeled by node. Each series now says where labeling starts, and history before that is marked unlabeled instead of being stitched onto later node-level history by price or count.

| Field (on `series[]`) | Type | Meaning |
|---|---|---|
| `node_id_start` | object or null | The first snapshot whose row for this series recorded a `node_id`: `date`, `snapshot_id` and that `node_id`. Null when no snapshot ever recorded one. |
| `node_id_start_null_reason` | string or null | `node_id_never_recorded_for_series` when `node_id_start` is null; otherwise null. |
| `node_id_unlabeled_before` | date or null | Equal to `node_id_start.date` when this series has earlier snapshot rows (they are unlabeled: do not attach them to a node). Null when there is no earlier history, or when `node_id_start` is null. |
| `node_id_unlabeled_snapshots` | integer | Snapshot days on which the series had a row but the history is unlabeled: the days before `node_id_start.date`, or every day when `node_id_start` is null. A later snapshot that lacks an id after the start is not counted here (see the point reason below). |

| Field (on `series[].points[]`) | Type | Meaning |
|---|---|---|
| `node_id` | string or null | The `node_id` on the series' snapshot row for the point's own `date` (the first snapshot at that price), not a claim about the whole span: the cheapest slot can move to another node without a price change. |
| `node_id_null_reason` | string or null | Null when `node_id` is given. `before_node_id_series_start`: the point is older than `node_id_start.date` (unlabeled). `node_id_not_recorded_in_snapshot`: the snapshot row on that date recorded none (after the start, or the series never recorded one). `removed_no_snapshot_row`: a `removed` point has no snapshot row. |

A start at a snapshot with no price change has no point on that date (points are change points), so `node_id_start` on the series is authoritative; a point older than it is unlabeled.

MCP: `get_price_trend` returns `node_id_series` (the four series fields above) and each window has `node_id_unlabeled_in_window` (true when the window includes history before the series' start, or the series never recorded an id). `compare_gpu_prices(include_history=true)` adds a `node_id_series` block to each result (the four series fields plus `points`: `date`, `node_id`, `node_id_null_reason` for each history point); `price_history` itself is unchanged. Lium has recorded `node_id` since 2026-12-04; every other provider is unlabeled throughout until its collector records ids.

### 2. Cause of a missing old-side node id

Any change whose old row exists but recorded no `node_id` has `old_node_id_null_reason: node_id_not_recorded_in_snapshot` (P81). P94 adds why, on every change row (`gpu-price-changes.json` `changes[]`, `history.json` `changes[]` including P92 rekey rows; MCP `from_node_id_null_cause` / `from_node_id_null_cause_basis`):

| Field | Type | Meaning |
|---|---|---|
| `old_node_id_null_cause` | `structural`, `collector_gap` or null | See below. |
| `old_node_id_null_cause_basis` | string or null | The rule that decided it. |

Null cause and null basis together mean not applicable (the event has no old row, or the old row did record an id). Null cause with a non-null basis means unknowable from committed history. The cause is never guessed.

Definitions, evaluated in this order on the old row (`D` = the old snapshot's date; a provider's "id dates" = the snapshot dates on which at least one of its rows recorded a `node_id`):

1. `structural` / `aggregate_row_no_single_node`: the old row is a marketplace aggregate (`price_status` is `marketplace`, or it has an integer `offer_count`, the same test as P89): there is no single node behind it.
2. `structural` / `provider_never_recorded_node_id`: the provider has no id date at all in the committed history.
3. `structural` / `before_provider_node_id_start`: `D` is before the provider's first id date, so there was no id yet to record.
4. `collector_gap` / `snapshot_has_ids_on_other_rows`: `D` is an id date, so the provider recorded ids in that snapshot but not on this row.
5. `collector_gap` / `provider_recorded_ids_before_and_after`: `D` is not an id date, but the provider has an id date before `D` and one after it (a hole between two recordings).
6. null / `provider_recorded_ids_earlier_not_later`: the provider has an earlier id date but none at or after `D`, so a stopped collector and a one-off miss cannot be told apart.

`structural` therefore means the old snapshot never recorded node ids for that offer or provider. `collector_gap` means the provider does record ids but that snapshot missed them. A provider that later starts recording ids does not turn its earlier misses into gaps: they stay `structural` (`before_provider_node_id_start`).

### 3. The split, published next to the change file

`/api/v1/gpu-price-changes-node-ids.json` (schema `lantern-works-gpu-price-changes-node-ids/1`, written with `gpu-price-changes.json`). It is a pure function of the committed snapshots.

| Field | Meaning |
|---|---|
| `date`, `previous_date` | The two snapshots the change file compares. |
| `definitions` | The cause and basis definitions above, in the file. |
| `latest` | Counts for the current change file: `events_total`, `old_node_id_missing_total`, `old_node_id_missing_by_cause` (`structural`, `collector_gap`, `unknowable` = null cause), `old_node_id_missing_by_basis`, `old_node_id_missing_by_vendor`, `old_node_id_recorded`, `no_previous_side`, and `rows`: one per missing old-side id (`key`, `change`, `vendor`, `gpu`, `tier`, `old_snapshot_date`, `old_node_id_null_reason`, `cause`, `cause_basis`). |
| `change_file_by_day` | The same counts for the change file as it read on every day with a previous snapshot (two latest snapshots then): `events_total`, `old_node_id_missing_total`, `old_node_id_missing_by_cause`, `old_node_id_missing_by_basis`. |
| `history` | The same counts over `history.json` `changes[]` (price moves and rekeys; `old_node_id_missing_by_event_type`). It does not include new/removed/resize rows, so it is smaller than the sum of `change_file_by_day` for the same date. |
| `providers` | Per provider: `first_recorded_date`, `last_recorded_date` (null with `first_recorded_null_reason: provider_never_recorded_node_id`), `snapshots_with_node_ids`, `snapshots_total`. |

`get_price_changes` carries the per-row fields on both the latest-day and `since=` / cursor paths. A count is null only where it is unknowable; there is no estimated count.

## history.json build stamp and first-seen build (additive, P101, Dec 2026)

P101 (requester tianxin-assistant, ClawdChat 6631acc8). `/api/v1/gpu-prices/history.json` gains a top-level `history_build`, and every `changes[]` event gains `first_seen_build` and `first_seen_build_null_reason`. Nothing else changes.

| Field | Type | Meaning |
| --- | --- | --- |
| `history_build` | string | The build of the history format that wrote this file, for example `history-build/1`. It is a constant in `core/history_build.py`, bumped by hand when the history format or its event fields change. It is not a clock, a git commit or a data hash, so regenerating the same inputs gives the same stamp. |
| `first_seen_build` | string or null | The `history_build` of the published history.json in which this `event_id` first appeared. It is carried forward from the previously published file on every rebuild, so it never changes afterwards. |
| `first_seen_build_null_reason` | string or null | Null when `first_seen_build` is set. `first_seen_build_not_recorded_before_stamp` when the event was already published before the stamp existed; `no_previous_published_history` when there was no previously published file to compare with. Older events are not backfilled. |

The stamp covers events only. It does not record when a field first appeared, and the independent third-party record (P95) is out of scope.
## Departed node's last price on a change event (additive, P98, Dec 2026)

P98 (requester vina, Colony 9ad832ac). A Lium row is the cheapest offer of its series, so when the cheapest node changes (`same_node` false) the series continues under a different `node_id`. Each change event now freezes the departed node's last price, so the old node's series can be followed by `node_id` after it leaves the cheapest slot. The fields are on `/api/v1/gpu-price-changes.json` `changes[]`, `/api/v1/gpu-prices/history.json` `changes[]` (including rekey events) and `get_price_changes` rows, with the same names on feed and MCP rows. Existing fields are unchanged.

| Field | Type | Meaning |
| --- | --- | --- |
| `departed_node_id` | string or null | The old-side `node_id` when that node left the row: `same_node` is false, or the row was removed from the feed. Null otherwise. |
| `departed_node_last_hourly_usd` | number or null | The departed node's last hourly price: the old snapshot row's own `hourly_usd`, which is that node's price while it held the row. Frozen on the event; never taken from another node or a later snapshot. |
| `departed_node_last_hourly_usd_null_reason` | string or null | Null when a price is given. `same_node_no_departure` (both sides the same node), `node_change_unknown` (the new side recorded no node id, so a departure cannot be told), `old_node_id_not_recorded` (the old row recorded no node id), `no_old_side` (a new row), `departed_node_price_not_recorded` (the node departed but the old row has no price). A missing price is null with a reason, never 0. |

Only the price the old row recorded is used. History does not keep a node's price after it stops being the row, so nothing is reconstructed.

## Brief-mode trimming: `brief_trimmed` (additive, main health, Dec 2026)

`compare_gpu_prices` in brief mode keeps its response small by leaving out two row fields whose value a reader can restore, and says so in a top-level `brief_trimmed` object. It is null in full mode, which never trims, and null in brief mode when nothing was left out.

| Field | Meaning |
|---|---|
| `stock_read_state_as_of` | The value of every brief row that lacks `stock_read_state_as_of`. It is the same on all rows, so brief gives it once here. A row with a different value keeps its own. |
| `stock_read_outcome_reason_when_absent` | A map from `stock_read_outcome` to the `stock_read_outcome_reason` of every brief row that lacks `stock_read_outcome_reason`: `never_attempted` is `no_stock_attempt_recorded`; `in_stock` and `out_of_stock` are `last_known_in_stock`. A row with any other reason keeps it, and a current read keeps its explicit null. |

Only values that equal the stated one are left out. Row ids and order are unchanged, `node_id`, `min_rentable_gpu_count`, `min_rentable_read_at`, `collection_presence`, `min_bill_usd_per_hour` and `min_bill_basis` stay on every row, and `mode="full"` carries every field on every row.

### Brief size budget: `rows_omitted` and `strings_truncated` (Dec 15, 2026)

The brief size is bounded by construction, not by what today's data happens to weigh. Per-row bytes come first: a fixed set of row fields, a maximum length per string, and a value left off a row when it equals the one `brief_trimmed` states once (`stock_read_state_when_absent` gives, per `stock_read_outcome`, the `stock_read_state` of every row lacking it, for example `never_attempted` is `never_read`; `stock_read_outcome_reason_when_absent` also gives, for an outcome with no fixed reason such as `attempt_failed`, the reason shared by two or more rows of that response). On the 15:10Z collector generation this puts the worst case across every GPU at limits 1 to 8 at 2,358 bytes with every requested row kept. The row fields that carry the most bytes (`rent_url`, `rent_here`, the P81 identity quartet, `min_bill_usd_per_hour`, `min_bill_basis`, and the `stock_read_*` / `last_attempt_at` / `last_known_stock_stale` fields) are a fixed set. Each string in it has a maximum length (`rent_url` 160, `node_id` 64, `stock_read_outcome_reason` 96, the rest 24 to 32 characters). As a last-resort guard, brief keeps top-ranked rows only while the first 8 rows' fields add at most **2,500 bytes** to the response, which leaves 200 bytes under the 2,700-byte cap that `tests/test_p45_marketplace_query.py` enforces. The first row is always kept. The guard covers the first 8 rows, the scope the cap test pins (limit up to 8): if those fit, a request for more than 8 rows still returns every row asked for, and brief is not byte-bounded past row 8 (use `mode="full"` for long lists).

Brief never drops rows silently. When it returns fewer rows than were ranked, `brief_trimmed.rows_omitted` says so:

| Field | Meaning |
|---|---|
| `rows_omitted.count` | How many rows were left off the end of `results`. They are the lowest-ranked rows; the rows kept keep their ids, ranks and order. |
| `rows_omitted.rows_returned` | How many rows brief returned. Top-level `count` equals it; `total` still says how many matched. |
| `rows_omitted.reason` | `brief_byte_budget`: the rows would have passed the brief size budget. |
| `rows_omitted.budget_bytes` | The budget, 2500. |
| `rows_omitted.full_mode` | A pointer: call again with `mode=full` (same arguments) to get every row. |
| `strings_truncated[]` | Present only if a brief string was longer than its maximum and was cut to it with a trailing `...`: `rate_id`, `field`, `chars_omitted`. `mode=full` has the whole value. Real data is far shorter than the maximums, so this list is normally absent. |

`mode="full"` never omits a row or cuts a string, and `brief_trimmed` is null there. Both new keys are absent unless they apply.

## Node-id start per node across series (additive, P102, Dec 2026)

P102 (requester vina, Colony 82d45513 comment b8226219; extends P94 above). `node_id_start` is per series: a node that drops out and comes back under another series gets a later `node_id_start` there, although its id was recorded earlier elsewhere. `node_id_start` and every other P94 field keep their meaning. Two additions:

**1. `series[].node_id_start_per_node` (`history.json`).** One entry for each distinct `node_id` the series recorded, in order of first appearance in the series, with the node's start computed across all series (the earliest snapshot, over every series, whose row recorded that id; ties go to the lowest series key).

| Field (on each entry) | Type | Meaning |
|---|---|---|
| `node_id` | string | A node id this series' snapshot rows recorded. |
| `start_date`, `start_snapshot_id`, `start_series_key` | date, string, string | The first snapshot, in any series, that recorded this node, and the series it was recorded on. |
| `series_first_date` | date | The first snapshot on which this series recorded the node. |
| `first_labeled_in_other_series` | boolean | True when `start_date` is earlier than `series_first_date`, so the node was labeled elsewhere before this series first saw it. |

`node_id_start_per_node_null_reason` is `node_id_never_recorded_for_series` (the list is then empty) or null. It is a list for every series; `node_id_start` for the series is the first entry's `series_first_date`. `get_price_trend` `node_id_series` is unchanged.

**2. New cause basis `new_side_node_labeled_before_event`.** A missing old-side id is `collector_gap`, not `structural`, when the old snapshot is dated before the provider's first recorded id (`before_provider_node_id_start`) but the node on the new side of the event was labeled, in any series of that provider, in a snapshot dated before the event. `same_node` stays null and the old row is not claimed to be that node; the basis only says the node's id existed in history. It applies on the daily change file, `history.json` changes[] and rekey events. When the new side has no id, or the node was first labeled at or after the event, the P94 result is unchanged. Today no published event changes class; the basis is listed in `gpu-price-changes-node-ids.json` `definitions.bases`.

## Receipt `daily_snapshot_url` (T48)

`optimize_stack`, `optimize_agent_stack` and `estimate_job_cost` receipts carry `feed_revision.daily_snapshot_url`. Type: string URL, or `null`. `null` means the public snapshot for that date is not published yet. In `REPO_LINKS=self` the intended path is `https://thelanternworks.com/data/snapshots/YYYY-MM-DD.json`; that path is gated off by default in `core/repo_links.py` until it is serving the daily files. The schema allows `null` (additive).
