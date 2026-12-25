"""SEO batch 3 hidden-cost pages: frozen Pulse copy, trimmed H100 meta, no forbidden strings."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import seo_batch3_pages as b3  # noqa: E402
from core import repo_links as _rl  # noqa: E402  (privacy checks exempt only the public repo URL)

FORBIDDEN = re.compile(r"github\.com|connormatthewdouglas|/workspace/|/home/|Frosty Condor|Connor Douglas|\bdelve\b", re.I)
PAGES = [
    ROOT / "hidden-costs" / "index.html",
    ROOT / "hidden-costs" / "gpu-egress-fees" / "index.html",
    ROOT / "hidden-costs" / "spot-interruption-verda-saladcloud" / "index.html",
    ROOT / "hidden-costs" / "h100-100-hour-true-cost" / "index.html",
]
OLD_H100_META = (
    "What 100 GPU-hours on one H100 costs once egress and storage are counted, for a set of 7 providers "
    "whose egress and storage terms we cite, one standard on-demand H100 row each; other tracked H100 rows "
    "aren't priced here. Stated assumptions, feed dated 2026-11-28, vendor pages cited. Lowest fully priced "
    "total of these 7: $299.00. Community and marketplace tiers are listed separately."
)


def test_h100_meta_is_trimmed_and_keeps_claims():
    html = (ROOT / "hidden-costs" / "h100-100-hour-true-cost" / "index.html").read_text(encoding="utf-8")
    m = re.search(r'<meta name="description" content="([^"]*)"', html)
    assert m, "missing meta description"
    desc = m.group(1)
    assert len(desc) <= 160, len(desc)
    assert desc == b3.H100_META
    assert "$299.00" in desc and "7 providers" in desc and "100 GPU-hours" in desc
    assert "standard on-demand" in desc
    assert len(OLD_H100_META) > 160
    # stored markdown is still Pulse's verbatim text (meta trim is HTML-only)
    md = (ROOT / "data" / "hidden-costs" / "h100-100-hour-true-cost.md").read_text(encoding="utf-8")
    assert OLD_H100_META in md


def test_built_pages_exist_and_are_clean():
    for p in PAGES:
        assert p.is_file(), p
        t = p.read_text(encoding="utf-8")
        assert FORBIDDEN.search(_rl.strip_public_repo_urls(t)) is None, f"forbidden string in {p}"
        assert "Lantern Works" in t


def test_hub_and_internal_links():
    hub = (ROOT / "hidden-costs" / "index.html").read_text(encoding="utf-8")
    for slug in ("gpu-egress-fees", "spot-interruption-verda-saladcloud", "h100-100-hour-true-cost"):
        assert f"/hidden-costs/{slug}/" in hub
    cost = (ROOT / "cost" / "h100-100-hours" / "index.html").read_text(encoding="utf-8")
    assert "/hidden-costs/h100-100-hour-true-cost/" in cost
    meth = (ROOT / "methodology" / "index.html").read_text(encoding="utf-8")
    assert "/hidden-costs/" in meth
    sitemap = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    for path in ("/hidden-costs/", "/hidden-costs/gpu-egress-fees/",
                 "/hidden-costs/spot-interruption-verda-saladcloud/",
                 "/hidden-costs/h100-100-hour-true-cost/"):
        assert f"https://thelanternworks.com{path}" in sitemap


def test_key_claims_present_in_built_html():
    egress = (ROOT / "hidden-costs" / "gpu-egress-fees" / "index.html").read_text(encoding="utf-8")
    assert "14 of 34 state no egress fee" in egress
    assert "9 publish a price" in egress
    assert "1 is free in-region only" in egress
    assert "10 have no published statement found as of 2026-11-28" in egress
    h100 = (ROOT / "hidden-costs" / "h100-100-hour-true-cost" / "index.html").read_text(encoding="utf-8")
    assert "$299.00" in h100
    assert "2026-11-28T20:40:25Z" in h100 or "Nov 28, 2026" in h100
    inter = (ROOT / "hidden-costs" / "spot-interruption-verda-saladcloud" / "index.html").read_text(encoding="utf-8")
    assert "No published statement found as of 2026-11-28" in inter
