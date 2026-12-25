"""Relaunch GPU price movers report: /reports/gpu-prices-that-moved-relaunch-2026-12/ (cleared copy, 2026-12-24)."""
import hashlib
import html
import json
import re
from collections import Counter
from pathlib import Path
from core import repo_links as _rl  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SLUG = "gpu-prices-that-moved-relaunch-2026-12"
URL = f"https://thelanternworks.com/reports/{SLUG}/"
SRC = ROOT / "data" / "reports" / f"{SLUG}.md"
PAGE = ROOT / "reports" / SLUG / "index.html"
CLEARED_SHA256 = "ddd86eaf742600fbaae7c0961e5c331b2adbebd650a334d4daf30c9951d92ebf"


def _body_md() -> str:
    return SRC.read_text(encoding="utf-8").split("\n---\n", 1)[1]


def _flat(s: str) -> str:
    return re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", s)))


def test_source_is_the_cleared_copy():
    assert hashlib.sha256(SRC.read_bytes()).hexdigest() == CLEARED_SHA256


def test_page_head_and_breadcrumbs():
    t = PAGE.read_text(encoding="utf-8")
    assert "<title>GPU prices that moved across the December 2026 feed freeze (relaunch update) | Lantern Works</title>" in t
    assert ('<meta name="description" content="Which tracked GPU rental prices moved between the last pre-freeze snapshot '
            '(2026-12-16) and the first refreshed snapshot, with on-demand, spot and marketplace rows kept separate." />') in t
    assert f'<link rel="canonical" href="{URL}" />' in t
    assert '<meta name="robots" content="index,follow" />' in t
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', t, re.S)
    crumbs = [json.loads(b) for b in blocks if '"BreadcrumbList"' in b]
    assert len(crumbs) == 1
    items = crumbs[0]["itemListElement"]
    assert [i["position"] for i in items] == [1, 2, 3]
    assert items[1]["item"] == "https://thelanternworks.com/reports/"
    assert items[2]["item"] == URL
    assert t.count("<h1>") == 1
    assert "<h1>GPU prices that moved across the December 2026 feed freeze</h1>" in t


def test_every_source_cell_and_line_is_rendered_exactly():
    pt = _flat(PAGE.read_text(encoding="utf-8"))
    checked = 0
    for line in _body_md().splitlines():
        s = line.strip()
        if not s or s.startswith("```") or re.match(r"^\|[\s\-|:]+\|$", s):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")] if s.startswith("|") else [re.sub(r"^(#{1,4}|-)\s+", "", s)]
        for c in cells:
            n = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", c).replace("**", "").replace("`", "")
            n = re.sub(r"\s+", "", n)
            if n:
                checked += 1
                assert n in pt, c
    for blk in re.findall(r"```\n(.*?)\n```", _body_md(), re.S):
        assert re.sub(r"\s+", "", blk) in pt
    assert checked > 1300


def test_numbers_links_and_movers_ctas_match_source():
    md = _body_md()
    t = PAGE.read_text(encoding="utf-8")
    pb = t[t.index("<h1>"):t.index('<script type="application/ld+json">')]
    numre = r"\d+(?:[.:\-]\d+)*%?"
    src = Counter(re.findall(numre, md))
    # Keep link targets (vendor source URLs carry query numbers) as well as visible text.
    with_hrefs = re.sub(r'<a href="([^"]+)">', r" \1 ", pb)
    got = Counter(re.findall(numre, html.unescape(re.sub(r"<[^>]+>", " ", with_hrefs))))
    got -= Counter({"2026-12-16": 1})  # build-time H3 over the baseline table
    assert not (src - got), dict(src - got)
    assert md.count("?ref=movers") == 2 and t.count("?ref=movers") == 2
    assert 'href="https://thelanternworks.com/for-agents/?ref=movers"' in t
    assert "mcp.lantern-works.workers.dev/mcp?ref=movers" in t
    src_links = Counter(re.findall(r"\]\((https?://[^)]+)\)", md))
    page_links = Counter(u for u in re.findall(r'href="([^"]+)"', pb)
                         if u not in ("https://thelanternworks.com/", "https://thelanternworks.com/reports/"))
    assert not (src_links - page_links)
    # key figures
    for tok in ("+230.8%", "-81.7%", "$0.866", "$0.4755", "$1.4006", "2026-12-16T04:31:18Z", "2026-12-24T22:51:01Z",
                "<strong>68</strong>", "59 rows newly ranked", "53 rows ranked at baseline"):
        assert tok in t, tok


def test_baseline_table_has_its_own_heading_and_fences_are_pre():
    t = PAGE.read_text(encoding="utf-8")
    h3 = "<h3>Cheapest single-GPU rates at the 2026-12-16 baseline snapshot</h3>"
    assert t.count(h3) == 1
    live = t.index("<h2>What the live feed covers (2026-12-24T22:51:01Z)</h2>")
    intro = t.index("Cheapest single-GPU rates at the baseline snapshot, by bucket.")
    assert live < t.index(h3) < intro < t.index("<h2>Across the freeze window")
    assert t.count("<table") == _body_md().count("\n|---")
    assert t.count("<pre><code>") == 2
    assert "```" not in t


def test_public_hygiene():
    t = PAGE.read_text(encoding="utf-8")
    assert not re.search(r"\b(Scout|Gauge|Bjorn|Atrium|Pulse|Mart|Trial)\b", t)
    # REPO_LINKS=github: the header "Star on GitHub" link is the approved public repo URL; nothing else is exempt.
    t = _rl.strip_public_repo_urls(t)
    assert not re.search(r"Connor|Douglas|Frosty|\{\{|\bDRAFT\b|not published|canonical_note|/workspace/", t, re.I)


def test_listed_on_reports_index_sitemap_once_and_llms():
    idx = (ROOT / "reports" / "index.html").read_text(encoding="utf-8")
    assert idx.count(f'href="{URL}"') == 1
    assert idx.index(URL) < idx.index("https://thelanternworks.com/reports/cheapest-l40s-week-of-2026-11-23/")
    sm = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    assert sm.count(f"<loc>{URL}</loc>") == 1
    assert re.search(rf"<loc>{re.escape(URL)}</loc><lastmod>\d{{4}}-\d{{2}}-\d{{2}}</lastmod>", sm)
    ll = (ROOT / "llms.txt").read_text(encoding="utf-8")
    assert ll.count(f"]({URL})") == 1
    reports_sec = ll[ll.index("## Reports"):]
    assert f"]({URL})" in reports_sec.split("\n## ", 1)[0]
