"""P101 (tianxin-assistant, ClawdChat 6631acc8, Brain #1802): build stamp on history.json and per-event first-seen build.

history_build is a constant in this module, bumped by hand when the history format or its event fields change.
It is never a clock, a git commit or a data hash, so regenerating the same inputs gives the same stamp.

first_seen_build on a changes[] event is the history_build of the published history.json in which that event_id
first appeared. It is carried forward from the previously published file, so a rebuild never changes it.
Events that were already published before the stamp existed cannot be dated to a build honestly: they are null
with first_seen_build_not_recorded_before_stamp. Nothing is backfilled.

Source provenance (P101 completion): history.json also states, at the top level, whose record each event's
source_url is. source_provenance is "first_party": source_url is the vendor's own page or API as read by
Lantern Works. independent_record is null with independent_record_null_reason
"no_independent_third_party_record_yet", because no independent third-party record exists yet. Nothing is
claimed that was not recorded.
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

# P101 completion: first-party vs independent source provenance (top level of history.json).
SOURCE_PROVENANCE_KEY = "source_provenance"
SOURCE_PROVENANCE_NOTE_KEY = "source_provenance_note"
INDEPENDENT_RECORD_KEY = "independent_record"
INDEPENDENT_RECORD_REASON_KEY = "independent_record_null_reason"
SOURCE_PROVENANCE = "first_party"
SOURCE_PROVENANCE_NOTE = ("source_url on each changes[] event is the vendor's own page or API as read by "
                          "Lantern Works. There is no independent third-party record of these prices yet.")
NO_INDEPENDENT_RECORD = "no_independent_third_party_record_yet"


def source_provenance_fields() -> dict:
    """Fresh dict of the top-level provenance fields, so callers cannot mutate the constants."""
    return {
        SOURCE_PROVENANCE_KEY: SOURCE_PROVENANCE,
        SOURCE_PROVENANCE_NOTE_KEY: SOURCE_PROVENANCE_NOTE,
        INDEPENDENT_RECORD_KEY: None,
        INDEPENDENT_RECORD_REASON_KEY: NO_INDEPENDENT_RECORD,
    }


class CorruptPreviousHistory(ValueError):
    """The previously published history.json exists but cannot be read as a JSON object."""


def _read_previous(path: Path | None) -> dict | None:
    """None when there is no previous file. A file that exists but is unreadable or not a JSON object raises
    CorruptPreviousHistory: silently treating it as missing would stamp every event as new (P101 N2)."""
    if path is None:
        return None
    path = Path(path)
    if not path.exists():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise CorruptPreviousHistory(f"previous history.json is unreadable: {path}: {e}") from e
    if not isinstance(doc, dict):
        raise CorruptPreviousHistory(f"previous history.json is not a JSON object: {path}")
    return doc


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
    hist.update(source_provenance_fields())  # P101 completion: first-party source, no independent record yet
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
