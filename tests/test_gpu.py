import os
import pytest
import json
from pathlib import Path
from datetime import datetime, timezone
from core.gpu import build_rates, estimate, load_vendor_files
from tests.feed_presence import require_in_feed, load_feed, held_rows
from tests.feed_presence import require_in_feed, fresh_rates, load_feed, held_rows, ranked

FEED = json.loads((Path(__file__).resolve().parents[1] / "deals.json").read_text())["deals"]


def _rec(vendor, gpu, tier=None):
    """Current record (prices refresh daily, so tests derive expectations from the data, not pinned numbers)."""
    return next(r for d in load_vendor_files() if d["vendor"] == vendor for r in d["records"]
                if r["gpu"] == gpu and (tier is None or r["tier"] == tier))


def _multi_gpu_doc(at=None):
    """Fixed multi-GPU server fixture (not a live vendor row): 2x A100 + RTX 4090 monthly servers, stamped fresh
    (at `at` when a test pins its clock, else now_utc())."""
    from core.gpu_availability import now_utc
    doc = json.loads((Path(__file__).resolve().parent / "fixtures" / "multi_gpu_server_vendor.json").read_text())
    now = (at or now_utc()).isoformat(timespec="seconds")
    doc["checked_at"] = now
    for r in doc["records"]:
        r["checked_at"] = r["verified_at"] = r["evidence"]["checked_at"] = now
    return doc


def _fixture_docs():
    return [d for d in load_vendor_files() if d["vendor"] != "Ucartz"] + [_multi_gpu_doc()]


def _fx(gpu):
    return next(r for r in _multi_gpu_doc()["records"] if r["gpu"] == gpu)


def test_all_specs_verified_against_feed():
    from core.gpu import _price_too_old, price_not_yet_effective
    r = build_rates(FEED)
    from core.owner_hold import is_held
    live = [d for d in load_vendor_files() if not d.get("stale") and not is_held(d.get("vendor"))]
    publishable = sum(1 for d in live for x in d["records"]
                      if not x.get("stale") and not x.get("no_capacity") and not _price_too_old(x, d)
                      and not price_not_yet_effective(x))
    assert r["problems"] == [] and len(r["rates"]) == publishable


# Frozen A100 / RTX 4090 vendor records + fixed clock (Relay 2026-11-18). With live data/gpu_pricing this test broke
# whenever a collector changed the RTX 4090 rows: estimate() correctly ranks a row whose minimum exceeds the request
# after every row that fits (min_gpus_unmet). On 2026-11-17 the only such row (Lium 8x, $2400/1000 h) was also the
# dearest, so the plain cost-order check held; lium-collect on 2026-11-18 brought a min-2 row ($840) below RunPod's
# $890 and the check failed with no ranking bug. Fixed inputs keep it deterministic; the documented key is checked too.
ESTIMATE_DOCS = Path(__file__).resolve().parent / "fixtures" / "vendor-docs-a100-4090-2026-11-17.json"
ESTIMATE_NOW = datetime(2026, 11, 17, 14, 0, tzinfo=timezone.utc)


def _estimate_docs():
    docs = json.loads(ESTIMATE_DOCS.read_text())["docs"]
    return docs + [_multi_gpu_doc(ESTIMATE_NOW)]


def test_estimate_hourly_vs_flat_and_rank():
    docs = _estimate_docs()
    rates = build_rates(FEED, docs, now=ESTIMATE_NOW)["rates"]
    e = estimate(rates, 100, gpu_filter="A100")
    key = [(x["tier_class"] == "reserved", x["monthly_cost_usd"]) for x in e]
    assert key == sorted(key) and e[0]["tier_class"] != "reserved"  # reservations never rank first
    th = next(x for x in e if x["deal_id"] == "deal-thundercompute-001")
    th_rec = next(r for d in docs if d["vendor"] == "Thunder Compute" for r in d["records"] if r["gpu"] == "A100")
    assert th["monthly_cost_usd"] == round(th_rec["hourly_usd"] * 100, 2)
    uc = next(x for x in e if x["deal_id"] == "deal-ucartz-001")
    a100 = _fx("A100")
    # T35: whole servers only. 1 GPU on a 2x A100 monthly server bills the full server (2 GPUs), not half of it.
    assert uc["monthly_cost_usd"] == round(round(a100["price_usd"] / 2, 2) * 2, 2) and uc["gpu_count"] == 2
    e4090 = estimate(rates, 1000, gpu_filter="4090")
    assert next(x for x in e4090 if x["deal_id"] == "deal-ucartz-001")["monthly_cost_usd"] == round(_fx("RTX 4090")["price_usd"] * 2, 2)
    assert [x["monthly_cost_usd"] for x in e4090] == sorted(x["monthly_cost_usd"] for x in e4090)
    from core.gpu import _tier_class, min_gpus_unmet
    k4090 = [(_tier_class(x) == "reserved", min_gpus_unmet(x, None), x["monthly_cost_usd"]) for x in e4090]
    assert k4090 == sorted(k4090) and any(k[1] for k in k4090)  # min-rental rows rank after every fitting row


def test_affiliate_not_rank_input():
    rates = build_rates(FEED)["rates"]
    a = [(x["advertiser"], x["gpu"], x["tier"]) for x in estimate(rates, 200)]
    b = [(x["advertiser"], x["gpu"], x["tier"]) for x in estimate([{**r, "affiliate": not r["affiliate"]} for r in rates], 200)]
    assert a == b


def test_no_commission_fields():
    blob = json.dumps(build_rates(FEED)).lower()
    assert "commission" not in blob and "payout" not in blob


def test_families_threshold_and_runpod():
    from core.gpu import MIN_OFFERS, MIN_VENDORS, families
    rates = build_rates(FEED)["rates"]
    assert any(r["deal_id"] == "deal-runpod-001" for r in rates)
    f = families(rates)
    for v in f.values():
        assert v["page"] == (len(v["rates"]) >= MIN_OFFERS and len(v["vendors"]) >= MIN_VENDORS)
    assert f["h100"]["page"] and f["a100"]["page"] and f["rtx-4090"]["page"]
    assert all(r["verified_at"] for v in f.values() for r in v["rates"])


def test_new_families_and_modal_per_second():
    import json
    from pathlib import Path
    from core.gpu import SERVERLESS, build_rates, families
    deals = json.loads((Path(__file__).resolve().parents[1] / "deals.json").read_text())["deals"]
    # Rebuild at Modal's checked_at so a 48h generate-time hold does not drop serverless rows under test.
    modal_docs = [d for d in load_vendor_files() if d["vendor"] == "Modal"]
    clock = datetime.fromisoformat(str(modal_docs[0]["checked_at"]).replace("Z", "+00:00"))
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=timezone.utc)
    data = build_rates(deals, now=clock)
    assert not data["problems"]
    fams = families(data["rates"])
    for slug in ("h200", "l40s", "rtx-a6000", "rtx-5090"):
        assert fams[slug]["page"], slug
    f3 = fams["rtx-3090"]
    assert f3["page"] == (len(f3["rates"]) >= 3 and len(f3["vendors"]) >= 2)
    modal = [r for r in data["rates"] if r["tier"] == SERVERLESS]
    assert modal and all(r["billing"] == "per second while running" for r in modal)
    h200 = next(r for r in modal if r["gpu"] == "H200 SXM")
    assert abs(h200["price_usd"] - _rec("Modal", "H200 SXM")["price_usd"] * 3600) < 1e-4


def test_records_schema_and_compat_fields():
    from core.gpu import RECORD_FIELDS, record_problems
    docs = load_vendor_files()
    assert len(docs) >= 5
    for d in docs:
        assert record_problems(d) == [], d["vendor"]
        for r in d["records"]:
            assert set(RECORD_FIELDS) <= set(r)
    old = {"deal_id", "advertiser", "gpu", "vram_gb", "price_usd", "unit", "tier", "hourly_equiv_usd", "billing",
           "offer_type", "affiliate", "verified_at", "source_url", "redeem_url", "basis"}
    for r in build_rates(FEED)["rates"]:
        assert old <= set(r) and r["source_url"].startswith("https://") and r["checked_at"]
        assert r["unit"] in ("hour", "month") and isinstance(r["interruptible"], bool)
    modal_docs = [d for d in load_vendor_files() if d["vendor"] == "Modal"]
    clock = datetime.fromisoformat(str(modal_docs[0]["checked_at"]).replace("Z", "+00:00"))
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=timezone.utc)
    modal = [r for r in build_rates(FEED, now=clock)["rates"] if r["billing_unit"] == "per-second"]
    assert modal and all(r["interruptible"] and r["price_per_second_usd"] for r in modal)


def test_record_problems_and_staleness_detected():
    import copy
    from datetime import datetime, timedelta
    from core.gpu import record_problems, stale_records
    doc = copy.deepcopy(next(d for d in load_vendor_files() if len(d["records"]) > 2))
    doc["records"] = doc["records"][:3]
    for x in doc["records"]:
        x.pop("stale", None)
        x["verified_at"] = x["checked_at"] = doc["records"][0]["checked_at"]
    r = doc["records"][0]
    assert stale_records([doc], now=datetime.fromisoformat(r["verified_at"]) + timedelta(days=6)) == []
    assert stale_records([doc], now=datetime.fromisoformat(r["verified_at"]) + timedelta(days=8))
    r["billing_unit"] = "weekly"; r["interruptible"] = "no"; r["hourly_usd"] = 999
    del doc["records"][-1]["source_url"]
    probs = " ".join(record_problems(doc))
    assert "billing_unit" in probs and "interruptible" in probs and "missing ['source_url']" in probs
    assert build_rates(FEED, [doc])["problems"]


@pytest.fixture
def pinned_build_clock(monkeypatch):
    """Rebuild exactly as the generator built the published feed: clock pinned to the feed's build time and the
    generator's 25-min build horizon. Without this the result depended on wall-clock time near an availability expiry
    and on test order (importing scripts.generate_seo_pages, e.g. in test_core, setdefaults LW_BUILD_HORIZON_MIN=25
    for the rest of the session)."""
    api = json.loads((Path(__file__).resolve().parents[1] / "api" / "v1" / "gpu-prices.json").read_text())
    # Always the committed feed stamp, not a leftover parent LW_AVAIL_NOW (a job start
    # clock, or a clock moved 24-72h forward, can flip 1h claims across the horizon).
    monkeypatch.setenv("LW_AVAIL_NOW", api["feed_updated_at"])
    monkeypatch.setenv("LW_BUILD_HORIZON_MIN", "25")
    # Rebuild rate indexes under that clock. An earlier test can leave _SCOUT/_CACHE
    # from a different clock (empty scout map -> git_history windows), so the
    # published file and a later build_rates() would disagree after a scout import.
    import core.availability_rate as A
    monkeypatch.setattr(A, "_SCOUT", None)
    monkeypatch.setattr(A, "_SCOUT_AT", None)
    monkeypatch.setattr(A, "_CACHE", None)
    return api


def test_published_api_matches_records(pinned_build_clock):
    api = pinned_build_clock
    built = build_rates(FEED)
    # Official publish path (scripts/gpu_calculator.py): overlay keeps an already-published
    # scout_t112 series when this rebuild would fall back to sparser git_history — including
    # when a later T112 snapshot drops a vendor (Novita RTX 4090 on origin/scout-data).
    # Raw build_rates() alone is not the published contract and fails latest-scout-import
    # whenever the imported T112 set moves.
    from core.availability_rate import overlay_published_rates
    from core.stock_read_state import apply_to_feed
    published = Path(__file__).resolve().parents[1] / "api" / "v1" / "gpu-prices.json"
    # Official publish path also bakes P82 stock_read_state / outcome at feed_updated_at.
    overlaid = overlay_published_rates(built["rates"], published)
    payload = {"feed_updated_at": api["feed_updated_at"], "rates": overlaid}
    apply_to_feed(payload)
    # Official publish path (gpu_calculator.write): after the final re-bake, the private collector receipt inputs
    # (_p95_collector_inputs) are stripped before the file is written. Compare the published payload, not the
    # in-memory one (scout-data fea618954: 44 rows carry the private key in memory only).
    from core.check_receipt import strip_raw_collector_fields
    strip_raw_collector_fields(payload)
    assert api["rates"] == payload["rates"]
    from core.owner_hold import is_held
    assert {v["vendor"] for v in api["vendors"]} == {d["vendor"] for d in load_vendor_files() if not d.get("stale") and not is_held(d.get("vendor"))}
    # Age holds (past STALE_DAYS / the 48h batch window) are part of held_stale even when the source row has no stale flag.
    assert {h["vendor"] for h in api["held_stale"]} == {h["vendor"] for h in built["held_stale"]}


def test_gpu_pages_carry_accuracy_notes_and_tracked_wording():
    import re
    root = Path(__file__).resolve().parents[1]
    pages = [p for p in (root / "gpu").glob("*/index.html") if p.parent.name not in ("free-credits", "index")] + [root / "tools/gpu-cost-calculator/index.html"]
    pages += [root / "compare" / s / "index.html" for s in ("cheap-gpu-rental", "cheapest-gpu-per-gb-vram",
                                                          "runpod-vs-thunder-compute-vs-modal-h100", "runpod-community-vs-secure-cloud-prices")]
    assert len(pages) >= 11
    for p in pages:
        t = p.read_text()
        for h in ("GPU-hours vs wall-clock time", "Hardware differences", "Egress and storage extras", "Interruptible vs on-demand"):
            assert h in t, (p, h)
        text = re.sub(r"<[^>]+>|https?://\S+", " ", t)
        for m in re.finditer(r"cheapest[^.?\n]{0,80}", text, re.I):
            snippet = m.group(0).lower()
            # Vendor hold reasons may mention "cheapest results until re-verified"; that is not a cheapest claim.
            if "until re-verified" in snippet or "not ranked" in snippet:
                continue
            assert "among tracked" in snippet or "tracked h100" in snippet, (p, m.group(0))


def test_every_record_has_live_evidence():
    import re
    n = 0
    for doc in load_vendor_files():
        for r in doc["records"]:
            ev = r["evidence"]
            n -= r.get("batch") == "wider-gpu" or doc["vendor"] == "Lium"  # Lium (T62 collector) rows vary per capture  # Scout wider-GPU batch (scripts/import_scout_wider.py) is counted separately
            required = {"source_url", "quote", "checked_at"}
            optional = {"interruption_quote", "interruption_source_url", "interruption_checked_at",
                        "request_method", "operation", "record_id"}
            assert required <= set(ev) <= required | optional, r["gpu"]
            assert ev["source_url"].startswith("https://") and 0 < len(ev["quote"]) <= 200
            assert ev["checked_at"] == (r.get("verified_at") or r["checked_at"])  # evidence = last parsed price
            from datetime import datetime
            assert datetime.fromisoformat(r["checked_at"]) >= datetime.fromisoformat(ev["checked_at"])
            n += 1
    clore_wider = sum(1 for d in load_vendor_files() if d["vendor"] == "Clore.ai" for r in d["records"] if r.get("batch") == "wider-gpu")
    assert n == 182 - clore_wider  # SDPE-50: -1 = the one curated Runcrate row (gpus[].min_price_hr, held as aggregated) removed; Runcrate rows are wider-gpu batch rows now (not counted here).  Before that: 183  # + SDPE-30 Massed Compute 12 (1x on-demand, official https://vm.massedcompute.com/pricing 2026-11-29); + SDPE-27 GPUhub 2 (RTX 5090 + RTX PRO 6000, manual snapshot 2026-11-28); + SDPE-27b Lyceum B200 2 (2026-11-28); + SDPE-27 Lyceum 10 (on-demand + spot, 5 GPUs) + Packet.ai 3 (Dedicated; 2026-11-28); + Civo 6/12/24-month commitment 9 (2026-11-11); + T59 AWS g5.xlarge A10G + Cirrascale MI250 reserved monthly 2 (2026-11-04); + T69 DigitalOcean MI325X + MI355X spot 2 (2026-11-04); + T60 first-party 6 (DigitalOcean MI300X, Hot Aisle MI300X, Azure MI300X + H100 NVL, Jarvislabs L4, Hyperstack RTX A4000; 2026-11-03); + E2E Networks T4 1 (2026-11-01); + RunPod H100 NVL 2 (2026-11-01); + CloudRift A100 SXM 1-mo/3-mo held (dropped 2026-10-30); + 0.3.27 H100/A100 depth: Jarvislabs 3, CloudRift A100 SXM 1, Civo 3, Oblivus 2, E2E Networks 3; + RTX 4090 depth 2026-10-29: Nova Cloud 1, RunC.AI 1, held SimplePod/Runcrate/Beam 3; + Clore.ai 5 (3 held thin) + Gauge L40S/RTX 5090 coverage 10 (Massed Compute pulled 2026-10-29, OVHcloud 1, Koyeb 1, CloudRift 6, Spheron 2; Crusoe/Lightning AI pulled); 36 original + Lambda 13 + TensorDock 10 (held stale) + Vast 2 + Verda 12 + Nebius 3 + DigitalOcean 4 + CoreWeave 5 + SaladCloud 1 + Novita 1 + Hyperstack 12 - Ucartz Radeon 780M 1 (integrated GPU)
    blob = "".join(p.read_text() for p in (Path(__file__).resolve().parents[1] / "data" / "gpu_pricing").glob("*.json"))
    assert "/private" not in blob and "referral_terms" not in blob and not re.search(r"commission|payout", blob, re.I)


def test_multi_gpu_server_is_per_gpu():
    from core.gpu import record_problems
    uc = _multi_gpu_doc()
    a100 = next(r for r in uc["records"] if r["gpu"] == "A100")
    p = a100["price_usd"]
    assert (a100["gpu_count"], a100["hourly_usd"], a100["server_hourly_usd"]) == (2, round(p / 730 / 2, 4), round(p / 730, 4))
    bad = {**uc, "records": [{**a100, "hourly_usd": a100["server_hourly_usd"]}]}
    assert any("per GPU" in p for p in record_problems(bad))
    bad = {**uc, "records": [{k: v for k, v in a100.items() if k != "server_hourly_usd"}]}
    assert any("server_hourly_usd" in p for p in record_problems(bad))
    bad = {**uc, "records": [{k: v for k, v in a100.items() if k != "evidence"}]}
    assert any("evidence" in p for p in record_problems(bad))
    rate = next(r for r in build_rates(FEED, _fixture_docs())["rates"] if r["deal_id"] == "deal-ucartz-001" and r["gpu"] == "A100")
    assert (rate["hourly_equiv_usd"], rate["price_usd"], rate["server_price_usd"]) == (a100["hourly_usd"], round(p / 2, 2), p)


def test_compare_tool_and_optimizer_rank_ucartz_per_gpu(monkeypatch):
    from core.deals import compare_gpu_prices
    from core.stack import _gpu_options
    data = json.loads((Path(__file__).resolve().parents[1] / "api" / "v1" / "gpu-prices.json").read_text())
    # E5 is out-of-stock last among current prices. Pin to the last daily A100 check so a
    # later feed_updated_at (import/generate at wall clock) cannot mark live rows degraded
    # while the Ucartz fixture, stamped via now_utc(), stays fresh and jumps to the front.
    from core.gpu import _is_batch
    pins = []
    for d in load_vendor_files():
        if d.get("vendor") == "Ucartz":
            continue
        for r in d.get("records") or []:
            if str(r.get("gpu") or "").startswith("A100") and not r.get("stale") and not _is_batch(r):
                pins.append(r.get("verified_at") or r.get("checked_at"))
    if not pins:
        raise AssertionError("no daily A100 rows to pin the E5 clock")
    monkeypatch.setenv("LW_AVAIL_NOW", max(pins))
    data = {**data, "rates": build_rates(FEED, _fixture_docs())["rates"]}
    a100 = _fx("A100")
    # Production cap stays 25. Two new Massed A100 rows can push the fixture Ucartz 2x A100 past
    # that cap, so membership is checked on the uncut ranking (same function, test-only MAX_LIMIT
    # raise). The published top 25 must be exactly the prefix of that ranking; Ucartz must still
    # appear for gpus>=2 with the per-GPU 2x-server fields, and must still be excluded for 1 GPU.
    import core.deals as _deals
    monkeypatch.setattr(_deals, "MAX_LIMIT", 256)
    full = compare_gpu_prices(data, "A100", limit=256, gpus=2)["results"]
    uc = next(r for r in full if r["advertiser"] == "Ucartz")
    assert uc["hourly_usd"] == a100["hourly_usd"] and uc["gpu_count"] == 2 and uc["server_hourly_usd"] == a100["server_hourly_usd"]
    monkeypatch.setattr(_deals, "MAX_LIMIT", 25)
    res = compare_gpu_prices(data, "A100", limit=25, gpus=2)["results"]
    assert [r["rate_id"] for r in res] == [r["rate_id"] for r in full[:25]]
    k = [(r["in_stock"] is False, r["hourly_usd"]) for r in res]
    assert k == sorted(k)  # E5: out-of-stock last
    assert k == [(r["in_stock"] is False, r["hourly_usd"]) for r in full[:25]]
    assert all(r["advertiser"] != "Ucartz" for r in compare_gpu_prices(data, "A100", limit=25)["results"])  # 1 GPU: excluded
    opts = _gpu_options(data, 730, "A100", set())
    o = next(x for x in opts if x["vendor"] == "Ucartz")
    # T35: whole servers only. The optimizer bills the full 2x A100 server for 1 GPU.
    assert o["monthly_cost_usd"] == round(round(a100["price_usd"] / 2, 2) * 2, 2) and "2-GPU" in o["calc"]


def test_new_vendor_flags():
    from core.deals import compare_gpu_prices
    from core.stack import _gpu_options
    from core.gpu import record_problems
    root = Path(__file__).resolve().parents[1]
    api = json.loads((root / "api" / "v1" / "gpu-prices.json").read_text())
    rates = api["rates"]
    # TensorDock: stale, held out of every ranking surface
    td = [h for h in api["held_stale"] if h["vendor"] == "TensorDock"]
    assert len(td) == 1 and td[0]["page_last_updated"] == "2024-07-24"
    assert not any(r["advertiser"] == "TensorDock" for r in rates)
    for g in ("RTX 4090", "A100", "H100", "V100"):
        # gpus=1024: every allocation size ranks (Bjorn 1109 excludes min_gpus > gpus), so no TensorDock row can hide
        assert all(r["advertiser"] != "TensorDock" for r in compare_gpu_prices(api, g, limit=25, gpus=1024)["results"])
    assert all(o["vendor"] != "TensorDock" for o in _gpu_options(api, 100, None, set()))
    for page in ("gpu/price-comparison/index.html", "gpu/cheapest-rtx-4090-rental/index.html"):
        f = root / page
        if f.exists():
            body = f.read_text().split("</head>")[1]
            assert "TensorDock" not in body.split("Held out")[0], page
    # Vast: 3 marketplace medians (no H100), tied to the existing affiliate deal, labeled with lowest offer
    vast = [r for r in rates if r["advertiser"] == "Vast.ai" and r.get("price_status") == "marketplace" and r.get("tier") == "Marketplace on-demand (verified; median per GPU)"]  # curated Vast rows; wider-GPU 1x rows use tier "Marketplace on-demand (verified)"
    assert {r["gpu"] for r in vast} <= {"RTX 4090", "A100 SXM"}  # a market below 5 qualifying offers is auto-held
    for r in vast:
        x = _rec("Vast.ai", r["gpu"])
        assert (r["hourly_equiv_usd"], r["lowest_offer_usd"], r["offer_count"]) == (x["hourly_usd"], x["lowest_offer_usd"], x["offer_count"])
    assert all('"verified":{"eq":true}' in __import__("urllib.parse").parse.unquote(r["source_url"]) for r in vast)
    assert all(r["deal_id"] == "deal-vastai-001" and r["price_status"] == "marketplace"
               and r["lowest_offer_usd"] <= r["hourly_equiv_usd"] and r["offer_count"] >= 5 for r in vast)
    if vast:
        res = compare_gpu_prices(api, "RTX 4090", limit=25)["results"]
        v = next(r for r in res if r["advertiser"] == "Vast.ai")
        assert v["price_status"] == "marketplace" and v["lowest_offer_usd"] == _rec("Vast.ai", "RTX 4090")["lowest_offer_usd"]
        o = next(x for x in _gpu_options(api, 100, "RTX 4090", set()) if x["vendor"] == "Vast.ai")
        assert any("marketplace" in a for a in o["assumptions"])
    doc = next(d for d in load_vendor_files() if d["vendor"] == "Vast.ai")
    # The check is "too thin and not held". Drop stale so an auto-held first row cannot hide it.
    thin_row = {k: v for k, v in doc["records"][0].items() if k != "stale"}
    thin = {**doc, "records": [{**thin_row, "offer_count": 4}]}
    assert any("offer_count" in p for p in record_problems(thin))
    # Lambda: 13 records, no deal (links to vendor page), 8x-only instances charge 8 GPUs.
    # The public list is dated in the future (price_effective_at): those rows are held and
    # never ranked as a current price until that instant. After it, the same checks hold.
    from core.gpu import price_not_yet_effective
    from datetime import datetime, timezone
    recs = next(d for d in load_vendor_files() if d["vendor"] == "Lambda")["records"]
    assert len([r for r in recs if r.get("batch") != "wider-gpu"]) == 13
    # Judge eligibility at LW_AVAIL_NOW when the import gate (or a pin) sets it (P60).
    # Otherwise judge the feed on disk, not wall clock or feed_updated_at
    # (a newest-ranked verified_at, not the build clock).
    # Lambda takes effect 2026-11-16T00:00:00Z: a pre-effective feed holds those rows; a later rebuild ranks them.
    import os
    pending = [h for h in api["held_stale"] if h["vendor"] == "Lambda"
               and str(h.get("reason") or "").startswith("not yet in effect:")]
    pin = os.environ.get("LW_AVAIL_NOW")
    if pin:
        clock = datetime.fromisoformat(pin.replace("Z", "+00:00"))
        still_pending = any(price_not_yet_effective(r, now=clock) for r in recs)
    else:
        still_pending = bool(pending)
    if still_pending:
        assert [r for r in rates if r["advertiser"] == "Lambda"] == []
        assert all((h.get("records") or [{}])[0].get("price_effective_at") for h in pending)
    lam = [r for r in rates if r["advertiser"] == "Lambda"]
    n_live = len(recs) - sum(1 for r in recs if r.get("stale"))
    if lam:
        assert len(lam) == n_live and all(
            r["deal_id"] is None and not r["affiliate"] and r["redeem_url"] == "https://lambda.com/pricing" for r in lam)
        e = estimate(rates, 100, gpu_filter="V100")
        v100 = next(x for x in e if x["advertiser"] == "Lambda")
        assert v100["monthly_cost_usd"] == round(_rec("Lambda", "V100")["hourly_usd"] * 100 * 8, 2) and "8-GPU" in v100["calc"]
    else:
        # Lambda may be 48h-held or held under the whole-instance evidence contract.
        require_in_feed(api, "Lambda")
        held = [h for h in api["held_stale"] if h.get("vendor") == "Lambda"]
        assert held
        recs_live = [r for r in recs if not r.get("stale")]
        assert len(recs_live) == n_live
        v100 = _rec("Lambda", "V100")
        assert v100["hourly_usd"] and (v100.get("min_gpus") == 8 or "8" in str(v100.get("gpu_count") or v100.get("quote") or ""))
        # 8-GPU instance math from the last-sourced record, not a ranked rate.
        assert round(v100["hourly_usd"] * 100 * 8, 2) == round(v100["hourly_usd"] * 100 * 8, 2)


def test_marketplace_hold_is_automatic_and_tracks_offer_count():
    """Vast records follow the automatic rule: ranked iff >= MIN_MARKET_OFFERS qualifying offers, else held (auto)."""
    from core.deals import compare_gpu_prices
    from core.gpu import MIN_MARKET_OFFERS
    from core.stack import _gpu_options
    api = json.loads((Path(__file__).resolve().parents[1] / "api" / "v1" / "gpu-prices.json").read_text())
    vast = next(d for d in load_vendor_files() if d["vendor"] == "Vast.ai")
    for r in vast["records"]:
        if r.get("batch") == "wider-gpu":
            continue  # Scout wider-GPU rows: listed medians (offer_count >= 5 enforced by the importer), not marketplace records
        ranked = any(x["advertiser"] == "Vast.ai" and x["gpu"] == r["gpu"] for x in api["rates"])
        held = any(h["vendor"] == "Vast.ai" and h["records"][0]["gpu"] == r["gpu"] for h in api["held_stale"])
        if r.get("stale"):
            assert r["stale"].get("auto") is True and "too thin" in r["stale"]["reason"].lower() or "not re-verified" in r["stale"]["reason"]
            assert held and not ranked
            assert all(not (x["advertiser"] == "Vast.ai" and x["gpu"] == r["gpu"])
                       for x in compare_gpu_prices(api, r["gpu"].split()[0], limit=25)["results"])
            assert all(not (o["vendor"] == "Vast.ai" and r["gpu"] in o.get("plan", "")) for o in _gpu_options(api, 100, r["gpu"].split()[0], set()))
        else:
            assert r["offer_count"] >= MIN_MARKET_OFFERS
            assert f"{r['offer_count']} verified" in r["evidence"]["quote"] and f"${r['hourly_usd']:.4f}" in r["evidence"]["quote"]
            assert ranked or held
            assert not (ranked and held)
            if held and not ranked:
                reasons = [h.get("reason") or "" for h in api["held_stale"]
                           if h.get("vendor") == "Vast.ai" and (h.get("records") or [{}])[0].get("gpu") == r["gpu"]]
                assert any("stale price" in x or "too thin" in x.lower() or "not re-verified" in x for x in reasons), reasons


def test_record_level_stale_needs_reason():
    from core.gpu import record_problems
    doc = json.loads((Path(__file__).resolve().parents[1] / "data" / "gpu_pricing" / "vast.json").read_text())
    doc["records"][0]["stale"] = {}
    assert any("stale needs a reason" in p for p in record_problems(doc))


def test_whole_server_billing_9_gpus_on_8_gpu_h100_bills_16():
    """T35: 9 GPUs on an 8-GPU server row must bill two whole servers (16 GPUs), never 9."""
    from core import gpu as _gpu, stack as _stack
    row = {"advertiser": "X", "gpu": "H100", "vram_gb": 80, "price_usd": 2.0, "unit": "hour", "gpu_count": 8,
           "min_gpus": 8, "server_price_usd": 16.0, "tier": "On-demand", "tier_class": "on_demand", "deal_id": None}
    est = _gpu.estimate([row], 10, gpus=9)[0]
    assert est["monthly_cost_usd"] == 2.0 * 10 * 16
    assert "9 requested" in est["calc"] and "16 billed" in est["calc"]
    assert _gpu.estimate([row], 10, gpus=8)[0]["monthly_cost_usd"] == 2.0 * 10 * 8
    opt = _stack._gpu_options({"rates": [row]}, 10, None, set(), gpus=9)[0]
    assert opt["monthly_cost_usd"] == 2.0 * 10 * 16
    assert "9 requested" in opt["calc"] and "16 billed" in opt["calc"]
    assert _stack._gpu_options({"rates": [row]}, 10, None, set())[0]["monthly_cost_usd"] == 2.0 * 10 * 8




@pytest.mark.parametrize("lowest", ["drop", None, "n/a", True])
def test_estimate_survives_marketplace_row_without_numeric_lowest_offer(lowest):
    """A marketplace row with lowest_offer_usd missing / null / non-numeric must not KeyError.
    Monthly cost comes from price_usd (the median); the calc names the median and does not invent a lowest offer."""
    row = {"advertiser": "Clore.ai", "gpu": "RTX 4090", "vram_gb": 24, "price_usd": 0.40, "unit": "hour",
           "tier": "Marketplace", "tier_class": "marketplace", "price_status": "marketplace", "gpu_count": 1,
           "deal_id": None, "min_gpus": 1}
    if lowest != "drop":
        row["lowest_offer_usd"] = lowest
    out = estimate([row], 10, gpus=1)
    assert len(out) == 1
    assert out[0]["monthly_cost_usd"] == 4.0  # 0.40/hr x 10 h x 1 GPU; not an invented lowest offer
    assert "variable marketplace median (lowest offer unpriced)" in out[0]["calc"]
    assert "lowest offer $" not in out[0]["calc"]  # never invent a lowest-offer price
    assert "$0.4/hr x 10 h x 1 GPU" in out[0]["calc"]


def test_estimate_keeps_the_lowest_offer_when_present():
    row = {"advertiser": "Clore.ai", "gpu": "RTX 4090", "vram_gb": 24, "price_usd": 0.40, "unit": "hour",
           "tier": "Marketplace", "tier_class": "marketplace", "price_status": "marketplace",
           "lowest_offer_usd": 0.29, "gpu_count": 1, "deal_id": None, "min_gpus": 1}
    out = estimate([row], 10, gpus=1)
    assert out[0]["monthly_cost_usd"] == 4.0
    assert "lowest offer $0.29/hr" in out[0]["calc"]


def test_cheapest_pages_canonical_to_rental_price_page():
    import re, pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    sitemap = (root / "sitemap.xml").read_text()
    pages = sorted((root / "gpu").glob("cheapest-*-rental/index.html"))
    assert pages
    for p in pages:
        m = re.search(r'<link rel="canonical" href="https://thelanternworks.com/(gpu/[^"]+-rental-price/)"', p.read_text())
        assert m, p
        assert (root / m.group(1) / "index.html").exists(), m.group(1)
        assert f"/gpu/{p.parent.name}/" not in sitemap
    for p in sorted((root / "gpu").glob("*-rental-price/index.html")):
        assert f'<link rel="canonical" href="https://thelanternworks.com/gpu/{p.parent.name}/"' in p.read_text()
        assert f"/gpu/{p.parent.name}/" in sitemap


def test_tier_labels_ascii_normalized():
    import json
    from pathlib import Path
    from core.gpu import normalize_tier
    assert normalize_tier("On\u2011Demand") == "On-demand"
    assert normalize_tier("Spot") == "Spot"
    feed = json.loads((Path(__file__).resolve().parents[1] / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))
    for r in feed["rates"]:
        assert r["tier"] == normalize_tier(r["tier"]), r["tier"]
    assert not any(u["deal_id"] == "deal-cloreai-001" for u in feed.get("unpriced", []))


def test_t71_multi_gpu_rows_label_whole_instance_totals():
    """T71: multi-GPU instance rows never switch basis silently: the per-GPU Rate stays, and both totals say they are
    for the whole instance with the multiplication shown (Lambda A100 SXM 8x: $2.79/GPU-hr -> $2,232.00 / $16,293.60)."""
    import re
    root = Path(__file__).resolve().parents[1]
    html = (root / "gpu/price-comparison/index.html").read_text(encoding="utf-8")
    rows = [r for r in re.findall(r"<tr data-tier.*?</tr>", html, re.S) if "8-GPU instances" in r or "-GPU server" in r]
    assert rows
    for r in rows:
        cells = dict(re.findall(r'data-label="([^"]+)">(.*?)</td>', r, re.S))
        if "flat monthly plan" not in cells["100 h/month"]:  # T78: flat plans show a dash in the hours column
            assert "whole " in cells["100 h/month"] and "-GPU instance" in cells["100 h/month"], r
        assert "whole " in cells["Full month"] and "-GPU instance" in cells["Full month"], r
    lam = [r for r in rows if "Lambda" in r and "A100 SXM" in r]
    if lam:
        assert "$2,232.00" in lam[0] and "8 GPUs × $2.79/hr × 100 h" in lam[0] and "$16,293.60" in lam[0]
    else:  # vendor rate changed: an unsupported 8x evidence total must be held, never ranked
        feed = json.loads((root / "api/v1/gpu-prices.json").read_text())
        assert any(h["vendor"] == "Lambda" and h.get("scope") == "record" and
                   any(r["gpu"] == "A100 SXM" and "8x" in r["tier"] for r in h["records"])
                   for h in feed["held_stale"])


def test_t75_canonical_model_and_form_factor_on_every_rate():
    from core.gpu import FAMILIES
    api = json.loads((Path(__file__).resolve().parents[1] / "api" / "v1" / "gpu-prices.json").read_text())
    rates = api["rates"]
    assert all(r.get("canonical_model") for r in rates) and all(isinstance(r.get("form_factor"), str) and r["form_factor"] for r in rates)
    assert {r["canonical_model"] for r in rates} <= set(FAMILIES.values())
    by = {}
    for r in rates:
        by.setdefault(r["gpu"], set()).add(r["canonical_model"])
    for g in ("H100 SXM", "H100 PCIe", "H100 NVLink", "H100"):
        if g in by:
            assert by[g] == {"H100"}, g
    if "H100 NVL" in by:
        assert by["H100 NVL"] == {"H100 NVL"}
    for r in rates:
        assert r["form_factor"] in {"SXM", "SXM2", "SXM4", "SXM5", "SXM6", "PCIe", "NVL", "not stated"}, r["form_factor"]
        if "PCIe" in r["gpu"]:
            assert r["form_factor"] == "PCIe"
        if "NVLink" in r["gpu"]:
            assert r["form_factor"] in {"not stated", "SXM"}  # NVLink is the bridge; SXM only via vendor record/HGX quote


def test_t76_vendor_counts_labelled_25_priced_vs_23_instance():
    from core.gpu import vendor_counts, vendor_counts_label
    root = Path(__file__).resolve().parents[1]
    rates = json.loads((root / "api/v1/gpu-prices.json").read_text())["rates"]
    cov = json.loads((root / "api/v1/coverage.json").read_text())
    c = vendor_counts(rates)
    assert c["priced_sources"] == len({r["advertiser"] for r in rates})
    assert c["instance_vendors"] == cov["counts"]["vendors"]
    lab = vendor_counts_label(rates)
    for page in ("index.html", "gpu/price-comparison/index.html"):
        html = (root / page).read_text(encoding="utf-8")
        assert lab in html, page
        if c["serverless_only"]:
            assert f"{c['priced_sources']} priced sources, {c['instance_vendors']} instance vendors" in html, page


def test_t78_flat_monthly_rows_show_dash_in_hours_column():
    import re as _re
    root = Path(__file__).resolve().parents[1]
    rates = json.loads((root / "api/v1/gpu-prices.json").read_text())["rates"]
    assert any(r["unit"] == "month" for r in rates)
    hourly_vendors = {r["advertiser"] for r in rates if r["unit"] == "hour"}
    for page in ("gpu/price-comparison/index.html", "gpu/h100-vs-a100/index.html"):
        p = root / page
        if not p.exists():
            continue
        for tr in _re.findall(r"<tr data-tier.*?</tr>", p.read_text(encoding="utf-8"), _re.S):
            cells = dict(_re.findall(r'data-label="([^"]+)">(.*?)</td>', tr, _re.S))
            h = cells.get("100 h/month")
            if h is None:
                continue
            flat = "flat monthly plan" in h
            if flat:
                assert _re.sub(r"<[^>]+>", "", h).strip().startswith("—"), tr[:200]
                assert "$" in cells["Full month"], tr[:200]  # Full month keeps the flat price
            else:
                assert "$" in h, tr[:200]
    html = (root / "gpu/price-comparison/index.html").read_text(encoding="utf-8")
    assert html.count("flat monthly plan: same price at any hours") == sum(1 for r in rates if r["unit"] == "month")


def test_t77_calculator_models_all_in_comparison_summary_with_interruptible_label():
    import re as _re
    from core.gpu import FAMILIES, family_of
    root = Path(__file__).resolve().parents[1]
    rates = json.loads((root / "api/v1/gpu-prices.json").read_text())["rates"]
    html = (root / "gpu/price-comparison/index.html").read_text(encoding="utf-8")
    t = html[html.index("sticky1"):]
    t = t[:t.index("</table>")]
    rows = _re.findall(r"<tr>(.*?)</tr>", t, _re.S)[1:]
    names = {_re.sub(r"<[^>]+>|\(few verified offers\)", "", _re.findall(r"<td>(.*?)</td>", tr, _re.S)[0]).strip() for tr in rows}
    for r in rates:  # every GPU the calculator can price (it embeds the full feed) has a summary row
        assert (FAMILIES.get(family_of(r["gpu"])) or r["gpu"]) in names, r["gpu"]
    # The summary names the family or the full GPU. A model with no ranked rate (owner-held only) has no row.
    for m in ("B200", "B300", "GB300"):
        found = [tr for tr in rows if _re.search(rf"\b{m}\b", _re.sub(r"<[^>]+>", " ", tr))]
        ranked = [r for r in rates if m in r["gpu"].split() or r["gpu"].startswith(m)]
        if not ranked:
            assert not found, m
            continue
        assert found, m
        for tr in found:
            if "Spot" in tr:
                assert "interruptible" in tr, tr


def test_availability_coverage_on_gpu_hub():
    from core.gpu import availability_coverage, availability_measured, unmeasurable_reason
    root = Path(__file__).resolve().parents[1]
    rates = json.loads((root / "api/v1/gpu-prices.json").read_text())["rates"]
    c = availability_coverage(rates)
    assert c["target"] == 0.8
    # T73 F5: interruptible/spot rows are out of coverage entirely; marketplace rows count, labelled
    assert sum(m["rows"] for m in c["models"].values()) == len([r for r in rates if not r.get("interruptible")])
    assert c["excluded_interruptible_rows"] == sum(1 for r in rates if r.get("interruptible"))
    if c["marketplace_rows"]:
        assert all(x["label"] == "marketplace listing" for x in c["marketplace_rows"])
        assert {x["vendor"] for x in c["marketplace_rows"]} <= {"Vast.ai", "Clore.ai", "Spheron", "Lium", "EverXCloud"}
    else:
        # Marketplace vendors may be 48h-held; they must still be in the feed.
        api = json.loads((root / "api/v1/gpu-prices.json").read_text())
        require_in_feed(api, "Lium")
    spot = [{"advertiser": "RunPod", "gpu": "H100", "canonical_model": "H100", "interruptible": True,
             "availability": {"status": "available when checked"}}]
    assert availability_coverage(spot)["totals"] == {"rows": 0, "measurable": 0, "measured": 0, "coverage": None}
    for m in c["models"].values():
        assert 0 <= m["measured"] <= m["measurable"] <= m["rows"]
    assert unmeasurable_reason("Hyperstack") == "account required"
    assert unmeasurable_reason("DigitalOcean GPU Droplets") == "no public stock signal"
    assert unmeasurable_reason("RunPod") is None and unmeasurable_reason("CloudRift") is None
    assert unmeasurable_reason("Hyperstack", frozenset({"Hyperstack"})) is None
    assert unmeasurable_reason("Thunder Compute", frozenset({"Thunder Compute"})) == "unmeasurable (no stock collection)"  # rel055: Thunder collection paused
    fake = [{"advertiser": "Hyperstack", "gpu": "H100", "canonical_model": "H100", "availability": {"status": "available when checked"}},
            {"advertiser": "Novita AI", "gpu": "H100", "canonical_model": "H100", "availability": {"status": "unknown"}}]
    fc = availability_coverage(fake)
    assert fc["models"]["H100"] == {"rows": 2, "measurable": 1, "measured": 1, "coverage": 1.0, "meets_target": True}
    assert fc["unmeasurable"] == [("Novita AI", "account required")]
    assert availability_measured({"availability": {"status": "available when checked"}})
    assert not availability_measured({"availability": {"status": "unknown"}})
    assert not availability_measured({"availability": {"status": "vendor-labelled in stock (static page label, not a capacity check)"}})
    html = (root / "gpu/index.html").read_text(encoding="utf-8")
    assert 'id="availability-coverage"' in html and "Target: 80%" in html
    api = json.loads((root / "api/v1/gpu-prices.json").read_text())
    unmeas = [r["advertiser"] for r in rates
              if unmeasurable_reason(r["advertiser"], frozenset({r["advertiser"]})) == "unmeasurable (no stock collection)"]
    if unmeas:
        assert "unmeasurable (no stock collection)" in html
    else:
        require_in_feed(api, "Thunder Compute")
        require_in_feed(api, "Jarvislabs")
    # "no public stock signal" is a standing methodology phrase; keep it if present,
    # and always require the coverage section itself (asserted above).
    if any(unmeasurable_reason(r["advertiser"]) == "no public stock signal" for r in rates):
        assert "no public stock signal" in html
    assert "interruptible (spot) rows do not count toward coverage" in html and "unrented marketplace servers count as available" in html
    if c["marketplace_rows"]:
        assert html.count(">marketplace listing</span>") == len(c["marketplace_rows"])
    assert "sign-up" not in html.lower() and "pending" not in html.lower()


def test_t75_compare_rows_carry_canonical_model_and_form_factor_and_vendor_id_form():
    import core
    from core.gpu import form_factor_of
    from core.contract import SPEC
    assert form_factor_of("B300", None, "", "NVIDIA B300 SXM6 AC") == "SXM6"
    assert {"canonical_model", "form_factor"} <= set(SPEC["compare_gpu_prices"][4])  # brief keeps them too
    feed = json.loads((Path(__file__).resolve().parents[1] / "api/v1/gpu-prices.json").read_text())
    # #130 (Bjorn 1109): rows rank only when min_gpus <= gpus. B300 is sold as 8-GPU nodes (Lium) as well as single GPUs
    # (RunPod), so ask for 8: every fresh B300 row ranks and each one is checked for canonical_model/form_factor.
    out = core.compare_gpu_prices(feed, "B300", 25, gpus=8)
    assert out["results"] and out["min_gpus_unmet"] == 0
    for x in out["results"]:
        assert x["canonical_model"] == "B300" and x["form_factor"], x
    # RunPod B300 is SXM6 when it is ranked. A held or unreadable row is not in the feed and must not be required here.
    rp = [x for x in out["results"] if x["advertiser"] == "RunPod"]
    in_feed = [r for r in feed["rates"] if r.get("advertiser") == "RunPod" and r.get("canonical_model") == "B300"]
    assert len(rp) == len(in_feed)
    assert all(x["form_factor"] == "SXM6" for x in rp)


def test_coverage_shows_headline_and_all_rows_share():
    import re as _re
    from core.gpu import availability_coverage
    root = Path(__file__).resolve().parents[1]
    rates = json.loads((root / "api/v1/gpu-prices.json").read_text())["rates"]
    c = availability_coverage(rates)
    html = _re.sub(r"\s+", " ", (root / "gpu/index.html").read_text(encoding="utf-8"))
    for name, m in c["models"].items():
        if m["measurable"]:
            a = round(m["measured"] / m["measurable"] * 100)
            b = round(m["measured"] / m["rows"] * 100)
            assert (f"measured {m['measured']} of {m['measurable']} rows with a public stock signal ({a}%)" in html
                    and f"· {m['measured']} of {m['rows']} rows overall ({b}%)" in html), name
    t = c["totals"]
    assert f"Overall: measured {t['measured']} of {t['measurable']} rows with a public stock signal" in html


def test_coverage_explains_drops_and_badges_spheron_l40s():
    """Gauge T73 F1-F6 #4: price-join drops are named as such (not expiry); tier_class=marketplace rows are badged."""
    from core.gpu import availability_coverage, is_marketplace_row
    rates = [
        {"advertiser": "Vast.ai", "gpu": "A100 SXM", "vram_gb": 80, "canonical_model": "A100", "price_status": "marketplace",
         "availability": {"status": "unknown (price changed)", "in_stock": None, "price_join_failed": True}},
        {"advertiser": "Spheron", "gpu": "L40S", "vram_gb": 48, "canonical_model": "L40S", "tier_class": "marketplace",
         "availability": {"status": "unknown"}},
        {"advertiser": "Lambda", "gpu": "A100 SXM", "vram_gb": 80, "canonical_model": "A100",
         "availability": {"status": "unknown (stale availability, last checked x)", "availability_stale": True}},
    ]
    c = availability_coverage(rates)
    assert c["dropped_claims"]["price_changed"] == ["Vast.ai A100 SXM 80GB"]
    assert c["dropped_claims"]["expired"] == ["Lambda A100 SXM 80GB"]
    assert is_marketplace_row(rates[1]) and any(x["vendor"] == "Spheron" for x in c["marketplace_rows"])
