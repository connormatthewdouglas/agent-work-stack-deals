-- Stats DB (lantern-works-hosted-mcp-stats). Additive. Apply once (Mart), after Frosty approves, then redeploy the worker.
-- Public price-correction reports from POST /report-price. No raw IP, email or contact field.
-- Abuse control: daily-salted hash (same caller_salts as callers.py) plus 5 reports per hash per UTC day.
-- 180 UTC day retention is applied in price_reports.record() / stats().

CREATE TABLE IF NOT EXISTS price_reports (
  id TEXT NOT NULL PRIMARY KEY,
  created_at TEXT NOT NULL,
  day TEXT NOT NULL,
  rate_id TEXT,
  series_key TEXT,
  provider TEXT,
  gpu TEXT,
  tier TEXT,
  price_seen REAL,
  observed_at TEXT,
  reason TEXT NOT NULL,
  note TEXT,
  src_class TEXT,
  traffic_class TEXT,
  h TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS price_reports_day_h ON price_reports(day, h);
CREATE INDEX IF NOT EXISTS price_reports_created_at ON price_reports(created_at);
