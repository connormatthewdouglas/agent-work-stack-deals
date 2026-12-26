"""Regression tests for the recheck UX follow-up: homepage calculator above the fold on phones,
and the /for-agents/ quickstart with one-click copy buttons."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_homepage_calculator_follows_compact_hero():
    html = _read("index.html")
    assert '<body class="home">' in html
    h1 = html.index("<h1>")
    pricer = html.index('class="job-pricer"')
    intro = html.index('class="home-intro"')
    assert h1 < pricer < intro < html.index('id="spread"')
    # The long intro and rate-count note moved below the calculator.
    assert "How we count:" in html[intro:]
    assert "How we count:" not in html[:pricer]


def test_homepage_nav_collapses_into_menu_on_phones():
    html = _read("index.html")
    m = re.search(r'<details class="home-nav" open>\s*<summary>Menu</summary>(.*?)</details>', html, re.S)
    assert m, "homepage nav details missing"
    assert '<nav class="sitenav" aria-label="Site">' in m.group(1)
    assert 'aria-label="Deals"' in m.group(1)
    assert 'details.home-nav > summary { display: list-item' in html
    assert 'window.matchMedia("(max-width: 640px)")' in html
    # Other pages keep the plain shared nav.
    assert 'details class="home-nav"' not in _read("for-agents/index.html")


def test_homepage_keeps_gpus_per_job_and_invalid_copy_guard():
    html = _read("index.html")
    assert "gpus_per_job" in html
    assert "gpu_count" not in html
    assert 'el("jp-copy").disabled=!ok;' in html


def test_for_agents_quickstart_has_copy_buttons():
    html = _read("for-agents/index.html")
    buttons = re.findall(r'<button type="button" class="copy" data-copy>Copy</button>', html)
    assert len(buttons) >= 3
    quick = html[html.index('class="fa-quick"'):html.index('id="receipts"')]
    for snippet in (
        "https://lantern-works-mcp.lantern-works.workers.dev/mcp</code>",
        "claude mcp add --transport http",
        "uvx lantern-works-deals-mcp</code>",
        "mcpServers",
        'estimate_job_cost(gpu_family="A100", job_hours=8)',
        "curl -fsSL",
        "skills/lantern-works-deals/SKILL.md",
    ):
        assert snippet in quick, snippet
    assert 'button[data-copy]' in html and '"Copied"' in html
    # Quickstart comes before the feed directory.
    assert html.index('class="fa-quick"') < html.index("GPU price feed:")


def test_for_agents_reference_sections_are_collapsible_and_keep_anchors():
    html = _read("for-agents/index.html")
    assert html.count('<details class="fa-ref">') >= 10
    assert "<details class=\"fa-ref\" open" not in html
    for anchor in ("rent-here", "estimate-job-cost", "job-interruption", "deal-feed",
                   "availability-expiry", "horizon", "price-watch"):
        assert f'id="{anchor}"' in html, anchor
    assert 'class="howto fa-cheat"' in html
    assert "Frosty" not in html and "Connor" not in html
