"""A100 40GB and A100 80GB are different products and must not share a headline or form-split lead."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import re
import shutil
import subprocess
import sys

import pytest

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


def _a100_eligible(rates):
    from core.gpu import family_of
    return [r for r in rates
            if family_of(r["gpu"]) == "a100"
            and r.get("hourly_equiv_usd") is not None
            and gpu_pages.headline_eligible(r)]


def _feed_rates():
    return json.loads((ROOT / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))["rates"]


def test_live_a100_pages_label_40gb_and_do_not_headline_it_as_plain_a100():
    """Expectations come from the committed feed through unmix_family_vram, not today's prices."""
    from core.money import usd
    from core.data_age import lead_key

    rates = _feed_rates()
    eligible = _a100_eligible(rates)
    kept = home_page.unmix_family_vram("a100", eligible)
    stated = {r.get("vram_gb") for r in eligible if r.get("vram_gb") is not None}
    if 80 in stated:
        assert kept and all(r.get("vram_gb") == 80 for r in kept)
        assert all(r.get("vram_gb") != 40 for r in kept)

    def oos(r):
        return isinstance(r.get("availability"), dict) and r["availability"].get("in_stock") is False

    in_stock = [r for r in kept if not oos(r)]
    od_stock = [r for r in in_stock if (r.get("tier_class") or "on-demand") == "on-demand"]
    fresh_od = [r for r in od_stock if not lead_key(r, prefer_on_demand=True)[0]]
    stat = fresh_od or od_stock or in_stock or kept
    expected_min = min(r["hourly_equiv_usd"] for r in stat)

    by_slug = {s["slug"]: s for s in home_page.spread(rates)}
    a = by_slug["a100"]
    assert a["min"] == expected_min
    if 80 in stated:
        assert "80GB" in a["name"] and "80GB" in a["cheapest_gpu"]
        assert "40" not in str(a["cheapest_gpu"])

    home = (ROOT / "index.html").read_text(encoding="utf-8")
    row = re.search(r'<tr data-fam="a100">(.*?)</tr>', home, re.S).group(1)
    assert usd(a["min"]) in row
    # A 40GB price must not appear in the homepage A100 row unless an 80GB kept row shares it.
    kept_prices = {r["hourly_equiv_usd"] for r in kept}
    for r in eligible:
        if r.get("vram_gb") == 40 and r["hourly_equiv_usd"] not in kept_prices:
            assert usd(r["hourly_equiv_usd"]) not in row
    who = re.search(r'<td class="who">(.*?)</td>', row, re.S)
    assert who and "40GB" not in who.group(1) and "40 GB" not in who.group(1)
    if 80 in stated:
        assert "80GB" in who.group(1) or "80 GB" in who.group(1)
        assert "A100 80GB" in home

    all_a100 = [r for r in rates if "A100" in (r.get("gpu") or r.get("canonical_model") or "")]
    page_sizes = {r.get("vram_gb") for r in all_a100 if r.get("vram_gb") is not None}
    if 40 in page_sizes and 80 in page_sizes:
        rental = (ROOT / "gpu" / "a100-rental-price" / "index.html").read_text(encoding="utf-8")
        assert "A100 40GB" in rental
        # gpu_pages._mem_note (J8) adds "memory sizes differ" only when the cheapest on-demand card is not the
        # largest memory size. Since Lium secure rows count as on-demand (SDPE-83), that card can be an 80GB row.
        card = re.search(r"Cheapest on-demand among tracked providers</h2>(.*?)</div>", rental, re.S)
        card_is_largest = bool(card) and re.search(r"A100[^<]*80 ?GB", re.sub(r'title="[^"]*"', "", card.group(1)))
        if not card_is_largest:
            assert "memory sizes differ" in rental
        cheapest = (ROOT / "gpu" / "cheapest-a100-rental" / "index.html").read_text(encoding="utf-8")
        assert "form not stated 40 GB" in cheapest and "form not stated 80 GB" in cheapest


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_homepage_js_unmix_matches_static_html():
    """JS unmix against the repo feed must reproduce the static A100 row. A no-op unmix fails."""
    from core.money import usd

    rates = _feed_rates()
    by_slug = {s["slug"]: s for s in home_page.spread(rates)}
    a = by_slug["a100"]
    home = (ROOT / "index.html").read_text(encoding="utf-8")
    static = re.search(r'<tr data-fam="a100">(.*?)</tr>', home, re.S).group(1)
    src = re.search(r"<script>\s*(.*?)\s*</script>", home_page.JS, re.S).group(1)
    runner = r'''
const fs = require("fs");
const feed = JSON.parse(fs.readFileSync(process.argv[1], "utf8"));
const html = fs.readFileSync(process.argv[2], "utf8");
function cell(tr, cls) {
  const m = tr.match(new RegExp('<td class="' + cls + '">(.*?)</td>'));
  if (!m) return {textContent: ""};
  const inner = m[1];
  const strongM = inner.match(/<strong>(.*?)<\/strong>/);
  const strong = strongM ? {textContent: strongM[1]} : null;
  const td = {textContent: inner.replace(/<[^>]+>/g, ""), querySelector: (s) => s === "strong" ? strong : null};
  return td;
}
const rows = {};
let fetchCalled = 0;
for (const m of html.matchAll(/<tr data-fam="([^"]+)">(.*?)<\/tr>/gs)) {
  const tr = m[2];
  const cells = {".lo": cell(tr, "lo"), ".med": cell(tr, "med"), ".hi": cell(tr, "hi"), ".n": cell(tr, "n"), ".who": cell(tr, "who")};
  rows[m[1]] = {querySelector: (sel) => sel === ".lo strong" ? cells[".lo"].querySelector("strong") : cells[sel] || null};
}
const live = [];
global.document = {
  querySelectorAll: (sel) => sel === "[data-live-count]" ? live : [],
  querySelector: (sel) => {
    const fm = sel.match(/tr\[data-fam="([^"]+)"\]/);
    return fm ? rows[fm[1]] : null;
  }
};
global.fetch = async () => { fetchCalled++; return {ok: true, json: async () => feed}; };
eval(process.argv[3]);
function drain() { return new Promise((r) => setImmediate(r)); }
(async () => {
  await drain(); await drain(); await drain();
  const row = rows.a100;
  const lo = (row.querySelector(".lo strong") || row.querySelector(".lo")).textContent;
  const out = {
    fetchCalled,
    lo,
    med: row.querySelector(".med").textContent,
    hi: row.querySelector(".hi").textContent,
    n: row.querySelector(".n").textContent,
    who: row.querySelector(".who").textContent,
  };
  process.stdout.write(JSON.stringify(out));
})();
'''
    proc = subprocess.run(
        ["node", "-e", runner, str(ROOT / "api/v1/gpu-prices.json"), str(ROOT / "index.html"), src],
        capture_output=True, text=True, cwd=str(ROOT),
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["fetchCalled"] >= 1
    assert got["lo"] == usd(a["min"])
    assert got["med"] == f"${a['median']:.2f}"
    assert got["hi"] == f"${a['max']:.2f}"
    assert got["n"].startswith(str(a["n"]))
    assert got["who"] == f"{a['cheapest_vendor']} ({a['cheapest_gpu']}, {a['cheapest_tier'] or ''})"
    assert usd(a["min"]) in static
    assert f"{a['cheapest_vendor']} ({a['cheapest_gpu']}, {a['cheapest_tier'] or ''})" in static
    if 80 in {r.get("vram_gb") for r in _a100_eligible(rates) if r.get("vram_gb") is not None}:
        assert "80GB" in got["who"] and "40GB" not in got["who"]
