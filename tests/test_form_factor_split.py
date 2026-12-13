import json, os, re
from pathlib import Path

import pytest

from core import deals as core

ROOT = Path(__file__).resolve().parents[1]
FEED = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())


@pytest.fixture(autouse=True)
def _pin_feed_clock(monkeypatch):
    """Judge the committed page and feed as of the moment the generator built them (same pin as tests/test_cost_pages.py).
    Without it, compare_gpu_prices read availability with the wall clock: once a 1 h stock claim (e.g. Hyperstack
    'H100 NVLink' out of stock) expired, the MCP pick changed while the committed page kept the build-time pick."""
    monkeypatch.setenv("LW_AVAIL_NOW", FEED["feed_updated_at"])
    monkeypatch.setenv("LW_BUILD_HORIZON_MIN", "25")


def test_mcp_cheapest_by_form_factor_is_additive():
    for gpu in ("H100", "A100"):
        out = core.compare_gpu_prices(FEED, gpu, limit=25)
        assert {"gpu", "summary", "count", "results"} <= set(out)
        cb = out.get("cheapest_by_form_factor")
        assert cb and len({x["form_factor"] for x in cb}) == len(cb) >= 2
        for x in cb:
            same = [r for r in out["results"] if (r.get("form_factor") or "not stated") == x["form_factor"] and r["tier_class"] != "reserved"]
            assert x["rate_id"] == same[0]["rate_id"]  # first in the normal ranking order for that form factor
    assert "cheapest_by_form_factor" not in core.compare_gpu_prices(FEED, "RTX 4090", limit=25)


def test_cheapest_by_form_factor_never_picks_a_degraded_row_over_a_fresh_one():
    """Same lead rule as compare's ordering (core.data_age.lead_key): a > 48 h row is never a form's pick while a fresh
    row exists for that form. Found when one vendor's rows aged out (Lium, Dec 11-13): the pick named the degraded row
    while results[] ranked it last. With no fresh row for the form, the degraded row is still named (not hidden)."""
    from datetime import datetime, timedelta
    from core.gpu import min_gpus_unmet
    clock = datetime.fromisoformat(FEED["feed_updated_at"].replace("Z", "+00:00"))
    iso = lambda h: (clock - timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")
    base = [dict(r) for r in FEED["rates"] if r["gpu"] in ("H100 SXM", "H100 PCIe") and r.get("hourly_equiv_usd") is not None
            and core.tier_class(r) != "reserved" and not min_gpus_unmet(r, 1)]
    for r in base:
        r["verified_at"] = r["checked_at"] = iso(1)
        r["availability"] = {"in_stock": True, "checked_at": iso(1)}
    sxm = [r for r in base if r["gpu"] == "H100 SXM"]
    assert sxm and any(r["gpu"] == "H100 PCIe" for r in base)
    cheap_old = dict(sxm[0], advertiser="AgedVendor", hourly_equiv_usd=0.01, verified_at=iso(100), checked_at=iso(100))
    cheap_old["availability"] = {"in_stock": True, "checked_at": iso(100)}
    pick = {x["form_factor"]: x for x in core.cheapest_by_form_factor(base + [cheap_old], 1, now=clock)}
    assert pick["SXM"]["advertiser"] != "AgedVendor" and pick["SXM"]["hourly_usd"] > 0.01
    only_old = [r for r in base if r["gpu"] != "H100 SXM"] + [cheap_old]
    assert {x["form_factor"]: x for x in core.cheapest_by_form_factor(only_old, 1, now=clock)}["SXM"]["advertiser"] == "AgedVendor"
    # the caller's explicit max_data_age_hours override ranks them anyway (age is then not a criterion)
    over = {x["form_factor"]: x for x in core.cheapest_by_form_factor(base + [cheap_old], 1, now=clock, max_h=200)}
    assert over["SXM"]["advertiser"] == "AgedVendor"


def test_rental_pages_never_mix_sxm_and_pcie_in_one_table():
    for fam in ("h100", "a100"):
        html = (ROOT / f"gpu/{fam}-rental-price/index.html").read_text()
        for tbl in re.findall(r"<tbody>(.*?)</tbody>", html, re.S):
            variants = re.findall(r'data-label="Variant">([^<]*)<', tbl)
            assert not (any("SXM" in v for v in variants) and any("PCIe" in v for v in variants)), fam


def test_pair_pages_pair_within_form_factor():
    for f in ROOT.glob("compare/*-gpu-prices/index.html"):
        for row in re.findall(r"<tr><td data-label=\"GPU\">(.*?)</tr>", f.read_text(), re.S):
            cells = re.findall(r'<small>\(([^)]*)\)</small>', row)
            assert not ("SXM" in row and "PCIe" in row), f


def test_page_and_mcp_share_one_form_factor_rule():
    """Per-form lines match cheapest_by_form_factor(rows, gpus=1).

    The engine skips min_gpus above 1 and serverless rows. Each list item must name a
    price or say there is no single-GPU rate. The boilerplate paragraph is not enough.
    """
    out = core.compare_gpu_prices(FEED, "H100", limit=25)
    picks = out["cheapest_by_form_factor"]
    assert all({"tier_class", "interruptible", "in_stock"} <= set(p) for p in picks)
    assert all(p["interruptible"] == (p["tier_class"] == "interruptible") for p in picks)
    assert "NVLink" in out["cheapest_by_form_factor_note"]
    raw = (ROOT / "gpu/h100-rental-price/index.html").read_text()
    block = raw[raw.index("by form factor"):raw.index("</ul>", raw.index("by form factor"))]
    items = re.findall(r"<li>(.*?)</li>", block, re.S)
    assert items
    for item in items:
        text = re.sub(r"<[^>]+>", " ", item)
        assert "no single-GPU rate" in text or re.search(r"\$\d", text), text
    page = re.sub(r"<[^>]+>", " ", raw)
    sec = page[page.index("by form factor"):][:3000]
    assert "NVLink names the" in sec
    for p in picks:
        row = next(r for r in FEED["rates"] if r["advertiser"] == p["advertiser"] and r["gpu"] == p["gpu"]
                   and r.get("tier") == p.get("tier") and r["hourly_equiv_usd"] == p["hourly_usd"])
        if (row.get("min_gpus") or 1) > 1:
            assert str(p["hourly_usd"]) not in sec, p
        else:
            assert p["advertiser"] in sec and str(p["hourly_usd"]) in sec, p
