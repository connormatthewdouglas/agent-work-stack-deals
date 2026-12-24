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


def test_real_frozen_feed_pages_now_and_warned_before_the_dec16_drop():
    real = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    assert len(real["rates"]) == 271
    now = C.evaluate(real, datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc))
    assert now["status"] == "PAGE" and now["eligible_coverage"] == 0  # frozen file still lists 271 rows
    early = C.evaluate(real, datetime(2026, 12, 16, 5, 0, tzinfo=timezone.utc))
    assert early["status"] == "WARN" and early["forecast_eligible_coverage"]["+12h"] < 135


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
