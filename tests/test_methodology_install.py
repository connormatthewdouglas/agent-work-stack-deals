"""Methodology page + framework install snippets (offline checks; live runs are recorded on /install/)."""
import html, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOSTED = "https://lantern-works-mcp.lantern-works.workers.dev/mcp"


def _pres(page):
    s = (ROOT / page / "index.html").read_text(encoding="utf-8")
    return s, [html.unescape(p) for p in re.findall(r'<div class="codebox"><pre>(.*?)</pre>', s, re.S)]


def test_framework_snippets_use_real_package_and_endpoint():
    s, pres = _pres("install")
    for anchor in ("llamaindex", "openwebui", "roo-code", "continue"):
        assert f'id="{anchor}"' in s and f'href="#{anchor}"' in s
    llama = next(p for p in pres if "llama_index.tools.mcp" in p)
    compile(llama, "llama", "exec")
    assert HOSTED in llama
    roo = next(json.loads(p) for p in pres if '"streamable-http"' in p)
    assert roo["mcpServers"]["lantern-works-deals"]["url"].startswith(HOSTED)
    cont = next(p for p in pres if "schema: v1" in p)
    assert "command: uvx" in cont and "- lantern-works-deals-mcp" in cont and "version:" in cont
    assert any(p.startswith("uvx mcpo") and p.endswith("uvx lantern-works-deals-mcp") for p in pres)


def test_methodology_page_reads_code_constants():
    src = (ROOT / "core" / "gpu.py").read_text(encoding="utf-8")
    stale = re.search(r"^STALE_DAYS\s*=\s*(\d+)", src, re.M).group(1)
    market = re.search(r"^MIN_MARKET_OFFERS\s*=\s*(\d+)", src, re.M).group(1)
    s = (ROOT / "methodology" / "index.html").read_text(encoding="utf-8")
    assert f"{stale} days" in s and f"fewer than {market} available offers" in s
    assert "MIT License" in s and "CC BY 4.0" in s and "Lantern Works" in s and "10:23 UTC" in s
    assert "Frosty" not in s
    assert "/methodology/" in (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    assert 'href="/methodology/"' in s or "/methodology/\"" in s


def test_free_credits_page_cited_and_clean():
    s = (ROOT / "gpu" / "free-credits" / "index.html").read_text(encoding="utf-8")
    import sys as _s
    _s.path.insert(0, str(ROOT / "scripts"))
    import free_credits_page as F
    for name, url, *_ in F.PROGRAMS:
        assert url.startswith("https://") and url in s, name
    assert s.count(f"checked {F.CHECKED}") >= len(F.PROGRAMS)
    main = s.split("<h1>", 1)[1].split("</table>", 1)[0]
    assert "Frosty" not in s and "commission" not in main.lower() and "?ref=" not in main
    assert "/gpu/free-credits/" in (ROOT / "sitemap.xml").read_text(encoding="utf-8")


def test_methodology_like_for_like_demo_from_feed():
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import methodology_page as m
    doc = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    rows = m.like_for_like(doc["rates"], doc.get("hours_per_month") or 730)
    s = (ROOT / "methodology" / "index.html").read_text(encoding="utf-8")
    assert 'id="like-for-like"' in s
    section = s.split('id="like-for-like"')[1].split('id="cadence"')[0]
    assert "cheapest" not in section.lower()
    if not rows:
        assert "No current like-for-like group" in section
    for x in rows:
        lo, hi = x["lo"], x["hi"]
        assert lo["tier_class"] == hi["tier_class"] == "on-demand" and not lo.get("interruptible") and not hi.get("interruptible")
        assert (lo["canonical_model"], lo["form_factor"], lo["vram_gb"], lo["gpu_count"]) == (hi["canonical_model"], hi["form_factor"], hi["vram_gb"], hi["gpu_count"])
        assert f'${x["gap_month"]:,}/mo per GPU' in s

def test_methodology_customers_buy_data_never_placement():
    s = (ROOT / "methodology" / "index.html").read_text(encoding="utf-8")
    assert 'id="placement"' in s
    assert "Customers buy data, never placement" in s
    assert "no vendor can pay to rank higher" in s
    assert "never changes the order" in s
    assert "Paid sponsorships or advertisements of any kind" in s
    assert "not offered for now" in s
    assert "Tracked on Lantern Works" in s
    assert "If we offer a" in s
    assert "Every price is copied from the vendor's own page or API" in s
    assert "money never sets or changes a price" in s
    assert "Prices are not entered by hand" not in s
    assert "cheapest tracked" not in s
    assert "Frosty" not in s
    assert "Connor" not in s
    assert "$49" not in s and "$99" not in s
    assert "P14" not in s and "P15" not in s
    # Existing anchors on this page stay present.
    for anchor in ("like-for-like", "placement", "collected", "verified", "held", "stock-expiry", "stock-row-status", "reserved", "cadence", "license"):
        assert f'id="{anchor}"' in s



def test_methodology_stock_expiry_and_data_age():
    s = (ROOT / "methodology" / "index.html").read_text(encoding="utf-8")
    assert 'id="stock-expiry"' in s
    assert "still valid at the exact instant" in s
    assert "availability_expires_at" in s
    assert "no grace period" in s and "no clock-skew tolerance" in s
    assert "data_age_hours" in s
    assert "not from when the feed file was written" in s
    assert "/api/#availability-expiry" in s
    assert "Frosty" not in s
