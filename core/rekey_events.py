"""P92 (tianxin-assistant, Brain #1726): explicit rekey events in history.json changes[].

A rekey is a row whose stable series key changed between two consecutive daily snapshots while the row itself
continued. Published history stitches some of these (read-time identity corrections in core.gpu_history) and
shows others as a `removed` point on the old series plus a first point on the new series. This module records
each one as its own event with old_key, new_key, at and reason.

Only rekeys proven from committed snapshots are emitted. Two proofs are accepted:
  * canonical_key_unchanged: the key stored in the earlier snapshot file differs from the key stored in the next
    one, but both map to the same canonical key under the committed read-time corrections (TIER_ALIASES, the
    Lambda 8x gpu_count fix, the Verda B300 VRAM fix). Each snapshot holds at most one row per canonical key.
  * same_node_id: the same vendor-native node_id is recorded on a row of the earlier snapshot and on a row of the
    next snapshot under a different key; the old key is absent from the later snapshot and the new key from the
    earlier one; and the node_id sits on exactly one row on each side.
A 1:1 family pairing (same provider/GPU/tier/VRAM, one key leaving and one entering) without one of these proofs
is NOT a rekey here: it is never guessed into a pair. Price and count are never used as proof.

Rekey events carry seq = null so the T38 seq of every existing price-move event (and saved cursors and watch
baselines keyed on it) is unchanged.
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict

from .ids import event_id, rate_id
from .node_identity import departed_node_fields, node_change_fields, normalize_node_id
from .offer_identity import offer_change_fields

EVENT_TYPE = "rekey"
PROOF_CANONICAL = "canonical_key_unchanged"
PROOF_NODE = "same_node_id"

REASON_TIER = "tier_label_renamed"
REASON_GPU_COUNT = "gpu_count_corrected"
REASON_VRAM = "vram_corrected"
REASON_SAME_NODE = "same_node_id"

REKEY_KEYS = ("event_type", "old_key", "new_key", "at", "reason", "proof", "old_rate_id", "seq_null_reason")
SEQ_NULL_REASON = "rekey_events_unsequenced"


def _canonical(row: dict) -> tuple[str, list[str]]:
    """Canonical series key of a stored snapshot row plus which committed read-time corrections apply.
    Mirrors core.gpu_history.load_snapshots (snapshot files are never rewritten)."""
    from . import gpu_history as h
    vendor, gpu, tier = row.get("vendor"), row.get("gpu"), row.get("tier")
    vram, count = row.get("vram_gb"), row.get("gpu_count", 1)
    reasons = []
    m = re.search(r"\((\d+)x GPU\)", tier or "")
    if m and int(m.group(1)) > 1 and (count or 1) == 1:  # Lambda 8x rows got gpu_count 8 on 2026-10-29
        count = int(m.group(1))
        reasons.append(REASON_GPU_COUNT)
    if (vendor or "").startswith("Verda") and gpu == "B300" and vram == 288:
        vram = 268
        reasons.append(REASON_VRAM)
    if tier in h.TIER_ALIASES:
        tier = h.TIER_ALIASES[tier]
        reasons.append(REASON_TIER)
    return h.series_key(vendor, gpu, tier, vram, count), reasons


def _stored_key(row: dict) -> str:
    return row.get("stored_key") or row["key"]


def _by_canonical(snap: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in snap.get("rows") or []:
        out[_canonical(r)[0]].append(r)
    return out


def _by_node(snap: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in snap.get("rows") or []:
        nid = normalize_node_id(r.get("node_id"))
        if nid:
            out[nid].append(r)
    return out


def _reason_for_canonical(old: dict, new: dict) -> str:
    """Which key component(s) changed between the stored old key and the stored new key. The committed read-time
    corrections name the tier, gpu_count and VRAM cases; any other component difference is named plainly."""
    o, n = _stored_key(old).split("|"), _stored_key(new).split("|")
    names = ("provider_label_changed", "gpu_label_changed", REASON_TIER, REASON_VRAM, REASON_GPU_COUNT)
    diff = [names[i] for i in range(min(5, len(o), len(n))) if o[i] != n[i]]
    return "+".join(diff) if diff else "key_changed"


def find_rekeys(snapshots: list[dict]) -> list[tuple[str, dict, dict, str, str, dict]]:
    """[(later_day, old_row, new_row, old_key, new_key, proof_fields)] for consecutive snapshots."""
    snaps = sorted(snapshots, key=lambda s: s["date"])
    found = []
    for prev, cur in zip(snaps, snaps[1:]):
        day = cur["date"]
        pairs: dict[tuple[str, str], tuple] = {}
        pc, cc = _by_canonical(prev), _by_canonical(cur)
        for c in set(pc) & set(cc):
            if len(pc[c]) != 1 or len(cc[c]) != 1:
                continue  # ambiguous: more than one stored row maps to this canonical key
            o, n = pc[c][0], cc[c][0]
            ok, nk = _stored_key(o), _stored_key(n)
            if ok != nk:
                pairs[(ok, nk)] = (o, n, ok, nk, {"proof": PROOF_CANONICAL, "reason": _reason_for_canonical(o, n)})
        pn, cn = _by_node(prev), _by_node(cur)
        prev_keys = {_stored_key(r) for r in prev.get("rows") or []} | {r["key"] for r in prev.get("rows") or []}
        cur_keys = {_stored_key(r) for r in cur.get("rows") or []} | {r["key"] for r in cur.get("rows") or []}
        for nid in set(pn) & set(cn):
            if len(pn[nid]) != 1 or len(cn[nid]) != 1:
                continue
            o, n = pn[nid][0], cn[nid][0]
            ok, nk = _stored_key(o), _stored_key(n)
            if ok == nk or ok in cur_keys or nk in prev_keys:
                continue
            if (ok, nk) in pairs:
                pairs[(ok, nk)][4]["proof"] = PROOF_CANONICAL + "+" + PROOF_NODE
                continue
            pairs[(ok, nk)] = (o, n, ok, nk, {"proof": PROOF_NODE, "reason": REASON_SAME_NODE, "node_id": nid})
        for k in sorted(pairs):
            o, n, ok, nk, pf = pairs[k]
            found.append((day, o, n, ok, nk, pf))
    return found


def _identity_row(row: dict, key: str) -> dict:
    """Row fields for rate_id, using the stored key's components (the key as committed in the snapshot file)."""
    parts = key.split("|")
    out = dict(row)
    if len(parts) >= 5:
        out["vendor"], out["gpu"], out["tier"] = parts[0], parts[1], parts[2]
        out["vram_gb"] = None if parts[3] in ("", "None") else (int(parts[3]) if parts[3].isdigit() else parts[3])
        out["gpu_count"] = int(parts[4]) if parts[4].isdigit() else parts[4]
    return out


def build_rekey_events(snapshots: list[dict], snap_ids: dict[str, str], profiles: dict | None = None) -> list[dict]:
    from . import gpu_history as h
    from . import node_series  # P94: cause of a missing old-side node id, on the rekey row too
    profiles = profiles if profiles is not None else node_series.provider_profiles(snapshots)
    days = sorted(s["date"] for s in snapshots)
    prev_of = dict(zip(days[1:], days))
    from .source_urls import split_source
    out = []
    for day, o, n, ok, nk, pf in find_rekeys(snapshots):
        new_rid = rate_id(_identity_row(n, nk))
        old_rid = rate_id(_identity_row(o, ok))
        old_p = o.get("hourly_usd")
        new_p = n.get("hourly_usd")
        source, request = split_source(n["source_url"]) if n.get("source_url") else (n.get("source_url"), {})
        ev = {
            "date": day,
            "key": nk,
            "rate_id": new_rid,
            "event_id": event_id(day, new_rid, EVENT_TYPE),
            "snapshot_id": snap_ids.get(day),
            "vendor": n.get("vendor"), "gpu": n.get("gpu"), "tier": n.get("tier"), "vram_gb": n.get("vram_gb"),
            "from_hourly_usd": old_p, "to_hourly_usd": new_p,
            "change_pct": round((new_p - old_p) / old_p * 100, 1)
            if isinstance(old_p, (int, float)) and isinstance(new_p, (int, float)) and old_p else None,
            **h.delta_fields(o, n),
            **h.aggregate_change_fields(o, n),
            **node_change_fields(o, n),
            **departed_node_fields(o, n),  # P98
            **node_series.old_side_cause_fields(o, prev_of.get(day), profiles, n, day),  # P94, P102
            **offer_change_fields(o, n),
            "status": n.get("status"), "source_url": source,
            **({"evidence": request} if request else {}),
            **h.change_gap(o.get("verified_at"), n.get("verified_at")),
            "composition_flag": None,
            # P92 (additive): the rekey itself
            "event_type": EVENT_TYPE,
            "old_key": ok,
            "new_key": nk,
            "at": day,
            "reason": pf["reason"],
            "proof": pf["proof"],
            "old_rate_id": old_rid,
            "seq": None,
            "seq_null_reason": SEQ_NULL_REASON,
        }
        out.append(ev)
    # Deterministic disambiguation if two rekeys share an event_id on one day.
    by_eid: dict[str, list[dict]] = defaultdict(list)
    for e in out:
        by_eid[e["event_id"]].append(e)
    for dup in (v for v in by_eid.values() if len(v) > 1):
        for e in dup:
            e["event_id"] += "~" + hashlib.sha1((e["old_key"] + ">" + e["new_key"]).encode("utf-8")).hexdigest()[:6]
    return out


def is_rekey(c: dict) -> bool:
    return isinstance(c, dict) and c.get("event_type") == EVENT_TYPE
