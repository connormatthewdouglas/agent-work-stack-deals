import os
import json, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cost_pages  # noqa: E402

FEED = json.loads((ROOT / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))


def _cheapest_a100_80(feed=None):
    """Cheapest AVAILABLE on-demand A100 80GB row, by the app's stock rule: rows marked out of stock are skipped."""
    feed = feed or json.loads((ROOT / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))
    c = [r for r in feed["rates"] if r["gpu"].split()[0] == "A100" and r.get("vram_gb") == 80 and r["tier_class"] == "on-demand"
         and not r["interruptible"] and (r.get("availability") or {}).get("in_stock") is not False]
    return min(c, key=lambda r: (r["hourly_equiv_usd"], r["advertiser"]))


def _label(b):
    return f"{b['advertiser']} {b['gpu']} 80GB"


import pytest  # noqa: E402
from tests.feed_presence import load_feed, require_in_feed, lowest_on_demand, held_rows, ranked, mentions_hold


@pytest.fixture(autouse=True)
def pinned_build_clock(monkeypatch):
    """Judge the committed pages and feed as of the moment the generator built them: clock pinned to the feed's build
    time and the generator's 25-min build horizon (same pattern as tests/test_gpu.py, Gauge nov1_mart4 fix 2). Without
    this, freshness checks used the wall clock, so results flipped as the data aged past an availability expiry.

    Always the committed feed stamp, not a leftover parent LW_AVAIL_NOW. After the
    2026-12-04 02:23 scout import, a parent pin at the import start (06:46:31Z) sat
    on the other side of a 1h RunPod Secure Cloud claim's 25-min build horizon from
    the committed feed (07:20:06Z) and expected a bare "unknown" next to an honest
    stale label.
    """
    monkeypatch.setenv("LW_AVAIL_NOW", FEED["feed_updated_at"])
    monkeypatch.setenv("LW_BUILD_HORIZON_MIN", "25")
    return FEED


def test_twelve_pages_in_sitemap():
    sm = (ROOT / "sitemap.xml").read_text()
    for slug in cost_pages.GPUS:
        for h in cost_pages.HOURS:
            assert (ROOT / f"cost/{slug}-{h}-hours/index.html").is_file()
            assert f"/cost/{slug}-{h}-hours/" in sm


def test_eligibility_fails_closed():
    held = {h["vendor"] for h in FEED["held_stale"] if h.get("scope") != "record"} | {"TensorDock", "Clore.ai"}
    # Record identity includes vram_gb: Jarvislabs lists A100 On-demand twice (80 GB held, 40 GB ranked on Dec 24).
    held_recs = {(h["vendor"], x["gpu"], x["tier"], x.get("vram_gb")) for h in FEED["held_stale"] for x in h["records"]}
    for fam in cost_pages.GPUS.values():
        for (gpu, vram), rows in cost_pages.eligible(FEED, fam).items():
            for r in rows:
                assert r["tier_class"] == "on-demand" and not r["interruptible"] and (r.get("min_gpus") or 1) == 1
                assert (r["advertiser"], r["gpu"], r["tier"], r.get("vram_gb")) not in held_recs
                assert r["advertiser"] not in held and r["billing_unit"] in ("hourly", "per-second")
                assert r["gpu"] == gpu and r["vram_gb"] == vram


def test_pages_math_and_exclusions():
    for p in (ROOT / "cost").glob("*-hours/index.html"):
        s = p.read_text(encoding="utf-8")
        assert "TensorDock" not in s and "Clore" not in s and "Compute subtotal only" in s
        h = int(re.search(r"-(\d+)-hours", str(p)).group(1))
        for rate, sub in re.findall(r'\$/GPU-hr">\$([\d.]+)</td><td data-label="\d+ h subtotal"><strong>\$([\d,.]+)', s):
            assert abs(round(float(rate) * h, 2) - float(sub.replace(",", ""))) < 0.006


def _page(slug, h):
    return (ROOT / f"cost/{slug}-{h}-hours/index.html").read_text(encoding="utf-8")



def _row_marked_unavailable(html: str) -> bool:
    """Current out-of-stock snapshot, or a 0/N trailing reading used as the current claim.

    A trailing "not observed in stock in N checks" note on a stale or unknown cell is
    historical observation only and must not be treated as an out-of-stock rank mark.
    """
    if "out of stock when checked" in html:
        return True
    if "not observed in stock in " not in html:
        return False
    if "unknown (stale" in html or "unknown (no signal)" in html or "unmeasurable" in html or "unknown;" in html:
        return False
    return True


_oos_marked = _row_marked_unavailable


def test_out_of_stock_ranked_last_and_excluded():
    if not _fresh():
        import pytest
        pytest.skip("Scout snapshot older than 8 h: every Scout stock claim renders unknown (covered by test_0330_*)")
    s = _page("a100", 100)
    assert "stock is not checked here" not in s
    # Scout v2.5 (01:14Z): Lambda A100 SXM/PCIe 40GB out of stock, Verda A100 SXM 40GB available -> out-of-stock items listed last
    sec = s.split("Other variants (not compared)")[1].split("</ul>")[0]
    items = sec.split("<li>")[1:]
    flags = [_oos_marked(i) for i in items]
    assert flags == sorted(flags)  # stock-independent
    for i in items:  # every out-of-stock row shows its check time (order itself is asserted above)
        if "not observed in stock in " in i:
            # Current 0/N claims use "last check"; trailing 0/N notes on stale/unknown cells already carry "last checked".
            if "stale availability" in i or "unknown (no signal)" in i or "unmeasurable" in i:
                assert "last checked" in i or "checked " in i
            else:
                assert "last check " in i
        elif "out of stock when checked" in i:
            assert "out of stock when checked at" in i
    # Ranked H100 SXM table exists only when two or more vendors are not marked out of stock.
    # A current Verda (or other) out-of-stock claim leaves a single in-stock vendor, so the
    # variant moves to Other variants; unknown/stale is not out of stock and stays ranked.
    hpage = _page("h100", 100)
    if "<h2>H100 SXM 80GB</h2>" in hpage:
        h = hpage.split("<h2>H100 SXM 80GB</h2>")[1].split("</table>")[0]
        rows = h.split("<tr>")[2:]  # stock-independent: out-of-stock rows rank after every other row
        oos_flags = [_oos_marked(r) for r in rows]
        assert oos_flags == sorted(oos_flags)
    else:
        assert "Other variants (not compared)" in hpage
        sec = hpage.split("Other variants (not compared)")[1].split("</ul>")[0]
        items = sec.split("<li>")[1:]
        assert items and any("H100 SXM" in i for i in items)
        flags = [_oos_marked(i) for i in items]
        assert flags == sorted(flags)


def test_unlabelled_and_nvlink_variants_named_not_mixed():
    s = _page("a100", 100)
    # 0.3.27: unlabelled A100 80GB is its own compared table when those vendors are ranked, never mixed with SXM/PCIe.
    feed = load_feed()
    if "<h2>A100 80GB</h2>" in s:
        sec = s.split("<h2>A100 80GB</h2>")[1].split("</table>")[0]
        assert "SXM" not in sec and "NVLink" not in sec
    else:
        require_in_feed(feed, "Thunder Compute")
        require_in_feed(feed, "Jarvislabs")
    # The held-vendor line follows the live data/owner_hold.json.
    from core.owner_hold import hold_names
    live = hold_names()
    h100 = _page("h100", 100)
    for page in (s, h100):
        assert ("Temporarily held, not a live verified price:" in page) == bool(live)


def test_ovh_marked_ex_tax_and_index_page_linked():
    feed = load_feed()
    ovh_ranked = ranked(feed, "OVHcloud (US)", "L40S") or ranked(feed, "OVHcloud", "L40S")
    if ovh_ranked:
        assert "OVHcloud (US) (excl. tax/VAT)" in _page("l40s", 100)
    else:
        try:
            require_in_feed(feed, "OVHcloud (US)", "L40S")
        except AssertionError:
            require_in_feed(feed, "OVHcloud", "L40S")
    assert (ROOT / "cost/index.html").is_file() and "/cost/</loc>" in (ROOT / "sitemap.xml").read_text()
    assert 'href="https://thelanternworks.com/cost/"' in (ROOT / "gpu/index.html").read_text()


def test_rtx4090_has_cheapest_line_with_3_plus_vendors():
    import json
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    ok = {r["advertiser"] for r in feed["rates"] if r["gpu"] == "RTX 4090" and r["tier_class"] == "on-demand"
          and not r["interruptible"] and (r.get("availability") or {}).get("in_stock") is not False}
    if len(ok) >= 3:
        for h in (10, 100, 730):
            sec = _page("rtx-4090", h).split("<h2>RTX 4090 24GB</h2>")[1].split("</p>")[0]
            assert "Cheapest RTX 4090 24GB among tracked providers:" in sec and "No &#x27;cheapest" not in sec
    else:
        assert ranked(feed, gpu="RTX 4090") or held_rows(feed, gpu="RTX 4090")
        for h in (10, 100, 730):
            page = _page("rtx-4090", h)
            assert "Cheapest RTX 4090" not in page
        for rel in ("gpu/rtx-4090-rental-price/index.html", "gpu/cheapest-rtx-4090-rental/index.html"):
            path = ROOT / rel
            if path.is_file():
                text = path.read_text(encoding="utf-8")
                assert "Cheapest RTX 4090" not in text
                title = text.split("<title>", 1)[1].split("</title>", 1)[0]
                assert not title.startswith("Cheapest ")
        # Lead can still say "cheapest on-demand" (lowercase) when the overall row is spot;
        # that claim is also wrong below MIN_VENDORS. Check the cheapest-* lead, not just title case.
        cheap_path = ROOT / "gpu/cheapest-rtx-4090-rental/index.html"
        if cheap_path.is_file():
            text = cheap_path.read_text(encoding="utf-8")
            lead_m = re.search(r'<p class="meta">.*?</p>\s*<p>(.*?)</p>', text, re.S)
            assert lead_m, "cheapest-rtx-4090-rental is missing its lead paragraph"
            assert "cheapest" not in lead_m.group(1).lower(), lead_m.group(1)



def test_h1_scoped_cheapest_and_page_lowest():
    a = _page("a100", 100)
    assert "Cheapest among tracked providers" not in a
    b = _cheapest_a100_80()  # derived from feed stock; which variant sections exist depends on Scout's snapshot
    assert "<h2>A100 " in a and f"{b['advertiser']} {b['gpu']}" in a
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    low_a = lowest_on_demand(feed, "A100")
    if low_a:
        assert "Lowest on-demand A100 on this page (not marked out of stock):" in a
        assert low_a["advertiser"] in a
    else:
        require_in_feed(feed, "Jarvislabs")
    for slug in ("h100", "l40s"):
        page = _page(slug, 10)
        if "on this page (not marked out of stock)" not in page:
            assert mentions_hold(page) or "not ranked" in page.lower()
    rate = next((r for r in feed["rates"] if r["advertiser"] == "CloudRift" and r["gpu"] == "L40S" and r["tier_class"] == "on-demand"), None)
    if rate:
        # Derived from the feed, not pinned to one vendor: the page-lowest line must name exactly the cheapest eligible
        # L40S rows not marked out of stock (cost-page rule), with ties, at 10 / 100 / 730 h. CloudRift was that row until
        # Runcrate's 1x L40S fell to $0.55 (Dec 27, 2026), which the old hardcoded CloudRift string could not follow.
        live = [(k, r) for k, rows in cost_pages.eligible(feed, "L40S").items() for r in rows if not cost_pages.oos(r)]
        page = _page("l40s", 10)
        if live:
            best = min(r["hourly_equiv_usd"] for _, r in live)
            by_label = {}
            for (gpu, vram), r in live:
                if r["hourly_equiv_usd"] == best:
                    by_label.setdefault(f"{gpu} {vram}GB", []).append(r["advertiser"])
            names = " and ".join((f"{v[0]} {lab}" if len(v := sorted(set(vs))) == 1 else " and ".join(v) + f" (tie) {lab}")
                                 for lab, vs in sorted(by_label.items()))
            amts = " / ".join(f"${best * h:,.2f}" for h in (10, 100, 730))
            expected = f"Lowest on-demand L40S on this page (not marked out of stock): {names} at {amts} (10 / 100 / 730 h)"
            lines = re.findall(r"Lowest on-demand L40S on this page \(not marked out of stock\):[^<]*", page)
            assert len(lines) == 1 and lines[0].startswith(expected), (expected, lines)
            winners = {r["advertiser"] for _, r in live if r["hourly_equiv_usd"] == best}
            for _, r in live:  # no dearer vendor may be named on the page-lowest line
                if r["advertiser"] not in winners:
                    assert r["advertiser"] not in lines[0]
        else:
            assert "Lowest on-demand L40S on this page (not marked out of stock):" not in page
    else:
        require_in_feed(feed, "CloudRift", "L40S")


def test_h2_availability_wording_all_pages():
    for slug in ("h100", "a100", "l40s", "rtx-4090"):
        for h in (10, 100, 730):
            assert "except rows whose current reading is out of stock when checked" in _page(slug, h)
            if h == 730:
                assert "730 h on 1 GPU (730 h average (24 × 365 / 12); a 30-day month such as November is 720 h)" in _page(slug, h)


def test_i1_rtx4090_page_lowest_line_from_feed():
    for h in (10, 100, 730):
        s = _page("rtx-4090", h)
        assert "only 2" not in s and "No &#x27;cheapest" not in s
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    low = lowest_on_demand(feed, "RTX 4090")
    page4090 = _page("rtx-4090", 100)
    if low:
        assert "Lowest on-demand RTX 4090 on this page (not marked out of stock):" in page4090
        assert low["advertiser"] in page4090
    else:
        assert ranked(feed, gpu="RTX 4090") or held_rows(feed, gpu="RTX 4090")
    assert "Lowest in-stock" not in "".join(_page(g, 100) for g in ("a100", "h100", "l40s", "rtx-4090"))
    assert "static page label" in (ROOT / "gpu/rtx-4090/index.html").read_text() if (ROOT / "gpu/rtx-4090/index.html").exists() else True


def test_j_site_wording():
    for g in ("a100", "h100"):
        for h in (10, 100, 730):
            s = _page(g, h)
            assert "only in-stock vendor" not in s
    assert "Listed but not ranked: no second vendor offers this exact variant in stock (form factor and memory); variants are never mixed; rows marked out of stock come last." in _page("h100", 100) + _page("a100", 100)
    inst = (ROOT / "install/index.html").read_text()
    from core.deals import VERSION
    assert "0.3.23" not in inst and "history: tested on version" not in inst and f"version {VERSION}" in inst
    cheap_path = ROOT / "gpu/cheapest-rtx-4090-rental/index.html"
    assert cheap_path.is_file()
    cheap = cheap_path.read_text()
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    low = lowest_on_demand(feed, "RTX 4090")
    if low:
        assert low["advertiser"] in cheap
    else:
        assert ranked(feed, gpu="RTX 4090") or held_rows(feed, gpu="RTX 4090")
        assert "Packet.ai" in cheap or "not ranked" in cheap.lower() or mentions_hold(cheap)
        assert "Cheapest RTX 4090" not in cheap
    exp = "Where a status is shown, it is a snapshot from the time in the row, not a guarantee."
    for p in ("gpu/price-comparison/index.html", "gpu/cheapest-rtx-4090-rental/index.html", "tools/gpu-cost-calculator/index.html"):
        t = (ROOT / p).read_text()
        assert "separate later check" not in t and "separate, later check" not in t
    assert exp in (ROOT / "gpu/price-comparison/index.html").read_text()
    assert exp in (ROOT / "lanternworks/index.html").read_text()
    import glob
    specs = [open(f).read() for f in glob.glob(str(ROOT / "gpu/*/index.html"))]
    assert any("vendor-labelled" in t and exp in t for t in specs)


def test_j3_page_ties_match_mcp_rule():
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import gpu_pages as gp
    class G:
        esc = staticmethod(lambda s: s)
    base = {"gpu": "X", "tier_class": "on-demand", "hourly_equiv_usd": 0.42}
    rows = [{**base, "advertiser": "B"}, {**base, "advertiser": "A"}, {**base, "advertiser": "C", "hourly_equiv_usd": 0.5}]
    assert gp._tied_names(G, rows, rows[0]) == "A and B (tie)"
    assert gp._tied_names(G, rows[2:], rows[2]) == "C"


def test_j5_explainer_not_doubled():
    import glob
    for f in glob.glob(str(ROOT / "gpu/*/index.html")):
        assert "Where a status is shown, Where" not in open(f).read()


def test_0327_new_h100_a100_rows_live_and_sourced():
    import json
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    want = {("Jarvislabs", "H100"), ("Civo", "H100"), ("Oblivus", "H100"), ("E2E Networks", "H100"),
            ("Jarvislabs", "A100"), ("Civo", "A100"), ("Oblivus", "A100"), ("E2E Networks", "A100")}
    got = {(r["advertiser"], r["gpu"].split()[0]) for r in feed["rates"]}
    held = {(h["vendor"], x["gpu"].split()[0]) for h in feed["held_stale"] for x in h["records"]}
    assert want <= got | held  # live, or held with a reason (E2E H100: page now INR-only, Nov 1)
    for r in feed["rates"]:
        if r["advertiser"] in {"Jarvislabs", "Civo", "Oblivus", "E2E Networks"}:
            assert r["region"] and not r["interruptible"]
            if r["advertiser"] == "Civo" and "commitment" in (r.get("tier") or "").lower():
                assert r["tier_class"] == "reserved"
            else:
                assert r["tier_class"] == "on-demand"
            if r["advertiser"] not in {"Oblivus", "Civo"}:
                assert r["availability"]["in_stock"] is None
            if r["advertiser"] == "Civo":
                # Public product-page statusText is a firm In stock / Out of stock signal (gigawatt).
                # When the claim is still live at the build clock, in_stock must be present.
                # When it has aged past the stale cut, the stale label must stay visible (exact
                # 'unknown' would hide it). Do not invent stock; source stays the product page.
                a = r["availability"]
                assert (a.get("source") or "").startswith("https://www.civo.com/ai/")
                if a.get("availability_stale"):
                    assert a["in_stock"] is None
                    assert str(a.get("status") or "").startswith("unknown (stale availability, last checked")
                else:
                    assert a["in_stock"] is not None
    ob = [r for r in feed["rates"] if r["advertiser"] == "Oblivus"]
    # Dec 24: Oblivus is under a vendor-health hold (last-good retained, not ranked). With no ranked Oblivus
    # row, require every Oblivus H100/A100 record to be held with a reason instead of requiring live rows.
    ob_held = [h for h in feed["held_stale"] if h["vendor"] == "Oblivus"]
    if not ob:
        assert ob_held and all(str(h.get("reason") or "").strip() for h in ob_held), "Oblivus neither ranked nor held with a reason"
        assert {("Oblivus", "H100"), ("Oblivus", "A100")} <= held
    for r in ob:  # J6: quote and stock count from the same capture
        a = r["availability"]
        if a.get("availability_stale"):  # expired same-capture stock: unknown, never an old in-stock claim
            assert a["in_stock"] is None
            continue
        if "stock_level" not in a:  # Scout-sourced claim (v3.x), not the same-capture page count
            continue
        assert a["in_stock"] is (int(a["stock_level"]) > 0)
        assert a["same_capture_as_price"] and a["checked_at"] == r["verified_at"]
        assert f"Available Stock {a['stock_level']} " in r["evidence"]["quote"] and "(count shown on the vendor page, changes often)" in a["detail"]
    for slug in ("h100", "a100"):
        s = _page(slug, 100)
        for v in ("Jarvislabs", "Civo", "Oblivus", "E2E Networks"):
            assert v in s or (v, slug.upper()) in held
    # SDPE-30: re-added from official vm.massedcompute.com/pricing (was pulled 2026-10-29).
    # Dec 24: Massed Compute is under a vendor-health hold; held with a reason is accepted, a silent drop is not.
    massed_held = any(h["vendor"] == "Massed Compute" and str(h.get("reason") or "").strip()
                      and any(x["gpu"].split()[0] == "H100" for x in h["records"]) for h in feed["held_stale"])
    assert "Massed Compute" in _page("h100", 100) or massed_held


def test_0327_old_note_cleared_and_tie_rule_shared():
    old = "Stock changes within minutes"
    for f in ("api/v1/gpu-prices.json", "api/v1/gpu/a100.json", "api/v1/gpu/h100.json", "api/v1/gpu/rtx-4090.json",
              "tools/gpu-cost-calculator/index.html"):
        assert old not in (ROOT / f).read_text(), f
    from core import gpu_availability as ga
    assert ga.NOTE == ga.STOCK_EXPLAINER and ga.NOTE.startswith("Where a status is shown")
    import core.deals as d, scripts.gpu_pages as gp
    assert gp.tie_label is d.tie_label
    rows = [{"advertiser": "A", "gpu": "H100", "tier": "On-demand", "hourly_equiv_usd": 2.0, "availability": {}},
            {"advertiser": "B", "gpu": "H100", "tier": "On-demand", "hourly_equiv_usd": 2.0, "availability": {}}]
    assert d.tie_label(rows, rows[0]) == "A and B (tie)"


def test_j7_regions_cite_supporting_urls():
    """Region citations live on the vendor records, not only on ranked rates.

    Auto-refresh rows drop out of api/v1/gpu-prices.json `rates` after 48h at
    generate time (T41-12) even when the USD figure is still on the page, so
    this must not read the live feed. Read the committed vendor files instead.
    """
    import json
    pricing = ROOT / "data" / "gpu_pricing"

    def regions(name):
        doc = json.loads((pricing / name).read_text())
        return [r["region"] for r in doc.get("records") or [] if r.get("region")]

    e2e = regions("e2e-networks.json")
    assert e2e and all("https://www.e2enetworks.com/pricing.md" in r and "INR" not in r for r in e2e)
    civo = regions("civo.json")
    assert civo and any("https://www.civo.com/docs/overview/regions" in r for r in civo)
    oblivus = regions("oblivus.json")
    assert oblivus and any("MON1" in r for r in oblivus)
    jarvis = regions("jarvislabs.json")
    assert jarvis and any("India" in r for r in jarvis)



def test_j8_cheapest_a100_summary_names_memory_sizes():
    path = ROOT / "gpu/cheapest-a100-rental/index.html"
    assert path.is_file()
    s = path.read_text()
    import re
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    jar = [r for r in feed["rates"] if r["advertiser"] == "Jarvislabs" and "A100" in (r.get("gpu") or "") and r.get("vram_gb") == 40
           and r.get("tier_class") == "on-demand" and (r.get("availability") or {}).get("in_stock") is not False]
    if jar:
        price = jar[0]["hourly_equiv_usd"] * 100
        assert "Jarvislabs A100 40GB" in s and "On-demand" in s
    else:
        require_in_feed(feed, "Jarvislabs")
    try:
        b = _cheapest_a100_80(feed)
    except ValueError:
        b = None
    if b:
        clause = "memory sizes differ; cheapest on-demand A100 80GB among tracked providers: " + _label(b) + f" at ${b['hourly_equiv_usd'] * 100:,.2f} per 100 h"
        if "memory sizes differ; cheapest on-demand A100 80GB" in s:
            assert clause in s
        # Clause is omitted when no second memory size is ranked (e.g. 40GB rows 48h-held).
    else:
        assert "cheapest on-demand A100 80GB among tracked providers:" not in s

def test_index_a100_is_80gb_only():
    import json
    idx = json.loads((ROOT / "api/v1/gpu-price-index.json").read_text())
    assert idx["series_vram_gb"]["A100"] == 80
    import sys; sys.path.insert(0, str(ROOT / "scripts")); import gpu_index
    assert gpu_index.series_of({"gpu": "A100", "vram_gb": 40}) is None and gpu_index.series_of({"gpu": "A100", "vram_gb": 80}) == "A100"
    assert gpu_index.series_of({"gpu": "A100", "vram_gb": None}) is None
    assert "A100 series is 80 GB only" in (ROOT / "docs/GPU-INDEX-METHODOLOGY.md").read_text()



def test_j8_80gb_clause_covers_every_variant_from_feed():
    import json, re
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    c = [r for r in feed["rates"] if r["gpu"].split()[0] == "A100" and r.get("vram_gb") == 80 and r["tier_class"] == "on-demand"
         and (r.get("availability") or {}).get("in_stock") is not False]
    path = ROOT / "gpu/cheapest-a100-rental/index.html"
    assert path.is_file()
    s = path.read_text()
    m = re.search(r"cheapest on-demand A100 80GB among tracked providers: (.*?) at \$([\d,]+\.\d\d)", s)
    if c and m:
        b = min(c, key=lambda r: (r["hourly_equiv_usd"], r["advertiser"]))
        assert m.group(1).startswith(b["advertiser"]) and float(m.group(2).replace(",", "")) == round(b["hourly_equiv_usd"] * 100, 2)
    elif c and not m:
        # 80GB on-demand exists but the cheapest-a100 page omitted the differ-by-memory clause
        # (no ranked 40GB counterpart). Still require the cheapest 80GB vendor to be named somewhere.
        b = min(c, key=lambda r: (r["hourly_equiv_usd"], r["advertiser"]))
        assert b["advertiser"] in s
    else:
        assert not m
        require_in_feed(feed, "Jarvislabs")

def _ranked_rows(slug):
    import re
    s = (ROOT / f"gpu/cheapest-{slug}-rental/index.html").read_text()
    return [re.findall(r"<tr.*?</tr>", t.split("</tbody>")[0], re.S) for t in s.split("<tbody>")[1:]]  # one list per table


def test_k1_cheapest_pages_rank_out_of_stock_last():
    import glob
    for p in glob.glob(str(ROOT / "gpu/cheapest-*-rental/index.html")):
        slug = p.split("cheapest-")[1].split("-rental")[0]
        for table in _ranked_rows(slug):
            seen = False
            for r in table:
                o = _oos_marked(r)
                assert not (seen and not o), (slug, r[:200])
                seen |= o


def test_k2_cost_a100_any_variant_80gb_line_from_feed():
    import json
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    # Same rule as scripts/cost_pages.py: the any-variant 80GB line is emitted only when a
    # live (not out-of-stock) non-80GB A100 sits on the page beside a live 80GB row.
    allg = cost_pages.eligible(feed, "A100")
    live_all = [((gpu, vram), r) for (gpu, vram), rows in allg.items() for r in rows if not cost_pages.oos(r)]
    big = [((gpu, vram), r) for (gpu, vram), r in live_all if vram == 80]
    assert big, "eligible on-demand A100 80GB rates should still be in the feed"
    if any(v != 80 for (_, v), _ in live_all):
        b80 = min(r["hourly_equiv_usd"] for _, r in big)
        n80 = " and ".join(sorted({f"{r['advertiser']} {gpu} 80GB" for (gpu, _), r in big if r["hourly_equiv_usd"] == b80}))
        n80 += " (tie)" if len({r["advertiser"] for _, r in big if r["hourly_equiv_usd"] == b80}) > 1 else ""
        want = (f"Cheapest A100 80GB (any variant) among tracked providers: {n80} at "
                + " / ".join(f"${b80 * h:,.2f}" for h in (10, 100, 730)))
        for h in (10, 100, 730):
            assert want in _page("a100", h)
    else:
        for h in (10, 100, 730):
            page = _page("a100", h)
            assert "Cheapest A100 80GB (any variant) among tracked providers:" not in page
            for _, r in big:
                assert r["advertiser"] in page


def test_scout_v25_lambda_clore_render():
    import json
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    pending = [h for h in feed.get("held_stale") or []
               if h.get("vendor") == "Lambda" and str(h.get("reason") or "").startswith("not yet in effect:")]
    lam_ranked = [r for r in feed["rates"] if r["advertiser"] == "Lambda"]
    if not lam_ranked:
        # Fully held (including the 48h T41-12 generate-time hold): still in the feed, no ranked auth label to assert.
        require_in_feed(feed, "Lambda")
        for slug in ("a100", "h100", "rtx-4090", "l40s"):
            assert "Clore.ai" not in "".join(_page(slug, h) for h in (10, 100, 730))
        if not _fresh():
            return
        # Fresh availability snapshot, but Lambda rates are held: skip ranked source_label and continue for Clore/RunPod rules.
        lam = []
    elif not _fresh():  # stale snapshot: Lambda/Clore claims are unknown, the Lambda auth label stays
        lam = [r["availability"] for r in lam_ranked if r["availability"].get("origin") == "scout"]
        # stale (collected > 8 h) or expired within the build horizon: either way no claim is shown.
        # Rows held as not-yet-effective are also absent from rates until price_effective_at.
        if pending:
            assert lam == []
        else:
            assert lam and all(a["in_stock"] is None and str(a.get("status", "")).startswith("unknown") for a in lam if a.get("checked_at"))
        for slug in ("a100", "h100", "rtx-4090", "l40s"):
            assert "Clore.ai" not in "".join(_page(slug, h) for h in (10, 100, 730))
        return
    else:
        lam = [r for r in lam_ranked if r["availability"].get("in_stock") is not None]
        if pending:
            assert lam == []
        else:
            assert all(r["availability"]["source_label"] == "authenticated vendor API (not publicly reproducible)" for r in lam)
    cla = [r for r in feed["rates"] if r["advertiser"] == "Clore.ai" and r["availability"].get("in_stock") is not None]
    # Gauge rel053: a newer Clore snapshot (same capture as the price) carries its own available-listing count
    assert all(r["availability"].get("same_capture_as_price") and r["availability"].get("stock_level") for r in cla if r["availability"].get("origin") == "record")
    cl = [r for r in cla if r["availability"].get("origin") == "scout"]
    # Scout v35e publishes Clore rows with in_stock null (no claim, no expiry): zero Clore claims is valid
    assert all("offer_count" not in r["availability"] and r["availability"]["unrented_servers"] > 0 for r in cl)
    s = (ROOT / "gpu/cheapest-rtx-4090-rental/index.html").read_text()
    assert not cl or "unrented servers (one server may hold several GPUs)" in s
    for slug in ("a100", "h100", "rtx-4090", "l40s"):
        assert "Clore.ai" not in "".join(_page(slug, h) for h in (10, 100, 730))
    av = json.loads((ROOT / "data/gpu_availability/latest.json").read_text())
    assert av["imported_rows"] == len(av["rows"]) >= 25
    # RunPod in_stock-null rows: exact "unknown" while last_known is within the stale cut;
    # the exact #323/#326 stale label once it is past the cut. That rule ages 8h after
    # last_known_at (checked_at may be newer on a failed check); the label uses last_known_at.
    # Same clock as the generator: the committed feed_updated_at + 25-min horizon
    # (the autouse pin always uses the feed stamp; a leftover job clock must not
    # override it). Do not key the cut on checked_at alone, and do not accept a
    # regex that would match any "last checked" date.
    from core.gpu_availability import build_now, stale_guard
    now = build_now()
    for r in feed["rates"]:  # every row Scout checked shows its checked_at, unknown included
        a = r["availability"]
        if a.get("source") and "runpod" in a["source"] and a["in_stock"] is None:
            assert a["checked_at"]
            src = {k: v for k, v in a.items() if k not in ("availability_stale", "status")}
            expected = stale_guard(src, now)
            if expected.get("availability_stale"):
                assert a["status"] == expected["status"]
            else:
                assert a["status"] == "unknown"


def test_scout_v25_runpod_stale_label_follows_last_known_not_newer_checked_at(monkeypatch):
    """#323/#326: last_known_at 07:47 ET is >8h old at render; a newer checked_at must not
    demand bare 'unknown'. Expect the exact stale label (not a substring / regex)."""
    from datetime import datetime, timezone
    from core.gpu_availability import stale_guard, et_time
    monkeypatch.setenv("LW_AVAIL_NOW", "2026-11-24T00:55:19Z")
    monkeypatch.setenv("LW_BUILD_HORIZON_MIN", "25")
    last_known_at = "2026-11-23T12:47:12Z"
    assert et_time(last_known_at) == "2026-11-23 07:47 ET"
    # 12:47:12Z + 8h = 20:47:12Z; import render 00:55:19Z is 12.1h later.
    assert (datetime(2026, 11, 24, 0, 55, 19, tzinfo=timezone.utc)
            - datetime(2026, 11, 23, 12, 47, 12, tzinfo=timezone.utc)).total_seconds() / 3600 > 8
    want = "unknown (stale availability, last checked 2026-11-23 07:47 ET)"
    a = {"origin": "scout",
         "source": "https://api.runpod.io/graphql gpuTypes.lowestPrice(secureCloud:true)",
         "in_stock": None, "checked_at": "2026-11-24T00:50:00Z",
         "last_known_in_stock": True, "last_known_at": last_known_at}
    from core.gpu_availability import build_now
    got = stale_guard(dict(a), build_now())
    assert got["availability_stale"] is True and got["status"] == want



def test_k2_mcp_a100_summary_names_cheapest_80gb():
    import json, sys
    sys.path.insert(0, str(ROOT))
    from core import deals as D
    data = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    out = D.compare_gpu_prices(data, "A100", on_demand_only=True)
    b = _cheapest_a100_80(data)
    assert f"Memory sizes differ (cheapest on-demand 80GB: {_label(b)} at ${b['hourly_equiv_usd']:.2f}/hr, {b['tier']})" in out["summary"]


def test_k2_mcp_a100_summary_pinned_fixture():
    """Fixture-pinned: a small fixed feed where the cheapest 80GB row is out of stock, so the next in-stock one is named."""
    import copy, sys
    sys.path.insert(0, str(ROOT))
    from core import deals as D
    base = next(r for r in FEED["rates"] if r["gpu"].split()[0] == "A100" and r.get("vram_gb") == 80 and r["tier_class"] == "on-demand"
                and not r["interruptible"])
    def row(adv, gpu, vram, price, in_stock):
        r = copy.deepcopy(base)
        r.update(advertiser=adv, gpu=gpu, vram_gb=vram, price_usd=price, hourly_equiv_usd=price, tier="On-demand")
        r["availability"] = {**(r.get("availability") or {}), "in_stock": in_stock,
                             "status": "out_of_stock" if in_stock is False else (r.get("availability") or {}).get("status")}
        return r
    data = {**FEED, "rates": [row("VendorA", "A100 SXM", 80, 1.00, False), row("VendorB", "A100", 80, 1.20, None),
                              row("VendorC", "A100 PCIe", 40, 0.50, None)]}
    assert _cheapest_a100_80(data)["advertiser"] == "VendorB"
    out = D.compare_gpu_prices(data, "A100", on_demand_only=True)
    assert "Memory sizes differ (cheapest on-demand 80GB: VendorB A100 80GB at $1.20/hr, On-demand)" in out["summary"]


def _fresh():
    import json
    from datetime import datetime, timezone
    from core.gpu_availability import AVAIL_MAX_AGE_H, age_hours
    c = json.loads((ROOT / "data/gpu_availability/latest.json").read_text())["collected_at"]
    h = age_hours(c)
    if h is None or h > AVAIL_MAX_AGE_H:
        return False
    # v3.2: Scout may shorten per-row lifetimes; once every row's claim has expired the snapshot is effectively stale
    from core.gpu_availability import _parse
    rows = json.loads((ROOT / "data/gpu_availability/latest.json").read_text()).get("rows") or []
    import os
    from datetime import timedelta
    from core.gpu_availability import now_utc
    now = now_utc() + timedelta(minutes=int(os.environ.get("LW_BUILD_HORIZON_MIN") or 25))  # same clock (LW_AVAIL_NOW) and build horizon as the generator
    return any(r.get("availability_expires_at") and _parse(r["availability_expires_at"]) > now for r in rows)


def test_0330_other_variants_intro_and_in_stock_time():
    s = _page("a100", 100)
    sec = s.split("Other variants (not compared)")[1].split("</ul>")[0]
    assert "Listed but not ranked: no second vendor offers this exact variant in stock (form factor and memory); variants are never mixed; rows marked out of stock come last." in sec
    if _fresh() and "(available when checked" in sec:  # pages built from a fresh snapshot: in-stock rows show their check time like out-of-stock rows
        assert "(available when checked at 20" in sec and "; valid until " in sec and "after that treat as unknown)" in sec and "data-av-expires=" in sec
    assert ("<!-- av-stale -->" in s) == ("data-av-checked" in s)  # expiry script wherever a dated claim is shown


def test_0330_stale_guard_unit():
    from datetime import datetime, timedelta, timezone
    from core.gpu_availability import stale_guard
    t = datetime(2026, 10, 30, 1, 14, 24, tzinfo=timezone.utc)
    a = {"status": "available when checked", "in_stock": True, "checked_at": "2026-10-30T01:14:24Z", "origin": "scout",
         "source_label": "authenticated vendor API (not publicly reproducible)"}
    assert stale_guard(a, t + timedelta(hours=7.9)) is a
    s = stale_guard(a, t + timedelta(hours=9))
    assert s["in_stock"] is None and s["availability_stale"] is True
    assert s["status"] == "unknown (stale availability, last checked 2026-10-29 21:14 ET)"
    rec = {"status": "out of stock when checked", "in_stock": False, "checked_at": "2026-10-01T00:00:00Z", "origin": "record"}
    assert stale_guard(rec, t)["in_stock"] is None  # record-level (J6 same-capture) stock expires the same way
    assert stale_guard({"in_stock": False, "checked_at": "2026-10-01T00:00:00Z"}, t)["in_stock"] is False  # no origin: untouched


def _0330_frozen_feed():
    """Pinned A100 compare feed. Not the live checkout, not wall clock.

    Includes the cases the live-feed version of this test tripped over: a
    cheaper confirmed out-of-stock row (ranks last among fresh prices) and a
    cheaper degraded (>48h) price (lead_key: after every fresh row). Scout
    stock is fresh at T and stale at T+9h.
    """
    from datetime import datetime, timedelta, timezone
    t = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
    stamp = "2026-11-20T12:00:00Z"
    old = (t - timedelta(hours=72)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def rate(*, vendor, price, tier="On-demand", availability=None, verified=stamp):
        rec = {
            "advertiser": vendor,
            "gpu": "A100",
            "vram_gb": 80,
            "tier": tier,
            "hourly_equiv_usd": price,
            "billing_unit": "hourly",
            "gpu_count": 1,
            "min_gpus": 1,
            "verified_at": verified,
            "checked_at": verified,
            "availability": availability or {"status": "unknown", "in_stock": None, "checked_at": verified},
        }
        return rec

    scout = {
        "status": "available when checked",
        "in_stock": True,
        "checked_at": stamp,
        "origin": "scout",
        "source_label": "authenticated vendor API (not publicly reproducible)",
    }
    rates = [
        rate(vendor="VendorU", price=1.20),
        rate(vendor="VendorS1", price=1.50, availability=dict(scout)),
        rate(vendor="VendorS2", price=2.00, availability=dict(scout)),
        rate(vendor="VendorO", price=0.80, availability={"status": "out of stock when checked", "in_stock": False, "checked_at": stamp}),
        rate(vendor="VendorR", price=0.50, tier="1 Month (reserved)"),
        rate(vendor="VendorD", price=1.10, verified=old),
    ]
    return t, {"rates": rates, "held_stale": [], "feed_updated_at": stamp}


def test_0330_mcp_stale_rows_unknown_not_ranked_last():
    """Stale scout stock becomes unknown and is not ranked out-of-stock-last.

    Ranking itself is unchanged: reserved last, degraded prices after fresh
    prices (lead_key, 48h), confirmed out-of-stock after in-stock/unknown,
    then hourly price. The previous assertion used the live gpu-prices.json
    and required every non-reserved result to be in pure price order, which
    breaks when a degraded row (e.g. E2E A100 $1.98 / $2.10) correctly sorts
    after fresher, higher prices.
    """
    from datetime import timedelta
    from core import deals as D
    t, data = _0330_frozen_feed()
    fresh = D.compare_gpu_prices(data, "A100", limit=25, now=t + timedelta(minutes=1))
    stale = D.compare_gpu_prices(data, "A100", limit=25, now=t + timedelta(hours=9))
    scout = [r for r in stale["results"] if (r.get("availability") or {}).get("origin") == "scout"]
    assert scout and all(r["in_stock"] is None for r in scout)
    assert all(r["availability"].get("availability_stale") for r in scout if r["availability"].get("checked_at"))
    assert "stale availability" not in fresh["summary"]
    # Scout stock claims have expired; a non-scout confirmed OOS row still belongs in the summary.
    assert "available when checked" not in stale["summary"]
    assert all("available when checked" not in ((r.get("availability") or {}).get("status") or "") for r in scout)
    assert all("out of stock when checked" not in ((r.get("availability") or {}).get("status") or "") for r in scout)
    assert "VendorO" in stale["summary"] and "out of stock when checked" in stale["summary"]
    # #130: rows sold only as multi-GPU allocations are excluded for the 1-GPU default, never ranked
    assert all((r.get("min_gpus") or 1) <= 1 for r in stale["results"])
    # Exact intended order on the fixture (not the live feed).
    # Default compare omits reserved. Among the rest: fresh unknown/in-stock
    # by price, then confirmed OOS, then degraded.
    assert [r["advertiser"] for r in stale["results"]] == [
        "VendorU", "VendorS1", "VendorS2", "VendorO", "VendorD",
    ]
    assert all(r["advertiser"] != "VendorR" for r in stale["results"])
    peers = [r for r in stale["results"] if r["advertiser"] in {"VendorU", "VendorS1", "VendorS2"}]
    p = [r["hourly_usd"] for r in peers]
    assert p == sorted(p) == [1.20, 1.50, 2.00]
    assert {r["advertiser"] for r in scout} == {"VendorS1", "VendorS2"}
    # Confirmed OOS is still last among fresh rows; stale scout unknown is not last.
    assert stale["results"][3]["advertiser"] == "VendorO" and stale["results"][3]["in_stock"] is False
    s1 = next(r for r in fresh["results"] if r["advertiser"] == "VendorS1")
    assert s1["in_stock"] is True
    # When the cheapest fresh row is itself in-stock scout, the summary cites the check time.
    lead_data = {**data, "rates": [r for r in data["rates"] if r["advertiser"] != "VendorU"]}
    lead = D.compare_gpu_prices(lead_data, "A100", limit=25, now=t + timedelta(minutes=1))
    assert lead["results"][0]["advertiser"] == "VendorS1" and lead["results"][0]["in_stock"] is True
    c = lead["results"][0]["availability"]["checked_at"].replace("T", " ")[:16]
    assert f"available when checked {c}Z" in lead["summary"]


def test_0330_import_refuses_old_snapshot(tmp_path):
    import json, subprocess, sys
    src = json.loads((ROOT / "data/gpu_availability/latest.json").read_text())
    rows = [dict(r, availability_checked_at="2020-01-01T00:00:00Z", in_live_feed=True) for r in src["rows"]]
    f = tmp_path / "old.json"
    f.write_text(json.dumps({"version": "2.5", "rows": rows}))
    before = (ROOT / "data/gpu_availability/latest.json").read_bytes()
    p = subprocess.run([sys.executable, str(ROOT / "scripts/import_scout_availability.py"), str(f)], capture_output=True, text=True)
    assert p.returncode != 0 and "refus" in (p.stderr + p.stdout)  # stale or (N4) no manifest: refused either way
    assert (ROOT / "data/gpu_availability/latest.json").read_bytes() == before


def test_re17_expires_at_on_every_stock_claim():
    import json
    from datetime import timedelta
    from core.gpu_availability import AVAIL_MAX_AGE_H, _parse
    feeds = [json.loads((ROOT / "api/v1/gpu-prices.json").read_text())["rates"]]
    feeds += [json.loads(p.read_text()).get("rows") or [] for p in (ROOT / "api/v1/gpu").glob("*.json") if p.name != "index.json"]
    n = 0
    for rows in feeds:
        for r in rows:
            a = r.get("availability") if isinstance(r.get("availability"), dict) else {}
            if a.get("in_stock") is None:
                continue  # unknown (stale, expired or held): never available; expiry may be kept for reference
            n += 1
            # v3.2: Scout may shorten a claim's lifetime; never longer than 8 h
            assert _parse(a["availability_expires_at"]) <= _parse(a["checked_at"]) + timedelta(hours=AVAIL_MAX_AGE_H)
    assert n or not _fresh()
    fa = (ROOT / "for-agents/index.html").read_text()
    assert "availability_expires_at" in fa and "after that treat as unknown" in fa
    assert "availability_expires_at" in (ROOT / "llms.txt").read_text()
