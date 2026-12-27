"""SDPE-83: Lium flex tier (on-demand, with the same-model move caveat) and human rent links (listing_url)."""
import copy
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("collect_lium_sdpe83", ROOT / "scripts" / "collect_lium.py")
CL = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CL)

GEN = "2026-12-26T22:17:51.457095Z"
NOW = datetime(2026, 12, 26, 22, 20, tzinfo=timezone.utc)
GEN_ISO = "2026-12-26T22:17:51+00:00"
B300_FLEX = "https://lium.io/browse-pods/11955807-c4ec-47ba-a73d-218409ff5b76"
B300_SECURE = "https://lium.io/browse-pods/cdc928b0-67ea-43b7-8516-2f9f96ef551e"


def node(i, model, price, tier, free=8, mn=8, mem=288, **kw):
    return {"id": i, "gpu_model": model, "tier": tier, "available_now": True, "available_gpu_count": free,
            "gpu_count": 8, "min_rentable_gpu_count": mn, "price_per_gpu_hour": price, "gpu_memory_gb": mem,
            "city": "Hyderabad", "country": "India", "rent_url": f"https://lium.io/browse-pods/{i}",
            "last_verified_at": "2026-12-26T22:16:14Z", **kw}


def build(nodes, old=None):
    return CL.build({"generated_at": GEN, "nodes": nodes}, old, NOW)


def by_tier(doc, gpu=None):
    return {r["tier"]: r for r in doc["records"] if gpu is None or r["gpu"] == gpu}


def live_like():
    return [
        node("cdc928b0-67ea-43b7-8516-2f9f96ef551e", "B300 SXM6 AC", 11.5, "secure"),
        node("dc054a8a-8c7a-44f2-ab2d-6a60e4138d62", "B300 SXM6 AC", 7.2, "flex"),
        node("11955807-c4ec-47ba-a73d-218409ff5b76", "B300 SXM6 AC", 7.0, "flex"),
        node("833feb5b-bd26-4ec8-92fb-6b031b5414c5", "B300 SXM6 AC", 4.76, "spot"),
        node("540e4f1c-420b-42fc-b298-710966ab3ca8", "RTX 5090", 0.6, "flex", free=1, mn=1, mem=32),
        node("660610a5-69f2-4401-9239-83eba5ee79b6", "RTX 5090", 0.49, "secure", mem=32),
        node("0d9844d7-b2be-49e3-9f87-afbd51908f7e", "RTX 5090", 0.38, "spot", mem=32),
    ]


def test_b300_flex_is_its_own_non_interruptible_row_with_honest_caveat():
    doc, log = build(live_like())
    t = by_tier(doc, "B300")
    flex = t[CL.TIERS["flex"]]
    assert flex["hourly_usd"] == 7.0 and flex["interruptible"] is False
    assert flex["min_gpus"] == 8 and flex["server_hourly_usd"] == 56.0
    assert "flex" in flex["tier"] and CL.FLEX_CAVEAT in flex["tier"]
    assert "secure" not in flex["tier"].lower() and "spot" not in flex["tier"].lower()
    assert "2 available B300 SXM6 AC flex nodes" in flex["quote"] and "$7" in flex["quote"]
    assert len(flex["quote"]) <= 200
    assert flex["rent_url"] == B300_FLEX and flex["node_id"] == "11955807-c4ec-47ba-a73d-218409ff5b76"
    assert flex["checked_at"] == flex["verified_at"] == GEN_ISO  # capture time, never restamped
    assert flex["check_request_id"].startswith("lium-collect-20261226T221751Z-")
    assert any("B300 [flex]: $7" in x for x in log)


def test_secure_and_spot_rows_unchanged_beside_flex():
    doc, _ = build(live_like())
    t = by_tier(doc, "B300")
    sec, spot = t["Marketplace secure node"], t["Marketplace spot node (interruptible)"]
    assert sec["hourly_usd"] == 11.5 and sec["interruptible"] is False and sec["rent_url"] == B300_SECURE
    assert spot["hourly_usd"] == 4.76 and spot["interruptible"] is True
    t5 = by_tier(doc, "RTX 5090")
    assert t5["Marketplace secure node"]["hourly_usd"] == 0.49
    assert t5["Marketplace spot node (interruptible)"]["hourly_usd"] == 0.38
    f5 = t5[CL.TIERS["flex"]]
    assert f5["hourly_usd"] == 0.6 and f5["interruptible"] is False and "min_gpus" not in f5
    # SDPE-84: Direct link is the live filtered search URL, not the per-node browse-pods page.
    assert f5["listing_url"] == search("RTX 5090", 1)


def test_flex_rows_sort_before_secure_so_interruptible_keyed_consumers_keep_secure():
    doc, _ = build(live_like())
    last = {}
    for r in doc["records"]:
        last[(r["gpu"], r["interruptible"])] = r
    assert last[("B300", False)]["tier"] == "Marketplace secure node"
    assert last[("RTX 5090", False)]["tier"] == "Marketplace secure node"
    order = [r["tier"] for r in doc["records"] if r["gpu"] == "B300"]
    assert order.index(CL.TIERS["flex"]) < order.index("Marketplace secure node")


def test_flex_lowest_minimum_bill_row_is_separate_and_non_interruptible():
    nodes = [node("f1", "RTX 5090", 0.50, "flex", free=4, mn=3, mem=32),
             node("f2", "RTX 5090", 0.58, "flex", free=2, mn=1, mem=32),
             node("s1", "RTX 5090", 0.70, "secure", free=1, mn=1, mem=32)]
    doc, _ = build(nodes)
    t = by_tier(doc, "RTX 5090")
    low = t[CL.LOWMIN_TIERS["flex"]]
    assert low["interruptible"] is False and low["hourly_usd"] == 0.58
    assert low["listing_url"] == search("RTX 5090", 1)
    assert t[CL.TIERS["flex"]]["hourly_usd"] == 0.50
    rows = [r for r in doc["records"] if r["gpu"] == "RTX 5090"]
    assert [r["tier"] for r in rows][-1] == "Marketplace secure node"


def test_unknown_tier_is_still_dropped_not_treated_as_secure_or_flex():
    doc, _ = build([node("u1", "H200", 3.0, "premium", mem=141), node("h1", "H200", 3.5, "secure", mem=141)])
    tiers = {r["tier"] for r in doc["records"]}
    assert tiers == {"Marketplace secure node"}


def test_flex_row_held_not_republished_when_flex_nodes_vanish_without_restamp():
    doc, _ = build(live_like())
    later = [n for n in live_like() if n["tier"] != "flex"]
    doc2, _ = CL.build({"generated_at": "2026-12-26T23:17:51Z", "nodes": later}, copy.deepcopy(doc),
                       datetime(2026, 12, 26, 23, 20, tzinfo=timezone.utc))
    held = by_tier(doc2, "B300")[CL.TIERS["flex"]]
    assert held["price_usd"] is None and held["hourly_usd"] is None and held["stale"]["auto"] is True
    assert held["verified_at"] == GEN_ISO  # last real verification kept
    assert held["collection_presence"] == "absent"
    assert held["listing_url"] == search("B300 SXM6 AC", 8)  # SDPE-84 search URL; held price still withdrawn


def search(model, count):
    gc = f"&gpu_count={count}" if count is not None else ""
    return (f"https://lium.io/?gpu={model.replace(' ', '%20')}{gc}&price_mode=gpu&sort=price"
            "&utm_source=lanternworks&utm_medium=listing")


def test_listing_url_is_live_filtered_search_url_not_per_node_page():
    """SDPE-84 (Lium Support 2026-12-27): per-node browse-pods pages go stale once rented; use the search URL."""
    doc, _ = build(live_like())
    for r in doc["records"]:
        assert r["listing_url"].startswith("https://lium.io/?gpu=")
        assert "browse-pods" not in r["listing_url"]
        q = parse_qs(urlsplit(r["listing_url"]).query)
        assert q["gpu"] == [r["lium_model"]]
        assert q["gpu_count"] == [str(CL.row_gpu_count(r))]
        assert q["price_mode"] == ["gpu"] and q["sort"] == ["price"]
        assert q["utm_source"] == ["lanternworks"] and q["utm_medium"] == ["listing"]
        # the captured per-node rent_url stays on the row as evidence; provenance stays the API feed
        assert r["rent_url"].startswith("https://lium.io/browse-pods/")
        assert r["source_url"] == CL.NODES_URL and r["evidence"]["source_url"] == CL.NODES_URL


def test_listing_url_falls_back_to_gpu_rent_page_never_json_feed():
    bad = [None, "", "   ", "https://lium.io/api/public/v1/nodes", "http://lium.io/browse-pods/abc",
           "https://evil.example/browse-pods/abc", "https://lium.io.evil.example/browse-pods/abc",
           "https://lium.io/browse-pods/abc?x=1", "javascript:alert(1)", 42,
           "https://lium.io/browse-pods/../../api"]
    for b in bad:
        n = node("x1", "B300 SXM6 AC", 7.0, "flex", rent_url=b)
        doc, _ = build([n])
        r = doc["records"][0]
        u = urlsplit(r["listing_url"])
        assert (u.scheme, u.netloc, u.path) == ("https", "lium.io", "/"), b
        q = parse_qs(u.query)
        assert q["gpu"] == ["B300 SXM6 AC"] and q["gpu_count"] == ["8"], b  # SDPE-84: row count included when known
        assert q["utm_source"] == ["lanternworks"] and q["utm_medium"] == ["listing"]
        assert "api/public" not in r["listing_url"] and not r["listing_url"].endswith(".json")
        assert r["source_url"] == CL.NODES_URL
        assert r["rent_url"] == b  # captured value preserved as evidence, not rewritten


def test_fallback_rent_page_uses_lium_gpu_names_and_omits_unknown_gpu_count():
    for gpu, want in (("H100 SXM", "H100 80GB HBM3"), ("RTX 4090", "RTX 4090"), ("RTX 5090", "RTX 5090"),
                      ("B200", "B200"), ("H200", "H200")):
        q = parse_qs(urlsplit(CL.fallback_rent_page(gpu)).query)
        assert q["gpu"] == [want] and "gpu_count" not in q  # count genuinely unknown here
        assert parse_qs(urlsplit(CL.fallback_rent_page(gpu, None, 2)).query)["gpu_count"] == ["2"]
    assert CL.valid_rent_url(" https://lium.io/browse-pods/abc-123 ") == "https://lium.io/browse-pods/abc-123"


def test_lium_flex_is_not_serverless_after_core_exemption():
    """Post-Core (#438): a Lium flex row that names Lium is NOT a serverless signal, keeps interruptible=False
    and its honest same-model move / short-break caveat, and compare_gpu_prices does not hold it."""
    from core.serverless import rate_reason, row_reason
    doc, _ = build(live_like())
    flex = by_tier(doc, "B300")[CL.TIERS["flex"]]
    assert flex["interruptible"] is False and CL.FLEX_CAVEAT in flex["tier"]
    for vendor_key in ("advertiser", "provider", "vendor"):
        row = dict(flex, **{vendor_key: "Lium"})
        assert rate_reason(row) is None, vendor_key
        assert row_reason(row) is None, vendor_key
    # The exemption is Lium-only: the same label with no vendor keeps the old word rule.
    bare = {k: v for k, v in flex.items() if k not in ("advertiser", "provider", "vendor")}
    assert rate_reason(bare) is not None


def test_lium_flex_not_in_held_serverless_of_compare_gpu_prices():
    from core import deals
    from core.gpu import build_rates
    doc, _ = build(live_like())
    rates = build_rates([], vendor_docs=[doc])
    lium_flex = [r for r in rates["rates"] + list(rates.get("held_stale") or [])
                 if r.get("advertiser") == "Lium" and "flex" in (r.get("tier") or "")]
    assert lium_flex, "built feed has no Lium flex rows"
    for model in sorted({r["gpu"] for r in lium_flex}):
        out = deals.compare_gpu_prices(rates, model, limit=25, gpus=8)
        held = [(h.get("vendor"), h.get("tier")) for h in out.get("held_serverless", [])]
        assert not any(v == "Lium" and "flex" in (t or "") for v, t in held), (model, held)


def test_page_direct_link_uses_core_redeem_url_when_it_is_already_the_rent_page():
    """Post-Core (#438): redeem_url is the collector's listing_url. SDPE-84: that is the search URL, used as-is."""
    sp = _spec_pages()
    rent = search("B300 SXM6 AC", 8)
    r = _lium_rate(redeem_url=rent, gpu_count=8)
    assert sp.lium_direct_url(r) is None
    cell = sp.link_cell(_Gen, r)
    assert f'href="{rent.replace("&", "&amp;")}"' in cell and "api/public" not in cell
    # Older rows whose redeem_url is still the nodes API or a per-node browse-pods page get the search URL.
    for stale in ("https://lium.io/api/public/v1/nodes", "https://lium.io/browse-pods/11955807-c4ec-47ba-a73d-218409ff5b76"):
        old = sp.link_cell(_Gen, _lium_rate(redeem_url=stale))
        assert f'href="{search("B300", None).replace("&", "&amp;")}"' in old and "browse-pods" not in old and "api/public" not in old


def test_record_problems_accept_flex_rows():
    from core import gpu
    doc, _ = build(live_like())
    probs = gpu.record_problems(doc) if hasattr(gpu, "record_problems") else []
    assert not [p for p in probs if "flex" in str(p).lower()], probs


# ---- page "Direct link" (scripts/spec_pages.py) ----
_sp_spec = importlib.util.spec_from_file_location("spec_pages_sdpe83", ROOT / "scripts" / "spec_pages.py")


def _spec_pages():
    sys.path.insert(0, str(ROOT / "scripts"))
    import spec_pages
    return spec_pages


class _Gen:
    @staticmethod
    def esc(x):
        import html
        return html.escape(str(x), quote=True)


def _lium_rate(**kw):
    r = {"advertiser": "Lium", "gpu": "B300", "redeem_url": "https://lium.io/api/public/v1/nodes",
         "source_url": "https://lium.io/api/public/v1/nodes", "node_id": "11955807-c4ec-47ba-a73d-218409ff5b76",
         "affiliate": False}
    r.update(kw)
    return r


def test_page_direct_link_for_lium_uses_per_machine_rent_page():
    sp = _spec_pages()
    cell = sp.link_cell(_Gen, _lium_rate())
    assert f'href="{search("B300", None).replace("&", "&amp;")}"' in cell and "browse-pods" not in cell
    assert "Direct link" in cell and "api/public" not in cell


def test_page_direct_link_for_lium_uses_search_url_with_row_gpu_count():
    sp = _spec_pages()
    for nid in (None, "", "  ", "bad/id", "../x"):
        url = sp.lium_direct_url(_lium_rate(node_id=nid))
        q = parse_qs(urlsplit(url).query)
        assert url.startswith("https://lium.io/?") and q["gpu"] == ["B300"] and "gpu_count" not in q  # count unknown
        assert q["utm_source"] == ["lanternworks"] and q["utm_medium"] == ["listing"]
    assert sp.lium_direct_url(_lium_rate(gpu_count=8)) == search("B300", 8)
    q = parse_qs(urlsplit(sp.lium_direct_url(_lium_rate(node_id=None, gpu="H100 SXM", gpu_count=1))).query)
    assert q["gpu"] == ["H100 80GB HBM3"] and q["gpu_count"] == ["1"]


def test_page_direct_link_unchanged_for_other_vendors_and_non_feed_links():
    sp = _spec_pages()
    lam = {"advertiser": "Lambda", "gpu": "B300", "redeem_url": "https://lambda.com/pricing", "node_id": "abc"}
    assert sp.lium_direct_url(lam) is None
    assert 'href="https://lambda.com/pricing"' in sp.link_cell(_Gen, lam)
    already = _lium_rate(redeem_url="https://lium.io/pricing")
    assert sp.lium_direct_url(already) is None
    assert 'href="https://lium.io/pricing"' in sp.link_cell(_Gen, already)
    assert sp.link_cell(_Gen, {"advertiser": "X"}) == "Direct link"


# ---- table placement (scripts/spec_pages.py bucket) ----
FLEX_LABEL = "Marketplace flex node (on-demand; provider cannot reclaim it; may move to other GPUs of the same model and count, with a short break)"


def test_bucket_lium_secure_is_on_demand():
    sp = _spec_pages()
    for tier in ("Marketplace secure node", "Marketplace secure node (lowest minimum bill)"):
        assert sp.bucket({"advertiser": "Lium", "tier": tier, "interruptible": False,
                          "price_status": "listed", "tier_class": "marketplace"}) == "On-demand"


def test_bucket_lium_flex_is_on_demand_and_keeps_migration_caveat():
    sp = _spec_pages()
    row = {"advertiser": "Lium", "tier": FLEX_LABEL, "interruptible": False,
           "price_status": "listed", "tier_class": "marketplace"}
    assert sp.bucket(row) == "On-demand"
    assert "may move to other GPUs of the same model" in row["tier"] and "short break" in row["tier"]
    assert CL.TIERS["flex"] == FLEX_LABEL
    low = dict(row, tier=CL.LOWMIN_TIERS["flex"])
    assert sp.bucket(low) == "On-demand" and "short break" in low["tier"]


def test_bucket_lium_spot_stays_spot_and_community():
    sp = _spec_pages()
    for tier in ("Marketplace spot node (interruptible)", "Marketplace spot node (interruptible; lowest minimum bill)"):
        assert sp.bucket({"advertiser": "Lium", "tier": tier, "interruptible": True,
                          "price_status": "listed", "tier_class": "interruptible"}) == "Spot & community"


def test_bucket_other_marketplaces_unchanged():
    sp = _spec_pages()
    others = [
        {"advertiser": "Vast.ai", "tier": "Marketplace on-demand (verified)", "interruptible": False,
         "price_status": "marketplace", "tier_class": "marketplace"},
        {"advertiser": "Clore.ai", "tier": "Marketplace on-demand (host USD listings; median per GPU)",
         "interruptible": False, "price_status": "marketplace", "tier_class": "marketplace"},
        {"advertiser": "RunPod", "tier": "On-demand (Community Cloud)", "interruptible": False,
         "price_status": "listed", "tier_class": "community"},
        {"advertiser": "EverXCloud", "tier": "On-demand (Marketplace)", "interruptible": False,
         "price_status": "listed", "tier_class": "marketplace"},
        {"advertiser": "Spheron", "tier": "Marketplace/aggregator listing (on-demand)", "interruptible": False,
         "price_status": "listed", "tier_class": "marketplace"},
    ]
    for r in others:
        assert sp.bucket(r) == "Spot & community", r
    assert sp.bucket({"advertiser": "Lambda", "tier": "On-demand", "interruptible": False}) == "On-demand"


def test_bucket_live_feed_only_lium_non_interruptible_rows_move():
    sp = _spec_pages()
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    moved = [r for r in feed["rates"] if r.get("advertiser") == "Lium" and r.get("interruptible") is False
             and r.get("tier_class") != "reserved" and r.get("billing_unit") != "monthly"
             and "Serverless" not in (r.get("tier") or "")]
    assert moved, "feed has no Lium non-interruptible rows"
    for r in moved:
        assert sp.bucket(r) == "On-demand", r["tier"]
    for r in feed["rates"]:
        if r.get("advertiser") == "Lium" and r.get("interruptible"):
            assert sp.bucket(r) == "Spot & community", r["tier"]
