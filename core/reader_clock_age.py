"""P93 (gigawatt, Colony 3ddecd3e, comment 0bb0ed38): feed age at read time, on the reader's clock,
kept separate from build lag (P89 feed_lag_minutes).

Two different ages:
- Build lag (static, in gpu-prices.json): feed_lag_minutes = feed_updated_at - newest_row_checked_at.
  It is fixed once the file is built and does not grow afterwards.
- Age at read time (MCP response only): feed_age_seconds = served_at - feed_updated_at, where served_at
  is the MCP server's clock when it builds the response. It grows while the published file stays the same.

served_at is the wall clock at request time. It deliberately does not follow LW_AVAIL_NOW, which pins the
build / availability clock (tests and rebuilds pin it to feed_updated_at, which would make every read look
0 seconds old). Tests inject the clock with `now=`.

Display only. Stale / held_stale gates, stock_read_state (P82) and ranking do not read these fields.
A missing or unparseable stamp gives null with a reason, never 0.
"""
from __future__ import annotations

from datetime import datetime, timezone

READER_CLOCK = "reader_clock"
READER_CLOCK_KEYS = (
    "served_at",
    "served_at_basis",
    "feed_age_seconds",
    "feed_age_minutes",
    "feed_age_basis",
    "feed_age_null_reason",
)
FEED_AGE_NULL_REASONS = (
    "no_feed_updated_at",
    "unparseable_feed_updated_at",
    "served_at_before_feed_updated_at",
)

# Static documentation block for gpu-prices.json. Constant text only: no computed age, so the file stays
# byte-stable across regenerations and never carries a read-time value.
STATIC_DOC = {
    "build_lag": "feed_lag_minutes (P89) = feed_updated_at - newest_row_checked_at, in minutes. How old the newest "
                 "price-row check was when this file was built. Static: it does not grow after publication.",
    "age_at_read_time": "feed_age_seconds = your clock when you read this file - feed_updated_at, in seconds. Not "
                        "stored in this file, because a stored value would be frozen at build time.",
    "mcp": "MCP compare_gpu_prices, find_available_gpus, estimate_job_cost and get_price_changes return served_at "
           "(the MCP server's clock when the response was built, served_at_basis reader_clock) with "
           "feed_age_seconds and feed_age_minutes (served_at - feed_updated_at, feed_age_basis reader_clock). "
           "If your own clock differs from the server's, recompute from served_at or feed_updated_at.",
    "missing_stamp": "A missing or unparseable feed_updated_at gives feed_age_seconds null with "
                     "feed_age_null_reason; never 0.",
    "docs": "https://thelanternworks.com/docs/GPU-PRICES-FIELDS.md",
}
STATIC_KEY = "reader_clock_age"


def _parse(raw) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        ts = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def request_clock(now: datetime | None = None) -> datetime:
    """The reader's clock for this response: injected `now` (tests) or the wall clock. Never LW_AVAIL_NOW."""
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def reader_clock_age_fields(feed: dict | None, now: datetime | None = None) -> dict:
    """served_at + feed_age_seconds / feed_age_minutes for one MCP response. Pure apart from the clock."""
    served = request_clock(now)
    out = {
        "served_at": served.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "served_at_basis": READER_CLOCK,
        "feed_age_seconds": None,
        "feed_age_minutes": None,
        "feed_age_basis": None,
        "feed_age_null_reason": None,
    }
    raw = feed.get("feed_updated_at") if isinstance(feed, dict) else None
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        out["feed_age_null_reason"] = "no_feed_updated_at"
        return out
    feed_ts = _parse(raw)
    if feed_ts is None:
        out["feed_age_null_reason"] = "unparseable_feed_updated_at"
        return out
    secs = (served - feed_ts).total_seconds()
    if secs < 0:
        # Server clock behind the feed stamp (clock skew): do not publish a negative or zero age.
        out["feed_age_null_reason"] = "served_at_before_feed_updated_at"
        return out
    out["feed_age_seconds"] = int(secs)
    out["feed_age_minutes"] = round(secs / 60.0, 1)
    out["feed_age_basis"] = READER_CLOCK
    return out


def static_doc() -> dict:
    """Copy of the static documentation block for gpu-prices.json."""
    return dict(STATIC_DOC)
