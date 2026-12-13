"""P81 (Brain #1442): node_id, min_rentable_gpu_count, collection_presence on each GPU row; min_bill in MCP."""
import copy
import importlib.util
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

from core import contract, deals, node_identity
from core.deals import price_changes
from core.gpu_changes import build_changes
from core.gpu_history import build_history
from core.node_identity import IDENTITY_KEYS, identity_fields, normalize_node_id

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("collect_lium_p81", ROOT / "scripts" / "collect_lium.py")
CL = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CL)

GEN = "2026-12-04T06:39:47Z"
NOW = datetime(2026, 12, 4, 6, 42, tzinfo=timezone.utc)
FEED = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())
T0 = datetime.fromisoformat(FEED["feed_updated_at"].replace("Z", "+00:00")) + timedelta(hours=1)


def _lium_node(i, price, minr=1, free=4, model="RTX 5090", tier="secure"):
    return {"id": i, "gpu_model": model, "tier": tier, "available_now": True, "available_gpu_count": free,
            "gpu_count": 8, "min_rentable_gpu_count": minr, "price_per_gpu_hour": price,
            "city": "Paris", "country": "France", "gpu_memory_gb": 32,
            "rent_url": f"https://lium.io/browse-pods/{i}", "last_verified_at": "2026-12-04T06:33:31Z"}


def test_identity_fields_never_invent_and_emit_explicit_nulls():
    assert identity_fields({}) == {k: None for k in IDENTITY_KEYS}
    assert identity_fields({"min_gpus": 8, "rent_url": "https://lium.io/browse-pods/abc", "id": "abc"}) == {k: None for k in IDENTITY_KEYS}
    assert identity_fields({"node_id": "  ", "min_rentable_gpu_count": 0, "collection_presence": "maybe"}) == {k: None for k in IDENTITY_KEYS}
    got = identity_fields({"node_id": "n-1", "min_rentable_gpu_count": 2,
                           "min_rentable_read_at": "2026-12-04T06:39:47Z", "collection_presence": "present"})
    assert got == {"node_id": "n-1", "min_rentable_gpu_count": 2,
                   "min_rentable_read_at": "2026-12-04T06:39:47Z", "collection_presence": "present"}
    # timed read is dropped when the minimum itself is missing
    assert identity_fields({"min_rentable_read_at": "2026-12-04T06:39:47Z"})["min_rentable_read_at"] is None


def test_lium_collector_writes_node_id_and_presence_from_the_api_id():
    doc, _ = CL.build({"generated_at": GEN, "nodes": [
        _lium_node("win-cheap", 0.50, 3, 4),
        _lium_node("win-lowmin", 0.58, 1, 2),
    ]}, None, NOW)
    by = {r["tier"]: r for r in doc["records"]}
    best, low = by["Marketplace secure node"], by["Marketplace secure node (lowest minimum bill)"]
    assert best["node_id"] == "win-cheap" and best["collection_presence"] == "present"
    assert low["node_id"] == "win-lowmin" and low["collection_presence"] == "present"
    assert best["min_rentable_gpu_count"] == 3 and low["min_rentable_gpu_count"] == 1


def test_lium_collector_does_not_invent_node_id_from_rent_url():
    n = _lium_node("ignored", 0.40, 1, 2)
    n.pop("id")
    n["rent_url"] = "https://lium.io/browse-pods/from-url-only"
    doc, _ = CL.build({"generated_at": GEN, "nodes": [n]}, None, NOW)
    r = doc["records"][0]
    assert r.get("node_id") is None
    assert r["collection_presence"] == "present"
    assert r["rent_url"] == "https://lium.io/browse-pods/from-url-only"


def test_lium_a9_carried_row_is_absent_and_keeps_its_node_id():
    first, _ = CL.build({"generated_at": GEN, "nodes": [_lium_node("keep-me", 0.40, 1, 2, model="H200")]}, None, NOW)
    later_gen = "2026-12-04T07:39:47Z"
    later_now = datetime(2026, 12, 4, 7, 42, tzinfo=timezone.utc)
    second, log = CL.build({"generated_at": later_gen, "nodes": [_lium_node("other", 0.50, 1, 2, model="RTX 5090")]},
                           first, later_now)
    held = [r for r in second["records"] if r.get("stale")]
    assert held and all(r["collection_presence"] == "absent" for r in held)
    h200 = next(r for r in held if r["gpu"] == "H200")
    assert h200["node_id"] == "keep-me" and h200["hourly_usd"] is None
    assert any("held" in line for line in log)
    live = [r for r in second["records"] if not r.get("stale")]
    assert live and all(r["collection_presence"] == "present" for r in live)


from core.node_identity import COLLECTION_PRESENCE_VALUES as ALLOWED_PRESENCE


def test_serializer_emits_identity_fields_on_every_rate_with_explicit_nulls():
    # load() reads vendor files + published overlay; use the committed feed as the source of truth for coverage
    rates = FEED["rates"]
    assert rates and all(k in r and (r[k] is None or r[k] == r[k]) for r in rates for k in IDENTITY_KEYS)
    lium = [r for r in rates if r["advertiser"] == "Lium"]
    others = [r for r in rates if r["advertiser"] != "Lium"]
    # Contract, not data: Lium rows may carry real identity once lium-collect runs with the P81 collector,
    # or nulls before that (never backfilled from rent_url). Each value is null or valid.
    for r in lium:
        nid, pres, mrc = r["node_id"], r["collection_presence"], r["min_rentable_gpu_count"]
        assert nid is None or (isinstance(nid, str) and nid.strip() == nid and nid != "")
        assert pres is None or pres in ALLOWED_PRESENCE
        assert (isinstance(mrc, int) and not isinstance(mrc, bool) and mrc >= 1) or (mrc is None and pres == "absent")
        assert (mrc is None) == (r["min_rentable_read_at"] is None)
    assert others and all(r["min_rentable_gpu_count"] is None and r["node_id"] is None
                          and r["collection_presence"] is None and r["min_rentable_read_at"] is None for r in others)
    # A non-Lium row with min_gpus > 1 still has null min_rentable (never inferred)
    multi = [r for r in others if (r.get("min_gpus") or 1) > 1]
    assert multi and all(r["min_rentable_gpu_count"] is None for r in multi)


def test_serializer_passes_through_collector_identity_fields():
    rec = {"vendor": "Lium", "gpu": "RTX 5090", "vram_gb": 32, "price_usd": 0.5, "hourly_usd": 0.5,
           "billing_unit": "hourly", "interruptible": False, "tier": "Marketplace secure node",
           "quote": "test quote for identity pass-through " * 2, "source_url": "https://lium.io/api/public/v1/nodes",
           "checked_at": "2026-12-04T06:39:47Z", "verified_at": "2026-12-04T06:39:47Z",
           "min_gpus": 1, "node_id": "abc-1", "min_rentable_gpu_count": 1,
           "min_rentable_read_at": "2026-12-04T06:39:47Z", "collection_presence": "present",
           "evidence": {"source_url": "https://lium.io/api/public/v1/nodes", "quote": "q", "checked_at": "2026-12-04T06:39:47Z"}}
    doc = {"vendor": "Lium", "deal_id": None, "source_url": "https://lium.io/", "checked_at": rec["checked_at"],
           "records": [rec], "billing_granularity": None}
    # Use the existing feed builder pieces: rates_from vendor docs is internal; go through identity_fields + a compare row
    fields = identity_fields(rec)
    assert fields == {"node_id": "abc-1", "min_rentable_gpu_count": 1,
                      "min_rentable_read_at": "2026-12-04T06:39:47Z", "collection_presence": "present"}
    row = {**{"advertiser": "Lium", "gpu": "RTX 5090", "vram_gb": 32, "hourly_equiv_usd": 0.5, "price_usd": 0.5,
              "unit": "hour", "tier": rec["tier"], "billing": "per hour while running", "basis": rec["quote"],
              "source_url": rec["source_url"], "verified_at": rec["verified_at"], "checked_at": rec["checked_at"],
              "min_gpus": 1, "price_status": "listed", "interruptible": False}, **fields}
    out = deals.compare_gpu_prices({"rates": [row], "feed_updated_at": rec["checked_at"]}, "RTX 5090",
                                   now=NOW, on_demand_only=False)
    r = out["results"][0]
    assert r["node_id"] == "abc-1" and r["collection_presence"] == "present"
    assert r["min_rentable_gpu_count"] == 1 and r["min_bill_usd_per_hour"] == 0.5


def _clock(feed=FEED):
    return datetime.fromisoformat(feed["feed_updated_at"].replace("Z", "+00:00")) + timedelta(hours=1)


def _feed_with_fresh_stock(feed, now, gpu="H100", n=3):
    """Contract fixture: the committed feed with a fresh in-stock claim written onto a few `gpu` rows.

    Live availability claims last 15 min to 8 h, so the committed feed has none whenever the last Scout
    import is older than that (every rebuild between imports). This test asserts the shape of what
    find_available_gpus returns, not whether some vendor happens to be in stock right now.
    """
    out = copy.deepcopy(feed)
    stamp = (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    expires = (now + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    done = 0
    for r in out["rates"]:
        if done == n:
            break
        if r.get("gpu", "").startswith(gpu) and isinstance(r.get("hourly_equiv_usd"), (int, float)) and (r.get("min_gpus") or 1) == 1:
            r["availability"] = {"status": "available when checked", "in_stock": True, "checked_at": stamp, "origin": "scout",
                                 "availability_expires_at": expires, "source": "contract-fixture"}
            done += 1
    assert done, "feed has no priced single-GPU rows for the fixture"
    return out


def test_mcp_compare_find_estimate_always_carry_min_bill_and_identity_in_brief_and_full():
    now = _clock()
    feed = _feed_with_fresh_stock(FEED, now)
    cmp = deals.compare_gpu_prices(feed, "H100", limit=10, now=now, on_demand_only=False)
    av = deals.find_available_gpus(feed, "H100", gpus=1, limit=10, on_demand_only=False, now=now)
    from core.cost_per_job import estimate_job_cost
    est = estimate_job_cost(feed, gpu_family="H100", job_hours=8, now=now, allow_interruptible=True)
    for tool, out, key in (("compare_gpu_prices", cmp, "results"),
                           ("find_available_gpus", av, "available"),
                           ("estimate_job_cost", est, "results")):
        rows = out[key]
        assert rows, tool
        for r in rows:
            assert "min_bill_usd_per_hour" in r and "min_bill_basis" in r, (tool, r.get("rate_id"))
            for k in IDENTITY_KEYS:
                assert k in r, (tool, k)
        full = contract.finalize(tool, copy.deepcopy(out), "full")
        brief = contract.finalize(tool, copy.deepcopy(out), "brief")
        brows = brief[key]
        frows = full[key]
        assert brows and frows
        for br, fr in zip(brows, frows):
            assert "min_bill_usd_per_hour" in br and br["min_bill_usd_per_hour"] == fr.get("min_bill_usd_per_hour")
            for k in IDENTITY_KEYS:
                assert k in br and br[k] == fr.get(k), (tool, k)
    # A 1-GPU compare row still has min_bill in brief (the P81 change vs P43's omission)
    ones = [r for r in contract.finalize("compare_gpu_prices", copy.deepcopy(cmp), "brief")["results"]
            if (r.get("min_gpus") or 1) == 1]
    assert ones and all(r["min_bill_usd_per_hour"] == r["hourly_usd"] or r["min_bill_usd_per_hour"] is None for r in ones)


def test_docs_and_schema_name_the_p81_fields():
    doc = (ROOT / "docs/GPU-PRICES-FIELDS.md").read_text()
    for k in IDENTITY_KEYS + ("min_bill_usd_per_hour",):
        assert f"`{k}`" in doc
    props = contract.output_schema("compare_gpu_prices")["properties"]["results"]["items"]["properties"]
    for k in IDENTITY_KEYS:
        assert "null" in props[k]["type"]
    live = contract.output_schema("find_available_gpus")["properties"]["available"]["items"]["properties"]
    est = contract.output_schema("estimate_job_cost")["properties"]["results"]["items"]["properties"]
    for k in IDENTITY_KEYS + ("min_bill_usd_per_hour", "min_bill_basis"):
        assert k in live and k in est


def test_lium_collector_whitespace_only_node_id_is_null():
    n = _lium_node("   ", 0.40, 1, 2)
    n["rent_url"] = "https://lium.io/browse-pods/from-url-only"
    doc, _ = CL.build({"generated_at": GEN, "nodes": [n]}, None, NOW)
    r = doc["records"][0]
    assert r["node_id"] is None
    assert r["collection_presence"] == "present"
    assert r["rent_url"] == "https://lium.io/browse-pods/from-url-only"
    assert normalize_node_id("   ") is None and normalize_node_id("\t") is None
    assert normalize_node_id("") is None and normalize_node_id(None) is None


def test_brief_compare_row_0_with_min_gpus_1_carries_min_bill():
    """Atrium: every promise of min_bill on brief compare must hold for results[0] when min_gpus is 1."""
    now = _clock()
    # Dated relative to the clock, not a literal: the row was "2026-12-04T06:39:47Z", which aged past the 168 h current-price
    # window once the committed feed stamp passed 2026-12-11T06:39:47Z (ranked nothing; compare returned empty results).
    stamp = (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = {"advertiser": "TestCo", "gpu": "H100", "vram_gb": 80, "hourly_equiv_usd": 2.0, "price_usd": 2.0,
           "unit": "hour", "tier": "On-demand", "billing": "per hour while running",
           "basis": "synthetic brief min_bill row " * 2, "source_url": "https://example.test/h100",
           "verified_at": stamp, "checked_at": stamp,
           "min_gpus": 1, "price_status": "listed", "interruptible": False,
           **{k: None for k in IDENTITY_KEYS}}
    out = deals.compare_gpu_prices({"rates": [row], "feed_updated_at": row["checked_at"]}, "H100",
                                   now=now, on_demand_only=False)
    assert out["results"] and (out["results"][0].get("min_gpus") or 1) == 1
    brief = contract.finalize("compare_gpu_prices", out, "brief")
    r0 = brief["results"][0]
    assert (r0.get("min_gpus") or 1) == 1
    assert "min_bill_usd_per_hour" in r0 and r0["min_bill_usd_per_hour"] == 2.0
    assert "excluded_min_gpus" not in brief  # full mode only; brief has the unmet count
    assert "min_gpus_unmet" in brief


def _chg_row(vendor, gpu, tier, vram, n, price, key=None, **kw):
    r = {"vendor": vendor, "gpu": gpu, "tier": tier, "vram_gb": vram, "gpu_count": n, "hourly_usd": price,
         "status": "ranked", "source_url": "https://x.example/p", "verified_at": "2026-11-29T00:00:00Z"}
    r["key"] = key or f"{vendor}|{gpu}|{tier}|{vram}|{n}"
    r.update(kw)
    return r


def test_change_event_same_node_repriced():
    prev = [_chg_row("Lium", "H100", "Marketplace secure node", 80, 1, 2.0, node_id="node-a")]
    cur = [_chg_row("Lium", "H100", "Marketplace secure node", 80, 1, 2.5, node_id="node-a")]
    c = build_changes([{"date": "2026-11-28", "rows": prev}, {"date": "2026-11-29", "rows": cur}])["changes"][0]
    assert c["change"] == "up"
    assert c["old_node_id"] == "node-a" and c["new_node_id"] == "node-a" and c["same_node"] is True
    mcp = price_changes({"date": "2026-11-29", "previous_date": "2026-11-28", "changes": [c]}, None)["changes"][0]
    assert mcp["from_node_id"] == "node-a" and mcp["to_node_id"] == "node-a" and mcp["same_node"] is True
    assert "old_node_id" not in mcp and "new_node_id" not in mcp


def test_change_event_different_node_entering():
    prev = [_chg_row("Lium", "H100", "Marketplace secure node", 80, 1, 2.0, node_id="node-a")]
    cur = [_chg_row("Lium", "H100", "Marketplace secure node", 80, 1, 1.5, node_id="node-b")]
    c = build_changes([{"date": "2026-11-28", "rows": prev}, {"date": "2026-11-29", "rows": cur}])["changes"][0]
    assert c["old_node_id"] == "node-a" and c["new_node_id"] == "node-b" and c["same_node"] is False
    mcp = price_changes({"date": "2026-11-29", "previous_date": "2026-11-28", "changes": [c]}, None)["changes"][0]
    assert mcp["from_node_id"] == "node-a" and mcp["to_node_id"] == "node-b" and mcp["same_node"] is False


def test_change_event_unknown_node_id_is_null_never_inferred():
    # Snapshots without node_id (current published form): both sides null, same_node null — not guessed from the key.
    prev = [_chg_row("Lium", "H100", "Marketplace secure node", 80, 1, 2.0)]
    cur = [_chg_row("Lium", "H100", "Marketplace secure node", 80, 1, 1.5)]
    c = build_changes([{"date": "2026-11-28", "rows": prev}, {"date": "2026-11-29", "rows": cur}])["changes"][0]
    assert c["old_node_id"] is None and c["new_node_id"] is None and c["same_node"] is None
    # One side only: still null, never inferred from the known side
    cur[0]["node_id"] = "node-b"
    c = build_changes([{"date": "2026-11-28", "rows": prev}, {"date": "2026-11-29", "rows": cur}])["changes"][0]
    assert c["old_node_id"] is None and c["new_node_id"] == "node-b" and c["same_node"] is None
    mcp = price_changes({"date": "2026-11-29", "previous_date": "2026-11-28", "changes": [c]}, None)["changes"][0]
    assert mcp["from_node_id"] is None and mcp["to_node_id"] == "node-b" and mcp["same_node"] is None
    # Whitespace-only on a snapshot is treated as unknown
    prev[0]["node_id"] = "   "
    c = build_changes([{"date": "2026-11-28", "rows": prev}, {"date": "2026-11-29", "rows": cur}])["changes"][0]
    assert c["old_node_id"] is None and c["same_node"] is None


def test_history_changes_carry_node_fields():
    def snap(day, price, node=None):
        r = _chg_row("Lium", "H100", "Marketplace secure node", 80, 1, price, node_id=node,
                     price_usd=price, billing_unit="hourly")
        return {"date": day, "rows": [r]}
    h = build_history([snap("2026-11-28", 2.0, "node-a"), snap("2026-11-29", 2.5, "node-a")])
    assert h["changes"] and h["changes"][0]["old_node_id"] == "node-a"
    assert h["changes"][0]["new_node_id"] == "node-a" and h["changes"][0]["same_node"] is True
    mcp = price_changes(None, h, since="2026-11-28")["changes"][0]
    assert mcp["from_node_id"] == "node-a" and mcp["to_node_id"] == "node-a" and mcp["same_node"] is True
    h2 = build_history([snap("2026-11-28", 2.0, "node-a"), snap("2026-11-29", 1.5, "node-b")])
    assert h2["changes"][0]["same_node"] is False


def test_docs_name_change_event_node_fields_and_offer_id_note():
    doc = (ROOT / "docs/GPU-PRICES-FIELDS.md").read_text()
    for k in ("old_node_id", "new_node_id", "from_node_id", "to_node_id", "same_node", "offer_id", "sku_id"):
        assert f"`{k}`" in doc, k
    assert "keeps the last recorded `node_id`" in doc
    props = contract.EXTRA_PROPS["get_price_changes"]["changes"]["items"]["properties"]
    for k in ("from_node_id", "to_node_id", "same_node"):
        assert k in props and k in contract.SPEC["get_price_changes"][4]
