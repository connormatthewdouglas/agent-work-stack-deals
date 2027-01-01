"""New Year rollover: checked-date ranges that cross a month or a year (Dec 31 hotfix, 2026-12-31).

When the feed's check dates straddle midnight UTC on Jan 1, scripts/checked_dates.py writes the cross-year form
"Dec 31, 2026 \u2013 Jan 1, 2027" in rental-page H1s. The hard gate rejected it, and the longer cross-month short
form "Dec 31 \u2013 Jan 1" pushed the H100 meta description to 156 characters, so the generator dropped the
"Free MCP server and JSON API for agents." clause that tests/test_p11_p12_copy.py requires on the H100 page.

All dates here are synthetic; nothing depends on the wall clock.
"""
import copy
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import checked_dates  # noqa: E402
import spec_pages  # noqa: E402
import test_seo_stale_wording_308 as seo  # noqa: E402

AGENT_CLAUSE = "Free MCP server and JSON API for agents."

# (first check, last check, checked_range, checked_range_short)
RANGES = [
    ("2026-12-31T10:00:00Z", "2026-12-31T20:00:00Z", "Dec 31, 2026", "Dec 31"),
    ("2026-12-14T10:00:00Z", "2026-12-15T10:00:00Z", "Dec 14\u201315, 2026", "Dec 14\u201315"),
    ("2027-01-30T10:00:00Z", "2027-02-01T10:00:00Z", "Jan 30 \u2013 Feb 1, 2027", "Jan 30 \u2013 Feb 1"),
    ("2026-12-31T10:00:00Z", "2027-01-01T10:00:00Z", "Dec 31, 2026 \u2013 Jan 1, 2027", "Dec 31 \u2013 Jan 1"),
]


def _rows(first: str, last: str) -> list[dict]:
    return [{"verified_at": first}, {"verified_at": last}]


def _h1_ok(h1: str) -> bool:
    d = seo.DATE
    return bool(re.search(rf"\(prices checked {d}, \d{{4}}\)</h1>|\(prices checked {d}, \d{{4}}\)", h1))


@pytest.mark.parametrize("first,last,full,short", RANGES)
def test_generator_range_forms(first, last, full, short):
    rows = _rows(first, last)
    assert checked_dates.checked_range(rows) == full
    assert checked_dates.checked_range_short(rows) == short


@pytest.mark.parametrize("first,last,full,short", RANGES)
def test_stale_wording_regex_accepts_every_generator_form(first, last, full, short):
    rows = _rows(first, last)
    full, short = checked_dates.checked_range(rows), checked_dates.checked_range_short(rows)
    assert _h1_ok(f"<h1>Cheapest H100 rental among tracked providers (prices checked {full})</h1>")
    assert _h1_ok(f"Cheapest B200 rental among tracked providers (prices checked {full})")
    assert re.fullmatch(rf"Cheapest H100 among tracked providers, {seo.DATE}",
                        f"Cheapest H100 among tracked providers, {short}")
    assert re.search(rf"among tracked providers \((?:checked )?{seo.DATE}\)",
                     f"Cheapest H100 rental among tracked providers ({short}). 38 offers from 17 vendors.")


@pytest.mark.parametrize("bad", [
    "<h1>Cheapest H100 rental among tracked providers (prices checked Dec 31, 2026 \u2013 Jan 1)</h1>",
    "<h1>Cheapest H100 rental among tracked providers (prices checked today)</h1>",
    "<h1>Cheapest H100 rental among tracked providers (prices checked 2026-12-31 \u2013 2027-01-01)</h1>",
])
def test_stale_wording_regex_still_rejects_malformed_h1(bad):
    assert not _h1_ok(bad)


def _render_h100(tmp_path, monkeypatch, first: str, last: str) -> str:
    import generate_seo_pages as gen

    feeds = copy.deepcopy(spec_pages.load_feeds())
    quals = spec_pages.qualifying_families(spec_pages.rankable(feeds["prices"]), feeds["prices"])
    assert "H100" in quals, sorted(quals)
    rows = copy.deepcopy(quals["H100"])
    stamps = sorted({first, last})
    for i, r in enumerate(rows):
        stamp = stamps[0] if i % 2 == 0 or len(stamps) == 1 else stamps[-1]
        r["verified_at"] = stamp
        if "checked_at" in r:
            r["checked_at"] = stamp
    monkeypatch.setattr(spec_pages, "ROOT", tmp_path)
    spec_pages.write_gpu_page(gen, "H100", rows, feeds, quals)
    return (tmp_path / "gpu" / "h100-rental-price" / "index.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("first,last,full,short", RANGES)
def test_h100_keeps_agent_clause_for_every_range_form(tmp_path, monkeypatch, first, last, full, short):
    html = _render_h100(tmp_path, monkeypatch, first, last)
    assert AGENT_CLAUSE in html, (first, last)
    desc = re.search(r'name="description" content="(.*?)"', html).group(1)
    assert len(desc) <= 155, (len(desc), desc)
    assert AGENT_CLAUSE in desc, desc
    assert f"({short})" in desc, desc
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S).group(1)
    if h1.startswith("Cheapest"):
        assert h1 == f"Cheapest H100 rental among tracked providers (prices checked {full})"
        assert _h1_ok(h1)
