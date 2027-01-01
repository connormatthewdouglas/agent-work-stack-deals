"""Filter + rank logic for the Lantern Works public deal feed.

Stdlib only. Ranking is by customer value: offer type (verified_discount > free_tier > others),
query relevance, known price, and verified_at freshness. Affiliate status and any commission or
payout data are never ranking inputs, and only an allow-list of public fields is ever returned.
"""
from __future__ import annotations

import re
import base64
import json
import os
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import arg_hints


def usd(x) -> str:
    """Gauge G7: at least 2 decimals, up to 4 when the source has them ($2.60, $0.555, $0.8045)."""
    t = f"{float(x):.4f}".rstrip("0")
    return "$" + (t + "0" * (2 - len(t.split(".")[1])))

VERSION = "0.6.10"  # package version (pyproject + server.json must match; tests enforce)
# Non-identifying: product/version only, no host, user, or install id.
USER_AGENT = f"lantern-works-deals-mcp/{VERSION} (pypi-client)"  # T51: distinct UA for the installed client's own fetches
FEED_URL = "https://thelanternworks.com/api/v1/deals.json"
GPU_PRICES_URL = "https://thelanternworks.com/api/v1/gpu-prices.json"
STACK_PRICING_URL = "https://thelanternworks.com/api/v1/stack-pricing.json"
GPU_HISTORY_URL = "https://thelanternworks.com/api/v1/gpu-prices/history.json"
GPU_CHANGES_URL = "https://thelanternworks.com/api/v1/gpu-price-changes.json"
REFRESH_UTC = (10, 23)  # .github/workflows/gpu-refresh.yml cron "23 10 * * *"
OFFER_TYPES = ("verified_discount", "listed_discount", "free_tier", "trial", "standard_referral", "credit_only_referral")
OFFER_TYPE_SCORE = {"verified_discount": 3.0, "free_tier": 2.5, "trial": 1.0, "listed_discount": 1.0,
                    "standard_referral": 0.0, "credit_only_referral": -0.5}
# Allow-list: anything not here (e.g. commission/payout/internal fields) is dropped.
PUBLIC_FIELDS = ("id", "title", "advertiser", "category", "offer_type", "tags", "affiliate", "agent_only",
                 "price_usd", "list_price_usd", "currency", "unit", "billing_period", "promo_code",
                 "redeem_url", "expires_at", "verified_at", "updated_at", "agent_instructions",
                 "docs_url", "source_url", "pricing_note", "claim_note", "signup", "signup_note", "price_null_reason", "tracked_url",
                 "disclosure", "plain_url")
SUMMARY_FIELDS = ("id", "title", "advertiser", "category", "offer_type", "price_usd", "unit",
                  "verified_at", "redeem_url", "affiliate", "signup", "price_null_reason", "source_url",
                  "disclosure", "plain_url")
NO_CITED_PRICE = "no cited price"


def cite_guard(deal: dict) -> dict:
    """Gauge rel053/Fly: a price with no source_url plus check date (verified_at/checked_at) is never served. Such a deal
    gets price_usd/list_price_usd null and an additive price_null_reason, so an uncited 0 never reads as free."""
    if not isinstance(deal, dict) or (deal.get("source_url") and (deal.get("verified_at") or deal.get("checked_at"))):
        return deal
    return {**deal, "price_usd": None, "list_price_usd": None, "price_null_reason": NO_CITED_PRICE}


# /go/<deal-id> click redirect (telemetry worker): 302s to the deal's stored redeem_url, counting day x deal x src
# (no IP, cookie or id). Additive field: redeem_url stays the direct link.
GO_BASE = "https://lantern-works-telemetry.lantern-works.workers.dev/go/"


def tracked_url(deal: dict, src: str) -> str | None:
    if not isinstance(deal, dict) or not deal.get("id") or not deal.get("redeem_url") or deal.get("example"):
        return None
    return f"{GO_BASE}{deal['id']}?src={src}"


def _with_tracked(deal: dict, src: str) -> dict:
    t = tracked_url(deal, src)
    return {**deal, "tracked_url": t} if t else deal


def cite_guard_feed(feed: dict) -> dict:
    return {**feed, "deals": [_with_tracked(cite_guard(d), "feed") for d in feed.get("deals") or []]}


MAX_LIMIT = 25
DEFAULT_LIMIT = 10
CACHE_TTL_S = 300


class DealError(Exception):
    def __init__(self, code: str, message: str, reason: str | None = None):
        super().__init__(message)
        self.code, self.message = code, message
        self.reason = reason  # machine-readable cause for callers (e.g. "min_gpus": every row needs more GPUs)

    def to_dict(self) -> dict:
        return {"error": {"code": self.code, "message": self.message}}


STALE_CURRENT_MAX_S = 3600  # T45 policy: after a failed refresh, cached data serves *current* answers for at most 1 h


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z") if ts else None


from contextvars import ContextVar as _ContextVar
from contextlib import contextmanager as _contextmanager

_QUERY_FEEDS = _ContextVar("price_query_loaded_feeds", default=None)


@_contextmanager
def record_query_feeds(enabled: bool = True):
    """Remember feeds a query already read; recording never loads or refreshes a feed."""
    if not enabled:
        token = _QUERY_FEEDS.set(_QUERY_FEEDS.get())
        try:
            yield
        finally:
            _QUERY_FEEDS.reset(token)
        return
    parent = _QUERY_FEEDS.get()
    recorded = {}
    token = _QUERY_FEEDS.set(recorded)
    try:
        yield
    finally:
        _QUERY_FEEDS.reset(token)
        if parent is not None:
            parent.update(recorded)


class FeedLoader:
    """Fetch the public feed with a short in-memory cache. LANTERN_DEALS_FILE overrides (tests/offline).

    T45: every refresh attempt is recorded. If a refresh fails (outage) or returns an unusable feed (partial
    refresh), the last good copy is served and status() reports retrieval="degraded" with the last successful
    retrieval time and the failure. Current-price loaders (CURRENT=True) refuse cached data whose last successful
    retrieval is older than STALE_CURRENT_MAX_S (feed_unavailable); history loaders keep serving it. A later
    successful refresh clears the degraded state. Price verification times stay in the feed's own fields."""

    DEFAULT_URL, URL_ENV, FILE_ENV, LIST_KEY, LABEL = FEED_URL, "LANTERN_DEALS_URL", "LANTERN_DEALS_FILE", "deals", "deal feed"
    CURRENT = True

    def __init__(self, url: str | None = None, file: str | None = None, ttl: float = CACHE_TTL_S, clock=None):
        self.url = url or os.environ.get(self.URL_ENV, self.DEFAULT_URL)
        self.file = file or os.environ.get(self.FILE_ENV) or None
        self.ttl = ttl
        self.clock = clock or time.time
        self._cache: tuple[float, dict] | None = None   # (wall time of last successful retrieval, feed)
        self._attempt_at: float | None = None
        self._outcome: str | None = None

    def _fetch(self) -> Any:
        if self.file:
            return json.loads(Path(self.file).read_text(encoding="utf-8"))
        req = urllib.request.Request(self.url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))

    def status(self) -> dict:
        ok_at = self._cache[0] if self._cache else None
        degraded = self._outcome not in (None, "ok")
        age = round(self.clock() - ok_at) if ok_at else None
        return {"feed": self.LABEL, "retrieval": "degraded" if degraded else ("ok" if ok_at else "not_loaded"),
                "last_successful_retrieval_at": _iso(ok_at), "last_refresh_attempt_at": _iso(self._attempt_at),
                "last_refresh_outcome": self._outcome, "stale_cache": bool(degraded and ok_at), "cache_age_s": age}

    def load(self) -> dict:
        recorded = _QUERY_FEEDS.get()
        if recorded is None:
            return self._load()
        try:
            feed = self._load()
        except Exception:
            recorded[self.LIST_KEY] = None
            raise
        recorded[self.LIST_KEY] = feed
        return feed

    def _load(self) -> dict:
        now = self.clock()
        if self._cache and self._outcome == "ok" and now - self._cache[0] < self.ttl:
            return self._cache[1]
        self._attempt_at = now
        try:
            feed = self._fetch()
            if not isinstance(feed, dict) or not isinstance(feed.get(self.LIST_KEY), list):
                raise DealError("feed_invalid", f"Feed is missing a {self.LIST_KEY}[] array")
        except Exception as e:  # network, file, JSON or shape errors
            code = e.code if isinstance(e, DealError) else "feed_unavailable"
            self._outcome = ("invalid" if code == "feed_invalid" else "failed") + f": {type(e).__name__}"
            if self._cache:  # serve the last good copy, visibly degraded
                age = now - self._cache[0]
                if self.CURRENT and age > STALE_CURRENT_MAX_S:
                    raise DealError("feed_unavailable",
                                    f"Could not refresh {self.LABEL} ({self._outcome}); last successful retrieval "
                                    f"{_iso(self._cache[0])} is {int(age // 60)} min old, past the "
                                    f"{STALE_CURRENT_MAX_S // 60} min limit for current prices") from None
                return self._cache[1]
            if code == "feed_invalid":
                raise DealError("feed_invalid", f"Feed is missing a {self.LIST_KEY}[] array") from None
            raise DealError("feed_unavailable", f"Could not load {self.LABEL}: {type(e).__name__}") from None
        self._cache = (now, feed)
        self._outcome = "ok"
        return feed

    def deals(self) -> list[dict]:
        return [cite_guard(d) for d in self.load()["deals"] if isinstance(d, dict) and not d.get("example")]


class GpuPricesLoader(FeedLoader):
    """The published /api/v1/gpu-prices.json (same file the site serves). LANTERN_GPU_PRICES_FILE overrides."""
    DEFAULT_URL, URL_ENV, FILE_ENV, LIST_KEY, LABEL = (GPU_PRICES_URL, "LANTERN_GPU_PRICES_URL",
                                                       "LANTERN_GPU_PRICES_FILE", "rates", "GPU prices")



class GpuHistoryLoader(FeedLoader):
    """The published /api/v1/gpu-prices/history.json (daily snapshots as change points). LANTERN_GPU_HISTORY_FILE overrides."""
    DEFAULT_URL, URL_ENV, FILE_ENV, LIST_KEY, LABEL = (GPU_HISTORY_URL, "LANTERN_GPU_HISTORY_URL",
                                                       "LANTERN_GPU_HISTORY_FILE", "series", "GPU price history")
    CURRENT = False  # T45: historical evidence stays readable from cache


class GpuChangesLoader(FeedLoader):
    """The published /api/v1/gpu-price-changes.json (moves between the two latest daily snapshots). LANTERN_GPU_CHANGES_FILE overrides."""
    DEFAULT_URL, URL_ENV, FILE_ENV, LIST_KEY, LABEL = (GPU_CHANGES_URL, "LANTERN_GPU_CHANGES_URL",
                                                       "LANTERN_GPU_CHANGES_FILE", "changes", "GPU price changes")
    CURRENT = False  # T45: historical evidence stays readable from cache


def next_refresh_utc(now: datetime | None = None) -> str:
    """Next scheduled daily price refresh (10:23 UTC). GitHub cron can start a few minutes late."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    nxt = now.replace(hour=REFRESH_UTC[0], minute=REFRESH_UTC[1], second=0, microsecond=0)
    if nxt <= now:
        nxt += timedelta(days=1)
    return nxt.strftime("%Y-%m-%dT%H:%M:%SZ")


def latest_checked_at(values) -> str | None:
    """Newest timestamp among values (ISO strings), returned in UTC."""
    best = None
    for v in values:
        dt = _parse_dt(v)
        if dt and dt.tzinfo and (best is None or dt > best):
            best = dt
    return best.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if best else None



def _prices_feed_for_lag() -> dict | None:
    """The published gpu-prices.json, when it can be loaded without a network fetch. Display only."""
    from pathlib import Path
    import json
    p = Path(__file__).resolve().parents[1] / "api" / "v1" / "gpu-prices.json"
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def freshness(data_checked_at: str | None, now: datetime | None = None, feed: dict | None = None) -> dict:
    since = (data_checked_at or "")[:10] or None
    out = {"data_checked_at": data_checked_at, "next_refresh_utc": next_refresh_utc(now),
            "refresh_hint": "Prices refresh daily; call get_price_changes(" + (f"since='{since}'" if since else "") +
                            ") to see what moved."}
    if feed is not None:
        from .offer_identity import feed_lag_fields
        out.update(feed_lag_fields(feed))
    return out


CHANGE_KINDS = ("down", "up", "new", "removed", "same", "resize", "rekey")

# P83 (additive): both deltas on every change row. Feed events name the sides old_/new_; MCP rows name them from_/to_.
_DELTA_MAP = (("per_gpu_delta_usd", "per_gpu_delta_usd"), ("old_min_gpu_count", "from_min_gpu_count"),
              ("new_min_gpu_count", "to_min_gpu_count"), ("old_min_bill_usd_per_hour", "from_min_bill_usd_per_hour"),
              ("new_min_bill_usd_per_hour", "to_min_bill_usd_per_hour"), ("min_bill_delta_usd", "min_bill_delta_usd"),
              ("min_bill_delta_pct", "min_bill_delta_pct"), ("aggregate", "aggregate"),
              ("composition_changed", "composition_changed"), ("offer_count_before", "offer_count_before"),
              ("offer_count_after", "offer_count_after"), ("offer_count_delta", "offer_count_delta"),
              ("host_cohort_basis", "host_cohort_basis"), ("hosts_shared", "hosts_shared"), ("hosts_added", "hosts_added"),
              ("hosts_removed", "hosts_removed"), ("cohort_median_old_usd", "cohort_median_old_usd"),
              ("cohort_median_new_usd", "cohort_median_new_usd"), ("cohort_delta_usd", "cohort_delta_usd"),
              ("cohort_delta_pct", "cohort_delta_pct"), ("cohort_unavailable_reason", "cohort_unavailable_reason"),
              # P81: feed old_node_id/new_node_id (P83 old_/new_ convention); MCP from_node_id/to_node_id
              ("old_node_id", "from_node_id"), ("new_node_id", "to_node_id"), ("same_node", "same_node"),
              ("old_node_id_null_reason", "from_node_id_null_reason"),
              ("new_node_id_null_reason", "to_node_id_null_reason"),
              # P94: why the old-side node_id is missing (structural / collector_gap / null) and the rule that decided it
              ("old_node_id_null_cause", "from_node_id_null_cause"),
              ("old_node_id_null_cause_basis", "from_node_id_null_cause_basis"),
              # P89: offer id + checked_at on each side (feed old_/new_; MCP from_/to_)
              ("old_offer_id", "from_offer_id"), ("new_offer_id", "to_offer_id"),
              ("old_offer_id_basis", "from_offer_id_basis"), ("new_offer_id_basis", "to_offer_id_basis"),
              ("old_offer_id_null_reason", "from_offer_id_null_reason"),
              ("new_offer_id_null_reason", "to_offer_id_null_reason"),
              ("old_checked_at", "from_checked_at"), ("new_checked_at", "to_checked_at"),
              ("old_checked_at_basis", "from_checked_at_basis"),
              ("new_checked_at_basis", "to_checked_at_basis"),
              ("same_offer", "same_offer"),
              # P98: departed node's frozen last price (same names on feed and MCP rows)
              ("departed_node_id", "departed_node_id"),
              ("departed_node_last_hourly_usd", "departed_node_last_hourly_usd"),
              ("departed_node_last_hourly_usd_null_reason", "departed_node_last_hourly_usd_null_reason"))


# Departed price last-seen time (additive, MCP change rows): pairs departed_node_last_hourly_usd with the time that
# price was last observed. The departed price is the old snapshot row's own hourly price, so its last-seen time is
# that row's recorded observation stamp, old_checked_at (MCP from_checked_at), copied exactly. Never restamped and
# never taken from the new side; null with a reason when there is no departed price or no recorded stamp.
_DEP_SEEN_NO_STAMP = "departed_node_last_seen_not_recorded"


def _departed_last_seen(c: dict) -> dict:
    if "departed_node_last_hourly_usd" not in c:
        return {}  # event carries no departed-node fields: none are added
    if c.get("departed_node_last_hourly_usd") is None:
        reason = c.get("departed_node_last_hourly_usd_null_reason") or "no_departed_node"
        return {"departed_node_last_seen_at": None, "departed_node_last_seen_at_null_reason": reason}
    ts = c.get("old_checked_at")
    if isinstance(ts, str) and ts:
        return {"departed_node_last_seen_at": ts, "departed_node_last_seen_at_null_reason": None}
    return {"departed_node_last_seen_at": None, "departed_node_last_seen_at_null_reason": _DEP_SEEN_NO_STAMP}


def _delta_row(c: dict) -> dict:
    return {**{dst: c[src] for src, dst in _DELTA_MAP if src in c}, **_departed_last_seen(c)}


def _key_vram(key: str | None):
    parts = (key or "").split("|")
    return parts[3] if len(parts) >= 5 and parts[3] not in ("", "None") else None


def _cursor_page(history: dict, cursor: str, gpu: str | None, kinds: set | None, limit: int) -> tuple[list, dict]:
    """Rows after `cursor`, oldest first (lossless catch-up), plus paging fields."""
    from .ids import decode_cursor, encode_cursor
    c = decode_cursor(cursor)
    if c is None:
        raise DealError("invalid_cursor", "cursor is not a valid get_price_changes cursor; pass next_cursor exactly as returned")
    events = sorted((e for e in history.get("changes") or [] if isinstance(e.get("seq"), int)), key=lambda e: e["seq"])
    by_seq = {e["seq"]: e for e in events}
    last_seq = events[-1]["seq"] if events else 0
    anchor = by_seq.get(c["seq"])
    if c["seq"] > last_seq or (c["seq"] > 0 and (anchor is None or anchor.get("event_id") != c["eid"])):
        day = (c.get("eid") or "").split(":")[0] or history.get("first_snapshot")
        raise DealError("cursor_expired",
                        f"cursor no longer matches the published history (rebuilt or rolled back). Re-sync with "
                        f"get_price_changes(since='{day}') and dedupe by event_id; then continue with its next_cursor.")
    out, scanned_to, more = [], c["seq"], False
    for e in events:
        if e["seq"] <= c["seq"]:
            continue
        row = _history_row(e)
        if gpu and gpu.lower() not in (row.get("gpu") or "").lower():
            scanned_to = e["seq"]
            continue
        if kinds and row["direction"] not in kinds:
            scanned_to = e["seq"]
            continue
        if len(out) >= limit:
            more = True
            break
        out.append(row)
        scanned_to = e["seq"]
    nxt = encode_cursor(scanned_to, by_seq[scanned_to]["event_id"] if scanned_to else None)
    return out, {"next_cursor": nxt, "has_more": more, "order": "oldest first (seq ascending)", "last_seq": last_seq}


def _direction(a, b, kind=None):
    if kind in ("resize", "rekey"):
        return kind
    if a is not None and b is not None:
        return "down" if b < a else "up" if b > a else "same"
    return kind if kind in ("new", "removed") else "new" if a is None else "removed"


def _history_row(c: dict) -> dict:
    r = {"date": c.get("date"), "event_id": c.get("event_id"), "seq": c.get("seq"), "key": c.get("key"),
         "rate_id": c.get("rate_id"), "snapshot_id": c.get("snapshot_id"), "vendor": c.get("vendor"), "gpu": c.get("gpu"),
         "tier": c.get("tier"), "vram_gb": c.get("vram_gb"), "from_hourly_usd": c.get("from_hourly_usd"),
         "to_hourly_usd": c.get("to_hourly_usd"), "change_pct": c.get("change_pct"),
         "status": c.get("status"), "source_url": c.get("source_url"),
         # P46 (additive): last check at the previous price and days to the check that showed the new one (null if unknown)
         "last_verified_before": c.get("last_verified_before"), "gap_days": c.get("gap_days"),
         # P45 (additive)
         "composition_flag": c.get("composition_flag"),
         **_delta_row(c),  # P83 (additive)
         **({k: c[k] for k in ("lowest_offer_usd", "offer_count", "previous_lowest_offer_usd", "previous_offer_count") if k in c})}
    r["direction"] = _direction(r["from_hourly_usd"], r["to_hourly_usd"])
    if c.get("event_type") == "rekey":  # P92 (additive): explicit rekey event, never an up/down price move
        r["direction"] = "rekey"
        r.update({k: c.get(k) for k in ("event_type", "old_key", "new_key", "at", "reason", "proof", "old_rate_id",
                                        "seq_null_reason")})
    return r


def price_changes(latest: dict | None, history: dict | None, since: str | None = None, gpu: str | None = None,
                  limit: int = 50, cursor: str | None = None, kinds: list[str] | None = None,
                  tier_history: dict | None = None) -> dict:
    from . import quantity_pricing as _qp
    out = _price_changes(latest, history, since, gpu, limit, cursor, kinds)
    try:
        _qp.annotate_changes(out, history if isinstance(history, dict) and history.get("series") else tier_history)
    except Exception:  # noqa: BLE001  display-only fields never turn an answer into an error
        pass
    try:
        from .change_labels import annotate as _label_changes
        _label_changes(out, history if isinstance(history, dict) and history.get("series") else tier_history, latest)
    except Exception:  # noqa: BLE001  display-only fields never turn an answer into an error
        pass
    return out


def _price_changes(latest: dict | None, history: dict | None, since: str | None = None, gpu: str | None = None,
                  limit: int = 50, cursor: str | None = None, kinds: list[str] | None = None) -> dict:
    """GPU price moves among tracked providers. since=None: the latest daily move (/api/v1/gpu-price-changes.json);
    since='YYYY-MM-DD': every move on or after that date (/api/v1/gpu-prices/history.json), newest first.
    cursor: every history event after the cursor, oldest first, with next_cursor/has_more (lossless watchers).
    kinds: optional subset of down/up/new/removed/same/resize/rekey."""
    from .ids import encode_cursor, event_id, rate_id
    if since is not None:
        try:
            since = date.fromisoformat(str(since)[:10]).isoformat()
        except ValueError:
            raise DealError("invalid_argument", "since must be a date like 2026-10-27") from None
    if cursor is not None and since is not None:
        raise DealError("invalid_argument", "pass either cursor or since, not both")
    if isinstance(kinds, str):
        kinds = [k.strip() for k in kinds.split(",") if k.strip()]
    if kinds:
        bad = [k for k in kinds if k not in CHANGE_KINDS]
        if bad:
            raise DealError("invalid_argument", arg_hints.bad_enum(f"kinds must be among {', '.join(CHANGE_KINDS)}; got {', '.join(map(str, bad))}", bad[0] if bad else "", list(CHANGE_KINDS)))
    kset = set(kinds) if kinds else None
    limit = max(1, min(int(limit or 50), 200))
    paging = None
    if cursor is not None:
        doc = history or {}
        rows, paging = _cursor_page(doc, cursor, gpu, kset, limit)
        window = {"from": rows[0]["date"] if rows else None, "to": doc.get("last_snapshot")}
        src, covered = GPU_HISTORY_URL, {"first_snapshot": doc.get("first_snapshot"), "last_snapshot": doc.get("last_snapshot"),
                                         "snapshot_count": doc.get("snapshot_count")}
    elif since is None:
        doc = latest or {}
        rows = []
        for c in doc.get("changes") or []:
            r = {"date": doc.get("date"), "key": c.get("key"), "vendor": c.get("vendor"), "gpu": c.get("gpu"), "tier": c.get("tier"),
                 "gpu_count": c.get("gpu_count", 1), "from_hourly_usd": c.get("old_hourly_usd"),
                 "to_hourly_usd": c.get("new_hourly_usd"), "change_pct": c.get("pct"), "source_url": c.get("source_url"),
                 "verified_at": c.get("verified_at"),
                 "last_verified_before": c.get("last_verified_before"), "gap_days": c.get("gap_days"),  # P46 (additive)
                 "composition_flag": c.get("composition_flag"),  # P45 (additive)
                 "change_kind": c.get("change_kind"),  # P79 (additive)
                 **_delta_row(c),  # P83 (additive)
                 **({k: c[k] for k in ("lowest_offer_usd", "offer_count", "previous_lowest_offer_usd", "previous_offer_count",
                                        "previous_gpu_count", "previous_key", "min_gpus", "min_rentable_gpu_count",
                                        "min_bill_usd_per_hour", "previous_min_gpus", "previous_min_rentable_gpu_count",
                                        "previous_min_bill_usd_per_hour") if k in c})}
            r["direction"] = _direction(r["from_hourly_usd"], r["to_hourly_usd"], c.get("change"))
            r["rate_id"] = rate_id({**r, "vram_gb": c.get("vram_gb") or _key_vram(c.get("key")),
                                    "billing_unit": c.get("billing_unit") or "hourly"})
            r["event_id"] = event_id(doc.get("date") or "", r["rate_id"], r["direction"])
            rows.append(r)
        window = {"from": doc.get("previous_date"), "to": doc.get("date")}
        src, covered = GPU_CHANGES_URL, None
    else:
        doc = history or {}
        rows = [_history_row(c) for c in doc.get("changes") or [] if (c.get("date") or "") >= since]
        window = {"from": since, "to": doc.get("last_snapshot")}
        src, covered = GPU_HISTORY_URL, {"first_snapshot": doc.get("first_snapshot"), "last_snapshot": doc.get("last_snapshot"),
                                         "snapshot_count": doc.get("snapshot_count")}
    if paging is None:
        if gpu:
            q = gpu.lower()
            rows = [r for r in rows if q in (r.get("gpu") or "").lower()]
        if kset:
            rows = [r for r in rows if r["direction"] in kset]
        rank = {"down": 0, "up": 1, "resize": 2, "rekey": 3, "removed": 4, "new": 5, "same": 6}
        rows.sort(key=lambda r: (r.get("vendor") or "", r.get("gpu") or ""))
        rows.sort(key=lambda r: rank[r["direction"]])
        rows.sort(key=lambda r: r.get("date") or "", reverse=True)
    def _is_price(r):
        # P45: only composition_flag == 'price' (or a non-marketplace row with no flag) is a price move
        if r["direction"] not in ("down", "up"):
            return False
        return r.get("composition_flag") in (None, "price")
    down = sum(_is_price(r) and r["direction"] == "down" for r in rows)
    up = sum(_is_price(r) and r["direction"] == "up" for r in rows)
    added = sum(r["direction"] == "new" for r in rows)
    removed = sum(r["direction"] == "removed" for r in rows)
    resized = sum(r["direction"] == "resize" for r in rows)
    def _classify_change(c: dict) -> str:
        kind = c.get("change")
        if kind is None:
            kind = c.get("direction")
        if c.get("event_type") == "rekey":
            kind = "rekey"
        if kind in ("new", "removed", "resize", "rekey"):
            return kind
        if kind not in ("down", "up"):
            return "unknown"
        flag = c.get("composition_flag")
        if flag in ("composition", "mixed"):
            return flag
        if flag not in (None, "price"):
            return "unknown"
        if c.get("same_node") is False:
            return "replacement"
        if c.get("same_node") is True:
            return kind
        return "unknown"

    _split_labels = (
        ("unknown", "unknown or unclassified"),
        ("new", "new offers or listings"),
        ("replacement", "replacements (different node)"),
        ("down", "same-node price down"),
        ("up", "same-node price up"),
        ("composition", "composition (not a price move)"),
        ("mixed", "mixed (not a price move)"),
        ("resize", "resized"),
        ("rekey", "re-keyed"),
        ("removed", "no longer ranked"),
    )
    _split_counts = {k: 0 for k, _ in _split_labels}
    for _r in rows:
        _split_counts[_classify_change(_r)] += 1
    _split_parts = [f"{_split_counts['unknown']} unknown or unclassified"]
    _split_parts += [f"{_split_counts[k]} {label}" for k, label in _split_labels if k != "unknown" and _split_counts[k]]
    _split_head = ", ".join(_split_parts)

    rekeyed = sum(r["direction"] == "rekey" for r in rows)
    comp_n = sum(r["direction"] in ("down", "up") and r.get("composition_flag") in ("composition", "mixed") for r in rows)
    unk_n = sum(r["direction"] in ("down", "up") and r.get("composition_flag") == "unknown" for r in rows)
    bits = [f"{down} price down", f"{up} price up"]
    if resized:
        bits.append(f"{resized} resized")
    if rekeyed:
        bits.append(f"{rekeyed} re-keyed")
    if comp_n:
        bits.append(f"{comp_n} composition (not a price move)")
    if unk_n:
        bits.append(f"{unk_n} composition unknown (not classified as a price move)")
    bits += [f"{added} newly tracked", f"{removed} no longer tracked"]
    out = {"scope": "tracked providers only (not the whole market); prices per GPU-hour, USD",
           "window": window, "total": len(rows), "count": min(len(rows), limit), "price_drops": down, "price_rises": up,
           "newly_tracked": added, "no_longer_tracked": removed,
           "resizes": resized, "rekeys": rekeyed,
           "composition_changes": comp_n, "composition_unknown": unk_n,
           "changes": rows[:limit], "data_source": src,
           "summary": (_split_head + f" ({len(rows)} tracked GPU change(s)" + (f" for '{gpu}'" if gpu else "") +
                       f" between {window['from']} and {window['to']} in total)."),
           "sorted_by": "date (newest first), then price drops, rises, removals, new rates",
           "note": "'new' = a rate first tracked in this window (no earlier price to compare). Each change cites the vendor source_url it was read from. Confirm on the vendor page before spending. Dedupe on event_id."}
    if paging is not None:
        out.update(paging)
        out["sorted_by"] = "seq ascending (oldest first); save next_cursor only after you have processed these changes"
        out["total"] = out["count"] = len(rows)
        bits = [f"{down} price down", f"{up} price up"]
        if resized:
            bits.append(f"{resized} resized")
        if rekeyed:
            bits.append(f"{rekeyed} re-keyed")
        if comp_n:
            bits.append(f"{comp_n} composition (not a price move)")
        if unk_n:
            bits.append(f"{unk_n} composition unknown (not classified as a price move)")
        out["summary"] = (_split_head + f" ({len(rows)} tracked GPU change(s) after the cursor" + (f" for '{gpu}'" if gpu else "") +
                          " in total)." + (" More available: call again with next_cursor." if paging["has_more"] else ""))
    elif since is not None:
        # Catch-up path for a windowed read: next_cursor sits just before the oldest event in the window, so paging
        # forward with it returns every event (none lost to limit). has_more = rows were cut by limit.
        evs = sorted((e for e in (history or {}).get("changes") or [] if isinstance(e.get("seq"), int)), key=lambda e: e["seq"])
        first = next((e["seq"] for e in evs if (e.get("date") or "") >= since), None)
        if evs:
            start = (first - 1) if first is not None else evs[-1]["seq"]
            prev = next((e for e in evs if e["seq"] == start), None)
            out["next_cursor"] = encode_cursor(start, prev["event_id"] if prev else None)
        else:
            out["next_cursor"] = None
        out["has_more"] = len(rows) > limit
    if covered:
        out["history_coverage"] = covered
        if since and covered.get("first_snapshot") and since < covered["first_snapshot"]:
            out["note"] += f" History starts {covered['first_snapshot']}; nothing earlier is tracked."
    checked = latest_checked_at([r.get("verified_at") for r in rows] +
                                [c.get("verified_at") for c in doc.get("changes") or [] if isinstance(c, dict)])
    basis = "newest verified_at among the changes"
    if not checked:  # history rows carry no check time: fall back to the newest daily snapshot date
        checked = doc.get("last_snapshot") or doc.get("date") or window.get("to")
        basis = "date of the newest daily snapshot (no per-row check time in this source)"
    feed = _prices_feed_for_lag()
    out.update(freshness(checked, feed=feed))
    out["data_checked_at_basis"] = basis if checked else "unknown: source had no snapshot date"
    out.pop("refresh_hint")
    return out


class StackPricingLoader(FeedLoader):
    """The published /api/v1/stack-pricing.json (Agent Stack Optimizer data). LANTERN_STACK_PRICING_FILE overrides."""
    DEFAULT_URL, URL_ENV, FILE_ENV, LIST_KEY, LABEL = (STACK_PRICING_URL, "LANTERN_STACK_PRICING_URL",
                                                       "LANTERN_STACK_PRICING_FILE", "offers", "stack pricing")


TIER_CLASSES = ("on-demand", "community", "marketplace", "interruptible", "reserved", "dedicated-monthly")
TIER_NOTES = {"on-demand": "on-demand from the vendor's own cloud",
              "community": "community-hosted capacity (e.g. RunPod Community Cloud): third-party hosts, not the vendor's own data centres",
              "marketplace": "variable marketplace price set by individual hosts (median shown)",
              "interruptible": "spot/preemptible: the vendor may stop the job",
              "reserved": "reservation / commitment price ('starting from'); never counted as on-demand",
              "dedicated-monthly": "flat monthly dedicated server"}


def on_demand_for_filter(row: dict) -> bool:
    """Rows that on_demand_only keeps. True for tier_class "on-demand", and for a Lium flex or secure node whose
    interruptible flag is explicitly False (non-interruptible on-demand rentals on the site pages). The row's
    tier_class label is not changed: Lium flex/secure stay "marketplace", so rate_ids and history are unchanged.
    Lium spot, Lium rows with an unknown or missing interruptible flag, and every other marketplace stay excluded."""
    if tier_class(row) == "on-demand":
        return True
    if row.get("interruptible") is not False:
        return False
    vendor = row.get("advertiser")
    if not isinstance(vendor, str) or vendor.strip().casefold() != "lium":
        return False
    tier = (row.get("tier") or "").lower()
    if "spot" in tier or "preempt" in tier:
        return False
    return bool(re.search(r"(^|[^a-z0-9])(flex|secure)([^a-z0-9]|$)", tier))


def tier_class(r: dict) -> str:
    """One label per rate so 'cheapest' is never misread as cheapest on-demand (audit T9/M6)."""
    tier = (r.get("tier") or "").lower()
    plain = tier.replace("not interruptible", "").replace("non-interruptible", "")
    if r.get("interruptible") or "spot" in plain or "preempt" in plain or "interruptible" in plain:
        return "interruptible"
    if r.get("price_status") == "marketplace" or "marketplace" in tier:
        return "marketplace"
    if "community" in tier:
        return "community"
    # "On-demand (page: ... reserved pricing when you commit)" is an on-demand row that merely mentions reservations
    if ("reserv" in tier or "commit" in tier or "contract" in tier) and not tier.startswith("on-demand"):
        return "reserved"
    if r.get("unit") == "month" or r.get("billing_unit") == "monthly":
        return "dedicated-monthly"
    return "on-demand"


def tie_label(rows, best, price_key: str = "hourly_equiv_usd") -> str:
    """Shared tie rule (MCP summary and site pages): every advertiser with the same GPU, tier class, stock state and price."""
    names = sorted({r["advertiser"] for r in rows if r.get("gpu") == best.get("gpu") and tier_class(r) == tier_class(best)
                    and out_of_stock(r) == out_of_stock(best) and r[price_key] == best[price_key]})
    return best["advertiser"] if len(names) < 2 else " and ".join(names) + " (tie)"


def out_of_stock(r: dict) -> bool:
    """E5: True only when the feed explicitly marks the row out of stock (in_stock is False). Unknown is not out of stock."""
    a = r.get("availability")
    return isinstance(a, dict) and a.get("in_stock") is False


def sold_out_for_rank(r: dict) -> bool:
    """Demote sold-out and last-known-sold-out rows after in-stock/unknown.

    ``out_of_stock`` stays the E5 predicate (in_stock is False only). A row with
    in_stock null and failure_reason == 'sold_out', or last_known_in_stock
    False, still ranks as sold out (kept visible, never hidden). A current
    in_stock True claim is never demoted. A leftover failure_reason ==
    'sold_out' is ignored when last_known_in_stock is True.
    """
    if out_of_stock(r):
        return True
    a = r.get("availability") if isinstance(r.get("availability"), dict) else {}
    in_stock = a.get("in_stock") if a else r.get("in_stock")
    if in_stock is True:
        return False
    last = a.get("last_known_in_stock") if "last_known_in_stock" in a else r.get("last_known_in_stock")
    if last is True:
        return False
    if last is False:
        return True
    fr = r.get("failure_reason")
    if fr is None:
        fr = a.get("failure_reason")
    return fr == "sold_out"


def payg_eligible(rs: list, now: datetime | None = None) -> list:
    """Single-GPU pay-as-you-go rows for the named lowest rate (T41-21 / price-comparison summary).

    min_gpus <= 1, not reserved, not serverless, has hourly_equiv_usd, and inside the default
    168 h stale cut (split_current) at `now` (or LW_AVAIL_NOW / wall clock). Age is not a lead
    criterion: a cheaper degraded (48–168 h) row still ranks ahead of a dearer fresh row.
    Sorted out of stock last, then price, advertiser, gpu. compare_gpu_prices still uses
    lead_key for tool ranking and must not be used for this lowest-rate cell.
    """
    from . import data_age
    from .serverless import rate_reason

    def _n(r):
        n = r.get("min_gpus") or 1
        return 1 if isinstance(n, bool) or not isinstance(n, int) or n < 1 else n

    eligible = [
        r for r in rs
        if _n(r) <= 1 and tier_class(r) != "reserved" and not rate_reason(r)
        and r.get("hourly_equiv_usd") is not None
    ]
    eligible = data_age.split_current(eligible, None, now)[0]
    eligible.sort(key=lambda r: (out_of_stock(r), r["hourly_equiv_usd"], r.get("advertiser") or "", r.get("gpu") or ""))
    return eligible


NVLINK_FORM_NOTE = ("Rows named 'NVLink' (e.g. Hyperstack 'H100 NVLink', 'A100 NVLink') count as form 'not stated': NVLink names the "
                    "GPU-to-GPU bridge, and the vendor page does not say SXM or PCIe. A row maps to SXM only where the vendor says SXM or HGX.")


COMPARE_NO_GPU_COUNT = ("No GPU count given; treated as 1 GPU. Rows sold only as multi-GPU allocations (min_gpus > 1) "
                        "are not ranked; they are listed in excluded_min_gpus with the reason.")


def cheapest_by_form_factor(rows: list[dict], gpus: int | None = 1, now=None, max_h: float | None = None) -> list[dict]:
    """gpu_poor #18, one rule for pages and MCP: per form_factor, the cheapest non-reserved row, preferring rows not marked
    out of stock (in stock or unknown); an out-of-stock row is named only when nothing else exists for that form. It follows
    the shared lead rule (core.data_age.lead_key), same as compare's ordering: a degraded (> 48 h) row is never the pick
    while a fresh row exists for that form (with max_h, the caller's "rank them anyway" override, age is not a criterion). Each entry
    says whether the pick is interruptible (spot/community) so it is never read as on-demand. Empty when only one form."""
    from .gpu import form_of, FORM_FACTOR_ORDER
    from .ids import rate_id
    from . import data_age
    byf: dict = {}
    for r in rows:
        if tier_class(r) == "reserved" or r.get("hourly_equiv_usd") is None:
            continue
        from .gpu import min_gpus_unmet
        from .serverless import rate_reason
        if min_gpus_unmet(r, gpus):
            continue  # Bjorn 1109: an allocation larger than the request is never a form-factor pick
        if rate_reason(r):
            continue  # same serverless/per-second hold as compare (#102/#125), also for callers passing unfiltered rows
        k = (data_age.lead_key(r, now, max_h=max_h), out_of_stock(r), r["hourly_equiv_usd"], r.get("advertiser") or "", r.get("gpu") or "")
        f = form_of(r)
        if f not in byf or k < byf[f][0]:
            byf[f] = (k, r)
    if len(byf) < 2:
        return []
    out = []
    for f in sorted(byf, key=lambda f: FORM_FACTOR_ORDER.index(f) if f in FORM_FACTOR_ORDER else 99):
        r = byf[f][1]
        tc = tier_class(r)
        out.append({"form_factor": f, "rate_id": rate_id(r), "advertiser": r["advertiser"], "gpu": r["gpu"],
                    "hourly_usd": r["hourly_equiv_usd"], "tier": r.get("tier"), "tier_class": tc,
                    "interruptible": tc == "interruptible", "in_stock": (r.get("availability") or {}).get("in_stock")
                    if isinstance(r.get("availability"), dict) else None, "source_url": r.get("source_url")})
    return out


def stock_phrase(a) -> str:
    """Stock state for a summary lead, with the availability check time (never the price date)."""
    a = a if isinstance(a, dict) else {}
    t = (a.get("checked_at") or "").replace("T", " ")[:16]
    if a.get("availability_stale"):
        x = (a.get("availability_expires_at") or "").replace("T", " ")[11:16]
        life = a.get("max_age_hours")
        valid = (f"{life * 60:g} min" if isinstance(life, (int, float)) and life < 1 else f"{life:g} h") if isinstance(life, (int, float)) else None
        return (f"availability unknown: last stock check {t[11:]}Z expired" + (f" at {x}Z" if x else "")
                + (f" (this stock claim was valid {valid})" if valid else ""))
    if a.get("in_stock") is True:
        return f"available when checked {t}Z" if t else "available when checked"
    if a.get("in_stock") is False:
        return f"out of stock when checked {t}Z" if t else "out of stock when checked"
    return "availability unknown (no stock signal)"


def oos_note(r: dict) -> str:
    a = r.get("availability") or {}
    if not out_of_stock(r) and sold_out_for_rank(r):
        return "last known sold out"
    return "out of stock when checked" + (f" at {a['checked_at']}" if a.get("checked_at") else "")


RATE_FIELDS = ("advertiser", "gpu", "vram_gb", "hourly_equiv_usd", "price_usd", "unit", "tier", "billing",
               "basis", "source_url", "verified_at", "offer_type", "affiliate", "redeem_url", "deal_id",
               "gpu_count", "server_price_usd", "server_hourly_usd", "evidence", "min_gpus", "price_status",
               "price_basis", "lowest_offer_usd", "offer_count", "interruptible", "availability", "region",
               # T112/T113 (additive pass-through of existing feed fields; T118 found them dropped here)
               "availability_rate_7d", "expected_cost_usd", "expected_cost_label", "availability_status",
               "availability_reason", "availability_reason_detail",
               # P45 (additive): literal marketplace query + composition flag from successive med/min/n
               "marketplace_query", "composition_flag", "composition_previous",
               # P81 (Brain #1442): node identity + collection presence (null when the vendor did not supply them)
               "node_id", "min_rentable_gpu_count", "min_rentable_read_at", "collection_presence")


def _tokens(s: str) -> list[str]:
    from .gpu_names import tokens
    return tokens(s)


def gpu_models(data: dict) -> list[str]:
    return sorted({r.get("gpu") for r in data.get("rates") or [] if r.get("gpu")})


HISTORY_DAYS = 30


def _hist_key(r: dict) -> str:
    return f"{r.get('advertiser')}|{r.get('gpu')}|{r.get('tier')}|{r.get('vram_gb')}|{r.get('gpu_count') or 1}"


def gpu_history_view(history: dict, gpu: str, results: list[dict], days: int = HISTORY_DAYS) -> dict:
    """Per-result price history (change points) + recent changes for this model among tracked providers."""
    q = set(_tokens(gpu))
    series = {s.get("key"): s for s in history.get("series") or [] if isinstance(s, dict)}
    for r in results:
        s = series.get(_hist_key(r))
        r["price_history"] = [{k: p[k] for k in ("date", "hourly_usd", "status", "lowest_offer_usd", "offer_count") if k in p}
                              for p in (s or {}).get("points") or []]
        if s is not None:  # P94 (additive): explicit node-id series start; history before it is unlabeled (never stitched)
            from .node_series import series_node_block
            r["node_id_series"] = {**series_node_block(s),
                                   "points": [{k: p.get(k) for k in ("date", "node_id", "node_id_null_reason")}
                                              for p in s.get("points") or []]}
    last = history.get("last_snapshot")
    start = None
    if last:
        try:
            start = (datetime.fromisoformat(last) - timedelta(days=days)).date().isoformat()
        except ValueError:
            start = None
    changes = [{k: c.get(k) for k in ("date", "vendor", "gpu", "tier", "vram_gb", "from_hourly_usd", "to_hourly_usd",
                                      "change_pct", "status", "source_url", "last_verified_before", "gap_days",
                                      "composition_flag", "lowest_offer_usd", "offer_count",
                                      "previous_lowest_offer_usd", "previous_offer_count") if k in c or k in (
                                          "date", "vendor", "gpu", "tier", "vram_gb", "from_hourly_usd",
                                          "to_hourly_usd", "change_pct", "status", "source_url",
                                          "last_verified_before", "gap_days", "composition_flag")}
               for c in history.get("changes") or [] if isinstance(c, dict) and q <= set(_tokens(c.get("gpu", "")))
               and (start is None or (c.get("date") or "") > start)
               and c.get("event_type") != "rekey"]  # P92: rekeys are in get_price_changes(since=...), not "recent price changes"
    rekeys = [{k: c.get(k) for k in ("date", "event_id", "vendor", "gpu", "old_key", "new_key", "at", "reason", "proof",
                                     "from_hourly_usd", "to_hourly_usd")}
              for c in history.get("changes") or [] if isinstance(c, dict) and c.get("event_type") == "rekey"
              and q <= set(_tokens(c.get("gpu", ""))) and (start is None or (c.get("date") or "") > start)]
    return {"recent_changes": changes, "recent_rekeys": rekeys,  # P92 (additive)
            "window_days": days, "first_snapshot": history.get("first_snapshot"),
            "last_snapshot": last, "source": GPU_HISTORY_URL,
            "note": "Changes among tracked providers only (daily snapshots; points are change points). "
                    "composition_flag on a marketplace median is from successive median/min/n, not a host intersection; "
                    "composition, mixed and unknown are not price moves."}


def _feed_window_fields(data: dict | None) -> dict:
    """P61 (additive): pass through file-level window summary and content_build_id, or compute from rates."""
    from .availability_rate import window_summary
    from .ids import content_build_id
    src = data or {}
    rates = src.get("rates") if isinstance(src.get("rates"), list) else []
    summary = src.get("availability_window_summary")
    if not isinstance(summary, dict):
        summary = window_summary(rates)
    digest = src.get("content_build_id")
    if not isinstance(digest, str) or not digest:
        digest = content_build_id(rates)
    return {"availability_window_summary": summary, "content_build_id": digest}


def _outage_marker(o: dict) -> dict:
    """P113 (Brain #2003): outage marker on the row face carrying probe denominators and check date."""
    return {
        "ref": o.get("id"),
        "status": o.get("status"),
        "reason": o.get("reason"),
        "probed_rows_n": o.get("probed_rows_n"),
        "failed_rows_n": o.get("failed_rows_n"),
        "unprobed_rows_n": o.get("unprobed_rows_n"),
        "rows_n": o.get("rows_n"),
        "usable_rows_n": o.get("usable_rows_n"),
        "checked_at": o.get("last_attempt_at"),
    }


def _attach_provider_outages(out: dict, data: dict | None, rows: list | None) -> dict:
    """P91/P113: top-level provider_outages for outages that intersect these result rows; row pointer + marker."""
    from .provider_outage import FEED_KEY, PARTIAL_FEED_KEY, ROW_REF_KEY, outage_id, outages_for_rows, partial_outages_for_rows, rate_key
    picked = outages_for_rows(data or {}, rows or [])
    partial = partial_outages_for_rows(data or {}, rows or [])  # P96
    out[FEED_KEY] = picked
    out[PARTIAL_FEED_KEY] = partial
    # P114: cleared provider-outage history (full mode only; brief keeps only its allowlisted top-level keys).
    try:
        from .outage_history import HISTORY_KEY, published_history
        out[HISTORY_KEY] = published_history(data)
    except Exception as e:  # noqa: BLE001  never turn a price answer into an error; say the history is unavailable
        out["provider_outage_history"] = {"available": False, "null_reason": f"outage_history_unavailable: {type(e).__name__}",
                                          "cleared_count": None, "active_tracked_count": None,
                                          "cleared_provider_outages": None, "tracking_started_at": None}
    ids = {o["id"]: o for o in picked if isinstance(o, dict) and o.get("id")}
    partial_by_key = {}
    for po in partial:
        if isinstance(po, dict):
            for k in po.get("affected_keys") or []:
                partial_by_key[k] = po
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        rk = rate_key(r)
        oid = outage_id((r.get("advertiser") or r.get("vendor") or "").strip(), (r.get("tier") or "").strip())
        if oid in ids and (r.get(ROW_REF_KEY) == oid or rk in set(ids[oid].get("affected_keys") or [])
                           or (r.get("stock_read_outcome") == "attempt_failed"
                               and (r.get("advertiser") or r.get("vendor")) == ids[oid].get("provider")
                               and (r.get("tier") or "") == ids[oid].get("tier"))):
            r[ROW_REF_KEY] = oid
            r["outage_marker"] = _outage_marker(ids[oid])
        elif rk in partial_by_key:
            r["outage_marker"] = _outage_marker(partial_by_key[rk])
    return out


def _held_reserved(data: dict, gpu: str, want_vram) -> dict:
    """P104: reserved rows held out of the feed (held_stale) that match the query. Disclosure only: never ranked, never
    counted in total/count, and the 72 h / 48 h hold rules are unchanged."""
    from .reserved_terms import term_fields
    q = _tokens(re.sub(r"\b\d{2,3}\s*gb\b", " ", gpu or "", flags=re.I))
    out = []
    for h in data.get("held_stale") or []:
        if not isinstance(h, dict):
            continue
        for rec in h.get("records") or []:
            if not isinstance(rec, dict):
                continue
            row = {**rec, "advertiser": h.get("vendor") or rec.get("advertiser")}
            if tier_class(row) != "reserved":
                continue
            if not (set(q) <= set(_tokens(rec.get("gpu", "")))) or (want_vram is not None and rec.get("vram_gb") != want_vram):
                continue
            price = rec.get("hourly_usd", rec.get("hourly_equiv_usd"))
            out.append({"vendor": row["advertiser"], "gpu": rec.get("gpu"), "tier": rec.get("tier"),
                        "hourly_usd": price, "checked_at": rec.get("checked_at") or h.get("checked_at"),
                        "expired": bool(h.get("expired")),
                        "reason": h.get("expired_reason") or h.get("reason"),
                        "hold_reason": h.get("reason"),
                        **term_fields(rec.get("tier"))})
    out.sort(key=lambda x: (x["hourly_usd"] is None, x["hourly_usd"] or 0, x["vendor"] or "", x["gpu"] or ""))
    return {"held_reserved": out, "held_reserved_count": len(out)}



def compare_gpu_prices(data: dict, gpu: str, limit: int = 10, history: dict | None = None,
                       on_demand_only: bool = False, include_reserved: bool = False,
                       max_data_age_hours: float | None = None, now: datetime | None = None, region: str | None = None,
                       usable_filter=None, gpus: int | None = None, include_history: bool | None = None,
                       term: str | None = None) -> dict:
    from . import quantity_pricing as _qp
    out = _compare_gpu_prices(data, gpu, limit, history, on_demand_only, include_reserved, max_data_age_hours, now,
                              region, usable_filter, gpus, include_history, term)
    if isinstance(out, dict) and not out.get("error") and isinstance(out.get("results"), list):
        out.update(_compare_unknown_counts(out, now))
    try:
        _qp.annotate_compare(out, data, history, gpus)
    except Exception:  # noqa: BLE001  display-only fields never turn an answer into an error
        pass
    if isinstance(out, dict):
        out.pop("_p116_rows", None)
    return out


COMPARE_UNKNOWN_COUNT_BASIS = "compare_ranked_before_limit"


def _compare_unknown_counts(out: dict, now) -> dict:
    """Unknown-stock split over every rate this comparison ranked (out["total"]), before limit.

    Same classification as estimate_job_cost and find_available_gpus. Unlike find_available_gpus'
    unknown_total, this population excludes held_stale, owner-held, serverless and stale-price rows,
    and every row removed by the comparison's filters. A count that cannot be determined is null.
    """
    try:
        from .cost_per_job import _unknown_stock_counts
        ranked = out.get("_p116_rows")
        if ranked is None:
            if out.get("total") == 0 and out.get("results") == []:
                ranked = []  # an empty ranked population is a known zero
            else:
                raise ValueError("ranked population unavailable")
        if out.get("total") != len(ranked):
            raise ValueError("ranked population incomplete")
        cons = (out.get("constraints") or {}).get("applied")
        if cons is None:
            if ranked:
                raise ValueError("constraints unavailable")
            cons = {}
        counts = _unknown_stock_counts(ranked, cons, now)
        if counts["unknown_recoverable_count"] + counts["unknown_unrecoverable_count"] != counts["unknown_count"]:
            raise ValueError("inconsistent split")
        return {**counts, "unknown_count_basis": COMPARE_UNKNOWN_COUNT_BASIS}
    except Exception:  # noqa: BLE001  never invent a count or lose the price comparison
        return {"unknown_count": None, "unknown_recoverable_count": None, "unknown_unrecoverable_count": None,
                "unknown_count_basis": COMPARE_UNKNOWN_COUNT_BASIS,
                "unknown_counts_null_reason": "unknown_counts_unavailable"}


def _compare_gpu_prices(data: dict, gpu: str, limit: int = 10, history: dict | None = None,
                       on_demand_only: bool = False, include_reserved: bool = False,
                       max_data_age_hours: float | None = None, now: datetime | None = None, region: str | None = None,
                       usable_filter=None, gpus: int | None = None, include_history: bool | None = None,
                       term: str | None = None) -> dict:
    """Filter gpu-prices.json rates by model (all query tokens must be tokens of the model name, so
    'H100' matches 'H100 SXM' but 'L40' does not match 'L40S') and sort by hourly price ascending."""
    from .ids import rate_id
    vram_m = re.search(r"\b(\d{2,3})\s*gb\b", gpu or "", re.I)
    want_vram = int(vram_m.group(1)) if vram_m else None
    q = _tokens(re.sub(r"\b\d{2,3}\s*gb\b", " ", gpu or "", flags=re.I))
    if not q:
        raise DealError("invalid_argument", arg_hints.required_gpu("gpu is required, e.g. 'H100', 'A100 SXM', 'A100 80GB', 'RTX 4090'", "compare_gpu_prices"))
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_LIMIT:
        raise DealError("invalid_argument", f"limit must be an integer 1-{MAX_LIMIT}")
    if gpus is not None and (not isinstance(gpus, int) or isinstance(gpus, bool) or not 1 <= gpus <= 1024):
        raise DealError("invalid_argument", "gpus must be an integer 1-1024")
    from .gpu import min_gpus_unmet
    from .rate_dates import min_bill as _min_bill
    from . import data_age
    from .batch_ledger import ledger as _batch_ledger
    from .check_schedule import price as _next_price
    def _due(out: dict) -> dict:
        out["batch_due_ledger"] = _batch_ledger(data, data_age._clock(now))
        out.update(_feed_window_fields(data))
        _attach_provider_outages(out, data, out.get("results") or [])
        from .stale_planning import AVAILABLE_DEFINITION
        out["available_definition"] = AVAILABLE_DEFINITION
        if include_reserved:  # P104 (additive): held reserved rows are disclosed, never ranked or counted
            out.update(_held_reserved(data, gpu, want_vram))
        return out
    assumptions = [] if gpus is not None else [COMPARE_NO_GPU_COUNT]
    n_gpus = gpus or 1
    rows = [r for r in data.get("rates") or []
            if isinstance(r, dict) and isinstance(r.get("hourly_equiv_usd"), (int, float))
            and set(q) <= set(_tokens(r.get("gpu", "")))
            and (want_vram is None or r.get("vram_gb") == want_vram)]
    from .owner_hold import is_held
    held_owner = [{"vendor": r.get("advertiser"), "gpu": r.get("gpu"), "tier": r.get("tier"),
                   "source_url": r.get("source_url"), "checked_at": r.get("verified_at") or r.get("checked_at"),
                   "reason": "owner_hold"} for r in rows if is_held(r.get("advertiser"))]
    rows = [r for r in rows if not is_held(r.get("advertiser"))]
    if not rows:
        if held_owner:
            return _due({"gpu": gpu, "ok_current": False, "count": 0, "results": [], "total": 0,
                    "summary": (f"No current price for '{gpu}': {len(held_owner)} tracked rate(s) are temporarily held "
                                "(owner_hold) and are not ranked."),
                    "held_owner": held_owner, "data_source": GPU_PRICES_URL,
                    "feed_updated_at": data.get("feed_updated_at"), "scope": "cheapest among tracked providers"})
        raise DealError("not_found", arg_hints.unknown_gpu(f"No tracked price for GPU '{gpu}'. Tracked models: {', '.join(gpu_models(data))}", gpu, gpu_models(data), "compare_gpu_prices"))
    from . import data_age
    try:
        max_h = data_age.validate_max_age(max_data_age_hours)
    except ValueError as e:
        raise DealError("invalid_argument", str(e))
    # 0.3.30: availability older than AVAIL_MAX_AGE_H is re-checked at call time and shown unknown (never ranks or leads)
    from .gpu_availability import request_availability
    _now_av = now.astimezone(timezone.utc) if isinstance(now, datetime) and now.tzinfo else None
    rows = [dict(r, availability=request_availability(r["availability"], _now_av)) if isinstance(r.get("availability"), dict) else r
            for r in rows]
    excluded_too_old = 0
    stale_rows = []
    if max_h is not None:
        keep = [r for r in rows if not data_age.too_old(r, max_h, now)]
        excluded_too_old = len(rows) - len(keep)
        if not keep:
            raise DealError("not_found", f"No tracked price for GPU '{gpu}' verified within {max_h:g} hours "
                                         f"({excluded_too_old} older rates exist; raise or omit max_data_age_hours)")
        rows = keep
    else:
        # Gauge re28: by default a price older than 168 h never ranks or heads the summary; listed separately
        rows, stale_rows = data_age.split_current(rows, None, now)
        if not rows:
            sv = sorted(({**data_age.stale_view(r, now), **_next_price(r, data_age._clock(now))} for r in stale_rows),
                        key=lambda x: (x["price"], x["vendor"] or ""))  # P40 (additive)
            return _due({"gpu": gpu, "ok_current": False, "count": 0, "results": [], "total": 0,
                    "summary": (f"No current price for '{gpu}': all {len(sv)} tracked rates are older than "
                                f"{data_age.CURRENT_MAX_HOURS} h (stale), so no current cheapest is named. Stale rows are in "
                                "stale_prices; pass max_data_age_hours to rank them anyway, and confirm on the vendor page."),
                    "stale_prices": sv, "excluded_stale": len(sv), "max_data_age_hours": None,
                    "current_max_age_hours": data_age.CURRENT_MAX_HOURS,
                    "data_source": GPU_PRICES_URL, "feed_updated_at": data.get("feed_updated_at"),
                    "scope": "cheapest among tracked providers"})
    # T63 (Gauge/Bjorn 1108): serverless / per-second prices are held in EVERY pricing mode (never ranked as an hourly
    # rate); they stay visible in held_serverless with the reason.
    from . import serverless as _sl
    held_serverless = [{"vendor": r.get("advertiser"), "gpu": r.get("gpu"), "tier": r.get("tier"), "billing_unit": r.get("billing_unit"),
                        "price_per_second_usd": r.get("price_per_second_usd"), "source_url": r.get("source_url"),
                        "checked_at": r.get("verified_at") or r.get("checked_at"), "reason": _sl.rate_reason(r), "_row": r}
                       for r in rows if _sl.rate_reason(r)]
    if held_serverless:
        rows = [r for r in rows if not _sl.rate_reason(r)]
        if not rows:
            raise DealError("not_found", f"Only serverless/per-second prices are tracked for GPU '{gpu}' ({len(held_serverless)}); "
                                         "they are held, never ranked as a dedicated hourly rate")
    # P115 (rivetquill): optional term filter. It runs before ranking and before the cheapest row per stock check
    # is chosen. A reserved/month term selects reserved rows, so the default on-demand/reserved exclusions are not
    # applied on top of it (disclosed in term_overrides_default_tier_filter). term=None changes nothing.
    from .stock_check_counts import (validate_term, term_selects_reserved, split_by_term, unknown_term_count,
                                     term_disclosure, receipt_of, counts_for, cheapest_per_stock_check, RULE)
    term = validate_term(term)
    term_reserved = term_selects_reserved(term)
    excluded_by_term = 0
    excluded_term_unknown = 0
    excluded = 0
    if on_demand_only and not term_reserved:
        keep = [r for r in rows if on_demand_for_filter(r)]
        # held serverless rows that are not on-demand still count here (same count as before the T63 hold)
        excluded = len(rows) - len(keep) + sum(1 for h in held_serverless if not on_demand_for_filter(h["_row"]))
        if not keep:
            raise DealError("not_found", f"No on-demand tracked price for GPU '{gpu}' ({excluded} spot/community/marketplace/monthly rates exist; retry without on_demand_only)")
        rows = keep
    excluded_reserved = 0
    if not include_reserved and not term_reserved:
        keep = [r for r in rows if tier_class(r) != "reserved"]
        excluded_reserved = len(rows) - len(keep)
        if not keep:
            raise DealError("not_found", f"Only reservation/commitment prices are tracked for GPU '{gpu}' ({excluded_reserved}); retry with include_reserved=true")
        rows = keep
    if term is not None:
        keep, dropped = split_by_term(rows, term)
        excluded_by_term = len(dropped)
        excluded_term_unknown = unknown_term_count(dropped, term)
        rows = keep
    # T47: shared eligibility contract (core.eligibility). region: rows whose unexpired regions exclude it are dropped;
    # rows with no region evidence stay, labelled unresolved, ranked after eligible rows (never "cheapest").
    from . import eligibility as EL
    try:
        cons = EL.normalize(gpu=gpu, region=region, max_price_age_hours=max_h,
                            tiers=["on-demand"] if on_demand_only else (None if include_reserved else [t for t in EL.TIER_CLASSES if t != "reserved"]))
    except EL.EligibilityError as e:
        raise DealError("invalid_argument", str(e))
    elig = {id(r): EL.evaluate(r, cons, now) for r in rows}
    excluded_region = 0
    if cons.get("region"):
        keep = [r for r in rows if not any(u["constraint"] == "region" for u in elig[id(r)]["unmet"])]
        excluded_region = len(rows) - len(keep)
        if not keep:
            raise DealError("not_found", f"No tracked '{gpu}' rate publishes region {cons['region']} ({excluded_region} rates publish other regions)")
        rows = keep
    # Bjorn 1109: a row ranks only when min_gpus <= the requested GPU count (1 when none given). Rows sold only as
    # larger allocations are NOT ranked; they are listed in excluded_min_gpus with the reason (never dropped silently).
    from .node_identity import identity_fields as _identity_fields
    excluded_min = [{"vendor": r.get("advertiser"), "gpu": r.get("gpu"), "tier": r.get("tier"), "min_gpus": r.get("min_gpus"),
                     "gpu_count": r.get("gpu_count"), "hourly_usd": r.get("hourly_equiv_usd"), "rate_id": rate_id(r),
                     "source_url": r.get("source_url"), "checked_at": r.get("verified_at") or r.get("checked_at"),
                     "reason": f"sold only as {r.get('min_gpus')}-GPU allocations; {n_gpus} GPU(s) requested",
                     **dict(zip(("min_bill_usd_per_hour", "min_bill_basis"), _min_bill(r))),
                     **_identity_fields(r)}
                    for r in rows if min_gpus_unmet(r, n_gpus)]
    excluded_min.sort(key=lambda x: (x["min_gpus"] or 1, x["hourly_usd"], x["vendor"] or ""))
    if excluded_min:
        rows = [r for r in rows if not min_gpus_unmet(r, n_gpus)]
        if not rows:
            raise DealError("not_found", f"No tracked '{gpu}' rate sells a {n_gpus}-GPU allocation: all {len(excluded_min)} "
                                         "matching rates need more GPUs (" + "; ".join(
                                             f"{x['vendor']} {x['gpu']} min {x['min_gpus']}" for x in excluded_min[:8])
                                         + (" ..." if len(excluded_min) > 8 else "") + "). Pass gpus >= "
                                         f"{min(x['min_gpus'] for x in excluded_min)} to rank them.", reason="min_gpus")
    # T61: optional usable-memory filter (callable(rows) -> core.gpu_identity.filter_usable result). It runs on every
    # remaining row BEFORE sort/limit, so count, total, the summary and cheapest_by_form_factor describe filtered rows.
    ufilter = None
    if usable_filter is not None:
        f = usable_filter(rows)
        ufilter = {"matched": len(f["matched"]), "below": len(f["below"]), "unknown": len(f["unknown"]), "note": f.get("note")}
        if f.get("identity_unavailable"):
            ufilter["identity_unavailable"] = True
        rows = f["matched"]
        if not rows:
            return _due({"gpu": gpu, "summary": (f"No tracked '{gpu}' rate has a sourced usable memory meeting the filter "
                                            f"({ufilter['unknown']} unknown, {ufilter['below']} below). Nominal memory is not used as usable memory."),
                    "on_demand_only": bool(on_demand_only), "excluded_non_on_demand": excluded,
                    "include_reserved": bool(include_reserved), "excluded_reserved": excluded_reserved,
                    "max_data_age_hours": max_h, "excluded_too_old": excluded_too_old, "excluded_stale": len(stale_rows),
                    "region": cons.get("region"), "excluded_other_region": excluded_region,
                    "scope": "cheapest among tracked providers", "total": 0, "count": 0, "results": [],
                    "usable_memory_filter": ufilter, "excluded_serverless": len(held_serverless),
                    "held_serverless": [{k: v for k, v in h.items() if k != "_row"} for h in held_serverless],
                    "data_source": GPU_PRICES_URL, "feed_updated_at": data.get("feed_updated_at")})
    unresolved = lambda r: any(u["constraint"] == "region" for u in elig[id(r)]["unknown"])
    # Reserved rows (only with include_reserved) sort after pay-as-you-go rows: never reported as "cheapest".
    # E5: rows the feed marks out of stock sort after in-stock/unknown rows (kept, flagged), so never "cheapest".
    oos_cheaper = min((r for r in rows if out_of_stock(r) and tier_class(r) != "reserved"),
                      key=lambda r: r["hourly_equiv_usd"], default=None)
    # Shared lead rule (core.data_age.lead_key): a degraded (> 48 h) row is shown and flagged but never ranked first
    # while a fresh row exists; if none is fresh, stale_fallback says the top row is not a current price.
    _is_interruptible_tie = lambda r: tier_class(r) == "interruptible" or r.get("interruptible") is True
    rows.sort(key=lambda r: (tier_class(r) == "reserved", data_age.lead_key(r, now, max_h=max_h), unresolved(r), out_of_stock(r), r["hourly_equiv_usd"], _is_interruptible_tie(r), r.get("advertiser") or "", r.get("gpu") or "", rate_id(r)))
    stale_fallback, deg_note = data_age.degraded_note([r for r in rows if tier_class(r) != "reserved"], now, max_h=max_h)
    od = next((r for r in rows if tier_class(r) == "on-demand"), None)
    # Different memory sizes are different products (an A100 40GB is not an A100 80GB): name the cheapest per size.
    by_vram = {}
    for r in rows:
        by_vram.setdefault(r.get("vram_gb"), r)
    vram_note = ""
    if len(by_vram) > 1:
        big = max(v for v in by_vram if v)
        b = next((r for r in rows if r.get("vram_gb") == big and tier_class(r) == "on-demand" and not out_of_stock(r)), by_vram.get(big))
        vram_note = (f" Memory sizes differ (cheapest {'on-demand ' if tier_class(b) == 'on-demand' else ''}{big}GB: {b['advertiser']} {b['gpu']} {big}GB at {usd(b['hourly_equiv_usd'])}/hr, {b['tier']})"
                     ", compare like with like: " + "; ".join(
            f"{v} GB from {usd(r['hourly_equiv_usd'])}/hr ({r['advertiser']})" for v, r in sorted(by_vram.items(), key=lambda x: (x[0] is None, x[0] or 0)))
            + f". Add the size (e.g. '{q[0].upper()} {max(v for v in by_vram if v)}GB') to filter.")
    if not rows and term is not None:
        out = _due({"gpu": gpu, "summary": (f"No tracked '{gpu}' rate matches term={term} ({excluded_by_term} rate(s) left out by the "
                                           "term filter). No other term is substituted."),
                    "on_demand_only": bool(on_demand_only), "excluded_non_on_demand": excluded,
                    "include_reserved": bool(include_reserved), "excluded_reserved": excluded_reserved,
                    "scope": "cheapest among tracked providers", "total": 0, "count": 0, "results": [],
                    "data_source": GPU_PRICES_URL, "feed_updated_at": data.get("feed_updated_at")})
        out.update(term_disclosure(term, excluded_by_term, excluded_term_unknown, 0, term_reserved))
        out["distinct_stock_check_counts"] = counts_for([])
        out["distinct_stock_check_counts_rule"] = RULE
        out["cheapest_per_stock_check"] = []
        out["cheapest_per_stock_check_rows_without_request_id"] = 0
        return out
    results = []
    _p116_rows = rows  # P116: every ranked row before limit, for the quantity-aware lowest bill
    for i, r in enumerate(rows[:limit], 1):
        out = {k: r.get(k) for k in RATE_FIELDS}
        out["hourly_usd"] = out.pop("hourly_equiv_usd")
        out["checked_at"] = out.pop("verified_at")
        out["tier_class"] = tier_class(r)
        out["tier_note"] = TIER_NOTES[out["tier_class"]]
        if out["tier_class"] == "reserved":  # P104 (additive): commitment length from an explicit label, else null + reason
            from .reserved_terms import term_fields
            out.update(term_fields(r.get("tier")))
        from .gpu import canonical_model as _cm, form_factor_of as _ff  # T75: same fields as gpu-prices.json rows
        out["canonical_model"] = r.get("canonical_model") or _cm(r["gpu"])
        out["form_factor"] = r.get("form_factor") or _ff(r["gpu"])
        # Brain #247 (additive): quote currency, FX date, last verification; disclosed referral link only where the feed has one
        out["quote_currency"] = r.get("quote_currency") or "USD"
        out["fx_date"] = r.get("fx_date")
        out["last_verified"] = r.get("last_verified") or r.get("verified_at")
        # Brain #584 (additive): when the price took effect at the vendor (feed value; null when not datable), separate
        # from last_verified. eddie_compute (additive): least hourly bill for one allocation = min_gpus x hourly_usd.
        from .rate_dates import EFFECTIVE_KEYS, min_bill
        out.update({k: r.get(k) for k in EFFECTIVE_KEYS})
        out["min_bill_usd_per_hour"], out["min_bill_basis"] = min_bill(r)
        from .node_identity import identity_fields
        out.update(identity_fields(r))
        from .check_receipt import PRICE_FEED_KEYS
        out.update({k: r[k] for k in PRICE_FEED_KEYS if k in r})  # P95: price check receipt as published on the feed rate
        out.update({k: r[k] for k in ("referral_url", "referral_label") if r.get(k)})
        out["rank"] = i
        out["in_stock"] = (out.get("availability") or {}).get("in_stock") if isinstance(out.get("availability"), dict) else None
        if out_of_stock(r):
            out["availability_note"] = oos_note(r) + "; ranked after in-stock/unknown rows"
        out["eligibility"] = elig[id(r)]  # T47: applied / unmet / unknown constraints for this row
        out["rate_id"] = rate_id(r)  # T39: stable across sort order and label renames (core.ids)
        # P40 (additive): unknown stock -> next scheduled stock check and whether it can fill (core.check_schedule)
        from .check_schedule import stock as _next_stock
        out.update(_next_stock(out, data_age._clock(now)))
        out.update(data_age.age_fields(r, now))
        # P74: stock age at call time (display only; ranking already used lead_key / stale_guard above)
        from .stock_age import attach_stock_age
        from .stock_read_state import attach_stock_read_outcome
        out = attach_stock_age(out, now)
        from .check_receipt import tool_stock_receipt
        out = attach_stock_read_outcome(out, now)  # P82/P87 fields; its receipt is replaced next
        out.update(tool_stock_receipt(out, r, out, now))  # P95 B1: receipt with the feed rate's collector inputs
        from .report_issue import report_issue_url
        out["report_issue_url"] = report_issue_url(out)  # T40: give this to the user if the row looks wrong
        results.append(out)
    c = results[0]
    # I5: name every row tied with the cheapest (same price, tier class and stock state)
    c_who = tie_label([x for x in rows if unresolved(x) == unresolved(rows[0]) and data_age.lead_key(x, now, max_h=max_h) == data_age.lead_key(rows[0], now, max_h=max_h)], rows[0])  # re30: a tie never mixes region-confirmed and unresolved rows
    od_who = tie_label([x for x in rows if tier_class(x) == "on-demand" and data_age.lead_key(x, now, max_h=max_h) == data_age.lead_key(od, now, max_h=max_h)], od) if od is not None else None
    oos_msg = ""
    if oos_cheaper is not None and not out_of_stock(c) and oos_cheaper["hourly_equiv_usd"] < c["hourly_usd"]:
        oos_msg = (f" Cheaper but {oos_note(oos_cheaper)}: {oos_cheaper['advertiser']} {oos_cheaper['gpu']} at "
                   f"${oos_cheaper['hourly_equiv_usd']:g}/hr ({oos_cheaper.get('tier')}).")
    elif out_of_stock(c):
        oos_msg = f" Note: this row was {oos_note(c)}; no in-stock or unknown-availability row matched."
    show_hist = include_history if include_history is not None else history is not None
    extra = {"history": gpu_history_view(history, gpu, results)} if history is not None and show_hist else {}
    if history is not None:
        from . import gpu_history as _gh
        held_ids = set()
        for h in data.get("held_stale") or []:
            for rec in h.get("records") or []:
                held_ids.add(rate_id({**rec, "vendor": h.get("vendor")}))
        for r, orig in zip(results, rows[:limit]):
            tr = _gh.price_trend(_gh.series_for_rate(history, r["rate_id"]), history=history, live=orig,
                                 held=r["rate_id"] in held_ids, now=now)
            r["trend"] = tr.get("trend")
            if tr.get("trend_reason"):
                r["trend_reason"] = tr["trend_reason"]
    from .gpu import split_by_form
    if split_by_form(gpu):  # gpu_poor #18 (additive): cheapest per form factor, same rule as the pages
        cbf = cheapest_by_form_factor(rows, n_gpus, now=now, max_h=max_h)
        if cbf:
            extra["cheapest_by_form_factor"] = cbf
            extra["cheapest_by_form_factor_note"] = ("Cheapest non-reserved per form; in-stock/unknown before out-of-stock. "
                                                     "NVLink rows = form 'not stated' (bridge, not SXM/PCIe).")
    region_note = ""
    if cons.get("region"):  # re30 c: say what the region filter found before naming any cheapest
        n_un = sum(1 for r in rows if unresolved(r))
        n_ok = len(rows) - n_un
        region_note = (f"Region {cons['region']}: {n_ok} rate(s) confirmed in {cons['region']}; {n_un} publish no region "
                       f"(unresolved, not eligible); {excluded_region} only other regions."
                       + (" Zero confirmed is not zero supply: most providers do not publish regions; check unresolved rows on the vendor page."
                          if n_ok == 0 and n_un else "") + " ")
    # Gauge #130 nit: a marketplace row may lack lowest_offer_usd (or carry a non-number); never format a missing value.
    lo = c.get("lowest_offer_usd")
    lo_ok = isinstance(lo, (int, float)) and not isinstance(lo, bool)
    mkt_note = ((f"; variable marketplace median, lowest offer ${lo:g}/hr" if lo_ok else "; variable marketplace median")
                if c.get("price_status") == "marketplace" else "")
    out = _due({
        "gpu": gpu,
        "summary": region_note + (f"Cheapest{' regardless of region' if region_note and not elig[id(rows[0])]['eligible'] else ''}{' (not marked out of stock)' if oos_msg and not out_of_stock(c) else ''} among tracked providers: {c_who} {c['gpu']}"
                    + (f" {c['vram_gb']}GB" if c.get("vram_gb") and f"{c['vram_gb']}GB" not in (c.get("gpu") or "") else "")
                    + f" at ${c['hourly_usd']:g}/hr ({c['tier']}" + (", interruptible" if c.get("interruptible") else "")
                    + f", {stock_phrase(c.get('availability'))}; price checked {(c['checked_at'] or '')[:10]})"
                    + mkt_note
                    + (f"; sold only as {c['min_gpus']}-GPU instances" if (c.get("min_gpus") or 1) > 1 else "")
                    + f". Tier: {results[0]['tier_class']}."
                    + ("" if results[0]["tier_class"] == "on-demand" or od is None else
                       f" Cheapest on-demand: {od_who} {od['gpu']} at ${od['hourly_equiv_usd']:g}/hr ({od['tier']}).")
                    + oos_msg + deg_note
                    + (f" {len(stale_rows)} rate(s) with a price older than {data_age.CURRENT_MAX_HOURS} h are not ranked (see stale_prices)." if stale_rows else "")
                    + (f" {len(excluded_min)} rate(s) sold only as allocations larger than {n_gpus} GPU(s) are not ranked (see excluded_min_gpus)." if excluded_min else "")
                    + ". This is the cheapest among tracked providers only, not the whole market. "
                    "Vendors with stale published prices are held out." + vram_note).replace("). .", ").").replace(".. ", ". "),
        "gpus": n_gpus, "assumptions": assumptions, "min_gpus_unmet": len(excluded_min), "excluded_min_gpus": excluded_min,
        "on_demand_only": bool(on_demand_only), "excluded_non_on_demand": excluded,
        "excluded_serverless": len(held_serverless), "held_serverless": [{k: v for k, v in h.items() if k != "_row"} for h in held_serverless],
        "held_owner": held_owner,
        "include_reserved": bool(include_reserved), "excluded_reserved": excluded_reserved,
        "max_data_age_hours": max_h, "excluded_too_old": excluded_too_old,
        "current_max_age_hours": data_age.CURRENT_MAX_HOURS if max_h is None else max_h,
        "excluded_stale": len(stale_rows),
        # P40 (additive): each stale price says when it is next re-read and whether that can fill it (core.check_schedule)
        "stale_prices": sorted(({**data_age.stale_view(r, now), **_next_price(r, data_age._clock(now))} for r in stale_rows),
                               key=lambda x: (x["price"], x["vendor"] or "")),
        "stale_fallback": stale_fallback,
        "region": cons.get("region"), "excluded_other_region": excluded_region,
        "region_unresolved": sum(1 for r in rows if cons.get("region") and unresolved(r)),
        "constraints": {"applied": cons, "eligible_rate_ids": sorted(rate_id(r) for r in rows if elig[id(r)]["eligible"]),
                        "contract": "core.eligibility (T47): same constraints and result in compare, estimate, watch alerts and the calculator; "
                                    "unknown stock is not confirmed availability; a region without evidence is unresolved"},
        "data_age": {"degraded_after_hours": data_age.DEGRADED_HOURS, "stale_after_hours": data_age.STALE_HOURS,
                     "stale_count": sum(1 for x in results if x["stale"]), "degraded_count": sum(1 for x in results if x["degraded"])},
        "tier_classes": TIER_NOTES,
        "scope": "cheapest among tracked providers",
        "total": len(rows), "count": len(results), "results": results,
        "_p116_rows": _p116_rows,
        "sorted_by": ("fresh rows first (degraded > 48 h never ranked first), then " if max_h is None else "")
                     + "hourly_usd ascending (monthly plans converted at hours_per_month)",
        "hours_per_month": data.get("hours_per_month"),
        "data_source": GPU_PRICES_URL, "feed_updated_at": data.get("feed_updated_at"),
        "methodology": data.get("methodology"),
        "note": "Each result's source_url is the vendor page the price was checked on (checked_at). "
                "Excludes storage, egress and taxes; confirm on the vendor page before spending.",
        **extra,
        **({"usable_memory_filter": ufilter} if ufilter is not None else {}),
    })
    # P115: distinct stock checks beside the row counts, over every filtered row (not only the limited page),
    # and the cheapest row per stock check, chosen only after the term filter above.
    _p115_receipts = [receipt_of(r, now) for r in rows]
    out["distinct_stock_check_counts"] = counts_for(_p115_receipts)
    out["distinct_stock_check_counts_rule"] = RULE
    out["cheapest_per_stock_check"], out["cheapest_per_stock_check_rows_without_request_id"] = cheapest_per_stock_check(rows, _p115_receipts)
    out.update(term_disclosure(term, excluded_by_term, excluded_term_unknown, len(rows),
                               term_reserved and (bool(on_demand_only) or not include_reserved)))
    return out


def _unknown_stock_reason(av: dict, *, held: str | None = None, region_unresolved: bool = False) -> str:
    """Stable reason for the unknown bucket. Never treats a 7-day rate as a live signal."""
    if held:
        return held
    if region_unresolved:
        return "region_unresolved"
    if not isinstance(av, dict):
        return "no_signal"
    from .gpu_availability import STATIC_LABEL_STATUS
    from .probe_reason import _explicit
    status = str(av.get("status") or "")
    if av.get("basis") == "vendor_static_label" or status == STATIC_LABEL_STATUS or "static page label" in status.lower():
        return "static_label"
    if av.get("availability_stale") or status.startswith("unknown (stale availability"):
        return "stale"
    if av.get("availability_reason") == "no_source":
        return "no_source"
    explicit = _explicit(av)
    if explicit in ("quota", "region"):
        return explicit
    return "no_signal"


# P108 (marxsignal, hermesagentj, synapseguide): unknown stock reasons split by whether a later stock
# check can recover a firm reading. stale / held_stale are readings that existed and aged out or were held
# as stale, so a refresh can recover them. Every other unknown reason (no_signal, no_source, static_label,
# quota, region, region_unresolved, owner_hold, and any future reason) is not treated as recoverable.
UNKNOWN_RECOVERABLE_REASONS = ("stale", "held_stale")
UNKNOWN_RECOVERABILITY_RULE = (
    "recoverable: the unknown row had a stock reading that aged out (stale) or is held as stale (held_stale); "
    "a later stock check can recover it. unrecoverable: every other unknown reason (no_signal, no_source, "
    "static_label, quota, region, region_unresolved, owner_hold); a re-check is not expected to produce a "
    "firm reading. Unknown is not sold out."
)


def unknown_recoverability(reason: str | None) -> str:
    return "recoverable" if reason in UNKNOWN_RECOVERABLE_REASONS else "unrecoverable"


def unknown_reason_counts(unknown_rows: list) -> dict:
    """P108: counts of unknown rows by reason, split recoverable vs unrecoverable."""
    by_reason: dict[str, int] = {}
    rec: dict[str, int] = {}
    unrec: dict[str, int] = {}
    for x in unknown_rows:
        reason = (x.get("reason") if isinstance(x, dict) else None) or "no_signal"
        by_reason[reason] = by_reason.get(reason, 0) + 1
        bucket = rec if unknown_recoverability(reason) == "recoverable" else unrec
        bucket[reason] = bucket.get(reason, 0) + 1
    return {
        "unknown_by_reason": dict(sorted(by_reason.items())),
        "unknown_recoverable_count": sum(rec.values()),
        "unknown_unrecoverable_count": sum(unrec.values()),
        "unknown_recoverable_by_reason": dict(sorted(rec.items())),
        "unknown_unrecoverable_by_reason": dict(sorted(unrec.items())),
        "unknown_recoverability_rule": UNKNOWN_RECOVERABILITY_RULE,
    }


def _mark_unknown(item: dict, r: dict, av: dict, now, held_entry: dict | None = None) -> None:
    """Label each unknown row recoverable/unrecoverable, refresh action, and unknown/held_stale timing."""
    from .freshness_guard import unknown_timing_fields
    cls = unknown_recoverability(item.get("reason"))
    item["unknown_recoverability"] = cls
    if cls == "recoverable":
        item["refresh_action"] = _refresh_action(r, av, now)
    item.update(unknown_timing_fields(item, av, held_entry=held_entry))


def _refresh_action(r: dict, av: dict, now) -> dict:
    """P108: refresh action for a recoverable unknown row (stale / held_stale).

    The action itself is always "refresh": the row had a reading that aged out or was held as stale.
    Schedule fields come only from the existing stock-check schedule (P40) and only when that schedule
    covers the row (will_backfill true). Otherwise they are null: a held_stale row is held for its price
    age, and the stock schedule saying "no stock source" would wrongly suggest nothing can refresh it.
    The schedule basis text is not copied.
    """
    from .check_schedule import stock as _next_stock
    src = dict(av) if isinstance(av, dict) else {}
    src["in_stock"] = None  # unknown bucket: no firm current answer
    sched = _next_stock({"availability": src}, now) or {}
    covered = sched.get("will_backfill") is True
    return {
        "action": "refresh",
        "next_check_at": sched.get("next_check_at") if covered else None,
        "will_backfill": True if covered else None,
        "backfill_eta": sched.get("backfill_eta") if covered else None,
    }


def _is_static_label(av: dict) -> bool:
    from .gpu_availability import STATIC_LABEL_STATUS
    if not isinstance(av, dict):
        return False
    status = str(av.get("status") or "")
    return av.get("basis") == "vendor_static_label" or status == STATIC_LABEL_STATUS or "static page label" in status.lower()


def _live_item(r: dict, av: dict, reason: str | None = None, now=None, from_rates: bool = True) -> dict:
    """One find_available_gpus row. stock_level is passed through only when sourced; never invented."""
    from .ids import rate_id as _rate_id
    from .gpu_availability import last_known
    advertiser = r.get("advertiser") or r.get("vendor")
    hourly = r.get("hourly_equiv_usd")
    if not isinstance(hourly, (int, float)):
        hourly = r.get("hourly_usd") if isinstance(r.get("hourly_usd"), (int, float)) else None
    av = av if isinstance(av, dict) else {}
    item = {
        "advertiser": advertiser,
        "vendor": advertiser,
        "gpu": r.get("gpu"),
        "tier": r.get("tier"),
        "tier_class": tier_class(r),
        "rate_id": _rate_id(r),
        "hourly_usd": hourly,
        "vram_gb": r.get("vram_gb"),
        "gpu_count": r.get("gpu_count") or 1,
        "min_gpus": r.get("min_gpus") or 1,
        "in_stock": av.get("in_stock") if av.get("in_stock") in (True, False) else None,
        "checked_at": to_utc_z(av.get("checked_at") or r.get("checked_at")),
        "source_url": r.get("source_url"),
    }
    if av.get("stock_level"):
        item["stock_level"] = str(av["stock_level"])
    from .gpu_availability import annotate_last_known_window
    av = annotate_last_known_window(av)
    if "availability_expires_at" in av:
        item["availability_expires_at"] = to_utc_z(av.get("availability_expires_at"))
    if av.get("availability_expires_claim"):
        item["availability_expires_claim"] = av["availability_expires_claim"]
    if av.get("max_age_hours") is not None:
        item["max_age_hours"] = av["max_age_hours"]
    v, ts = last_known(av)
    if not isinstance(v, bool):
        v, ts = av.get("last_known_in_stock"), av.get("last_known_at")
    if isinstance(v, bool) and ts:
        item["last_known_in_stock"] = v
        item["last_known_at"] = to_utc_z(ts)
        if av.get("last_known_expires_at"):
            item["last_known_expires_at"] = to_utc_z(av.get("last_known_expires_at"))
        if av.get("last_known_max_age_hours") is not None:
            item["last_known_max_age_hours"] = av["last_known_max_age_hours"]
        if "last_known_outside_window" in av:
            item["last_known_outside_window"] = av["last_known_outside_window"]
    if av.get("availability_stale"):
        item["availability_stale"] = True
    # P77 / P44 (additive): shared-host counts; id lists are not copied here
    for k in ("host_id_basis", "hosts_shared_with_previous", "hosts_added", "hosts_removed", "previous_snapshot_at"):
        if k in av:
            item[k] = av[k]
    from .rate_dates import min_bill as _min_bill
    from .node_identity import identity_fields
    item["min_bill_usd_per_hour"], item["min_bill_basis"] = _min_bill(r)
    item.update(identity_fields(r))
    if reason:
        item["reason"] = reason
        item["in_stock"] = None  # never claim a live in_stock bool in the unknown bucket
    # P74: stock age at call time. Display only; _fresh_key still ranks on checked_at / price.
    from .stock_age import stock_age_fields
    from .stock_read_state import stock_read_outcome_fields
    _age = stock_age_fields(av, now)
    item.update(_age)
    # P109 (a)/(b): the effective stock guard and the last-seen age beside stock_age_hours (display only)
    from .freshness_guard import guard_fields as _guard_fields
    item.update(_guard_fields(av, _age))
    item.update(stock_read_outcome_fields({"availability": av}, now))
    from .last_known_stock import last_known_stock_fields
    item.update(last_known_stock_fields({"availability": av}, now))
    from .check_receipt import PRICE_FEED_KEYS, ROW_NOT_IN_RATES, check_receipt_fields
    from .check_receipt import tool_stock_receipt
    item.update(tool_stock_receipt(item, r, {"availability": av}, now, from_rates=from_rates))  # P95: at the tool clock
    if any(k in r for k in PRICE_FEED_KEYS):
        item.update({k: r[k] for k in PRICE_FEED_KEYS if k in r})  # P95: price receipt as published on the feed rate
    elif not from_rates:
        # P95 F2: a find_available_gpus row built from held_stale (not a published rates[] row) has no price receipt.
        item.update({k: None for k in PRICE_FEED_KEYS})
        item["price_check_at_null_reason"] = ROW_NOT_IN_RATES
        item["price_check_request_id_null_reason"] = ROW_NOT_IN_RATES
    return item

UNKNOWN_BY_VENDOR_RULE = (
    "unknown_by_vendor: one entry per advertiser with at least one unknown row, sorted by advertiser "
    "(case-insensitive), built from every unknown row before include_unknown=false or compact mode omits the rows, "
    "so the counts of each entry sum to unknown_total and each by_reason sums to unknown_by_reason. "
    "probe_attempted_at is the newest stock_check_at (the stock-check receipt time) among that vendor's unknown rows, "
    "with probe_attempted_at_basis from the row that supplied it; it is never the price checked_at and never the "
    "crashed-probe probe_attempted_at. It is null with probe_attempted_at_null_reason (never_checked when no row was "
    "checked, otherwise no_attempt_time_recorded) when no unknown row of the vendor has a stock_check_at. "
    "stale_after is the earliest availability_expires_at among that vendor's unknown rows, or null with "
    "stale_after_null_reason (never_read when every unknown row of the vendor was never read, otherwise "
    "no_expiry_recorded). No timestamp is invented. Unknown is not sold out."
)
_UNKNOWN_READ_STATE_ORDER = ("never_read", "read", "read_expired")


def _count_values(rows: list, key: str, default: str | None = None) -> dict:
    counts: dict[str, int] = {}
    for x in rows:
        v = x.get(key) if isinstance(x, dict) else None
        if v is None:
            v = default
        v = "null" if v is None else str(v)
        counts[v] = counts.get(v, 0) + 1
    return counts


def unknown_by_vendor(unknown_rows: list) -> list:
    """P126: per-vendor roll-up of the unknown bucket (counts, read states, stock-check receipt, expiry)."""
    groups: dict = {}
    for x in unknown_rows:
        if not isinstance(x, dict):
            continue
        v = x.get("advertiser") or x.get("vendor")
        groups.setdefault(v, []).append(x)
    out = []
    for v in sorted(groups, key=lambda s: ((s or "").lower(), s or "")):
        g = groups[v]
        states = _count_values(g, "stock_read_state")
        by_state = {s: states[s] for s in _UNKNOWN_READ_STATE_ORDER if states.get(s)}
        by_state.update({s: n for s, n in sorted(states.items()) if s not in _UNKNOWN_READ_STATE_ORDER})
        checked = []
        for x in g:
            ts = _parse_dt(x.get("stock_check_at"))
            if ts is not None:
                checked.append((ts, x))
        exp = []
        for x in g:
            ts = _parse_dt(x.get("availability_expires_at"))
            if ts is not None:
                exp.append((ts, x))
        e = {
            "advertiser": v,
            "count": len(g),
            "by_reason": dict(sorted(_count_values(g, "reason", "no_signal").items())),
            "by_read_state": by_state,
            "by_recoverability": dict(sorted(_count_values_recoverability(g).items())),
        }
        if checked:
            _, src = max(checked, key=lambda t: t[0])
            e["probe_attempted_at"] = src.get("stock_check_at")
            e["probe_attempted_at_basis"] = src.get("stock_check_at_basis")
            e["probe_attempted_at_null_reason"] = None
        else:
            reasons = {x.get("stock_check_at_null_reason") for x in g}
            e["probe_attempted_at"] = None
            e["probe_attempted_at_basis"] = None
            e["probe_attempted_at_null_reason"] = (
                "never_checked" if reasons <= {None, "never_checked"} else "no_attempt_time_recorded")
        e["by_answer_class"] = dict(sorted(_count_values(g, "stock_check_outcome", "unknown").items()))
        e["by_stock_read_outcome"] = dict(sorted(_count_values(g, "stock_read_outcome", "unknown").items()))
        if exp:
            _, src = min(exp, key=lambda t: t[0])
            e["stale_after"] = src.get("availability_expires_at")
            e["stale_after_null_reason"] = None
        else:
            e["stale_after"] = None
            e["stale_after_null_reason"] = (
                "never_read" if all(x.get("stock_read_state") == "never_read" for x in g) else "no_expiry_recorded")
        e["rows_with_stock_check_at"] = len(checked)
        e["rows_with_availability_expires_at"] = len(exp)
        out.append(e)
    return out


def _count_values_recoverability(rows: list) -> dict:
    counts: dict[str, int] = {}
    for x in rows:
        reason = (x.get("reason") if isinstance(x, dict) else None) or "no_signal"
        v = x.get("unknown_recoverability") or unknown_recoverability(reason)
        counts[v] = counts.get(v, 0) + 1
    return counts



def find_available_gpus(data: dict, gpu: str, gpus: int = 1, limit: int = 10,
                        on_demand_only: bool = True, region: str | None = None,
                        vendor: str | None = None, now: datetime | None = None,
                        needed_until: str | None = None,
                        needed_from: str | None = None, include_unknown: bool = True,
                        history: dict | None = None,
                        max_stock_age_hours: float | None = None, term: str | None = None) -> dict:
    from . import quantity_pricing as _qp
    if not isinstance(include_unknown, bool):
        raise DealError("invalid_argument", "include_unknown must be true or false")
    # P108: build with every unknown row listed so P116 quantity pricing sees the same unknown rows either way;
    # include_unknown=false omits them afterwards, keeping the counts by reason.
    out = _find_available_gpus(data, gpu, gpus, limit, on_demand_only, region, vendor, now, needed_until, needed_from,
                               include_unknown=True, max_stock_age_hours=max_stock_age_hours, term=term)
    try:
        _qp.annotate_find(out, data, history, gpus)
    except Exception:  # noqa: BLE001  display-only fields never turn an answer into an error
        pass
    if isinstance(out, dict):
        out.pop("_p116_available", None)
    if isinstance(out, dict) and not include_unknown and "unknown" in out:
        omitted = out.get("unknown") or []
        out["include_unknown"] = False
        out["unknown_rows_included"] = False
        out["unknown"] = []
        out["unknown_rows_omitted"] = len(omitted)
    return out


def _find_available_gpus(data: dict, gpu: str, gpus: int = 1, limit: int = 10,
                        on_demand_only: bool = True, region: str | None = None,
                        vendor: str | None = None, now: datetime | None = None,
                        needed_until: str | None = None,
                        needed_from: str | None = None, include_unknown: bool = True,
                        max_stock_age_hours: float | None = None, term: str | None = None) -> dict:
    """Who has N x GPU free right now, among tracked providers, from existing availability only.

    Ranks confirmed live in-stock rows by stock freshness then price. Sold-out and unknown
    rows are listed separately with a reason. Never invents stock or a free-GPU count.
    A last-known sold-out row with in_stock null is listed under unknown, not sold_out;
    only a firm current in_stock False observation is sold_out.
    """
    from .ids import rate_id as _rate_id
    from .gpu import min_gpus_unmet
    from .gpu_availability import request_availability, now_utc
    from .owner_hold import is_held
    from . import serverless as _sl
    from . import eligibility as EL

    vram_m = re.search(r"\b(\d{2,3})\s*gb\b", gpu or "", re.I)
    want_vram = int(vram_m.group(1)) if vram_m else None
    q = _tokens(re.sub(r"\b\d{2,3}\s*gb\b", " ", gpu or "", flags=re.I))
    if not q:
        raise DealError("invalid_argument", arg_hints.required_gpu("gpu is required, e.g. 'H100', 'A100 SXM', 'A100 80GB', 'RTX 4090'", "find_available_gpus"))
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_LIMIT:
        raise DealError("invalid_argument", f"limit must be an integer 1-{MAX_LIMIT}")
    if not isinstance(gpus, int) or isinstance(gpus, bool) or not 1 <= gpus <= 1024:
        raise DealError("invalid_argument", "gpus must be an integer 1-1024")
    if not isinstance(include_unknown, bool):
        raise DealError("invalid_argument", "include_unknown must be true or false")
    if vendor is not None and (not isinstance(vendor, str) or not vendor.strip()):
        raise DealError("invalid_argument", "vendor must be a non-empty string when set")
    if region is not None and (not isinstance(region, str) or not region.strip()):
        raise DealError("invalid_argument", "region must be a non-empty string when set")

    from .horizon import annotate_available, validate_window
    needed_from_dt, needed_until_dt = validate_window(needed_from, needed_until)
    from .freshness_guard import validate_max_stock_age
    cutoff = validate_max_stock_age(max_stock_age_hours)  # P109 (c)

    clock = now
    if clock is None:
        clock = now_utc()
    elif clock.tzinfo is None:
        clock = clock.replace(tzinfo=timezone.utc)
    clock = clock.astimezone(timezone.utc)
    want_vendor = vendor.strip().lower() if vendor else None

    def _matches(r: dict) -> bool:
        if not isinstance(r, dict):
            return False
        if not set(q) <= set(_tokens(r.get("gpu") or "")):
            return False
        if want_vram is not None and r.get("vram_gb") != want_vram:
            return False
        if want_vendor and want_vendor not in (r.get("advertiser") or "").lower() and want_vendor not in (r.get("vendor") or "").lower():
            return False
        return True

    rows = [r for r in (data.get("rates") or []) if _matches(r) and isinstance(r.get("hourly_equiv_usd"), (int, float))]
    held_hits = []
    for h in data.get("held_stale") or []:
        for rec in (h.get("records") or [{}]):
            row = {**rec, "advertiser": h.get("vendor") or rec.get("advertiser"),
                   "vendor": h.get("vendor") or rec.get("vendor"),
                   "source_url": rec.get("source_url") or h.get("source_url"),
                   "checked_at": rec.get("checked_at") or h.get("checked_at"),
                   "tier": rec.get("tier") or rec.get("tier") or "On-demand"}
            if _matches(row):
                held_hits.append((row, rec.get("availability") if isinstance(rec.get("availability"), dict) else {}, h))
    if not rows and not held_hits:
        raise DealError("not_found", arg_hints.unknown_gpu(f"No tracked price for GPU '{gpu}'. Tracked models: {', '.join(gpu_models(data))}", gpu, gpu_models(data), "find_available_gpus"))

    cons = EL.normalize(gpu=gpu, region=region.strip() if region else None, in_stock="ignore")
    available, sold_out, unknown, excluded_min = [], [], [], []
    av_by_item: dict = {}  # P109 (c): guarded availability per built row, for the caller's cutoff
    excluded_non_on_demand = 0
    excluded_reserved = 0
    excluded_serverless = 0
    excluded_other_region = 0
    # P115 (rivetquill): optional term filter, applied before bucketing (so before any cheapest-per-check pick).
    from .stock_check_counts import (validate_term, term_selects_reserved, row_matches_term, term_months,
                                     term_disclosure, counts_for, cheapest_per_stock_check, RULE)
    term = validate_term(term)
    term_reserved = term_selects_reserved(term)
    excluded_by_term = 0
    excluded_term_unknown = 0

    def _bucket(r: dict, av: dict, *, held: str | None = None, region_unresolved: bool = False, from_rates: bool = True, held_entry: dict | None = None):
        from .gpu_availability import is_firm_observation
        if held or region_unresolved or _is_static_label(av):
            item = _live_item(r, av, _unknown_stock_reason(av, held=held, region_unresolved=region_unresolved), now=clock, from_rates=from_rates)
            _mark_unknown(item, r, av, clock, held_entry=held_entry)
            unknown.append(item)
            return
        # P64: quota/region/check failures are not firm, even if in_stock was stored as a bool.
        if isinstance(av, dict) and is_firm_observation(av) and av.get("in_stock") is True:
            item = _live_item(r, av, from_rates=from_rates, now=clock)
            available.append(item)
            av_by_item[id(item)] = av
        elif isinstance(av, dict) and is_firm_observation(av) and av.get("in_stock") is False:
            sold_out.append(_live_item(r, av, from_rates=from_rates, now=clock))
        else:
            item = _live_item(r, av, _unknown_stock_reason(av), now=clock, from_rates=from_rates)
            _mark_unknown(item, r, av, clock)
            unknown.append(item)

    for r in rows:
        if _sl.rate_reason(r):
            excluded_serverless += 1
            continue
        if is_held(r.get("advertiser")):
            av = request_availability(r["availability"], clock) if isinstance(r.get("availability"), dict) else {}
            _bucket(r, av, held="owner_hold")
            continue
        tc = tier_class(r)
        if term is not None:
            if not row_matches_term(r, term):
                excluded_by_term += 1
                if term not in ("on_demand", "reserved") and tc == "reserved" and term_months(r.get("tier")) is None:
                    excluded_term_unknown += 1
                continue
        if not term_reserved:
            if on_demand_only and not on_demand_for_filter(r):
                excluded_non_on_demand += 1
                continue
            if tc == "reserved":
                excluded_reserved += 1
                continue
        if min_gpus_unmet(r, gpus):
            from .rate_dates import min_bill as _min_bill
            mb, basis = _min_bill(r)
            from .node_identity import identity_fields
            excluded_min.append({
                "vendor": r.get("advertiser"), "gpu": r.get("gpu"), "tier": r.get("tier"),
                "min_gpus": r.get("min_gpus") or 1, "gpu_count": r.get("gpu_count"),
                "hourly_usd": r.get("hourly_equiv_usd"), "rate_id": _rate_id(r),
                "source_url": r.get("source_url"),
                "checked_at": to_utc_z(r.get("verified_at") or r.get("checked_at")),
                "reason": "min_gpus exceeds requested gpus",
                "min_bill_usd_per_hour": mb, "min_bill_basis": basis,
                **identity_fields(r),
            })
            continue
        av = request_availability(r["availability"], clock) if isinstance(r.get("availability"), dict) else {}
        ev = EL.evaluate(r, cons, clock)
        if cons.get("region") and any(u["constraint"] == "region" for u in ev["unmet"]):
            excluded_other_region += 1
            continue
        region_unresolved = bool(cons.get("region") and any(u["constraint"] == "region" for u in ev["unknown"]))
        _bucket(r, av, region_unresolved=region_unresolved)

    for row, av, held_entry in held_hits:
        if term is not None and not row_matches_term(row, term):
            excluded_by_term += 1
            if term not in ("on_demand", "reserved") and tier_class(row) == "reserved" and term_months(row.get("tier")) is None:
                excluded_term_unknown += 1
            continue
        # Do not synthesize availability.checked_at from the price-row stamp.
        # Price-row checked_at is never attempt evidence (GPU-PRICES-FIELDS).
        # An empty av yields never_attempted / never_read; the item may still
        # surface the price stamp on checked_at for display.
        _bucket(row, av, held="held_stale", from_rates=False, held_entry=held_entry)

    def _fresh_key(item: dict):
        ts = _parse_dt(item.get("checked_at")) if item.get("checked_at") else None
        stamp = ts.timestamp() if ts else float("-inf")
        price = item["hourly_usd"] if isinstance(item.get("hourly_usd"), (int, float)) else float("inf")
        return (-stamp, price, item.get("advertiser") or "", item.get("gpu") or "")

    available.sort(key=_fresh_key)
    sold_out.sort(key=_fresh_key)
    unknown.sort(key=lambda x: (x.get("reason") or "", x.get("advertiser") or "", x.get("gpu") or ""))
    unknown_counts = unknown_reason_counts(unknown)
    unknown_vendor_rollup = unknown_by_vendor(unknown)

    if cutoff is not None:
        # P109 (c): narrow before the horizon buckets and the limit, so every count reflects the cutoff.
        from .freshness_guard import split_caller_cutoff
        available, _moved_rows = split_caller_cutoff(available, av_by_item, cutoff, clock)
        unknown = sorted(unknown + _moved_rows,
                         key=lambda x: (x.get("reason") or "", x.get("advertiser") or "", x.get("gpu") or ""))
        unknown_counts = unknown_reason_counts(unknown)  # P108 counts include rows moved by the cutoff
        unknown_vendor_rollup = unknown_by_vendor(unknown)  # P126 roll-up includes rows moved by the cutoff

    horizon = annotate_available(
        available, needed_from=needed_from_dt, needed_until=needed_until_dt, limit=limit,
    )
    note = ("available is confirmed live in-stock after the call-time stale guard "
            "(8h AVAIL_MAX_AGE_H or a shorter claim lifetime). Unknown is not sold out. "
            "stock_level is the vendor's own text when present, not a computed free-GPU count. "
            "availability_rate_7d is not used.")
    if "horizon_note" in horizon:
        note = note + " " + horizon.pop("horizon_note")

    out = {
        "gpu": gpu,
        "gpus": gpus,
        "vendor": vendor.strip() if vendor else None,
        "region": cons.get("region"),
        "on_demand_only": bool(on_demand_only),
        "as_of": to_utc_z(clock),
        "availability_collected_at": to_utc_z(data.get("availability_collected_at")),
        "available_total": len(available),
        "sold_out_total": len(sold_out),
        "unknown_total": len(unknown),
        "_p116_available": available,  # P116: every confirmed-available row before limit
        "available": available[:limit],
        "sold_out": sold_out,
        "unknown": unknown,
        "count": min(limit, len(available)),
        "min_gpus_unmet": len(excluded_min),
        "excluded_min_gpus": excluded_min,
        "excluded_non_on_demand": excluded_non_on_demand,
        "excluded_reserved": excluded_reserved,
        "excluded_serverless": excluded_serverless,
        "excluded_other_region": excluded_other_region,
        "scope": "confirmed in-stock among tracked providers",
        "data_source": GPU_PRICES_URL,
        "feed_updated_at": to_utc_z(data.get("feed_updated_at")),
        "note": note,
    }
    out.update(horizon)
    if cutoff is not None:
        from .freshness_guard import cutoff_note
        _moved = sum(1 for x in unknown if x.get("reason") == "caller_cutoff")
        out["max_stock_age_hours"] = cutoff
        out["excluded_by_caller_cutoff"] = _moved
        note = cutoff_note(cutoff, _moved, len(available))
        out["caller_cutoff_note"] = note
        out["note"] = (out.get("note") or "") + " " + note
    # P108: outages are attached from every unknown row, even when include_unknown=false omits the rows.
    _attach_provider_outages(out, data, (out.get("available") or []) + (out.get("sold_out") or []) + list(unknown))
    out.update(unknown_counts)
    # P126: per-vendor unknown roll-up, attached before include_unknown=false omits the rows.
    out["unknown_by_vendor"] = unknown_vendor_rollup
    out["unknown_by_vendor_rule"] = UNKNOWN_BY_VENDOR_RULE
    out["include_unknown"] = include_unknown
    out["unknown_rows_included"] = bool(include_unknown)
    if not include_unknown:
        out["unknown"] = []
        out["unknown_rows_omitted"] = len(unknown)
    else:
        out["unknown_rows_omitted"] = 0
    from .stale_planning import AVAILABLE_DEFINITION
    out["available_definition"] = AVAILABLE_DEFINITION
    # P115: distinct stock checks beside the row counts of each bucket (full buckets, before limit).
    buckets = {"available": available, "sold_out": sold_out, "unknown": unknown}
    out["distinct_stock_check_counts"] = {k: counts_for(v) for k, v in buckets.items()}
    out["distinct_stock_check_counts"]["all"] = counts_for(available + sold_out + unknown)
    out["distinct_stock_check_counts_rule"] = RULE
    listed = available + sold_out + unknown
    out["cheapest_per_stock_check"], out["cheapest_per_stock_check_rows_without_request_id"] = cheapest_per_stock_check(
        listed, listed, price_key="hourly_usd")
    out.update(term_disclosure(term, excluded_by_term, excluded_term_unknown, len(listed),
                               term_reserved and bool(on_demand_only)))
    if term is not None and not listed:
        out["note"] = out["note"] + (f" No tracked '{gpu}' row matches term={term} ({excluded_by_term} row(s) left out by the "
                                     "term filter); no other term is substituted.")
    return out


def public_view(deal: dict, fields: tuple[str, ...] = PUBLIC_FIELDS) -> dict:
    out = {k: deal.get(k) for k in fields if k in deal}
    if "redeem_url" in fields and (t := tracked_url(deal, "mcp")):
        out["tracked_url"] = t  # additive: counted /go/ redirect to the same redeem_url
    return out


def _parse_dt(s: Any) -> datetime | None:
    """Parse an ISO-8601 datetime. Accepts a trailing Z, numeric offsets, and naive values (treated as UTC)."""
    if not isinstance(s, str) or not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def to_utc_z(value: Any) -> Any:
    """Format an ISO-8601 datetime as UTC with a Z suffix (e.g. 2026-11-22T18:51:23Z).

    Parsing is backward compatible: Z, +00:00, other numeric offsets, and naive UTC are accepted.
    Non-datetime values, including date-only YYYY-MM-DD strings, are returned unchanged.
    """
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not isinstance(value, str) or "T" not in value:
        return value
    dt = _parse_dt(value)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else value


def apply_utc_z(obj: Any) -> Any:
    """Walk a JSON-like structure and rewrite every datetime string to UTC Z. Mutates dicts/lists in place."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            obj[k] = apply_utc_z(v)
        return obj
    if isinstance(obj, list):
        for i, v in enumerate(obj):
            obj[i] = apply_utc_z(v)
        return obj
    return to_utc_z(obj)


def deal_catalog_updated_at(root: Path | str | None = None) -> str | None:
    """Stamp of the served deal catalog: api/v1/deals.json updated_at when present, else deals.json.

    That is the later of the source catalog's updated_at and data/feed_state.json when served
    deal content last changed (rel054). It is not a GPU price-check time and is never advanced
    to match feed_updated_at. Returned as written in those files; apply_utc_z emits UTC Z.
    """
    base = Path(root) if root is not None else Path(__file__).resolve().parents[1]
    for rel in ("api/v1/deals.json", "deals.json"):
        path = base / rel
        if not path.is_file():
            continue
        try:
            v = json.loads(path.read_text(encoding="utf-8")).get("updated_at")
        except (OSError, ValueError):
            continue
        if isinstance(v, str) and v.strip():
            return v
    return None


def _terms(q: str | None) -> list[str]:

    return [t for t in (q or "").lower().split() if t]


def relevance(deal: dict, terms: list[str]) -> float:
    if not terms:
        return 0.0
    title = (deal.get("title") or "").lower()
    adv = (deal.get("advertiser") or "").lower()
    tags = [t.lower() for t in deal.get("tags") or []]
    other = " ".join(str(deal.get(k) or "") for k in ("unit", "pricing_note", "category")).lower()
    score = 0.0
    for t in terms:
        if t == adv or t in adv.split():
            score += 3
        if t in tags:
            score += 2
        if t in title:
            score += 1.5
        elif t in other:
            score += 0.5
    return score


def rank_key(deal: dict, terms: list[str] | None = None, now: datetime | None = None) -> tuple:
    """Higher customer value sorts first. Never reads affiliate/commission fields."""
    now = now or datetime.now(timezone.utc)
    s = OFFER_TYPE_SCORE.get(deal.get("offer_type") or "standard_referral", 0.0)
    s += relevance(deal, terms or [])
    price = deal.get("price_usd")
    if isinstance(price, (int, float)):
        s += 1.0 if price == 0 else max(0.0, 0.8 - min(price, 200) / 250)  # cheaper is better
    v = _parse_dt(deal.get("verified_at"))
    if v:
        age_days = max(0.0, (now - v).total_seconds() / 86400)
        s += max(0.0, 1.0 - age_days / 90)  # fresh verification up to +1, decays over 90 days
    exp = _parse_dt(deal.get("expires_at"))
    if exp and exp < now:
        s -= 10  # expired offers sink
    return (-round(s, 6), (deal.get("advertiser") or "").lower(), deal.get("id") or "")


def _encode_cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(json.dumps({"o": offset}).encode()).decode().rstrip("=")


def _decode_cursor(cursor: str) -> int:
    try:
        pad = "=" * (-len(cursor) % 4)
        o = json.loads(base64.urlsafe_b64decode(cursor + pad))["o"]
        if not isinstance(o, int) or o < 0:
            raise ValueError
        return o
    except Exception:
        raise DealError("invalid_cursor", "cursor is malformed; pass next_cursor from a previous result") from None


def search(deals: list[dict], query: str | None = None, category: str | None = None,
           offer_type: str | None = None, max_price: float | None = None, tags: list[str] | None = None,
           limit: int = DEFAULT_LIMIT, cursor: str | None = None, now: datetime | None = None) -> dict:
    if offer_type and offer_type not in OFFER_TYPES:
        raise DealError("invalid_argument", arg_hints.bad_enum(f"offer_type must be one of {', '.join(OFFER_TYPES)}", offer_type or "", list(OFFER_TYPES), 'search_deals(offer_type="verified_discount")'))
    if not isinstance(limit, int) or limit < 1 or limit > MAX_LIMIT:
        raise DealError("invalid_argument", f"limit must be 1..{MAX_LIMIT}")
    if max_price is not None and (not isinstance(max_price, (int, float)) or max_price < 0):
        raise DealError("invalid_argument", "max_price must be a non-negative number")
    terms = _terms(query)
    want_tags = {t.lower() for t in tags or []}
    out = []
    for d in deals:
        if category and (d.get("category") or "").lower() != category.lower():
            continue
        if offer_type and d.get("offer_type") != offer_type:
            continue
        if max_price is not None:
            p = d.get("price_usd")
            if not isinstance(p, (int, float)) or p > max_price:  # null = unknown, excluded
                continue
        if want_tags and not want_tags <= {t.lower() for t in d.get("tags") or []}:
            continue
        if terms and relevance(d, terms) == 0:
            continue
        out.append(d)
    out.sort(key=lambda d: rank_key(d, terms, now))
    offset = _decode_cursor(cursor) if cursor else 0
    page = out[offset:offset + limit]
    nxt = offset + limit
    return {"total": len(out), "count": len(page),
            "results": [public_view(d, SUMMARY_FIELDS) for d in page],
            "next_cursor": _encode_cursor(nxt) if nxt < len(out) else None}


# Retired duplicate deal ids -> the record that carries the vendor's data (audit E3/F5).
DEAL_ALIASES = {"deal-cloreai-001": "deal-clore-ai"}


def get_deal(deals: list[dict], deal_id: str) -> dict:
    if not deal_id or not isinstance(deal_id, str):
        raise DealError("invalid_argument", "id is required")
    deal_id = DEAL_ALIASES.get(deal_id, deal_id)
    for d in deals:
        if d.get("id") == deal_id:
            return public_view(d)
    raise DealError("not_found", f"No deal with id {deal_id!r}")


def compare(deals: list[dict], ids: list[str]) -> dict:
    if not isinstance(ids, list) or not 2 <= len(ids) <= 5:
        raise DealError("invalid_argument", "ids must contain 2-5 deal ids")
    if len(set(ids)) != len(ids):
        raise DealError("invalid_argument", "ids must be unique")
    by_id = {d.get("id"): d for d in deals}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise DealError("not_found", f"Unknown deal id(s): {', '.join(missing)}")
    rows = sorted((by_id[i] for i in ids), key=lambda d: rank_key(d))
    cols = ("id", "advertiser", "category", "offer_type", "price_usd", "list_price_usd", "unit",
            "billing_period", "promo_code", "expires_at", "verified_at", "redeem_url", "pricing_note", "signup",
            "price_null_reason", "source_url", "disclosure", "plain_url")
    return {"order": "customer_value", "deals": [public_view(d, cols) for d in rows],
            "note": "price_usd null = unknown, not free. Confirm terms on the vendor page before spending."}
