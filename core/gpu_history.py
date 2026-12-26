"""GPU price history: dated snapshots (data/gpu_pricing/snapshots/YYYY-MM-DD.json) and the per-series history
published at /api/v1/gpu-prices/history.json.

A snapshot holds one row per pricing record (vendor, GPU, tier, VRAM, GPU count) with the price as published that
day, its status (ranked or held, never both) and the evidence date. History points are change points: a new
point is added only when the price or status differs from the previous snapshot. "Cheapest" and every change
are among tracked providers only, not the whole market.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .ids import event_id, rate_id, snapshot_id
from .data_license import DATA_LICENSE
from .node_identity import departed_node_fields, node_change_fields, normalize_node_id
from .offer_identity import offer_change_fields

SNAPSHOT_SCHEMA = "lantern-works-gpu-snapshot/1"
HISTORY_SCHEMA = "lantern-works-gpu-price-history/2"  # /2 adds rate_id, event_id, seq, snapshot_id (T38)
SNAPSHOT_DIR = Path(__file__).resolve().parents[1] / "data" / "gpu_pricing" / "snapshots"


# Tier labels renamed on 2026-10-29 (audit): old snapshots map onto the new label so price series continue.
TIER_ALIASES = {"Secure Cloud": "On-demand (Secure Cloud)", "Community Cloud": "On-demand (Community Cloud)",
                "on-demand": "On-demand", "On-Demand": "On-demand",
                "Serverless (per second)": "Serverless, preemptible (per second)",
                "dedicated server": "Dedicated server (monthly)",
                "Lowest (Batch) priority": "Lowest (Batch) priority, interruptible"}


def change_gap(before: str | None, after: str | None) -> dict:
    """P46 (fieldnotes_ai, additive): bound when a price change happened. last_verified_before = verified_at of the last
    observation at the previous price; gap_days = days from that to the observation showing the new price (2 dp). The
    change happened inside that window. Both null when a timestamp is missing or unparseable (gap_days also when it would
    be negative). Never guessed."""
    from datetime import datetime, timezone

    def ts(x):
        try:
            d = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    b, a = ts(before) if before else None, ts(after) if after else None
    gap = round((a - b).total_seconds() / 86400, 2) if a and b and a >= b else None
    return {"last_verified_before": before if b else None, "gap_days": gap}


def min_gpu_count(row: dict | None) -> int | None:
    """Minimum GPUs billed for this row (P83): recorded min_gpus, else recorded min_rentable_gpu_count, else 1 for a
    single-GPU row (a 1x row cannot bill fewer than one GPU). A multi-GPU row with no recorded minimum is None, never
    guessed (older snapshot files predate min_gpus)."""
    if not row:
        return None
    for k in ("min_gpus", "min_rentable_gpu_count"):
        v = row.get(k)
        if isinstance(v, int) and not isinstance(v, bool) and v >= 1:
            return v
    return 1 if (row.get("gpu_count") or 1) == 1 else None


def min_bill(row: dict | None) -> float | None:
    """Minimum bill per hour, USD (P83) = min_gpu_count x per-GPU hourly_usd, rounded to 4 dp.
    Same idea as gpu-prices.json min_bill_usd_per_hour (core.rate_dates.min_bill), but not identical:
    the feed uses only a recorded min_gpus and rounds to 6 dp; this uses min_gpu_count (recorded
    min_gpus, else min_rentable_gpu_count, else 1 on a 1-GPU row) and 4 dp. None when either input is unknown."""
    n, p = min_gpu_count(row), (row or {}).get("hourly_usd")
    if n is None or not isinstance(p, (int, float)) or isinstance(p, bool):
        return None
    return round(n * p, 4)


def aggregate_change_fields(old: dict | None, new: dict | None) -> dict:
    from .marketplace import aggregate_change_fields as _f
    return _f(old, new)


def delta_fields(old: dict | None, new: dict | None) -> dict:
    """P83 (additive): both deltas on one event. Always present, null when a side is missing or unknown.
    per_gpu_delta_usd = new - old per-GPU hourly_usd; min_bill_delta_usd = new - old minimum bill (min_gpu_count x per-GPU price)."""
    def _p(r):
        v = (r or {}).get("hourly_usd")
        return round(v, 4) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    op, np_ = _p(old), _p(new)
    ob, nb = min_bill(old), min_bill(new)
    return {"per_gpu_delta_usd": round(np_ - op, 4) if op is not None and np_ is not None else None,
            "old_min_gpu_count": min_gpu_count(old), "new_min_gpu_count": min_gpu_count(new),
            "old_min_bill_usd_per_hour": ob, "new_min_bill_usd_per_hour": nb,
            "min_bill_delta_usd": round(nb - ob, 4) if ob is not None and nb is not None else None,
            "min_bill_delta_pct": round((nb - ob) / ob * 100, 1) if ob and nb is not None else None}


def series_key(vendor: str, gpu: str, tier: str, vram_gb, gpu_count=1) -> str:
    tier = TIER_ALIASES.get(tier, tier)
    return f"{vendor}|{gpu}|{tier}|{vram_gb}|{gpu_count or 1}"


def _map_vendor_vram(row: dict) -> bool:
    """Map a mis-labelled VRAM figure on read. Snapshot files are never rewritten.

    Verda B300 was stored as NVIDIA's official 288 GB; the vendor's own allocation is 268 GB
    (confirmed 2026-11-10 against the public GET https://api.datacrunch.io/v1/instance-types,
    1B300.30V gpu_memory.size_in_gigabytes = 268). Do not map RunPod/Lium B300 or Verda GB300.
    """
    vendor = row.get("vendor") or ""
    if vendor.startswith("Verda") and row.get("gpu") == "B300" and row.get("vram_gb") == 288:
        row["vram_gb"] = 268
        return True
    return False


def snapshot_rows(docs: list[dict]) -> list[dict]:
    """One row per record, from the per-vendor files (before ranking). Tier typography is canonical (Audit E6 aliases)."""
    rows = []
    for doc in docs:
        for r in doc.get("records") or []:
            if r.get("price_usd") is None:
                continue  # a held row that withholds its price (thin Clore group) has no price to record
            held = doc.get("stale") or r.get("stale") or r.get("no_capacity")  # no-capacity rows are listed, never ranked
            from .gpu import normalize_tier
            from .marketplace import snapshot_extras
            from .offer_identity import snapshot_offer_fields
            tier = normalize_tier(r["tier"]) or r["tier"]
            tier = TIER_ALIASES.get(tier, tier)
            rows.append({
                "key": series_key(r["vendor"], r["gpu"], r["tier"], r.get("vram_gb"), r.get("gpu_count", 1)),
                "vendor": r["vendor"], "gpu": r["gpu"], "tier": tier, "vram_gb": r.get("vram_gb"),
                "gpu_count": r.get("gpu_count", 1), "billing_unit": r["billing_unit"],
                "price_usd": r["price_usd"], "hourly_usd": r["hourly_usd"],
                "status": "held" if held else "ranked",
                "verified_at": r.get("verified_at") or (r.get("evidence") or {}).get("checked_at") or r["checked_at"],
                "source_url": r["source_url"],
                **snapshot_extras(r),  # P45: keep min and n on marketplace median rows when already known
                **{k: r[k] for k in ("min_gpus", "min_rentable_gpu_count", "min_bill_usd_per_hour")
                   if r.get(k) is not None},
                **snapshot_offer_fields(r),  # P89: vendor offer/node/listing id and checked_at, only when present
            })
    return sorted(rows, key=lambda x: x["key"])


def snapshot_doc(docs: list[dict], day: str) -> dict:
    return {"schema": SNAPSHOT_SCHEMA, "date": day,
            "note": "Daily snapshot of tracked GPU rental prices (per GPU). status 'held' rows are never ranked.",
            "rows": snapshot_rows(docs)}


def write_snapshot(docs: list[dict], day: str, directory: Path | None = None) -> Path:
    d = Path(directory or SNAPSHOT_DIR)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{day}.json"
    p.write_text(json.dumps(snapshot_doc(docs, day), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def load_snapshots(directory: Path | None = None) -> list[dict]:
    d = Path(directory or SNAPSHOT_DIR)
    snaps = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(d.glob("????-??-??.json"))]
    for snap in snaps:  # snapshot files are never rewritten; identity corrections (tier, gpu_count, Verda B300 VRAM) are mapped on read
        for row in snap.get("rows", []):
            row["stored_key"] = row.get("key")  # P92: the key as committed, to prove read-time rekeys
            m = re.search(r"\((\d+)x GPU\)", row.get("tier") or "")
            fix_n = m and int(m.group(1)) > 1 and (row.get("gpu_count") or 1) == 1  # Lambda 8x rows got gpu_count 8 on 2026-10-29
            if fix_n:
                row["gpu_count"] = int(m.group(1))
            vram_fix = _map_vendor_vram(row)
            if row.get("tier") in TIER_ALIASES or fix_n or vram_fix:
                row["tier"] = TIER_ALIASES.get(row["tier"], row["tier"])
                row["key"] = series_key(row["vendor"], row["gpu"], row["tier"], row.get("vram_gb"), row.get("gpu_count", 1))
    return snaps


def _verified_z(raw) -> str | None:
    """A real verification stamp as UTC 'Z', or None. Never invents one."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        ts = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _span_observe(s: dict, row: dict, day: str, new_point: bool) -> None:
    """P88: fold one snapshot row into the span of the series' current point (same price/status until the next
    point). Only the row's own verified_at is used; a snapshot day is never counted as a read."""
    pts = s["points"]
    if not pts or pts[-1].get("status") == "removed":
        return
    if new_point:
        _span_close(s)
        s["_span"] = {"point": pts[-1], "end": day, "verified": set()}
    span = s["_span"]
    span["end"] = day
    v = _verified_z(row.get("verified_at"))
    if v:
        span["verified"].add(v)


def _span_close(s: dict) -> None:
    span = s.pop("_span", None)
    if not span:
        return
    pt, stamps = span["point"], span["verified"]
    if stamps:
        last = max(stamps)
        pt["last_verified_at"] = last
        pt["verified_reads_in_span"] = len(stamps)
        pt["last_verified_lag_days"] = (date.fromisoformat(span["end"]) - date.fromisoformat(last[:10])).days
        pt["last_verified_null_reason"] = None
    else:
        pt["last_verified_at"] = None
        pt["verified_reads_in_span"] = 0
        pt["last_verified_lag_days"] = None
        pt["last_verified_null_reason"] = "no_verified_at_in_snapshot_rows"
    pt["span_end"] = span["end"]


def _span_finish(s: dict) -> None:
    _span_close(s)
    for pt in s["points"]:
        if pt.get("status") == "removed":
            pt["last_verified_at"] = None
            pt["verified_reads_in_span"] = 0
            pt["last_verified_lag_days"] = None
            pt["last_verified_null_reason"] = "removed_not_read"
            pt["span_end"] = pt["date"]


def build_history(snapshots: list[dict]) -> dict:
    """Series with change points + a flat, newest-first list of price changes between consecutive snapshots.

    Every change carries rate_id (core.ids), event_id = '<date>:<rate_id>:<up|down>', the snapshot_id it came from,
    and seq: a 1-based position in (date, event_id) order, oldest first. Snapshots are append-only, so re-running on
    the same snapshots gives identical ids and seqs, and a new day only appends higher seqs (cursor-safe)."""
    series: dict[str, dict] = {}
    changes: list[dict] = []
    snap_ids: dict[str, str] = {}
    prev_row: dict[str, dict] = {}  # P46: the last snapshot row seen per series (last observation at its price)
    prev_day: dict[str, str] = {}  # P94: the snapshot date of prev_row[k], to class a missing old-side node id
    from . import node_series  # P94
    profiles = node_series.provider_profiles(snapshots)
    observed: dict[str, dict[str, str | None]] = {}  # P94: series key -> day -> node_id the row recorded (or None)
    for snap in sorted(snapshots, key=lambda s: s["date"]):
        day = snap["date"]
        snap_ids[day] = sid = snapshot_id(snap)
        seen = set()
        for row in snap["rows"]:
            k = row["key"]
            seen.add(k)
            s = series.get(k)
            if s is None:
                s = series[k] = {"key": k, "rate_id": rate_id(row),
                                 **{f: row[f] for f in ("vendor", "gpu", "tier", "vram_gb", "gpu_count", "billing_unit")},
                                 "first_seen": day, "points": []}
            last = s["points"][-1] if s["points"] else None
            if last and last.get("status") != "removed" and last["hourly_usd"] != row["hourly_usd"]:
                old, new = last["hourly_usd"], row["hourly_usd"]
                kind = "down" if new < old else "up"
                # Historical snapshots remain immutable; exported citations use canonical URLs.
                from .source_urls import split_source
                source, request = split_source(row["source_url"])
                from .marketplace import composition_fields, is_marketplace_median, stats_from
                prev_s, cur_s = stats_from(prev_row.get(k)), stats_from(row)
                comp = (composition_fields(prev_s or None, cur_s or None)
                        if is_marketplace_median(row) or is_marketplace_median(prev_row.get(k) or {})
                        else {"composition_flag": None})
                changes.append({"date": day, "key": k, "rate_id": s["rate_id"],
                                "event_id": event_id(day, s["rate_id"], kind), "snapshot_id": sid,
                                "vendor": row["vendor"], "gpu": row["gpu"], "tier": row["tier"],
                                "vram_gb": row["vram_gb"], "from_hourly_usd": old, "to_hourly_usd": new,
                                "change_pct": round((new - old) / old * 100, 1) if old else None,
                                **delta_fields(prev_row.get(k), row),  # P83 (additive): per-GPU and minimum-bill deltas
                                **aggregate_change_fields(prev_row.get(k), row),  # P83 (additive): aggregate composition_changed
                                **node_change_fields(prev_row.get(k), row),  # P81: old_node_id / new_node_id / same_node
                                **departed_node_fields(prev_row.get(k), row),  # P98
                                **node_series.old_side_cause_fields(prev_row.get(k), prev_day.get(k), profiles, row, day),  # P94, P102
                                **offer_change_fields(prev_row.get(k), row),  # P89: old_/new_ offer id + checked_at
                                "status": row["status"], "source_url": source,
                                **({"evidence": request} if request else {}),
                                **change_gap((prev_row.get(k) or {}).get("verified_at"), row.get("verified_at")),
                                # P45 (additive): composition vs price, from successive med/min/n only
                                "composition_flag": comp["composition_flag"],
                                **({"lowest_offer_usd": cur_s["lowest_offer_usd"]} if "lowest_offer_usd" in cur_s else {}),
                                **({"offer_count": cur_s["offer_count"]} if "offer_count" in cur_s else {}),
                                **({"previous_lowest_offer_usd": prev_s["lowest_offer_usd"]} if "lowest_offer_usd" in prev_s else {}),
                                **({"previous_offer_count": prev_s["offer_count"]} if "offer_count" in prev_s else {})})
            def _point(r):
                pt = {"date": day, "price_usd": r["price_usd"], "hourly_usd": r["hourly_usd"],
                      "status": r["status"], "verified_at": r["verified_at"]}
                if r.get("lowest_offer_usd") is not None:
                    pt["lowest_offer_usd"] = r["lowest_offer_usd"]
                if r.get("offer_count") is not None:
                    pt["offer_count"] = r["offer_count"]
                return pt
            if (not last or last["hourly_usd"] != row["hourly_usd"] or last["price_usd"] != row["price_usd"]
                    or last["status"] != row["status"]
                    or last.get("lowest_offer_usd") != row.get("lowest_offer_usd")
                    or last.get("offer_count") != row.get("offer_count")):
                s["points"].append(_point(row))
            _span_observe(s, row, day, new_point=bool(s["points"]) and s["points"][-1]["date"] == day
                          and s["points"][-1].get("status") != "removed")
            s["last_seen"] = day
            prev_row[k] = row
            prev_day[k] = day
            observed.setdefault(k, {})[day] = normalize_node_id(row.get("node_id"))
        for k, s in series.items():
            if k not in seen and s["points"] and s["points"][-1]["status"] != "removed":
                _span_close(s)
                p = s["points"][-1]
                s["points"].append({"date": day, "price_usd": p["price_usd"], "hourly_usd": p["hourly_usd"],
                                    "status": "removed", "verified_at": p["verified_at"]})
    for s in series.values():
        _span_finish(s)
    node_series.apply_series_labels(series, observed, snap_ids)  # P94: explicit node-id series start; earlier history unlabeled
    # P92: proven rekeys (stored key changed under an unchanged canonical key, or the same recorded node_id under a
    # new key) become explicit change rows with seq null; price-move seqs below are computed without them.
    from .rekey_events import build_rekey_events
    rekeys = build_rekey_events(snapshots, snap_ids, profiles)
    # Two series with one rate_id on the same day would collide; disambiguate deterministically by key.
    by_eid: dict[str, list[dict]] = {}
    for c in changes:
        by_eid.setdefault(c["event_id"], []).append(c)
    for dup in (v for v in by_eid.values() if len(v) > 1):
        for c in dup:
            c["event_id"] += "~" + hashlib.sha1(c["key"].encode("utf-8")).hexdigest()[:6]
    changes.sort(key=lambda c: (c["date"], c["event_id"]))
    for i, c in enumerate(changes, 1):
        c["seq"] = i
    changes.reverse()  # newest first, as before
    price_move_count = len(changes)
    if rekeys:
        changes = _merge_rekeys(changes, rekeys)
    dates = sorted(s["date"] for s in snapshots)
    # P101: stamp from the previously published file; apply_build_stamp also adds the top-level source provenance
    from .history_build import PUBLISHED_HISTORY, apply_build_stamp  # P101: stamp from the previously published file
    return apply_build_stamp({"schema": HISTORY_SCHEMA,
            "license": DATA_LICENSE,
            "scope": "tracked providers only (not the whole market); prices per GPU",
            "first_snapshot": dates[0] if dates else None, "last_snapshot": dates[-1] if dates else None,
            "snapshot_count": len(dates),
            "snapshot_ids": [snap_ids[d] for d in dates],
            "last_seq": price_move_count,  # P92: highest seq; rekey events (seq null) are not counted
            "note": ("points are change points: each point is the first snapshot date at that price/status; "
                     "status 'held' = published but not ranked (stale or too thin a marketplace); 'removed' = no longer tracked. "
                     "each point's span runs from its date to span_end (the last snapshot at that price/status): "
                     "last_verified_at is the newest verified_at seen on that series' snapshot rows in the span, "
                     "verified_reads_in_span the number of distinct such stamps (daily snapshots, so intra-day re-reads "
                     "count once), last_verified_lag_days span_end minus last_verified_at (UTC dates); null with "
                     "last_verified_null_reason when no real stamp exists (removed_not_read or no_verified_at_in_snapshot_rows). "
                     "changes: event_id = '<date>:<rate_id>:<up|down>', seq increases oldest -> newest (use get_price_changes cursors). "
                     "P92: changes[] also carries proven rekey events (event_type 'rekey': old_key, new_key, at, reason, proof); "
                     "they have seq null (seq_null_reason 'rekey_events_unsequenced') and are not counted in last_seq."),
            "series": sorted(series.values(), key=lambda s: s["key"]), "changes": changes},
                     PUBLISHED_HISTORY)


def _merge_rekeys(changes: list[dict], rekeys: list[dict]) -> list[dict]:
    """P92: place rekey events (seq null) into the newest-first changes list. A rekey goes after every row of its own
    date and before the first row of an older date. Existing rows keep their relative order and seq."""
    out = list(changes)
    for rk in sorted(rekeys, key=lambda e: (e["date"], e["event_id"])):  # oldest first: later inserts land after
        idx = len(out)
        for i, c in enumerate(out):
            if (c.get("date") or "") < rk["date"]:
                idx = i
                break
        out.insert(idx, rk)
    return out


def recent_changes(history: dict, days: int = 30, today: str | None = None, gpu: str | None = None) -> list[dict]:
    end = date.fromisoformat(today or history.get("last_snapshot") or date.today().isoformat())
    start = (end - timedelta(days=days)).isoformat()
    out = [c for c in history.get("changes") or [] if c["date"] > start]
    if gpu:
        q = gpu.lower()
        out = [c for c in out if q in c["gpu"].lower()]
    return out


_PRICE_RE = re.compile(r"\$\s?([\d,]*\.?\d+)")


def _key_of(r: dict) -> str:
    return series_key(r["vendor"], r["gpu"], r["tier"], r.get("vram_gb"), r.get("gpu_count", 1))


def change_problems(base: dict[str, dict], docs: list[dict], label: str) -> list[str]:
    """Every rate whose price differs from `base` (key -> {price_usd, evidence_checked_at}) must carry fresh evidence:
    https source_url, an evidence quote containing the new price, and evidence.checked_at newer than the base's."""
    from datetime import datetime
    out = []
    for doc in docs:
        for r in doc.get("records") or []:
            b = base.get(_key_of(r))
            if not b or r.get("price_usd") is None or b.get("price_usd") is None or abs(float(b["price_usd"]) - float(r["price_usd"])) < 1e-9:
                continue
            tag = f"{r['vendor']} {r['gpu']} ({r['tier']}): {b['price_usd']} -> {r['price_usd']} vs {label}"
            ev = r.get("evidence") or {}
            if not str(r.get("source_url", "")).startswith("https://") or ev.get("source_url") != r.get("source_url"):
                out.append(f"{tag}: needs https source_url matching evidence.source_url")
            nums = [float(m.group(1).replace(",", "")) for m in _PRICE_RE.finditer(ev.get("quote") or "")
                    if m.group(1).replace(",", "").replace(".", "").isdigit()]
            if not any(abs(n - float(r["price_usd"])) < 1e-9 for n in nums):
                out.append(f"{tag}: evidence.quote does not contain the new price")
            try:
                fresh = datetime.fromisoformat(ev["checked_at"]) > datetime.fromisoformat(b["checked_at"])
            except (KeyError, TypeError, ValueError):
                fresh = False
            if not fresh:
                out.append(f"{tag}: evidence.checked_at must be newer than {b.get('checked_at')}")
    return out


def base_from_docs(docs: list[dict]) -> dict[str, dict]:
    return {_key_of(r): {"price_usd": r["price_usd"], "checked_at": (r.get("evidence") or {}).get("checked_at") or r["checked_at"]}
            for d in docs for r in d.get("records") or []}


def base_from_snapshot(snap: dict) -> dict[str, dict]:
    return {row["key"]: {"price_usd": row["price_usd"], "checked_at": row["verified_at"]} for row in snap.get("rows") or []}


# F2 (Brain #1029): trend signal from existing history. No new collection, no invented days or prices.
FLAT_BAND = 2.0  # |pct| < 2 is flat; pct >= 2 is up; pct <= -2 is down
DEFAULT_WINDOWS = (7, 30)
MIN_RANKED_DAYS = {7: 4, 30: 10}


def snapshot_dates(history: dict | None) -> list[str]:
    """Existing snapshot days, from history snapshot_ids (`YYYY-MM-DD.<hash>`). Missing days are not invented."""
    out = []
    for sid in (history or {}).get("snapshot_ids") or []:
        if isinstance(sid, str) and len(sid) >= 10 and sid[4] == "-" and sid[7] == "-":
            out.append(sid[:10])
    return out


def min_ranked_days(window: int) -> int:
    return MIN_RANKED_DAYS.get(window, max(2, round(window * 4 / 7)))


def _z(ts) -> str | None:
    """UTC Z timestamp. Date-only values become midnight UTC. Unparseable values are returned unchanged if strings."""
    if ts is None or ts == "":
        return None
    if isinstance(ts, datetime):
        dt = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    s = str(ts)
    if "T" not in s and len(s) >= 10 and s[4] == "-":
        return s[:10] + "T00:00:00Z"
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return s
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def live_trend_block(row: dict | None, *, held: bool = False, now: datetime | None = None) -> str | None:
    """Reason the live feed row cannot support a trend, or None if it can."""
    if held:
        return "held_stale"
    if not isinstance(row, dict):
        return None
    av = row.get("availability") if isinstance(row.get("availability"), dict) else {}
    reason = row.get("availability_reason") or av.get("availability_reason")
    if reason == "no_source":
        return "no_source"
    # Current sold_out / in_stock false does not blank trend windows. Windows are
    # computed from verified (ranked) snapshot days regardless of live stock;
    # held/stale days stay out of the math via _point_on.
    from . import data_age
    age = data_age.age_fields(row, now)
    if age["data_age_hours"] is None:
        return "undated"
    if age["degraded"]:
        return "stale"
    return None


def _as_of_stamp(pt: dict | None):
    """Newest real verification of the ranked change point in force on the last snapshot day.

    Points are change points: `verified_at` is the first read at that price/status, while `last_verified_at` is the
    newest verified_at seen on the series' snapshot rows in the point's span (up to span_end). Using `verified_at`
    alone dated `as_of` to the day the price last changed, even when later ranked reads exist. Falls back to
    `verified_at` when the span has no newer stamp (older history files, synthetic points)."""
    if not pt:
        return None
    first = pt.get("verified_at")
    latest = pt.get("last_verified_at")
    if not isinstance(latest, str) or not latest:
        return first
    a, b = _z(first), _z(latest)
    if isinstance(a, str) and isinstance(b, str) and len(a) == 20 and len(b) == 20 and b < a:
        return first  # never move as_of earlier than the point's own stamp
    return latest


def _point_on(points: list, day: str) -> dict | None:
    """The ranked change point in force on snapshot day `day`, or None if held, removed, or absent."""
    last = None
    for p in points:
        if (p.get("date") or "") <= day:
            last = p
        else:
            break
    if not last or last.get("status") != "ranked":
        return None
    h = last.get("hourly_usd")
    if isinstance(h, bool) or not isinstance(h, (int, float)):
        return None
    return last


def _one_window(points: list, dates: list[str], first: str, last: str, days: int) -> dict:
    last_d, first_d = date.fromisoformat(last), date.fromisoformat(first)
    start_d = last_d - timedelta(days=days - 1)  # inclusive window of `days` calendar days
    if start_d < first_d:
        return {"days": days, "reason": "window_exceeds_history"}
    start, end = start_d.isoformat(), last
    in_win = [d for d in dates if start <= d <= end]
    ranked = [(d, pt) for d in in_win if (pt := _point_on(points, d))]
    need = min_ranked_days(days)
    if len(ranked) < need:
        return {"days": days, "reason": "insufficient_points", "ranked_days": len(ranked)}
    first_in = next((d for d in dates if d >= start), None)
    start_pt = _point_on(points, first_in) if first_in else None
    end_pt = _point_on(points, end)
    if not start_pt or not end_pt or not start_pt["hourly_usd"]:
        return {"days": days, "reason": "insufficient_points", "ranked_days": len(ranked)}
    start_usd, end_usd = start_pt["hourly_usd"], end_pt["hourly_usd"]
    pct = round((end_usd - start_usd) / start_usd * 100, 1)
    direction = "up" if pct >= FLAT_BAND else "down" if pct <= -FLAT_BAND else "flat"
    return {"days": days, "start_at": _z(start_pt.get("verified_at") or start_pt.get("date")),
            "end_at": _z(end_pt.get("verified_at") or end_pt.get("date")),
            "start_usd": start_usd, "end_usd": end_usd, "pct": pct, "direction": direction,
            "ranked_days": len(ranked)}


def price_trend(series: dict | None, *, history: dict | None = None, live: dict | None = None,
                held: bool = False, windows=None, now: datetime | None = None) -> dict:
    """% change, direction and ranked-day count over 7d/30d (or `windows`) from existing change points.

    Never uses held/removed points, never invents missing snapshot days, and never computes a trend from a
    live row that is held_stale, no_source, older than 48 h, or undated. Current sold_out does not blank
    windows: held/stale days stay out of the math; windows are not gated on live stock. All timestamps are UTC Z.
    """
    first = (history or {}).get("first_snapshot")
    last = (history or {}).get("last_snapshot")
    dates = snapshot_dates(history)
    as_of = None
    if last:
        pts = (series or {}).get("points") or []
        end_pt = _point_on(sorted(pts, key=lambda p: p.get("date") or ""), last)
        as_of = _z(_as_of_stamp(end_pt) or last)
    from .node_series import series_node_block
    base = {"windows": [], "as_of": as_of, "first_snapshot": first, "last_snapshot": last,
            "trend": None, "trend_reason": None,
            "node_id_series": series_node_block(series)}  # P94 (additive): explicit node-id start; earlier history unlabeled
    reason = live_trend_block(live, held=held, now=now)
    if reason:
        return {**base, "trend_reason": reason}
    if (history or {}).get("error"):
        return {**base, "trend_reason": "history_unavailable"}
    if not series or not first or not last or not dates:
        return {**base, "trend_reason": "insufficient_points"}
    wins = list(windows) if windows is not None else list(DEFAULT_WINDOWS)
    points = sorted((series.get("points") or []), key=lambda p: p.get("date") or "")
    out_w = [_one_window(points, dates, first, last, int(d)) for d in wins]
    nstart = ((series.get("node_id_start") or {}).get("date")) if isinstance(series, dict) else None
    for w in out_w:  # P94 (additive): does this window include history before the series' first recorded node id?
        if w.get("start_at"):
            w["node_id_unlabeled_in_window"] = nstart is None or w["start_at"][:10] < nstart
    usable = [w for w in out_w if "reason" not in w]
    if not usable:
        # If every window failed, still return the window reasons; trend stays a container (not a whole-row block).
        return {**base, "windows": out_w, "trend": {"windows": out_w, "as_of": as_of, "first_snapshot": first, "last_snapshot": last}}
    trend = {"windows": out_w, "as_of": as_of, "first_snapshot": first, "last_snapshot": last}
    return {**base, "windows": out_w, "trend": trend}


def series_for_rate(history: dict | None, rid: str) -> dict | None:
    found = [s for s in (history or {}).get("series") or [] if isinstance(s, dict) and s.get("rate_id") == rid]
    if not found:
        return None
    return max(found, key=lambda s: s.get("last_seen") or "")
