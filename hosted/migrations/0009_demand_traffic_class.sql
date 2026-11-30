-- Stats DB (lantern-works-hosted-mcp-stats). Apply once (Mart), then 0010, then redeploy the worker. Do not re-apply.
-- Adds traffic_class to demand's primary key (SQLite/D1 cannot ALTER an existing PRIMARY KEY in place).
-- Existing rows are copied as traffic_class='legacy' (ref was never stored, so they cannot be backfilled).
-- Gauge nit (c): copy first, compare row counts, abort if they differ; never DROP before the copy is verified.
-- A second apply is refused if traffic_class is already present, so a re-run cannot rewrite classes to 'legacy'.

-- Refuse if already migrated.
DROP TABLE IF EXISTS _0009_already;
CREATE TABLE _0009_already (
  already INTEGER NOT NULL CHECK (already = 0)
);
INSERT INTO _0009_already (already)
  SELECT COUNT(*) FROM pragma_table_info('demand') WHERE name = 'traffic_class';
DROP TABLE _0009_already;

-- Staging only; demand still holds the live rows until the count check passes.
DROP TABLE IF EXISTS demand_v2;
CREATE TABLE demand_v2 (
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

-- Abort unless the copy is complete. On failure, `demand` is left untouched.
DROP TABLE IF EXISTS _0009_count_guard;
CREATE TABLE _0009_count_guard (
  ok INTEGER NOT NULL CHECK (ok = 1)
);
INSERT INTO _0009_count_guard (ok)
  SELECT CASE WHEN (SELECT COUNT(*) FROM demand) = (SELECT COUNT(*) FROM demand_v2) THEN 1 ELSE 0 END;
DROP TABLE _0009_count_guard;

DROP TABLE demand;
ALTER TABLE demand_v2 RENAME TO demand;
