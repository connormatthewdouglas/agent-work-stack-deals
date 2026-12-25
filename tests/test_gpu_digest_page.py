"""/gpu/digest/: the HTML view of the GPU price-moves digest.

Figures are compared with api/v1/gpu-price-digest.json at test time (nothing hardcoded), and the empty,
thin and one-sided cases are built from synthetic digests so the honest wording is pinned.
"""
from __future__ import annotations

import copy
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import generate_seo_pages as gen  # noqa: E402
import gpu_digest_page as dp  # noqa: E402
from core import repo_links as _rl  # noqa: E402  (privacy checks exempt only the public repo URL)

DIGEST = json.loads((ROOT / "api/v1/gpu-price-digest.json").read_text(encoding="utf-8"))
PRICES = json.loads((ROOT / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))
PAGE = (ROOT / "gpu/digest/index.html").read_text(encoding="utf-8")


def _body(html: str) -> str:
    return html.split('<nav class="crumbs">', 1)[1]


def _model(digest=DIGEST, pages=lambda g: f"{gen.BASE}/gpu/x/"):
    return dp.build_model(digest, PRICES, pages)


def _render(digest) -> str:
    return dp.render(gen, _model(digest))


def _digest(weekly_moves=(), daily_moves=()):
    d = copy.deepcopy(DIGEST)
    d["weekly"]["moves"] = list(weekly_moves)
    d["weekly"]["count"] = len(weekly_moves)
    d["daily"]["moves"] = list(daily_moves)
    d["daily"]["count"] = len(daily_moves)
    return d


def _move(i, start, end, vendor="Lium", gpu="H100"):
    return {"rank": i, "vendor": vendor, "gpu": gpu, "tier": "On-demand", "gpu_count": 1, "start_usd": start, "end_usd": end,
            "pct": round((end - start) / start * 100, 1), "verified_at": PRICES["feed_updated_at"], "source_url": None}


def test_model_matches_digest_feed_row_for_row():
    m = _model()
    for s in m["sections"]:
        block = DIGEST[s["period"]]
        want = [(x["vendor"], x["gpu"], x["start_usd"], x["end_usd"], x["pct"]) for x in block["moves"]]
        got = [(r["vendor"], r["gpu"], r["start"], r["end"], r["pct"]) for r in s["rises"] + s["drops"]]
        assert sorted(got) == sorted(want)
        assert all(r["delta"] > 0 for r in s["rises"]) and all(r["delta"] < 0 for r in s["drops"])
        assert s["considered"] == block["considered"]


def test_committed_page_shows_every_move_with_old_new_change_pct_and_age():
    body = _body(PAGE)
    for period in ("weekly", "daily"):
        for x in DIGEST[period]["moves"]:
            start, end = dp._money(x["start_usd"]), dp._money(x["end_usd"])
            assert f"{start} → {end}" in body, (x["vendor"], x["gpu"])
            assert dp._signed_pct(x["pct"]) in body
            assert dp._signed_money(round(x["end_usd"] - x["start_usd"], 6)) in body
    assert body.count("age at feed update:") == sum(len(DIGEST[p]["moves"]) for p in ("weekly", "daily"))
    assert DIGEST["weekly"]["window_start"] in body and DIGEST["weekly"]["window_end"] in body
    assert dp.et(PRICES["feed_updated_at"]) in body
    assert "among tracked providers" in body


def test_links_go_to_existing_gpu_pages_and_vendor_pricing_pages():
    vendors = {v["vendor"]: v["source_url"] for v in PRICES["vendors"]}
    hrefs = set(re.findall(r'href="([^"]+)"', _body(PAGE)))
    for period in ("weekly", "daily"):
        for x in DIGEST[period]["moves"]:
            if vendors.get(x["vendor"]):
                assert vendors[x["vendor"]].replace("&", "&amp;") in hrefs or vendors[x["vendor"]] in hrefs
    for h in hrefs:
        m = re.fullmatch(re.escape(gen.BASE) + r"/(gpu/[a-z0-9-]+-rental-price)/", h)
        if m:
            assert (ROOT / m.group(1) / "index.html").is_file(), h
    # no referral or affiliate redirect on this page
    assert "sponsored" not in _body(PAGE).split("<h2>Feeds", 1)[0]


def test_feed_links_and_install_block_come_last():
    body = _body(PAGE)
    for url in ("/api/v1/gpu-price-digest.json", "/api/v1/gpu-price-digest.xml", "/gpu/changes.xml"):
        assert gen.BASE + url in body
    assert body.index("<h2>Feeds") < body.index("<h2>Get these moves from the MCP server")
    tail = body.split("<h2>Get these moves from the MCP server", 1)[1]
    assert "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=gpu-digest" in tail
    assert "uvx lantern-works-deals-mcp" in tail
    assert "get_price_moves(" in tail and "period=" in tail


def test_install_block_is_the_last_h2_on_the_page():
    h2s = re.findall(r"<h2>(.*?)</h2>", _body(PAGE))
    assert h2s[-1] == "Get these moves from the MCP server"


def test_empty_digest_says_so_and_does_not_pad():
    html = _render(_digest())
    assert html.count("The digest is empty for this period") == 2
    assert "<table" not in html and "Biggest rises" not in html


def test_thin_digest_is_called_thin_and_one_sided_windows_are_stated():
    html = _render(_digest(weekly_moves=[_move(1, 1.0, 1.2)], daily_moves=[_move(1, 2.0, 1.5)]))
    assert html.count("Thin window") == 2
    assert "No drops in this window." in html and "No rises in this window." in html


def test_enough_moves_is_not_called_thin():
    moves = [_move(i + 1, 1.0, 1.0 + 0.1 * (i + 1)) for i in range(dp.THIN_BELOW)]
    assert "Thin window" not in _render(_digest(weekly_moves=moves))


# Frozen clock shared by the date-label tests. Inputs are derived from this
# instant (not the wall clock) so the cases stay consistent if the fixture moves.
# 2026-11-28 12:54:19 UTC is standard time in America/New_York.
FROZEN_NOW = datetime(2026, 11, 28, 12, 54, 19, tzinfo=timezone.utc)
_NY = ZoneInfo("America/New_York")


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_et_label_follows_daylight_saving():
    est = FROZEN_NOW
    edt = FROZEN_NOW.replace(month=7, day=1, hour=16, minute=5, second=0)
    crosses = FROZEN_NOW.replace(hour=0, minute=30, second=0)
    assert est.astimezone(_NY).dst() == timedelta(0)
    assert edt.astimezone(_NY).dst() != timedelta(0)
    assert dp.et(_iso(est)) == "Nov 28, 2026, 7:54 AM ET"  # EST
    assert dp.et(_iso(edt)) == "Jul 1, 2026, 12:05 PM ET"  # EDT
    assert dp.et(_iso(crosses)) == "Nov 27, 2026, 7:30 PM ET"
    assert dp.et(None) == "unknown"


def test_age_is_measured_against_the_feed_stamp_not_the_clock():
    ref = _iso(FROZEN_NOW)
    assert dp.age_label(_iso(FROZEN_NOW - timedelta(minutes=38)), ref) == "38 min"
    assert dp.age_label(_iso(FROZEN_NOW - timedelta(hours=7, minutes=4)), ref) == "7 h 4 min"
    assert dp.age_label(_iso(FROZEN_NOW - timedelta(days=2, hours=18, minutes=3)), ref) == "2 d 18 h"
    assert dp.age_label(None, ref) == "unknown"
    assert dp.age_label(_iso(FROZEN_NOW + timedelta(hours=11, minutes=5, seconds=41)), ref) == "checked after feed update"


def test_unknown_digest_schema_fails_closed(monkeypatch, tmp_path):
    (tmp_path / "gpu-price-digest.json").write_text(json.dumps({"schema": "lantern-works-gpu-price-digest/99"}))
    monkeypatch.setattr(dp, "API", tmp_path)
    with pytest.raises(SystemExit):
        dp.load_digest()


def _reset_lastmod_caches() -> None:
    gen._SITEMAP_GIT_DATE_CACHE.clear()
    gen._SITEMAP_DEAL_DATES = None
    gen._SITEMAP_DEALS_FEED_DAY = False
    gen._SITEMAP_GPU_FEED_DAY = False
    gen._SITEMAP_RECEIPTS_DATES = None


def _write_feed_tree(root: Path, *, feed_updated_at: str, weekly_end: str, daily_date: str) -> None:
    api = root / "api" / "v1"
    api.mkdir(parents=True, exist_ok=True)
    (api / "gpu-prices.json").write_text(
        json.dumps({"feed_updated_at": feed_updated_at}), encoding="utf-8"
    )
    (api / "gpu-price-digest.json").write_text(
        json.dumps({"weekly": {"window_end": weekly_end}, "daily": {"date": daily_date}}),
        encoding="utf-8",
    )
    (api / "gpu-price-changes.json").write_text(
        json.dumps({"date": daily_date}), encoding="utf-8"
    )


def _freeze_utc(monkeypatch, when: datetime) -> None:
    """Patch generate_seo_pages.datetime so now/utcnow cannot move lastmod."""

    class _FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return when if tz is None else when.astimezone(tz)

        @classmethod
        def utcnow(cls):
            return when.replace(tzinfo=None)

    monkeypatch.setattr(gen, "datetime", _FrozenDateTime)


def test_sitemap_lists_the_page_with_the_digest_content_date_never_in_the_future(tmp_path, monkeypatch):
    """Digest lastmod is the feed/digest content date, never the wall clock.

    Built from a fixed feed (not the committed sitemap or today's UTC date) so
    the case stays valid after a UTC midnight rollover during scout-import.
    """
    feed_at = "2026-11-29T23:50:00Z"
    feed_day = "2026-11-29"
    _write_feed_tree(tmp_path, feed_updated_at=feed_at, weekly_end=feed_day, daily_date=feed_day)
    monkeypatch.setattr(gen, "ROOT", tmp_path)
    _reset_lastmod_caches()
    try:
        lastmod = gen.sitemap_lastmod_for_loc("https://thelanternworks.com/gpu/digest/")
        assert lastmod == feed_day
        assert lastmod <= feed_at[:10]
        assert lastmod <= feed_day
    finally:
        _reset_lastmod_caches()


def test_working_tree_digest_sitemap_lastmod_is_not_after_the_feed_day():
    """Working-tree sitemap (after generate / scout-import) must not outrun the feed day."""
    sm = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    block = sm.split("<loc>https://thelanternworks.com/gpu/digest/</loc>", 1)[1].split("</url>", 1)[0]
    lastmod = re.search(r"<lastmod>(.*?)</lastmod>", block).group(1)
    feed_day = PRICES["feed_updated_at"][:10]
    days = [d for d in (DIGEST["weekly"]["window_end"], DIGEST["daily"]["date"]) if d]
    _reset_lastmod_caches()
    assert lastmod == gen.sitemap_lastmod_for_loc("https://thelanternworks.com/gpu/digest/")
    assert lastmod <= feed_day
    if days:
        assert lastmod <= max(days)


def test_digest_lastmod_stays_on_feed_day_past_utc_midnight(tmp_path, monkeypatch):
    """After 00:00Z, lastmod stays on the feed day even if digest dates jumped to today.

    scout-import's sync_today_snapshot.py stamps snapshots with UTC today, then
    the digest window_end/date become that day while feed_updated_at is still
    yesterday (2026-11-29T23:50Z). Lastmod must not follow the wall clock.
    """
    feed_at = "2026-11-29T23:50:00Z"
    _write_feed_tree(
        tmp_path,
        feed_updated_at=feed_at,
        weekly_end="2026-11-30",
        daily_date="2026-11-30",
    )
    monkeypatch.setattr(gen, "ROOT", tmp_path)
    _freeze_utc(monkeypatch, datetime(2026, 11, 30, 0, 30, tzinfo=timezone.utc))
    _reset_lastmod_caches()
    try:
        lastmod = gen.sitemap_lastmod_for_loc("https://thelanternworks.com/gpu/digest/")
        assert lastmod == "2026-11-29"
        assert lastmod <= feed_at[:10]
        for loc in (
            "https://thelanternworks.com/api/v1/gpu-price-digest.json",
            "https://thelanternworks.com/api/v1/gpu-price-digest.xml",
            "https://thelanternworks.com/gpu/changes/",
            "https://thelanternworks.com/api/v1/gpu-price-changes.json",
        ):
            assert gen.sitemap_lastmod_for_loc(loc) == "2026-11-29", loc
    finally:
        _reset_lastmod_caches()


def test_page_is_linked_from_gpu_hub_changes_page_and_llms_txt():
    url = "https://thelanternworks.com/gpu/digest/"
    for f in ("gpu/index.html", "gpu/changes/index.html", "llms.txt"):
        assert url in (ROOT / f).read_text(encoding="utf-8"), f


def test_page_credits_lantern_works_and_keeps_private_names_off():
    low = _rl.strip_public_repo_urls(PAGE).lower()
    for bad in ("frosty", "condor", "connor", "/workspace/", "/home/box"):
        assert bad not in low, bad
    assert "Lantern Works" in PAGE


def test_page_is_written_by_spec_pages_after_the_changes_page():
    src = (ROOT / "scripts" / "spec_pages.py").read_text(encoding="utf-8")
    assert src.index("write_changes(gen, feeds)") < src.index("gpu_digest_page.write(gen, feeds, quals)")

def test_page_and_source_do_not_claim_prices_are_checked_daily():
    """Gauge B1: cadence must not claim a daily check when some rows are days old."""
    src = (ROOT / "scripts" / "gpu_digest_page.py").read_text(encoding="utf-8")
    page = (ROOT / "gpu" / "digest" / "index.html").read_text(encoding="utf-8")
    assert "checked daily" not in src.lower()
    assert "checked daily" not in page.lower()
    assert "Each price shows when it was last checked and can change after that time." in src
    assert "Each price shows when it was last checked and can change after that time." in page
