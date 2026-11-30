"""Internal-link check over the generated site output (gates deploy via the `tests` CI job)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import check_internal_links  # noqa: E402
from core.stack import deal_page_url  # noqa: E402


def test_no_broken_internal_links():
    bad = check_internal_links.check()
    assert not bad, "broken internal links:\n" + "\n".join(bad)


def test_gpu_hub_exists_and_in_sitemap():
    hub = (ROOT / "gpu" / "index.html").read_text(encoding="utf-8")
    for target in ("/tools/gpu-cost-calculator/", "/gpu/price-comparison/", "/gpu/cheapest-h100-rental/",
                   "/categories/gpu-compute/", "/api/v1/gpu-prices.json"):
        assert target in hub, target
    assert "<loc>https://thelanternworks.com/gpu/</loc>" in (ROOT / "sitemap.xml").read_text(encoding="utf-8")


def test_report_renderer_drops_links_to_missing_rental_pages(tmp_path):
    """Independent of the committed gpu/ tree: one rental dir exists, one does not."""
    import reports_page
    kept = tmp_path / "gpu" / "kept-model-rental-price"
    kept.mkdir(parents=True)
    (kept / "index.html").write_text("page", encoding="utf-8")
    md = ("[Kept](https://thelanternworks.com/gpu/kept-model-rental-price/) and "
          "[Gone](https://thelanternworks.com/gpu/missing-model-rental-price/)")
    out = reports_page.guard_rental_links(md, root=tmp_path)
    assert out == ("[Kept](https://thelanternworks.com/gpu/kept-model-rental-price/) and Gone")


def test_checker_flags_missing_target():
    assert check_internal_links.resolve("/gpu/")
    assert not check_internal_links.resolve("/definitely-not-a-page/")
    assert check_internal_links.internal_path("https://example.com/x", "index.html") is None
    # Generated publish paths are valid when the source snapshot exists (no generate required).
    # Dates come from the archive so a later backfill cannot break the present/gap picks.
    import publish_snapshots as ps
    from datetime import date, timedelta
    have = ps.list_dates()
    assert have, "expected committed daily snapshots"
    present = have[-1]
    have_set = set(have)
    start, end = date.fromisoformat(have[0]), date.fromisoformat(have[-1])
    gap = None
    day = start
    while day <= end:
        if day.isoformat() not in have_set:
            gap = day.isoformat()
            break
        day += timedelta(days=1)
    if gap is None:
        gap = (start - timedelta(days=1)).isoformat()
    assert check_internal_links.resolve("/data/snapshots/index.json")
    assert check_internal_links.resolve(f"/data/snapshots/{present}.json")
    assert not check_internal_links.resolve(f"/data/snapshots/{gap}.json")
    assert not check_internal_links.resolve("/data/snapshots/9999-99-99.json")


def test_deal_page_url_matches_generated_pages():
    url = deal_page_url("deal-exa-001")
    assert url == "https://thelanternworks.com/deals/exa-001/"
    assert (ROOT / "deals" / "exa-001" / "index.html").exists()
    assert deal_page_url(None) is None
