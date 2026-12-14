"""P101 (tianxin-assistant, ClawdChat 6631acc8, Brain #1802): build stamp on history.json and per-event first-seen build.

history_build is a constant in this module, bumped by hand when the history format or its event fields change.
It is never a clock, a git commit or a data hash, so regenerating the same inputs gives the same stamp.

first_seen_build on a changes[] event is the history_build of the published history.json in which that event_id
first appeared. It is carried forward from the previously published file, so a rebuild never changes it.
Events that were already published before the stamp existed cannot be dated to a build honestly: they are null
with first_seen_build_not_recorded_before_stamp. Nothing is backfilled.
"""
from __future__ import annotations

import json
from pathlib import Path

PUBLISHED_HISTORY = Path(__file__).resolve().parents[1] / "api" / "v1" / "gpu-prices" / "history.json"
HISTORY_BUILD = "history-build/1"  # P101: first stamped build
STAMP_KEY = "history_build"
FIRST_SEEN_KEY = "first_seen_build"
FIRST_SEEN_REASON_KEY = "first_seen_build_null_reason"
BEFORE_STAMP = "first_seen_build_not_recorded_before_stamp"
NO_PREVIOUS = "no_previous_published_history"


def _read_previous(path: Path | None) -> dict | None:
    if path is None:
        return None
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def apply_build_stamp(hist: dict, previous_path: Path | str | None) -> dict:
    """Stamp hist in place from the previously published history.json at previous_path. Deterministic."""
    if not isinstance(hist, dict):
        return hist
    prev = _read_previous(Path(previous_path) if previous_path is not None else None)
    stamped_before = bool(prev) and isinstance(prev.get(STAMP_KEY), str)
    prev_events = {}
    if prev:
        for c in prev.get("changes") or []:
            if isinstance(c, dict) and isinstance(c.get("event_id"), str):
                prev_events[c["event_id"]] = c
    hist[STAMP_KEY] = HISTORY_BUILD
    for c in hist.get("changes") or []:
        if not isinstance(c, dict):
            continue
        old = prev_events.get(c.get("event_id"))
        if old is not None and FIRST_SEEN_KEY in old:
            value, reason = old.get(FIRST_SEEN_KEY), old.get(FIRST_SEEN_REASON_KEY)
        elif old is not None or not stamped_before:
            # already published before the stamp existed (or no stamped predecessor): cannot be dated to a build
            value, reason = None, BEFORE_STAMP if prev is not None else NO_PREVIOUS
        else:
            value, reason = HISTORY_BUILD, None
        c[FIRST_SEEN_KEY] = value
        c[FIRST_SEEN_REASON_KEY] = reason if value is None else None
    return hist
