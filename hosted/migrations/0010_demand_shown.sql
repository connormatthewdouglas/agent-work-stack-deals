-- Stats DB (lantern-works-hosted-mcp-stats). Additive. Apply once (Mart), after 0009, then redeploy the worker.
-- One row per counted GPU-tool call's shown set: a capped JSON array (max 5) of OUR result rows
-- (rank, provider, price_tier, hourly_usd or compute_subtotal_usd). No caller args, free text, IPs or UA.
-- 120 UTC day retention is applied in demand.stats(), same clock as demand.

CREATE TABLE IF NOT EXISTS demand_shown (
  day TEXT NOT NULL,
  tool TEXT NOT NULL,
  gpu_family TEXT NOT NULL,
  region_group TEXT NOT NULL,
  traffic_class TEXT NOT NULL,
  cheapest_provider TEXT NOT NULL,
  price_tier TEXT NOT NULL,
  shown TEXT NOT NULL,
  n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, tool, gpu_family, region_group, traffic_class, cheapest_provider, price_tier, shown)
);
