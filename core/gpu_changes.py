"""What moved since yesterday: diff of the two latest daily GPU price snapshots (data/gpu_pricing/snapshots/).

Only rows with status 'ranked' count as a published price. Output is deterministic (no wall-clock reads), so
regenerating the site never changes it unless a snapshot changes.
"""
from __future__ import annotations

from . import gpu_history
from . import data_license as _dl
from .data_license import DATA_LICENSE


def _ranked(snap: dict) -> dict[str, dict]:
    return {r["key"]: r for r in snap.get("rows", []) if r.get("status") == "ranked" and r.get("hourly_usd") is not None}



def family_key(row: dict) -> tuple:
    """Provider + GPU + tier + VRAM (+ region when a row records one), excluding node size. A 1:1 resize or re-key in
    this family is one modified row. region is None on both sides today (snapshots do not carry it yet), so this does not
    change pairing now; it stops two regions from ever being paired once a snapshot records them."""
    from .gpu_history import TIER_ALIASES
    tier = TIER_ALIASES.get(row.get("tier"), row.get("tier"))
    return (row.get("vendor"), row.get("gpu"), tier, row.get("vram_gb"), row.get("region"))


def size_tuple(row: dict | None) -> tuple:
    """Node size / minimum used to detect a resize. Missing minimums compare as None, never invented."""
    if not row:
        return (1, None, None, None)
    return (
        row.get("gpu_count") or 1,
        row["min_gpus"] if "min_gpus" in row and row.get("min_gpus") is not None else row.get("min_rentable_gpu_count"),
        row.get("min_rentable_gpu_count"),
        row.get("min_bill_usd_per_hour"),
    )


def change_kind_for(old: dict, new: dict) -> str:
    """price | resize | both | stock. Price is the hourly rate; resize is gpu_count / minimum / min_bill.
    (A paired event whose price and size are both unchanged is classed 'rekey' by _resize_event, not here.)"""
    price_changed = (
        old.get("hourly_usd") is not None
        and new.get("hourly_usd") is not None
        and round(old["hourly_usd"], 4) != round(new["hourly_usd"], 4)
    )
    size_changed = size_tuple(old) != size_tuple(new)
    if price_changed and size_changed:
        return "both"
    if size_changed:
        return "resize"
    if price_changed:
        return "price"
    return "stock"


def _size_fields(old: dict | None, new: dict | None) -> dict:
    """Current node size/minimum plus previous_* when this is a resize or both."""
    r = new or old or {}
    out = {}
    for src_key, dst in (
        ("min_gpus", "min_gpus"),
        ("min_rentable_gpu_count", "min_rentable_gpu_count"),
        ("min_bill_usd_per_hour", "min_bill_usd_per_hour"),
    ):
        if r.get(src_key) is not None:
            out[dst] = r[src_key]
    if old and new and old.get("key") and old.get("key") != new.get("key"):
        out["previous_key"] = old["key"]  # P83: any paired event whose series key changed (resize or re-key)
    if old and new and size_tuple(old) != size_tuple(new):
        out["previous_gpu_count"] = old.get("gpu_count") or 1
        for src_key, dst in (
            ("min_gpus", "previous_min_gpus"),
            ("min_rentable_gpu_count", "previous_min_rentable_gpu_count"),
            ("min_bill_usd_per_hour", "previous_min_bill_usd_per_hour"),
        ):
            if old.get(src_key) is not None:
                out[dst] = old[src_key]
    return out


def count_changes(changes: list[dict]) -> dict:
    """up/down count only price moves (composition_flag is None or 'price').
    composition, mixed and unknown are additive, separate, and never included in up/down.
    resize-only events (change=resize) are counted in resize, not in up/down/new/removed.
    re-key events (change=rekey: same family and size, new series key; price may differ) are counted in rekey only,
    never in up/down.
    """
    counts = {"down": 0, "up": 0, "new": 0, "removed": 0, "composition": 0, "mixed": 0, "unknown": 0, "resize": 0, "rekey": 0}
    for c in changes:
        flag = c.get("composition_flag")
        kind = c["change"]
        if kind in ("down", "up") and flag in ("composition", "mixed", "unknown"):
            counts[flag] += 1
        elif kind in counts:
            counts[kind] += 1
    return counts


def build_changes(snapshots: list[dict] | None = None) -> dict:
    snaps = sorted(snapshots if snapshots is not None else gpu_history.load_snapshots(), key=lambda s: s["date"])
    doc = {"schema": "lantern-works-gpu-price-changes/1",
           "license": DATA_LICENSE,
           "report_issue": _dl.REPORT_ISSUE,
           "methodology": [_dl.REPORT_ISSUE_NOTE],
           "description": "GPU rental rates that moved between the two latest daily snapshots (per GPU-hour, USD). "
                          "Each change links the vendor's own pricing page. 'Cheapest' always means among tracked providers.",
           "date": None, "previous_date": None, "changes": [], "counts": count_changes([])}
    if len(snaps) < 2:
        return doc
    prev, cur = snaps[-2], snaps[-1]
    doc["date"], doc["previous_date"] = cur["date"], prev["date"]
    a, b = _ranked(prev), _ranked(cur)
    out = []
    leftover_old, leftover_new = {}, {}
    for k in sorted(set(a) | set(b)):
        o, n = a.get(k), b.get(k)
        if o and n:
            ev = _same_key_event(k, o, n)
            if ev:
                out.append(ev)
        elif n:
            leftover_new[k] = n
        else:
            leftover_old[k] = o
    used_old, used_new = set(), set()
    from collections import defaultdict
    by_old, by_new = defaultdict(list), defaultdict(list)
    for k, r in leftover_old.items():
        by_old[family_key(r)].append(k)
    for k, r in leftover_new.items():
        by_new[family_key(r)].append(k)
    for fam in sorted(set(by_old) | set(by_new), key=lambda f: (f[0] or "", f[1] or "", str(f[2]), str(f[3]), str(f[4]))):
        ok, nk = by_old.get(fam, []), by_new.get(fam, [])
        if len(ok) == 1 and len(nk) == 1:
            ev = _resize_event(ok[0], leftover_old[ok[0]], nk[0], leftover_new[nk[0]])
            out.append(ev)
            used_old.add(ok[0])
            used_new.add(nk[0])
    for k, n in leftover_new.items():
        if k in used_new:
            continue
        out.append(_stock_event(k, None, n, "new"))
    for k, o in leftover_old.items():
        if k in used_old:
            continue
        out.append(_stock_event(k, o, None, "removed"))
    order = {"down": 0, "up": 1, "resize": 2, "rekey": 3, "new": 4, "removed": 5}
    out.sort(key=lambda c: (order[c["change"]], c["pct"] if c["pct"] is not None else 0, c["gpu"], c["vendor"], c["key"]))
    # P94 (additive): why an old-side node_id is missing (structural / collector_gap / null), from the committed snapshots.
    from . import node_series
    profiles = node_series.provider_profiles(snaps)
    for ev in out:
        old = a.get(ev.get("previous_key") or ev["key"]) if ev["change"] != "new" else None
        new = b.get(ev["key"]) if ev["change"] != "removed" else None  # P102
        ev.update(node_series.old_side_cause_fields(old, prev["date"], profiles, new, cur["date"]))
    doc["changes"] = out
    doc["counts"] = count_changes(out)
    return doc


def _deltas(o, n):
    """P83: per-GPU / minimum-bill deltas plus the aggregate composition_changed fields, on every event.
    P81: old_node_id / new_node_id / same_node (null when a side is unknown; never inferred).
    P89: old_offer_id / new_offer_id / same_offer plus old_checked_at / new_checked_at (null with a reason
    when an id is missing; never inferred)."""
    from .node_identity import departed_node_fields, node_change_fields
    from .offer_identity import offer_change_fields
    return {**gpu_history.delta_fields(o, n), **gpu_history.aggregate_change_fields(o, n),
            **node_change_fields(o, n), **offer_change_fields(o, n),
            **departed_node_fields(o, n)}  # P98


def _base(k, r):
    return {"key": k, "vendor": r["vendor"], "gpu": r["gpu"], "tier": r.get("tier"), "gpu_count": r.get("gpu_count", 1),
            "source_url": r.get("source_url")}


def _price_event(k, o, n, change_kind):
    from .marketplace import composition_fields, is_marketplace_median, stats_from
    old_p, new_p = round(o["hourly_usd"], 4), round(n["hourly_usd"], 4)
    kind = "down" if new_p < old_p else "up"
    prev_s, cur_s = stats_from(o), stats_from(n)
    # Only marketplace medians get a composition flag; listed prices stay ordinary price moves (flag null).
    comp = (composition_fields(prev_s or None, cur_s or None)
            if is_marketplace_median(n) or is_marketplace_median(o) else {"composition_flag": None})
    return {**_base(k, n), "change": kind, "change_kind": change_kind,
            "old_hourly_usd": old_p, "new_hourly_usd": new_p,
            "pct": round((new_p - old_p) / old_p * 100, 1) if old_p else None, "verified_at": n.get("verified_at"),
            # P46 (additive): last check at the old price (previous snapshot) and the gap to the new one
            **gpu_history.change_gap(o.get("verified_at"), n.get("verified_at")),
            # P45 (additive): composition vs price from successive med/min/n; never invent missing min/n
            "composition_flag": comp["composition_flag"],
            **({"lowest_offer_usd": cur_s["lowest_offer_usd"]} if "lowest_offer_usd" in cur_s else {}),
            **({"offer_count": cur_s["offer_count"]} if "offer_count" in cur_s else {}),
            **({"previous_lowest_offer_usd": prev_s["lowest_offer_usd"]} if "lowest_offer_usd" in prev_s else {}),
            **({"previous_offer_count": prev_s["offer_count"]} if "offer_count" in prev_s else {}),
            **_size_fields(o, n), **_deltas(o, n)}


def _same_key_event(k, o, n):
    old_p, new_p = round(o["hourly_usd"], 4), round(n["hourly_usd"], 4)
    kind = change_kind_for(o, n)
    if old_p == new_p:
        if kind != "resize":
            return None
        return {**_base(k, n), "change": "resize", "change_kind": "resize",
                "old_hourly_usd": old_p, "new_hourly_usd": new_p, "pct": None,
                "verified_at": n.get("verified_at"),
                **gpu_history.change_gap(o.get("verified_at"), n.get("verified_at")),
                "composition_flag": None, **_size_fields(o, n), **_deltas(o, n)}
    return _price_event(k, o, n, kind)


def _resize_event(old_key, o, new_key, n):
    """One event for a 1:1 family pair whose series key changed (P79/P83).
    Same per-GPU price + same size/minimum: change=rekey (same offer, new key; both deltas 0).
    Same per-GPU price + different size/minimum: change=resize (min_bill_delta_usd says what the bill did).
    Different per-GPU price + same size/minimum + different key: still change=rekey (one event, not add + remove): the
      series key changed, so we cannot say the vendor repriced the same offer; old/new/pct and both deltas are populated and
      the event is not counted as an up/down price move.
    Different per-GPU price + changed size/minimum: an ordinary up/down event (change_kind both)."""
    kind = change_kind_for(o, n)
    old_p, new_p = round(o["hourly_usd"], 4), round(n["hourly_usd"], 4)
    if old_p == new_p:
        change = "resize" if kind == "resize" else "rekey"
        return {**_base(new_key, n), "change": change, "change_kind": change,
                "old_hourly_usd": old_p, "new_hourly_usd": new_p, "pct": None,
                "verified_at": n.get("verified_at"),
                **gpu_history.change_gap(o.get("verified_at"), n.get("verified_at")),
                "composition_flag": None, **_size_fields(o, n), **_deltas(o, n)}
    if kind == "price" and old_key != new_key:
        ev = _price_event(new_key, o, n, "rekey")
        ev["change"] = "rekey"
        return ev
    return _price_event(new_key, o, n, kind)


def _stock_event(k, o, n, change):
    r = n or o
    ev = {**_base(k, r), "change": change, "change_kind": "stock",
          "old_hourly_usd": None if n and not o else round(o["hourly_usd"], 4),
          "new_hourly_usd": None if o and not n else round(n["hourly_usd"], 4),
          "pct": None, "verified_at": (n or {}).get("verified_at"),
          "last_verified_before": None, "gap_days": None, "composition_flag": None,
          **_size_fields(o, n), **_deltas(o, n)}
    return ev


def _fmt(v):
    from .money import usd
    return "—" if v is None else f"{usd(v)}/GPU-hr"


def _pair(a, b):
    from .money import usd_pair
    return usd_pair(a, b)


def _min_bill_text(c: dict) -> str:
    """'; minimum bill $a → $b/hr' when both minimum bills are known (resize or both). Never guessed: empty otherwise."""
    a, b = c.get("old_min_bill_usd_per_hour"), c.get("new_min_bill_usd_per_hour")
    if a is None or b is None:
        return ""
    pair = "{} → {}".format(*(f"{x}/hr" for x in _pair(a, b)))
    return f"; minimum bill {pair}"


def change_title(c: dict) -> str:
    if c["change"] in ("down", "up"):
        pair = "{} → {}".format(*(f"{x}/GPU-hr" for x in _pair(c['old_hourly_usd'], c['new_hourly_usd'])))
        flag = c.get("composition_flag")
        pct = abs(c["pct"]) if c.get("pct") is not None else None
        pct_s = f" {pct}%" if pct is not None else ""
        # P45: never call a composition / mixed / unknown marketplace median move a price move.
        if flag == "composition":
            return (f"{c['gpu']} at {c['vendor']} marketplace median changed{pct_s} "
                    f"(composition: not a price move; median and minimum moved differently or the listing count changed): {pair}")
        if flag == "mixed":
            return (f"{c['gpu']} at {c['vendor']} marketplace median changed{pct_s} "
                    f"(mixed: listing count also changed, not classified as a price move): {pair}")
        if flag == "unknown":
            return (f"{c['gpu']} at {c['vendor']} marketplace median changed{pct_s} "
                    f"(composition unknown: previous minimum or listing count was not recorded; not classified as a price move): {pair}")
        return (f"{c['gpu']} at {c['vendor']} {'dropped' if c['change'] == 'down' else 'rose'} {abs(c['pct'])}%: " + pair
                + (_min_bill_text(c) if c.get("change_kind") == "both" else ""))
    if c["change"] == "resize":
        old_n, new_n = c.get("previous_gpu_count"), c.get("gpu_count")
        size = f"{old_n}x → {new_n}x" if old_n is not None else f"{new_n}x"
        return (f"{c['gpu']} at {c['vendor']} node resized ({size}); "
                f"hourly rate unchanged at {_fmt(c.get('new_hourly_usd') if c.get('new_hourly_usd') is not None else c.get('old_hourly_usd'))}"
                + _min_bill_text(c))
    if c["change"] == "rekey":
        if c.get("old_hourly_usd") == c.get("new_hourly_usd"):
            return (f"{c['gpu']} at {c['vendor']} listing re-keyed (same offer, new series key); "
                    f"rate and size unchanged at {_fmt(c.get('new_hourly_usd'))}")
        pair = "{} → {}".format(*(f"{x}/GPU-hr" for x in _pair(c['old_hourly_usd'], c['new_hourly_usd'])))
        return (f"{c['gpu']} at {c['vendor']} listing re-keyed (new series key, size unchanged; "
                f"not classified as a price move); rate {pair}")
    if c["change"] == "new":
        return f"Newly tracked: {c['gpu']} at {c['vendor']} {_fmt(c['new_hourly_usd'])}"
    return f"No longer ranked: {c['gpu']} at {c['vendor']} (was {_fmt(c['old_hourly_usd'])})"


def rss(doc: dict, base: str) -> str:
    from email.utils import format_datetime
    from datetime import datetime, timezone
    from xml.sax.saxutils import escape as x
    day = doc.get("date")
    pub = format_datetime(datetime.fromisoformat(day + "T12:00:00+00:00")) if day else format_datetime(datetime(2026, 1, 1, tzinfo=timezone.utc))
    items = []
    for c in doc["changes"]:
        guid = f"{base}/api/v1/gpu-price-changes.json#{day}-{c['key']}"
        items.append(f"    <item><title>{x(change_title(c))}</title><link>{x(c['source_url'] or base + '/gpu/')}</link>"
                     f"<guid isPermaLink=\"false\">{x(guid)}</guid><pubDate>{pub}</pubDate>"
                     f"<description>{x(change_title(c) + ' (snapshot ' + str(doc['previous_date']) + ' → ' + str(day) + '). Source: vendor pricing page.')}</description></item>")
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<rss version=\"2.0\"><channel>\n"
            f"    <title>Lantern Works: GPU price changes</title><link>{base}/gpu/</link>\n"
            f"    <description>{x(doc['description'])}</description><lastBuildDate>{pub}</lastBuildDate>\n"
            + "\n".join(items) + ("\n" if items else "") + "</channel></rss>\n")
