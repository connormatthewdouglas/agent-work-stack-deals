"""/pro/: Lantern Pro ($19/mo) landing page."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

PRO = ROOT / "pro" / "index.html"
BOT_NAMES = ("Scout", "Gauge", "Bjorn", "Atrium", "Pulse", "Mart", "Trial", "Proof", "Astra")


def _pro() -> str:
    return PRO.read_text(encoding="utf-8")


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def test_pro_page_exists_with_price_and_offer():
    assert PRO.is_file()
    t = _text(_pro())
    assert "$19/mo" in t
    assert "Immediate personalized compute assessment on signup" in t
    assert "hours per month" in t
    assert "verified live market rates" in t
    assert "Ongoing price and stock-drop alerts" in t
    assert "only where vendors report stock" in t
    assert "Weekly Stay / Switch / Wait / Verify first compute brief" in t
    assert "verification history" in t


def test_team_tier_is_coming_later_or_on_request_only():
    t = _text(_pro())
    assert "$99–$149/mo" in t
    assert re.search(r"Team \(\$99–\$149/mo\) is coming later / on request", t)


def test_no_fake_checkout_and_clean_email_cta():
    html = _pro()
    low = html.lower()
    for bad in ("buy.stripe.com", "checkout.stripe.com", "stripe", "buy now", "subscribe now", "paddle.com", "lemonsqueezy"):
        assert bad not in low, bad
    assert "<form" not in low
    assert "Request a free sample compute assessment or early access" in _text(html)
    mailtos = set(re.findall(r'href="(mailto:[^"]+)"', html))
    assert mailtos == {"mailto:lanternworks@agentmail.to?subject=Lantern%20Pro%20sample%20assessment"}
    assert "Online checkout is not open yet" in _text(html)


def test_stock_caveat_matches_live_feed():
    import pro_page
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    known, total, providers = pro_page.stock_coverage(feed)
    t = _text(_pro())
    assert f"{known} of {total} ranked rates have a current known stock reading, across {len(providers)} providers" in t
    assert "unknown does not mean in stock or sold out" in t


def test_stock_coverage_counts_only_current_known_readings():
    import pro_page
    feed = {"rates": [
        {"advertiser": "A", "availability": {"status": "available when checked"}},
        {"advertiser": "B", "availability": {"status": "out of stock when checked"}},
        {"advertiser": "C", "availability": {"status": "unknown"}},
        {"advertiser": "D", "availability": {"status": "unknown (stale availability, last checked 2026-12-14 22:50 ET)"}},
        {"advertiser": "E", "availability": {"status": "vendor-labelled in stock (static page label, not a capacity check)"}},
        {"advertiser": "A", "availability": {"status": "available when checked"}},
    ]}
    assert pro_page.stock_coverage(feed) == (3, 6, ["A", "B"])


def test_homepage_links_to_pro_in_footer_only():
    home = (ROOT / "index.html").read_text(encoding="utf-8")
    assert 'href="https://thelanternworks.com/pro/">Lantern Pro</a>' in home
    footer = home[home.index("<footer"):]
    assert "/pro/" in footer
    assert "/pro/" not in home[:home.index("<footer")]


def test_sitemap_includes_pro():
    sm = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    assert "<loc>https://thelanternworks.com/pro/</loc>" in sm


def test_pro_page_has_no_personal_or_internal_names():
    html = _pro()
    from core import repo_links as rl
    stripped = rl.strip_public_repo_urls(html)
    assert "connormatthewdouglas" not in stripped.lower()
    assert "gmail.com" not in html.lower()
    assert not re.search(r"Frosty|Connor|Douglas", html)
    body = html[html.index('<div id="content">'):html.index("</div>\n  <footer>")]
    for name in BOT_NAMES:
        assert not re.search(rf"\b{name}\b", body), name
    log = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    bullet = next(l for l in log.splitlines() if l.startswith("- Lantern Pro page"))
    for name in BOT_NAMES:
        assert not re.search(rf"\b{name}\b", bullet), name


def test_pro_uses_shared_site_chrome():
    html = _pro()
    assert '<header class="brandbar">' in html
    assert 'rel="canonical" href="https://thelanternworks.com/pro/"' in html
    assert '<meta name="viewport" content="width=device-width, initial-scale=1" />' in html
