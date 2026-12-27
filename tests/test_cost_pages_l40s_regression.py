"""L40S cost-page lowest line follows the feed, whichever vendor is cheapest (Dec 27, 2026 pipeline blocker).

scout-import and lium-collect failed hard-gate pytest because tests/test_cost_pages.py pinned the L40S page-lowest
line to "CloudRift L40S 48GB at $6.50". Runcrate's 1x L40S on-demand price fell from $0.93 to $0.55, so the page
correctly named "Runcrate L40S 48GB at $5.50". These checks render the page from synthetic feeds, so they hold on
every future refresh: a cheaper rival replaces CloudRift, ties are named as ties, and out-of-stock, multi-GPU,
interruptible and marketplace rows never take the line.
"""
import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import generate_seo_pages as gen  # noqa: E402
import cost_pages  # noqa: E402

LINE = re.compile(r"Lowest on-demand L40S on this page \(not marked out of stock\):[^<]*")


def _feed():
    return json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))


def _l40s(feed, vendor, tier_class="on-demand", min_gpus=1):
    return [r for r in feed["rates"] if r["advertiser"] == vendor and r["gpu"] == "L40S"
            and r.get("tier_class") == tier_class and (r.get("min_gpus") or 1) == min_gpus]


def _set_price(rows, price):
    assert rows
    for r in rows:
        r["hourly_equiv_usd"] = price
        r["price_usd"] = price


def _snapshot_case():
    """CloudRift $0.65 on-demand, Runcrate 1x $0.55: the quarantined Dec 27 scout-import / lium-collect shape."""
    feed = _feed()
    feed["rates"] = [r for r in feed["rates"] if not (r["advertiser"] == "Lium" and r["gpu"].startswith("L40S"))]
    cr = _l40s(feed, "CloudRift")
    rc = _l40s(feed, "Runcrate")
    assert cr and rc, "fixture needs CloudRift and Runcrate 1x L40S on-demand rows"
    _set_price(cr, 0.65)
    _set_price(rc, 0.55)
    for r in cr + rc:
        if isinstance(r.get("availability"), dict):
            r["availability"]["in_stock"] = None
    return feed


def _lowest_line(feed, hours=10):
    html = cost_pages.page(gen, feed, "l40s", hours)
    lines = LINE.findall(html)
    assert len(lines) == 1, lines
    return lines[0]


def test_cheaper_rival_replaces_cloudrift_on_page_lowest_line():
    feed = _snapshot_case()
    for h in (10, 100, 730):
        line = _lowest_line(feed, h)
        assert line.startswith("Lowest on-demand L40S on this page (not marked out of stock): Runcrate L40S 48GB at "
                                "$5.50 / $55.00 / $401.50 (10 / 100 / 730 h)"), line
        assert "CloudRift" not in line


def test_cloudrift_still_named_when_it_is_the_cheapest():
    feed = _snapshot_case()
    _set_price(_l40s(feed, "Runcrate"), 0.93)
    line = _lowest_line(feed)
    assert "CloudRift L40S 48GB at $6.50 / $65.00 / $474.50" in line, line
    assert "Runcrate" not in line


def test_tie_at_the_lowest_price_names_both_vendors():
    feed = _snapshot_case()
    _set_price(_l40s(feed, "Runcrate"), 0.65)
    line = _lowest_line(feed)
    assert "CloudRift and Runcrate (tie) L40S 48GB at $6.50 / $65.00 / $474.50" in line, line


def test_out_of_stock_cheaper_row_does_not_take_the_line():
    feed = _snapshot_case()
    for r in _l40s(feed, "Runcrate"):
        r["availability"] = dict(r.get("availability") or {}, in_stock=False, status="out of stock when checked")
    line = _lowest_line(feed)
    assert "CloudRift L40S 48GB at $6.50" in line, line
    assert "Runcrate" not in line


def test_cheaper_multi_gpu_interruptible_and_marketplace_rows_do_not_take_the_line():
    feed = _snapshot_case()
    base = copy.deepcopy(_l40s(feed, "Runcrate")[0])
    for tier, extra in (
        ("On-demand instance (8x GPU)", {"min_gpus": 8, "gpu_count": 8}),
        ("Spot", {"interruptible": True, "tier_class": "interruptible"}),
        ("Marketplace on-demand", {"tier_class": "marketplace"}),
    ):
        row = copy.deepcopy(base)
        row.update(extra, advertiser=f"Cheap {tier}", tier=tier, hourly_equiv_usd=0.10, price_usd=0.10)
        feed["rates"].append(row)
    line = _lowest_line(feed)
    assert "Runcrate L40S 48GB at $5.50" in line, line
    assert "Cheap" not in line
