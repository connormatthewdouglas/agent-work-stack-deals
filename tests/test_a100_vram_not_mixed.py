"""A100 40GB and A100 80GB are different products and must not share a headline or form-split lead."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import gpu_pages  # noqa: E402
import home_page  # noqa: E402

FRESH = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()


def _row(vendor, price, gpu="A100", vram=80, tier="On-demand", tier_class="on-demand", form="not stated"):
    return {
        "advertiser": vendor,
        "gpu": gpu,
        "vram_gb": vram,
        "hourly_equiv_usd": price,
        "price_usd": price,
        "monthly_cost_usd": round(price * 100, 2),
        "tier": tier,
        "tier_class": tier_class,
        "form_factor": form,
        "verified_at": FRESH,
        "checked_at": FRESH,
        "source_url": "https://example.com",
        "availability": {"in_stock": True},
        "canonical_model": "A100",
        "unit": "hour",
        "billing_unit": "hourly",
        "min_gpus": 1,
        "gpu_count": 1,
        "interruptible": False,
    }


def test_homepage_a100_does_not_mix_40gb_into_80gb_headline():
    rates = [
        _row("Jarvislabs", 0.89, vram=40),
        _row("Thunder Compute", 1.09, vram=80),
        _row("Massed Compute", 1.39, vram=80),
        _row("Civo", 1.09, vram=40),
    ]
    rows = {s["slug"]: s for s in home_page.spread(rates)}
    a = rows["a100"]
    assert a["cheapest_vendor"] == "Thunder Compute"
    assert a["cheapest_price"] == 1.09
    assert a["min"] == 1.09
    assert "40" not in str(a["cheapest_gpu"])
    assert "80GB" in a["cheapest_gpu"]
    assert "80GB" in a["name"]
    # 40GB rates must not pull the median or the count down
    assert a["n"] == 2
    assert a["median"] == 1.24


def test_homepage_a100_only_40gb_still_ranks_and_is_labelled():
    """A fixture with only 40GB rows (test_e5 style) still gets an A100 row, labelled 40GB."""
    rates = [
        _row("CoreWeave", 1.08, gpu="A100 SXM", vram=40, form="SXM"),
        _row("Lambda", 1.99, gpu="A100 SXM", vram=40, form="SXM"),
    ]
    a = [s for s in home_page.spread(rates) if s["slug"] == "a100"][0]
    assert a["cheapest_vendor"] == "CoreWeave" and a["min"] == 1.08
    assert "40GB" in a["cheapest_gpu"]


def test_form_split_names_each_memory_size():
    rows = [
        _row("Jarvislabs", 0.89, vram=40),
        _row("Thunder Compute", 1.09, vram=80),
        _row("Lambda", 1.99, gpu="A100 PCIe", vram=80, form="PCIe"),
    ]
    html = gpu_pages._form_split(type("G", (), {"esc": staticmethod(lambda s: s)})(), rows)
    assert "form not stated 40 GB" in html and "Jarvislabs" in html and "0.89" in html
    assert "form not stated 80 GB" in html and "Thunder Compute" in html
    assert "PCIe 80 GB" in html or (html.count("PCIe") and "Lambda" in html)
    # Must not present the 40GB price as the only 'form not stated' line
    assert html.count("form not stated") >= 2


def test_homepage_js_applies_the_same_vram_unmix():
    src = home_page.JS
    assert "SERIES_VRAM" in src and "unmix(" in src and "memLabel(" in src
    assert "a100:80" in src


def test_live_a100_pages_label_40gb_and_do_not_headline_it_as_plain_a100():
    home = (ROOT / "index.html").read_text(encoding="utf-8")
    assert "Thunder Compute (A100 80GB, On-demand)" in home
    assert "Jarvislabs (A100, On-demand)" not in home
    assert "A100 80GB" in home
    # The $0.89 40GB offer must not be the homepage A100 cheapest
    import re
    row = re.search(r'<tr data-fam="a100">(.*?)</tr>', home, re.S).group(1)
    assert "$0.89" not in row and "$1.09" in row

    rental = (ROOT / "gpu" / "a100-rental-price" / "index.html").read_text(encoding="utf-8")
    assert "A100 40GB" in rental
    assert "memory sizes differ" in rental
    cheapest = (ROOT / "gpu" / "cheapest-a100-rental" / "index.html").read_text(encoding="utf-8")
    assert "form not stated 40 GB" in cheapest and "form not stated 80 GB" in cheapest
    assert "Jarvislabs (On-demand) at $0.89" in cheapest
    assert "Thunder Compute (On-demand) at $1.09" in cheapest
