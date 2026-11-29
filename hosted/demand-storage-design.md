# Demand storage design (needs Frosty's OK before any migration)

SAMPLE / internal. Not applied. No remote D1 command was run.

The hosted stats D1 (`lantern-works-hosted-mcp-stats`) already has:

```sql
-- hosted/schema.sql and hosted/migrations/0005_demand.sql
CREATE TABLE IF NOT EXISTS demand (
  day TEXT NOT NULL,
  tool TEXT NOT NULL,
  gpu_family TEXT NOT NULL,
  region_group TEXT NOT NULL,
  price_tier TEXT NOT NULL,
  cheapest_provider TEXT NOT NULL,
  n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, tool, gpu_family, region_group, price_tier, cheapest_provider)
);
```

There is no JSON column, no offers column, and no per-call id. `hits` already stores `day × kind × name × ref × ua_class × src_class × n` (no cheapest provider, no GPU, no price). Retention for `demand` and `hits` is 120 UTC days (`demand.RETENTION_DAYS`).

Frosty approved adding these tables (via Bjorn's card). Implemented on `core/demand-migrations` as `0009_demand_traffic_class.sql` and `0010_demand_shown.sql`. Not applied to live D1 in this change (Mart applies and deploys). 0009 copies existing rows as `legacy`, checks that old and new counts match, and only then drops the old table.

## 1) `traffic_class` on `demand` (so tagged rows stay in the table)

**Why.** Headline filtering is now done in `demand.traffic_class(ref, ua_class, src_class)` and `excluded()`: house, CI/QA/smoke/`t<N>`, known-bot, `ref=mcp-registry`, and `readonly-*` are not written to `demand`. They remain countable only on `hits`. To keep tagged demand rows in the same table (cheapest-provider counts split by class, nothing omitted at write time), `demand` needs a new primary-key column. SQLite/D1 cannot add a column to an existing PRIMARY KEY in place.

**Closed vocabulary** (never a raw User-Agent or free-text ref): `external`, `mcp-registry`, `readonly`, `house`, `ci`, `known-bot`.

**Migration SQL (proposed, not applied):**

```sql
-- hosted/migrations/0009_demand_traffic_class.sql  (DO NOT APPLY without Frosty's OK)
-- Additive: copy existing rows as traffic_class='legacy' (their ref is not stored, so they cannot be backfilled).
CREATE TABLE IF NOT EXISTS demand_v2 (
  day TEXT NOT NULL,
  tool TEXT NOT NULL,
  gpu_family TEXT NOT NULL,
  region_group TEXT NOT NULL,
  price_tier TEXT NOT NULL,
  cheapest_provider TEXT NOT NULL,
  traffic_class TEXT NOT NULL DEFAULT 'legacy',
  n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, tool, gpu_family, region_group, price_tier, cheapest_provider, traffic_class)
);
INSERT INTO demand_v2 (day, tool, gpu_family, region_group, price_tier, cheapest_provider, traffic_class, n)
  SELECT day, tool, gpu_family, region_group, price_tier, cheapest_provider, 'legacy', n FROM demand;
DROP TABLE demand;
ALTER TABLE demand_v2 RENAME TO demand;
```

**Headline:** `SUM(n) WHERE traffic_class = 'external'`. Tagged classes stay queryable. Existing rows become `legacy` and stay out of the headline until they age out (120 days).

**Size.** `traffic_class` is a short enum (≤12 bytes). Row count grows only where two classes previously shared one cell; total `n` is unchanged. Current volume is tens of rows per week (54 distinct cells, 205 counted calls over 18 days in the 2026-11-28 export). Well under D1 free-tier size even at 120 days.

**Retention.** Keep 120 UTC days, same delete in `stats()`: `DELETE FROM demand WHERE day < cut`.

**Worker change.** `record()` would INSERT/UPSERT including `traffic_class(...)`. `stats()` would return `demand_daily` (external only) and `demand_daily_by_class` (all classes). Tests already lock the current seven-column schema (`PRAGMA table_info`), so they would be updated only if this migration is approved.

## 2) Competitor offers and prices shown on each call

**Why this cannot be done with zero schema change.** The only demand columns are the six-dimension key plus `n`. None is a JSON blob. Encoding offers into `cheapest_provider` or another vocabulary field would break existing aggregates. `hits` has no result list and no price. Therefore this needs a new table or a new column.

**Recommended shape: one row per counted call, offers as a capped JSON array of *our* answer rows (not caller text).** A per-offer child table without a call id cannot group “shown alongside” rows. A daily aggregate of `(cheapest, competitor, price)` also cannot reconstruct the set shown on a single call.

```sql
-- proposed, not applied: hosted/migrations/0010_demand_shown.sql
CREATE TABLE IF NOT EXISTS demand_shown (
  day TEXT NOT NULL,
  tool TEXT NOT NULL,
  gpu_family TEXT NOT NULL,
  region_group TEXT NOT NULL,
  traffic_class TEXT NOT NULL,
  cheapest_provider TEXT NOT NULL,
  price_tier TEXT NOT NULL,
  -- JSON array, max 5 objects, only fields from OUR result rows / published feed:
  -- [{"rank":2,"provider":"RunPod","price_tier":"on-demand","hourly_usd":2.89}, ...]
  -- rank 1 is also implied by cheapest_provider + price_tier; include it in the array
  -- so one document is the full shown set. No caller args, no free text, no IPs, no UA.
  shown TEXT NOT NULL,
  n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, tool, gpu_family, region_group, traffic_class, cheapest_provider, price_tier, shown)
);
```

**Columns / field rules.**

- Dimensions match `demand` plus `traffic_class`, plus `shown` (JSON text).
- `shown`: JSON array, cap **5** results (the tool's usual short list). Each element: `rank` (int), `provider` (same allowlist as `cheapest_provider`, ≤60 chars, no control characters), `price_tier` (existing closed vocabulary, or `unknown`/`none`), `hourly_usd` (number from our result's hourly field, or omit if the tool only has a job subtotal — then `compute_subtotal_usd` as a number, never a formatted string).
- UPSERT still uses `n = n + 1` when two calls in a day share the exact same shown set (identical ranking and prices). In practice many rows will have `n=1`.
- Do not store raw arguments, deal URLs, or unbucketed region strings beyond `region_group`.

**Size.** Upper bound ≈ (counted GPU tool calls in 120 days) rows. At the 2026-11-28 rate (~11 counted calls/day including registry, or ~5/day after the new headline filter) that is on the order of 600–1,400 rows at 120 days, each `shown` ≤ about 500 bytes. Small for D1. If volume grows, the same 120-day delete applies: `DELETE FROM demand_shown WHERE day < cut`.

**Retention.** 120 UTC days, same clock as `demand`.

**Worker change.** After a successful GPU tool call, `demand.record` (or a sibling `record_shown`) would write the capped `shown` array from `out["results"]` / the optimize_agent_stack GPU line's alternatives, only when `traffic_class` is being recorded (all classes if (1) is approved; external only otherwise). `stats()` would include `demand_shown` or a separate endpoint; do not attach it to public `stats.json` without a privacy review.

**What this still would not do.** It would not backfill history (the existing `demand` table has no offers). It would not record stdio/PyPI installs. It would not replace `/go/` click logs.

**Approval required before:** adding `0009` / `0010` under `hosted/migrations/`, changing `schema.sql`, or running `wrangler d1 execute --remote`.
