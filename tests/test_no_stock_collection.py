"""rel055 (Scout): Jarvislabs and Thunder Compute stock is labelled 'unmeasurable (no stock collection)' on /gpu/;

their cited prices stay."""
import pytest
import json, re
from pathlib import Path
from core.gpu import unmeasurable_reason, NO_STOCK_COLLECTION_LABEL
from tests.feed_presence import require_in_feed, ranked, held_rows, load_feed
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _pin_committed_feed_clock(pin_committed_feed_clock):
    """Judge the committed feed at its feed_updated_at, not the wall clock."""
    return pin_committed_feed_clock



def test_reason():
    assert unmeasurable_reason("Jarvislabs") == NO_STOCK_COLLECTION_LABEL == "unmeasurable (no stock collection)"
    assert unmeasurable_reason("Thunder Compute") == NO_STOCK_COLLECTION_LABEL
    assert unmeasurable_reason("Hyperstack") == "account required"


def test_pages_label_rows_and_keep_prices():
    html = (ROOT / "gpu" / "price-comparison" / "index.html").read_text()
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    require_in_feed(feed, "Jarvislabs")
    require_in_feed(feed, "Thunder Compute")
    rows = [r for r in re.findall(r"<tr[ >].*?</tr>", html, re.S) if re.search(r">(Jarvislabs|Thunder Compute)</a>", r)]
    rates = [r for r in feed["rates"] if r.get("advertiser") in ("Jarvislabs", "Thunder Compute")]
    if rates:
        assert rows
        for r in rows:
            if NO_STOCK_COLLECTION_LABEL not in r:
                continue
            assert "$" in r  # cited price still shown
        assert sum(NO_STOCK_COLLECTION_LABEL in r for r in rows) >= 1
        assert all(r.get("price_usd") is not None for r in rates)
        cov = (ROOT / "gpu" / "index.html").read_text()
        assert NO_STOCK_COLLECTION_LABEL in cov
    else:
        # 48h-held: last-sourced prices must still exist; comparison table has no ranked row.
        assert held_rows(feed, "Jarvislabs") and held_rows(feed, "Thunder Compute")
        assert all((h.get("hourly_usd") is not None or h.get("price_usd") is not None)
                   for h in held_rows(feed, "Jarvislabs") + held_rows(feed, "Thunder Compute"))
