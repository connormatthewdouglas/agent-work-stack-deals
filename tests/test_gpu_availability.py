import pytest
import json
from pathlib import Path
from tests.feed_presence import load_feed, require_in_feed, fresh_rates, ranked


@pytest.fixture(autouse=True)
def _pin_committed_feed_clock(pin_committed_feed_clock):
    """Judge the committed feed at its feed_updated_at, not the wall clock."""
    return pin_committed_feed_clock


ROOT = Path(__file__).resolve().parents[1]


def test_unknown_is_never_out_of_stock_and_has_note():
    rates = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())["rates"]
    for r in rates:
        a = r["availability"]
        if a["in_stock"] is None:
            # unknown: no time, unless a record-level check (with its source) found no stock signal
            assert a["note"] and "Stock changes within minutes" not in a["note"]
            if a.get("availability_stale"):  # 0.3.30: a Scout check older than 8 h renders unknown, with its last check time
                assert a["status"].startswith("unknown (stale availability, last checked ") and a["checked_at"]
                continue
            if a.get("price_join_failed"):  # T73: price moved > $0.005 after the stock read, claim dropped
                assert a["status"] == "unknown (price changed)" and a["checked_at"]
                continue
            if a.get("basis") == "vendor_static_label":
                assert a["status"].startswith("vendor-labelled in stock (static page label") and a["checked_at"]
                continue
            if a.get("feed_status") == "held_below_min_offers" or _is_held_unknown_status(a["status"]):
                # Thin market held below the publish minimum: status "unknown (held: <reason>)", never a stock claim.
                # The hold carries its check time but no availability source, so the plain-unknown source rule does not apply.
                assert _held_unknown_ok(a)
                assert "time shown" not in a["note"]
                continue
            assert a["status"] == "unknown" and (a["checked_at"] is None or a.get("source"))
            assert "time shown" not in a["note"]
        else:
            assert "not a guarantee" in a["note"] and a["refresh"].startswith(("automated check", "manual snapshot"))
            assert a["checked_at"] and (a["checked_at"] != r["verified_at"] or a.get("same_capture_as_price"))  # separate timestamp, unless price and stock count come from one capture (J6)
        if r["advertiser"] == "Vast.ai" and a["in_stock"] is not None:
            assert "later" not in a["consistency_note"] and "same snapshot" not in a["consistency_note"]
    rp = [r for r in rates if r["advertiser"] == "RunPod" and "Community" in r["tier"]]
    if not rp:
        require_in_feed(load_feed(), "RunPod")
        rp = [r for r in fresh_rates("RunPod") if "Community" in (r.get("tier") or "")]
    assert rp and all(r["availability"]["status"].startswith("unknown") or r["availability"]["in_stock"] is not None for r in rp)
    def _unknown_note(r):
        n = r["availability"]["note"] or ""
        return ("no stock status" in n or "No availability signal" in n or "unknown, not sold out" in n
                or r["availability"].get("availability_stale"))
    assert any(_unknown_note(r) for r in rp) and all(
        "out of stock" not in r["availability"]["note"].replace("every region is confirmed out of stock", "") for r in rp
    )  # the region-derived rule text names the false condition; it is not a claim


HELD_UNKNOWN_PREFIX = "unknown (held: "


def _is_held_unknown_status(status) -> bool:
    """True only for "unknown (held: <non-empty reason>)"."""
    if not isinstance(status, str) or not status.startswith(HELD_UNKNOWN_PREFIX) or not status.endswith(")"):
        return False
    return bool(status[len(HELD_UNKNOWN_PREFIX):-1].strip())


def _held_unknown_ok(a: dict) -> bool:
    """A held-unknown availability is unknown, never out of stock: in_stock null, held status with a reason, a note."""
    return (a.get("in_stock") is None
            and _is_held_unknown_status(a.get("status"))
            and bool(a.get("note"))
            and "out of stock" not in str(a.get("status")).lower()
            and "sold out" not in str(a.get("status")).lower())


def test_held_below_minimum_offers_is_unknown_never_out_of_stock():
    """A row held below the publish minimum renders "unknown (held: below minimum offers)" with in_stock null,
    and ranking / availability helpers never treat it as out of stock."""
    from datetime import datetime, timezone
    from core import gpu_availability as ga, deals, gpu, golinks, stock_read_state
    now = datetime(2026, 12, 27, 17, 30, 13, tzinfo=timezone.utc)
    src = "https://console.vast.ai/api/v0/bundles/"
    row = {"in_stock": True, "availability_checked_at": "2026-12-27T17:23:05Z",
           "availability_expires_at": "2026-12-27T18:23:05Z", "availability_source": src,
           "feed_status": "held_below_min_offers", "availability_status": "in_stock", "availability_reason": "in_stock"}
    a = ga.stale_guard(ga._scout("Vast.ai", row), now)
    assert a["status"] == "unknown (held: below minimum offers)"
    assert a["in_stock"] is None and a["feed_status"] == "held_below_min_offers"
    assert a["note"] == ga.HELD_NOTE
    assert _held_unknown_ok(a)
    rate = {"advertiser": "Vast.ai", "gpu": "H100 SXM", "tier": "Marketplace on-demand (verified)",
            "availability": a, "availability_status": a.get("availability_status")}
    assert deals.out_of_stock(rate) is False
    assert deals.sold_out_for_rank(rate) is False
    assert gpu.availability_measured(rate) is False  # a hold is not a stock measurement
    assert golinks._is_unavailable_for_rent(rate) is False
    outcome = stock_read_state.stock_read_outcome_fields(rate, now)
    assert outcome["stock_read_outcome"] != stock_read_state.OUT_OF_STOCK


HELD_ROW = {"status": "unknown (held: below minimum offers)", "in_stock": None,
            "checked_at": "2026-12-27T17:23:05Z", "note": "Held: fewer offers than the publish minimum, so no stock claim is shown.",
            "feed_status": "held_below_min_offers"}


def test_held_unknown_invariant_accepts_real_shape_and_other_reasons():
    assert _held_unknown_ok(dict(HELD_ROW))
    assert _held_unknown_ok(dict(HELD_ROW, status="unknown (held: probe error)"))


BAD_HELD_MUTATIONS = [
    {"status": "out_of_stock"},
    {"status": "out of stock when checked"},
    {"status": "unknown (held: )"},
    {"status": "unknown (held:    )"},
    {"status": "unknown (held: below minimum offers"},
    {"status": "unknown"},
    {"status": None},
    {"in_stock": False},
    {"in_stock": True},
    {"note": ""},
    {"note": None},
]


def test_held_unknown_invariant_rejects_bogus_status_or_stock_claim():
    for patch in BAD_HELD_MUTATIONS:
        assert not _held_unknown_ok(dict(HELD_ROW, **patch)), patch
    for status in ("out_of_stock", "unknown (held: )", "unknown (held: below minimum offers", "unknown", None):
        assert not _is_held_unknown_status(status), status


def test_pages_never_say_out_of_stock():
    for p in [ROOT / "gpu" / "price-comparison" / "index.html", *ROOT.glob("gpu/cheapest-*/index.html")]:
        t = p.read_text().lower()
        t2 = t.replace("out of stock when checked", "").replace("not marked out of stock", "")
        assert "out of stock" not in t2 and "statuses from a vendor&#x27;s live stock check can change within minutes" in t.replace("'", "&#x27;")


def test_no_stale_cadence_wording():
    t = (ROOT / "gpu" / "price-comparison" / "index.html").read_text()
    clore_live = any(r["advertiser"] == "Clore.ai" for r in json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())["rates"])
    assert "~4 h" not in t and "same snapshot" not in t and ("manual snapshot" in t or not clore_live)


def test_marketplace_basis_matches_fields():
    import re
    for r in json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())["rates"]:
        if r.get("price_status") != "marketplace":  # listed-price aggregators (Spheron) have no median/offer_count
            continue
        m = re.search(r"(\d+) (?:verified|available) .*median \$([\d.]+)/hr, min \$([\d.]+)/hr", r["basis"])
        assert m, r["basis"]
        assert int(m.group(1)) == r["offer_count"], r["advertiser"]
        assert abs(float(m.group(2)) - r["price_usd"]) < 1e-4 and abs(float(m.group(3)) - r["lowest_offer_usd"]) < 1e-4
        assert r["basis"] == r["evidence"]["quote"]


def test_verda_auth_label_and_false_is_out_of_stock():
    for r in json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())["rates"]:
        a = r["availability"]
        if r["advertiser"].startswith("Verda") and a["in_stock"] is not None:
            assert a["source_label"] == "authenticated vendor API (not publicly reproducible)"
        if a["in_stock"] is False:
            assert a["status"] == "out of stock when checked"
        if a.get("offer_count") == 0:
            assert a["in_stock"] is False


def test_record_level_availability_and_region():
    feed = load_feed()
    new = {}
    for vendor in ("Nova Cloud", "RunC.AI"):
        rs, hs = require_in_feed(feed, vendor)
        rows = rs or fresh_rates(vendor)
        assert rows, vendor
        new[vendor] = rows[0]
    assert set(new) == {"Nova Cloud", "RunC.AI"}
    for r in new.values():
        av = r.get("availability") or {}
        assert r.get("region") or av.get("region")
        assert (r.get("source_url") or (r.get("evidence") or {}).get("source_url") or "").startswith("https://")
        assert av.get("checked_at") or r.get("checked_at") or r.get("verified_at")
        assert av.get("source")  # same source check as the ranked-rate test
    # Rebuild at check time so 48h hold does not hide the static-label / unknown status.
    nova = next(r for r in fresh_rates("Nova Cloud"))
    runc = next(r for r in fresh_rates("RunC.AI"))
    na = nova["availability"]
    assert na["in_stock"] is None and na["basis"] == "vendor_static_label" and "not a capacity check" in na["status"]
    assert runc["availability"]["status"] == "unknown"


def test_new_held_rtx4090_vendors_not_ranked():
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())
    held_rows = feed["held_stale"]
    held = {h["vendor"] for h in held_rows}
    assert {"SimplePod", "Beam"} <= held
    # SDPE-50: the retired aggregator hold must not return. Every offer is ranked or explicitly held.
    assert "Runcrate" not in {h["vendor"] for h in held_rows if h.get("scope") != "record"}
    from tests.feed_presence import assert_runcrate_coverage
    source = json.loads((ROOT / "data/gpu_pricing/runcrate.json").read_text())
    assert_runcrate_coverage(feed, source)
    # A vendor-level hold (including owner_hold) is the whole vendor: none of its rows rank.
    # A record-level hold blocks that gpu/tier only, so a later refresh can hold one RTX 4090 without hiding the vendor.
    vendor_level = {h["vendor"] for h in held_rows if h.get("scope") != "record"}
    assert not vendor_level & {r["advertiser"] for r in feed["rates"]}
    for h in held_rows:
        if h.get("scope") != "record":
            continue
        for rec in h.get("records") or []:
            # Record identity includes vram_gb (Jarvislabs A100 On-demand: 80 GB held, 40 GB ranked on Dec 24).
            assert not any(r["advertiser"] == h["vendor"] and r.get("gpu") == rec.get("gpu") and r.get("tier") == rec.get("tier")
                           and r.get("vram_gb") == rec.get("vram_gb")
                           for r in feed["rates"]), (h["vendor"], rec.get("gpu"), rec.get("tier"), rec.get("vram_gb"))
    assert not {"TensorDock", "Clore.ai"} & {r["advertiser"] for r in feed["rates"] if r["tier_class"] == "on-demand"}


def test_scout_firm_claim_copies_availability_source_and_does_not_invent_one():
    """A firm Scout in_stock/out-of-stock claim must carry availability_source as availability.source
    (record-origin already does this; the firm _scout_base path did not, which broke Civo after import).
    Missing source stays missing; unknown stays unknown."""
    from core import gpu_availability as ga
    src = "https://www.civo.com/ai/h100-gpu"
    row = {
        "in_stock": True,
        "availability_checked_at": "2026-11-11T22:53:00Z",
        "availability_source": src,
        "availability_source_type": "public vendor web page",
        "availability_note": "statusText on the vendor product page: 'In stock'",
    }
    a = ga._scout("Civo", row)
    assert a["in_stock"] is True and a["origin"] == "scout" and a["source"] == src
    out = ga._scout("Civo", dict(row, in_stock=False))
    assert out["in_stock"] is False and out["source"] == src
    nosrc = ga._scout("Civo", {"in_stock": True, "availability_checked_at": "2026-11-11T22:53:00Z"})
    assert nosrc["in_stock"] is True and not nosrc.get("source")
    unknown = ga._scout("Civo", {"in_stock": None})
    assert unknown["in_stock"] is None and unknown["status"] == "unknown" and not unknown.get("source")
