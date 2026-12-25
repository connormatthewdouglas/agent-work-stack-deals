"""Recovery step 5: publication age + eligible coverage + forecast alerting."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_feed_coverage_forecast as C  # noqa: E402

T0 = datetime(2026, 12, 16, 4, 31, 18, tzinfo=timezone.utc)


def row(age_h: float, kind: str = "daily", at: datetime = T0) -> dict:
    t = (at - timedelta(hours=age_h)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"price_check": kind, "verified_at": t, "checked_at": t}


def feed(rows: list, fu: datetime = T0) -> dict:
    return {"feed_updated_at": fu.strftime("%Y-%m-%dT%H:%M:%SZ"), "rates": rows}


def test_ok_when_fresh_and_coverage_holds_through_forecast():
    r = C.evaluate(feed([row(1)] * 200), T0 + timedelta(hours=1))
    assert r["status"] == "OK" and r["eligible_coverage"] == 200


def test_exact_48h_boundary_uses_raw_age_not_rounded():
    # 48h00m30s is past 48h even though rounding to 0.1h gives 48.0
    at = T0
    r_exact = row(48.0)
    r_over = row(48.0 + 30 / 3600)
    assert C.eligible(r_exact, at) is True
    assert C.eligible(r_over, at) is False


def test_manual_snapshot_keeps_seven_days():
    assert C.eligible(row(6 * 24, "manual snapshot"), T0) is True
    assert C.eligible(row(7 * 24 + 1, "manual snapshot"), T0) is False
    assert C.eligible(row(49, "batch"), T0) is False


def test_warn_when_forecast_drops_below_floor():
    rows = [row(40)] * 150 + [row(1)] * 20
    r = C.evaluate(feed(rows), T0)
    assert r["status"] == "WARN" and r["eligible_coverage"] == 170
    assert r["forecast_eligible_coverage"]["+12h"] == 20


def test_warn_when_publication_older_than_12h():
    r = C.evaluate(feed([row(1, at=T0 + timedelta(hours=13))] * 200), T0 + timedelta(hours=13))
    assert r["status"] == "WARN" and any("publication age" in x for x in r["reasons"])


def test_page_when_current_coverage_below_floor_or_publication_missed_twice():
    r = C.evaluate(feed([row(1)] * 100), T0)
    assert r["status"] == "PAGE"
    r = C.evaluate(feed([row(1, at=T0 + timedelta(hours=24))] * 200), T0 + timedelta(hours=24))
    assert r["status"] == "PAGE"
    r = C.evaluate(feed([row(100)] * 271), T0)
    assert r["status"] == "PAGE" and "zero eligible offers" in r["reasons"]


def test_pinned_dec15_style_feed_warns_before_and_pages_after_the_271_to_59_drop():
    """Self-contained pinned fixture shaped like the Dec 15 feed: 271 rows, of which 212
    daily/batch rows hit the 48h hold 12h after publication, leaving 59 manual snapshots."""
    pub = datetime(2026, 12, 15, 23, 53, 3, tzinfo=timezone.utc)
    rows = [row(36.5, "daily", at=pub)] * 212 + [row(1, "manual snapshot", at=pub)] * 59
    pinned = feed(rows, pub)
    assert len(pinned["rates"]) == 271
    early = C.evaluate(pinned, pub + timedelta(hours=1))
    assert early["eligible_coverage"] == 271 and early["status"] == "WARN"
    assert early["forecast_eligible_coverage"]["+12h"] == 59 < C.FLOOR
    after = C.evaluate(pinned, pub + timedelta(hours=13))
    assert after["eligible_coverage"] == 59 and after["status"] == "PAGE"
    frozen = C.evaluate(pinned, datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc))
    assert frozen["published_rows"] == 271 and frozen["eligible_coverage"] == 0
    assert frozen["status"] == "PAGE" and "zero eligible offers" in frozen["reasons"]


def test_live_committed_feed_satisfies_dynamic_invariants():
    """Whatever the live committed feed holds today, the forecast must be self-consistent;
    every --now is derived from the feed's own feed_updated_at, never a fixed date."""
    live = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    fu = C.parse_ts(live["feed_updated_at"])
    assert fu is not None and isinstance(live["rates"], list) and live["rates"]
    n = len(live["rates"])
    prev = None
    for off in (0, 1, 6, 12, 24, 48, 24 * 8):
        r = C.evaluate(live, fu + timedelta(hours=off))
        assert r["status"] in ("OK", "WARN", "PAGE")
        assert r["published_rows"] == n
        assert r["eligible_coverage"] == C.eligible_count(live["rates"], fu + timedelta(hours=off))
        assert 0 <= r["eligible_coverage"] <= n
        fc = list(r["forecast_eligible_coverage"].values())
        assert fc == sorted(fc, reverse=True) and all(0 <= v <= r["eligible_coverage"] for v in fc)
        if prev is not None:
            assert r["eligible_coverage"] <= prev  # eligibility only decays without a refresh
        prev = r["eligible_coverage"]
    late = C.evaluate(live, fu + timedelta(days=8))
    assert late["status"] == "PAGE" and late["eligible_coverage"] == 0


def test_cli_exit_codes_and_unreadable_feed(tmp_path: Path):
    p = tmp_path / "f.json"
    p.write_text(json.dumps(feed([row(1)] * 200)))
    assert C.main(["--from-local", str(p), "--now", "2026-12-16T05:31:18Z"]) == 0
    assert C.main(["--from-local", str(tmp_path / "missing.json")]) == 2
    out = tmp_path / "gho"
    C.main(["--from-local", str(p), "--now", "2026-12-20T05:31:18Z", "--github-output", str(out)])
    assert out.read_text().strip() == "status=PAGE"


def test_sync_issue_dedupes_and_closes(monkeypatch):
    calls = []
    state = {"open": ""}

    def fake_gh(*args):
        calls.append(args[:2])
        return state["open"] if args[:2] == ("issue", "list") else ""

    def fake_call(cmd, **kw):
        calls.append(tuple(cmd[1:3]))
        return 0

    monkeypatch.setattr(C, "_gh", fake_gh)
    monkeypatch.setattr(C.subprocess, "check_call", fake_call)
    C.sync_issue("o/r", {"status": "PAGE", "reasons": ["x"]})
    assert ("issue", "create") in calls and ("issue", "comment") not in calls
    calls.clear()
    state["open"] = "42"
    C.sync_issue("o/r", {"status": "WARN", "reasons": ["x"]})
    assert ("issue", "comment") in calls and ("issue", "create") not in calls
    calls.clear()
    C.sync_issue("o/r", {"status": "OK", "reasons": []})
    assert ("issue", "close") in calls


def test_monitor_uses_previous_coverage_and_never_lowers_configured_floor():
    import pytest
    assert C.monitor_floor(feed([row(1)] * 286), 135) == 143
    assert C.monitor_floor(feed([row(1)] * 200), 135) == 135
    with pytest.raises(ValueError):
        C.monitor_floor(feed([]), 135)


def test_no_refresh_breach_counts_ties_and_inclusive_boundary():
    rows = [row(48)] * 2 + [row(1), row(10, "manual snapshot")]
    assert C.first_below(rows, T0, 3) == "2026-12-16T04:31:19Z"
    assert C.first_below(rows, T0, 2) == "2026-12-18T03:31:19Z"
    assert C.first_below(rows, T0, 5) == "2026-12-16T04:31:18Z"


def test_future_clock_is_never_healthy():
    r = C.evaluate(feed([row(-1)] + [row(1)] * 180, T0 + timedelta(seconds=2)), T0)
    assert r["status"] == "PAGE" and r["eligible_coverage"] == 180
    assert len(r["reasons"]) == 2
