"""P88 (tianxin-assistant, ClawdChat 947a6f4f): last-verified stamp on history points, from real verified_at only."""
import json
from datetime import date
from pathlib import Path

from core import gpu_history as g

ROOT = Path(__file__).resolve().parents[1]
KEY = "V|H100|On-demand|80|1"
NEW = ("last_verified_at", "verified_reads_in_span", "span_end", "last_verified_lag_days", "last_verified_null_reason")


def _row(price, verified, status="ranked", key=KEY):
    return {"key": key, "vendor": "V", "gpu": "H100", "tier": "On-demand", "vram_gb": 80, "gpu_count": 1,
            "billing_unit": "hourly", "price_usd": price, "hourly_usd": price, "status": status,
            "verified_at": verified, "source_url": "https://example.com/p"}


def _snap(day, *rows):
    return {"schema": "x", "date": day, "rows": list(rows)}


def _points(snaps):
    return g.build_history(snaps)["series"][0]["points"]


def test_unchanged_span_with_fresh_reads_vs_span_with_no_reads():
    fresh = _points([_snap("2026-12-01", _row(2.0, "2026-12-01T10:00:00+00:00")),
                     _snap("2026-12-02", _row(2.0, "2026-12-02T10:00:00+00:00")),
                     _snap("2026-12-03", _row(2.0, "2026-12-03T10:05:00Z"))])
    assert len(fresh) == 1
    p = fresh[0]
    assert p["last_verified_at"] == "2026-12-03T10:05:00Z" and p["verified_reads_in_span"] == 3
    assert p["span_end"] == "2026-12-03" and p["last_verified_lag_days"] == 0 and p["last_verified_null_reason"] is None
    assert p["verified_at"] == "2026-12-01T10:00:00+00:00"  # existing meaning unchanged

    silent = _points([_snap("2026-12-01", _row(2.0, "2026-12-01T10:00:00+00:00")),
                      _snap("2026-12-02", _row(2.0, "2026-12-01T10:00:00+00:00")),
                      _snap("2026-12-03", _row(2.0, "2026-12-01T10:00:00+00:00"))])[0]
    assert silent["verified_reads_in_span"] == 1 and silent["last_verified_at"] == "2026-12-01T10:00:00Z"
    assert silent["span_end"] == "2026-12-03" and silent["last_verified_lag_days"] == 2


def test_spans_are_closed_at_the_next_point_and_removed_is_null_with_reason():
    pts = _points([_snap("2026-12-01", _row(2.0, "2026-12-01T10:00:00Z")),
                   _snap("2026-12-02", _row(2.0, "2026-12-02T10:00:00Z")),
                   _snap("2026-12-03", _row(2.5, "2026-12-03T10:00:00Z")),
                   _snap("2026-12-04"),
                   _snap("2026-12-05", _row(2.5, "2026-12-05T09:00:00Z"))])
    assert [p["status"] for p in pts] == ["ranked", "ranked", "removed", "ranked"]
    a, b, gone, back = pts
    assert (a["span_end"], a["last_verified_at"], a["verified_reads_in_span"]) == ("2026-12-02", "2026-12-02T10:00:00Z", 2)
    assert (b["span_end"], b["verified_reads_in_span"]) == ("2026-12-03", 1)
    assert gone["last_verified_at"] is None and gone["last_verified_null_reason"] == "removed_not_read"
    assert gone["verified_reads_in_span"] == 0 and gone["last_verified_lag_days"] is None
    assert back["last_verified_at"] == "2026-12-05T09:00:00Z"


def test_missing_verified_at_is_null_not_invented():
    p = _points([_snap("2026-12-01", _row(2.0, None)), _snap("2026-12-02", _row(2.0, ""))])[0]
    assert p["last_verified_at"] is None and p["verified_reads_in_span"] == 0
    assert p["last_verified_null_reason"] == "no_verified_at_in_snapshot_rows"


def test_changes_and_existing_point_fields_are_unaffected():
    h = g.build_history([_snap("2026-12-01", _row(2.0, "2026-12-01T10:00:00Z")),
                         _snap("2026-12-02", _row(2.5, "2026-12-02T10:00:00Z"))])
    assert len(h["changes"]) == 1 and not set(NEW) & set(h["changes"][0])
    assert [p["hourly_usd"] for p in h["series"][0]["points"]] == [2.0, 2.5]


def test_published_history_is_consistent_with_its_own_points():
    h = json.loads((ROOT / "api/v1/gpu-prices/history.json").read_text())
    n = 0
    for s in h["series"]:
        pts = s["points"]
        for i, p in enumerate(pts):
            assert set(NEW) <= set(p), (s["key"], p["date"])
            n += 1
            assert p["span_end"] >= p["date"]
            if i + 1 < len(pts):
                assert p["span_end"] < pts[i + 1]["date"]
            else:
                assert p["span_end"] <= h["last_snapshot"]
            if p["last_verified_at"] is None:
                assert p["last_verified_null_reason"] and p["verified_reads_in_span"] == 0
            else:
                assert p["last_verified_null_reason"] is None and p["verified_reads_in_span"] >= 1
                assert p["last_verified_at"].endswith("Z") and p["last_verified_at"][:10] <= p["span_end"]
                lag = (date.fromisoformat(p["span_end"]) - date.fromisoformat(p["last_verified_at"][:10])).days
                assert p["last_verified_lag_days"] == lag
    assert n > 1000
