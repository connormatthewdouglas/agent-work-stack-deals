"""T38: lossless price-change pagination (cursors), stable ids, watcher resume + dedupe, rename-stable rate_id."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import DealError  # noqa: E402
from core import gpu_history as H  # noqa: E402
from core.deals import price_changes  # noqa: E402
from core.ids import decode_cursor, encode_cursor, rate_id  # noqa: E402
from core.rate_dates import series_key as feed_series_key  # noqa: E402


def snap(day, prices, tier="On-demand"):
    return {"date": day, "rows": [
        {"key": H.series_key(f"V{i:03d}", "H100", tier, 80, 1), "vendor": f"V{i:03d}", "gpu": "H100", "tier": tier,
         "vram_gb": 80, "gpu_count": 1, "billing_unit": "hourly", "price_usd": p, "hourly_usd": p, "status": "ranked",
         "verified_at": f"{day}T10:00:00+00:00", "source_url": "https://example.com/p"} for i, p in enumerate(prices)]}


def hist201():
    # 201 vendors all move on the same day -> 201 same-day events
    return H.build_history([snap("2026-11-01", [2.0] * 201), snap("2026-11-02", [1.9] * 201)])


def drain(history, cursor, limit=200, **kw):
    seen, pages = [], 0
    while True:
        r = price_changes(None, history, cursor=cursor, limit=limit, **kw)
        assert "error" not in r
        seen += [c["event_id"] for c in r["changes"]]
        cursor, pages = r["next_cursor"], pages + 1
        if not r["has_more"]:
            return seen, cursor, pages


def test_history_ids_deterministic_and_seq_ordered():
    a, b = hist201(), hist201()
    assert a == b and a["last_seq"] == 201
    seqs = [c["seq"] for c in a["changes"]]
    assert sorted(seqs) == list(range(1, 202)) and len({c["event_id"] for c in a["changes"]}) == 201
    assert all(c["event_id"].startswith("2026-11-02:r_") and c["event_id"].endswith(":down") for c in a["changes"])
    assert a["snapshot_ids"][0].startswith("2026-11-01.")


def test_201_events_fully_paginated():
    h = hist201()
    first = price_changes(None, h, since="2026-11-01", limit=200)
    assert first["total"] == 201 and first["count"] == 200 and first["has_more"] is True
    ids, _, pages = drain(h, first["next_cursor"])
    assert len(ids) == 201 == len(set(ids)) and pages == 2
    assert set(ids) == {c["event_id"] for c in h["changes"]}


def test_restart_resume_and_missed_polls():
    h1 = hist201()
    cur = price_changes(None, h1, since="2026-11-01")["next_cursor"]
    got, cur, _ = drain(h1, cur, limit=50)
    saved = json.dumps({"cursor": cur})  # watcher persists, process restarts, two daily runs are missed
    h3 = H.build_history([snap("2026-11-01", [2.0] * 201), snap("2026-11-02", [1.9] * 201),
                          snap("2026-11-03", [1.8] * 201), snap("2026-11-04", [1.7] * 201)])
    assert {c["event_id"]: c["seq"] for c in h3["changes"] if c["seq"] <= 201} == {c["event_id"]: c["seq"] for c in h1["changes"]}
    more, _, _ = drain(h3, json.loads(saved)["cursor"], limit=70)
    assert len(more) == 402 and not set(more) & set(got)
    assert set(got) | set(more) == {c["event_id"] for c in h3["changes"]}


def test_duplicate_poll_emits_nothing_new():
    h = hist201()
    _, cur, _ = drain(h, encode_cursor(0, None))
    again = price_changes(None, h, cursor=cur)
    assert again["changes"] == [] and again["has_more"] is False and again["next_cursor"] == cur
    # overlapping since-window re-read + local dedupe on event_id yields no duplicate alerts
    seen = {c["event_id"] for c in h["changes"]}
    overlap = price_changes(None, h, since="2026-11-02", limit=200)["changes"]
    assert [c for c in overlap if c["event_id"] not in seen] == []


def test_cursor_expired_and_invalid():
    h = hist201()
    bogus = encode_cursor(5, "2026-11-02:r_000000000000:down")
    with pytest.raises(DealError) as e:
        price_changes(None, h, cursor=bogus)
    assert e.value.code == "cursor_expired" and "since='2026-11-02'" in str(e.value)
    with pytest.raises(DealError) as e:
        price_changes(None, h, cursor=encode_cursor(999, "x"))
    assert e.value.code == "cursor_expired"
    with pytest.raises(DealError) as e:
        price_changes(None, h, cursor="not-a-cursor")
    assert e.value.code == "invalid_cursor"
    with pytest.raises(DealError):
        price_changes(None, h, cursor=encode_cursor(0, None), since="2026-11-01")
    assert decode_cursor(encode_cursor(3, "e")) == {"seq": 3, "eid": "e"}


def test_kinds_and_gpu_filters_still_advance_cursor():
    h = H.build_history([snap("2026-11-01", [2.0, 2.0, 2.0]), snap("2026-11-02", [1.0, 3.0, 1.5])])
    r = price_changes(None, h, cursor=encode_cursor(0, None), kinds=["up"])
    assert [c["direction"] for c in r["changes"]] == ["up"] and r["has_more"] is False
    assert decode_cursor(r["next_cursor"])["seq"] == 3
    assert price_changes(None, h, since="2026-11-01", kinds=["down"])["total"] == 2
    with pytest.raises(DealError):
        price_changes(None, h, since="2026-11-01", kinds=["sideways"])


def test_tier_rename_keeps_rate_id_and_config_change_does_not():
    base = {"vendor": "RunPod", "gpu": "H100 PCIe", "vram_gb": 80, "gpu_count": 1, "billing_unit": "hourly"}
    assert rate_id({**base, "tier": "Secure Cloud"}) == rate_id({**base, "tier": "On-demand (Secure Cloud)"})
    assert rate_id({**base, "tier": "On-demand"}) == rate_id({**base, "tier": " on-demand ", "vendor": " runpod ", "vram_gb": "80"})
    assert rate_id({**base, "tier": "On-demand"}) != rate_id({**base, "tier": "Spot"})
    assert rate_id({**base, "tier": "On-demand"}) != rate_id({**base, "tier": "On-demand", "vram_gb": 94})
    assert rate_id({**base, "tier": "On-demand"}) != rate_id({**base, "tier": "On-demand", "gpu_count": 8})
    r1 = {**base, "tier": '1 Month (reserved, "1 mo")'}
    assert rate_id(r1) != rate_id({**base, "tier": '3 Month (reserved, "3 mo")'})
    assert rate_id(r1) == rate_id({**base, "tier": "Reserved, 1 month"})
    h = H.build_history([snap("2026-11-01", [2.0], tier="Secure Cloud"), snap("2026-11-02", [1.0], tier="On-demand (Secure Cloud)")])
    assert len({s["rate_id"] for s in h["series"]}) == 1


# Frozen P78 shape: six 1x min-bill offers, each beside a same-class cheapest-per-GPU peer.
# Exact count lives here so the live feed can have fewer (or more) rows without weakening identity.
_LIUM_MIN_BILL_FIXTURE = []
for _gpu, _vram, _tier in (
    ("H100 SXM", 80, "Marketplace spot node (interruptible)"),
    ("H200", 141, "Marketplace secure node"),
    ("L40S", 48, "Marketplace secure node"),
    ("RTX 5090", 32, "Marketplace secure node"),
    ("RTX PRO 6000 Server", 96, "Marketplace secure node"),
    ("RTX PRO 6000 Server", 96, "Marketplace spot node (interruptible)"),
):
    _base = {"vendor": "Lium", "advertiser": "Lium", "gpu": _gpu, "vram_gb": _vram,
             "gpu_count": 1, "billing_unit": "hourly", "tier": _tier}
    _LIUM_MIN_BILL_FIXTURE.append(_base)
    _LIUM_MIN_BILL_FIXTURE.append({**_base, "tier": f"{_tier} (lowest minimum bill)"})


def _assert_lium_min_bill_ids_distinct(rows, *, require_count=None):
    mb_rows = [r for r in rows if "lowest minimum bill" in (r.get("tier") or "").lower()]
    if require_count is not None:
        assert len(mb_rows) == require_count
    assert len({rate_id(r) for r in rows}) == len(rows)
    assert len({feed_series_key(r) for r in rows}) == len(rows)
    assert len({rate_id(r) for r in mb_rows}) == len(mb_rows)
    assert len({feed_series_key(r) for r in mb_rows}) == len(mb_rows)
    for r in mb_rows:
        peers = [p for p in rows if p is not r
                 and p.get("gpu") == r.get("gpu") and p.get("vram_gb") == r.get("vram_gb")
                 and p.get("gpu_count") == r.get("gpu_count")]
        assert all(rate_id(p) != rate_id(r) for p in peers), r.get("tier")
        assert all(feed_series_key(p) != feed_series_key(r) for p in peers), r.get("tier")
    return mb_rows


def test_lium_lowest_minimum_bill_fixture_has_six_distinct_ids():
    # P78: a 1x "lowest minimum bill" row is a second concurrent offer, not a cosmetic rename
    # of the cheapest-per-GPU marketplace row (same GPU/VRAM/count/tier class).
    base = {"vendor": "Lium", "gpu": "H200", "vram_gb": 141, "gpu_count": 1, "billing_unit": "hourly",
            "tier": "Marketplace secure node"}
    mb = {**base, "tier": "Marketplace secure node (lowest minimum bill)"}
    assert rate_id(base) != rate_id(mb)
    assert rate_id(base) == rate_id({**base, "tier": "marketplace secure node"})  # still rename-stable
    _assert_lium_min_bill_ids_distinct(_LIUM_MIN_BILL_FIXTURE, require_count=6)


def test_lium_lowest_minimum_bill_has_distinct_rate_id():
    # Live feed: whatever min-bill Lium rows are present must keep distinct rate_id and series_key.
    # Do not hardcode a count here; the marketplace set moves (6, then 5, then 4).
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())
    lium = [r for r in feed["rates"] if r.get("advertiser") == "Lium"]
    _assert_lium_min_bill_ids_distinct(lium)


def test_published_history_migrated():
    h = json.loads((ROOT / "api" / "v1" / "gpu-prices" / "history.json").read_text())
    # P92: rekey events (event_type "rekey") sit in changes[] with seq null; last_seq counts sequenced price moves.
    pm = [c for c in h["changes"] if c.get("event_type") != "rekey"]
    assert h["schema"].endswith("/2") and h["last_seq"] == len(pm)
    assert all(c.get("event_id") and c.get("rate_id") and isinstance(c.get("seq"), int) and c.get("snapshot_id") for c in pm)
    # Gauge P92 review (d): price-move seqs are contiguous 1..n and last_seq is their max.
    seqs = sorted(c["seq"] for c in pm)
    assert seqs == list(range(1, len(pm) + 1))
    assert h["last_seq"] == (seqs[-1] if seqs else 0)
    rk = [c for c in h["changes"] if c.get("event_type") == "rekey"]
    for c in rk:
        assert c.get("seq") is None and c.get("seq_null_reason") == "rekey_events_unsequenced"
        assert c.get("old_key") and c.get("new_key") and c.get("old_rate_id")
        assert isinstance(c.get("at"), str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", c["at"])
        assert c["at"] == c.get("date")
        assert c.get("proof") in ("canonical_key_unchanged", "same_node_id", "canonical_key_unchanged+same_node_id")
    assert len({s["rate_id"] for s in h["series"]}) == len(h["series"])
    r = price_changes(None, h, since=h["first_snapshot"])
    assert all(c["key"] and c["event_id"] for c in r["changes"])


def test_series_key_maps_on_demand_casing_to_published_typography():
    # Audit E6 / T41-15: published rates run through normalize_tier ("On-Demand" -> "On-demand").
    # History and the change log must use the same key, or a "new" row fails T41-15 against the feed.
    raw = H.series_key("Massed Compute", "A100", "On-Demand", 80, 1)
    pub = H.series_key("Massed Compute", "A100", "On-demand", 80, 1)
    assert raw == pub == "Massed Compute|A100|On-demand|80|1"
    # Existing snapshot files stay raw; load_snapshots maps the alias on read (same path as other tier aliases).
    snap = {"date": "2026-11-30", "rows": [{
        "key": "Massed Compute|A100|On-Demand|80|1", "vendor": "Massed Compute", "gpu": "A100",
        "tier": "On-Demand", "vram_gb": 80, "gpu_count": 1, "billing_unit": "hourly",
        "price_usd": 1.39, "hourly_usd": 1.39, "status": "ranked",
        "verified_at": "2026-11-29T22:06:56+00:00", "source_url": "https://vm.massedcompute.com/pricing",
    }]}
    import tempfile, json
    from pathlib import Path as P
    with tempfile.TemporaryDirectory() as d:
        (P(d) / "2026-11-30.json").write_text(json.dumps(snap))
        loaded = H.load_snapshots(P(d))
    row = loaded[0]["rows"][0]
    assert row["tier"] == "On-demand"
    assert row["key"] == "Massed Compute|A100|On-demand|80|1"

    # Official snapshot write also stores the canonical typography (vendor files may keep On-Demand).
    written = H.snapshot_rows([{"records": [{
        "vendor": "Massed Compute", "gpu": "A100", "tier": "On-Demand", "vram_gb": 80, "gpu_count": 1,
        "billing_unit": "hourly", "price_usd": 1.39, "hourly_usd": 1.39, "interruptible": False,
        "verified_at": "2026-11-29T22:06:56+00:00", "checked_at": "2026-11-29T22:06:56+00:00",
        "source_url": "https://vm.massedcompute.com/pricing",
    }]}])[0]
    assert written["tier"] == "On-demand"
    assert written["key"] == "Massed Compute|A100|On-demand|80|1"
    assert written["verified_at"] == "2026-11-29T22:06:56+00:00"


def test_mcp_tool_cursor_and_latest_ids(monkeypatch):
    from mcp_server import server
    h = hist201()
    monkeypatch.setattr(server.history_loader, "load", lambda *a, **k: h)
    r = server.get_price_changes(since="2026-11-01", limit=200)
    ids, _, _ = [], None, None
    cur = r["next_cursor"]
    while True:
        p = server.get_price_changes(cursor=cur, limit=200, kinds=["down"])
        assert p["ok"] is True
        ids += [c["event_id"] for c in p["changes"]]
        cur = p["next_cursor"]
        if not p["has_more"]:
            break
    assert len(set(ids)) == 201
    bad = server.get_price_changes(cursor="junk")
    assert bad["ok"] is False and bad["error"]["code"] == "invalid_cursor"
    exp = server.get_price_changes(cursor=encode_cursor(5, "2026-11-02:r_000000000000:down"))
    assert exp["ok"] is False and exp["error"]["code"] == "cursor_expired"
    brief = server.get_price_changes(since="2026-11-01", mode="brief")
    assert brief["ok"] and "next_cursor" in brief and "has_more" in brief and "event_id" in brief["changes"][0]
    latest = json.loads((ROOT / "api" / "v1" / "gpu-price-changes.json").read_text())
    monkeypatch.setattr(server.changes_loader, "load", lambda *a, **k: latest)
    out = server.get_price_changes()
    assert all(c["event_id"].startswith(latest["date"] + ":r_") and c["key"] for c in out["changes"])


def test_spec_pages_accepts_history_v2_and_rejects_unknown(monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    import spec_pages
    feeds = spec_pages.load_feeds()  # committed api/v1 feeds, history is /2
    assert feeds["history"]["schema"].endswith("/2")
    real = json.loads
    monkeypatch.setattr(spec_pages.json, "loads", lambda s, *a, **k: {**real(s), "schema": "lantern-works-gpu-price-history/9"})
    with pytest.raises(SystemExit):
        spec_pages.load_feeds()


def test_generate_seo_pages_runs_against_committed_history(tmp_path):
    import shutil
    import subprocess
    dst = tmp_path / "repo"
    shutil.copytree(ROOT, dst, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", "node_modules"))
    r = subprocess.run([sys.executable, "scripts/generate_seo_pages.py"], cwd=dst, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    assert (dst / "gpu" / "changes" / "index.html").exists()
