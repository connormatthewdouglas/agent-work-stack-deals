"""Gauge EOD Nov 1: G1 (held != unpriced), G3 (on-demand label), G4 (median count), G5 (batch rows), G6 (future timestamps), G7 (2 decimals)."""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from core.deals import usd  # noqa: E402

FEED = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())


def test_g7_usd():
    assert [usd(x) for x in (2.6, 0.555, 0.8045, 3, 1.99)] == ["$2.60", "$0.555", "$0.8045", "$3.00", "$1.99"]
    assert "$2.6/hr" not in (ROOT / "gpu/cheapest-h100-rental/index.html").read_text()


def test_g1_held_vendor_not_unpriced():
    held = {h["vendor"] for h in FEED["held_stale"]}
    assert not held & {u["advertiser"] for u in FEED["unpriced"]}


def test_g3_on_demand_label():
    html = (ROOT / "gpu/cheapest-h100-rental/index.html").read_text()
    assert "cheapest H100 94GB" not in html


def test_g4_median_count():
    """Expected wording comes from the same median rule and phrase the homepage generator uses."""
    import gpu_pages
    med = gpu_pages.marketplace_median_rows(FEED["rates"])
    home = (ROOT / "index.html").read_text()
    phrase = gpu_pages.marketplace_median_phrase(med)
    if phrase:
        assert phrase in home
    else:
        assert "marketplace median" not in home


def test_g4_median_phrase_matches_homepage_grammar():
    """Singular and plural forms are locked to the homepage generator, independent of the live feed."""
    import gpu_pages
    assert gpu_pages.marketplace_median_phrase([]) is None
    assert gpu_pages.marketplace_median_phrase([{"offer_count": 4}]) == "1 of those rows is a marketplace median"
    assert gpu_pages.marketplace_median_phrase([{}, {}]) == "2 of those rows are marketplace medians"


def test_g5_batch_rows_labelled_and_held_after_48h():
    """A batch row still in the ranked feed is inside its 48h window. Past that window it is held out of rates."""
    from core.gpu import BATCH_HOLD_HOURS
    b = [r for r in FEED["rates"] if r.get("price_check") == "batch"]
    # Judge the committed feed at the time it was built. Wall-clock freshness stays in check_gpu_freshness / T41.
    now = datetime.fromisoformat(FEED["feed_updated_at"].replace("Z", "+00:00"))
    for r in b:
        assert r["last_read"] and r["hold_after"]
        last = datetime.fromisoformat(r["last_read"].replace("Z", "+00:00"))
        hold = datetime.fromisoformat(r["hold_after"].replace("Z", "+00:00"))
        assert hold - last == timedelta(hours=BATCH_HOLD_HOURS)
        assert hold > now - timedelta(minutes=30)


def test_g6_future_timestamp_fails():
    import validate_feed as vf
    vf.errors.clear()
    # "Build time" 3 days before the committed feed's own stamp, so the feed is in its future whatever the wall clock is.
    # (It was wall-clock minus 3 days: once the committed feed was more than 3 days old, nothing was in the future and the
    # check found no error, failing this test whenever the feed stalled, as on 2026-12-13.)
    stamp = json.loads((vf.ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))["feed_updated_at"]
    vf.check_no_future_timestamps(datetime.fromisoformat(stamp.replace("Z", "+00:00")) - timedelta(days=3))
    assert vf.errors
    vf.errors.clear()
    vf.check_no_future_timestamps()
    assert not vf.errors
