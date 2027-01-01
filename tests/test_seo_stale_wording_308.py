"""Pulse SEO audit 2026-12-24, section 6: dated 'today' wording, wider stale banner, absolute read times,
digest description, and the /for-agents/ SKILL link."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import checked_dates  # noqa: E402
import spec_pages  # noqa: E402
import check_internal_links  # noqa: E402
import stale_feed_banner as sfb  # noqa: E402

FEED = json.loads((ROOT / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))
RENTAL = sorted((ROOT / "gpu").glob("*-rental-price/index.html"))
DATE = r"[A-Z][a-z]{2} \d{1,2}(?:\u2013\d{1,2}|, \d{4} \u2013 [A-Z][a-z]{2} \d{1,2}| \u2013 [A-Z][a-z]{2} \d{1,2})?"
# Smallest rental-page set seen (Dec 15, 2026). The live set grows as models are added (21 on Dec 24), so the
# exact set is derived from the generator below; this floor only stops the checks from passing on an empty set.
MIN_RENTAL_PAGES = 19


def _generator_rental_pages() -> set[Path]:
    """The /gpu/<model>-rental-price/ pages scripts/spec_pages.py builds for the committed feed."""
    feeds = spec_pages.load_feeds()
    quals = spec_pages.qualifying_families(spec_pages.rankable(feeds["prices"]), feeds["prices"])
    return {ROOT / "gpu" / f"{spec_pages.slug(fam)}-rental-price" / "index.html" for fam in quals}


def _read(p) -> str:
    return Path(p).read_text(encoding="utf-8")


def _head(t: str) -> tuple[str, str, str]:
    title = re.search(r"<title>(.*?)</title>", t).group(1)
    desc = re.search(r'name="description" content="(.*?)"', t).group(1)
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", t, re.S).group(1)
    return title, desc, h1


def test_checked_range_formats():
    rows = [{"verified_at": "2026-12-14T10:00:00Z"}, {"verified_at": "2026-12-15T10:00:00Z"}]
    assert checked_dates.checked_phrase(rows) == "prices checked Dec 14\u201315, 2026"
    assert checked_dates.checked_range_short(rows) == "Dec 14\u201315"
    assert checked_dates.checked_range([{"verified_at": "2026-12-15T10:00:00Z"}]) == "Dec 15, 2026"


def test_no_today_in_home_or_rental_titles_h1_descriptions():
    assert len(RENTAL) >= MIN_RENTAL_PAGES, len(RENTAL)
    # Every rental page the generator builds is on disk, and no stray rental page is left behind.
    assert set(RENTAL) == _generator_rental_pages()
    assert len(_generator_rental_pages()) >= MIN_RENTAL_PAGES
    for p in [ROOT / "index.html", *RENTAL]:
        t = _read(p)
        title, desc, h1 = _head(t)
        for field in (title, desc, h1):
            assert not re.search(r"\btoday\b", field, re.I), (p, field)
        for meta in re.findall(r'(?:property="og:|name="twitter:)(?:title|description)" content="([^"]*)"', t):
            assert not re.search(r"\btoday\b", meta, re.I), (p, meta)


def test_dated_wording_matches_feed_check_dates():
    expected = checked_dates.checked_range(FEED["rates"], FEED["feed_updated_at"])
    short = checked_dates.checked_range_short(FEED["rates"], FEED["feed_updated_at"])
    title, desc, _ = _head(_read(ROOT / "index.html"))
    assert title == f"Cheapest GPU prices, checked {short} | Lantern Works"
    assert f"(checked {short})" in desc
    for p in RENTAL:
        title, desc, h1 = _head(_read(p))
        if not title.startswith("Cheapest"):
            continue
        assert re.fullmatch(rf"Cheapest .+ among tracked providers, {DATE}", title), (p, title)
        assert re.search(rf"among tracked providers \((?:checked )?{DATE}\)", desc), (p, desc)
        assert re.search(rf"\(prices checked {DATE}, \d{{4}}\)</h1>|\(prices checked {DATE}, \d{{4}}\)", h1), (p, h1)
    h_title, _, h_h1 = _head(_read(ROOT / "gpu/h100-rental-price/index.html"))
    assert h_title == f"Cheapest H100 among tracked providers, {short}"
    assert h_h1 == f"Cheapest H100 rental among tracked providers (prices checked {expected})"


def test_cheapest_pages_have_no_today_claims():
    for p in (ROOT / "gpu").glob("cheapest-*-rental/index.html"):
        title, desc, h1 = _head(_read(p))
        assert not any(re.search(r"\btoday\b", f, re.I) for f in (title, desc, h1)), p


def test_stale_banner_covers_gpu_cost_and_compare_pages():
    targets = {p.relative_to(ROOT).as_posix() for p in sfb.target_pages(ROOT)}
    for rel in ("index.html", "gpu/index.html", "gpu/price-comparison/index.html", "cost/index.html"):
        assert rel in targets, rel
    for sub in ("cost", "compare"):
        pages = list((ROOT / sub).glob("**/index.html"))
        assert pages, sub
        for p in pages:
            rel = p.relative_to(ROOT).as_posix()
            assert rel in targets, rel
    for rel in targets:
        t = _read(ROOT / rel)
        assert t.count('id="feed-stale-banner"') == 1, rel
        assert "<!-- feed-stale-js -->" in t, rel
        assert 'role="alert"' in t, rel


def test_no_relative_read_ago_in_static_pages():
    ago = re.compile(r">\s*read \d+\s*[mhd] ago\s*<|·\s*read \d+\s*[mhd] ago")
    hits = []
    for sub in ("gpu", "compare", "cost", "reports"):
        for p in (ROOT / sub).rglob("*.html"):
            if ago.search(_read(p)):
                hits.append(p.relative_to(ROOT).as_posix())
    assert hits == [], hits
    sample = _read(ROOT / "gpu/h100-rental-price/index.html")
    m = re.search(r'<time datetime="(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}):\d{2}Z">read (\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}) UTC</time>', sample)
    assert m and m.group(1) == m.group(3) and m.group(2) == m.group(4)


def test_digest_description_uses_latest_windows_and_digest_date():
    t = _read(ROOT / "gpu/digest/index.html")
    day = re.search(r"Digest data through (\d{4}-\d{2}-\d{2})", t).group(1)
    desc = re.search(r'name="description" content="([^"]*)"', t).group(1)
    assert "this week and today" not in desc
    assert f"in the latest daily and 7-day windows (data through {day})" in desc


def test_for_agents_skill_link_avoids_308():
    t = _read(ROOT / "for-agents/index.html")
    assert "skills/lantern-works-deals/SKILL.html" not in t
    assert 'href="https://thelanternworks.com/skills/lantern-works-deals/SKILL"' in t
    assert check_internal_links.resolve("/skills/lantern-works-deals/SKILL")
    assert not check_internal_links.resolve("/skills/lantern-works-deals/NOPE")
