"""P114: cleared provider-outage history (Brain #2004, #2029). New tests only; no existing test changed."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import outage_history as OH  # noqa: E402

FEED = ROOT / "api" / "v1" / "gpu-prices.json"


@pytest.fixture(autouse=True)
def _pin_repo_gpu_feeds(monkeypatch):
    """Read the committed repo feeds, not the live site feed, so MCP history is compared with the same checkout."""
    monkeypatch.setenv("LANTERN_GPU_PRICES_FILE", str(FEED))
    monkeypatch.setenv("LANTERN_GPU_HISTORY_FILE", str(ROOT / "api" / "v1" / "gpu-prices" / "history.json"))
    monkeypatch.setenv("LANTERN_GPU_CHANGES_FILE", str(ROOT / "api" / "v1" / "gpu-price-changes.json"))
    # The loaders read those env vars once, when mcp_server.server is imported, so a server imported by an
    # earlier test module would still read the live site feed. Point the loaders themselves at the repo files.
    from mcp_server import server
    for loader, path in ((server.gpu_loader, FEED),
                         (server.history_loader, ROOT / "api" / "v1" / "gpu-prices" / "history.json"),
                         (server.changes_loader, ROOT / "api" / "v1" / "gpu-price-changes.json")):
        monkeypatch.setattr(loader, "file", str(path))
        monkeypatch.setattr(loader, "_cache", None)


def _row(vendor, gpu, tier, outcome, reason=None, attempt=None, avail_reason=None, check_outcome=None, vram=80):
    return {"advertiser": vendor, "gpu": gpu, "tier": tier, "vram_gb": vram, "gpu_count": 1,
            "stock_read_outcome": outcome, "stock_read_outcome_reason": reason, "last_attempt_at": attempt,
            "availability_reason": avail_reason, "stock_check_outcome": check_outcome}


def _full(provider, tier, keys, reason="no_source:api_null_signal", since=None, last_attempt=None, ff=None):
    return {"id": f"{provider}|{tier}", "status": "full_outage", "provider": provider, "tier": tier, "reason": reason,
            "affected_keys": list(keys), "affected_count": len(keys), "since": since, "first_failure_at": ff,
            "last_attempt_at": last_attempt}


def _partial(provider, tier, reason, keys, ff=None, last_attempt=None):
    return {"id": f"{provider}|{tier}|partial|{reason}", "status": "partial_outage", "provider": provider, "tier": tier,
            "reason": reason, "affected_keys": list(keys), "affected_count": len(keys), "first_failure_at": ff,
            "last_attempt_at": last_attempt}


def _feed(stamp, full=(), partial=(), rates=()):
    return {"feed_updated_at": stamp, "provider_outages": list(full), "provider_partial_outages": list(partial),
            "rates": list(rates)}


HK = ["Hyperstack|H100 PCIe|On-demand|80|1", "Hyperstack|H100 SXM|On-demand|80|1"]


def _run(feeds):
    store = OH.empty_store()
    prev = None
    for f in feeds:
        OH.advance(store, prev, f)
        prev = f
    return store


def _cleared(store):
    return [e for e in store["episodes"] if e["status"] == "cleared"]


# ---------------------------------------------------------------- transitions

def test_active_then_cleared_records_real_timestamps_and_expired_reason():
    rec = _full("Hyperstack", "On-demand", HK, reason="check_failed_http:http_401", ff="2026-12-15T03:50:39Z",
                last_attempt="2026-12-15T03:50:39Z")
    stale_rows = [_row("Hyperstack", "H100 PCIe", "On-demand", "in_stock", "last_known_in_stock", "2026-12-15T03:50:39Z", "stale", "stale"),
                  _row("Hyperstack", "H100 SXM", "On-demand", "out_of_stock", "last_known_in_stock", "2026-12-15T03:50:39Z", "stale", "stale")]
    store = _run([
        _feed("2026-12-15T18:10:11Z", [rec]),
        _feed("2026-12-15T21:19:06Z", [rec]),
        _feed("2026-12-15T22:30:12Z", [], [], stale_rows),
    ])
    c = _cleared(store)
    assert len(c) == 1
    e = c[0]
    assert e["episode_id"] == "Hyperstack|On-demand|episode|1"
    assert e["first_seen_at"] == "2026-12-15T18:10:11Z"
    assert e["last_seen_at"] == "2026-12-15T21:19:06Z"
    assert e["observed_at"] == "2026-12-15T21:19:06Z"
    assert e["cleared_at"] == "2026-12-15T22:30:12Z"
    assert e["resolved_at"] == "2026-12-15T22:30:12Z"
    assert e["detected_at"] == "2026-12-15T03:50:39Z"
    assert e["cleared_reason"] == "expired"
    assert e["cleared_reason_inferred"] is True
    pub = OH.cleared_record(e)
    assert pub["duration_hours"] == round(((__import__("datetime").datetime(2026, 12, 15, 22, 30, 12)
                                            - __import__("datetime").datetime(2026, 12, 15, 3, 50, 39)).total_seconds()) / 3600, 2)
    assert pub["duration_basis"] == "record_first_failure_at_to_cleared_at"
    assert pub["observed_at"] != pub["resolved_at"]
    # P119 (gervais, Brain #2122) supersedes P114 here: 4 was our scout-import schedule, not a cadence the
    # source declared, so expected_cadence_hours is null with a reason and the schedule is disclosed separately.
    assert pub["expected_cadence_hours"] is None
    assert pub["expected_cadence_hours_null_reason"] == "source_declared_no_cadence"
    assert pub["check_schedule_cadence_hours"] == 4
    assert pub["affected_keys"] == HK


def test_recovered_requires_newer_usable_attempt():
    rec = _full("Acme", "On-demand", ["Acme|A|On-demand|80|1", "Acme|B|On-demand|80|1"], last_attempt="2026-12-10T01:00:00Z",
                since="2026-12-10T00:00:00Z")
    ok_rows = [_row("Acme", "A", "On-demand", "in_stock", "fresh", "2026-12-10T05:00:00Z", "in_stock", "ok"),
               _row("Acme", "B", "On-demand", "out_of_stock", "fresh", "2026-12-10T05:00:00Z", "out_of_stock", "ok")]
    store = _run([_feed("2026-12-10T02:00:00Z", [rec]), _feed("2026-12-10T06:00:00Z", [], [], ok_rows)])
    e = _cleared(store)[0]
    assert e["cleared_reason"] == "recovered"
    assert e["detected_at"] == "2026-12-10T00:00:00Z" and e["detected_at_basis"] == "record_since"
    # usable rows whose attempt is NOT later than the outage's last attempt are not called recovered
    same_rows = [dict(r, last_attempt_at="2026-12-10T01:00:00Z") for r in ok_rows]
    store2 = _run([_feed("2026-12-10T02:00:00Z", [rec]), _feed("2026-12-10T06:00:00Z", [], [], same_rows)])
    assert _cleared(store2)[0]["cleared_reason"] == "unknown"


def test_still_failing_rows_are_not_reported_as_recovered():
    rec = _full("RunPod", "On-demand (Community Cloud)", ["RunPod|A|On-demand (Community Cloud)|80|1", "RunPod|B|On-demand (Community Cloud)|80|1"])
    rows = [_row("RunPod", "A", "On-demand (Community Cloud)", "attempt_failed", "no_source:api_null_signal", "2026-12-08T00:52:13Z"),
            _row("RunPod", "B", "On-demand (Community Cloud)", "attempt_failed", "no_source:unconfirmed_two_reads", "2026-12-08T00:52:13Z")]
    store = _run([_feed("2026-12-08T02:04:42Z", [rec]), _feed("2026-12-08T02:16:21Z", [], [], rows)])
    e = _cleared(store)[0]
    assert e["cleared_reason"] == "still_failing_record_rule_no_longer_met"


def test_partial_to_full_is_superseded_not_recovered():
    p = _partial("RunPod", "On-demand (Secure Cloud)", "no_source:api_null_signal", ["RunPod|A|On-demand (Secure Cloud)|80|1", "RunPod|B|On-demand (Secure Cloud)|80|1"])
    f = _full("RunPod", "On-demand (Secure Cloud)", ["RunPod|A|On-demand (Secure Cloud)|80|1", "RunPod|B|On-demand (Secure Cloud)|80|1"])
    store = _run([_feed("2026-12-10T01:00:00Z", [], [p]), _feed("2026-12-10T02:00:00Z", [f], [])])
    c = _cleared(store)
    assert [e["record_id"] for e in c] == [p["id"]]
    assert c[0]["cleared_reason"] == "superseded_by_full_outage"
    assert [e["record_id"] for e in store["episodes"] if e["status"] == "active"] == [f["id"]]


def test_recurrence_creates_distinct_episode_and_keeps_earlier_cleared_one():
    rec = _full("Thunder Compute", "On-demand", ["Thunder Compute|A100|On-demand|80|1", "Thunder Compute|H100 SXM|On-demand|80|1"])
    stale = [_row("Thunder Compute", "A100", "On-demand", "in_stock", None, "2026-12-08T03:08:48Z", "stale", "stale"),
             _row("Thunder Compute", "H100 SXM", "On-demand", "out_of_stock", None, "2026-12-08T03:08:48Z", "stale", "stale")]
    store = _run([
        _feed("2026-12-14T01:00:08Z", [rec]),
        _feed("2026-12-14T07:00:10Z", [], [], stale),
        _feed("2026-12-14T09:30:18Z", [rec]),
        _feed("2026-12-14T21:29:13Z", [], [], stale),
    ])
    c = _cleared(store)
    assert [e["episode_id"] for e in c] == ["Thunder Compute|On-demand|episode|1", "Thunder Compute|On-demand|episode|2"]
    assert c[0]["cleared_at"] == "2026-12-14T07:00:10Z" and c[0]["first_seen_at"] == "2026-12-14T01:00:08Z"
    assert c[1]["cleared_at"] == "2026-12-14T21:29:13Z" and c[1]["first_seen_at"] == "2026-12-14T09:30:18Z"
    block = OH.history_block(store, None)
    assert block["cleared_count"] == 2
    assert [x["episode_id"] for x in block["cleared_provider_outages"]] == [
        "Thunder Compute|On-demand|episode|2", "Thunder Compute|On-demand|episode|1"]  # newest cleared first


def test_same_state_rebuild_is_idempotent_and_older_feed_is_ignored():
    rec = _full("Acme", "On-demand", ["Acme|A|On-demand|80|1", "Acme|B|On-demand|80|1"])
    f1 = _feed("2026-12-10T02:00:00Z", [rec])
    store = _run([f1])
    before = copy.deepcopy(store)
    OH.advance(store, f1, copy.deepcopy(f1))
    assert store == before
    OH.advance(store, f1, _feed("2026-12-09T02:00:00Z", []))  # older feed never rewrites history
    assert store == before
    assert store["episodes"][0]["status"] == "active"


def test_record_active_before_tracking_has_null_first_seen_with_reason():
    rec = _full("Acme", "On-demand", ["Acme|A|On-demand|80|1", "Acme|B|On-demand|80|1"])
    prev = _feed("2026-12-10T02:00:00Z", [rec])
    store = OH.empty_store()
    OH.advance(store, prev, _feed("2026-12-10T03:00:00Z", [], [], []))
    e = store["episodes"][0]
    assert e["status"] == "cleared"
    pub = OH.cleared_record(e)
    assert pub["first_seen_at"] is None
    assert pub["first_seen_at_null_reason"] == "first_seen_before_history_tracking"
    assert pub["last_seen_at"] == "2026-12-10T02:00:00Z"
    assert pub["cleared_at"] == "2026-12-10T03:00:00Z"


# ---------------------------------------------------------------- honesty

def test_missing_timestamps_are_null_with_reason_never_invented():
    rec = _full("Acme", "On-demand", ["Acme|A|On-demand|80|1", "Acme|B|On-demand|80|1"])  # no since, no first_failure_at
    store = _run([_feed("2026-12-10T02:00:00Z", [rec]), _feed(None, [], [], [])])
    pub = OH.cleared_record(_cleared(store)[0])
    assert pub["detected_at"] is None and pub["detected_at_null_reason"] == "record_has_no_since_or_first_failure_at"
    assert pub["cleared_at"] is None and pub["resolved_at"] is None
    assert pub["cleared_at_null_reason"] == "feed_updated_at_missing"
    assert pub["duration_hours"] is None and pub["duration_hours_null_reason"] == "start_or_cleared_at_unknown"
    # start unknown but first_seen known: duration falls back to first_seen_at and says so
    store2 = _run([_feed("2026-12-10T02:00:00Z", [rec]), _feed("2026-12-10T04:00:00Z", [])])
    pub2 = OH.cleared_record(_cleared(store2)[0])
    assert pub2["detected_at"] is None
    assert pub2["duration_hours"] == 2.0 and pub2["duration_basis"] == "first_seen_at_to_cleared_at"


def test_missing_or_bad_store_is_unavailable_not_empty(tmp_path):
    store, why = OH.load_store(tmp_path / "nope.json")
    assert store is None and why == "outage_history_store_missing"
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert OH.load_store(bad) == (None, "outage_history_store_unreadable")
    block = OH.history_block(None, why)
    assert block["available"] is False and block["cleared_provider_outages"] is None and block["cleared_count"] is None
    empty = OH.history_block(OH.empty_store(), None)
    assert empty["available"] is True and empty["cleared_provider_outages"] == [] and empty["cleared_count"] == 0
    assert empty["cleared_empty_reason"] == "no_outage_record_has_cleared_since_tracking_started"


# ---------------------------------------------------------------- committed data

FEED_REL = "api/v1/gpu-prices.json"
STORE_REL = "data/provider_outage_history.json"


def _git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.DEVNULL)


def _git_feeds(root=ROOT):
    log = _git(root, "log", "--format=%H", "HEAD", "--", FEED_REL).decode().split()
    out = []
    for c in reversed(log):
        try:
            out.append(json.loads(_git(root, "show", f"{c}:{FEED_REL}")))
        except Exception:
            pass
    return out


def test_committed_store_matches_published_feed_history_and_feed_block():
    store, why = OH.load_store()
    assert store is not None, why
    feed = json.loads(FEED.read_text())
    block = feed["provider_outage_history"]
    assert block == OH.history_block(store, None)
    cleared = block["cleared_provider_outages"]
    assert block["cleared_count"] == len(cleared) >= 13
    active_ids = set(OH.active_records(feed))
    tracked_active = {e["record_id"] for e in store["episodes"] if e["status"] == "active"}
    assert tracked_active == active_ids
    ids = [c["episode_id"] for c in cleared]
    assert len(ids) == len(set(ids))
    for c in cleared:
        assert c["record_id"] not in active_ids or c["cleared_at"] is not None
        assert c["cleared_reason"] in {"recovered", "expired", "still_failing_record_rule_no_longer_met", "no_longer_probed",
                                       "affected_rows_absent", "superseded_by_partial_outage", "superseded_by_full_outage", "unknown"}
        assert isinstance(c["cleared_reason_inferred"], bool)
    # The Dec 15 Hyperstack full outage named in the feedback is recorded as cleared, and not as recovered.
    hyp = [c for c in cleared if c["record_id"] == "Hyperstack|On-demand"]
    assert hyp and hyp[-1]["cleared_reason"] == "expired"
    assert hyp[-1]["last_seen_at"] == "2026-12-15T21:19:06Z" and hyp[-1]["cleared_at"] == "2026-12-15T22:30:12Z"


def _replay_store(feeds):
    """The store P114 builds by replaying published feeds oldest first (same steps as the original test)."""
    store = OH.empty_store()
    first = feeds[0]
    for rid, (kind, rec) in sorted(OH.active_records(first).items()):
        ep = OH._open_episode(store, rid, kind, rec, first)
        ep["first_seen_at"] = None
        ep["first_seen_at_null_reason"] = "first_seen_before_history_tracking"
    store["tracking_started_at"] = first.get("feed_updated_at")
    prev = first
    for f in feeds[1:]:
        OH.advance(store, prev, f)
        prev = f
    store["source"] = "committed published api/v1/gpu-prices.json versions in git history, oldest first"
    return store


def _uncommitted_rebuild(root=ROOT):
    """(prev_feed, feed, store) of a feed rebuilt in the working tree but not committed yet, else None.

    Scheduled data jobs rebuild api/v1/gpu-prices.json (and advance data/provider_outage_history.json through the
    builder hook) and only then run the hard-gate pytest, before committing. Such a feed is a real published-feed
    state the store was advanced to, but it is not in git history yet."""
    try:
        head_feed_text = _git(root, "show", f"HEAD:{FEED_REL}").decode("utf-8")
        _git(root, "show", f"HEAD:{STORE_REL}")
    except (subprocess.CalledProcessError, ValueError):
        return None
    feed_path, store_path = root / FEED_REL, root / STORE_REL
    if not feed_path.is_file() or not store_path.is_file():
        return None
    if feed_path.read_text(encoding="utf-8") == head_feed_text:
        return None  # working-tree feed is the committed one: plain committed-state check
    feed = json.loads(feed_path.read_text(encoding="utf-8"))
    if "provider_outages" not in feed:
        return None
    return json.loads(head_feed_text), feed, json.loads(store_path.read_text(encoding="utf-8"))


def _check_store_reproduced_by_replay(root=ROOT):
    feeds = [f for f in _git_feeds(root) if "provider_outages" in f]
    if len(feeds) < 2:
        pytest.skip("git history of the published feed is not available")
    store = _replay_store(feeds)
    committed, _ = OH.load_store(root / STORE_REL)
    pending = _uncommitted_rebuild(root)
    if pending is None:
        assert store == committed
        return
    # Uncommitted rebuild: the committed store (HEAD) must still be exactly the git-history replay, and the
    # working-tree store must be exactly that store advanced by the builder from the HEAD feed to the rebuilt feed.
    head_store = json.loads(_git(root, "show", f"HEAD:{STORE_REL}"))
    assert store == head_store, "HEAD data/provider_outage_history.json differs from the git-history replay"
    prev_feed, feed, wt_store = pending
    expected = copy.deepcopy(store)
    OH.advance(expected, prev_feed, feed)
    assert wt_store == expected, "uncommitted rebuilt data/provider_outage_history.json is not the replay advanced to it"
    assert committed == wt_store


def test_committed_store_is_reproduced_by_replaying_git_history():
    _check_store_reproduced_by_replay(ROOT)


# ---------------------------------------------------------------- builder hook

def test_builder_hook_advances_and_publishes_without_touching_active_arrays(tmp_path, monkeypatch):
    rec = _full("Acme", "On-demand", ["Acme|A|On-demand|80|1", "Acme|B|On-demand|80|1"])
    store_file = tmp_path / "store.json"
    monkeypatch.setattr(OH, "store_path", lambda: store_file)
    prev = _feed("2026-12-10T02:00:00Z", [rec])
    new = _feed("2026-12-10T03:00:00Z", [rec])
    OH.attach_to_feed(new, prev)
    assert store_file.is_file()
    assert new["provider_outage_history"]["active_tracked_count"] == 1
    assert new["provider_outages"] == [rec]
    gone = _feed("2026-12-10T04:00:00Z", [])
    OH.attach_to_feed(gone, new)
    h = gone["provider_outage_history"]
    assert h["cleared_count"] == 1 and h["cleared_provider_outages"][0]["cleared_at"] == "2026-12-10T04:00:00Z"
    assert gone["provider_outages"] == []
    saved = store_file.read_text()
    OH.attach_to_feed(copy.deepcopy(gone), gone)  # same-state rebuild: no duplicate
    assert store_file.read_text() == saved


def test_builder_calls_history_hook():
    src = (ROOT / "scripts" / "gpu_calculator.py").read_text()
    assert "attach_outage_history(payload, prev if isinstance(prev, dict) else None)" in src


# ---------------------------------------------------------------- MCP exposure

def _srv():
    from mcp_server import server as S
    return S


def _without_clock(o):
    o = copy.deepcopy(o)
    for k in ("served_at", "issued_at", "feed_age_seconds", "feed_age_minutes", "retrieval"):
        o.pop(k, None)
    return o


def test_full_mode_exposes_history_and_brief_does_not():
    S = _srv()
    feed_block = json.loads(FEED.read_text())["provider_outage_history"]
    calls = [("compare_gpu_prices", dict(gpu="H100", limit=8)), ("find_available_gpus", dict(gpu="H100")),
             ("estimate_job_cost", dict(gpu_family="H100", job_hours=8)),
             ("estimate_job_cost", dict(gpu_family="H100", job_hours=8, max_data_age_hours=400))]
    for name, kw in calls:
        full = getattr(S, name)(**kw, mode="full")
        assert full["provider_outage_history"] == OH.mcp_view(feed_block), name  # follow-up: MCP omits clearing_feed_rows
        brief = getattr(S, name)(**kw, mode="brief")
        assert "provider_outage_history" not in brief, name


def test_brief_compare_stays_under_2700_bytes():
    S = _srv()
    from tests.test_p45_marketplace_query import _BRIEF_ALLOWLISTED, _BRIEF_ALLOWLISTED_CAP
    b = S.compare_gpu_prices(gpu="A100 SXM", limit=8, mode="brief")
    stripped = json.loads(json.dumps(b))
    for row in stripped.get("results") or []:
        for k in _BRIEF_ALLOWLISTED:
            row.pop(k, None)
    allowlisted = len(json.dumps(b)) - len(json.dumps(stripped))
    assert allowlisted <= _BRIEF_ALLOWLISTED_CAP == 2700
    assert "provider_outage_history" not in b
    assert "provider_outage_history" not in json.dumps(b)


def test_history_unavailable_is_reported_not_empty(monkeypatch):
    from core import deals
    monkeypatch.setattr(OH, "load_store", lambda path=None: (None, "outage_history_store_missing"))
    feed = json.loads(FEED.read_text())
    feed.pop("provider_outage_history")
    out = deals._attach_provider_outages({}, feed, [])
    h = out["provider_outage_history"]
    assert h["available"] is False and h["null_reason"] == "outage_history_store_missing"
    assert h["cleared_provider_outages"] is None


def test_wheel_layout_imports_outage_history():
    code = ("import importlib, sys\n"
            "m = importlib.import_module('core.outage_history')\n"
            "print(m.SCHEMA)\n")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    src = (ROOT / "core" / "deals.py").read_text()
    assert "from .outage_history import" in src
    for p in (ROOT / "mcp_server").glob("*.py"):
        assert "from core.outage_history" not in p.read_text()


# ---------------------------------------------------------------- follow-up: MCP responses omit clearing_feed_rows

STORE = ROOT / "data" / "provider_outage_history.json"
FULL_CALLS = [("compare_gpu_prices", dict(gpu="H100", limit=8)), ("find_available_gpus", dict(gpu="H100")),
              ("estimate_job_cost", dict(gpu_family="H100", job_hours=8)),  # all-stale path (N2)
              ("estimate_job_cost", dict(gpu_family="H100", job_hours=8, max_data_age_hours=400))]


def _compact(o):
    return len(json.dumps(o, ensure_ascii=False, separators=(",", ":")).encode())


def _store_cleared_count():
    store = json.loads(STORE.read_text())
    return len([e for e in store["episodes"] if e.get("status") == "cleared"])


def test_clearing_feed_rows_kept_in_store_and_feed():
    store = json.loads(STORE.read_text())
    cleared_store = [e for e in store["episodes"] if e.get("status") == "cleared"]
    assert cleared_store
    assert all(isinstance(e.get("clearing_feed_rows"), list) and e["clearing_feed_rows"] for e in cleared_store)
    feed = json.loads(FEED.read_text())["provider_outage_history"]
    cleared_feed = feed["cleared_provider_outages"]
    assert cleared_feed
    assert all(isinstance(c.get("clearing_feed_rows"), list) and c["clearing_feed_rows"] for c in cleared_feed)
    assert feed == OH.history_block(store, None)


def test_mcp_full_responses_omit_clearing_feed_rows_and_keep_everything_else():
    S = _srv()
    feed = json.loads(FEED.read_text())["provider_outage_history"]
    for name, kw in FULL_CALLS:
        full = getattr(S, name)(**kw, mode="full")
        h = full["provider_outage_history"]
        cleared = h["cleared_provider_outages"]
        assert len(cleared) == feed["cleared_count"] == _store_cleared_count() >= 13, name
        assert all("clearing_feed_rows" not in c for c in cleared), name
        assert "clearing_feed_rows" not in json.dumps(h), name
        for got, src in zip(cleared, feed["cleared_provider_outages"]):
            expected = {k: v for k, v in src.items() if k != "clearing_feed_rows"}
            assert got == expected, (name, src["episode_id"])
            for k in ("episode_id", "record_id", "provider", "tier", "detected_at", "first_seen_at", "last_seen_at",
                      "observed_at", "cleared_at", "resolved_at", "duration_hours", "expected_cadence_hours",
                      "cleared_reason", "cleared_reason_inferred", "cleared_reason_basis", "affected_keys"):
                assert k in got, (name, k)
        for k, v in feed.items():
            if k != "cleared_provider_outages":
                assert h[k] == v, (name, k)


def test_mcp_payload_reduction_from_omitting_clearing_feed_rows():
    S = _srv()
    feed = json.loads(FEED.read_text())["provider_outage_history"]
    full_block = _compact(feed)
    slim_block = _compact(OH.mcp_view(feed))
    assert slim_block < full_block
    assert full_block - slim_block > 0.4 * full_block  # clearing_feed_rows were about half the block
    for name, kw in FULL_CALLS:
        h = getattr(S, name)(**kw, mode="full")["provider_outage_history"]
        assert _compact(h) == slim_block, name


def test_all_stale_estimate_full_has_history_without_rows_and_brief_omits_history(monkeypatch):
    S = _srv()
    # Read clock well after the feed, so every H100 rate is older than 168 h and the all-stale answer is returned.
    # Stale clock derived from the loaded feed (feed_updated_at + 10 days), so it stays > 168 h after any feed.
    stamp = datetime.fromisoformat(json.loads(FEED.read_text())["feed_updated_at"].replace("Z", "+00:00"))
    monkeypatch.setenv("LW_AVAIL_NOW", (stamp + timedelta(days=10)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    full = S.estimate_job_cost(gpu_family="H100", job_hours=8, mode="full")
    assert full["count"] == 0 and full.get("ok_current") is False  # the all-stale path
    assert full["summary"].startswith("No current price for 'H100'")
    h = full["provider_outage_history"]
    assert h["available"] is True and h["cleared_count"] == _store_cleared_count() >= 13
    assert all("clearing_feed_rows" not in c for c in h["cleared_provider_outages"])
    brief = S.estimate_job_cost(gpu_family="H100", job_hours=8, mode="brief")
    assert "provider_outage_history" not in brief


def test_mcp_view_handles_unavailable_and_empty_history():
    unavailable = OH.history_block(None, "outage_history_store_missing")
    assert OH.mcp_view(unavailable) == unavailable  # null list stays null; no pointer invented
    empty = OH.history_block(OH.empty_store(), None)
    v = OH.mcp_view(empty)
    assert v["cleared_provider_outages"] == [] and v["available"] is True


def test_mcp_store_fallback_also_omits_clearing_feed_rows():
    feed = json.loads(FEED.read_text())
    feed.pop("provider_outage_history")  # feed without the block: MCP falls back to the repo store
    h = OH.published_history(feed)
    assert h["available"] is True and h["cleared_count"] == _store_cleared_count() >= 13
    assert all("clearing_feed_rows" not in c for c in h["cleared_provider_outages"])
    assert OH.published_history(None)["cleared_provider_outages"] == h["cleared_provider_outages"]


def test_builder_publishes_clearing_feed_rows_to_feed(tmp_path, monkeypatch):
    rec = _full("Acme", "On-demand", ["Acme|A|On-demand|80|1", "Acme|B|On-demand|80|1"])
    monkeypatch.setattr(OH, "store_path", lambda: tmp_path / "store.json")
    prev = _feed("2026-12-10T02:00:00Z", [rec])
    gone = _feed("2026-12-10T04:00:00Z", [], [], [_row("Acme", "A", "On-demand", "attempt_failed", "x"),
                                                  _row("Acme", "B", "On-demand", "attempt_failed", "y")])
    OH.attach_to_feed(gone, prev)
    cleared = gone["provider_outage_history"]["cleared_provider_outages"]
    assert len(cleared) == 1 and len(cleared[0]["clearing_feed_rows"]) == 2
    saved = json.loads((tmp_path / "store.json").read_text())
    assert len([e for e in saved["episodes"] if e["status"] == "cleared"][0]["clearing_feed_rows"]) == 2


# ---------------------------------------------------------------- uncommitted scheduled-job rebuilds

_RK = "RunPod|On-demand (Community Cloud)"
_RKEYS = ["RunPod|A|On-demand (Community Cloud)|80|1", "RunPod|B|On-demand (Community Cloud)|80|1"]
_HKEYS = ["Hyperstack|A100 PCIe|On-demand|80|1", "Hyperstack|H100 SXM|On-demand|80|1"]


def _rrec():
    return _full("RunPod", "On-demand (Community Cloud)", _RKEYS, since="2026-12-10T01:00:00Z")


def _hrec():
    return _full("Hyperstack", "On-demand", _HKEYS, reason="check_failed_http:http_401", since="2026-12-12T01:00:00Z")


def _rrows(outcome):
    return [_row("RunPod", "A", "On-demand (Community Cloud)", outcome, attempt="2026-12-10T02:00:00Z"),
            _row("RunPod", "B", "On-demand (Community Cloud)", outcome, attempt="2026-12-10T02:00:00Z")]


def _hrows():
    return [_row("Hyperstack", "A100 PCIe", "On-demand", "attempt_failed", attempt="2026-12-12T02:00:00Z"),
            _row("Hyperstack", "H100 SXM", "On-demand", "attempt_failed", attempt="2026-12-12T02:00:00Z")]


# Committed published feeds, oldest first: RunPod active, still active, cleared, Hyperstack active.
_SEQ = [
    _feed("2026-12-10T02:00:00Z", [_rrec()], [], _rrows("attempt_failed")),
    _feed("2026-12-10T03:00:00Z", [_rrec()], [], _rrows("attempt_failed")),
    _feed("2026-12-10T04:00:00Z", [], [], _rrows("attempt_failed")),
    _feed("2026-12-10T05:00:00Z", [_hrec()], [], _rrows("attempt_failed") + _hrows()),
]


def _dump(doc):
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def _git_commit(root, msg):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    subprocess.check_call(["git", "add", "-A"], cwd=root, env=env)
    subprocess.check_call(["git", "-c", "commit.gpgsign=false", "commit", "-qm", msg], cwd=root, env=env)


def _history_repo(tmp_path):
    """A repo whose committed store is exactly the replay of its committed feeds (as on a clean main checkout)."""
    root = tmp_path / "repo"
    (root / "api" / "v1").mkdir(parents=True)
    (root / "data").mkdir()
    subprocess.check_call(["git", "init", "-q"], cwd=root)
    store = None
    for i, f in enumerate(_SEQ):
        store = _replay_store(_SEQ[: i + 1])
        (root / FEED_REL).write_text(_dump(f), encoding="utf-8")
        (root / STORE_REL).write_text(_dump(store), encoding="utf-8")
        _git_commit(root, f"feed {i}")
    return root


def _rebuild(root, feed):
    """What the builder hook does in a scheduled job: advance the store from the published feed to the rebuilt one."""
    prev = json.loads((root / FEED_REL).read_text(encoding="utf-8"))
    store = json.loads((root / STORE_REL).read_text(encoding="utf-8"))
    OH.advance(store, prev, feed)
    (root / FEED_REL).write_text(_dump(feed), encoding="utf-8")
    (root / STORE_REL).write_text(_dump(store), encoding="utf-8")
    return store


def _mutate_store(root, fn):
    store = json.loads((root / STORE_REL).read_text(encoding="utf-8"))
    fn(store)
    (root / STORE_REL).write_text(_dump(store), encoding="utf-8")


def _ep(store, episode_id):
    return next(e for e in store["episodes"] if e["episode_id"] == episode_id)


_REBUILDS = {
    # still-active episode seen again in a newer feed (the Dec 24 lium-collect / scout-import failure)
    "advance_active": _feed("2026-12-10T06:00:00Z", [_hrec()], [], _rrows("attempt_failed") + _hrows()),
    # the active episode clears
    "clear_active": _feed("2026-12-10T06:00:00Z", [], [], _rrows("attempt_failed") + _hrows()),
    # a new episode opens (RunPod outage returns)
    "open_new": _feed("2026-12-10T06:00:00Z", [_hrec(), _rrec()], [], _rrows("attempt_failed") + _hrows()),
}


def test_replay_check_passes_on_clean_committed_history_repo(tmp_path):
    _check_store_reproduced_by_replay(_history_repo(tmp_path))


@pytest.mark.parametrize("case", sorted(_REBUILDS))
def test_replay_check_accepts_uncommitted_scheduled_rebuild(tmp_path, case):
    root = _history_repo(tmp_path)
    _rebuild(root, _REBUILDS[case])
    assert _uncommitted_rebuild(root) is not None
    _check_store_reproduced_by_replay(root)
    _git_commit(root, "scheduled job commit")  # after the commit the plain committed-state check applies
    assert _uncommitted_rebuild(root) is None
    _check_store_reproduced_by_replay(root)


def _corrupt_cleared_rows(store):
    _ep(store, f"{_RK}|episode|1")["clearing_feed_rows"][0]["stock_read_outcome"] = "in_stock"


def _corrupt_cleared_reason(store):
    _ep(store, f"{_RK}|episode|1")["cleared_reason"] = "recovered"


def _corrupt_active_last_seen(store):
    ep = store["episodes"][-1]  # the Hyperstack episode (active unless the rebuild cleared it)
    ep["last_seen_at"] = "2026-12-10T05:30:00Z"


def _drop_cleared(store):
    store["episodes"] = [e for e in store["episodes"] if e["episode_id"] != f"{_RK}|episode|1"]


_CORRUPTIONS = [_corrupt_cleared_rows, _corrupt_cleared_reason, _corrupt_active_last_seen, _drop_cleared]


@pytest.mark.parametrize("corrupt", _CORRUPTIONS, ids=lambda f: f.__name__)
def test_replay_check_still_fails_on_corrupted_committed_store(tmp_path, corrupt):
    root = _history_repo(tmp_path)
    _mutate_store(root, corrupt)
    with pytest.raises(AssertionError):
        _check_store_reproduced_by_replay(root)


@pytest.mark.parametrize("case", sorted(_REBUILDS))
@pytest.mark.parametrize("corrupt", _CORRUPTIONS, ids=lambda f: f.__name__)
def test_replay_check_still_fails_on_corrupted_store_during_uncommitted_rebuild(tmp_path, case, corrupt):
    root = _history_repo(tmp_path)
    _rebuild(root, _REBUILDS[case])
    _mutate_store(root, corrupt)
    with pytest.raises(AssertionError):
        _check_store_reproduced_by_replay(root)


@pytest.mark.parametrize("case", sorted(_REBUILDS))
def test_replay_check_fails_when_uncommitted_rebuild_did_not_advance_store(tmp_path, case):
    root = _history_repo(tmp_path)
    before = (root / STORE_REL).read_text(encoding="utf-8")
    _rebuild(root, _REBUILDS[case])
    (root / STORE_REL).write_text(before, encoding="utf-8")  # feed rebuilt, store left behind
    with pytest.raises(AssertionError):
        _check_store_reproduced_by_replay(root)


@pytest.mark.parametrize("corrupt", _CORRUPTIONS, ids=lambda f: f.__name__)
def test_replay_check_fails_when_head_store_is_corrupt_during_uncommitted_rebuild(tmp_path, corrupt):
    root = _history_repo(tmp_path)
    _mutate_store(root, corrupt)
    _git_commit(root, "corrupt committed store")
    _rebuild(root, _REBUILDS["advance_active"])
    with pytest.raises(AssertionError):
        _check_store_reproduced_by_replay(root)
