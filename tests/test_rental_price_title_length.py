"""Rental-price <title> tags stay within the 60-character search limit for every GPU name and date span.

Regression for the Dec 26 UTC rollover: "Cheapest RTX PRO 6000 Server among tracked providers, Dec 25\u201326"
reached 63 characters once the checked-date span covered two days.
"""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import checked_dates  # noqa: E402
import spec_pages  # noqa: E402

LIMIT = 60
DATE = r"[A-Z][a-z]{2} \d{1,2}(?:\u2013\d{1,2}| \u2013 [A-Z][a-z]{2} \d{1,2})?"

# Spans exactly as scripts/checked_dates.checked_range_short formats them, plus the unspaced
# cross-month spellings, covering single-day, same-month multi-day and cross-month ranges.
SPANS = [
    "Dec 25",
    "Dec 25\u201326",
    "Sep 29\u201330",
    "Dec 31 \u2013 Jan 1",
    "Sep 30 \u2013 Oct 1",
    "Aug 31 \u2013 Sep 1",
    "Dec 31\u2013Jan 1",
    "Sep 30\u2013Oct 1",
    "Aug 31\u2013Sep 1",
]
SPANS = sorted({s for s in SPANS if s})

SYNTHETIC = ["RTX PRO 6000 Server", "RTX PRO 6000 Blackwell", "RTX 6000 Ada Generation",
             "NVIDIA RTX PRO 6000 Blackwell Server Edition"]


def _live_families() -> list[str]:
    feeds = spec_pages.load_feeds()
    return list(spec_pages.qualifying_families(spec_pages.rankable(feeds["prices"]), feeds["prices"]))


def _old_title(fam: str, span: str, claim: bool) -> str:
    if claim:
        return f"Cheapest {fam} among tracked providers, {span}" if span else f"Cheapest {fam} rental among tracked providers"
    return f"{fam} rental prices among tracked providers"


def test_span_formats_match_checked_range_short():
    rows = [{"verified_at": "2026-12-25T10:00:00Z"}, {"verified_at": "2026-12-26T10:00:00Z"}]
    assert checked_dates.checked_range_short(rows) == "Dec 25\u201326"
    rows = [{"verified_at": "2026-12-31T10:00:00Z"}, {"verified_at": "2027-01-01T10:00:00Z"}]
    assert checked_dates.checked_range_short(rows) == "Dec 31 \u2013 Jan 1"


def test_live_families_present():
    fams = _live_families()
    assert "RTX PRO 6000 Server" in fams, fams


@pytest.mark.parametrize("fam", sorted(set(_live_families()) | set(SYNTHETIC)))
@pytest.mark.parametrize("span", SPANS + [""])
@pytest.mark.parametrize("claim", [True, False])
def test_rental_price_title_fits_limit(fam, span, claim):
    title = spec_pages.rental_price_title(fam, span, claim=claim)
    assert len(title) <= LIMIT, (len(title), title)
    assert "among tracked providers" in title
    assert "$" not in title
    assert not re.search(r"\btoday\b", title, re.I)
    if claim:
        assert title.startswith("Cheapest "), title
        if span:
            if re.fullmatch(DATE, span):  # spans as checked_range_short writes them
                assert re.fullmatch(rf"Cheapest .+ among tracked providers, {DATE}", title), title
            assert title.endswith(", " + span), title
    else:
        assert "Cheapest " not in title, title
    old = _old_title(fam, span, claim)
    if len(old) <= LIMIT:
        assert title == old, (title, old)  # unchanged wording whenever the original title fits
    if fam in _live_families() or fam in SYNTHETIC:
        # A shortened name keeps the model number so the page stays identifiable.
        digits = re.findall(r"\d+", fam)
        if digits:
            assert digits[0] in title or len(old) <= LIMIT, (fam, title)


def test_rtx_pro_6000_server_reported_failure_is_fixed():
    assert len(_old_title("RTX PRO 6000 Server", "Dec 25\u201326", True)) == 63
    title = spec_pages.rental_price_title("RTX PRO 6000 Server", "Dec 25\u201326", claim=True)
    assert len(title) <= LIMIT
    assert title == "Cheapest RTX PRO 6000 Srv among tracked providers, Dec 25\u201326"


def test_generated_rental_price_pages_fit_limit():
    pages = list((ROOT / "gpu").glob("*-rental-price/index.html"))
    assert pages
    for path in pages:
        title = re.search(r"<title>(.*?)</title>", path.read_text(encoding="utf-8")).group(1)
        assert len(title) <= LIMIT, (path, len(title), title)
