#!/usr/bin/env python3
"""Generate Pulse SEO batch-4 per-vendor egress pages from Gauge-GO'd facts + the live feed.

Writes /hidden-costs/does-<vendor>-charge-egress/ for the ten Pulse vendors.
Vendor quotes, scope and meta descriptions are frozen in scripts/seo_batch4/vendors.py
(Pulse, read 2026-11-29, Gauge GO including AWS $0.085 unrounded). GPU-hour tables
and feed_updated_at are computed from api/v1/gpu-prices.json at generate time.
Generated markdown (for Pulse's check.py) is written to data/hidden-costs/batch4/pages/
and must not be hand-edited.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import reports_page
import seo_batch1_pages
import seo_batch3_pages
from seo_batch4 import build_pages as B
from seo_batch4 import vendors as V

ROOT = Path(__file__).resolve().parents[1]
import sys as _sys
if str(ROOT) not in _sys.path:
    _sys.path.insert(0, str(ROOT))
from core import repo_links as _repo_links  # owner-name checks exempt only the public repo URL
MD_ROOT = ROOT / "data" / "hidden-costs" / "batch4" / "pages"
FORBIDDEN = re.compile(
    r"github\.com|connormatthewdouglas|/workspace/|/home/|Frosty Condor|Connor Douglas|\bdelve\b",
    re.I,
)

VENDOR_SLUGS = tuple(f"does-{ven['key']}-charge-egress" for ven in V.VENDORS)


def load_prices() -> dict:
    path = ROOT / "api" / "v1" / "gpu-prices.json"
    return json.loads(path.read_text(encoding="utf-8"))


def vendor_nav(gen) -> str:
    items = "".join(
        f'<li><a href="{gen.BASE}{ven["slug"]}">{gen.esc("Does " + ven["name"] + " charge for egress?")}</a></li>'
        for ven in V.VENDORS
    )
    return (
        "  <h2>Per-vendor egress</h2>\n"
        "  <p>A closer look at ten vendors from the egress survey:</p>\n"
        f"  <ul>{items}</ul>\n"
    )


def see_also(gen, current: str) -> str:
    links = [
        ("hidden-costs/", "Hidden costs"),
        ("hidden-costs/gpu-egress-fees/", "GPU egress fees"),
        ("hidden-costs/spot-interruption-verda-saladcloud/", "Spot interruptions (Verda and SaladCloud)"),
        ("hidden-costs/h100-100-hour-true-cost/", "True cost of 100 hours on an H100"),
        ("cost/h100-100-hours/", "H100 compute cost for 100 hours"),
        ("methodology/", "How prices are checked"),
        ("gpu/price-comparison/", "GPU price comparison"),
    ]
    items = " · ".join(
        f'<a href="{gen.BASE}/{path}">{gen.esc(label)}</a>'
        for path, label in links
        if current.rstrip("/") != path.rstrip("/")
    )
    return f'  <p class="meta">Also: {items}.</p>\n'


def write_vendor_pages(gen, prices: dict) -> list[str]:
    paths: list[str] = []
    for ven in V.VENDORS:
        if len(ven["meta"]) > 160:
            raise RuntimeError(f"meta_description for {ven['key']} is {len(ven['meta'])} chars")
        raw = B.page_body(ven, prices)
        slug = f"does-{ven['key']}-charge-egress"
        md_dir = MD_ROOT / slug
        md_dir.mkdir(parents=True, exist_ok=True)
        (md_dir / "page.md").write_text(raw, encoding="utf-8")

        meta, body_md = reports_page.front_matter(raw)
        title = meta.get("title") or meta.get("h1") or ven["title"]
        desc = meta.get("meta_description") or ven["meta"]
        if len(desc) > 160:
            raise RuntimeError(f"HTML meta for {slug} is {len(desc)} chars")
        rel = f"hidden-costs/{slug}"
        url = f"{gen.BASE}/{rel}/"
        html = seo_batch1_pages.render_markdown(gen, seo_batch1_pages._strip_leading_h1(body_md))
        blob = title + desc + html
        assert not FORBIDDEN.search(_repo_links.strip_public_repo_urls(blob)), f"forbidden link/path/name in {rel}"
        crumbs = (
            f'  <p class="crumbs"><a href="{gen.BASE}/">Home</a> · '
            f'<a href="{gen.BASE}/hidden-costs/">Hidden costs</a> · '
            f'<a href="{gen.BASE}/hidden-costs/gpu-egress-fees/">GPU egress fees</a></p>\n'
        )
        body = crumbs + f"  <h1>{gen.esc(title)}</h1>\n  {html}\n" + see_also(gen, rel)
        out = ROOT / rel
        out.mkdir(parents=True, exist_ok=True)
        (out / "index.html").write_text(
            gen.page_shell(f"{title} | Lantern Works", desc, url, body),
            encoding="utf-8",
        )
        paths.append(rel)
        print(f"seo_batch4={rel}")
    return paths


def _insert_before_meta(html: str, block: str) -> str:
    """Insert a nav block before the closing 'Vendor claims were read' / Also: meta, or before </main> fallback."""
    markers = (
        '  <p class="meta">Vendor claims were read',
        '  <p class="meta">Also:',
    )
    for marker in markers:
        i = html.find(marker)
        if i != -1:
            return html[:i] + block + html[i:]
    raise RuntimeError("could not find insertion point for vendor egress links")


def link_from_hubs(gen) -> None:
    """Add per-vendor links on /hidden-costs/ and /hidden-costs/gpu-egress-fees/ (batch 3 pages)."""
    nav = vendor_nav(gen)
    for rel in ("hidden-costs", "hidden-costs/gpu-egress-fees"):
        path = ROOT / rel / "index.html"
        html = path.read_text(encoding="utf-8")
        if "/hidden-costs/does-hyperstack-charge-egress/" in html:
            # idempotent on a second generate
            continue
        path.write_text(_insert_before_meta(html, nav), encoding="utf-8")
        print(f"seo_batch4_links={rel}")


def write_all(gen) -> list[str]:
    prices = load_prices()
    paths = write_vendor_pages(gen, prices)
    link_from_hubs(gen)
    return paths
