"""optimize_agent_stack: estimate_is_complete is never true when a priced component's chosen price is stale
(> 7 days), expired, or has no parseable verification time; the reason is disclosed in brief and full mode.

Picks, alternatives and totals stay as before: a stale choice is kept and labelled, never silently dropped.
"""
import asyncio
import copy
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core import agent_stack as a
from core import data_age

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DEALS = json.loads((ROOT / "api" / "v1" / "deals.json").read_text())["deals"]
GPU = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())
STACK = json.loads((ROOT / "api" / "v1" / "stack-pricing.json").read_text())
FEED_NOW = datetime.fromisoformat(GPU["feed_updated_at"].replace("Z", "+00:00"))
SESSION_DESC = "self-host an 8B model on a GPU for 30 hours, plus LLM API"
STALE_H = data_age.STALE_HOURS  # 168


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _line(r, comp):
    return next(l for l in r["lines"] if l["component"] == comp)


def _priced(r):
    return [l for l in r["lines"] if l["status"] in ("priced", "entry_price") and isinstance(l["monthly_cost_usd"], (int, float))]


def _choice_bad(o, now):
    age = data_age.age_fields(o, now)
    exp = o.get("expires_at")
    expired = False
    if isinstance(exp, str) and exp:
        try:
            dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
            expired = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)) < now
        except ValueError:
            expired = False
    return age["stale"] or expired


def _feed_row_for(gpu_data, choice):
    """The one feed row the chosen GPU option was priced from (matched by stable rate_id)."""
    from core.ids import rate_id
    rows = [x for x in gpu_data["rates"] if rate_id(x) == choice["rate_id"]]
    assert len(rows) == 1, f"chosen GPU rate_id {choice['rate_id']} matches {len(rows)} feed rows"
    return rows[0]


def _expected_gpu_cost(row, line, gpu_data):
    """core/stack.py _gpu_options cost formula, recomputed from the feed row (never a hardcoded vendor price)."""
    import math
    hours = line["hours_per_gpu"]
    mg = line["choice"]["gpus_billed"]
    if row.get("unit") == "hour":
        return round(row["price_usd"] * hours * mg, 2)
    hpm = gpu_data.get("hours_per_month") or 730
    return round(row["price_usd"] * max(1, math.ceil(hours / hpm)) * mg, 2)


def _assert_gpu_line_is_exactly_its_feed_row(r, gpu_data):
    """The GPU line's monthly_cost_usd is exactly the chosen feed row's own price x hours x billed GPUs, and the
    estimate total is exactly the sum of its priced lines, so the stale free-tier lines add nothing to it."""
    gpu = _line(r, "gpu")
    assert gpu["status"] == "priced" and gpu["choice"] is not None
    row = _feed_row_for(gpu_data, gpu["choice"])
    assert row.get("advertiser") == gpu["choice"]["vendor"]
    price = row["price_usd"]
    assert isinstance(price, (int, float)) and not isinstance(price, bool) and price > 0
    if row.get("unit") == "hour":
        assert isinstance(row.get("hourly_equiv_usd", price), (int, float)) and row.get("hourly_equiv_usd", price) > 0
    expected = _expected_gpu_cost(row, gpu, gpu_data)
    assert gpu["monthly_cost_usd"] == expected
    assert gpu["choice"]["monthly_cost_usd"] == expected
    assert _line(r, "llm_api")["monthly_cost_usd"] == 0.0  # stale Groq free tier contributes $0, never a bogus cost
    assert r["monthly_estimate_usd"] == round(sum(l["monthly_cost_usd"] for l in _priced(r)), 2)
    return expected


# --- real data ---------------------------------------------------------------------------------------------------
def test_real_groq_free_tier_line_is_stale_and_estimate_not_complete():
    groq = next(d for d in DEALS if d["id"] == "deal-groq-free-001")
    assert groq["verified_at"].startswith("2026-10-27") and groq["price_usd"] == 0
    r = a.plan(SESSION_DESC, DEALS, STACK, GPU, now=FEED_NOW)
    llm = _line(r, "llm_api")
    assert llm["choice"]["vendor"] == "Groq" and llm["choice"]["deal_id"] == "deal-groq-free-001"
    assert llm["choice"]["verified_at"] == groq["verified_at"]  # never re-stamped
    assert llm["choice"]["stale"] is True and llm["choice"]["stale_for_estimate"] is True
    assert "2026-10-27" in llm["stale_note"] and "not a confirmed current price" in llm["stale_note"]
    assert "llm_api" in r["stale_components"]
    assert any(x.startswith("llm_api: last verified 2026-10-27") for x in r["incomplete_reasons"])
    assert r["estimate_is_complete"] is False
    assert r["missing_components"] == []  # every component has a figure; incompleteness is about staleness
    gpu = _line(r, "gpu")
    assert gpu["choice"]["vendor"] == "Lium"
    _assert_gpu_line_is_exactly_its_feed_row(r, GPU)
    assert "gpu" not in r["stale_components"] and gpu["choice"]["stale_for_estimate"] is False


def _assert_real_stale_disclosure(r, groq):
    llm = _line(r, "llm_api")
    assert llm["choice"]["vendor"] == "Groq" and llm["choice"]["deal_id"] == "deal-groq-free-001"
    assert llm["choice"]["verified_at"] == groq["verified_at"]  # never re-stamped
    assert llm["choice"]["stale"] is True and llm["choice"]["stale_for_estimate"] is True
    assert "2026-10-27" in llm["stale_note"] and "not a confirmed current price" in llm["stale_note"]
    assert "llm_api" in r["stale_components"]
    assert any(x.startswith("llm_api: last verified 2026-10-27") for x in r["incomplete_reasons"])
    assert r["estimate_is_complete"] is False
    assert r["missing_components"] == []  # every component has a figure; incompleteness is about staleness


def test_real_stale_completeness_holds_after_live_gpu_price_change():
    # Simulates a live vendor price move (the chosen GPU row price + $0.60/hr): the GPU line must follow the
    # feed row's new price exactly, and the stale-completeness disclosure must be unchanged.
    groq = next(d for d in DEALS if d["id"] == "deal-groq-free-001")
    base = a.plan(SESSION_DESC, DEALS, STACK, GPU, now=FEED_NOW)
    base_gpu = _line(base, "gpu")
    g = copy.deepcopy(GPU)
    row = _feed_row_for(g, base_gpu["choice"])
    assert row.get("unit") == "hour"
    old_price = row["price_usd"]
    row["price_usd"] = round(old_price + 0.60, 6)
    for k in ("hourly_equiv_usd", "min_bill_usd_per_hour"):
        if row.get(k) == old_price:
            row[k] = row["price_usd"]
    before = copy.deepcopy(GPU)
    r = a.plan(SESSION_DESC, DEALS, STACK, g, now=FEED_NOW)
    assert GPU == before  # the real feed is never mutated by the copy
    _assert_real_stale_disclosure(r, groq)
    expected = _assert_gpu_line_is_exactly_its_feed_row(r, g)
    gpu = _line(r, "gpu")
    assert "gpu" not in r["stale_components"] and gpu["choice"]["stale_for_estimate"] is False
    if gpu["choice"]["rate_id"] == base_gpu["choice"]["rate_id"]:
        bumped = round(row["price_usd"] * gpu["hours_per_gpu"] * gpu["choice"]["gpus_billed"], 2)
        assert expected == bumped
        assert gpu["monthly_cost_usd"] > base_gpu["monthly_cost_usd"]
    else:
        # The bumped row lost the lead: it is never shown at its old price, and the new lead is no dearer than it.
        bumped = round(row["price_usd"] * base_gpu["hours_per_gpu"] * base_gpu["choice"]["gpus_billed"], 2)
        assert gpu["monthly_cost_usd"] <= bumped


def test_real_data_complete_iff_every_priced_choice_is_fresh_and_unexpired():
    descs = [SESSION_DESC, "chatbot llm api", "database and monitoring", "vps hosting", "scrapes 10k pages",
             "200 GPU hours on an H100", "crawl 1.5m urls with headless chrome via proxies, 40 GB",
             "Finds leads with 5,000 search queries, scrapes 10k pages and sends 10,000 emails a month."]
    for d in descs:
        r = a.plan(d, DEALS, STACK, GPU, now=FEED_NOW)
        bad = [l["component"] for l in _priced(r) if _choice_bad(l["choice"], FEED_NOW)]
        all_priced = len(_priced(r)) == len(r["lines"])
        assert r["stale_components"] == bad, d
        assert r["estimate_is_complete"] is (all_priced and not bad), d
        assert len(r["incomplete_reasons"]) == len(bad), d


def test_picks_and_totals_unchanged_only_flags_added():
    # The stale Groq/Render rows are still the cheapest cited options and still counted in the total.
    r = a.plan(SESSION_DESC, DEALS, STACK, GPU, now=FEED_NOW)
    priced = _priced(r)
    assert r["monthly_estimate_usd"] == round(sum(l["monthly_cost_usd"] for l in priced), 2)
    assert r["estimate_math"].endswith(f"= ${r['monthly_estimate_usd']:,.2f}/mo")
    assert _line(r, "llm_api")["monthly_cost_usd"] == 0.0


# --- synthetic, clock pinned --------------------------------------------------------------------------------------
NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)


def _deal(did, vendor, price, hours_old, tags, expires_at=None, verified=True):
    ts = _iso(NOW - timedelta(hours=hours_old)) if isinstance(hours_old, (int, float)) else hours_old
    return {"id": did, "title": f"{vendor} plan", "advertiser": vendor, "tags": tags, "price_usd": price,
            "unit": "plan", "billing_period": "month" if price else None, "source_url": f"https://example.test/{did}",
            "verified_at": ts if verified else None, "expires_at": expires_at, "affiliate": False, "example": False}


def _plan(deals, desc="chatbot llm api", **kw):
    return a.plan(desc, deals, {"offers": []}, None, now=NOW, **kw)


def test_synthetic_fresh_free_tier_is_complete():
    r = _plan([_deal("d-fresh", "FreshLLM", 0, 5, ["llm"])])
    l = _line(r, "llm_api")
    assert l["choice"]["vendor"] == "FreshLLM" and l["choice"]["stale_for_estimate"] is False
    assert "stale_note" not in l
    assert r["estimate_is_complete"] is True and r["stale_components"] == [] and r["incomplete_reasons"] == []


def test_synthetic_stale_only_free_tier_kept_flagged_incomplete():
    r = _plan([_deal("d-old", "OldLLM", 0, 58 * 24, ["llm"])])
    l = _line(r, "llm_api")
    assert l["choice"]["vendor"] == "OldLLM" and l["status"] == "entry_price"  # kept, not silently dropped
    assert l["choice"]["stale_for_estimate"] is True and "58 days ago" in l["stale_note"]
    assert r["stale_components"] == ["llm_api"] and r["estimate_is_complete"] is False
    assert r["monthly_estimate_usd"] == 0.0


@pytest.mark.parametrize("hours,stale", [(STALE_H - 1, False), (STALE_H, False), (STALE_H + 1 / 60, True), (STALE_H + 24, True)])
def test_synthetic_stale_boundary_uses_168h(hours, stale):
    r = _plan([_deal("d-b", "BLLM", 0, hours, ["llm"])])
    assert (r["stale_components"] == ["llm_api"]) is stale
    assert r["estimate_is_complete"] is (not stale)
    assert _line(r, "llm_api")["choice"]["stale_for_estimate"] is stale


def test_synthetic_degraded_but_not_stale_choice_stays_complete():
    # 48 h < age <= 168 h is degraded, not stale: the completeness rule is the 7-day stale rule.
    r = _plan([_deal("d-deg", "DegLLM", 0, 100, ["llm"])])
    assert _line(r, "llm_api")["choice"]["degraded"] is True
    assert r["estimate_is_complete"] is True and r["stale_components"] == []


@pytest.mark.parametrize("bad_ts", ["soon", "2026-13-45", "   ", 12345])
def test_synthetic_unparseable_verification_time_is_incomplete(bad_ts):
    d = _deal("d-bad", "BadLLM", 0, 1, ["llm"])
    d["verified_at"] = bad_ts
    r = _plan([d])
    l = _line(r, "llm_api")
    if l.get("choice") is None:
        pytest.skip("row not citable without a verified_at string")
    assert l["choice"]["stale_for_estimate"] is True
    assert "verification time missing or unparseable" in l["stale_note"]
    assert r["estimate_is_complete"] is False and r["stale_components"] == ["llm_api"]


def test_synthetic_missing_verification_time_on_stack_offer_is_incomplete():
    offer = {"vendor": "ScrapeCo", "deal_id": "d-scr", "need": "scrape_pages", "plan": "plan", "monthly_usd": 5,
             "included": 100000, "overage_usd": None, "overage_per": None, "units_per_item": 1, "quote": "plan",
             "assumptions": [], "source_url": "https://example.test/s", "checked_at": None, "affiliate": False}
    r = a.plan("scrapes 1000 pages", [{"id": "d-scr", "advertiser": "ScrapeCo"}], {"offers": [offer]}, None,
               scrape_pages=1000, now=NOW)
    l = _line(r, "scraping")
    assert l["status"] == "priced"
    assert l["choice"]["stale_for_estimate"] is True and r["estimate_is_complete"] is False
    assert r["incomplete_reasons"] == ["scraping: verification time missing or unparseable"]


def test_synthetic_expired_offer_is_incomplete_even_if_recently_verified():
    r = _plan([_deal("d-exp", "ExpLLM", 0, 2, ["llm"], expires_at=_iso(NOW - timedelta(days=1)))])
    l = _line(r, "llm_api")
    assert l["choice"]["expires_at"] == _iso(NOW - timedelta(days=1))
    assert "offer expired at" in l["stale_note"] and l["choice"]["stale_for_estimate"] is True
    assert r["estimate_is_complete"] is False and r["stale_components"] == ["llm_api"]


def test_synthetic_future_expiry_is_not_expired():
    r = _plan([_deal("d-fut", "FutLLM", 0, 2, ["llm"], expires_at=_iso(NOW + timedelta(days=10)))])
    assert r["estimate_is_complete"] is True and r["stale_components"] == []
    assert '"_expires_at"' not in json.dumps(r)


def test_synthetic_stale_choice_with_fresh_alternative_is_still_disclosed():
    # Cheaper stale free tier still leads (ranking unchanged), but the estimate is not called complete.
    r = _plan([_deal("d-old", "OldLLM", 0, 58 * 24, ["llm"]), _deal("d-fresh", "FreshLLM", 9, 3, ["llm"])])
    l = _line(r, "llm_api")
    assert l["choice"]["vendor"] == "OldLLM"
    assert [x["vendor"] for x in l["alternatives"]] == ["FreshLLM"]
    assert r["estimate_is_complete"] is False and r["stale_components"] == ["llm_api"]


def test_synthetic_stale_alternative_does_not_break_completeness():
    r = _plan([_deal("d-fresh", "FreshLLM", 0, 3, ["llm"]), _deal("d-old", "OldLLM", 9, 58 * 24, ["llm"])])
    l = _line(r, "llm_api")
    assert l["choice"]["vendor"] == "FreshLLM" and l["alternatives"][0]["stale"] is True
    assert '"_expires_at"' not in json.dumps(r)
    assert r["estimate_is_complete"] is True and r["stale_components"] == []


def test_synthetic_multiple_components_lists_each_stale_one():
    deals = [_deal("d-old", "OldLLM", 0, 58 * 24, ["llm"]), _deal("d-db", "FreshDB", 0, 4, ["database"]),
             _deal("d-mon", "OldMon", 0, 30 * 24, ["monitoring"])]
    r = _plan(deals, "chatbot llm api with database and monitoring")
    assert r["stale_components"] == ["llm_api", "monitoring"]
    assert [x.split(":")[0] for x in r["incomplete_reasons"]] == ["llm_api", "monitoring"]
    assert r["estimate_is_complete"] is False


def test_synthetic_missing_component_keeps_existing_incomplete_semantics():
    r = _plan([], "chatbot llm api", monthly_budget_usd=50)
    assert r["estimate_is_complete"] is False and r["missing_components"] == ["llm_api"]
    assert r["stale_components"] == [] and r["incomplete_reasons"] == []
    assert r["budget"]["note"] == "estimate is incomplete (see missing_components); can't judge the budget"


def test_synthetic_budget_not_judged_on_stale_estimate():
    r = _plan([_deal("d-old", "OldLLM", 0, 58 * 24, ["llm"])], monthly_budget_usd=50)
    assert r["budget"]["within_budget"] is None and "stale_components" in r["budget"]["note"]
    ok = _plan([_deal("d-fresh", "FreshLLM", 0, 3, ["llm"])], monthly_budget_usd=50)
    assert ok["budget"]["within_budget"] is True and ok["budget"]["note"] is None


def test_synthetic_inputs_not_mutated():
    deals = [_deal("d-old", "OldLLM", 0, 58 * 24, ["llm"], expires_at=_iso(NOW + timedelta(days=3)))]
    before = copy.deepcopy(deals)
    _plan(deals)
    assert deals == before


# --- MCP brief / full ---------------------------------------------------------------------------------------------
def _call(args):
    from mcp_server import server as s
    res = asyncio.run(s.mcp.call_tool("optimize_agent_stack", args))
    out = res[1] if isinstance(res, tuple) else res
    if isinstance(out, list):
        out = json.loads(out[0].text)
    return out


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_mcp_real_data_both_modes_disclose_stale_components(mode, monkeypatch):
    monkeypatch.setenv("LW_AVAIL_NOW", GPU["feed_updated_at"])
    out = _call({"description": SESSION_DESC, "mode": mode})
    assert out["ok"] is True and out["mode"] == mode
    assert out["estimate_is_complete"] is False
    assert "llm_api" in out["stale_components"] and out["incomplete_reasons"]
    llm = _line(out, "llm_api")
    assert llm["choice"]["vendor"] == "Groq" and "2026-10-27" in llm["stale_note"]
    assert "stale_note" not in _line(out, "gpu")
    assert '"_expires_at"' not in json.dumps(out)


def test_mcp_brief_fresh_estimate_has_empty_stale_lists(monkeypatch):
    monkeypatch.setenv("LW_AVAIL_NOW", GPU["feed_updated_at"])
    out = _call({"description": "scrapes 10k pages", "mode": "brief"})
    assert out["estimate_is_complete"] is True
    assert out["stale_components"] == [] and out["incomplete_reasons"] == []


# --- /stack/ page wording -----------------------------------------------------------------------------------------
def test_stack_page_incomplete_note_names_stale_not_missing():
    sys.path.insert(0, str(ROOT / "scripts"))
    import importlib
    sp = importlib.import_module("stack_page")
    esc = lambda x: str(x)
    r = _plan([_deal("d-old", "OldLLM", 0, 58 * 24, ["llm"])])
    note = sp.incomplete_note(esc, r)
    assert note.startswith(" Incomplete: stale, expired or unverified price for llm_api (last verified")
    assert "no monthly figure" not in note
    fresh = _plan([_deal("d-f", "FLLM", 0, 2, ["llm"])])
    assert sp.incomplete_note(esc, fresh) == ""
    missing = _plan([], "chatbot llm api")
    assert sp.incomplete_note(esc, missing) == " Incomplete: no monthly figure for llm_api."


def test_unpriced_needs_quantity_line_is_not_a_stale_component():
    # A needs_quantity line has no monthly figure, so it is already missing from the estimate; only priced
    # component lines are judged for staleness.
    g = copy.deepcopy(GPU)
    old = _iso(FEED_NOW - timedelta(days=30))
    base = next(r for r in GPU["rates"] if "H100" in (r.get("gpu") or ""))
    row = {**copy.deepcopy(base), "verified_at": old, "checked_at": old}
    g["rates"] = [row]
    r = a.plan("fine-tune on H100", DEALS, STACK, g, now=FEED_NOW, max_data_age_hours=100000)
    l = _line(r, "gpu")
    assert l["status"] == "needs_quantity" and l["choice"]["stale"] is True
    assert "stale_for_estimate" not in l["choice"] and "stale_note" not in l
    assert r["stale_components"] == [] and r["incomplete_reasons"] == []
    assert r["estimate_is_complete"] is False and r["missing_components"] == ["gpu"]
