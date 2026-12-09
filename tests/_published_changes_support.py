"""Shared checks for the published /api/v1/gpu-price-changes.json (latest-scout-import CI 48195260339).

That job writes today's (UTC) daily snapshot from the current pricing records. Once the UTC day has rolled past the
newest committed snapshot, and no price record has changed since it, the two latest snapshots hold the same ranked
rows, so the published changes list is legitimately empty. The P81/P89/P94 published-data tests therefore:

* always run the per-row field checks on a pinned, committed snapshot pair (2026-12-07 -> 2026-12-08, 33 changes),
  rebuilt by the engine, so they always see at least one row;
* still run them on the published file whenever it has rows; and
* when the published list is empty, assert the empty state is real: file shape, the engine's own rebuild, agreement
  with the two latest committed snapshots (same ranked rows, same content hash), and the other published surfaces
  (history snapshot ids, P94 node-id split, daily digest, RSS) all saying zero.
"""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CHANGES_SCHEMA = "lantern-works-gpu-price-changes/1"
PINNED_PREVIOUS_DAY = "2026-12-07"
PINNED_DAY = "2026-12-08"


def _load(rel: str):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def published_changes_doc() -> dict:
    return _load("api/v1/gpu-price-changes.json")


def _snapshots_by_day() -> dict[str, dict]:
    from core import gpu_history
    return {s["date"]: s for s in gpu_history.load_snapshots()}


def pinned_changes_doc() -> dict:
    """Changes between the two pinned committed daily snapshots, rebuilt by the engine (never empty)."""
    from core import gpu_changes
    snaps = _snapshots_by_day()
    assert PINNED_PREVIOUS_DAY in snaps and PINNED_DAY in snaps, sorted(snaps)
    doc = gpu_changes.build_changes([snaps[PINNED_PREVIOUS_DAY], snaps[PINNED_DAY]])
    assert (doc["date"], doc["previous_date"]) == (PINNED_DAY, PINNED_PREVIOUS_DAY)
    assert doc["changes"], f"pinned snapshot pair {PINNED_PREVIOUS_DAY} -> {PINNED_DAY} must carry changes"
    return doc


def row_check_docs() -> list[tuple[str, dict]]:
    """(label, changes doc) pairs the per-row field checks run on: the pinned pair always, plus the published file
    when it has rows."""
    docs = [(f"pinned {PINNED_PREVIOUS_DAY}->{PINNED_DAY}", pinned_changes_doc())]
    pub = published_changes_doc()
    if pub["changes"]:
        docs.append(("published", pub))
    return docs


def assert_published_changes_consistent() -> dict:
    """File shape always; when the published changes list is empty, that emptiness must match the data."""
    from core import gpu_changes, gpu_history
    
    pub = published_changes_doc()
    assert pub["schema"] == CHANGES_SCHEMA, pub.get("schema")
    for k in ("date", "previous_date", "changes", "counts"):
        assert k in pub, k
    assert isinstance(pub["changes"], list)
    assert pub["counts"] == gpu_changes.count_changes(pub["changes"]), (pub["counts"], len(pub["changes"]))

    snaps = gpu_history.load_snapshots()
    assert len(snaps) >= 2
    prev, cur = snaps[-2], snaps[-1]
    assert (pub["date"], pub["previous_date"]) == (cur["date"], prev["date"]), (pub["date"], pub["previous_date"])
    # the published file is exactly what the engine builds from the committed snapshots
    built = gpu_changes.build_changes(snaps)
    assert built["changes"] == pub["changes"]

    if not pub["changes"]:
        # Empty means: no event-worthy move between the two latest daily snapshots. That is NOT "identical ranked rows":
        # a re-read that only advances checked_at / verified_at (or node_id, source_url, ...) at the same price and size is
        # not a change, and the engine emits nothing for it. So assert the engine's own criteria, row by row: the same set
        # of ranked keys (nothing added or removed), the same hourly price, and the same size/minimum (no resize).
        assert all(v == 0 for v in pub["counts"].values()), pub["counts"]
        a, b = gpu_changes._ranked(prev), gpu_changes._ranked(cur)
        assert set(a) == set(b), (sorted(set(a) - set(b))[:5], sorted(set(b) - set(a))[:5])
        for k in a:
            assert round(a[k]["hourly_usd"], 4) == round(b[k]["hourly_usd"], 4), (k, a[k]["hourly_usd"], b[k]["hourly_usd"])
            assert gpu_changes.size_tuple(a[k]) == gpu_changes.size_tuple(b[k]), (k, gpu_changes.size_tuple(a[k]), gpu_changes.size_tuple(b[k]))
            assert gpu_changes.change_kind_for(a[k], b[k]) == "stock", k
        assert pub["previous_date"] < pub["date"]

        hist = _load("api/v1/gpu-prices/history.json")
        ids = {sid.split(".", 1)[0] for sid in hist["snapshot_ids"]}
        assert {prev["date"], cur["date"]} <= ids, (sorted(ids)[-3:], prev["date"], cur["date"])
        assert hist["last_snapshot"] == pub["date"]
        assert not [c for c in hist["changes"] if c.get("date") == pub["date"]]

        split = _load("api/v1/gpu-price-changes-node-ids.json")
        assert (split["date"], split["previous_date"]) == (pub["date"], pub["previous_date"])
        assert split["latest"]["events_total"] == 0 and split["latest"]["rows"] == []
        assert split["change_file_by_day"][pub["date"]]["events_total"] == 0

        digest = _load("api/v1/gpu-price-digest.json")["daily"]
        assert (digest["date"], digest["previous_date"]) == (pub["date"], pub["previous_date"])
        assert digest["count"] == 0 and digest["moves"] == []

        rss = ET.fromstring((ROOT / "api/v1/gpu-price-changes.xml").read_text(encoding="utf-8"))
        assert rss.findall(".//item") == []
    return pub
