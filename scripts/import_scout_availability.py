"""Import Lantern Scout's QA-passed availability enrichment (v2/v2.1) into data/gpu_availability/latest.json.

Source (on the box, not in CI): /workspace/lantern-scout/out/feed_enriched_v2_latest.json. Only public fields are kept.
Rules: unknown stays null (shown as 'unknown', never 'out of stock'); availability has its own timestamp and cadence,
separate from the daily price check; Vast.ai counts come from a separate check at the time shown, not the price-quote check. Run by hand (manual snapshot)."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(sys.argv[1] if len(sys.argv) > 1 else "/workspace/lantern-scout/out/feed_enriched_v2_latest.json")
sys.path.insert(0, str(ROOT))
from core.gpu_availability import AVAIL_MAX_AGE_H, age_hours, carry_scout_row  # noqa: E402
from core.host_overlap import annotate as annotate_shared_hosts, row_key as shared_host_key  # noqa: E402
from core.owner_hold import hold_names, is_held  # noqa: E402

OUT = ROOT / "data" / "gpu_availability" / "latest.json"
KEEP = ("vendor", "gpu", "vram_gb", "tier", "region", "available_regions", "in_stock", "offer_count", "unrented_servers",
        "stock_level", "availability_source", "availability_source_type", "availability_checked_at", "availability_note",
        "available_regions_detail", "available_regions_label",  # v2.9: per-region checked_at/expiry (1 h), confirmation
        "feed_status", "feed_min_offers", "derived_from_regions", "availability_expires_at",  # v3.2: carried through unchanged
        "availability_status", "availability_reason", "availability_reason_detail",  # v3.2 (8fb30d76): carried through unchanged
        "machine_ids", "listing_ids",  # P44: vendor-native ids from Scout (Vast machine_id, Clore listing id); null when missing
        "last_known_in_stock", "last_known_at",  # P64: last firm stock answer; not overwritten by quota/region failures
        "max_age_hours", "max_age_source", "max_age_reason",  # P72: additive; where max_age_hours came from
        "probe_error", "probe_attempted_at",  # P73: crashed probe record; attempt time, not a successful check
        "check_request_id", "check_attempted_at", "check_attempt_outcome", "collected_at")  # P95: collector check receipt + row collected_at, copied only when Scout writes it


def verify_manifests(raw: bytes, name: str = "feed_enriched_v2_latest.json") -> int:
    """Refuse a snapshot whose sha256 does not match a shipped manifest. LW_SCOUT_MANIFESTS: os.pathsep-separated paths
    (scout-data latest/manifest.json from push_scout_snapshot.sh; Scout's latest_manifest.json if ever shipped).
    "files" values are a hex string or {"sha256": ...}. Missing or empty manifest, or no entry for the feed: no check."""
    got = hashlib.sha256(raw).hexdigest()
    n = 0
    for mp in filter(None, os.environ.get("LW_SCOUT_MANIFESTS", "").split(os.pathsep)):
        p = Path(mp)
        if not p.is_file() or not p.stat().st_size:
            continue
        want = (json.loads(p.read_text(encoding="utf-8")).get("files") or {}).get(name)
        want = want.get("sha256") if isinstance(want, dict) else want
        if want and want != got:
            raise SystemExit(f"sha256 mismatch for {name} vs {p.name}: manifest {want[:12]}, file {got[:12]}")
        if want:
            n += 1
    return n


def _gap_s(first, second) -> float | None:
    from core.gpu_availability import _parse
    a, b = _parse(first), _parse(second)
    return round((b - a).total_seconds(), 1) if a and b else None


def _reads(a: dict) -> dict:
    """first/second stock read times for one raw Scout row (Gauge T73 F1-F6 #2); the gap is computed from the two stamps."""
    out = {"first_read_at": a.get("checked_at"), "second_read_at": a.get("second_read_at")}
    out["second_read_gap_s"] = _gap_s(out["first_read_at"], out["second_read_at"])
    return out


def _same_tier(raw: str, feed: str) -> bool:
    """Scout's raw tier vs the feed's (the feed may add basis words inside the parentheses, e.g. '; median per GPU')."""
    raw, feed = str(raw or ""), str(feed or "")
    return raw == feed or (raw.endswith(")") and feed.startswith(raw[:-1]) and feed[len(raw) - 1] in ";,") or \
        (feed.startswith(raw + " (") and "(" not in raw)


def _raw_for(row: dict, raw_rows: list) -> tuple[dict | None, dict]:
    """(overall raw row, {region: raw row}) for one feed row: vendor (first word), GPU, VRAM and tier."""
    v = str(row["vendor"]).split(" ")[0].lower()
    hits = [a for a in raw_rows if str(a.get("vendor")).split(" ")[0].lower() == v and a.get("gpu_model") == row["gpu"]
            and (a.get("vram_gb") in (None, row.get("vram_gb"))) and _same_tier(a.get("tier"), row["tier"])]
    ov = next((a for a in hits if a.get("region") == "all"), None)
    return ov, {a["region"]: a for a in hits if a.get("region") and a["region"] != "all"}


def _carry_reads(row: dict, ov: dict | None, regions: dict) -> None:
    """Additive: per-region and overall read timestamps from Scout's raw availability file. An overall row with no
    second read of its own, derived from regions, takes the supporting region with the widest gap (labelled)."""
    for d in row.get("available_regions_detail") or []:
        a = regions.get(d.get("region"))
        if a:
            d.update(_reads(a))
            if a.get("second_read_stock_level") is not None and d.get("second_read_stock_level") is None:
                d["second_read_stock_level"] = a["second_read_stock_level"]
    if row.get("in_stock") is None:
        return
    rd = _reads(ov) if ov and ov.get("second_read_at") else None
    if rd:
        rd["second_read_basis"] = "overall"
    else:
        sup = [a for a in regions.values() if a.get("in_stock") is row["in_stock"] and a.get("second_read_at")]
        best = max(sup, key=lambda a: _reads(a)["second_read_gap_s"] or -1, default=None)
        if best:
            rd = {**_reads(best), "second_read_basis": f"region {best.get('region')}"}
    rd = rd or {"first_read_at": row.get("availability_checked_at"), "second_read_at": None, "second_read_gap_s": None}
    row.update(rd)


# SDPE-74: a backoff skip is not a stock check. Scout's T73 backoff skips a source for the cycle after an error, and
# enrich_feed_v2 labels that vendor's rows stale/backoff from meta.nonfatal_errors. refresh_multi records its own
# failures only in meta.multi_refresh_errors, so a later multi-refresh probe that really ran and failed (Hyperstack
# HTTP 401) leaves the rows labelled stale/backoff while the row receipt says check_attempt_outcome failed. The feed
# then reads those rows as last-known stock, the provider outage record disappears, and
# data/provider_outage_history.json closes the episode as "expired" while the published rows record failed checks.
# Keep the failed-check label instead: a backoff-labelled row keeps the failure its previous imported row carried, or
# takes the failure Scout recorded for this vendor in this snapshot. Nothing is restamped: only the two reason fields
# change, and only when the row has no current stock reading.
_BACKOFF_FAILURE_PREFIXES = ("check_failed",)


def _classify_scout_error(msg) -> tuple[str, str] | None:
    """(availability_reason, detail) for a Scout error text, same mapping as enrich_feed_v2.classify_error.
    None for a backoff skip (no probe ran) or an empty text."""
    if not isinstance(msg, str) or not msg.strip():
        return None
    m = msg.lower()
    if "backoff" in m:
        return None
    if "second read failed" in m:
        return "check_failed_http", "second_read_failed"
    if "ssl" in m:
        return "check_failed_http", "ssl_error"
    if "timeout" in m or "timed out" in m:
        return "check_failed_timeout", "timeout"
    import re
    x = re.search(r"(?:http error |http |code[= ]?|\b)([45]\d\d)\b", m)
    if x:
        return "check_failed_http", "http_" + x.group(1)
    if "urlerror" in m or "connection" in m or "remotedisconnected" in m:
        return "check_failed_http", "network_error"
    return "check_failed_http", "collector_error"


def _snapshot_failure_for(vendor: str, snap_doc: dict | None) -> tuple[str, str] | None:
    """The failure Scout recorded for this vendor in the snapshot being imported, if it is a real failed check."""
    if not isinstance(snap_doc, dict):
        return None
    meta = snap_doc.get("meta") if isinstance(snap_doc.get("meta"), dict) else {}
    want = (vendor or "").split(" (formerly")[0].strip().lower()
    for src in (meta.get("multi_refresh_errors"), meta.get("nonfatal_errors"), snap_doc.get("errors")):
        if not isinstance(src, dict):
            continue
        for k, v in src.items():
            if str(k).split(" (formerly")[0].strip().lower() == want:
                got = _classify_scout_error(v)
                if got:
                    return got
    return None


def keep_failed_check_through_backoff(row: dict, prev_row: dict | None, snap_doc: dict | None) -> dict:
    """Restore the failed-check reason on a row Scout labelled stale/backoff. Mutates and returns row."""
    if row.get("availability_reason") != "stale" or row.get("availability_reason_detail") != "backoff":
        return row
    if row.get("in_stock") is not None:
        return row
    prev = prev_row if isinstance(prev_row, dict) else {}
    prev_reason = prev.get("availability_reason")
    if isinstance(prev_reason, str) and prev_reason.startswith(_BACKOFF_FAILURE_PREFIXES):
        row["availability_reason"] = prev_reason
        row["availability_reason_detail"] = prev.get("availability_reason_detail")
        return row
    got = _snapshot_failure_for(str(row.get("vendor") or ""), snap_doc)
    if got:
        row["availability_reason"], row["availability_reason_detail"] = got
        return row
    if row.get("check_attempt_outcome") == "failed":
        # The newest recorded attempt on this row failed, but neither the previous import nor this snapshot names
        # the failure. Keep it a failed check; the detail stays unknown rather than guessed.
        row["availability_reason"], row["availability_reason_detail"] = "check_failed_http", None
    return row


SNAPSHOT_HELD_KEYS = ("feed_status", "probe_error", "probe_attempted_at")


def _carry_held_state(row: dict, ov: dict | None) -> None:
    """P95 (Gauge steering 4:58 PM): Scout's enriched rows never carry feed_status or probe_error, and this importer reads
    the enriched file. The snapshot (availability_v2_latest.json) does carry them: a kept last-good row after a failed
    or backoff-skipped probe is feed_status held_probe_error there. Copy feed_status / probe_error / probe_attempted_at
    from the joined snapshot overall row (vendor, GPU, VRAM, tier, region all) when the enriched row has none, so a held
    row is visible to the receipt (stock_check_outcome failed) even without check_attempt_outcome."""
    if not ov:
        return
    for k in SNAPSHOT_HELD_KEYS:
        if row.get(k) is None and ov.get(k) is not None:
            row[k] = ov[k]


def _carried_held_rows(names: list[str]) -> list[dict]:
    """Rows already on main for held vendors, unchanged. Loaded before the snapshot is hashed or parsed."""
    if not OUT.is_file():
        return []
    rows = json.loads(OUT.read_text(encoding="utf-8")).get("rows") or []
    return [r for r in rows if is_held(r.get("vendor"), names)]



def _norm_tier(tier: str) -> str:
    t = (tier or "").strip()
    return "On-demand" if t.lower() == "on-demand" else t


def _feed_row_key(vendor, gpu, vram, tier) -> tuple:
    v = (vendor or "").split(" (formerly")[0].strip().lower()
    return (v, (gpu or "").strip(), vram, _norm_tier(tier))


def published_feed_keys(prices: dict) -> set:
    """Keys of ranked rates and held_stale records in the local gpu-prices feed."""
    keys = set()
    for r in prices.get("rates") or []:
        keys.add(_feed_row_key(r.get("advertiser"), r.get("gpu"), r.get("vram_gb"), r.get("tier")))
    for h in prices.get("held_stale") or []:
        for rec in h.get("records") or []:
            keys.add(_feed_row_key(h.get("vendor"), rec.get("gpu"), rec.get("vram_gb"), rec.get("tier")))
    return keys


def row_belongs_in_feed(r: dict, published: set) -> bool:
    """Import only rows confirmed on the published feed.

    in_live_feed None/missing is still refused (unknown join must not go live).
    in_live_feed False is Scout's read of public `rates` only; after the 48h hold
    or an On-Demand/On-demand spelling miss that flag is not enough, so also
    accept a row whose key is in the local rates or held_stale list.
    """
    flag = r.get("in_live_feed")
    if flag is True:
        return True
    if flag is not False:
        return False
    return _feed_row_key(r.get("vendor"), r.get("gpu"), r.get("vram_gb"), r.get("tier")) in published


def main() -> None:
    names = hold_names()
    carried = _carried_held_rows(names)
    prev_by_key = {}
    prev_ids_by_key = {}
    prev_snapshot_at = None
    if OUT.is_file():
        prev_doc = json.loads(OUT.read_text(encoding="utf-8"))
        prev_snapshot_at = prev_doc.get("collected_at")
        for pr in prev_doc.get("rows") or []:
            prev_by_key[(pr.get("vendor"), pr.get("gpu"), pr.get("vram_gb"), pr.get("tier"))] = pr
            prev_ids_by_key[shared_host_key(pr)] = pr
    raw = SRC.read_bytes()
    checked = verify_manifests(raw)
    d = json.loads(raw.decode("utf-8"))
    if not checked:  # N4: every import must match a manifest sha256, whatever version the file claims
        raise SystemExit(f"Scout v{d.get('version')} snapshot refused: no manifest sha256 to verify it (set LW_SCOUT_MANIFESTS)")
    if str(d.get("version")) not in ("2", "2.5", "2.7", "2.9", "3.0", "3.1", "3.2"):  # v2.6 held: failed Gauge QA re18; v2.7, v2.9, v3.0 passed; v3.1 = v3.0 + generation_id; v3.2 = + feed_status/derived_from_regions
        raise SystemExit(f"expected Scout enrichment v2, got {d.get('version')}")
    # Drop held vendors before the age check and before any row is rebuilt, so their new timestamps never land.
    d["rows"] = [r for r in (d.get("rows") or []) if not is_held(r.get("vendor"), names)]
    snap = max((r.get("availability_checked_at") or "" for r in d.get("rows") or []), default="")
    age = age_hours(snap)
    if age is None or age > AVAIL_MAX_AGE_H:  # same refusal as Scout's enrich_feed_v2
        raise SystemExit(f"Scout snapshot {snap or '(no checked_at)'} is {'?' if age is None else f'{age:.1f}'}h old "
                         f"(> {AVAIL_MAX_AGE_H}h); refusing to import")
    overall, raw_rows, snap_doc = {}, [], None
    ap = Path(os.environ.get("LW_SCOUT_AVAIL") or SRC.with_name("availability_v2_latest.json"))
    if ap.is_file():  # Scout's raw availability file: overall-row derived_from_regions (v3.2); sha256-checked when listed
        araw = ap.read_bytes()
        verify_manifests(araw, "availability_v2_latest.json")
        snap_doc = json.loads(araw.decode("utf-8"))
        for a in snap_doc.get("rows") or []:
            if is_held(a.get("vendor"), names):
                continue
            if a.get("region") == "all":
                overall[(str(a.get("vendor")).lower(), a.get("gpu_model"), a.get("tier"))] = a
            raw_rows.append(a)
    prices_path = ROOT / "api" / "v1" / "gpu-prices.json"
    published = published_feed_keys(json.loads(prices_path.read_text(encoding="utf-8"))) if prices_path.is_file() else set()
    rows = []
    for r in d["rows"]:
        if not row_belongs_in_feed(r, published):  # v2.5: unknown (None/missing) never imports; False may still match held_stale
            continue
        row = {k: r.get(k) for k in KEEP}
        if row.get("feed_status") == "held_below_min_offers":  # v3.2: held rows are never shown as in stock
            row["in_stock"] = None
        ov = overall.get((str(row["vendor"]).split(" ")[0].lower(), row["gpu"], row["tier"]))
        if ov and ov.get("derived_from_regions") is not None:  # N1: carried through from Scout's availability file
            row["derived_from_regions"] = ov["derived_from_regions"]
        rov, rreg = _raw_for(row, raw_rows)
        _carry_reads(row, rov, rreg)
        _carry_held_state(row, rov)  # P95: enriched rows carry no feed_status / probe_error; take them from the snapshot twin
        if row["vendor"] == "RunPod" and row["in_stock"] is False and row.get("stock_level") is None:
            row["in_stock"] = None
            row["availability_expires_at"] = None
            row["availability_note"] = "unknown: RunPod API returned null stockStatus (never treated as out of stock)"
        if row["in_stock"] is True and row["vendor"] == "RunPod":
            if not row.get("available_regions"):  # N2: a GPU-type-wide lowestPrice hint with no confirmed region is not a stock claim
                row["in_stock"] = None
                row["stock_level"] = None
                row["availability_expires_at"] = None
                row["availability_note"] = ("unknown: RunPod's API gave a GPU-type-wide stock hint but no region of this cloud type "
                                            "was confirmed in stock at check time")
            else:  # the overall claim stands only as long as its confirmed regions
                row["derived_from_regions"] = True
        if row.get("available_regions"):  # re30 a: normalised alongside Scout's original labels (Scout files untouched)
            from core.regions import normalize as _rn
            row["available_regions_normalized"] = [_rn(x) for x in row["available_regions"]]
        if row["in_stock"] not in (True, False, None):
            raise SystemExit(f"bad in_stock {row['in_stock']!r} for {row['vendor']} {row['gpu']}")
        if row["in_stock"] is not None and not row["availability_checked_at"]:
            raise SystemExit(f"availability without timestamp: {row['vendor']} {row['gpu']}")
        if row["vendor"] == "Clore.ai" and row.get("offer_count") is not None:
            raise SystemExit("Clore availability must be unrented_servers, never offer_count")
        prev_row = prev_by_key.get((row["vendor"], row["gpu"], row.get("vram_gb"), row["tier"]))
        if (
            prev_row
            and prev_row.get("availability_checked_at")
            and prev_row.get("availability_source")
            and row.get("in_stock") is None
            and row.get("availability_checked_at") is None
            and row.get("availability_reason") == "no_source"
        ):
            # Snapshot omitted this row (e.g. Civo A100 absent from availability_v2_latest): keep the previous
            # observation with its ORIGINAL check time and source (never restamped) so _stale_guard expires it honestly.
            row = dict(prev_row)
        else:
            carry_scout_row(row, prev_row)
        keep_failed_check_through_backoff(row, prev_row, snap_doc)  # SDPE-74
        annotate_shared_hosts(row, prev_ids_by_key.get(shared_host_key(row)), prev_snapshot_at)
        if any(row.get(k) is not None for k in ("in_stock", "offer_count", "unrented_servers", "stock_level", "available_regions", "availability_note", "last_known_in_stock")):
            rows.append(row)
    rows.extend(carried)  # previous Hyperstack/Verda rows, same objects, no new timestamps
    doc = {"schema": "lantern-works-gpu-availability/1", "source": f"Lantern Scout availability collector v{d.get('version')} (public no-auth APIs; Verda and Lambda via authenticated vendor APIs, labelled per row)",
           "generation_id": d.get("generation_id") or (json.loads(araw.decode("utf-8")).get("generation_id") if ap.is_file() else None),
           "collected_at": max((r["availability_checked_at"] or "" for r in rows), default=None),
           "imported_rows": len(rows), "owner_hold_carried": len(carried),
           "rows": sorted(rows, key=lambda r: (r["vendor"], r["gpu"], r["tier"]))}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        dest = OUT.relative_to(ROOT)
    except ValueError:
        dest = OUT
    print(f"availability rows={len(rows)} held_carried={len(carried)} -> {dest}")


if __name__ == "__main__":
    main()
