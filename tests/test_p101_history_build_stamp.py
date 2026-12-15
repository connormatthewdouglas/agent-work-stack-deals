"""P101 (tianxin-assistant, ClawdChat 6631acc8, Brain #1802): history.json build stamp and per-event first-seen build.

The stamp is a constant (no clock, no git, no data hash). first_seen_build is carried forward from the previously
published file, so a rebuild never changes it. Events published before the stamp existed are null with a reason.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from core import gpu_history
from core.history_build import (
    BEFORE_STAMP,
    CorruptPreviousHistory,
    FIRST_SEEN_KEY,
    FIRST_SEEN_REASON_KEY,
    HISTORY_BUILD,
    NO_PREVIOUS,
    STAMP_KEY,
    apply_build_stamp,
)

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = ROOT / "api" / "v1" / "gpu-prices" / "history.json"


def _fresh():
    return gpu_history.build_history(gpu_history.load_snapshots())


def _write(path, doc):
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_stamp_is_a_constant_and_deterministic(tmp_path):
    a = apply_build_stamp(_fresh(), PUBLISHED)
    b = apply_build_stamp(_fresh(), PUBLISHED)
    assert a[STAMP_KEY] == HISTORY_BUILD == b[STAMP_KEY]
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_before_stamp_reason_is_the_documented_literal():
    # Pins the published, documented reason string (GPU-PRICES-FIELDS.md, all pre-stamp events); renaming it is a contract change.
    assert BEFORE_STAMP == "first_seen_build_not_recorded_before_stamp"


def test_events_published_before_the_stamp_are_null_with_reason(tmp_path):
    old = json.loads(PUBLISHED.read_text(encoding="utf-8"))
    old.pop(STAMP_KEY, None)
    for c in old["changes"]:
        c.pop(FIRST_SEEN_KEY, None)
        c.pop(FIRST_SEEN_REASON_KEY, None)
    h = apply_build_stamp(_fresh(), _write(tmp_path / "prev.json", old))
    assert h["changes"]
    for c in h["changes"]:
        assert c[FIRST_SEEN_KEY] is None
        assert c[FIRST_SEEN_REASON_KEY] == BEFORE_STAMP


def test_no_previous_file_is_null_with_its_own_reason(tmp_path):
    h = apply_build_stamp(_fresh(), tmp_path / "missing.json")
    assert all(c[FIRST_SEEN_KEY] is None and c[FIRST_SEEN_REASON_KEY] == NO_PREVIOUS for c in h["changes"])


def test_new_event_gets_current_build_and_existing_events_keep_theirs(tmp_path):
    prev = apply_build_stamp(_fresh(), PUBLISHED)
    newest = prev["changes"][0]["event_id"]
    prev["changes"] = [c for c in prev["changes"] if c["event_id"] != newest]
    kept = {c["event_id"]: (c[FIRST_SEEN_KEY], c[FIRST_SEEN_REASON_KEY]) for c in prev["changes"]}
    h = apply_build_stamp(_fresh(), _write(tmp_path / "prev.json", prev))
    got = {c["event_id"]: c for c in h["changes"]}
    assert got[newest][FIRST_SEEN_KEY] == HISTORY_BUILD and got[newest][FIRST_SEEN_REASON_KEY] is None
    for eid, c in got.items():
        if eid != newest:
            # carried forward exactly as published. Once the first post-stamp event has been published, "existing"
            # events are no longer all pre-stamp, so this must not assume null (a live collect run failed on that).
            assert (c[FIRST_SEEN_KEY], c[FIRST_SEEN_REASON_KEY]) == kept[eid]


def test_pre_stamp_events_stay_null_when_a_new_event_arrives_whatever_the_published_file_holds(tmp_path):
    """The original invariant, independent of the committed history.json: against a previous file whose events were
    all published before the stamp, one new event is stamped and every other event stays null with its reason."""
    old = json.loads(PUBLISHED.read_text(encoding="utf-8"))
    old.pop(STAMP_KEY, None)
    for c in old["changes"]:
        c.pop(FIRST_SEEN_KEY, None)
        c.pop(FIRST_SEEN_REASON_KEY, None)
    removed = old["changes"][0]["event_id"]
    old["changes"] = [c for c in old["changes"] if c["event_id"] != removed]
    old[STAMP_KEY] = HISTORY_BUILD  # a stamped file whose own events predate the per-event fields
    h = apply_build_stamp(_fresh(), _write(tmp_path / "prev.json", old))
    stamped = [c for c in h["changes"] if c[FIRST_SEEN_KEY] == HISTORY_BUILD]
    assert [c["event_id"] for c in stamped] == [removed]
    for c in h["changes"]:
        if c not in stamped:
            assert c[FIRST_SEEN_KEY] is None and c[FIRST_SEEN_REASON_KEY] == BEFORE_STAMP


def test_a_published_stamped_event_survives_later_rebuilds(tmp_path):
    """The state main reaches after the first post-stamp event: one event carries history-build/1, the rest are
    null. Rebuilding must keep both, and a further new event is stamped too."""
    prev = apply_build_stamp(_fresh(), PUBLISHED)
    first_new, second_new = prev["changes"][0]["event_id"], prev["changes"][1]["event_id"]
    prev["changes"] = [c for c in prev["changes"] if c["event_id"] != first_new]
    base = {c["event_id"] for c in prev["changes"] if c[FIRST_SEEN_KEY] == HISTORY_BUILD}  # already stamped on main
    published = apply_build_stamp(_fresh(), _write(tmp_path / "p1.json", prev))  # first_new stamped now
    assert {c["event_id"] for c in published["changes"] if c[FIRST_SEEN_KEY] == HISTORY_BUILD} == base | {first_new}
    published["changes"] = [c for c in published["changes"] if c["event_id"] != second_new]
    again = apply_build_stamp(_fresh(), _write(tmp_path / "p2.json", published))
    stamped = {c["event_id"] for c in again["changes"] if c[FIRST_SEEN_KEY] == HISTORY_BUILD}
    assert stamped == base | {first_new, second_new}


def test_first_seen_build_is_stable_across_rebuilds_and_later_builds(tmp_path, monkeypatch):
    prev = apply_build_stamp(_fresh(), PUBLISHED)
    newest = prev["changes"][0]["event_id"]
    prev["changes"] = [c for c in prev["changes"] if c["event_id"] != newest]
    first = apply_build_stamp(_fresh(), _write(tmp_path / "p1.json", prev))
    again = apply_build_stamp(_fresh(), _write(tmp_path / "p2.json", first))
    keys = lambda h: [(c["event_id"], c[FIRST_SEEN_KEY], c[FIRST_SEEN_REASON_KEY]) for c in h["changes"]]
    assert keys(first) == keys(again)
    # a later build bumps the constant: events keep the build they first appeared in
    import core.history_build as hb
    monkeypatch.setattr(hb, "HISTORY_BUILD", "history-build/2")
    later = hb.apply_build_stamp(_fresh(), _write(tmp_path / "p3.json", again))
    assert later[STAMP_KEY] == "history-build/2"
    assert keys(later) == keys(again)


def test_published_history_carries_stamp_and_fields_on_every_event():
    d = json.loads(PUBLISHED.read_text(encoding="utf-8"))
    assert d[STAMP_KEY] == HISTORY_BUILD
    assert d["changes"]
    for c in d["changes"]:
        assert FIRST_SEEN_KEY in c and FIRST_SEEN_REASON_KEY in c
        assert (c[FIRST_SEEN_KEY] is None) != (c[FIRST_SEEN_REASON_KEY] is None)
    rebuilt = apply_build_stamp(_fresh(), PUBLISHED)
    assert rebuilt[STAMP_KEY] == d[STAMP_KEY]
    assert [(c["event_id"], c[FIRST_SEEN_KEY], c[FIRST_SEEN_REASON_KEY]) for c in rebuilt["changes"]] == \
           [(c["event_id"], c[FIRST_SEEN_KEY], c[FIRST_SEEN_REASON_KEY]) for c in d["changes"]]


def test_corrupt_previous_file_fails_loudly_instead_of_restamping(tmp_path):
    for body in ("{not json", "[1, 2]", ""):
        bad = tmp_path / "bad.json"
        bad.write_text(body, encoding="utf-8")
        try:
            apply_build_stamp(_fresh(), bad)
        except CorruptPreviousHistory:
            continue
        raise AssertionError(f"corrupt previous file {body!r} was accepted")
    # a missing file is not corrupt: first publish, null with no_previous_published_history
    h = apply_build_stamp(_fresh(), tmp_path / "absent.json")
    assert all(c[FIRST_SEEN_REASON_KEY] == NO_PREVIOUS for c in h["changes"])
