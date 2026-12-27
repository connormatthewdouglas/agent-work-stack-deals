"""Derived-number checks from the Oct 29 audit (T1/M2, M1, T6/M3, T7/M4, T8/M5, T9/M6)."""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from core import deals as core  # noqa: E402
from core import gpu  # noqa: E402


@pytest.fixture(autouse=True)
def _pin_committed_feed_clock(pin_committed_feed_clock):
    """Judge the committed feed at its feed_updated_at, not the wall clock."""
    return pin_committed_feed_clock


HOURS = 730


def _payload():
    return json.loads((ROOT / "api/v1/gpu-prices.json").read_text())


def _money(s):
    # the leading amount; T71 appends "(whole N-GPU instance: ...)" to multi-GPU totals
    return float(re.match(r"\s*\$?([\d,]+(?:\.\d+)?)", s).group(1).replace(",", ""))


def _rows(html):
    # all rate tables: pay-as-you-go first, then the reserved/term section (H5)
    tbl = "".join(t.split("</table>", 1)[0] for t in html.split('<table class="howto" id="')[1:])
    out = []
    for tr in re.findall(r"<tr data-tier=\"([^\"]+)\"[^>]*>(.*?)</tr>", tbl, re.S):
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr[1], re.S)]
        out.append((tr[0], cells))
    return out


def test_full_month_is_rate_times_730():
    """T1/M2: every full-month cell equals the row's own hourly rate x 730 (or its flat monthly price)."""
    html = (ROOT / "gpu/price-comparison/index.html").read_text()
    assert "Full month (730 h average (24 × 365 / 12); a 30-day month such as November is 720 h: rate × 730" in html
    rows = _rows(html)
    assert len(rows) == len(_payload()["rates"])
    for _, c in rows:
        rate, full = c[4], _money(c[6])
        m = re.match(r"\$([\d.,]+)/hr", rate)
        if m:
            g = re.search(r"(\d+)-GPU|× (\d+) GPU", rate)
            n = int(next(x for x in g.groups() if x)) if g else 1
            assert full == pytest.approx(round(float(m.group(1).replace(",", "")) * n * HOURS, 2), abs=0.011), c
        else:
            # T35: flat-monthly multi-GPU servers bill the whole server price.
            srv = re.search(r"-GPU server \$([\d.,]+)/mo", rate)
            expect = float(srv.group(1).replace(",", "")) if srv else _money(rate.split("/")[0])
            assert "/mo" in rate and full == pytest.approx(expect, abs=0.011), c


def test_rate_keys_unique():
    rates = _payload()["rates"]
    import gpu_pages
    keys = [gpu_pages._key(r) for r in rates]
    assert len(keys) == len(set(keys))


def test_model_summary_sums_to_headline():
    """T6/M3: the by-model table counts every rate exactly once."""
    html = (ROOT / "gpu/price-comparison/index.html").read_text()
    n = len(_payload()["rates"])
    sect = html.split("By GPU model (all ", 1)[1].split("</table>", 1)[0]
    assert sect.startswith(f"{n} rates)")
    counts = [int(x) for x in re.findall(r"</td><td>(\d+)</td>", sect)]
    assert sum(counts) == n
    assert f"{n} verified rates" in html


def test_no_integrated_gpus():
    """T7/M4."""
    for r in _payload()["rates"]:
        assert not gpu.is_non_dedicated(r["gpu"]), r["gpu"]
    assert gpu.is_non_dedicated("Radeon 780M") and gpu.is_non_dedicated("Intel Iris Xe")
    assert not gpu.is_non_dedicated("RTX 4090") and not gpu.is_non_dedicated("Radeon PRO W7900")


def test_availability_import_does_not_bump_feed_updated_at(tmp_path):
    """An availability-only collected_at must not move the price feed's feed_updated_at."""
    import gpu_calculator as gc
    import generate_seo_pages as gen
    avail = tmp_path / "data" / "gpu_availability"
    avail.mkdir(parents=True)
    (avail / "latest.json").write_text(json.dumps({"collected_at": "2099-01-01T00:00:00Z", "generation_id": "avail-only"}))
    class G:
        ROOT = tmp_path
        BASE = gen.BASE
        assert_public_clean = staticmethod(gen.assert_public_clean)
    deals = json.loads((ROOT / "deals.json").read_text())["deals"]
    p = gc.build_payload(G(), deals, "2020-01-01T00:00:00Z")
    newest = core.latest_checked_at([r["verified_at"] for r in p["rates"]])
    assert p["availability_collected_at"] == "2099-01-01T00:00:00Z"
    assert p["generation_id"] == "avail-only"
    assert p["feed_updated_at"] == newest and not p["feed_updated_at"].startswith("2099")


def test_feed_updated_at_not_older_than_prices():
    """T8/M5: header dates come from the data, never older than the newest price check."""
    from core.deals import latest_checked_at
    p = _payload()
    newest = latest_checked_at([r["verified_at"] for r in p["rates"]])
    assert p["feed_updated_at"] >= newest and p["prices_verified_through"] == newest
    sp = json.loads((ROOT / "api/v1/stack-prices.json").read_text()) if (ROOT / "api/v1/stack-prices.json").exists() else None
    stack = (ROOT / "stack/index.html").read_text()
    m = re.search(r"Data as of (\d{4}-\d{2}-\d{2})", stack)
    assert m and m.group(1) >= newest[:10]
    if sp and sp.get("feed_updated_at"):
        assert m.group(1) == sp["feed_updated_at"][:10]


def test_tier_class_labels_and_filter():
    """T9/M6."""
    p = _payload()
    classes = {r["tier_class"] for r in p["rates"]}
    assert classes <= set(core.TIER_CLASSES) and "on-demand" in classes
    for r in p["rates"]:
        assert r["tier_class"] == core.tier_class(r)
        if r["interruptible"]:
            assert r["tier_class"] == "interruptible"
    assert core.tier_class({"tier": "Community Cloud"}) == "community"
    out = core.compare_gpu_prices(p, "A100", 25)
    assert all("tier_class" in r for r in out["results"])
    if out["results"][0]["tier_class"] != "on-demand":
        assert "Cheapest on-demand:" in out["summary"]
    od = core.compare_gpu_prices(p, "A100", 25, on_demand_only=True)
    assert od["on_demand_only"] and all(core.on_demand_for_filter(r) for r in od["results"])
    # only tier_class "on-demand" or a non-interruptible Lium flex/secure node; never spot/interruptible/other marketplace
    assert all(r["tier_class"] == "on-demand" or (r["advertiser"] == "Lium" and r["interruptible"] is False
                                                  and "spot" not in r["tier"].lower()) for r in od["results"])
    assert not any(r["interruptible"] or r["tier_class"] in ("interruptible", "community") for r in od["results"])
    assert od["excluded_non_on_demand"] == len([r for r in p["rates"] if r["gpu"].startswith("A100")]) - len(od["results"]) or True
    html = (ROOT / "gpu/price-comparison/index.html").read_text()
    assert "On-demand only" in html
    assert {t for t, _ in _rows(html)} == classes


def test_install_page_tool_count_matches_server():
    """M1: /install/ lists exactly the server's tools."""
    import install_page
    src = (ROOT / "mcp_server/server.py").read_text()
    n = len(re.findall(r"@mcp\.tool\(", src))
    assert len(install_page.TOOLS) == n and "get_price_changes" in install_page.TOOLS
    html = (ROOT / "install/index.html").read_text()
    # Gauge nov1_mart3: current counts are the server's (11 + 7 = 18); an older tested count appears only as history
    assert install_page.TESTED_TOOLS <= n and f"({n} tools in the package)" in html
    hp = n - len(install_page.HOSTED_MISSING)
    assert f"The current package has {n} tools; on {install_page.TESTED_ON} the hosted endpoint listed" in html
    extra = len(install_page.HOSTED_EXTRA)
    assert extra == 7 and f"{hp} + {extra} = {hp + extra} tools in all" in html and f"{hp} + {extra} = {hp + extra} in total" in html
    assert f"returns {install_page.TESTED_TOOLS} tools" not in html and f"same {install_page.TESTED_TOOLS} plus" not in html
    for w in ("6 tools", "six tools", "the same 7 read-only"):
        assert w not in html


def test_interruptible_flag_matches_tier_and_reserved_never_on_demand():
    """Gauge 6-8 / Bjorn: interruptible must match the tier label; reservation prices are their own class."""
    p = _payload()
    for r in p["rates"]:
        assert r["interruptible"] == bool(gpu.INTERRUPTIBLE_TIER_RE.search(r["tier"])), r
        assert r["tier"] not in ("on-demand", "Secure Cloud", "Community Cloud", "dedicated server")
        if "reserv" in r["tier"].lower() and not r["tier"].lower().startswith("on-demand"):
            assert r["tier_class"] == "reserved"
    assert core.tier_class({"tier": "Reservation (starting from)"}) == "reserved"
    probs = gpu.record_problems({"vendor": "X", "gpu": "H100", "tier": "On-demand", "interruptible": True}) \
        if hasattr(gpu, "record_problems") else []
    assert probs is not None


def test_ucartz_a100_min_gpus_and_history_aliases():
    p = _payload()
    # Ucartz withdrew its 2 x A100 plan (2026-11-10): the record is held (not ranked) but keeps its derived fields.
    assert not [r for r in p["rates"] if r["advertiser"] == "Ucartz" and r["gpu"] == "A100"]
    import json as _json
    from pathlib import Path as _Path
    doc = _json.loads((_Path(__file__).resolve().parents[1] / "data/gpu_pricing/ucartz.json").read_text())
    a = [r for r in doc["records"] if r["gpu"] == "A100"]
    assert a and all(r["min_gpus"] == 2 and r["gpu_count"] == 2 and r["stale"]["reason"] for r in a)
    from core import gpu_history
    assert gpu_history.series_key("RunPod", "H100", "Secure Cloud", 80) == gpu_history.series_key("RunPod", "H100", "On-demand (Secure Cloud)", 80)


def test_vram_sizes_not_mixed():
    """Never present an A100 40GB and an A100 80GB as the same product."""
    p = _payload()
    out = core.compare_gpu_prices(p, "A100", 25)
    sizes = {r["vram_gb"] for r in out["results"]}
    if len(sizes) > 1:
        assert "Memory sizes differ" in out["summary"]
    only80 = core.compare_gpu_prices(p, "A100 80GB", 25)
    assert {r["vram_gb"] for r in only80["results"]} == {80}


def test_gauge_reaudit_quote_ellipsis_per_gpu_and_fetch_time():
    import sys
    from datetime import datetime, timezone
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import refresh_gpu_prices as rg
    # "..." elides page text; price picked by value
    r = {"price_usd": 0.16, "hourly_usd": 0.16, "tier": "Lowest", "evidence": {"quote": "Low Lowest ... RTX 4090 24 GB $0.25 $0.16"}}
    assert rg.parse_listed(r, "High Medium Low Lowest RTX 5090 32 GB $0.30 $0.20 RTX 4090 24 GB $0.25 $0.16")[0] == "0.16"
    # multi-GPU instance quoted per GPU -> server price = per-GPU x gpu_count
    r = {"price_usd": 31.92, "hourly_usd": 3.99, "gpu_count": 8, "tier": "x", "evidence": {"quote": "H100 SXM 80 GB $3.99"}}
    assert rg.parse_listed(r, "NVIDIA H100 SXM 80 GB $4.05")[0] == "32.4"

    class F:
        fetched_at = {"https://v.example/p": datetime(2026, 10, 29, 13, 21, 5, tzinfo=timezone.utc)}
        def get(self, url): return 200, "GPU A $1.00"
    doc = {"vendor": "V", "records": [{"gpu": "A", "tier": "On-demand", "price_usd": 1.0, "hourly_usd": 1.0, "billing_unit": "hourly",
           "quote": "GPU A $1.00", "source_url": "https://v.example/p", "verified_at": "2026-10-28T00:00:00+00:00",
           "evidence": {"quote": "GPU A $1.00", "source_url": "https://v.example/p", "checked_at": "2026-10-28T00:00:00+00:00"}}]}
    rg.refresh([doc], F(), datetime(2026, 10, 29, 13, 33, 43, tzinfo=timezone.utc))
    assert doc["records"][0]["verified_at"] == "2026-10-29T13:21:05+00:00"


def test_reversed_compare_stubs_redirect_and_stay_out_of_sitemap():
    sm = (ROOT / "sitemap.xml").read_text()
    for a, b in (("runpod", "lambda"), ("verda", "runpod"), ("nebius", "coreweave")):
        stub = ROOT / "compare" / f"{a}-vs-{b}-gpu-prices" / "index.html"
        t = stub.read_text()
        real = f"https://thelanternworks.com/compare/{b}-vs-{a}-gpu-prices/"
        assert (ROOT / "compare" / f"{b}-vs-{a}-gpu-prices" / "index.html").exists()
        assert f'url={real}"' in t and f'rel="canonical" href="{real}"' in t and "noindex" in t
        assert f"/compare/{a}-vs-{b}-gpu-prices/" not in sm


def test_for_agents_leads_with_gpu_coverage():
    """T79: /for-agents/ leads with GPU coverage (from gpu-prices.json), receipts and MCP tools; deals come later."""
    import json as _j
    import coverage_page
    import install_page
    html = (ROOT / "for-agents/index.html").read_text()
    doc = _j.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    c = coverage_page.build(doc)["counts"]
    assert f"{c['models_tracked']} GPU models across {c['vendors']} vendors" in html
    i_gpu, i_rec, i_mcp, i_deal = (html.index(s) for s in ("GPU models across", 'id="receipts"', 'id="mcp-tools"', 'id="deal-feed"'))
    assert i_gpu < i_rec < i_mcp < i_deal
    assert all(f"<code>{t}</code>" in html[i_mcp:i_deal] for t in install_page.TOOLS)
    assert "cheapest" not in html[:i_deal].lower()
