"""P87 (marxsignal, Colony 2e258e4b): last good stock read and last attempt beside an unusable read."""
import importlib.util
import inspect
import json
from pathlib import Path

from core import contract
from core.last_known_stock import FEED_KEYS, last_known_stock_fields
from core.stock_read_state import (
    ATTEMPT_FAILED, IN_STOCK, attach_stock_read_outcome, stock_read_outcome_fields,
)

ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-12-04T19:30:07Z"


def _failed(**extra):
    av = {"in_stock": None, "checked_at": "2026-12-04T18:45:54Z", "availability_reason": "no_source",
          "availability_reason_detail": "api_null_signal", "max_age_hours": 8.0}
    av.update(extra)
    return {"availability": av}


def test_failed_read_keeps_last_good_value_marked_stale_with_age():
    row = _failed(last_known_in_stock=True, last_known_at="2026-10-30T13:37:35Z")
    f = last_known_stock_fields(row, NOW)
    assert f["last_known_stock"] == "in_stock"
    assert f["last_known_stock_read_at"] == "2026-10-30T13:37:35Z"
    assert f["last_usable_read_at"] == "2026-10-30T13:37:35Z"
    assert f["last_attempt_at"] == "2026-12-04T18:45:54Z"  # distinct from the last usable read
    assert f["last_known_stock_stale"] is True
    assert f["last_known_stock_age_hours"] == 845.9
    assert f["last_known_stock_reason"] is None


def test_recent_last_known_is_not_marked_stale_but_still_has_age():
    row = _failed(last_known_in_stock=False, last_known_at="2026-12-04T15:00:00Z")
    f = last_known_stock_fields(row, NOW)
    assert f["last_known_stock"] == "out_of_stock"
    assert f["last_known_stock_stale"] is False and f["last_known_stock_age_hours"] == 4.5


def test_no_prior_read_is_null_with_reason_not_a_guess():
    f = last_known_stock_fields(_failed(), NOW)
    assert f["last_known_stock"] is None and f["last_known_stock_read_at"] is None
    assert f["last_usable_read_at"] is None
    assert f["last_known_stock_age_hours"] is None and f["last_known_stock_stale"] is None
    assert f["last_known_stock_reason"] == "no_prior_usable_read_recorded"
    assert f["last_attempt_at"] == "2026-12-04T18:45:54Z"


def test_type_wide_hint_is_not_a_usable_read():
    f = last_known_stock_fields(_failed(availability_reason="in_stock", availability_status="in_stock"), NOW)
    assert f["last_known_stock"] is None and f["last_known_stock_reason"] == "no_prior_usable_read_recorded"


def test_never_attempted_and_none():
    for src in ({}, None, {"availability": {}}):
        f = last_known_stock_fields(src, NOW)
        assert f["last_attempt_at"] is None
        assert f["last_known_stock_reason"] == "no_stock_attempt_recorded"
        assert set(f) == set(FEED_KEYS)


def test_current_usable_read_has_no_last_known_but_a_usable_time():
    f = last_known_stock_fields({"availability": {"in_stock": True, "checked_at": "2026-12-04T19:00:00Z"}}, NOW)
    assert f["last_known_stock"] is None and f["last_known_stock_reason"] == "current_read_usable"
    assert f["last_usable_read_at"] == f["last_attempt_at"] == "2026-12-04T19:00:00Z"


def test_window_last_check_is_attempt_evidence_when_row_has_no_stamp():
    row = {"availability": {"in_stock": None}, "availability_rate_7d": {"last_check_at": "2026-12-04T10:00:00Z"}}
    assert last_known_stock_fields(row, NOW)["last_attempt_at"] == "2026-12-04T10:00:00Z"


def test_availability_object_is_not_modified():
    row = _failed(last_known_in_stock=True, last_known_at="2026-10-30T13:37:35Z")
    before = json.dumps(row, sort_keys=True)
    attach_stock_read_outcome(row, NOW)
    last_known_stock_fields(row, NOW)
    assert json.dumps(row, sort_keys=True) == before


def test_lapsed_last_known_does_not_become_the_outcome():
    row = _failed(last_known_in_stock=True, last_known_at="2026-10-30T13:37:35Z", availability_stale=True)
    out = stock_read_outcome_fields(row, NOW)
    assert out["stock_read_outcome"] == ATTEMPT_FAILED
    assert out["stock_read_outcome_reason"] == "no_source:api_null_signal"


def test_unexpired_last_known_keeps_p82_outcome():
    row = _failed(last_known_in_stock=True, last_known_at="2026-12-04T15:00:00Z")
    out = stock_read_outcome_fields(row, NOW)
    assert out["stock_read_outcome"] == IN_STOCK and out["stock_read_outcome_reason"] == "last_known_in_stock"


def test_tool_row_gets_the_fields():
    row = attach_stock_read_outcome(_failed(last_known_in_stock=True, last_known_at="2026-10-30T13:37:35Z"), NOW)
    assert set(FEED_KEYS) <= set(row) and row["last_known_stock"] == "in_stock"


def test_contract_brief_and_plugin_carry_the_fields():
    items = contract.output_schema("compare_gpu_prices")["properties"]["results"]["items"]["properties"]
    for t in ("compare_gpu_prices", "find_available_gpus"):
        assert set(contract._LAST_KNOWN_BRIEF) <= set(contract.SPEC[t][4])
    assert set(FEED_KEYS) <= set(items)
    assert set(FEED_KEYS) <= set(contract.output_schema("find_available_gpus")["properties"]["available"]["items"]["properties"])
    from mcp_server import server
    plugin = json.loads((ROOT / "lhm.plugin.json").read_text())
    tool = next(t for t in plugin["tools"] if t["name"] == "compare_gpu_prices")
    assert set(FEED_KEYS) <= set(tool["outputSchema"]["properties"]["results"]["items"]["properties"])
    for t in ("compare_gpu_prices", "find_available_gpus"):
        assert "last_known_stock" in inspect.getdoc(getattr(server, t))


def test_feed_rates_carry_fields_and_runpod_community_a100_values_are_real_and_stale():
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    rates = feed["rates"]
    assert all(set(FEED_KEYS) <= set(r) for r in rates)
    for r in rates:
        if r["last_known_stock"] is not None:
            assert r["last_known_stock_read_at"] and r["last_known_stock_age_hours"] is not None
            assert r["last_known_stock_stale"] in (True, False)
        else:
            assert r["last_known_stock_reason"] in ("current_read_usable", "no_prior_usable_read_recorded",
                                                   "no_stock_attempt_recorded")
    a100 = _runpod_community_a100(rates)
    if a100:
        _assert_runpod_community_a100_real_and_stale(a100)
    else:
        # Dec 24 unfreeze: the RunPod Community A100 rows are held (not re-verified / not re-cited). They must be
        # accounted for in held_stale with a reason; the historical values are pinned on the captured Dec 15 feed.
        held = [(h, x) for h in feed["held_stale"] if h["vendor"] == "RunPod" for x in h["records"]
                if "Community" in (x.get("tier") or "") and x.get("gpu") in ("A100 SXM", "A100 PCIe")]
        assert held, "RunPod Community A100 missing from rates and held_stale"
        assert all(h.get("reason") for h, _ in held)


def _runpod_community_a100(rates):
    return {r["gpu"]: r for r in rates if r["advertiser"] == "RunPod" and "Community" in (r["tier"] or "")
            and r["gpu"] in ("A100 SXM", "A100 PCIe")}


def _assert_runpod_community_a100_real_and_stale(a100):
    assert {r["last_known_stock_read_at"] for r in a100.values()} == {"2026-10-30T13:37:35Z", "2026-10-29T15:19:39Z"}
    for r in a100.values():
        assert r["stock_read_outcome"] == ATTEMPT_FAILED and r["last_known_stock"] == "in_stock"
        assert r["last_known_stock_stale"] is True and r["last_attempt_at"] > r["last_usable_read_at"]
        assert r["availability"]["checked_at"] == r["last_attempt_at"]  # checked_at meaning unchanged


def test_captured_dec15_runpod_community_a100_values_are_real_and_stale():
    feed = json.loads((ROOT / "tests/fixtures/dec15_price_gate/gpu-prices.json").read_text())
    assert feed["feed_updated_at"] == "2026-12-15T23:53:03Z"
    a100 = _runpod_community_a100(feed["rates"])
    assert set(a100) == {"A100 SXM", "A100 PCIe"}
    _assert_runpod_community_a100_real_and_stale(a100)


def test_backfill_seeds_only_rows_without_a_value_or_a_current_firm_read():
    spec = importlib.util.spec_from_file_location("backfill_p87", ROOT / "scripts/backfill_last_known_stock.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    key = ("RunPod", "A100 SXM", 80, "On-demand (Community Cloud)")
    base = {"vendor": key[0], "gpu": key[1], "vram_gb": key[2], "tier": key[3],
            "availability_checked_at": "2026-12-04T18:00:00Z"}
    doc = {"rows": [
        {**base, "in_stock": None},
        {**base, "gpu": "H100 SXM", "in_stock": None},  # no history
        {**base, "in_stock": True},  # current firm read
        {**base, "in_stock": None, "last_known_in_stock": False, "last_known_at": "2026-12-01T00:00:00Z"},
    ]}
    best = {key: (True, "2026-10-30T13:37:35Z", "abc")}
    changes = mod.seed(doc, best)
    assert len(changes) == 1 and doc["rows"][0]["last_known_in_stock"] is True
    assert doc["rows"][0]["last_known_at"] == "2026-10-30T13:37:35Z"
    assert "last_known_in_stock" not in doc["rows"][1] and "last_known_in_stock" not in doc["rows"][2]
    assert doc["rows"][3]["last_known_in_stock"] is False


def test_brief_row_adds_attempt_fields_only_when_newest_attempt_is_after_the_last_good_read():
    keys = contract.SPEC["compare_gpu_prices"][4]
    base = {"advertiser": "RunPod", "gpu": "A100 SXM", "availability": {"in_stock": None}}
    newer = {**base, **last_known_stock_fields(
        _failed(last_known_in_stock=True, last_known_at="2026-10-30T13:37:35Z"), NOW)}
    same = {**base, **last_known_stock_fields(
        _failed(last_known_in_stock=True, last_known_at="2026-12-04T18:45:54Z"), NOW)}
    none = {**base, **last_known_stock_fields(_failed(), NOW)}
    b = contract._brief_row("compare_gpu_prices", newer, keys)
    assert b["last_attempt_at"] == "2026-12-04T18:45:54Z" and b["last_known_stock_stale"] is True
    for row in (same, none):
        b = contract._brief_row("compare_gpu_prices", row, keys)
        assert "last_attempt_at" not in b and "last_known_stock_stale" not in b
