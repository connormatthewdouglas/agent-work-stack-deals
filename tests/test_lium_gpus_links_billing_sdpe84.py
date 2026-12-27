"""SDPE-84 (Lium Support, 2026-12-27): five more Lium GPU models, live filtered search Direct links, and
sourced egress / storage / billing metadata."""
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))


def _load(name):
    spec = importlib.util.spec_from_file_location(name + "_sdpe84", ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CL = _load("collect_lium")
SP = _load("spec_pages")
from core.gpu import build_rates, canonical_model  # noqa: E402
from core.ids import rate_id  # noqa: E402

GEN = "2026-12-27T12:48:38.242663Z"
NOW = datetime(2026, 12, 27, 12, 50, tzinfo=timezone.utc)
NODES = "https://lium.io/api/public/v1/nodes"

# Exact live gpu_model strings (nodes API, 2026-12-27) -> (our GPU name, VRAM, form factor)
NEW = {
    "RTX PRO 6000 Blackwell Workstation Edition": ("RTX PRO 6000 Workstation", 96, None),
    "RTX PRO 6000 Blackwell Max-Q Workstation Edition": ("RTX PRO 6000 Max-Q", 96, None),
    "RTX PRO 4500 Blackwell": ("RTX PRO 4500", 32, None),
    "RTX A4000": ("RTX A4000", 16, None),
    "A100 80GB PCIe": ("A100 PCIe", 80, "PCIe"),
}


def node(i, model, price, tier="secure", free=1, mn=1, mem=96, **kw):
    return {"id": i, "gpu_model": model, "tier": tier, "available_now": True, "available_gpu_count": free,
            "gpu_count": max(free, mn), "min_rentable_gpu_count": mn, "price_per_gpu_hour": price, "gpu_memory_gb": mem,
            "city": "X", "country": "Y", "rent_url": f"https://lium.io/browse-pods/{i}",
            "last_verified_at": "2026-12-27T12:40:00Z", **kw}


def payload():
    ns = [node("w1", "RTX PRO 6000 Blackwell Workstation Edition", 1.35),
          node("w2", "RTX PRO 6000 Blackwell Workstation Edition", 1.39, "spot", 1, 1),
          node("m1", "RTX PRO 6000 Blackwell Max-Q Workstation Edition", 1.40, free=1),
          node("m2", "RTX PRO 6000 Blackwell Max-Q Workstation Edition", 1.69, "spot", 8, 8),
          node("p1", "RTX PRO 4500 Blackwell", 0.44, mem=32),
          node("a4", "RTX A4000", 0.14, mem=16),
          node("ap", "A100 80GB PCIe", 1.40, free=2, mem=80),
          node("as1", "A100 80GB PCIe", 0.45, "spot", 2, 2, 80),
          node("as2", "A100 80GB PCIe", 0.70, "spot", 1, 1, 80),
          node("sx", "A100-SXM4-80GB", 1.30, free=8, mn=8, mem=80),
          node("sv", "RTX PRO 6000 Blackwell Server Edition", 1.49),
          node("old40", "A100-PCIE-40GB", 0.55, free=8, mn=8, mem=40)]
    return {"generated_at": GEN, "nodes": ns}


def build():
    return CL.build(payload(), None, NOW)


def search(model, count):
    gc = f"&gpu_count={count}" if count is not None else ""
    return (f"https://lium.io/?gpu={model.replace(' ', '%20')}{gc}&price_mode=gpu&sort=price"
            "&utm_source=lanternworks&utm_medium=listing")


def test_alias_table_maps_the_five_exact_feed_strings():
    for model, want in NEW.items():
        assert CL.ALIASES[model] == want
    # distinct names: Workstation, Max-Q and Server never share a GPU name; A100 PCIe is not A100 SXM
    names = {CL.ALIASES[m][0] for m in NEW} | {CL.ALIASES["RTX PRO 6000 Blackwell Server Edition"][0],
                                             CL.ALIASES["A100-SXM4-80GB"][0]}
    assert len(names) == 7
    assert "A100-PCIE-40GB" not in CL.ALIASES and "A100-SXM4-40GB" not in CL.ALIASES


def test_five_models_are_published_with_live_prices_and_stay_distinct():
    doc, log = build()
    rows = {(r["gpu"], r["tier"]): r for r in doc["records"]}
    ws = rows[("RTX PRO 6000 Workstation", "Marketplace secure node")]
    mq = rows[("RTX PRO 6000 Max-Q", "Marketplace secure node")]
    assert ws["hourly_usd"] == 1.35 and mq["hourly_usd"] == 1.40
    assert ws["lium_model"] == "RTX PRO 6000 Blackwell Workstation Edition"
    assert mq["lium_model"] == "RTX PRO 6000 Blackwell Max-Q Workstation Edition"
    assert rows[("RTX PRO 4500", "Marketplace secure node")]["hourly_usd"] == 0.44
    assert rows[("RTX A4000", "Marketplace secure node")]["hourly_usd"] == 0.14
    pcie = rows[("A100 PCIe", "Marketplace secure node")]
    assert pcie["hourly_usd"] == 1.40 and pcie["form_factor"] == "PCIe" and pcie["vram_gb"] == 80
    sxm = rows[("A100 SXM", "Marketplace secure node")]
    assert sxm["form_factor"] == "SXM" and sxm["hourly_usd"] == 1.30
    assert not any(r.get("lium_model") == "A100-PCIE-40GB" for r in doc["records"])
    assert any("QUARANTINED" in x and "A100-PCIE-40GB" in x for x in log)
    for r in doc["records"]:
        assert r["source_url"] == NODES and r["evidence"]["source_url"] == NODES
        assert r["checked_at"] == r["verified_at"] == "2026-12-27T12:48:38+00:00"


def _published_ids():
    ids = {}
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())
    for r in feed["rates"]:
        ids.setdefault(rate_id(r), set()).add((r["advertiser"], r["gpu"], r["tier"], r["vram_gb"], r["gpu_count"]))
    hist = json.loads((ROOT / "api" / "v1" / "gpu-prices" / "history.json").read_text())
    for s in hist["series"]:
        ids.setdefault(s["rate_id"], set()).add((s["vendor"], s["gpu"], s["tier"], s["vram_gb"], s["gpu_count"]))
    return ids


def test_new_rows_have_unique_rate_ids_and_no_collision_with_published_ids():
    doc, _ = build()
    feed = build_rates([], vendor_docs=[doc])
    lium = [r for r in feed["rates"] if r["advertiser"] == "Lium"]
    ids = [rate_id(r) for r in lium]
    assert len(ids) == len(set(ids)), "duplicate rate_id among Lium rows"
    got = {r["gpu"] for r in lium}
    assert {v[0] for v in NEW.values()} <= got
    pub = _published_ids()
    for r in lium:
        owners = pub.get(rate_id(r), set())
        foreign = [o for o in owners if (o[0], o[1]) != ("Lium", r["gpu"]) or o[2] != r["tier"]
                   or o[3] != r["vram_gb"] or o[4] != r["gpu_count"]]
        assert not foreign, (r["gpu"], r["tier"], foreign)
    by = {(r["gpu"], r["tier"], r["gpu_count"]): rate_id(r) for r in lium}
    ws = {v for k, v in by.items() if k[0] == "RTX PRO 6000 Workstation"}
    mq = {v for k, v in by.items() if k[0] == "RTX PRO 6000 Max-Q"}
    sv = {v for k, v in by.items() if k[0] == "RTX PRO 6000 Server"}
    assert ws and mq and not (ws & mq) and not ((ws | mq) & sv)
    pcie = {v for k, v in by.items() if k[0] == "A100 PCIe"}
    sxm = {v for k, v in by.items() if k[0] == "A100 SXM"}
    assert pcie and sxm and not (pcie & sxm)
    # canonical model groups them on the family pages without merging identities
    assert canonical_model("RTX PRO 6000 Workstation") == canonical_model("RTX PRO 6000 Max-Q") == "RTX PRO 6000"
    assert canonical_model("A100 PCIe") == canonical_model("A100 SXM") == "A100"


def test_workstation_and_maxq_list_on_the_rtx_pro_6000_page_family():
    assert SP.family("RTX PRO 6000 Workstation") == "RTX PRO 6000"
    assert SP.family("RTX PRO 6000 Max-Q") == "RTX PRO 6000"
    assert SP.family("RTX PRO 6000 Server") == "RTX PRO 6000 Server"
    assert SP.family("A100 PCIe") == "A100"
    assert SP.family("RTX PRO 4500") == "RTX PRO 4500" and SP.family("RTX A4000") == "RTX A4000"


def test_collector_listing_url_is_filtered_search_with_row_gpu_count():
    doc, _ = build()
    for r in doc["records"]:
        u = urlsplit(r["listing_url"])
        assert (u.scheme, u.netloc, u.path) == ("https", "lium.io", "/")
        assert "browse-pods" not in r["listing_url"] and "/api/" not in r["listing_url"]
        q = parse_qs(u.query)
        assert q["gpu"] == [r["lium_model"]]
        assert q["gpu_count"] == [str(CL.row_gpu_count(r))]
        assert q["price_mode"] == ["gpu"] and q["sort"] == ["price"]
        assert q["utm_source"] == ["lanternworks"] and q["utm_medium"] == ["listing"]
    rows = {(r["gpu"], r["tier"]): r for r in doc["records"]}
    assert rows[("A100 PCIe", "Marketplace spot node (interruptible)")]["listing_url"] == search("A100 80GB PCIe", 2)
    assert rows[("RTX PRO 6000 Max-Q", "Marketplace spot node (interruptible)")]["listing_url"] == \
        search("RTX PRO 6000 Blackwell Max-Q Workstation Edition", 8)
    assert rows[("RTX A4000", "Marketplace secure node")]["listing_url"] == search("RTX A4000", 1)
    # unknown count is omitted, never guessed
    assert "gpu_count" not in parse_qs(urlsplit(CL.search_url("RTX A4000")).query)
    assert CL.row_gpu_count({}) is None


class _Gen:
    @staticmethod
    def esc(x):
        import html
        return html.escape(str(x), quote=True)


def test_page_direct_link_and_api_redeem_url_are_the_search_url():
    doc, _ = build()
    feed = build_rates([], vendor_docs=[doc])
    lium = [r for r in feed["rates"] if r["advertiser"] == "Lium"]
    assert lium
    for r in lium:
        # core/gpu.py publishes listing_url as redeem_url unchanged (no browse-pods restriction)
        assert r["redeem_url"].startswith("https://lium.io/?gpu=") and "browse-pods" not in r["redeem_url"]
        assert r["source_url"] == NODES and r["evidence"]["source_url"] == NODES
        cell = SP.link_cell(_Gen, r)
        assert f'href="{r["redeem_url"].replace("&", "&amp;")}"' in cell
        assert "Direct link" in cell
    # committed (pre-fix) rows: redeem_url is a per-node page or the nodes API -> rewritten to the search URL
    for stale in (NODES, "https://lium.io/browse-pods/dab706dd-0dba-481e-a9f2-9ffda9400e24"):
        row = {"advertiser": "Lium", "gpu": "A100 PCIe", "gpu_count": 1, "redeem_url": stale, "source_url": NODES}
        assert SP.lium_direct_url(row) == search("A100 80GB PCIe", 1)
        row = {"advertiser": "Lium", "gpu": "RTX PRO 6000 Workstation", "gpu_count": 1, "redeem_url": stale}
        assert SP.lium_direct_url(row) == search("RTX PRO 6000 Blackwell Workstation Edition", 1)


def test_egress_storage_and_billing_are_sourced():
    doc, _ = build()
    ex = doc["extras"]
    assert ex["egress"]["status"] == "published" and ex["storage"]["status"] == "published"
    assert ex["egress"]["source_url"] == ex["storage"]["source_url"] == "https://docs.lium.io/pod-users/volumes"
    assert "every read from /mnt and every download is billed per GB at what AWS charges Lium. Writes are free." in ex["egress"]["text"]
    assert "https://docs.lium.io/pod-users/billing" in ex["egress"]["text"]
    assert "$0.00005 per GB-hour (about $0.036 per GB-month)" in ex["storage"]["text"]
    assert "local disk included" in ex["storage"]["text"]
    assert "Not verified" not in json.dumps(ex)
    assert doc["billing_granularity"] == "per-second"
    assert "Pods are billed per second at their hourly price in USD, with no minimum." in ex["interruption"]["text"]
    committed = json.loads((ROOT / "data" / "gpu_pricing" / "lium.json").read_text())
    assert committed["extras"]["egress"]["status"] == committed["extras"]["storage"]["status"] == "published"
    assert committed["billing_granularity"] == "per-second"
    from core.gpu import record_problems
    assert record_problems(doc) == []
