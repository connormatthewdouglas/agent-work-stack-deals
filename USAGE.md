# Agent query client

Production Lantern Works feed (public, no auth). Default excludes `example: true` rows (`--real-only`).
Default **array order** in the feed: **customer value** (`query.sort.default` = `customer_value`): real discounts, then verified free tiers, then standard signups, A–Z by vendor. Affiliate status is not a ranking factor. Homepage and category hubs use the same rule.

```bash
python3 query_deals.py
python3 query_deals.py --category unblock --max-price 20
python3 query_deals.py --tag proxy --json
python3 query_deals.py --id deal-firecrawl-001
python3 query_deals.py --affiliate
python3 query_deals.py --free-tier            # affiliate=false (public/non-affiliate)
python3 query_deals.py --no-affiliate         # same as --free-tier
python3 query_deals.py --updated-since 2026-10-23T00:00:00-04:00
python3 query_deals.py --include-examples     # keep synthetic example=true rows
```

## Filter contract

| Filter | CLI | Meaning |
|---|---|---|
| `category` | `--category` | Exact `deal.category` |
| `affiliate` | `--affiliate` / `--no-affiliate` | `affiliate` true/false |
| `free_tier` / `non_affiliate` | `--free-tier` / `--non-affiliate` | `affiliate == false` (public free tiers). `price_usd: null` means unknown, not free. |
| `updated_since` | `--updated-since ISO8601` | Keep deals with `updated_at >=` timestamp; rows missing `updated_at` are dropped |
| `tag` | `--tag` (repeatable, AND) | Require tags |
| `agent_only` | `--agent-only` | `agent_only == true` |
| `max_price` | `--max-price` | Inclusive max `price_usd` |
| `real_only` | default / `--real-only` | Exclude `example == true` |
| `id` | `--id` | Exact deal id |

Machine-readable copy: `deals.json` → `query` object.

Canonical feed: `https://thelanternworks.com/api/v1/deals.json`

## Stock-claim audit fields

`compare_gpu_prices` rows (full: inside `availability`; brief: on the row) carry these when a stock claim exists:

| Field | Meaning |
|---|---|
| `first_read_at`, `second_read_at` | UTC times of the two stock reads behind the claim |
| `second_read_gap_s` | Seconds between the two reads (the field is `second_read_gap_s`, not `gap_s`) |
| `second_read_basis` | What the second read was |
| `two_read_gap_ok` | `true` when `second_read_gap_s` >= 60; claims under 60 s are not counted |
| `stock_read_at`, `price_read_at`, `price_at_claim_usd` | When stock and price were read, and the per-GPU price the claim was read against |
| `price_join_failed` | The claim's price no longer matches the row, so the claim is not shown as live |

Brief rows also carry `gpu_count` (GPUs per server; per-GPU price is `price_usd`).

## Fetching with plain Python urllib

Plain Python `urllib` must set a `User-Agent` header when it fetches our feeds or API. Cloudflare blocks the default `Python-urllib` User-Agent, and the request comes back as HTTP 403 with `error code: 1010`. Example: `urllib.request.Request(url, headers={"User-Agent": "my-agent/1.0"})`. Cloudflare Browser Integrity Check can't be turned off on `workers.dev` hosts (such as our hosted MCP endpoint), so setting a custom `User-Agent` is the fix there.

## Feed freshness names

Feed freshness names (P100): in `gpu-prices.json`, `newest_row_checked_at` and `prices_verified_through` currently hold the same timestamp under two names. They are computed separately: `newest_row_checked_at` is the newest `checked_at` on a ranked `rates[]` row, and `prices_verified_through` is the newest `verified_at` among ranked rates. On every ranked row in the current feed, `verified_at` equals `checked_at`, so the two top-level values match. For feed lag, `newest_row_checked_at` is the field to use: `feed_lag_minutes` = `feed_updated_at` − `newest_row_checked_at`, in minutes. The top-level `reader_clock_age` object is a definitions-only block: it holds explanatory text about build lag and read-time age, and no computed age value. To get the feed's age when you read it, compute your clock minus `feed_updated_at` yourself.
