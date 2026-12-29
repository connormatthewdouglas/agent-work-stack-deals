"""P110 (Brain #1972): estimate_job_cost marks rows under a provider outage the same way compare_gpu_prices does.

Outside feedback: estimate_job_cost(gpu_family=H100, job_hours=8) ranked Hyperstack H100 PCIe #1 while
Hyperstack|On-demand was a full outage, with no outage marker, while compare_gpu_prices tagged the same row
provider_outage_ref. estimate now reuses compare's helper (core.deals._attach_provider_outages).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"


@pytest.fixture
def server(monkeypatch):
    from mcp_server import server as s
    monkeypatch.setattr(s.gpu_loader, "file", str(FEED))
    monkeypatch.setattr(s.gpu_loader, "_cache", None)
    return s


# estimate_job_cost returns top_n rows (default 5, max 25). P112 ranks confirmed rentable_now rows ahead of
# outaged price references, so once 5+ healthy rentable H100 rows exist the demoted outaged Hyperstack row falls
# outside the default 5 even though it is still ranked and still carries its ref. The live-feed checks below read
# the same window compare_gpu_prices(limit=25) reads, so they judge the outage invariants on every ranked row
# instead of on the default page. No assertion is relaxed.
FULL_TOP_N = 25


def _compare_refs(server, gpu):
    full = server.compare_gpu_prices(gpu=gpu, limit=25, mode="full")
    full_all = server.compare_gpu_prices(gpu=gpu, limit=25, mode="full", on_demand_only=False)
    refs = {r["rate_id"]: r.get("provider_outage_ref") for r in full_all["results"]}
    refs.update({r["rate_id"]: r.get("provider_outage_ref") for r in full["results"]})
    return full, refs


def test_hyperstack_h100_case_carries_the_same_outage_ref_as_compare(server):
    est = server.estimate_job_cost(gpu_family="H100", job_hours=8, top_n=FULL_TOP_N, mode="full")
    full, refs = _compare_refs(server, "H100")
    if not full["provider_outages"]:
        pytest.skip("committed feed has no full provider outage for H100 right now")
    top = est["results"][0]
    # compare_gpu_prices does not rank rows sold only as allocations larger than the requested GPU count; it lists
    # them in excluded_min_gpus (never dropped silently). estimate_job_cost can still rank such a row first (for
    # example an 8-GPU Lium secure node when 1 GPU is requested), so the top estimate row must be accounted for by
    # compare either as a ranked result or as an excluded_min_gpus entry. The outage-ref equality checks below are
    # unchanged and still run on every estimate row compare ranks.
    excluded_min = {x.get("rate_id") for resp in (full, server.compare_gpu_prices(gpu="H100", limit=25, mode="full",
                                                                                  on_demand_only=False))
                    for x in (resp.get("excluded_min_gpus") or []) if isinstance(x, dict)}
    assert top["rate_id"] in refs or top["rate_id"] in excluded_min
    affected = [r for r in est["results"] if refs.get(r["rate_id"])]
    assert affected, "no estimate row is under an outage; the case is not reproduced by this feed"
    for r in est["results"]:
        if r["rate_id"] in refs:
            assert r.get("provider_outage_ref") == refs[r["rate_id"]], (r["vendor"], r["gpu"])
    assert {o["id"] for o in est["provider_outages"]} <= {o["id"] for o in full["provider_outages"]}
    assert all(r["provider_outage_ref"] in {o["id"] for o in est["provider_outages"]} for r in affected)


def test_every_gpu_estimate_row_refs_equal_compare_refs(server):
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    checked = 0
    for gpu in sorted({r["gpu"] for r in feed["rates"] if r.get("gpu")}):
        full, refs = _compare_refs(server, gpu)
        est = server.estimate_job_cost(gpu_family=gpu, job_hours=8, top_n=10, mode="full", allow_interruptible=True)
        if not est.get("ok"):
            continue
        checked += 1
        for r in est["results"]:
            if r["rate_id"] in refs:
                assert r.get("provider_outage_ref") == refs[r["rate_id"]], (gpu, r["vendor"], r["gpu"])
        row_refs = {r["provider_outage_ref"] for r in est["results"] if r.get("provider_outage_ref")}
        assert row_refs <= {o["id"] for o in est["provider_outages"]}, gpu  # every ref points at a listed record
    assert checked > 10


def test_outage_handling_demotes_outaged_row_from_rank1_while_keeping_ref_and_cost(server):
    """P112 supersedes P110's unchanged-ranking note: when a healthy rentable_now row exists, estimate_job_cost
    demotes outaged rows below rentable_now (never recommending them) while keeping them visible with their
    provider_outage_ref, outage_marker, and unchanged compute_subtotal_usd."""
    est = server.estimate_job_cost(gpu_family="H100", job_hours=8, top_n=FULL_TOP_N, mode="full")
    assert [r["rank"] for r in est["results"]] == list(range(1, len(est["results"]) + 1))
    full, _ = _compare_refs(server, "H100")
    if full["results"] and full["results"][0].get("provider_outage_ref"):
        outaged_id = full["results"][0]["rate_id"]
        by_id = {r["rate_id"]: r for r in est["results"]}
        assert outaged_id in by_id, "outaged price reference stays visible, never silently hidden"
        assert by_id[outaged_id]["provider_outage_ref"] == full["results"][0]["provider_outage_ref"]
        assert by_id[outaged_id]["outage_marker"]["ref"] == full["results"][0]["provider_outage_ref"]
        if est["rentable_now"]:
            assert est["results"][0]["rate_id"] != outaged_id
            assert est["recommended_rate"] == est["results"][0]["rate_id"]
            assert est["recommended_rate"] != outaged_id


def test_brief_matches_compare_brief_top_level_lists_and_no_row_refs(server):
    est = server.estimate_job_cost(gpu_family="H100", job_hours=8, mode="brief")
    cmp_ = server.compare_gpu_prices(gpu="H100", limit=8, mode="brief")
    assert "provider_outages" in est and "provider_partial_outages" in est
    assert all("provider_outage_ref" not in r for r in est["results"])  # compare brief rows carry no ref either
    assert all("provider_outage_ref" not in r for r in cmp_["results"])


# Gauge NO-GO on ae920d29b: estimate brief outage lists kept check-receipt fields that compare brief strips (P95 F1).
def _receipt_keys(o, found):
    if isinstance(o, dict):
        found += [k for k in o if k.startswith(("stock_check_", "price_check_"))]
        for v in o.values():
            _receipt_keys(v, found)
    elif isinstance(o, list):
        for v in o:
            _receipt_keys(v, found)
    return found


def _gpus():
    return sorted({r["gpu"] for r in json.loads(FEED.read_text(encoding="utf-8"))["rates"] if r.get("gpu")})


NO_OUTAGE_SKIP = "committed feed has no provider outages; fixture path covered"


@pytest.fixture
def fixture_server(server, monkeypatch, tmp_path):
    """The same server, reading a feed with a built-in full outage (Hyperstack) and partial outage (RunPod Secure)."""
    from tests.outage_fixture import build_outage_feed
    feed = build_outage_feed()
    assert feed["provider_outages"] and feed["provider_partial_outages"], "fixture must contain a full and a partial outage"
    path = tmp_path / "gpu-prices-outage-fixture.json"
    path.write_text(json.dumps(feed), encoding="utf-8")
    monkeypatch.setattr(server.gpu_loader, "file", str(path))
    monkeypatch.setattr(server.gpu_loader, "_cache", None)
    # The captured Dec 15 rows are read at their own feed clock, as the gate pins LW_AVAIL_NOW to feed_updated_at;
    # against today's clock every Dec 15 rate is older than 168 h and estimate ranks nothing.
    monkeypatch.setenv("LW_AVAIL_NOW", feed["feed_updated_at"])
    return server


def _check_no_receipt_keys(server):
    checked = with_lists = 0
    for gpu in _gpus():
        for kw in ({}, {"top_n": 10}, {"top_n": 25, "allow_interruptible": True}):
            est = server.estimate_job_cost(gpu_family=gpu, job_hours=8, mode="brief", **kw)
            if not est.get("ok"):
                continue
            checked += 1
            for key in ("provider_outages", "provider_partial_outages"):
                lst = est.get(key) or []
                with_lists += bool(lst)
                assert not _receipt_keys(lst, []), (gpu, kw, key, _receipt_keys(lst, []))
            assert not _receipt_keys(est, []), (gpu, kw)
            cmp_ = server.compare_gpu_prices(gpu=gpu, limit=25, mode="brief")
            for key in ("provider_outages", "provider_partial_outages"):
                assert not _receipt_keys(cmp_.get(key) or [], [])
    assert checked > 10 and with_lists > 0


def _check_brief_lists(server, gpu_source=None, require_both=True):
    seen_full = seen_partial = 0
    # gpu_source: the fixture path lists the GPUs of the feed the server reads (captured Dec 15); live uses the committed feed.
    for gpu in (gpu_source or _gpus)():
        brief = server.estimate_job_cost(gpu_family=gpu, job_hours=8, top_n=25, mode="brief")
        full = server.estimate_job_cost(gpu_family=gpu, job_hours=8, top_n=25, mode="full")
        if not brief.get("ok"):
            continue
        assert "provider_outages" in brief and "provider_partial_outages" in brief, gpu
        # same records as full mode, minus the receipt fields
        for key in ("provider_outages", "provider_partial_outages"):
            assert [o.get("id") for o in brief[key]] == [o.get("id") for o in full[key]], (gpu, key)
        seen_full += bool(brief["provider_outages"])
        seen_partial += bool(brief["provider_partial_outages"])
    if require_both:
        assert seen_full > 0 and seen_partial > 0
    return seen_full, seen_partial


def _skip_live_when_no_outages():
    from tests.outage_fixture import committed_feed_has_outages
    if not committed_feed_has_outages():
        pytest.skip(NO_OUTAGE_SKIP)


def test_estimate_brief_outage_lists_carry_no_receipt_keys_across_gpus(fixture_server):
    _check_no_receipt_keys(fixture_server)


def test_estimate_brief_outage_lists_carry_no_receipt_keys_across_gpus_live_feed(server):
    _skip_live_when_no_outages()
    _check_no_receipt_keys(server)


def test_estimate_brief_still_has_the_top_level_outage_lists(fixture_server):
    from tests.outage_fixture import fixture_gpus
    _check_brief_lists(fixture_server, fixture_gpus)


def test_estimate_brief_still_has_the_top_level_outage_lists_live_feed(server):
    """Live path: every GPU's brief lists exist and match full mode (minus receipts). Each kind of outage must be
    seen when the committed feed lists it; a feed with full outages but no partial outage (Dec 24, 13:44Z collection)
    is not required to show a partial one. The historical full + partial check stays on the captured fixture."""
    _skip_live_when_no_outages()
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    seen_full, seen_partial = _check_brief_lists(server, require_both=False)
    if feed["provider_outages"]:
        assert seen_full > 0
    if feed["provider_partial_outages"]:
        assert seen_partial > 0


def test_estimate_full_mode_keeps_its_receipt_fields(server):
    full = server.estimate_job_cost(gpu_family="H100", job_hours=8, top_n=FULL_TOP_N, mode="full")
    cmp_ = server.compare_gpu_prices(gpu="H100", limit=25, mode="full")
    assert bool(_receipt_keys(full["provider_outages"], [])) == bool(_receipt_keys(cmp_["provider_outages"], []))


OUTAGED_H100 = "r_ef5b6c0b4300"  # Hyperstack H100 PCIe On-demand, $2.70/GPU-h in the captured Dec 15 feed


def _many_rentable_outage_feed() -> dict:
    """The captured outage fixture with 6 more on-demand H100 rows given Civo's confirmed in-stock read, so that
    7 healthy rentable_now H100 rows sit ahead of the cheaper outaged Hyperstack row. Outage records are still
    derived by the feed's own stock-read and outage code."""
    import copy
    from core.provider_outage import apply_to_feed
    from core.stock_read_state import apply_to_feed as apply_stock
    from tests.outage_fixture import build_outage_feed

    feed = build_outage_feed()
    civo = next(r for r in feed["rates"]
                if r.get("advertiser") == "Civo" and r.get("gpu") == "H100 SXM" and r.get("tier") == "On-demand")
    made = 0
    for r in feed["rates"]:
        if made >= 6:
            break
        tier = str(r.get("tier") or "")
        if not (r.get("gpu") and "H100" in r["gpu"]) or r.get("advertiser") in ("Hyperstack", "Civo"):
            continue
        if not tier.startswith("On-demand") or any(w in tier.lower() for w in ("interruptible", "spot", "commitment")):
            continue
        r["availability"] = copy.deepcopy(civo["availability"])
        for k in ("stock_read_outcome", "stock_read_state", "availability_status"):
            if k in civo:
                r[k] = civo[k]
        made += 1
    assert made == 6, made
    apply_stock(feed)
    apply_to_feed(feed, history=[])
    return feed


def test_fixture_cheaper_outaged_h100_is_demoted_behind_more_than_five_rentable_rows(server, monkeypatch, tmp_path):
    """Deterministic offline regression: with >5 healthy rentable_now H100 rows and a cheaper outaged H100 row,
    the default top_n=5 page holds only rentable rows, and the full top_n=25 window still shows the outaged row
    behind every rentable_now row, never recommended, with its provider_outage_ref, outage_marker, unchanged
    compute_subtotal_usd, and full-mode receipt fields matching compare_gpu_prices."""
    feed = _many_rentable_outage_feed()
    assert "Hyperstack|On-demand" in {o["id"] for o in feed["provider_outages"]}
    path = tmp_path / "gpu-prices-many-rentable-outage.json"
    path.write_text(json.dumps(feed), encoding="utf-8")
    monkeypatch.setattr(server.gpu_loader, "file", str(path))
    monkeypatch.setattr(server.gpu_loader, "_cache", None)
    monkeypatch.setenv("LW_AVAIL_NOW", feed["feed_updated_at"])

    est = server.estimate_job_cost(gpu_family="H100", job_hours=8, top_n=FULL_TOP_N, mode="full")
    assert est["ok"]
    assert [r["rank"] for r in est["results"]] == list(range(1, len(est["results"]) + 1))
    rentable = est["rentable_now"]
    assert len(rentable) > 5, [(x["rank"], x["vendor"]) for x in rentable]
    rentable_ids = {x["rate_id"] for x in rentable}
    assert OUTAGED_H100 not in rentable_ids

    by_id = {r["rate_id"]: r for r in est["results"]}
    assert OUTAGED_H100 in by_id, "outaged price reference stays visible, never silently hidden"
    row = by_id[OUTAGED_H100]
    cmp_ = server.compare_gpu_prices(gpu="H100", limit=25, mode="full")
    cmp_row = next(r for r in cmp_["results"] if r["rate_id"] == OUTAGED_H100)
    assert cmp_row["provider_outage_ref"] == "Hyperstack|On-demand"
    assert row["provider_outage_ref"] == cmp_row["provider_outage_ref"]
    assert row["outage_marker"]["ref"] == cmp_row["provider_outage_ref"]
    # demoted behind every rentable_now row, and never recommended
    assert row["rank"] > max(x["rank"] for x in rentable)
    assert all(by_id[i]["rank"] < row["rank"] for i in rentable_ids)
    assert est["results"][0]["rate_id"] != OUTAGED_H100
    assert est["recommended_rate"] == est["results"][0]["rate_id"]
    assert est["recommended_rate"] != OUTAGED_H100
    # cheaper than the recommended rentable row, yet ranked lower; cost unchanged (price x 8 h x 1 GPU)
    assert row["compute_subtotal_usd"] < est["results"][0]["compute_subtotal_usd"]
    assert row["hourly_usd_per_gpu"] == cmp_row["price_usd"]
    assert row["compute_subtotal_usd"] == round(cmp_row["price_usd"] * 8, 2)
    # full-mode receipt fields on the outage record match compare
    assert {o["id"] for o in est["provider_outages"]} <= {o["id"] for o in cmp_["provider_outages"]}
    assert "Hyperstack|On-demand" in {o["id"] for o in est["provider_outages"]}
    assert _receipt_keys(est["provider_outages"], []), "full mode keeps the outage receipt fields"
    assert bool(_receipt_keys(est["provider_outages"], [])) == bool(_receipt_keys(cmp_["provider_outages"], []))

    # the scenario itself: the default page is filled by rentable rows, which is why the live checks read top_n=25
    default = server.estimate_job_cost(gpu_family="H100", job_hours=8, mode="full")
    assert len(default["results"]) == 5
    assert {r["rate_id"] for r in default["results"]} <= rentable_ids
    assert OUTAGED_H100 not in {r["rate_id"] for r in default["results"]}
