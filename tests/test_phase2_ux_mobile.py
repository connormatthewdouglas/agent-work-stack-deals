"""Regression tests for Phase 2 UX & mobile improvements (homepage job pricer,
/gpu/price-comparison/ filters & progressive reveal, /methodology/ mobile table scroll,
and Receipts naming disambiguation)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import home_page  # noqa: E402


def test_homepage_job_pricer_present_and_separates_listed_vs_stock():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    assert 'id="job-pricer-heading">Price a GPU job</h2>' in html
    assert 'id="jp-gpu"' in html and 'id="jp-gpus"' in html and 'id="jp-hours"' in html
    assert "Lowest listed" in html
    assert "Stock reported at check" in html
    assert 'id="jp-copy"' in html and "Copy MCP call" in html
    assert 'estimate_job_cost(gpu_family=' in html
    # First-screen placement: job pricer appears before Today's spread
    assert html.index('class="job-pricer"') < html.index('id="spread"')

    m = re.search(r'<script id="job-pricer-data" type="application/json">(.*?)</script>', html, re.S)
    assert m, "embedded job-pricer-data JSON missing"
    opts = json.loads(m.group(1))
    assert len(opts) >= 3
    for o in opts:
        assert o["lowest"]["vendor"] and o["lowest"]["hourly"] > 0
        assert o["lowest"]["source_url"].startswith("http")
        if o["in_stock"] is not None:
            assert o["in_stock"]["hourly"] >= o["lowest"]["hourly"] - 1e-6


def test_job_pricer_options_handles_no_stock_and_divergent_stock():
    rates = [
        {
            "gpu": "H100 PCIe", "vram_gb": 80, "advertiser": "CheapNoStock",
            "tier": "On-Demand", "tier_class": "on-demand", "hourly_equiv_usd": 2.10,
            "verified_at": "2026-12-25T19:00:00Z", "source_url": "https://cheap.example/pricing",
            "availability": {"in_stock": None, "availability_stale": True},
        },
        {
            "gpu": "H100 SXM", "vram_gb": 80, "advertiser": "StockVendor",
            "tier": "On-Demand", "tier_class": "on-demand", "hourly_equiv_usd": 2.99,
            "verified_at": "2026-12-25T19:00:00Z", "source_url": "https://stock.example/pricing",
            "availability": {"in_stock": True, "checked_at": "2026-12-25T19:30:00Z", "availability_stale": False},
        },
        {
            "gpu": "RTX 4090", "vram_gb": 24, "advertiser": "NoSignalVendor",
            "tier": "On-Demand", "tier_class": "on-demand", "hourly_equiv_usd": 0.39,
            "verified_at": "2026-12-25T19:00:00Z", "source_url": "https://rtx.example/pricing",
            "availability": {"in_stock": None},
        },
    ]
    opts = {o["id"]: o for o in home_page.job_pricer_options(rates, "https://thelanternworks.com")}
    assert opts["h100-80"]["lowest"]["vendor"] == "CheapNoStock"
    assert opts["h100-80"]["lowest"]["stock_label"] == "Stock expired"
    assert opts["h100-80"]["in_stock"]["vendor"] == "StockVendor"
    assert opts["rtx-4090-24"]["lowest"]["vendor"] == "NoSignalVendor"
    assert opts["rtx-4090-24"]["in_stock"] is None


def test_gpu_price_comparison_filters_up_front_and_progressive_reveal():
    html = (ROOT / "gpu/price-comparison/index.html").read_text(encoding="utf-8")
    assert 'id="gpu-filter-bar"' in html
    assert 'id="gpc-q"' in html and 'id="gpc-model"' in html and 'id="gpc-sort"' in html
    assert 'id="gpc-od"' in html and 'id="gpc-stock"' in html
    # Filter bar appears before the model summary and all verified rates
    assert html.index('id="gpu-filter-bar"') < html.index('class="model-summary"')
    assert html.index('class="model-summary"') < html.index("<h2>All verified rates</h2>")
    # Model summary is collapsible (<details>) while keeping static HTML intact
    assert '<details class="model-summary">' in html
    assert "rates-pager" in html
    # Row filter attributes exist on rate rows
    assert 'data-stock="' in html and 'data-vram="' in html and 'data-fam="' in html


def test_methodology_comparison_table_wrapped_in_tscroll():
    html = (ROOT / "methodology/index.html").read_text(encoding="utf-8")
    assert '<div class="tscroll"><table><thead><tr><th>Same setup</th>' in html


def test_receipts_naming_disambiguation_across_key_pages():
    rec = (ROOT / "receipts/index.html").read_text(encoding="utf-8")
    home = (ROOT / "index.html").read_text(encoding="utf-8")
    meth = (ROOT / "methodology/index.html").read_text(encoding="utf-8")
    assert "MCP server test reports" in rec
    assert "GPU quote verification receipts" in rec
    assert "MCP server test reports" in home and "GPU quote verification receipts" in home
    assert "MCP server test reports" in meth and "GPU quote verification receipts" in meth


def test_initial_and_interactive_homepage_commands_match_estimator():
    """Check both generated expressions against the actual Python tool signature."""
    import ast
    import html
    import inspect
    from mcp_server import server

    option = {"id": "h100-80", "label": "H100", "gpu_family": "H100", "min_vram_gb": 80,
              "lowest": {"vendor": "Example", "hourly": 2.0, "verified_at": "",
                         "source_url": "https://example.org", "stock_label": "Unknown"},
              "compare_url": "/gpu/", "in_stock": None}
    markup = home_page._job_pricer_html([option], "", html.escape, "today") + home_page.JOB_PRICER_JS
    commands = re.findall(r"estimate_job_cost\([^)]*\)", html.unescape(markup))
    assert len(commands) == 2
    for command in commands:
        keys = re.findall(r"(\w+)=", command)
        assert "gpus_per_job" in keys
        inspect.signature(server.estimate_job_cost).bind(**dict.fromkeys(keys, 1))
    initial = ast.parse(commands[0], mode="eval").body
    assert {kw.arg: ast.literal_eval(kw.value) for kw in initial.keywords} == {
        "gpu_family": "H100", "min_vram_gb": 80, "gpus_per_job": 1, "job_hours": 8}
