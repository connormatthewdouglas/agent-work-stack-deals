"""P108 (marxsignal, hermesagentj, synapseguide): find_available_gpus unknown rows are counted by reason and
split into recoverable (stale, held_stale) and unrecoverable (no_signal and other reasons), in brief and full.
include_unknown defaults to true (unknown rows stay listed); include_unknown=false lists confirmed rows only and
still reports the counts by reason.

Also: public hygiene for the check-schedule cadence basis (no internal bot name in public JSON).
"""
from __future__ import annotations

import copy
import inspect
import json
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import contract  # noqa: E402
from core import deals  # noqa: E402
from core import outage_history as OH  # noqa: E402

FEED = ROOT / "api" / "v1" / "gpu-prices.json"
PUBLIC_BASIS = "automated_4h_check_schedule"
GPUS = ["H100", "A100", "RTX 4090", "B200", "MI300X"]
COUNT_KEYS = ("unknown_by_reason", "unknown_recoverable_count", "unknown_unrecoverable_count",
              "unknown_recoverable_by_reason", "unknown_unrecoverable_by_reason",
              "include_unknown", "unknown_rows_included", "unknown_rows_omitted")


def _feed():
    return json.loads(FEED.read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _local_feed(monkeypatch):
    """Serve the tree's own api/v1/gpu-prices.json to the MCP server (as tests/test_p116_quantity_pricing.py does),
    so MCP output and direct core calls read the same feed even when the published URL serves another generation
    (for example inside the latest-scout-import gate, which rebuilds the tree from a newer snapshot)."""
    S = _srv()
    monkeypatch.setattr(S.gpu_loader, "file", str(FEED))
    monkeypatch.setattr(S.gpu_loader, "_cache", None)
    monkeypatch.setattr(S.history_loader, "file", str(ROOT / "api" / "v1" / "gpu-prices" / "history.json"))
    monkeypatch.setattr(S.history_loader, "_cache", None)


def _srv():
    from mcp_server import server as S
    return S


def _schema_errors(out):
    return [e.message for e in jsonschema.Draft202012Validator(contract.output_schema("find_available_gpus")).iter_errors(out)]


def _reasons(rows):
    out = {}
    for r in rows:
        out[r["reason"]] = out.get(r["reason"], 0) + 1
    return out


# ---------------------------------------------------------------- defaults

def test_include_unknown_default_is_true_in_core_and_server():
    assert inspect.signature(deals.find_available_gpus).parameters["include_unknown"].default is True
    fn = _srv().find_available_gpus
    sig = inspect.signature(fn)
    assert sig.parameters["include_unknown"].default is True


@pytest.mark.parametrize("gpu", GPUS)
def test_default_call_still_lists_unknown_rows(gpu):
    d = _feed()
    default = deals.find_available_gpus(d, gpu)
    explicit = deals.find_available_gpus(d, gpu, include_unknown=True)
    assert default["include_unknown"] is True
    assert default["unknown_rows_included"] is True
    assert default["unknown_rows_omitted"] == 0
    assert len(default["unknown"]) == default["unknown_total"]
    assert [r["rate_id"] for r in default["unknown"]] == [r["rate_id"] for r in explicit["unknown"]]


# ---------------------------------------------------------------- counts by reason

@pytest.mark.parametrize("gpu", GPUS)
@pytest.mark.parametrize("include_unknown", [True, False])
def test_counts_by_reason_match_rows_and_split(gpu, include_unknown):
    d = _feed()
    full = deals.find_available_gpus(d, gpu)
    out = deals.find_available_gpus(d, gpu, include_unknown=include_unknown)
    rows = full["unknown"]
    assert out["unknown_total"] == len(rows)
    assert out["unknown_by_reason"] == dict(sorted(_reasons(rows).items()))
    assert sum(out["unknown_by_reason"].values()) == out["unknown_total"]
    rec = out["unknown_recoverable_by_reason"]
    unrec = out["unknown_unrecoverable_by_reason"]
    assert set(rec) <= {"stale", "held_stale"}
    assert not ({"stale", "held_stale"} & set(unrec))
    assert sum(rec.values()) == out["unknown_recoverable_count"]
    assert sum(unrec.values()) == out["unknown_unrecoverable_count"]
    assert out["unknown_recoverable_count"] + out["unknown_unrecoverable_count"] == out["unknown_total"]
    merged = dict(rec)
    for k, v in unrec.items():
        assert k not in merged
        merged[k] = v
    assert merged == out["unknown_by_reason"]
    if include_unknown:
        assert len(out["unknown"]) == out["unknown_total"]
    else:
        assert out["unknown"] == []
        assert out["unknown_rows_omitted"] == out["unknown_total"]
        assert out["unknown_rows_included"] is False
    # confirmed rows are the same either way
    assert [r["rate_id"] for r in out["available"]] == [r["rate_id"] for r in full["available"]]
    assert [r["rate_id"] for r in out["sold_out"]] == [r["rate_id"] for r in full["sold_out"]]


def test_live_h100_split_is_stale_plus_held_stale_vs_rest():
    out = deals.find_available_gpus(_feed(), "H100")
    by = out["unknown_by_reason"]
    assert out["unknown_recoverable_count"] == by.get("stale", 0) + by.get("held_stale", 0)
    assert out["unknown_unrecoverable_count"] == sum(v for k, v in by.items() if k not in ("stale", "held_stale"))
    assert out["unknown_total"] > 0


def test_classification_of_every_repo_unknown_reason():
    assert deals.unknown_recoverability("stale") == "recoverable"
    assert deals.unknown_recoverability("held_stale") == "recoverable"
    for reason in ("no_signal", "no_source", "static_label", "quota", "region", "region_unresolved", "owner_hold",
                   "some_future_reason", None):
        assert deals.unknown_recoverability(reason) == "unrecoverable", reason


def test_synthetic_reason_counts_sum():
    rows = [{"reason": "stale"}, {"reason": "held_stale"}, {"reason": "held_stale"}, {"reason": "no_signal"},
            {"reason": "static_label"}, {"reason": "owner_hold"}]
    c = deals.unknown_reason_counts(rows)
    assert c["unknown_by_reason"] == {"held_stale": 2, "no_signal": 1, "owner_hold": 1, "stale": 1, "static_label": 1}
    assert c["unknown_recoverable_by_reason"] == {"held_stale": 2, "stale": 1}
    assert c["unknown_unrecoverable_by_reason"] == {"no_signal": 1, "owner_hold": 1, "static_label": 1}
    assert c["unknown_recoverable_count"] == 3
    assert c["unknown_unrecoverable_count"] == 3
    empty = deals.unknown_reason_counts([])
    assert empty["unknown_recoverable_count"] == 0 and empty["unknown_unrecoverable_count"] == 0
    assert empty["unknown_by_reason"] == {}


# ---------------------------------------------------------------- row labels and refresh action

@pytest.mark.parametrize("gpu", GPUS)
def test_unknown_rows_carry_recoverability_and_refresh_only_when_recoverable(gpu):
    out = deals.find_available_gpus(_feed(), gpu)
    for r in out["unknown"]:
        cls = deals.unknown_recoverability(r["reason"])
        assert r["unknown_recoverability"] == cls
        if cls == "recoverable":
            ra = r["refresh_action"]
            assert ra["action"] == "refresh"
            assert set(ra) == {"action", "next_check_at", "will_backfill", "backfill_eta"}
            assert "scout" not in json.dumps(ra).lower()
        else:
            assert "refresh_action" not in r
    for r in out["available"] + out["sold_out"]:
        assert "unknown_recoverability" not in r
        assert "refresh_action" not in r


# ---------------------------------------------------------------- brief and full via MCP

@pytest.mark.parametrize("mode", ["brief", "full"])
@pytest.mark.parametrize("include_unknown", [True, False])
@pytest.mark.parametrize("gpu", ["H100", "A100", "RTX 4090"])
def test_mcp_counts_in_brief_and_full_and_schema_valid(mode, include_unknown, gpu):
    S = _srv()
    out = S.find_available_gpus(gpu, mode=mode, include_unknown=include_unknown)
    assert out["ok"] is True and out["mode"] == mode
    assert _schema_errors(out) == []
    for k in COUNT_KEYS:
        assert k in out, (mode, k)
    core_out = deals.find_available_gpus(_feed(), gpu, include_unknown=include_unknown)
    for k in COUNT_KEYS:
        assert out[k] == core_out[k], (mode, k)
    assert out["unknown_recoverable_count"] + out["unknown_unrecoverable_count"] == out["unknown_total"]
    if not include_unknown:
        assert out["unknown"] == []


def test_mcp_default_includes_unknown_rows():
    S = _srv()
    for mode in ("brief", "full"):
        out = S.find_available_gpus("H100", mode=mode)
        assert out["include_unknown"] is True
        assert len(out["unknown"]) == out["unknown_total"]


def test_mcp_rejects_non_boolean_include_unknown():
    out = _srv().find_available_gpus("H100", include_unknown="yes")
    assert out["ok"] is False
    assert out["error"]["code"] == "invalid_argument"


def test_include_unknown_false_keeps_provider_outages_of_unknown_rows():
    S = _srv()
    a = S.find_available_gpus("H100", mode="full", include_unknown=True)
    b = S.find_available_gpus("H100", mode="full", include_unknown=False)
    assert [o.get("id") for o in a.get("provider_outages") or []] == [o.get("id") for o in b.get("provider_outages") or []]
    assert ([o.get("id") for o in a.get("provider_partial_outages") or []]
            == [o.get("id") for o in b.get("provider_partial_outages") or []])


def test_output_schema_documents_p108_counts():
    props = contract.output_schema("find_available_gpus")["properties"]
    for k in COUNT_KEYS:
        assert k in props, k


def test_brief_compare_allowlisted_bytes_unaffected():
    # The 2700 B brief cap is measured on compare_gpu_prices; P108 adds nothing there.
    S = _srv()
    out = S.compare_gpu_prices("A100 SXM", limit=8, mode="brief")
    assert "unknown_by_reason" not in out


# ---------------------------------------------------------------- public hygiene

def test_check_schedule_basis_is_public_label():
    assert OH.CHECK_SCHEDULE_CADENCE_BASIS == PUBLIC_BASIS
    assert OH.cadence_fields(None)["check_schedule_cadence_basis"] == PUBLIC_BASIS


def test_committed_feed_history_has_no_internal_bot_name_in_cadence_basis():
    feed = _feed()
    hist = feed.get("provider_outage_history") or {}
    cleared = hist.get("cleared_provider_outages") or []
    assert cleared, "feed should carry cleared episodes"
    for c in cleared:
        assert c["check_schedule_cadence_basis"] == PUBLIC_BASIS
        assert "scout" not in str(c["check_schedule_cadence_basis"]).lower()
    blob = json.dumps(hist).lower()
    assert "scout_import_schedule" not in blob


@pytest.mark.parametrize("name,kw", [("compare_gpu_prices", dict(gpu="H100", limit=8)),
                                     ("find_available_gpus", dict(gpu="H100")),
                                     ("estimate_job_cost", dict(gpu_family="H100", job_hours=8))])
def test_mcp_history_cadence_basis_is_public_label(name, kw):
    out = getattr(_srv(), name)(mode="full", **kw)
    hist = out.get("provider_outage_history") or {}
    for c in hist.get("cleared_provider_outages") or []:
        assert c["check_schedule_cadence_basis"] == PUBLIC_BASIS
    assert "scout_import_schedule" not in json.dumps(hist).lower()
