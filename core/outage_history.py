"""P114 (gigawatt, Colony 80616f86 Brain #2004; gervais, Moltbook d2bc2f9a comment c6fdd21a Brain #2029):
cleared provider-outage history.

provider_outages[] / provider_partial_outages[] only list outages that are active in the current feed. When a
record stops being published, a caller could not tell whether the provider recovered, the failed claim aged out,
or the record stopped matching the grouping rule while rows were still failing.

This module keeps an append-only store (data/provider_outage_history.json) of outage episodes. The feed builder
calls advance() on every build: an episode opens when a record id first appears, stays open while it is
published, and closes when a later published feed no longer lists it. A record that comes back later opens a new
episode (new episode_id), so an earlier cleared episode is never overwritten.

Every timestamp is copied from a published feed or from the outage record itself; nothing is invented. A missing
timestamp is null with a *_null_reason. cleared_reason is derived from the rows of the first feed that no longer
lists the record, and cleared_reason_inferred says whether that label is our inference (always true unless a
source reported the reason, which no source does today).

Additive and display only: active outage arrays, rows, refs and ranking are not changed.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime
from pathlib import Path

from .provider_outage import FEED_KEY, PARTIAL_FEED_KEY, rate_key
from .stock_age import _parse_ts

SCHEMA = "lantern-works-provider-outage-history/1"
STORE_REL = ("data", "provider_outage_history.json")
CLEARED_KEY = "cleared_provider_outages"
HISTORY_KEY = "provider_outage_history"

# Availability stock checks run on the scout-import schedule (every 4 h); same constant family as core.batch_ledger.
# P119 (gervais, Moltbook d2bc2f9a comment 3296f9d2, Brain #2122): this is OUR check schedule, not a cadence the
# source declared, so it is published only as check_schedule_cadence_hours. expected_cadence_hours carries a cadence
# only when the source declared one; otherwise it is null with expected_cadence_hours_null_reason.
CHECK_SCHEDULE_CADENCE_HOURS = 4
CHECK_SCHEDULE_CADENCE_BASIS = "scout_import_schedule_every_4h"
EXPECTED_CADENCE_HOURS = CHECK_SCHEDULE_CADENCE_HOURS  # kept for compatibility; no longer published as expected cadence
EXPECTED_CADENCE_BASIS = CHECK_SCHEDULE_CADENCE_BASIS

# Keys under which an outage record would carry a cadence declared by the source itself. No source declares one
# today, so these are normally absent and expected_cadence_hours is null.
SOURCE_DECLARED_CADENCE_KEYS = ("source_declared_cadence_hours", "declared_cadence_hours")
NULL_NO_SOURCE_CADENCE = "source_declared_no_cadence"
NULL_SOURCE_CADENCE_INVALID = "source_declared_cadence_invalid"


def _declared_number(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if v != v or v in (float("inf"), float("-inf")) or v <= 0:
        return None
    return v


def cadence_fields(rec: dict | None) -> dict:
    """P119: separate a cadence declared by the source from our own check schedule.

    expected_cadence_hours is the source-declared cadence, or null with a reason when the source declared none.
    Our scout-import schedule is never published as the expected cadence; it is disclosed separately as
    check_schedule_cadence_hours / check_schedule_cadence_basis."""
    rec = rec if isinstance(rec, dict) else {}
    declared, declared_key, invalid = None, None, False
    for k in SOURCE_DECLARED_CADENCE_KEYS:
        if k in rec and rec.get(k) is not None:
            n = _declared_number(rec.get(k))
            if n is None:
                invalid = True
            else:
                declared, declared_key = n, k
            break
    out = {
        "expected_cadence_hours": declared,
        "expected_cadence_basis": "source_declared" if declared is not None else None,
        "expected_cadence_declared_by_source": declared is not None,
        "expected_cadence_source_field": declared_key,
        "expected_cadence_hours_null_reason": (
            None if declared is not None else (NULL_SOURCE_CADENCE_INVALID if invalid else NULL_NO_SOURCE_CADENCE)),
        "check_schedule_cadence_hours": CHECK_SCHEDULE_CADENCE_HOURS,
        "check_schedule_cadence_basis": CHECK_SCHEDULE_CADENCE_BASIS,
    }
    return out

REASON_RECOVERED = "recovered"
REASON_EXPIRED = "expired"
REASON_STILL_FAILING = "still_failing_record_rule_no_longer_met"
REASON_NOT_PROBED = "no_longer_probed"
REASON_ROWS_ABSENT = "affected_rows_absent"
REASON_SUPERSEDED_PARTIAL = "superseded_by_partial_outage"
REASON_SUPERSEDED_FULL = "superseded_by_full_outage"
REASON_UNKNOWN = "unknown"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def store_path() -> Path:
    return _repo_root().joinpath(*STORE_REL)


def _ts(raw):
    if not isinstance(raw, str):
        return None
    t = _parse_ts(raw)
    if t is not None and t.tzinfo is None:
        from datetime import timezone
        t = t.replace(tzinfo=timezone.utc)
    return t


def _hours_between(a, b):
    ta, tb = _ts(a), _ts(b)
    if ta is None or tb is None:
        return None
    return round((tb - ta).total_seconds() / 3600.0, 2)


def empty_store() -> dict:
    return {"schema": SCHEMA, "episodes": []}


def load_store(path: Path | None = None) -> tuple[dict | None, str | None]:
    """(store, null_reason). A missing or unreadable store is None with a reason, never an empty history."""
    p = path or store_path()
    if not p.is_file():
        return None, "outage_history_store_missing"
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "outage_history_store_unreadable"
    if not isinstance(doc, dict) or not isinstance(doc.get("episodes"), list):
        return None, "outage_history_store_malformed"
    return doc, None


def active_records(feed: dict | None) -> dict[str, tuple[str, dict]]:
    """{record id: (kind, record)} for the full and partial outage records a feed publishes."""
    out: dict[str, tuple[str, dict]] = {}
    if not isinstance(feed, dict):
        return out
    for kind, key in (("full", FEED_KEY), ("partial", PARTIAL_FEED_KEY)):
        for o in feed.get(key) or []:
            if isinstance(o, dict) and isinstance(o.get("id"), str) and o["id"]:
                out[o["id"]] = (kind, o)
    return out


def _episode_id(record_id: str, n: int) -> str:
    return f"{record_id}|episode|{n}"


def _open_episode(store: dict, rid: str, kind: str, rec: dict, feed: dict) -> dict:
    n = 1 + sum(1 for e in store["episodes"] if e.get("record_id") == rid)
    since = rec.get("since") if kind == "full" else None
    first_failure = rec.get("first_failure_at")
    if since:
        detected, basis = since, "record_since"
    elif first_failure:
        detected, basis = first_failure, "record_first_failure_at"
    else:
        detected, basis = None, None
    ep = {
        "episode_id": _episode_id(rid, n),
        "record_id": rid,
        "kind": kind,
        "provider": rec.get("provider"),
        "tier": rec.get("tier"),
        "reason": rec.get("reason"),
        "status": "active",
        "detected_at": detected,
        "detected_at_basis": basis,
        "detected_at_null_reason": None if detected else "record_has_no_since_or_first_failure_at",
        "first_seen_at": feed.get("feed_updated_at"),
        "first_seen_at_null_reason": None if feed.get("feed_updated_at") else "feed_updated_at_missing",
        "last_seen_at": feed.get("feed_updated_at"),
        "last_record": copy.deepcopy(rec),
    }
    store["episodes"].append(ep)
    return ep


def _affected_rows(feed: dict, rec: dict) -> tuple[list[dict], list[dict]]:
    keys = set(rec.get("affected_keys") or [])
    rows = [r for r in (feed.get("rates") or []) if isinstance(r, dict)]
    affected = [r for r in rows if rate_key(r) in keys]
    group = [r for r in rows if (r.get("advertiser") or r.get("vendor") or "").strip() == (rec.get("provider") or "")
             and (r.get("tier") or "").strip() == (rec.get("tier") or "")]
    return affected, group


def _row_view(r: dict) -> dict:
    return {k: r.get(k) for k in ("stock_read_outcome", "stock_read_outcome_reason", "last_attempt_at",
                                  "availability_reason", "availability_reason_detail", "stock_check_outcome",
                                  "stock_check_outcome_reason")}


def classify_clear(kind: str, rec: dict, clearing_feed: dict, clearing_active: dict) -> tuple[str, bool, str]:
    """(cleared_reason, inferred, basis) from the rows of the first feed that no longer lists the record."""
    provider, tier = rec.get("provider"), rec.get("tier")
    same_group = [v for _id, v in clearing_active.items()
                  if v[1].get("provider") == provider and v[1].get("tier") == tier]
    if kind == "full" and any(k == "partial" for k, _r in same_group):
        return REASON_SUPERSEDED_PARTIAL, True, "same provider+tier publishes a partial outage record in the clearing feed"
    if kind == "partial" and any(k == "full" for k, _r in same_group):
        return REASON_SUPERSEDED_FULL, True, "same provider+tier publishes a full outage record in the clearing feed"
    affected, group = _affected_rows(clearing_feed, rec)
    if not affected:
        return REASON_ROWS_ABSENT, True, "none of the record's affected_keys is in the clearing feed"
    probed = [r for r in affected if r.get("stock_read_outcome") not in (None, "never_attempted")]
    if not probed:
        return REASON_NOT_PROBED, True, "no affected row was probed in the clearing feed"
    usable = [r for r in probed if r.get("stock_read_outcome") in ("in_stock", "out_of_stock")]
    failed = [r for r in probed if r.get("stock_read_outcome") == "attempt_failed"]
    stale = [r for r in usable if r.get("availability_reason") == "stale"
             or r.get("stock_check_outcome") == "stale"
             or r.get("stock_check_outcome_reason") == "claim_expired"]
    if usable and len(stale) == len(usable) and not failed:
        return REASON_EXPIRED, True, "affected rows fell back to last-known stock with availability_reason stale (claim expired); no new usable read"
    if usable and not failed and len(stale) < len(usable):
        prev_attempt = _ts(rec.get("last_attempt_at"))
        newer = [r for r in usable if prev_attempt is not None and _ts(r.get("last_attempt_at")) is not None
                 and _ts(r.get("last_attempt_at")) > prev_attempt]
        if newer:
            return REASON_RECOVERED, True, "affected rows read usable on a stock attempt later than the record's last_attempt_at"
        return REASON_UNKNOWN, True, "affected rows read usable but no attempt later than the record's last_attempt_at is recorded"
    if failed:
        return REASON_STILL_FAILING, True, "affected rows still read attempt_failed, but the record's grouping rule (same reason, window, minimum count) no longer holds"
    return REASON_UNKNOWN, True, "clearing feed rows do not show recovery, expiry or continued failure"


def _close_episode(ep: dict, clearing_feed: dict, clearing_active: dict) -> None:
    rec = ep.get("last_record") or {}
    kind = ep.get("kind")
    reason, inferred, basis = classify_clear(kind, rec, clearing_feed, clearing_active)
    cleared_at = clearing_feed.get("feed_updated_at")
    affected, _group = _affected_rows(clearing_feed, rec)
    ep.update({
        "status": "cleared",
        "observed_at": ep.get("last_seen_at"),  # gervais: observed_at and resolved_at are two timestamps
        "cleared_at": cleared_at,
        "cleared_at_basis": "feed_updated_at_of_first_published_feed_without_record",
        "cleared_at_null_reason": None if cleared_at else "feed_updated_at_missing",
        "resolved_at": cleared_at,
        "cleared_reason": reason,
        "cleared_reason_inferred": inferred,
        "cleared_reason_basis": basis,
        "clearing_feed_rows": [{"key": rate_key(r), **_row_view(r)} for r in affected],
    })


def _newest_seen(store: dict) -> str | None:
    best = None
    for e in store.get("episodes") or []:
        for k in ("last_seen_at", "cleared_at", "first_seen_at"):
            t = _ts(e.get(k))
            if t is not None and (best is None or t > best[0]):
                best = (t, e.get(k))
    return best[1] if best else None


def advance(store: dict, prev_feed: dict | None, new_feed: dict) -> dict:
    """Advance the store from the previously published feed to the feed being published. Returns store (mutated).

    - A rebuild of the same published state (same feed_updated_at and same active record ids as prev) changes nothing,
      except that an empty store adopts the records active in that feed (tracking starts; first_seen_at unknown).
    - A feed older than anything the store has seen is ignored (history is never rewritten backwards).
    - A record that was active in prev but is not tracked (published before tracking began) is opened with
      first_seen_at null (first_seen_before_history_tracking), never a guessed time.
    """
    store.setdefault("episodes", [])
    new_active = active_records(new_feed)
    prev_active = active_records(prev_feed) if isinstance(prev_feed, dict) else {}
    new_stamp = new_feed.get("feed_updated_at") if isinstance(new_feed, dict) else None
    prev_stamp = prev_feed.get("feed_updated_at") if isinstance(prev_feed, dict) else None
    same_state = isinstance(prev_feed, dict) and prev_stamp == new_stamp and set(prev_active) == set(new_active)
    if same_state:
        if not store["episodes"]:
            for rid, (kind, rec) in sorted(new_active.items()):
                ep = _open_episode(store, rid, kind, rec, new_feed)
                ep["first_seen_at"] = None
                ep["first_seen_at_null_reason"] = "first_seen_before_history_tracking"
        return store
    newest = _newest_seen(store)
    if newest and _ts(new_stamp) is not None and _ts(newest) is not None and _ts(new_stamp) < _ts(newest):
        return store
    open_eps = {e["record_id"]: e for e in store["episodes"] if e.get("status") == "active"}
    if isinstance(prev_feed, dict):
        for rid, (kind, rec) in sorted(prev_active.items()):
            if rid in open_eps:
                continue
            if any(e.get("record_id") == rid and e.get("status") == "cleared" and e.get("cleared_at") == prev_stamp
                   for e in store["episodes"]):
                continue  # already recorded as cleared by this same prev feed
            ep = _open_episode(store, rid, kind, rec, prev_feed)
            ep["first_seen_at"] = None
            ep["first_seen_at_null_reason"] = "first_seen_before_history_tracking"
            open_eps[rid] = ep
    for rid, ep in list(open_eps.items()):
        if rid in new_active:
            kind, rec = new_active[rid]
            if new_stamp:
                ep["last_seen_at"] = new_stamp
            ep["last_record"] = copy.deepcopy(rec)
            if not ep.get("detected_at"):
                since = rec.get("since") if kind == "full" else None
                det = since or rec.get("first_failure_at")
                if det:
                    ep["detected_at"] = det
                    ep["detected_at_basis"] = "record_since" if since else "record_first_failure_at"
                    ep["detected_at_null_reason"] = None
        else:
            _close_episode(ep, new_feed, new_active)
    for rid, (kind, rec) in sorted(new_active.items()):
        if rid not in open_eps:
            _open_episode(store, rid, kind, rec, new_feed)
    return store


def cleared_record(ep: dict) -> dict:
    rec = ep.get("last_record") or {}
    start = ep.get("detected_at") or ep.get("first_seen_at")
    start_basis = ep.get("detected_at_basis") if ep.get("detected_at") else ("first_seen_at" if ep.get("first_seen_at") else None)
    dur = _hours_between(start, ep.get("cleared_at"))
    obs_gap = _hours_between(ep.get("last_seen_at"), ep.get("cleared_at"))
    out = {
        "episode_id": ep.get("episode_id"),
        "record_id": ep.get("record_id"),
        "kind": ep.get("kind"),
        "status": "cleared",
        "provider": ep.get("provider"),
        "tier": ep.get("tier"),
        "reason": ep.get("reason"),
        "affected_keys": list(rec.get("affected_keys") or []),
        "affected_count": rec.get("affected_count"),
        "detected_at": ep.get("detected_at"),
        "detected_at_basis": ep.get("detected_at_basis"),
        "detected_at_null_reason": ep.get("detected_at_null_reason"),
        "first_seen_at": ep.get("first_seen_at"),
        "first_seen_at_null_reason": ep.get("first_seen_at_null_reason"),
        "last_seen_at": ep.get("last_seen_at"),
        "last_seen_at_null_reason": None if ep.get("last_seen_at") else "feed_updated_at_missing",
        "observed_at": ep.get("observed_at"),
        "cleared_at": ep.get("cleared_at"),
        "cleared_at_basis": ep.get("cleared_at_basis"),
        "cleared_at_null_reason": ep.get("cleared_at_null_reason"),
        "resolved_at": ep.get("resolved_at"),
        "cleared_reason": ep.get("cleared_reason"),
        "cleared_reason_inferred": ep.get("cleared_reason_inferred"),
        "cleared_reason_basis": ep.get("cleared_reason_basis"),
        "duration_hours": dur,
        "duration_basis": (f"{start_basis}_to_cleared_at" if dur is not None and start_basis else None),
        "duration_hours_null_reason": None if dur is not None else "start_or_cleared_at_unknown",
        "last_seen_to_cleared_hours": obs_gap,
        "last_failed_attempt_at": rec.get("last_failed_attempt_at") or rec.get("last_attempt_at"),
        "last_usable_read_at": rec.get("last_usable_read_at"),
        **cadence_fields(rec),  # P119
        "clearing_feed_rows": ep.get("clearing_feed_rows") or [],
    }
    return out


def history_block(store: dict | None, null_reason: str | None, feed: dict | None = None) -> dict:
    if store is None:
        return {"available": False, "null_reason": null_reason or "outage_history_store_missing",
                "cleared_count": None, "active_tracked_count": None, CLEARED_KEY: None,
                "tracking_started_at": None}
    eps = [e for e in store.get("episodes") or [] if isinstance(e, dict)]
    cleared = [cleared_record(e) for e in eps if e.get("status") == "cleared"]
    cleared.sort(key=lambda c: (c.get("cleared_at") or "", c.get("episode_id") or ""), reverse=True)
    active = [e for e in eps if e.get("status") == "active"]
    starts = [e.get("first_seen_at") for e in eps if e.get("first_seen_at")]
    block = {
        "available": True,
        "null_reason": None,
        "cleared_count": len(cleared),
        "active_tracked_count": len(active),
        "tracking_started_at": store.get("tracking_started_at") or (min(starts, key=lambda s: _ts(s) or datetime.max) if starts else None),
        "cleared_empty_reason": None if cleared else "no_outage_record_has_cleared_since_tracking_started",
        CLEARED_KEY: cleared,
        "note": ("Cleared provider-outage episodes, newest first. cleared_at is the feed_updated_at of the first "
                 "published feed that no longer lists the record, so the record stopped being published between "
                 "last_seen_at and cleared_at. cleared_reason is inferred from the clearing feed's rows unless "
                 "cleared_reason_inferred is false. detected_at is the record's since / first_failure_at when recorded. "
                 "expected_cadence_hours is a cadence declared by the source, null with expected_cadence_hours_null_reason "
                 "when the source declared none; check_schedule_cadence_hours is our own stock-check schedule, not a "
                 "source declaration."),
    }
    return block


def attach_to_feed(payload: dict, prev_feed: dict | None, store: dict | None = None, persist: bool = True) -> dict:
    """Builder hook: advance the store with prev -> payload and publish provider_outage_history on payload."""
    if not isinstance(payload, dict):
        return payload
    if store is None:
        store, why = load_store()
        if store is None:
            if why == "outage_history_store_missing":
                store = empty_store()
            else:
                payload[HISTORY_KEY] = history_block(None, why)
                return payload
    else:
        store = copy.deepcopy(store)
    advance(store, prev_feed, payload)
    if persist:
        p = store_path()
        text = json.dumps(store, indent=2, ensure_ascii=False) + "\n"
        if not p.is_file() or p.read_text(encoding="utf-8") != text:
            p.write_text(text, encoding="utf-8")
    payload[HISTORY_KEY] = history_block(store, None)
    return payload


MCP_OMITTED_KEYS = ("clearing_feed_rows",)

NOTE_P119_SENTENCE = (" expected_cadence_hours is a cadence declared by the source, null with "
                      "expected_cadence_hours_null_reason when the source declared none; check_schedule_cadence_hours "
                      "is our own stock-check schedule, not a source declaration.")


def normalize_cadence(block: dict) -> dict:
    """P119 read-side: a history block published before P119 carries our schedule (4,
    scout_import_schedule_every_4h) as expected_cadence_hours. Re-derive the cadence fields of every cleared episode
    from its stored record, so such a block never presents our schedule as a source-declared expected cadence.
    Episodes are matched to the store by episode_id; without a stored record no source declaration is assumed."""
    if not isinstance(block, dict) or not isinstance(block.get(CLEARED_KEY), list):
        return block
    note = block.get("note")
    if isinstance(note, str) and NOTE_P119_SENTENCE not in note:
        block["note"] = note + NOTE_P119_SENTENCE
    recs = {}
    store, _why = load_store()
    if isinstance(store, dict):
        for e in store.get("episodes") or []:
            if isinstance(e, dict) and e.get("episode_id"):
                recs[e["episode_id"]] = e.get("last_record")
    for c in block[CLEARED_KEY]:
        if not isinstance(c, dict):
            continue
        rec = recs.get(c.get("episode_id"))
        fields = cadence_fields(rec if isinstance(rec, dict) else None)
        # keep key order: replace the old cadence keys in place
        new = {}
        inserted = False
        for k, v in c.items():
            if k in fields or k in ("expected_cadence_hours", "expected_cadence_basis"):
                if not inserted:
                    new.update(fields)
                    inserted = True
                continue
            new[k] = v
        if not inserted:
            new.update(fields)
        c.clear()
        c.update(new)
    return block


def mcp_view(block: dict) -> dict:
    """MCP responses: same history block without the per-episode clearing_feed_rows evidence, which stays in
    data/provider_outage_history.json and api/v1/gpu-prices.json. Every other field is unchanged."""
    out = normalize_cadence(copy.deepcopy(block))
    cleared = out.get(CLEARED_KEY)
    if isinstance(cleared, list):
        for c in cleared:
            if isinstance(c, dict):
                for k in MCP_OMITTED_KEYS:
                    c.pop(k, None)
    return out


def published_history(feed: dict | None) -> dict:
    """Read-side: the history block for MCP responses, from the loaded feed, else from the repo store.
    clearing_feed_rows is omitted here (see mcp_view); the feed and store keep it."""
    if isinstance(feed, dict) and isinstance(feed.get(HISTORY_KEY), dict):
        return mcp_view(feed[HISTORY_KEY])
    store, why = load_store()
    return mcp_view(history_block(store, why))
