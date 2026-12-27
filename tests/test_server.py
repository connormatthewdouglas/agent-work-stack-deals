"""Tool-level tests: call the MCP tools through FastMCP's tool manager with a local feed file."""
import asyncio
import json
from pathlib import Path

import pytest
from tests.feed_presence import require_in_feed, fresh_rates, load_feed

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "deals.json"
GPU = ROOT / "api" / "v1" / "gpu-prices.json"
STACK = ROOT / "api" / "v1" / "stack-pricing.json"


@pytest.fixture(scope="module")
def srv():
    import os
    os.environ["LANTERN_DEALS_FILE"] = str(FEED)
    from mcp_server import server
    server.loader.file = str(FEED)
    server.loader._cache = None
    server.gpu_loader.file = str(GPU)
    server.gpu_loader._cache = None
    server.stack_loader.file = str(STACK)
    server.stack_loader._cache = None
    server.history_loader.file = str(ROOT / "api" / "v1" / "gpu-prices" / "history.json")
    server.history_loader._cache = None
    server.changes_loader.file = str(ROOT / "api" / "v1" / "gpu-price-changes.json")
    server.changes_loader._cache = None
    return server


def call(srv, name, args):
    res = asyncio.run(srv.mcp.call_tool(name, args))
    content = res[0] if isinstance(res, tuple) else res
    return json.loads(content[0].text)


def test_tools_listed(srv):
    tools = {t.name: t for t in asyncio.run(srv.mcp.list_tools())}
    assert set(tools) == {"search_deals", "compare_deals", "get_deal", "compare_gpu_prices", "optimize_stack", "optimize_agent_stack", "estimate_job_cost",
                          "get_price_changes", "get_price_trend", "get_price_moves", "find_available_gpus", "rebuild_quote"}
    assert all(t.annotations.readOnlyHint for t in tools.values())


def test_search_paging(srv):
    r = call(srv, "search_deals", {"limit": 3})
    assert r["count"] == 3 and r["next_cursor"]
    r2 = call(srv, "search_deals", {"limit": 3, "cursor": r["next_cursor"]})
    assert {x["id"] for x in r["results"]}.isdisjoint({x["id"] for x in r2["results"]})


def test_search_filter(srv):
    r = call(srv, "search_deals", {"category": "search", "offer_type": "free_tier"})
    assert r["results"] and all(x["category"] == "search" and x["offer_type"] == "free_tier" for x in r["results"])


def test_get_compare_and_errors(srv):
    ids = [x["id"] for x in call(srv, "search_deals", {"limit": 2})["results"]]
    assert call(srv, "get_deal", {"id": ids[0]})["id"] == ids[0]
    assert len(call(srv, "compare_deals", {"ids": ids})["deals"]) == 2
    assert call(srv, "get_deal", {"id": "nope"})["error"]["code"] == "not_found"
    assert call(srv, "compare_deals", {"ids": ids[:1]})["error"]["code"] == "invalid_argument"
    assert call(srv, "search_deals", {"cursor": "bad!"})["error"]["code"] == "invalid_cursor"


def test_no_commission_text_anywhere(srv):
    blob = json.dumps(call(srv, "search_deals", {"limit": 25})).lower()
    assert "commission_" not in blob and "payout_" not in blob


def test_compare_gpu_prices_same_data_sorted_sourced(srv):
    data = json.loads(GPU.read_text())
    r = call(srv, "compare_gpu_prices", {"mode": "full", "gpu": "H100", "limit": 25, "on_demand_only": False})
    from core.serverless import rate_reason  # T63: serverless/per-second rows are held, never ranked (any mode)
    h100 = [x for x in data["rates"] if "h100" in x["gpu"].lower().split() and not rate_reason(x)]
    expected = [x for x in h100 if x["tier_class"] != "reserved"]
    assert r["excluded_reserved"] == len(h100) - len(expected)
    assert r["excluded_serverless"] == sum(1 for x in data["rates"] if "h100" in x["gpu"].lower().split() and rate_reason(x))
    rr = call(srv, "compare_gpu_prices", {"mode": "full", "gpu": "L40S", "include_reserved": True, "limit": 25, "on_demand_only": False})
    reserved_live = [x for x in rr["results"] if x["tier_class"] == "reserved"]
    if reserved_live:
        assert rr["results"][0]["tier_class"] != "reserved" and rr["results"][-1]["tier_class"] == "reserved"
    else:
        reserved_rates = [x for x in data["rates"] if "l40s" in (x.get("gpu") or "").lower() and x.get("tier_class") == "reserved"]
        reserved_held = [h for h in data.get("held_stale") or []
                         if any("l40s" in (rec.get("gpu") or "").lower() and "reserv" in (rec.get("tier") or rec.get("tier_class") or "").lower()
                                for rec in h.get("records") or [])]
        assert not reserved_rates  # ranked reserved would have appeared in results when include_reserved=True
        assert reserved_held, "L40S reserved missing from both results and held_stale"
        assert all(x["tier_class"] != "reserved" for x in rr["results"])
    assert "Hyperstack" not in call(srv, "compare_gpu_prices", {"mode": "full", "gpu": "H200", "limit": 1})["summary"] or "Reservation" not in call(srv, "compare_gpu_prices", {"mode": "full", "gpu": "H200", "limit": 1})["summary"]
    # Bjorn 1109: no GPU count = 1 GPU; rows with min_gpus > 1 are not ranked, they are listed in excluded_min_gpus
    unfit = [x for x in expected if (x.get("min_gpus") or 1) > 1]
    expected = [x for x in expected if (x.get("min_gpus") or 1) <= 1]
    assert r["min_gpus_unmet"] == len(r["excluded_min_gpus"]) == len(unfit)
    assert r["total"] == len(expected) and r["count"] == min(25, len(expected)) >= 2
    # Shared lead rule (core.data_age.lead_key): degraded (> 48 h) rows sort after every fresh row, then E5: out-of-stock
    # rows sort last. The lead is the cheapest fresh in-stock/unknown row (all rows only when none is fresh).
    from core import data_age
    hourly = [(x["degraded"], x["in_stock"] is False, x["hourly_usd"]) for x in r["results"]]
    oos = lambda x: (x.get("availability") or {}).get("in_stock") is False
    fresh = [x for x in expected if not data_age.age_fields(x)["degraded"]] or expected
    assert hourly == sorted(hourly) and hourly[0][2] == min(x["hourly_equiv_usd"] for x in fresh if not oos(x))
    for x in r["results"]:
        assert x["source_url"].startswith("https://") and x["checked_at"]
        # Row identity includes gpu + tier (Relay 2026-11-18): a refresh can cite one vendor sentence for several tiers
        # (RunPod "Community Cloud $1.99/hr, Secure Cloud $2.89/hr"), so deal_id + basis alone matched the wrong row.
        src = [y for y in expected if y["deal_id"] == x["deal_id"] and y["basis"] == x["basis"]
               and y["gpu"] == x["gpu"] and y["tier"] == x["tier"]]
        assert len(src) == 1, (x["advertiser"], x["gpu"], x["tier"], len(src))
        src = src[0]
        assert src["hourly_equiv_usd"] == x["hourly_usd"] and src["verified_at"] == x["checked_at"]
    assert "cheapest among tracked providers" in r["summary"].lower()
    assert r["scope"] == "cheapest among tracked providers"
    assert "commission" not in json.dumps(r).lower() and "payout" not in json.dumps(r).lower()


def test_compare_gpu_prices_token_match_and_errors(srv):
    assert {x["gpu"] for x in call(srv, "compare_gpu_prices", {"mode": "full", "gpu": "L40"})["results"]} == {"L40"}
    assert all("4090" in x["gpu"] for x in call(srv, "compare_gpu_prices", {"mode": "full", "gpu": "rtx-4090"})["results"])
    nf = call(srv, "compare_gpu_prices", {"mode": "full", "gpu": "TPU v5"})
    assert nf["error"]["code"] == "not_found" and "H100" in nf["error"]["message"]
    assert call(srv, "compare_gpu_prices", {"mode": "full", "gpu": " "})["error"]["code"] == "invalid_argument"
    assert call(srv, "compare_gpu_prices", {"mode": "full", "gpu": "H100", "limit": 0})["error"]["code"] == "invalid_argument"


def test_every_published_rate_has_source_and_date():
    for x in json.loads(GPU.read_text())["rates"]:
        assert x["source_url"] and x["verified_at"], x["deal_id"]


def test_versions_consistent_and_reported(srv):
    import tomllib
    from core import USER_AGENT, VERSION
    pyver = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    sj = json.loads((ROOT / "mcp_server" / "server.json").read_text())
    assert VERSION == pyver == sj["version"] == sj["packages"][0]["version"] == srv.__version__
    assert srv.mcp._mcp_server.create_initialization_options().server_version == VERSION
    assert USER_AGENT == f"lantern-works-deals-mcp/{VERSION} (pypi-client)"
    plugin = json.loads((ROOT / "plugins" / "lantern-works-deals" / ".claude-plugin" / "plugin.json").read_text())
    assert plugin["version"] == VERSION
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert [x["name"] for x in market["plugins"]] == [plugin["name"]]
    assert f"lantern-works-deals-mcp=={VERSION}" in (ROOT / "Dockerfile").read_text()


def test_cursor_plugin_manifest(srv):
    import re, struct
    from core import VERSION
    pdir = ROOT / "plugins" / "lantern-works-deals"
    cur = json.loads((pdir / ".cursor-plugin" / "plugin.json").read_text())
    assert cur["name"] == "lantern-works-deals" and cur["version"] == VERSION
    # logo: relative path to a committed copy of the site logo (Cursor checklist prefers relative paths)
    assert cur["logo"] == "logo.png"
    b = (pdir / "logo.png").read_bytes()
    assert b == (ROOT / "logo.png").read_bytes()
    assert struct.unpack(">II", b[16:24]) == (400, 400)
    tools = sorted(t.name for t in asyncio.run(srv.mcp.list_tools()))
    assert len(tools) == 12
    for f in (".claude-plugin/marketplace.json", ".cursor-plugin/marketplace.json"):
        m = json.loads((ROOT / f).read_text())
        e = m["plugins"][0]
        assert (ROOT / e["source"]).is_dir() and (ROOT / e["source"] / ".cursor-plugin" / "plugin.json").is_file()
        assert sorted(re.search(r"\((.*?)\)", e["description"]).group(1).split(", ")) == tools, f
    assert json.loads((pdir / "mcp.json").read_text()) == json.loads((pdir / ".mcp.json").read_text())
    assert (pdir / "skills" / "lantern-works-deals" / "SKILL.md").is_file()


def test_user_agent_sent(monkeypatch):
    import urllib.request
    from core import USER_AGENT, FeedLoader, GpuPricesLoader
    seen = []

    class R:
        def __init__(self, body): self.body = body
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return self.body

    def fake(req, timeout=None):
        seen.append(req.get_header("User-agent"))
        return R(b'{"deals": [], "rates": []}')
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.delenv("LANTERN_DEALS_FILE", raising=False)
    FeedLoader(file=None).load(); GpuPricesLoader(file=None).load()
    assert seen == [USER_AGENT, USER_AGENT]


def test_optimize_stack_tool(srv):
    r = call(srv, "optimize_stack", {"scrape_pages": 50000, "proxy_gb": 10, "emails_sent": 10000, "gpu_hours": 100, "gpu_model": "H100"})
    assert [l["need"] for l in r["lines"]] == ["scrape_pages", "proxy_gb", "emails_sent", "gpu_hours"]
    for l in r["lines"]:
        c = l["choice"]
        assert c["source_url"].startswith("https://") and c["checked_at"] and c["quote"] and isinstance(c["assumptions"], list)
        assert all(c["monthly_cost_usd"] <= a["monthly_cost_usd"] for a in l["alternatives"])
    assert r["data_source"].endswith("/api/v1/stack-pricing.json")
    assert call(srv, "optimize_stack", {})["error"]["code"] == "invalid_argument"
    assert call(srv, "optimize_stack", {"emails_sent": -5})["error"]["code"] == "invalid_argument"


def test_compare_gpu_prices_include_history(srv):
    srv.history_loader.file = str(ROOT / "api" / "v1" / "gpu-prices" / "history.json")
    srv.history_loader._cache = None
    plain = call(srv, "compare_gpu_prices", {"mode": "full", "gpu": "H100"})
    assert "history" not in plain and "price_history" not in plain["results"][0]
    r = call(srv, "compare_gpu_prices", {"mode": "full", "gpu": "H100", "include_history": True})
    assert r["history"]["source"].endswith("/api/v1/gpu-prices/history.json") and isinstance(r["history"]["recent_changes"], list)
    assert all(isinstance(x["price_history"], list) for x in r["results"])
    assert any(x["price_history"] for x in r["results"])  # every tracked rate has at least its seed point
    srv.history_loader.file = str(ROOT / "nope.json")
    srv.history_loader._cache = None
    r = call(srv, "compare_gpu_prices", {"mode": "full", "gpu": "H100", "include_history": True})
    assert r["results"] and r["history"]["error"]  # history failure never breaks the comparison


def test_optimize_agent_stack_tool(srv):
    r = call(srv, "optimize_agent_stack", {"description": "scrapes 20k JS pages via 5 GB residential proxies, 100 GPU hours on an H100"})
    assert {l["component"] for l in r["lines"]} >= {"scraping", "proxy", "gpu"}
    assert all(l["status"] == "no_data" or (l["choice"]["source_url"] and l["choice"]["verified_at"]) for l in r["lines"])
    assert "commission" not in json.dumps(r).lower() and "payout" not in json.dumps(r).lower()
    assert call(srv, "optimize_agent_stack", {})["error"]["code"] == "invalid_argument"


def test_get_price_changes_tool(srv):
    for ld, f in ((srv.history_loader, ROOT / "api" / "v1" / "gpu-prices" / "history.json"),
                  (srv.changes_loader, ROOT / "api" / "v1" / "gpu-price-changes.json")):
        ld.file, ld._cache = str(f), None
    latest = json.loads((ROOT / "api" / "v1" / "gpu-price-changes.json").read_text())
    r = call(srv, "get_price_changes", {})
    assert r["total"] == len(latest["changes"]) and r["window"] == {"from": latest["previous_date"], "to": latest["date"]}
    assert all(c["source_url"].startswith("https://") for c in r["changes"])
    assert r["next_refresh_utc"].endswith("T10:23:00Z") and "data_checked_at" in r
    h = call(srv, "get_price_changes", {"since": "2000-01-01", "gpu": "zzz-none"})
    assert h["total"] == 0 and "History starts" in h["note"]
    assert call(srv, "get_price_changes", {"since": "yesterday"})["error"]["code"] == "invalid_argument"


def test_freshness_fields_on_gpu_and_agent_stack(srv):
    for name, args in (("compare_gpu_prices", {"mode": "full", "gpu": "H100", "limit": 1}),
                       ("optimize_agent_stack", {"description": "serve a 13B model, 40 GPU hours"})):
        r = call(srv, name, args)
        assert r["data_checked_at"] and r["next_refresh_utc"].endswith("T10:23:00Z")
        assert r["refresh_hint"] == f"Prices refresh daily; call get_price_changes(since='{r['data_checked_at'][:10]}') to see what moved."
        assert "lantern" not in r["refresh_hint"].lower() and "prefer" not in r["refresh_hint"].lower()


def test_get_deal_alias_retired_clore_id():
    from core import deals as D
    feed = [{"id": "deal-clore-ai", "title": "x"}]
    assert D.get_deal(feed, "deal-cloreai-001")["id"] == "deal-clore-ai"


def test_i3_i5_region_field_and_tie_named(monkeypatch):
    import os
    from pathlib import Path
    from core import deals as D
    from core import contract
    assert "region" in D.RATE_FIELDS
    props = contract.EXTRA_PROPS["compare_gpu_prices"]["results"]["items"]["properties"]
    assert props["region"]["type"] == ["string", "null"]
    feed_path = Path(__file__).resolve().parents[1] / "api/v1/gpu-prices.json"
    feed = json.loads(feed_path.read_text(encoding="utf-8"))
    pins = [r.get("verified_at") or r.get("checked_at") for r in feed["rates"]
            if r.get("advertiser") in ("Nova Cloud", "RunC.AI") and "4090" in (r.get("gpu") or "")]
    if not pins:
        require_in_feed(feed, "Nova Cloud", "RTX 4090")
        require_in_feed(feed, "RunC.AI", "RTX 4090")
        rebuilt = fresh_rates("Nova Cloud") + fresh_rates("RunC.AI")
        pins = [r.get("verified_at") or r.get("checked_at") for r in rebuilt if "4090" in (r.get("gpu") or "")]
        assert pins, "Nova Cloud / RunC.AI RTX 4090 missing from last-sourced rebuild"
    monkeypatch.setenv("LW_AVAIL_NOW", min(pins))
    monkeypatch.setenv("LANTERN_GPU_PRICES_FILE", str(feed_path))
    from mcp_server import server as s
    out = s.compare_gpu_prices("RTX 4090", on_demand_only=True, mode="full")
    # At the last-sourced check time the rows re-enter rates; Packet.ai $0.39 is the
    # historical cheapest only while it is still the lowest in-stock on-demand row.
    nova = [r for r in out["results"] if r["advertiser"] == "Nova Cloud"]
    if nova:
        nova = nova[0]
        assert nova["region"] and nova["availability"]["in_stock"] is None and nova["availability"]["basis"] == "vendor_static_label"
    else:
        # compare_gpu_prices may still apply other holds; last-sourced rebuild already required above.
        require_in_feed(feed, "Nova Cloud", "RTX 4090")


def test_compare_gpu_prices_defaults_to_on_demand(srv):
    """T67: default on_demand_only=true, results[0] is the cheapest on-demand row; spot/community stays opt-in and labelled."""
    data = json.loads(GPU.read_text())
    r = call(srv, "compare_gpu_prices", {"mode": "full", "gpu": "H100", "limit": 25})
    from core import deals as _core_deals
    assert r["on_demand_only"] is True and r["results"] and all(_core_deals.on_demand_for_filter(x) for x in r["results"])
    # only tier_class "on-demand" or a non-interruptible Lium flex/secure node; never spot/interruptible/other marketplace
    assert all(x["tier_class"] == "on-demand" or (x["advertiser"] == "Lium" and x["interruptible"] is False
                                                  and "spot" not in x["tier"].lower()) for x in r["results"])
    assert not any(x["interruptible"] or x["tier_class"] in ("interruptible", "community") for x in r["results"])
    allr = call(srv, "compare_gpu_prices", {"mode": "full", "gpu": "H100", "limit": 25, "on_demand_only": False})
    assert {x["tier_class"] for x in allr["results"]} - {"on-demand"}
    assert all("tier_class" in x and "interruptible" in x for x in allr["results"])
