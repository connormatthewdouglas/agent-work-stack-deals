"""P119 (gervais, Moltbook d2bc2f9a comment 3296f9d2, Brain #2122): expected cadence on cleared/stopped outage
records must be declared by the source, not inferred by the reader; if a source declares none, say so (null +
reason) rather than filling in our schedule.

Before P119 every cleared episode in provider_outage_history carried expected_cadence_hours 4 with basis
scout_import_schedule_every_4h, which is our own scout-import schedule. Now expected_cadence_hours is the
source-declared cadence or null with a reason, and our schedule is disclosed separately as
check_schedule_cadence_hours / check_schedule_cadence_basis.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import contract  # noqa: E402
from core import outage_history as OH  # noqa: E402

FEED = ROOT / "api" / "v1" / "gpu-prices.json"
STORE = ROOT / "data" / "provider_outage_history.json"
SCHEDULE_BASIS = "scout_import_schedule_every_4h"
TOOLS = [("compare_gpu_prices", dict(gpu="H100", limit=8)), ("find_available_gpus", dict(gpu="H100")),
         ("estimate_job_cost", dict(gpu_family="H100", job_hours=8)),
         ("estimate_job_cost", dict(gpu_family="H100", job_hours=8, max_data_age_hours=400))]


def _srv():
    from mcp_server import server as S
    return S


def _episode(last_record=None, **extra):
    ep = {
        "episode_id": "Acme|On-demand|episode|1", "record_id": "Acme|On-demand", "kind": "full", "status": "cleared",
        "provider": "Acme", "tier": "On-demand", "reason": "check_failed",
        "detected_at": "2026-12-10T01:00:00Z", "detected_at_basis": "record_first_failure_at",
        "first_seen_at": "2026-12-10T02:00:00Z", "last_seen_at": "2026-12-10T06:00:00Z",
        "observed_at": "2026-12-10T06:00:00Z", "cleared_at": "2026-12-10T10:00:00Z",
        "resolved_at": "2026-12-10T10:00:00Z", "cleared_reason": "expired", "cleared_reason_inferred": True,
        "last_record": last_record if last_record is not None else {"affected_keys": ["Acme|A|On-demand|80|1"]},
    }
    ep.update(extra)
    return ep


def _assert_schedule_not_expected(c):
    assert c["expected_cadence_basis"] != SCHEDULE_BASIS
    if c["expected_cadence_hours"] is not None:
        assert c["expected_cadence_declared_by_source"] is True
        assert c["expected_cadence_basis"] == "source_declared"


# ---------------------------------------------------------------- cadence_fields

def test_no_source_declaration_is_null_with_reason_and_schedule_disclosed_separately():
    f = OH.cadence_fields({"affected_keys": []})
    assert f["expected_cadence_hours"] is None
    assert f["expected_cadence_basis"] is None
    assert f["expected_cadence_declared_by_source"] is False
    assert f["expected_cadence_source_field"] is None
    assert f["expected_cadence_hours_null_reason"] == "source_declared_no_cadence"
    assert f["check_schedule_cadence_hours"] == 4
    assert f["check_schedule_cadence_basis"] == SCHEDULE_BASIS


def test_missing_record_is_treated_as_no_declaration():
    for rec in (None, {}, "x", []):
        f = OH.cadence_fields(rec)
        assert f["expected_cadence_hours"] is None
        assert f["expected_cadence_hours_null_reason"] == "source_declared_no_cadence"


@pytest.mark.parametrize("key", ["source_declared_cadence_hours", "declared_cadence_hours"])
@pytest.mark.parametrize("value", [6, 2.5, 24])
def test_source_declared_cadence_is_published_as_expected(key, value):
    f = OH.cadence_fields({key: value})
    assert f["expected_cadence_hours"] == value
    assert f["expected_cadence_basis"] == "source_declared"
    assert f["expected_cadence_declared_by_source"] is True
    assert f["expected_cadence_source_field"] == key
    assert f["expected_cadence_hours_null_reason"] is None
    assert f["check_schedule_cadence_hours"] == 4  # schedule still disclosed, separately


@pytest.mark.parametrize("bad", [0, -4, "4", True, False, [4], {"h": 4}, float("nan"), float("inf")])
def test_invalid_source_declaration_is_null_with_invalid_reason(bad):
    f = OH.cadence_fields({"source_declared_cadence_hours": bad})
    assert f["expected_cadence_hours"] is None
    assert f["expected_cadence_declared_by_source"] is False
    assert f["expected_cadence_hours_null_reason"] == "source_declared_cadence_invalid"


def test_null_declaration_key_counts_as_not_declared():
    f = OH.cadence_fields({"source_declared_cadence_hours": None})
    assert f["expected_cadence_hours"] is None
    assert f["expected_cadence_hours_null_reason"] == "source_declared_no_cadence"


def test_our_schedule_fields_on_a_record_are_never_read_as_a_source_declaration():
    # A record that happens to carry our own schedule values is still not a source declaration.
    f = OH.cadence_fields({"expected_cadence_hours": 4, "expected_cadence_basis": SCHEDULE_BASIS,
                           "check_schedule_cadence_hours": 4})
    assert f["expected_cadence_hours"] is None
    assert f["expected_cadence_hours_null_reason"] == "source_declared_no_cadence"


# ---------------------------------------------------------------- cleared_record (builder / published feed)

def test_cleared_record_publishes_null_expected_cadence_when_source_declares_none():
    pub = OH.cleared_record(_episode())
    _assert_schedule_not_expected(pub)
    assert pub["expected_cadence_hours"] is None
    assert pub["expected_cadence_hours_null_reason"] == "source_declared_no_cadence"
    assert pub["check_schedule_cadence_hours"] == 4
    # P114 fields are unchanged
    assert pub["observed_at"] == "2026-12-10T06:00:00Z" and pub["resolved_at"] == "2026-12-10T10:00:00Z"
    assert pub["cleared_reason_inferred"] is True


def test_cleared_record_uses_source_declaration_from_the_stored_record():
    pub = OH.cleared_record(_episode({"affected_keys": [], "source_declared_cadence_hours": 12}))
    assert pub["expected_cadence_hours"] == 12
    assert pub["expected_cadence_basis"] == "source_declared"


def test_history_block_note_explains_cadence_provenance():
    block = OH.history_block({"episodes": [_episode()]}, None)
    assert "declared by the source" in block["note"]
    assert "check_schedule_cadence_hours" in block["note"]
    for c in block["cleared_provider_outages"]:
        _assert_schedule_not_expected(c)


# ---------------------------------------------------------------- read-side: feeds published before P119

def _pre_p119_block():
    c = OH.cleared_record(_episode())
    for k in list(c):
        if k.startswith("expected_cadence") or k.startswith("check_schedule"):
            del c[k]
    c["expected_cadence_hours"] = 4
    c["expected_cadence_basis"] = SCHEDULE_BASIS
    return {"available": True, "null_reason": None, "cleared_count": 1, "active_tracked_count": 0,
            "cleared_provider_outages": [c],
            "note": "Cleared provider-outage episodes, newest first. detected_at is the record's since / first_failure_at when recorded."}


def test_mcp_view_normalizes_a_pre_p119_feed_block():
    old = _pre_p119_block()
    snapshot = copy.deepcopy(old)
    view = OH.mcp_view(old)
    assert old == snapshot, "mcp_view must not mutate its input"
    c = view["cleared_provider_outages"][0]
    _assert_schedule_not_expected(c)
    assert c["expected_cadence_hours"] is None
    assert c["expected_cadence_hours_null_reason"] == "source_declared_no_cadence"
    assert c["check_schedule_cadence_hours"] == 4
    assert "clearing_feed_rows" not in c
    assert "declared by the source" in view["note"]


def test_mcp_view_is_idempotent_on_a_p119_block():
    block = OH.history_block({"episodes": [_episode()]}, None)
    once = OH.mcp_view(block)
    assert OH.mcp_view(once) == once


def test_mcp_view_unavailable_block_passes_through():
    b = {"available": False, "null_reason": "outage_history_store_missing", "cleared_provider_outages": None}
    assert OH.mcp_view(b) == b


def test_pre_p119_episode_unknown_to_store_assumes_no_source_declaration(monkeypatch):
    monkeypatch.setattr(OH, "load_store", lambda path=None: ({"episodes": []}, None))
    old = _pre_p119_block()
    c = OH.mcp_view(old)["cleared_provider_outages"][0]
    assert c["expected_cadence_hours"] is None
    assert c["expected_cadence_declared_by_source"] is False


def test_read_side_keeps_a_source_declaration_stored_on_the_episode(monkeypatch):
    ep = _episode({"affected_keys": [], "declared_cadence_hours": 6})
    monkeypatch.setattr(OH, "load_store", lambda path=None: ({"episodes": [ep]}, None))
    c = OH.mcp_view(_pre_p119_block())["cleared_provider_outages"][0]
    assert c["expected_cadence_hours"] == 6
    assert c["expected_cadence_basis"] == "source_declared"


# ---------------------------------------------------------------- committed feed and store

def test_committed_feed_history_never_presents_our_schedule_as_expected_cadence():
    block = json.loads(FEED.read_text())["provider_outage_history"]
    store = json.loads(STORE.read_text())
    assert block == OH.history_block(store, None)
    cleared = block["cleared_provider_outages"]
    assert cleared
    for c in cleared:
        _assert_schedule_not_expected(c)
        assert c["check_schedule_cadence_hours"] == 4
        assert c["check_schedule_cadence_basis"] == SCHEDULE_BASIS
        if c["expected_cadence_hours"] is None:
            assert c["expected_cadence_hours_null_reason"] in ("source_declared_no_cadence",
                                                               "source_declared_cadence_invalid")
    # No source declares a cadence today, so every committed episode is null with the no-declaration reason.
    declared_in_store = [e for e in store["episodes"]
                         if any((e.get("last_record") or {}).get(k) is not None for k in OH.SOURCE_DECLARED_CADENCE_KEYS)]
    if not declared_in_store:
        assert all(c["expected_cadence_hours"] is None
                   and c["expected_cadence_hours_null_reason"] == "source_declared_no_cadence" for c in cleared)


def test_no_committed_source_record_declares_a_cadence_today():
    store = json.loads(STORE.read_text())
    keys = set()
    for e in store["episodes"]:
        keys |= set((e.get("last_record") or {}).keys())
    assert not ({"expected_cadence_hours"} | set(OH.SOURCE_DECLARED_CADENCE_KEYS)) & keys


# ---------------------------------------------------------------- MCP tools, full and brief, schema

@pytest.mark.parametrize("name,kw", TOOLS)
def test_mcp_full_mode_history_has_honest_cadence(name, kw):
    h = getattr(_srv(), name)(**kw, mode="full")["provider_outage_history"]
    assert h["available"] is True
    for c in h["cleared_provider_outages"]:
        _assert_schedule_not_expected(c)
        assert "expected_cadence_hours" in c and "check_schedule_cadence_hours" in c


@pytest.mark.parametrize("name,kw", TOOLS)
@pytest.mark.parametrize("mode", ["full", "brief"])
def test_outputs_validate_against_output_schema(name, kw, mode):
    out = getattr(_srv(), name)(**kw, mode=mode)
    schema = contract.output_schema(name)
    jsonschema.Draft202012Validator.check_schema(schema)
    errs = [e.message for e in jsonschema.Draft202012Validator(schema).iter_errors(json.loads(json.dumps(out)))]
    assert errs == [], (name, mode, errs)
    if mode == "brief":
        assert "provider_outage_history" not in out


def test_output_schema_documents_cadence_provenance():
    for name in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost"):
        desc = contract.output_schema(name)["properties"]["provider_outage_history"]["description"]
        assert "declared by the source" in desc and "check_schedule_cadence_hours" in desc


def test_brief_compare_stays_under_2700_bytes():
    from tests.test_p45_marketplace_query import _BRIEF_ALLOWLISTED, _BRIEF_ALLOWLISTED_CAP
    b = _srv().compare_gpu_prices(gpu="A100 SXM", limit=8, mode="brief")
    stripped = json.loads(json.dumps(b))
    for row in stripped.get("results") or []:
        for k in _BRIEF_ALLOWLISTED:
            row.pop(k, None)
    allowlisted = len(json.dumps(b)) - len(json.dumps(stripped))
    assert allowlisted <= _BRIEF_ALLOWLISTED_CAP == 2700


def test_mcp_server_has_no_bare_core_imports():
    for p in (ROOT / "mcp_server").glob("*.py"):
        for line in p.read_text().splitlines():
            assert not line.startswith("from core ") and not line.startswith("from core."), p
            assert not line.startswith("import core"), p
