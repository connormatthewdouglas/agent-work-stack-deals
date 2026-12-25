"""SEO batch 4 per-vendor egress pages: Pulse copy, live feed tables, hub links, meta length."""
from pathlib import Path
import html as html_lib
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from seo_batch4 import vendors as V  # noqa: E402
from seo_batch4 import build_pages as B  # noqa: E402
from core import repo_links as _rl  # noqa: E402  (privacy checks exempt only the public repo URL)

FORBIDDEN = re.compile(
    r"github\.com|connormatthewdouglas|/workspace/|/home/|Frosty Condor|Connor Douglas|\bdelve\b",
    re.I,
)
SLUGS = [f"does-{ven['key']}-charge-egress" for ven in V.VENDORS]
PAGES = [ROOT / "hidden-costs" / slug / "index.html" for slug in SLUGS]

README_BEFORE = (
    "Ask one question, get cited prices: a free, read-only MCP server and JSON API that compare"
)
README_AFTER_OPEN = (
    "Free MCP server for GPU cloud rental prices, price changes and deals. "
    "The local uvx package is read-only; the hosted endpoint adds optional price watches and alerts."
)


def test_ten_vendor_pages_exist_with_short_meta():
    assert len(V.VENDORS) == 10
    assert len(PAGES) == 10
    for ven, path in zip(V.VENDORS, PAGES):
        assert path.is_file(), path
        page = path.read_text(encoding="utf-8")
        assert FORBIDDEN.search(_rl.strip_public_repo_urls(page)) is None, f"forbidden string in {path}"
        assert "Lantern Works" in page
        m = re.search(r'<meta name="description" content="([^"]*)"', page)
        assert m, f"missing meta description in {path}"
        desc = html_lib.unescape(m.group(1))
        assert len(ven["meta"]) <= 160, (ven["key"], len(ven["meta"]))
        assert len(desc) <= 160, (ven["key"], len(desc), desc)
        assert desc == ven["meta"]
        # short answer and a quoted vendor statement survive into HTML
        assert ven["name"] in page
        assert "/hidden-costs/gpu-egress-fees/" in page
        assert "/hidden-costs/h100-100-hour-true-cost/" in page


def test_aws_next_40_tb_prints_unrounded():
    assert B.usd("0.0850000000") == "$0.085"
    assert B.usd("0.0900000000") == "$0.09"
    page = (ROOT / "hidden-costs" / "does-aws-charge-egress" / "index.html").read_text(encoding="utf-8")
    assert "$0.085" in page
    # HTML may put the whole list on one line; inspect only the Next 40 TB item.
    m40 = re.search(r"<li>Next 40 TB[^<]*</li>", page)
    assert m40, "missing Next 40 TB item"
    n40 = m40.group(0)
    assert "$0.085" in n40 and "$0.09" not in n40, n40


def test_hub_and_egress_page_link_each_vendor():
    hub = (ROOT / "hidden-costs" / "index.html").read_text(encoding="utf-8")
    egress = (ROOT / "hidden-costs" / "gpu-egress-fees" / "index.html").read_text(encoding="utf-8")
    sitemap = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    for ven in V.VENDORS:
        path = ven["slug"]  # /hidden-costs/does-.../
        assert path in hub, ven["key"]
        assert path in egress, ven["key"]
        assert f"https://thelanternworks.com{path}" in sitemap, ven["key"]


def test_readme_opening_distinguishes_local_and_hosted():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    paras = [p.strip() for p in text.split("\n\n") if p.strip() and not p.strip().startswith("#")]
    opening = paras[0]
    assert README_AFTER_OPEN in opening
    assert README_BEFORE not in text.split("##", 1)[0]
    assert "hosted endpoint adds optional price watches and alerts" in opening
    assert opening.startswith("Free MCP server")
