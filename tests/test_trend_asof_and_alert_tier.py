"""Trend as_of accuracy (latest ranked read, not the change-point start) and optional create_alert tier filter."""
from __future__ import annotations

import asyncio
import copy
import json
import sqlite3
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "hosted" / "src"))

from core import gpu_history as H  # noqa: E402
from core.deals import compare_gpu_prices, tier_class  # noqa: E402
from core.ids import rate_id  # noqa: E402

HIST = json.loads((ROOT / "api/v1/gpu-prices/history.json").read_text())
FEED = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
THUNDER = "r_f3c33ee4a5fc"   # Thunder Compute A100 80GB on-demand: one ranked change point since 2026-10-27
HYPER = "r_ef5b6c0b4300"     # Hyperstack H100 PCIe on-demand: price change point on 2026-12-01


def _z(ts):
    return H._z(ts)


def _in_force(series, day):
    pts = sorted(series.get("points") or [], key=lambda p: p.get("date") or "")
    return H._point_on(pts, day)


def _live_for(rid):
    for r in FEED.get("rates") or []:
        if rate_id(r) == rid:
            return r
    return None


def _expected_as_of(series, hist=HIST):
    pt = _in_force(series, hist["last_snapshot"])
    if pt is None:
        return _z(hist["last_snapshot"])
    stamps = [_z(x) for x in (pt.get("verified_at"), pt.get("last_verified_at")) if isinstance(x, str) and x]
    return max(stamps)


# ---- real committed history ---------------------------------------------------------------------------------------
def _snapshot_days(hist):
    return [sid[:10] for sid in hist["snapshot_ids"]]


def _ranked_days_in_window(series, hist, days):
    """Independent recount: snapshot days inside the inclusive `days`-day window ending at last_snapshot on which
    the series' change point in force is ranked. Missing snapshot days are never counted."""
    last = datetime.fromisoformat(hist["last_snapshot"]).date()
    start = (last - timedelta(days=days - 1)).isoformat()
    pts = sorted(series.get("points") or [], key=lambda p: p.get("date") or "")
    return sum(1 for d in _snapshot_days(hist)
               if start <= d <= last.isoformat() and H._point_on(pts, d) is not None)


def _assert_7d_reported_honestly(series, hist, live):
    """The 7d window reports exactly the ranked snapshot days that exist in it: insufficient_points (with that
    exact count) while fewer than the minimum exist, never filled in; a computed window otherwise."""
    w = {x["days"]: x for x in H.price_trend(series, history=hist, live=live)["windows"]}
    expected = _ranked_days_in_window(series, hist, 7)
    assert w[7]["ranked_days"] == expected
    if expected < H.min_ranked_days(7):
        assert w[7] == {"days": 7, "reason": "insufficient_points", "ranked_days": expected}
    else:
        assert "reason" not in w[7] and w[7]["direction"] in ("up", "down", "flat")
    return w


@pytest.mark.parametrize("rid,old_as_of", [(THUNDER, "2026-10-27T23:35:20Z"), (HYPER, "2026-12-01T20:23:24Z")])
def test_real_history_as_of_is_latest_ranked_read_not_change_point_start(rid, old_as_of):
    # Derived from the loaded history, so it holds at every UTC midnight / Scout refresh (no pinned calendar day).
    last = HIST["last_snapshot"]
    assert last == _snapshot_days(HIST)[-1] and last >= "2026-12-24"
    s = H.series_for_rate(HIST, rid)
    assert s is not None and s["last_seen"] == last
    pt = _in_force(s, last)
    assert pt["status"] == "ranked" and pt["span_end"] == last
    assert _z(pt["verified_at"]) == old_as_of  # the stale date the old code reported
    latest_read = _z(pt["last_verified_at"])
    assert "2026-12-24" <= latest_read[:10] <= last and pt["verified_reads_in_span"] >= 9
    out = H.price_trend(s, history=HIST, live=_live_for(rid))
    assert out["as_of"] == latest_read == _expected_as_of(s)
    if latest_read > _z(pt["verified_at"]):
        assert out["as_of"] != old_as_of
    assert out["as_of"][:10] == latest_read[:10] != old_as_of[:10]
    assert out["trend"]["as_of"] == out["as_of"]


def test_real_thunder_7d_gap_is_reported_honestly():
    s = H.series_for_rate(HIST, THUNDER)
    # Dec 17-23 pause: ranked days in the 7d window are only the snapshot days that exist. Not filled in.
    w = _assert_7d_reported_honestly(s, HIST, _live_for(THUNDER))
    assert w[30]["direction"] == "flat" and w[30]["ranked_days"] >= 10
    assert w[30]["ranked_days"] == _ranked_days_in_window(s, HIST, 30)


def _prices_in_force_over_window(series, hist, days):
    """Independent read of the window endpoints: hourly price of the ranked point in force on the first snapshot
    day at/after the window start, and on last_snapshot. None if the window exceeds history or an end is unranked."""
    last = datetime.fromisoformat(hist["last_snapshot"]).date()
    start = last - timedelta(days=days - 1)
    if start < datetime.fromisoformat(hist["first_snapshot"]).date():
        return None
    first_in = next((d for d in _snapshot_days(hist) if d >= start.isoformat()), None)
    a = _in_force(series, first_in) if first_in else None
    b = _in_force(series, last.isoformat())
    if not a or not b:
        return None
    return a["hourly_usd"], b["hourly_usd"]


def test_real_hyperstack_30d_up_8pct_kept():
    s = H.series_for_rate(HIST, HYPER)
    w = _assert_7d_reported_honestly(s, HIST, _live_for(HYPER))
    assert w[30]["ranked_days"] == _ranked_days_in_window(s, HIST, 30)
    ends = _prices_in_force_over_window(s, HIST, 30)
    if ends == (2.5, 2.7):
        # The Dec 1 change point (2.5 -> 2.7) is still inside the 30d window: the exact +8.0% up move is kept.
        assert w[30]["direction"] == "up" and w[30]["pct"] == 8.0
    else:
        # Later refreshes slide the 30d window past 2026-11-30; the window must then report the move between the
        # prices actually in force at its ends (exact +8.0% stays locked by the pinned Dec 24 fixture below).
        assert ends is not None and "reason" not in w[30]
        pct = round((ends[1] - ends[0]) / ends[0] * 100, 1)
        assert w[30]["pct"] == pct
        assert w[30]["direction"] == ("up" if pct >= 2.0 else "down" if pct <= -2.0 else "flat")
        assert (w[30]["start_usd"], w[30]["end_usd"]) == ends


# ---- pinned offline fixture: the committed 2026-12-24 history (Dec 17-23 pause) -------------------------------------
# Locks the exact Dec 24 gap reporting (ranked_days == 1) and as_of behavior forever, independent of later
# Scout refreshes that add snapshot days after the pause.
DEC24_DAYS = (
    "2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30", "2026-10-31", "2026-11-01", "2026-11-02", "2026-11-03",
    "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13",
    "2026-11-14", "2026-11-15", "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-21",
    "2026-11-22", "2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-28", "2026-11-29",
    "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06", "2026-12-07",
    "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-24",
)
DEC24_THUNDER = {"key": "Thunder Compute|A100|On-demand|80|1", "rate_id": THUNDER, "vendor": "Thunder Compute",
                 "gpu": "A100", "tier": "On-demand", "vram_gb": 80, "gpu_count": 1,
                 "points": [{"date": "2026-10-27", "price_usd": 1.09, "hourly_usd": 1.09, "status": "ranked",
                             "verified_at": "2026-10-27T23:35:20+00:00", "last_verified_at": "2026-12-24T17:07:55Z",
                             "verified_reads_in_span": 35, "span_end": "2026-12-24"}],
                 "first_seen": "2026-10-27", "last_seen": "2026-12-24"}
DEC24_HYPER = {"key": "Hyperstack|H100 PCIe|On-demand|80|1", "rate_id": HYPER, "vendor": "Hyperstack",
               "gpu": "H100 PCIe", "tier": "On-demand", "vram_gb": 80, "gpu_count": 1,
               "points": [{"date": "2026-10-29", "price_usd": 2.5, "hourly_usd": 2.5, "status": "ranked",
                           "verified_at": "2026-10-29T19:06:59+00:00", "last_verified_at": "2026-11-28T17:59:51Z",
                           "verified_reads_in_span": 23, "span_end": "2026-11-30"},
                          {"date": "2026-12-01", "price_usd": 2.7, "hourly_usd": 2.7, "status": "ranked",
                           "verified_at": "2026-12-01T20:23:24+00:00", "last_verified_at": "2026-12-24T17:05:58Z",
                           "verified_reads_in_span": 9, "span_end": "2026-12-24"}],
               "first_seen": "2026-10-29", "last_seen": "2026-12-24"}


def _dec24_hist(*series, extra_days=()):
    days = [*DEC24_DAYS, *extra_days]
    return {"first_snapshot": days[0], "last_snapshot": days[-1], "snapshot_ids": [f"{d}.deadbeef" for d in days],
            "series": [copy.deepcopy(s) for s in series]}


def test_dec24_fixture_matches_committed_snapshot_days_when_history_is_still_dec24():
    if HIST["last_snapshot"] == "2026-12-24":
        assert tuple(_snapshot_days(HIST)) == DEC24_DAYS
        for rid, fx in ((THUNDER, DEC24_THUNDER), (HYPER, DEC24_HYPER)):
            s = H.series_for_rate(HIST, rid)
            assert [(p["date"], p["hourly_usd"], p["status"], p["verified_at"], p.get("last_verified_at"), p.get("span_end"))
                    for p in s["points"]] == [(p["date"], p["hourly_usd"], p["status"], p["verified_at"],
                                              p.get("last_verified_at"), p.get("span_end")) for p in fx["points"]]


@pytest.mark.parametrize("fx,old_as_of,latest", [(DEC24_THUNDER, "2026-10-27T23:35:20Z", "2026-12-24T17:07:55Z"),
                                                (DEC24_HYPER, "2026-12-01T20:23:24Z", "2026-12-24T17:05:58Z")])
def test_dec24_fixture_as_of_is_latest_ranked_read_not_change_point_start(fx, old_as_of, latest):
    h = _dec24_hist(fx)
    s = h["series"][0]
    assert s["last_seen"] == h["last_snapshot"] == "2026-12-24"
    pt = _in_force(s, h["last_snapshot"])
    assert pt["status"] == "ranked" and pt["span_end"] == "2026-12-24"
    assert _z(pt["verified_at"]) == old_as_of
    assert pt["last_verified_at"][:10] == "2026-12-24" and pt["verified_reads_in_span"] >= 9
    out = H.price_trend(s, history=h, live=None)
    assert out["as_of"] == latest == _z(pt["last_verified_at"]) == _expected_as_of(s, h)
    assert out["as_of"] != old_as_of and out["as_of"][:10] == "2026-12-24"
    assert out["trend"]["as_of"] == out["as_of"]


def test_dec24_fixture_thunder_7d_gap_is_reported_honestly():
    h = _dec24_hist(DEC24_THUNDER)
    out = H.price_trend(h["series"][0], history=h, live=None)
    w = {x["days"]: x for x in out["windows"]}
    # Dec 17-23 pause: only the 2026-12-24 snapshot falls in the 7d window. Not filled in.
    assert w[7] == {"days": 7, "reason": "insufficient_points", "ranked_days": 1}
    assert w[30]["direction"] == "flat" and w[30]["ranked_days"] >= 10


def test_dec24_fixture_hyperstack_30d_up_8pct_kept():
    h = _dec24_hist(DEC24_HYPER)
    w = {x["days"]: x for x in H.price_trend(h["series"][0], history=h, live=None)["windows"]}
    assert w[30]["direction"] == "up" and w[30]["pct"] == 8.0
    assert w[7]["reason"] == "insufficient_points" and w[7]["ranked_days"] == 1


def test_dec24_fixture_plus_dec25_snapshot_counts_two_ranked_days_still_not_filled():
    # UTC rollover to 2026-12-25: the new snapshot day joins the 7d window, so ranked_days is exactly 2,
    # still below the 7d minimum and still reported as insufficient_points (never filled in).
    for fx in (DEC24_THUNDER, DEC24_HYPER):
        s2 = copy.deepcopy(fx)
        s2["last_seen"] = s2["points"][-1]["span_end"] = "2026-12-25"
        h = _dec24_hist(s2, extra_days=("2026-12-25",))
        w = {x["days"]: x for x in H.price_trend(h["series"][0], history=h, live=None)["windows"]}
        assert w[7] == {"days": 7, "reason": "insufficient_points", "ranked_days": 2}


def test_every_real_series_as_of_is_latest_ranked_read_and_never_earlier_than_change_point():
    checked = newer = 0
    for s in HIST["series"]:
        out = H.price_trend(s, history=HIST, live=None)
        assert out["as_of"] == _expected_as_of(s), s["key"]
        pt = _in_force(s, HIST["last_snapshot"])
        if pt is not None:
            checked += 1
            assert out["as_of"] >= _z(pt["verified_at"]), s["key"]
            assert out["as_of"][:10] <= HIST["last_snapshot"], s["key"]
            newer += out["as_of"] > _z(pt["verified_at"])
    assert checked > 50 and newer > 10


def test_windows_pct_direction_ranked_days_unchanged_by_as_of_fix():
    for rid in (THUNDER, HYPER):
        s = H.series_for_rate(HIST, rid)
        stripped = copy.deepcopy(s)
        for p in stripped["points"]:
            p.pop("last_verified_at", None)
        a = H.price_trend(s, history=HIST, live=None)
        b = H.price_trend(stripped, history=HIST, live=None)
        assert a["windows"] == b["windows"]
        assert b["as_of"] == _z(_in_force(s, HIST["last_snapshot"])["verified_at"])  # legacy fallback


# ---- MCP tools ----------------------------------------------------------------------------------------------------
def _server():
    from mcp_server import server
    return server


def _unwrap(fn, *a, **k):
    out = fn(*a, **k)
    return out


@pytest.mark.parametrize("rid", [THUNDER, HYPER])
def test_mcp_get_price_trend_as_of(rid):
    server = _server()
    out = _unwrap(server.get_price_trend, rid)
    assert out.get("ok") is True, out
    s = H.series_for_rate(HIST, rid)
    assert out["as_of"] == _expected_as_of(s)
    pt = _in_force(s, HIST["last_snapshot"])
    assert out["as_of"][:10] == _z(pt["last_verified_at"])[:10] and "2026-12-24" <= out["as_of"][:10] <= HIST["last_snapshot"]


@pytest.mark.parametrize("gpu", ["A100", "H100"])
def test_compare_gpu_prices_embedded_trend_matches_get_price_trend(gpu):
    server = _server()
    res = server.compare_gpu_prices(gpu=gpu, mode="full", limit=25)
    rows = res.get("results") or []
    assert rows
    seen = 0
    loaded = server.history_loader.load()  # the history both tools read
    for r in rows:
        tr = r.get("trend")
        if not isinstance(tr, dict):
            continue
        direct = server.get_price_trend(r["rate_id"])
        if direct.get("trend") is None:
            continue
        seen += 1
        assert tr["as_of"] == direct["trend"]["as_of"] == direct["as_of"], r["rate_id"]
        s = H.series_for_rate(loaded, r["rate_id"])
        if s is not None:
            assert tr["as_of"] == _expected_as_of(s, loaded), r["rate_id"]
    assert seen >= 1


def test_compare_embedded_trend_core_for_reported_rates():
    now = datetime(2026, 12, 24, 16, 0, tzinfo=timezone.utc)
    for rid, gpu in ((THUNDER, "A100"), (HYPER, "H100")):
        live = _live_for(rid)
        if live is None:
            continue
        data = {"rates": [live], "held_stale": [], "hours_per_month": 730}
        out = compare_gpu_prices(data, live["gpu"], 5, history=HIST, include_history=False, now=now, on_demand_only=False)
        row = next(x for x in out["results"] if x["rate_id"] == rid)
        if row.get("trend"):
            assert row["trend"]["as_of"] == _expected_as_of(H.series_for_rate(HIST, rid))


# ---- synthetic timelines ------------------------------------------------------------------------------------------
def _dates(first, last, skip=()):
    d0, d1 = datetime.fromisoformat(first), datetime.fromisoformat(last)
    return [d for i in range((d1 - d0).days + 1)
            if (d := (d0 + timedelta(days=i)).date().isoformat()) not in skip]


def _hist(series, dates):
    return {"first_snapshot": dates[0], "last_snapshot": dates[-1], "snapshot_ids": [f"{d}.deadbeef" for d in dates],
            "series": [series]}


def _pt(day, price, status="ranked", verified=None, last_verified=None, span_end=None):
    p = {"date": day, "price_usd": price, "hourly_usd": price, "status": status,
         "verified_at": verified or f"{day}T12:00:00+00:00"}
    if last_verified is not None:
        p["last_verified_at"] = last_verified
    if span_end is not None:
        p["span_end"] = span_end
    return p


def _series(points):
    return {"key": "Acme|H100|On-demand|80|1", "rate_id": "r_aaaaaaaaaaaa", "vendor": "Acme", "gpu": "H100",
            "tier": "On-demand", "vram_gb": 80, "gpu_count": 1, "points": points,
            "first_seen": points[0]["date"], "last_seen": points[-1]["date"]}


PAUSE = tuple(_dates("2026-12-17", "2026-12-23"))
DATES_PAUSE = _dates("2026-10-27", "2026-12-24", skip=("2026-11-07", "2026-11-08", *PAUSE))
NOW = datetime(2026, 12, 24, 16, 0, tzinfo=timezone.utc)


def _live():
    ts = (NOW - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"advertiser": "Acme", "gpu": "H100", "tier": "On-demand", "verified_at": ts, "checked_at": ts,
            "hourly_equiv_usd": 2.0}


def test_synthetic_pause_then_fresh_read_as_of_is_fresh_read():
    s = _series([_pt("2026-10-27", 2.0, last_verified="2026-12-24T15:17:56Z", span_end="2026-12-24")])
    out = H.price_trend(s, history=_hist(s, DATES_PAUSE), live=_live(), now=NOW)
    assert out["as_of"] == "2026-12-24T15:17:56Z"
    w = {x["days"]: x for x in out["windows"]}
    assert w[7]["reason"] == "insufficient_points" and w[7]["ranked_days"] == 1


def test_synthetic_plus00_offset_last_verified_is_normalized_to_z():
    s = _series([_pt("2026-10-27", 2.0, last_verified="2026-12-24T10:17:56-05:00")])
    assert H.price_trend(s, history=_hist(s, DATES_PAUSE), live=_live(), now=NOW)["as_of"] == "2026-12-24T15:17:56Z"


@pytest.mark.parametrize("lv", [None, "", 5])
def test_synthetic_without_last_verified_falls_back_to_change_point_stamp(lv):
    p = _pt("2026-11-01", 2.0)
    if lv is not None:
        p["last_verified_at"] = lv
    s = _series([_pt("2026-10-27", 2.5), p])
    dates = _dates("2026-10-27", "2026-12-24", skip=PAUSE)
    assert H.price_trend(s, history=_hist(s, dates), live=_live(), now=NOW)["as_of"] == "2026-11-01T12:00:00Z"


def test_synthetic_null_last_verified_falls_back():
    p = _pt("2026-11-01", 2.0)
    p["last_verified_at"] = None
    s = _series([p])
    assert H.price_trend(s, history=_hist(s, DATES_PAUSE), live=_live(), now=NOW)["as_of"] == "2026-11-01T12:00:00Z"


def test_synthetic_earlier_last_verified_never_moves_as_of_backwards():
    s = _series([_pt("2026-12-01", 2.0, verified="2026-12-01T20:00:00+00:00", last_verified="2026-11-20T00:00:00Z")])
    assert H.price_trend(s, history=_hist(s, DATES_PAUSE), live=_live(), now=NOW)["as_of"] == "2026-12-01T20:00:00Z"


def test_synthetic_equal_stamps():
    s = _series([_pt("2026-12-01", 2.0, verified="2026-12-01T20:00:00+00:00", last_verified="2026-12-01T20:00:00Z")])
    assert H.price_trend(s, history=_hist(s, DATES_PAUSE), live=_live(), now=NOW)["as_of"] == "2026-12-01T20:00:00Z"


def test_synthetic_uses_point_in_force_not_an_older_span():
    s = _series([_pt("2026-10-27", 2.0, last_verified="2026-11-30T10:00:00Z", span_end="2026-11-30"),
                 _pt("2026-12-01", 2.2, last_verified="2026-12-24T15:00:00Z", span_end="2026-12-24")])
    out = H.price_trend(s, history=_hist(s, DATES_PAUSE), live=_live(), now=NOW)
    assert out["as_of"] == "2026-12-24T15:00:00Z"


def test_synthetic_held_on_last_day_keeps_last_snapshot_anchor():
    s = _series([_pt("2026-10-27", 2.0, last_verified="2026-12-10T10:00:00Z"),
                 _pt("2026-12-14", 2.0, "held", last_verified="2026-12-24T10:00:00Z")])
    out = H.price_trend(s, history=_hist(s, DATES_PAUSE), live=_live(), now=NOW)
    assert out["as_of"] == "2026-12-24T00:00:00Z"


def test_synthetic_removed_on_last_day_keeps_last_snapshot_anchor():
    s = _series([_pt("2026-10-27", 2.0, last_verified="2026-12-10T10:00:00Z"), _pt("2026-12-24", 2.0, "removed")])
    out = H.price_trend(s, history=_hist(s, DATES_PAUSE), live=_live(), now=NOW)
    assert out["as_of"] == "2026-12-24T00:00:00Z"


def test_synthetic_blocked_live_row_still_reports_latest_read_as_of():
    s = _series([_pt("2026-10-27", 2.0, last_verified="2026-12-24T15:17:56Z")])
    out = H.price_trend(s, history=_hist(s, DATES_PAUSE), live=_live(), held=True, now=NOW)
    assert out["trend"] is None and out["trend_reason"] == "held_stale"
    assert out["as_of"] == "2026-12-24T15:17:56Z"


def test_synthetic_no_invented_days_in_pause():
    assert not any(d in DATES_PAUSE for d in PAUSE)
    s = _series([_pt("2026-10-27", 2.0, last_verified="2026-12-24T15:17:56Z")])
    h = _hist(s, DATES_PAUSE)
    assert H.snapshot_dates(h) == DATES_PAUSE


# ---- create_alert tier / tier_class -------------------------------------------------------------------------------
import alerts as A  # noqa: E402

MASTER = "test-master-not-a-real-secret"
ANOW = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)
IP = "203.0.113.7"


class _Stmt:
    def __init__(self, db, sql):
        self.db, self.sql, self.args = db, sql, ()

    def bind(self, *a):
        self.args = a
        return self

    async def all(self):
        return types.SimpleNamespace(results=[dict(r) for r in self.db.execute(self.sql, self.args).fetchall()])

    async def run(self):
        self.db.execute(self.sql, self.args)
        self.db.commit()


class FakeD1:
    def __init__(self):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row
        self.c.executescript((ROOT / "hosted/migrations/0008_price_alerts.sql").read_text())

    def prepare(self, sql):
        return _Stmt(self.c, sql)


@pytest.fixture
def aclock(monkeypatch):
    monkeypatch.setattr(A, "_now", lambda: ANOW)
    return ANOW


def _arow(vendor, price, tier, **kw):
    ts = (ANOW - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"advertiser": vendor, "gpu": "H100", "vram_gb": 80, "tier": tier, "hourly_equiv_usd": price,
            "billing_unit": "hourly", "gpu_count": 1, "checked_at": ts, "verified_at": ts,
            "source_url": f"https://{vendor.lower()}.example/p", "availability": {"status": "unknown", "in_stock": None}, **kw}


OD = _arow("Acme", 2.50, "On-demand")
MKT = _arow("Vastmarket", 1.20, "Marketplace on-demand (verified; median per GPU)", price_status="marketplace")
SPOT = _arow("Spotco", 1.00, "Spot instance (1x GPU)", interruptible=True)
RES = _arow("Reservco", 0.80, "1 Month (reserved)")
ADOC = {"rates": [OD, MKT, SPOT, RES], "held_stale": [], "feed_updated_at": "2026-11-23T11:30:00Z",
        "prices_verified_through": "2026-11-23T11:00:00Z"}


def _call(name, args, env, doc=ADOC):
    async def f():
        return doc
    return asyncio.run(A.call(name, args, env, None, f, IP))


def _env():
    return types.SimpleNamespace(WATCH_DB=FakeD1(), WATCH_SIGNING_MASTER=MASTER)


def test_fixture_tier_classes_are_as_expected():
    assert [tier_class(r) for r in (OD, MKT, SPOT, RES)] == ["on-demand", "marketplace", "interruptible", "reserved"]


def test_alert_without_filter_keeps_legacy_behavior(aclock):
    out = _call("create_alert", {"gpu": "H100", "threshold_usd": 3.0}, _env())
    assert out["ok"] is True, out
    assert out["alert"]["tiers"] is None
    fired = {x["vendor"] for x in out["evaluation"]["fired"]}
    assert fired == {"Acme", "Vastmarket", "Spotco"}  # default: every class except reserved


@pytest.mark.parametrize("key,val", [("tier", "on_demand"), ("tier_class", "on-demand"), ("tier", "ondemand"),
                                     ("tier_class", ["on_demand"]), ("tier", "On-Demand")])
def test_on_demand_only_alert_excludes_marketplace_spot_reserved(aclock, key, val):
    e = _env()
    out = _call("create_alert", {"gpu": "H100", "threshold_usd": 3.0, key: val}, e)
    assert out["ok"] is True, out
    assert out["alert"]["tiers"] == ["on-demand"]
    assert [x["vendor"] for x in out["evaluation"]["fired"]] == ["Acme"]
    stored = e.WATCH_DB.c.execute("SELECT tiers FROM price_alerts").fetchall()
    assert [r[0] for r in stored] == ["on-demand"]
    chk = _call("check_alerts", {"alert_token": out["alert_token"]}, e)
    assert chk["ok"] is True
    assert [x["vendor"] for x in chk["alerts"][0]["fired"]] == ["Acme"]
    assert chk["alerts"][0]["status"] == "fired"


def test_tier_filter_persists_across_checks_and_legacy_alert_unaffected(aclock):
    e = _env()
    a = _call("create_alert", {"gpu": "H100", "threshold_usd": 3.0, "tier_class": "on_demand"}, e)
    b = _call("create_alert", {"gpu": "H100", "threshold_usd": 3.0, "alert_token": a["alert_token"]}, e)
    assert b["ok"] is True
    chk = _call("check_alerts", {"alert_token": a["alert_token"]}, e)
    by_id = {x["alert_id"]: x for x in chk["alerts"]}
    assert {x["vendor"] for x in by_id[a["alert"]["alert_id"]]["fired"]} == {"Acme"}
    assert {x["vendor"] for x in by_id[b["alert"]["alert_id"]]["fired"]} == {"Acme", "Vastmarket", "Spotco"}


@pytest.mark.parametrize("val,want", [("spot", {"Spotco"}), ("marketplace", {"Vastmarket"}), ("reserved", {"Reservco"}),
                                      (["marketplace", "spot"], {"Vastmarket", "Spotco"})])
def test_other_tier_classes(aclock, val, want):
    out = _call("create_alert", {"gpu": "H100", "threshold_usd": 3.0, "tier": val}, _env())
    assert out["ok"] is True, out
    assert {x["vendor"] for x in out["evaluation"]["fired"]} == want


def test_tier_same_as_existing_tiers_param(aclock):
    a = _call("create_alert", {"gpu": "H100", "threshold_usd": 3.0, "tiers": ["on-demand"]}, _env())
    b = _call("create_alert", {"gpu": "H100", "threshold_usd": 3.0, "tier_class": "on_demand", "tiers": ["on-demand"]}, _env())
    assert a["alert"]["tiers"] == b["alert"]["tiers"] == ["on-demand"]
    assert a["evaluation"]["fired"] == b["evaluation"]["fired"]


@pytest.mark.parametrize("args", [{"tier": "banana"}, {"tier_class": "on demand please"}, {"tier": 5}, {"tier_class": [1]},
                                  {"tier": ["on-demand", "nope"]}, {"tier": "on_demand", "tier_class": "spot"},
                                  {"tier": "spot", "tiers": ["on-demand"]}])
def test_invalid_tier_filter_rejected_cleanly_and_nothing_stored(aclock, args):
    e = _env()
    out = _call("create_alert", {"gpu": "H100", "threshold_usd": 3.0, **args}, e)
    assert out["ok"] is False and out["error"]["code"] == "invalid_argument", out
    assert e.WATCH_DB.c.execute("SELECT COUNT(*) FROM price_alerts").fetchone()[0] == 0
    assert e.WATCH_DB.c.execute("SELECT COUNT(*) FROM price_alert_tokens").fetchone()[0] == 0


def test_tier_filter_with_rate_id_rejected_like_tiers(aclock):
    rid = rate_id(OD)
    out = _call("create_alert", {"rate_id": rid, "threshold_usd": 3.0, "tier": "on_demand"}, _env())
    assert out["ok"] is False and out["error"]["code"] == "invalid_argument"


def test_tier_filter_requires_gpu_filter(aclock):
    out = _call("create_alert", {"threshold_usd": 3.0, "tier_class": "on_demand"}, _env())
    assert out["ok"] is False and out["error"]["code"] == "invalid_argument"


def test_empty_tier_values_are_treated_as_omitted(aclock):
    out = _call("create_alert", {"gpu": "H100", "threshold_usd": 3.0, "tier": "", "tier_class": None}, _env())
    assert out["ok"] is True and out["alert"]["tiers"] is None


def test_tier_filter_applies_to_skipped_stale_rows(aclock):
    old = (ANOW - timedelta(hours=72)).strftime("%Y-%m-%dT%H:%M:%SZ")
    stale_mkt = {**MKT, "checked_at": old, "verified_at": old}
    doc = {**ADOC, "rates": [OD, stale_mkt, SPOT]}
    out = _call("create_alert", {"gpu": "H100", "threshold_usd": 3.0, "tier_class": "on_demand"}, _env(), doc)
    assert out["evaluation"]["skipped_stale"] == []
    legacy = _call("create_alert", {"gpu": "H100", "threshold_usd": 3.0}, _env(), doc)
    assert [x["vendor"] for x in legacy["evaluation"]["skipped_stale"]] == ["Vastmarket"]


def test_tier_filter_applies_to_held_stale_records(aclock):
    held = [{"vendor": "Heldmkt", "reason": "held_stale", "checked_at": "2026-11-20T00:00:00Z",
             "records": [{"gpu": "H100", "vram_gb": 80, "tier": "Marketplace on-demand (verified; median per GPU)",
                          "hourly_usd": 1.0, "gpu_count": 1, "billing_unit": "hourly"}]},
            {"vendor": "Heldod", "reason": "held_stale", "checked_at": "2026-11-20T00:00:00Z",
             "records": [{"gpu": "H100", "vram_gb": 80, "tier": "On-demand", "hourly_usd": 2.0, "gpu_count": 1,
                          "billing_unit": "hourly"}]}]
    doc = {**ADOC, "held_stale": held}
    legacy = _call("create_alert", {"gpu": "H100", "threshold_usd": 3.0}, _env(), doc)
    filt = _call("create_alert", {"gpu": "H100", "threshold_usd": 3.0, "tier": "on_demand"}, _env(), doc)
    lv = {x["vendor"] for x in legacy["evaluation"]["skipped_stale"]}
    fv = {x["vendor"] for x in filt["evaluation"]["skipped_stale"]}
    assert "Heldmkt" in lv and "Heldmkt" not in fv
    assert fv <= {"Heldod"}


def test_create_alert_schema_lists_optional_tier_fields_not_required():
    spec = next(t for t in A.tool_list() if t["name"] == "create_alert")
    props = spec["inputSchema"]["properties"]
    assert "tier" in props and "tier_class" in props and "tiers" in props
    assert spec["inputSchema"].get("required") == ["threshold_usd"]


