#!/usr/bin/env python3
"""Generate Pulse SEO batch-3 hidden-cost pages from frozen, Gauge-GO'd markdown.

Writes:
  /hidden-costs/
  /hidden-costs/gpu-egress-fees/
  /hidden-costs/spot-interruption-verda-saladcloud/
  /hidden-costs/h100-100-hour-true-cost/

Source markdown lives in data/hidden-costs/<slug>.md (verbatim copies of Pulse's
page.md). Figures and claims are not recomputed. The H100 meta description is
trimmed to 160 characters in the HTML only; the stored markdown is unchanged.
"""
from __future__ import annotations

import re
from pathlib import Path

import reports_page
import seo_batch1_pages

ROOT = Path(__file__).resolve().parents[1]
import sys as _sys
if str(ROOT) not in _sys.path:
    _sys.path.insert(0, str(ROOT))
from core import repo_links as _repo_links  # owner-name checks exempt only the public repo URL
SRC = ROOT / "data" / "hidden-costs"
FORBIDDEN = re.compile(
    r"github\.com|connormatthewdouglas|/workspace/|/home/|Frosty Condor|Connor Douglas|\bdelve\b",
    re.I,
)

PAGES = (
    "gpu-egress-fees",
    "spot-interruption-verda-saladcloud",
    "h100-100-hour-true-cost",
)

# Gauge: trim the H100 meta to 160 characters; no re-review. Claims/numbers unchanged.
H100_META = (
    "100 GPU-hours on 1 H100 plus egress and storage for 7 providers "
    "(one standard on-demand row each). Lowest fully priced total of these 7: $299.00."
)
assert len(H100_META) <= 160, len(H100_META)

HUB_TITLE = "Hidden costs on GPU rentals: egress, interruptions and true cost"
HUB_DESC = (
    "What the GPU-hour price does not include: vendor egress fees, spot interruption "
    "terms, and a worked 100-hour H100 example that adds egress and storage."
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
        if not current.rstrip("/") == path.rstrip("/")
    )
    return f'  <p class="meta">Also: {items}.</p>\n'


def write_all(gen) -> list[str]:
    assert len(H100_META) <= 160
    paths: list[str] = []
    catalog = []
    for slug in PAGES:
        raw = (SRC / f"{slug}.md").read_text(encoding="utf-8")
        meta, body_md = reports_page.front_matter(raw)
        title = meta.get("title") or meta.get("h1")
        desc = meta.get("meta_description") or title
        if slug == "h100-100-hour-true-cost":
            desc = H100_META
        rel = f"hidden-costs/{slug}"
        url = f"{gen.BASE}/{rel}/"
        html = seo_batch1_pages.render_markdown(gen, seo_batch1_pages._strip_leading_h1(body_md))
        blob = title + desc + html
        assert not FORBIDDEN.search(_repo_links.strip_public_repo_urls(blob)), f"forbidden link/path/name in {rel}"
        crumbs = (
            f'  <p class="crumbs"><a href="{gen.BASE}/">Home</a> · '
            f'<a href="{gen.BASE}/hidden-costs/">Hidden costs</a></p>\n'
        )
        body = crumbs + f"  <h1>{gen.esc(title)}</h1>\n  {html}\n" + see_also(gen, rel)
        out = ROOT / rel
        out.mkdir(parents=True, exist_ok=True)
        (out / "index.html").write_text(
            gen.page_shell(f"{title} | Lantern Works", desc, url, body),
            encoding="utf-8",
        )
        paths.append(rel)
        catalog.append((rel, title, desc))
        print(f"seo_batch3={rel}")

    # Small section hub, same pattern as /cost/ and /reports/.
    items = "".join(
        f'<li><a href="{gen.BASE}/{rel}/">{gen.esc(title)}</a></li>'
        for rel, title, _desc in catalog
    )
    hub_body = (
        f'  <p class="crumbs"><a href="{gen.BASE}/">Home</a></p>\n'
        f"  <h1>{gen.esc(HUB_TITLE)}</h1>\n"
        f"  <p>{gen.esc(HUB_DESC)}</p>\n"
        f"  <ul>{items}</ul>\n"
        f'  <p class="meta">Vendor claims were read 2026-11-28. Confirm the vendor\'s own page before you spend. '
        f'Data is <a href="https://creativecommons.org/licenses/by/4.0/" rel="license noopener">CC BY 4.0</a>, '
        f'Lantern Works.</p>\n'
        + see_also(gen, "hidden-costs/")
    )
    assert not FORBIDDEN.search(_repo_links.strip_public_repo_urls(hub_body + HUB_TITLE + HUB_DESC))
    (ROOT / "hidden-costs").mkdir(parents=True, exist_ok=True)
    (ROOT / "hidden-costs" / "index.html").write_text(
        gen.page_shell(f"{HUB_TITLE} | Lantern Works", HUB_DESC, f"{gen.BASE}/hidden-costs/", hub_body),
        encoding="utf-8",
    )
    paths.append("hidden-costs")
    print("seo_batch3=hidden-costs")
    return paths
