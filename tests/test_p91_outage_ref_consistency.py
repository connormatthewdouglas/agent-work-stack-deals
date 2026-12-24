"""P91 follow-up: provider_outage_ref is derived the same way by every path that bakes the P82/P87 row fields.

Main CI (latest-scout-import, run 47854085082) failed test_published_api_matches_records the first time all six
probed RunPod Community rows shared one failure reason: the publisher (scripts/gpu_calculator.py) stamped
provider_outage_ref on them, the rebuild the test does (build_rates + overlay + stock_read_state.apply_to_feed)
did not. The ref is now re-derived (or cleared) inside stock_read_state.apply_to_feed, so both agree.
"""
from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path

from core.provider_outage import FEED_KEY, ROW_REF_KEY, apply_to_feed as apply_outages, detect_outages
from core.stock_read_state import FEED_KEYS, apply_to_feed as apply_stock

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"
TIER = "On-demand (Community Cloud)"
OID = f"RunPod|{TIER}"
REASON = "no_source:api_null_signal"
_DERIVED = tuple(FEED_KEYS) + (ROW_REF_KEY,)


_STAMP = "2026-12-07T15:15:08Z"
_ATTEMPT = "2026-12-07T15:10:20Z"
_FAILING_GPUS = {"A100 SXM", "A100 PCIe", "H100 NVL", "H100 PCIe", "H100 SXM", "RTX 4090"}


def _availability(reason: str) -> dict:
    """Scout-shaped unusable read. no_source = the API gave no signal; in_stock with in_stock null = type-wide hint."""
    av = {"status": "unknown", "in_stock": None, "checked_at": _ATTEMPT, "origin": "scout",
          "availability_status": "unknown", "max_age_hours": 8.0}
    if reason == "no_source":
        av.update(availability_reason="no_source", availability_reason_detail="api_null_signal")
    else:
        av.update(availability_reason="in_stock")
    return av


def _raw_rates(uniform_reason: bool):
    """Committed rates with the six RunPod Community rows given explicit evidence and every derived
    P82/P87/P91 field stripped, so the result does not depend on whatever the committed feed holds today."""
    feed = json.loads(FEED.read_text())
    rates = copy.deepcopy(feed["rates"])
    if not _FAILING_GPUS <= {r["gpu"] for r in rates if r["advertiser"] == "RunPod" and r["tier"] == TIER}:
        # Dec 24 unfreeze: the six RunPod Community rows are held, so the historical outage scenario runs on the
        # captured Dec 15 feed rows instead. The assertions below are unchanged.
        feed = json.loads((ROOT / "tests" / "fixtures" / "dec15_price_gate" / "gpu-prices.json").read_text())
        rates = copy.deepcopy(feed["rates"])
    seen = set()
    for r in rates:
        if r["advertiser"] == "RunPod" and r["tier"] == TIER and r["gpu"] in _FAILING_GPUS:
            hint = r["gpu"] == "RTX 4090" and not uniform_reason
            r["availability"] = _availability("type_wide_hint" if hint else "no_source")
            seen.add(r["gpu"])
    assert seen == _FAILING_GPUS
    for r in rates:
        for k in _DERIVED:
            r.pop(k, None)
    return _STAMP, rates


def _community(rates):
    return [r for r in rates if r["advertiser"] == "RunPod" and r["tier"] == TIER]


def test_rebuild_path_and_publish_path_agree_when_an_outage_qualifies():
    stamp, rates = _raw_rates(uniform_reason=True)
    rebuild = {"feed_updated_at": stamp, "rates": copy.deepcopy(rates)}  # what the test does
    publish = {"feed_updated_at": stamp, "rates": copy.deepcopy(rates)}  # what gpu_calculator does
    apply_stock(rebuild)
    apply_stock(publish)
    apply_outages(publish, history=[])
    assert publish[FEED_KEY] and publish[FEED_KEY][0]["id"] == OID
    refs = [r for r in rebuild["rates"] if r.get(ROW_REF_KEY)]
    assert {r["gpu"] for r in refs} == {r["gpu"] for r in publish["rates"] if r.get(ROW_REF_KEY)}
    assert len(refs) == publish[FEED_KEY][0]["affected_count"] >= 2
    assert rebuild["rates"] == publish["rates"]


def test_no_ref_when_the_group_does_not_qualify():
    stamp, rates = _raw_rates(uniform_reason=False)  # RTX 4090 keeps its own type_wide_hint reason
    payload = {"feed_updated_at": stamp, "rates": rates}
    apply_stock(payload)
    assert not any(r.get(ROW_REF_KEY) for r in payload["rates"])
    assert detect_outages(payload["rates"], history=[]) == []


def test_stale_ref_is_cleared_by_the_bake():
    stamp, rates = _raw_rates(uniform_reason=False)
    for r in _community(rates):
        r[ROW_REF_KEY] = OID  # a ref left over from an earlier build or a published file
    payload = {"feed_updated_at": stamp, "rates": rates}
    apply_stock(payload)
    assert not any(r.get(ROW_REF_KEY) for r in payload["rates"])


def test_bake_is_idempotent_with_refs():
    stamp, rates = _raw_rates(uniform_reason=True)
    once = {"feed_updated_at": stamp, "rates": rates}
    apply_stock(once)
    twice = {"feed_updated_at": stamp, "rates": copy.deepcopy(once["rates"])}
    apply_stock(twice)
    assert once["rates"] == twice["rates"]


def test_published_feed_refs_match_a_fresh_derivation():
    """The committed feed's refs are exactly what the bake derives from its own rows (nothing stale, nothing missing)."""
    feed = json.loads(FEED.read_text())
    again = {"feed_updated_at": feed["feed_updated_at"], "rates": copy.deepcopy(feed["rates"])}
    apply_stock(again)
    assert again["rates"] == feed["rates"]
    ids = {o["id"] for o in feed[FEED_KEY]}
    assert {r[ROW_REF_KEY] for r in feed["rates"] if r.get(ROW_REF_KEY)} <= ids


# --- since: a newer snapshot that does not hold ends the run (it must not be skipped) -------------------------

def _row(gpu, stamp, failed=True, vendor="RunPod"):
    base = {"vendor": vendor, "tier": TIER, "gpu": gpu, "vram_gb": 80, "gpu_count": 1, "availability_checked_at": stamp}
    if failed:
        return {**base, "in_stock": None, "availability_reason": "no_source", "availability_reason_detail": "api_null_signal"}
    return {**base, "in_stock": True, "availability_reason": "in_stock"}


def _current(n=2):
    gpus = ["H100 SXM", "A100 SXM", "H100 PCIe"][:n]
    rates = []
    for g in gpus:
        rates.append({"advertiser": "RunPod", "gpu": g, "vram_gb": 80, "tier": TIER, "gpu_count": 1,
                      "stock_read_outcome": "attempt_failed", "stock_read_outcome_reason": REASON,
                      "last_attempt_at": "2026-12-07T15:10:20Z", "last_usable_read_at": None,
                      "availability": {"checked_at": "2026-12-07T15:10:20Z"}})
    return rates


def test_since_is_not_taken_from_an_older_run_when_a_newer_snapshot_does_not_hold():
    holds_old = [_row("H100 SXM", "2026-12-05T15:00:00Z"), _row("A100 SXM", "2026-12-05T15:00:00Z")]
    mixed_new = [_row("H100 SXM", "2026-12-07T12:00:00Z"), _row("A100 SXM", "2026-12-07T12:00:00Z", failed=False)]
    out = detect_outages(_current(), history=[("a", holds_old), ("b", mixed_new)])
    assert out[0]["since"] is None
    assert out[0]["since_null_reason"] == "failure_not_visible_in_committed_history"


def test_snapshot_without_the_group_is_skipped_not_run_ending():
    ok = [_row("H100 SXM", "2026-12-04T10:00:00Z", failed=False), _row("A100 SXM", "2026-12-04T10:00:00Z", failed=False)]
    holds = [_row("H100 SXM", "2026-12-05T15:00:00Z"), _row("A100 SXM", "2026-12-05T15:00:00Z")]
    other_only = [_row("H100 SXM", "2026-12-06T00:00:00Z", vendor="Lambda")]
    out = detect_outages(_current(), history=[("a", ok), ("b", holds), ("c", other_only)])
    assert out[0]["since"] == "2026-12-05T15:00:00Z" and out[0]["since_null_reason"] is None


def _git(repo, *a):
    subprocess.check_call(["git", "-C", str(repo), *a], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def test_since_from_git_stops_at_a_newer_snapshot_that_does_not_hold(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@test.invalid")
    _git(repo, "config", "user.name", "T")
    dest = repo / "data" / "gpu_availability" / "latest.json"
    dest.parent.mkdir(parents=True)
    for label, rows in (
        ("old-run", [_row("H100 SXM", "2026-12-05T15:00:00Z"), _row("A100 SXM", "2026-12-05T15:00:00Z")]),
        ("broken", [_row("H100 SXM", "2026-12-07T12:00:00Z"), _row("A100 SXM", "2026-12-07T12:00:00Z", failed=False)]),
    ):
        dest.write_text(json.dumps({"rows": rows}) + "\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", label)
    monkeypatch.setattr("core.provider_outage._repo_root", lambda: repo)
    out = detect_outages(_current(), history=None)
    assert out[0]["since"] is None
    assert out[0]["since_null_reason"] == "failure_not_visible_in_committed_history"


def test_rebake_of_published_feed_keeps_the_collector_receipt_when_raw_inputs_are_stripped():
    """scout-data fea618954 (12-09 00:50Z) is the first snapshot whose Scout availability carries the collector receipt
    fields for Civo (and Hyperstack, ...). write() strips the private collector inputs before publishing, so a published
    rate keeps them only as its baked stock_check_* receipt. Re-baking that published feed (the fresh derivation in
    test_published_feed_refs_match_a_fresh_derivation) must give the same receipt, not null / receipt_not_recorded."""
    row = {
        "advertiser": "Civo", "gpu": "H100 SXM", "tier": "On-demand", "vram_gb": 80, "gpu_count": 1,
        "availability": {"checked_at": "2026-12-09T00:49:16Z", "in_stock": True},
        "stock_check_outcome": "ok", "stock_check_outcome_reason": None,
        "stock_check_at": "2026-12-09T00:49:16Z", "stock_check_at_basis": "collector_attempted_at",
        "stock_check_at_null_reason": None,
        "stock_check_request_id": "civo-20261209T004916Z-8de2f25e", "stock_check_request_id_null_reason": None,
    }
    feed = {"feed_updated_at": "2026-12-09T00:50:34Z", "rates": [copy.deepcopy(row)]}
    apply_stock(feed)
    got = feed["rates"][0]
    for k in ("stock_check_outcome", "stock_check_at", "stock_check_at_basis", "stock_check_request_id",
              "stock_check_request_id_null_reason"):
        assert got[k] == row[k], (k, got[k], row[k])
    assert "_p95_collector_inputs" not in got and "_p95_baked_receipt" not in got
    # idempotent: a second re-bake changes nothing
    twice = copy.deepcopy(feed)
    apply_stock(twice)
    assert twice == feed
