"""Offline unit tests for Vast.ai per-GPU querying and per-num_gpus allocation grouping (SDPE-62).
Run: cd scout && python3 test_vast_pergpu.py"""
import json, os, urllib.parse
import collect_v2 as c, wider_gpu as w

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "vast_bundles_20261224.json")


def _load_fixture():
    return json.load(open(FIXTURE))


def test_vast_rows_allocation_and_holds():
    fx = _load_fixture()
    by_gpu = {gn: (w._vast_url(gn), offs) for gn, offs in fx["by_gpu"].items()}
    rows = w.vast_rows(by_gpu, "2026-12-24T11:15:00Z", min_machines=5)
    idx = {(r["gpu_model"], r["gpu_count"]): r for r in rows}

    # Publishable 1x rows carry gpu_count=1, min_gpus=1, lowest_offer_usd, bare tier
    b1 = idx[("B200", 1)]
    assert b1["tier"] == "Marketplace on-demand (verified)"
    assert b1["vram_gb"] == 180 and b1["price_usd_hr"] == 8.2 and b1["lowest_offer_usd"] == 7.8
    assert b1["min_gpus"] == 1 and "whole_server_only" not in b1 and "server_price_usd_hr" not in b1
    assert b1["feed_status"] is None and b1["offer_count"] == 5 and b1["distinct_machines"] == 5
    assert b1["source_url"] == "https://vast.ai/pricing" and b1["in_stock"] is None

    # Publishable multi-GPU rows carry explicit Nx tier, gpu_count=min_gpus=N, whole_server_only, server_price_usd_hr
    b2 = idx[("B200", 2)]
    assert b2["tier"] == "Marketplace on-demand (verified, 2x GPU)"
    assert b2["gpu_count"] == 2 and b2["min_gpus"] == 2 and b2["whole_server_only"] is True
    assert b2["price_usd_hr"] == 8.05 and b2["lowest_offer_usd"] == 7.6 and b2["server_price_usd_hr"] == 16.1
    assert b2["feed_status"] is None

    b4 = idx[("B200", 4)]
    assert b4["tier"] == "Marketplace on-demand (verified, 4x GPU)"
    assert b4["price_usd_hr"] == 7.9 and b4["server_price_usd_hr"] == 31.6

    # Held multi-GPU row (B200 8x: 3 machines < 5) blanks price, lowest_offer_usd, server_price_usd_hr
    b8 = idx[("B200", 8)]
    assert b8["feed_status"] == "held_below_min_offers" and b8["feed_min_offers"] == 5
    assert b8["price_usd_hr"] is None and b8["price_basis"] is None
    assert "lowest_offer_usd" not in b8 and "server_price_usd_hr" not in b8
    assert b8["gpu_count"] == 8 and b8["min_gpus"] == 8 and b8["whole_server_only"] is True

    # Invalid offers on A40 were rejected (only 6 valid 1x offers remain)
    a1 = idx[("A40", 1)]
    assert a1["offer_count"] == 6 and a1["distinct_machines"] == 6 and a1["vram_gb"] == 48
    assert a1["price_usd_hr"] == 0.51 and a1["lowest_offer_usd"] == 0.42
    assert "45GB (3 offers)" in a1["vram_note"]
    assert idx[("A40", 2)]["feed_status"] == "held_below_min_offers"

    # B300 preserves vendor VRAM (269GB) with official spec note
    b3 = idx[("B300", 1)]
    assert b3["vram_gb"] == 269 and "official spec 288GB" in b3["vram_note"] and b3["price_usd_hr"] == 9.9

    # Newly added Blackwell PRO GPUs (already in FAMILY_SCOPE / OFFICIAL_VRAM)
    assert idx[("RTX PRO 5000", 1)]["price_usd_hr"] == 0.67 and idx[("RTX PRO 5000", 1)]["vram_gb"] == 48
    assert idx[("RTX PRO 5000", 2)]["server_price_usd_hr"] == 1.48
    assert idx[("RTX PRO 4000", 1)]["price_usd_hr"] == 0.29 and idx[("RTX PRO 4000", 1)]["vram_gb"] == 24

    # Thin-market holds: duplicate machine_id (RTX 6000 Ada) and missing machine_id (L4)
    ada = idx[("RTX 6000 Ada", 1)]
    assert ada["feed_status"] == "held_below_min_offers" and ada["offer_count"] == 6 and ada["distinct_machines"] == 3
    assert ada["price_usd_hr"] is None and "lowest_offer_usd" not in ada

    l4 = idx[("L4", 1)]
    assert l4["feed_status"] == "held_below_min_offers" and l4["distinct_machines"] == 3
    assert "4 offers without machine_id, not counted" in l4["availability_note"]


def test_vast_queries_each_gpu_individually():
    fx = _load_fixture()
    seen_urls = []
    old_get = c.get
    def fake_get(url, data=None):
        seen_urls.append(url)
        q = json.loads(urllib.parse.unquote(url.split("?q=", 1)[1]))
        assert "eq" in q["gpu_name"] and "in" not in q["gpu_name"], f"expected per-GPU eq query, got {q}"
        gn = q["gpu_name"]["eq"]
        return {"offers": fx["by_gpu"].get(gn, [])}
    c.get = fake_get
    try:
        rows = w.vast(min_machines=5)
    finally:
        c.get = old_get
    assert len(seen_urls) == len(w.VAST_NEW)
    pub = [r for r in rows if r["price_usd_hr"] is not None and not r.get("feed_status")]
    held = [r for r in rows if r.get("feed_status") == "held_below_min_offers"]
    assert len(pub) == 8 and len(held) == 4


def test_vast_api_error_propagates_never_silently_partial():
    old_get = c.get
    calls = [0]
    def boom(url, data=None):
        calls[0] += 1
        if calls[0] == 3:
            raise RuntimeError("HTTP 503")
        return {"offers": []}
    c.get = boom
    try:
        try:
            w.vast(min_machines=5)
            raise AssertionError("expected RuntimeError to propagate")
        except RuntimeError as ex:
            assert "503" in str(ex)
    finally:
        c.get = old_get


if __name__ == "__main__":
    test_vast_rows_allocation_and_holds()
    test_vast_queries_each_gpu_individually()
    test_vast_api_error_propagates_never_silently_partial()
    print("test_vast_pergpu OK")
