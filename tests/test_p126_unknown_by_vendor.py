"""P126: find_available_gpus publishes unknown_by_vendor, a per-advertiser roll-up of the unknown bucket.

Self-contained deterministic feed (fixed clock), so no assertion depends on live feed counts.
"""
from __future__ import annotations

import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import compact_response  # noqa: E402
from core import contract  # noqa: E402
from core import deals  # noqa: E402
from core.gpu_availability import expires_at  # noqa: E402

NOW = datetime(2026, 11, 23, 18, 0, 0, tzinfo=timezone.utc)
FRESH = "2026-11-23T17:00:00Z"
FRESHER = "2026-11-23T17:30:00Z"
STALE_8H = "2026-11-23T09:00:00Z"
SHORT_CHECKED = "2026-11-23T17:30:00Z"
SHORT_EXPIRES = "2026-11-23T17:45:00Z"
HELD_PRICE_STAMP = "2026-11-23T12:00:00Z"

ENTRY_KEYS = {
    "advertiser", "count", "by_reason", "by_read_state", "by_recoverability",
    "probe_attempted_at", "probe_attempted_at_basis", "probe_attempted_at_null_reason",
    "by_answer_class", "by_stock_read_outcome", "stale_after", "stale_after_null_reason",
    "rows_with_stock_check_at", "rows_with_availability_expires_at",
}


def _av(in_stock, checked, expires=None, **kw):
    av = {"in_stock": in_stock, "checked_at": checked, "origin": "scout",
          "availability_expires_at": expires or expires_at(checked)}
    av.update(kw)
    return av


def _row(vendor, gpu="H100", price=2.0, av=None, tier="On-demand", **kw):
    r = {
        "advertiser": vendor, "vendor": vendor, "gpu": gpu, "tier": tier,
        "vram_gb": 80, "gpu_count": 1, "min_gpus": 1,
        "hourly_equiv_usd": price, "hourly_usd": price, "billing_unit": "hourly",
        "source_url": "https://example.test/" + vendor.lower().replace(" ", "-"),
        "verified_at": (av or {}).get("checked_at"),
        "checked_at": (av or {}).get("checked_at"),
        "availability": av or {},
    }
    r.update(kw)
    return r


def _held(vendor, gpu="H100", checked=HELD_PRICE_STAMP):
    return {"vendor": vendor, "source_url": "https://example.test/held", "checked_at": checked,
            "reason": "held", "records": [{"gpu": gpu, "vram_gb": 80, "hourly_usd": 2.5, "tier": "On-demand"}]}


def _feed(rates, held=None):
    return {"rates": rates, "held_stale": held or [],
            "availability_collected_at": "2026-11-23T12:53:11Z",
            "feed_updated_at": "2026-11-23T12:54:52Z"}


def fixture_feed():
    """Mixed vendors:
    - Mixed Co: one never-read held row (price stamp only) + one lapsed stale read
    - Acme: one lapsed stale read (older)
    - Delta: one lapsed short claim
    - Gamma: never read
    - zeta: never read (lower-case name sorts case-insensitively)
    - Beta: fresh in stock (moves to unknown only under a caller cutoff) + fresh sold out
    """
    rates = [
        _row("Mixed Co", av=_av(True, STALE_8H), price=2.1),
        _row("Acme", av=_av(True, STALE_8H)),
        _row("Delta", av=_av(True, SHORT_CHECKED, SHORT_EXPIRES)),
        _row("Gamma"),
        _row("zeta"),
        _row("Beta", av=_av(True, FRESH), price=3.0),
        _row("Beta", av=_av(False, FRESH), tier="On-demand 2"),
    ]
    return _feed(rates, [_held("Mixed Co")])


def _find(data=None, **kw):
    return deals.find_available_gpus(copy.deepcopy(data or fixture_feed()), "H100", now=NOW, **kw)


def _full_unknown(data=None, **kw):
    kw.pop("include_unknown", None)
    return _find(data, include_unknown=True, **kw)["unknown"]


def _by_adv(roll):
    return {e["advertiser"]: e for e in roll}


def assert_invariants(out, rows):
    roll = out["unknown_by_vendor"]
    assert isinstance(roll, list)
    # 1
    assert sum(e["count"] for e in roll) == out["unknown_total"] == len(rows)
    # 2
    agg: dict = {}
    for e in roll:
        for k, v in e["by_reason"].items():
            agg[k] = agg.get(k, 0) + v
    assert dict(sorted(agg.items())) == out["unknown_by_reason"]
    # 3
    for e in roll:
        assert set(e) == ENTRY_KEYS
        for k in ("by_reason", "by_read_state", "by_answer_class", "by_recoverability", "by_stock_read_outcome"):
            assert sum(e[k].values()) == e["count"], (e["advertiser"], k)
    names = [e["advertiser"] for e in roll]
    assert names == sorted(names, key=lambda s: (s or "").lower())
    # 5 / 6 / 7: timestamps copied from row stock_check_at / availability_expires_at only
    for e in roll:
        mine = [x for x in rows if (x.get("advertiser") or x.get("vendor")) == e["advertiser"]]
        assert len(mine) == e["count"]
        checks = [x["stock_check_at"] for x in mine if x.get("stock_check_at")]
        if checks:
            newest = max(checks, key=lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")))
            assert e["probe_attempted_at"] == newest
            assert e["probe_attempted_at_null_reason"] is None
            src = [x for x in mine if x.get("stock_check_at") == newest][0]
            assert e["probe_attempted_at_basis"] == src.get("stock_check_at_basis")
        else:
            assert e["probe_attempted_at"] is None
            assert e["probe_attempted_at_basis"] is None
            assert e["probe_attempted_at_null_reason"] in ("never_checked", "no_attempt_time_recorded")
        assert e["rows_with_stock_check_at"] == len(checks)
        exps = [x["availability_expires_at"] for x in mine if x.get("availability_expires_at")]
        if exps:
            assert e["stale_after"] == min(exps, key=lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")))
            assert e["stale_after_null_reason"] is None
        else:
            assert e["stale_after"] is None
            assert e["stale_after_null_reason"] == (
                "never_read" if all(x.get("stock_read_state") == "never_read" for x in mine) else "no_expiry_recorded")
        assert e["rows_with_availability_expires_at"] == len(exps)
        # never the P73 crashed-probe stamp
        crash = {x.get("probe_attempted_at") for x in mine if x.get("probe_attempted_at")}
        if e["probe_attempted_at"] is not None and e["probe_attempted_at"] not in checks:
            assert e["probe_attempted_at"] not in crash


# ---------------------------------------------------------------- core roll-up

def test_fixture_has_expected_unknown_buckets():
    out = _find()
    assert out["unknown_by_reason"] == {"held_stale": 1, "no_signal": 2, "stale": 3}
    assert out["unknown_total"] == 6


def test_invariants_on_deterministic_fixture():
    out = _find()
    assert_invariants(out, out["unknown"])
    assert [e["advertiser"] for e in out["unknown_by_vendor"]] == ["Acme", "Delta", "Gamma", "Mixed Co", "zeta"]


def test_mixed_vendor_newest_check_and_earliest_expiry():
    out = _find()
    m = _by_adv(out["unknown_by_vendor"])["Mixed Co"]
    assert m["count"] == 2
    assert m["by_reason"] == {"held_stale": 1, "stale": 1}
    assert m["by_read_state"] == {"never_read": 1, "read_expired": 1}
    assert m["probe_attempted_at"] == STALE_8H
    assert m["stale_after"] == expires_at(STALE_8H)
    assert m["rows_with_stock_check_at"] == 1
    assert m["rows_with_availability_expires_at"] == 1


def test_never_read_vendor_null_with_explicit_reasons():
    g = _by_adv(_find()["unknown_by_vendor"])["Gamma"]
    assert g["probe_attempted_at"] is None
    assert g["probe_attempted_at_null_reason"] == "never_checked"
    assert g["stale_after"] is None
    assert g["stale_after_null_reason"] == "never_read"


def test_held_stale_price_stamp_never_becomes_probe_attempted_at():
    rows = _full_unknown()
    held = [x for x in rows if x["reason"] == "held_stale"]
    assert held and held[0]["checked_at"] == HELD_PRICE_STAMP and held[0].get("stock_check_at") is None
    only_held = deals.unknown_by_vendor(held)
    assert only_held[0]["probe_attempted_at"] is None
    assert only_held[0]["probe_attempted_at_null_reason"] == "never_checked"
    assert HELD_PRICE_STAMP not in json.dumps(only_held)


def test_crash_only_probe_attempted_at_is_never_used():
    rows = [
        {"advertiser": "Crash Co", "reason": "no_signal", "stock_read_state": "never_read",
         "stock_check_at": None, "stock_check_at_null_reason": "never_checked",
         "probe_attempted_at": "2026-11-23T17:59:00Z", "checked_at": "2026-11-23T17:58:00Z"},
    ]
    e = deals.unknown_by_vendor(rows)[0]
    assert e["probe_attempted_at"] is None
    assert e["probe_attempted_at_null_reason"] == "never_checked"


def test_newest_stock_check_chosen_across_rows_and_basis_follows_it():
    rows = [
        {"advertiser": "V", "reason": "stale", "stock_read_state": "read_expired", "stock_check_at": "2026-11-20T00:00:00Z",
         "stock_check_at_basis": "stock_checked_at", "availability_expires_at": "2026-11-20T08:00:00Z"},
        {"advertiser": "V", "reason": "stale", "stock_read_state": "read_expired", "stock_check_at": "2026-11-22T00:00:00+00:00",
         "stock_check_at_basis": "collector_attempted_at", "availability_expires_at": "2026-11-19T08:00:00Z"},
        {"advertiser": "V", "reason": "held_stale", "stock_read_state": "never_read", "stock_check_at": None,
         "checked_at": "2026-11-23T17:00:00Z"},
    ]
    e = deals.unknown_by_vendor(rows)[0]
    assert e["probe_attempted_at"] == "2026-11-22T00:00:00+00:00"
    assert e["probe_attempted_at_basis"] == "collector_attempted_at"
    assert e["stale_after"] == "2026-11-19T08:00:00Z"
    assert e["rows_with_stock_check_at"] == 2


def test_read_rows_without_expiry_report_no_expiry_recorded():
    rows = [{"advertiser": "V", "reason": "caller_cutoff", "stock_read_state": "read", "stock_check_at": FRESH,
             "availability_expires_at": None}]
    e = deals.unknown_by_vendor(rows)[0]
    assert e["stale_after"] is None and e["stale_after_null_reason"] == "no_expiry_recorded"


def test_null_stock_check_with_other_reason_reports_no_attempt_time_recorded():
    rows = [{"advertiser": "V", "reason": "no_signal", "stock_read_state": "read_expired", "stock_check_at": None,
             "stock_check_at_null_reason": "receipt_not_recorded", "availability_expires_at": None}]
    e = deals.unknown_by_vendor(rows)[0]
    assert e["probe_attempted_at"] is None and e["probe_attempted_at_null_reason"] == "no_attempt_time_recorded"
    assert e["stale_after_null_reason"] == "no_expiry_recorded"


def test_empty_unknown_gives_empty_rollup():
    data = _feed([_row("Beta", av=_av(True, FRESH))])
    out = _find(data)
    assert out["unknown_total"] == 0
    assert out["unknown_by_vendor"] == []
    assert deals.unknown_by_vendor([]) == []


# ---------------------------------------------------------------- include_unknown, cutoff


def test_identical_with_include_unknown_false():
    a = _find(include_unknown=True)
    b = _find(include_unknown=False)
    assert b["unknown"] == [] and b["unknown_rows_omitted"] == a["unknown_total"]
    assert b["unknown_by_vendor"] == a["unknown_by_vendor"]
    assert_invariants(b, a["unknown"])


def test_caller_cutoff_rows_are_included_in_rollup():
    base = _find()
    cut = _find(max_stock_age_hours=0.25)
    assert cut["unknown_by_reason"].get("caller_cutoff") == 1
    assert cut["unknown_total"] == base["unknown_total"] + 1
    assert_invariants(cut, cut["unknown"])
    beta = _by_adv(cut["unknown_by_vendor"])["Beta"]
    assert beta["by_reason"] == {"caller_cutoff": 1}
    assert beta["by_read_state"] == {"read": 1}
    assert beta["probe_attempted_at"] == FRESH
    cut_false = _find(max_stock_age_hours=0.25, include_unknown=False)
    assert cut_false["unknown_by_vendor"] == cut["unknown_by_vendor"]


# ---------------------------------------------------------------- MCP brief / full / compact

def _srv():
    from mcp_server import server as S
    return S


FEED_FILE = ROOT / "api" / "v1" / "gpu-prices.json"


@pytest.fixture(autouse=True)
def _local_feed(monkeypatch):
    """Serve this tree's own api/v1 files to the MCP server, so server output and direct core calls read the same feed."""
    S = _srv()
    monkeypatch.setattr(S.gpu_loader, "file", str(FEED_FILE))
    monkeypatch.setattr(S.gpu_loader, "_cache", None)
    monkeypatch.setattr(S.history_loader, "file", str(ROOT / "api" / "v1" / "gpu-prices" / "history.json"))
    monkeypatch.setattr(S.history_loader, "_cache", None)


def _valid(out):
    return [e.message for e in jsonschema.Draft202012Validator(
        contract.output_schema("find_available_gpus")).iter_errors(out)]


def test_brief_keys_and_compact_top_list_unknown_by_vendor():
    assert "unknown_by_vendor" in contract.P108_BRIEF_KEYS
    assert "unknown_by_vendor" in compact_response._FIND_TOP


MODES = ("brief", "full")
COMPACT_ENTRY = ("advertiser", "count", "by_reason", "probe_attempted_at",
                 "probe_attempted_at_null_reason", "stale_after", "stale_after_null_reason")


def _repo_rows(gpu, **kw):
    return deals.find_available_gpus(json.loads(FEED_FILE.read_text(encoding="utf-8")), gpu, include_unknown=True, **kw)


@pytest.mark.parametrize("gpu", ["H100", "RTX 4090"])
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("include_unknown", [True, False])
def test_server_preserves_rollup_in_every_view(gpu, mode, compact, include_unknown):
    S = _srv()
    out = S.find_available_gpus(gpu, mode=mode, compact=compact, include_unknown=include_unknown)
    assert out.get("ok") is True
    full = _repo_rows(gpu)
    assert "unknown_by_vendor" in out
    if compact:
        # compact keeps every vendor with count, by_reason and the times plus their null reasons
        expect = [{k: e[k] for k in COMPACT_ENTRY} for e in full["unknown_by_vendor"]]
        assert out["unknown_by_vendor"] == expect
        assert sum(e["count"] for e in out["unknown_by_vendor"]) == full["unknown_total"]
        agg: dict = {}
        for e in out["unknown_by_vendor"]:
            for k, v in e["by_reason"].items():
                agg[k] = agg.get(k, 0) + v
        assert dict(sorted(agg.items())) == full["unknown_by_reason"]
        for e in out["unknown_by_vendor"]:
            assert set(e) <= set(COMPACT_ENTRY)
            assert (e["probe_attempted_at"] is None) == (e["probe_attempted_at_null_reason"] is not None)
            assert (e["stale_after"] is None) == (e["stale_after_null_reason"] is not None)
        if full["unknown_by_vendor"]:
            assert "unknown_by_vendor_fields" in out["compact_omitted"]
    else:
        assert out["unknown_by_vendor"] == full["unknown_by_vendor"]
        assert_invariants({**out, "unknown_total": full["unknown_total"],
                           "unknown_by_reason": full["unknown_by_reason"]}, full["unknown"])
        for e in out["unknown_by_vendor"]:
            assert "tracked_url" not in e
    if not compact:
        assert _valid(out) == []


def test_server_rollup_follows_caller_cutoff():
    S = _srv()
    full = _repo_rows("H100", max_stock_age_hours=0.5)
    for mode in MODES:
        out = S.find_available_gpus("H100", mode=mode, include_unknown=False, max_stock_age_hours=0.5)
        assert out["unknown_by_vendor"] == full["unknown_by_vendor"]
        assert_invariants(full, full["unknown"])


def test_tool_description_documents_rollup():
    doc = _srv().find_available_gpus.__doc__ or ""
    assert "unknown_by_vendor" in doc


# ---------------------------------------------------------------- mutation checks
# Each mutant is a plausible regression. The checks above must reject it.

def _checks_pass() -> bool:
    try:
        out = _find()
        assert_invariants(out, out["unknown"])
        b = _find(include_unknown=False)
        assert b["unknown_by_vendor"] == out["unknown_by_vendor"]
        cut = _find(max_stock_age_hours=0.25)
        assert_invariants(cut, cut["unknown"])
        held = [x for x in out["unknown"] if x["reason"] == "held_stale"]
        assert deals.unknown_by_vendor(held)[0]["probe_attempted_at"] is None
        m = _by_adv(out["unknown_by_vendor"])["Mixed Co"]
        assert m["probe_attempted_at"] == STALE_8H
    except (AssertionError, KeyError):
        return False
    return True


def test_baseline_passes_mutation_checks():
    assert _checks_pass()


def test_mutation_checked_at_fallback_is_caught(monkeypatch):
    real = deals.unknown_by_vendor

    def mutant(rows):
        roll = real(rows)
        for e in roll:
            if e["probe_attempted_at"] is None:
                stamps = [x.get("checked_at") for x in rows
                          if (x.get("advertiser") or x.get("vendor")) == e["advertiser"] and x.get("checked_at")]
                if stamps:
                    e["probe_attempted_at"] = max(stamps)
                    e["probe_attempted_at_null_reason"] = None
        return roll
    monkeypatch.setattr(deals, "unknown_by_vendor", mutant)
    assert not _checks_pass()


def test_mutation_oldest_instead_of_newest_check_is_caught(monkeypatch):
    real = deals.unknown_by_vendor

    def mutant(rows):
        roll = real(rows)
        for e in roll:
            checks = sorted(x["stock_check_at"] for x in rows
                            if (x.get("advertiser") or x.get("vendor")) == e["advertiser"] and x.get("stock_check_at"))
            if checks:
                e["probe_attempted_at"] = checks[0]
        return roll
    rows = [
        {"advertiser": "V", "reason": "stale", "stock_read_state": "read_expired", "stock_check_at": "2026-11-20T00:00:00Z",
         "availability_expires_at": "2026-11-20T08:00:00Z"},
        {"advertiser": "V", "reason": "stale", "stock_read_state": "read_expired", "stock_check_at": "2026-11-22T00:00:00Z",
         "availability_expires_at": "2026-11-22T08:00:00Z"},
    ]
    out = {"unknown_total": 2, "unknown_by_reason": {"stale": 2}, "unknown_by_vendor": real(rows)}
    assert_invariants(out, rows)  # the real roll-up passes
    monkeypatch.setattr(deals, "unknown_by_vendor", mutant)
    out["unknown_by_vendor"] = deals.unknown_by_vendor(rows)
    with pytest.raises(AssertionError):
        assert_invariants(out, rows)


def test_mutation_rollup_after_include_unknown_omission_is_caught(monkeypatch):
    real = deals.find_available_gpus

    def mutant(*a, **kw):
        out = real(*a, **kw)
        if isinstance(out, dict) and out.get("include_unknown") is False and "unknown_by_vendor" in out:
            out["unknown_by_vendor"] = deals.unknown_by_vendor(out.get("unknown") or [])
        return out
    monkeypatch.setattr(deals, "find_available_gpus", mutant)
    assert not _checks_pass()


def test_mutation_dropping_caller_cutoff_rows_is_caught(monkeypatch):
    real = deals.unknown_by_vendor

    def mutant(rows):
        return real([x for x in rows if x.get("reason") != "caller_cutoff"])
    monkeypatch.setattr(deals, "unknown_by_vendor", mutant)
    # the cutoff path recomputes via the module global, so patching it models a roll-up built before the cutoff
    assert not _checks_pass()


def test_compact_stays_under_existing_byte_cap():
    S = _srv()
    for mode in MODES:
        comp = S.find_available_gpus("H100", gpus=4, mode=mode, compact=True)
        size = len(json.dumps(comp, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        assert size < 12000, (mode, size)
        assert "unknown_by_vendor" in comp


def test_compact_rollup_identical_with_include_unknown_false():
    S = _srv()
    for mode in MODES:
        a = S.find_available_gpus("H100", mode=mode, compact=True, include_unknown=True)
        b = S.find_available_gpus("H100", mode=mode, compact=True, include_unknown=False)
        assert a["unknown_by_vendor"] == b["unknown_by_vendor"]
