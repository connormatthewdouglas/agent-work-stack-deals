"""P101 completion: first-party vs independent source provenance on history.json.

history.json states at the top level that source_url on each changes[] event is the vendor's own page or API as
read by Lantern Works (source_provenance "first_party"), and that there is no independent third-party record yet
(independent_record null with independent_record_null_reason "no_independent_third_party_record_yet").
"""
from __future__ import annotations

import json
from pathlib import Path

from core import gpu_history
from core import history_build as hb

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = ROOT / "api" / "v1" / "gpu-prices" / "history.json"

NOTE = ("source_url on each changes[] event is the vendor's own page or API as read by "
        "Lantern Works. There is no independent third-party record of these prices yet.")


def _fresh():
    return gpu_history.build_history(gpu_history.load_snapshots())


def _assert_provenance(doc):
    assert doc["source_provenance"] == "first_party"
    assert doc["source_provenance_note"] == NOTE
    assert "independent_record" in doc and doc["independent_record"] is None
    assert doc["independent_record_null_reason"] == "no_independent_third_party_record_yet"


def test_provenance_literals_are_the_documented_values():
    assert hb.SOURCE_PROVENANCE == "first_party"
    assert hb.SOURCE_PROVENANCE_NOTE == NOTE
    assert hb.NO_INDEPENDENT_RECORD == "no_independent_third_party_record_yet"
    assert (hb.SOURCE_PROVENANCE_KEY, hb.SOURCE_PROVENANCE_NOTE_KEY) == ("source_provenance", "source_provenance_note")
    assert (hb.INDEPENDENT_RECORD_KEY, hb.INDEPENDENT_RECORD_REASON_KEY) == \
        ("independent_record", "independent_record_null_reason")


def test_note_says_plainly_whose_record_source_url_is():
    note = hb.source_provenance_fields()["source_provenance_note"]
    assert "vendor's own page or API" in note
    assert "as read by Lantern Works" in note
    assert "no independent third-party record" in note


def test_fields_helper_returns_a_fresh_dict():
    a = hb.source_provenance_fields()
    a["source_provenance"] = "tampered"
    assert hb.source_provenance_fields()["source_provenance"] == "first_party"


def test_build_history_carries_provenance(tmp_path):
    _assert_provenance(_fresh())


def test_apply_build_stamp_adds_provenance_whatever_the_previous_file(tmp_path):
    missing = hb.apply_build_stamp({"changes": []}, tmp_path / "absent.json")
    _assert_provenance(missing)
    prev = tmp_path / "prev.json"
    prev.write_text(json.dumps({"history_build": hb.HISTORY_BUILD, "changes": [],
                                "source_provenance": "independent"}), encoding="utf-8")
    # a previous file cannot override the current, honest provenance
    _assert_provenance(hb.apply_build_stamp({"changes": []}, prev))


def test_provenance_is_deterministic_and_does_not_touch_events_or_stamp():
    a, b = _fresh(), _fresh()
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert a[hb.STAMP_KEY] == hb.HISTORY_BUILD
    for c in a["changes"]:
        assert hb.SOURCE_PROVENANCE_KEY not in c and hb.INDEPENDENT_RECORD_KEY not in c
        assert hb.FIRST_SEEN_KEY in c and hb.FIRST_SEEN_REASON_KEY in c


def test_published_history_carries_provenance_and_matches_the_build():
    published = json.loads(PUBLISHED.read_text(encoding="utf-8"))
    _assert_provenance(published)
    rebuilt = _fresh()
    for k in hb.source_provenance_fields():
        assert published[k] == rebuilt[k]
    assert published == {**rebuilt, "source": published["source"]}
