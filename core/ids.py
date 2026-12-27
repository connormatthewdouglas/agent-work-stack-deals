"""Stable identities shared by the GPU price history, get_price_changes and (T39) quote receipts.

rate_id: one economic offer (vendor, GPU, VRAM, GPU count, tier CLASS, billing unit, the commitment
term for reserved/monthly rates, and a lowest-minimum-bill marker when present). Built from the tier class,
not the display label, so a cosmetic tier rename keeps the same id; a change in GPU/VRAM/count/billing/tier class
is a different configuration. P78 publishes a second concurrent Lium offer labelled "(lowest minimum bill)"
under the same class/count as the cheapest-per-GPU row; that label is part of the identity so the two offers
do not share a rate_id. A published id is never reused for a different offer (RESERVED_RATE_IDS). event_id / snapshot_id / cursors identify price-change events for lossless watchers.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re

RATE_ID_LEN = 12
CURSOR_VERSION = 1


def _norm(s) -> str:
    return " ".join(str(s or "").lower().split())


def _int(v, default=None):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


_TERM_RE = re.compile(r"(\d+)\s*-?\s*(month|mo|year|yr|week|wk)s?\b", re.I)
_TERM_UNIT = {"month": "mo", "mo": "mo", "year": "yr", "yr": "yr", "week": "wk", "wk": "wk"}


def commitment_term(tier: str | None) -> str | None:
    """'3 Month (reserved)' -> '3mo'. A commitment length is part of the economic offer (1-month vs 3-month)."""
    m = _TERM_RE.search(tier or "")
    return f"{int(m.group(1))}{_TERM_UNIT[m.group(2).lower()]}" if m else None


def is_lowest_minimum_bill(row: dict) -> bool:
    """P78 second Lium offer: the official tier label ends with '(lowest minimum bill)'."""
    return "lowest minimum bill" in _norm(row.get("tier"))


_FLEX_WORD_RE = re.compile(r"(^|[^a-z0-9])flex([^a-z0-9]|$)", re.I)
LIUM_FLEX_MARKER = "lium-flex"


def is_lium_flex(row: dict) -> bool:
    """Lium's on-demand "Marketplace flex node (...)" tier. Its tier class is "marketplace", the same as
    "Marketplace secure node", so without a marker both offers hash to one rate_id."""
    vendor = _norm(row.get("vendor") or row.get("advertiser") or row.get("provider"))
    return vendor == "lium" and bool(_FLEX_WORD_RE.search(str(row.get("tier") or "")))


def rate_identity(row: dict) -> str:
    """The normalized identity string a rate_id hashes (exposed for debugging and tests)."""
    from .deals import tier_class  # lazy: deals imports a lot and must not import ids at module load
    tc = tier_class(row)
    term = commitment_term(row.get("tier")) if tc in ("reserved", "dedicated-monthly") else None
    parts = [_norm(row.get("vendor") or row.get("advertiser")), _norm(row.get("gpu")),
             str(_int(row.get("vram_gb"), "")), str(_int(row.get("gpu_count"), 1) or 1),
             tc, _norm(row.get("billing_unit") or "hourly")]
    if term:
        parts.append(term)
    if is_lowest_minimum_bill(row):
        parts.append("lowest-minimum-bill")
    # Lium flex is a separate concurrent offer from Lium secure under the same marketplace class/count. The marker is
    # appended only for Lium flex rows, so every previously published rate_id (secure and spot included) is unchanged.
    if is_lium_flex(row):
        parts.append(LIUM_FLEX_MARKER)
    return "|".join(parts)


# A published rate_id is never reused for a different offer. Runcrate's retired hand-curated row
# ("Aggregated lowest live rate (from)", the gpus[] min across sources, published held from 2026-10-30) hashes to the
# same identity as a concrete one-GPU on-demand offer, so the id below stays with that retired series (its published
# history is untouched) and any other offer that hashes to it gets a deterministic distinct id. Only the offers that
# would collide change; every other row's rate_id is byte-identical to before.
RESERVED_RATE_IDS = {"r_2de5184d14bf": "aggregated lowest live rate"}
DISTINCT_FROM_RETIRED_MARKER = "distinct-from-retired-aggregate"


def _hash_id(identity: str) -> str:
    return "r_" + hashlib.sha1(identity.encode("utf-8")).hexdigest()[:RATE_ID_LEN]


def rate_id(row: dict) -> str:
    identity = rate_identity(row)
    rid = _hash_id(identity)
    owner = RESERVED_RATE_IDS.get(rid)
    if owner and owner not in _norm(row.get("tier")):
        rid = _hash_id(identity + "|" + DISTINCT_FROM_RETIRED_MARKER)
    return rid


def snapshot_id(snap: dict) -> str:
    """Date + content hash of a daily snapshot (same file content -> same id)."""
    rows = sorted(((r.get("key"), r.get("price_usd"), r.get("hourly_usd"), r.get("status")) for r in snap.get("rows") or []),
                  key=lambda t: str(t[0]))
    h = hashlib.sha1(json.dumps(rows, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:8]
    return f"{snap.get('date')}.{h}"


def event_id(day: str, rid: str, kind: str) -> str:
    return f"{day}:{rid}:{kind}"


def encode_cursor(seq: int, eid: str | None) -> str:
    raw = json.dumps({"v": CURSOR_VERSION, "seq": int(seq), "eid": eid}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> dict | None:
    """{'seq', 'eid'} or None if the cursor is malformed."""
    try:
        s = str(cursor).strip()
        d = json.loads(base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)).decode("utf-8"))
        if d.get("v") != CURSOR_VERSION or not isinstance(d.get("seq"), int) or d["seq"] < 0:
            return None
        return {"seq": d["seq"], "eid": d.get("eid")}
    except Exception:
        return None


# Keys that are timestamps, time-derived coverage, or identifiers. A rebuild that only
# restamps rows must keep the same content_build_id; a price change must not.
_CONTENT_SKIP = frozenset({
    "last_verified", "fx_date", "observed_hours", "coverage_note", "data_age_hours",
    "stale_age_hours",
    "feed_updated_at", "prices_verified_through", "availability_collected_at",
    "deal_feed_updated_at", "generation_id", "wider_generation_id", "content_build_id",
    # P82: derived at feed_updated_at; a restamp must not change the digest.
    "stock_read_state", "stock_read_outcome", "stock_read_outcome_reason",
    "stock_read_state_as_of",
    # P87: last good stock value / attempt time, derived at feed_updated_at (age and stale are time-derived).
    "last_attempt_at", "last_usable_read_at", "last_known_stock", "last_known_stock_read_at",
    "last_known_stock_age_hours", "last_known_stock_stale", "last_known_stock_reason",
    # P95: check receipt (outcome / basis / null reasons; the _at and _id keys are skipped by suffix), derived at feed_updated_at.
    "stock_check_outcome", "stock_check_outcome_reason", "stock_check_at_basis", "stock_check_at_null_reason",
    "stock_check_request_id_null_reason",
    "price_check_outcome", "price_check_at_basis", "price_check_at_null_reason", "price_check_request_id_null_reason",
    # P91: row pointer at a provider-wide outage; not content (does not end in _id).
    "provider_outage_ref",
})


# Effective-date fields stay in the digest: a vendor price dated in the future is content, not a restamp.
_CONTENT_KEEP = frozenset({"price_effective_at", "effective_at"})


def _skip_content_key(key: str) -> bool:
    k = str(key)
    if k in _CONTENT_KEEP:
        return False
    if k in _CONTENT_SKIP or k.endswith("_at") or k.endswith("_id") or k in ("window_start", "window_end"):
        return True
    return False


def _content_view(obj):
    if isinstance(obj, dict):
        return {k: _content_view(v) for k, v in obj.items() if not _skip_content_key(k)}
    if isinstance(obj, list):
        return [_content_view(v) for v in obj]
    return obj


def content_build_id(rates) -> str:
    """sha256 prefix of canonicalized ranked-row content, excluding timestamps and ids."""
    canon = json.dumps(_content_view(rates), sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]
