import pytest
import copy, json
from pathlib import Path
from core import deals as core
from core.referrals import REFERRALS, REFERRAL_LABEL
from tests.feed_presence import require_in_feed


@pytest.fixture(autouse=True)
def _pin_committed_feed_clock(pin_committed_feed_clock):
    """Judge the committed feed at its feed_updated_at, not the wall clock."""
    return pin_committed_feed_clock


ROOT = Path(__file__).resolve().parents[1]
FEED = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())


def test_referral_label_on_every_code_carrying_row():
    from core.referrals import has_ref_code
    for r in FEED["rates"]:
        if r["advertiser"] in REFERRALS:
            assert r["referral_url"] == REFERRALS[r["advertiser"]] and r["referral_label"] == REFERRAL_LABEL
        if r.get("affiliate") or has_ref_code(r.get("redeem_url")) or has_ref_code(r.get("referral_url")):
            assert r.get("referral_label") == REFERRAL_LABEL, (r["advertiser"], r.get("redeem_url"))
        if r["advertiser"] == "Lambda":
            assert "referral_url" not in r and "referral_label" not in r, r["advertiser"]
    # The committed feed follows the live data/owner_hold.json: every listed vendor is held, none is ranked.
    from core.owner_hold import hold_names, is_held
    live = hold_names()
    owners = {h["vendor"] for h in FEED["held_stale"] if h.get("reason") == "owner_hold"}
    assert all(any(is_held(v, [n]) for v in owners) for n in live) and all(is_held(v, live) for v in owners)
    assert not any(is_held(r["advertiser"], live) for r in FEED["rates"])
    labelled = {r["advertiser"] for r in FEED["rates"] if r.get("referral_label")}
    # Clore.ai is in this lock only while it still has a published (not held) rate.
    # After 2026-11-16 the remaining Clore marketplace rows were auto-held (> 7 day
    # manual snapshot); a held vendor must not be required to appear as a current rate.
    required = {"Vast.ai", "Ucartz", "RunPod", "Thunder Compute"}
    if any(r["advertiser"] == "Clore.ai" for r in FEED["rates"]):
        required.add("Clore.ai")
    # Novita AI is in this lock only while it still has a published (not held) rate.
    # Official refresh on 2026-11-26T16:14:23Z could not re-cite $0.67: the product
    # page is a client-rendered shell with no $ figures in visible HTML.
    if any(r["advertiser"] == "Novita AI" for r in FEED["rates"]):
        required.add("Novita AI")
    # Referral labels apply only to currently ranked rows. Vendors in the lock
    # must still appear in rates or held_stale (never silently dropped).
    for v in required:
        require_in_feed(FEED, v)
    ranked_required = {v for v in required if any(r["advertiser"] == v for r in FEED["rates"])}
    assert ranked_required <= labelled
    # 99Stack's /a/<uuid> referral drops the token on redirect. The product-page link stays
    # the vendor page (no referral token). Official refresh on 2026-11-26 uniquely re-cited
    # the H100 line "G4-gpu-h100-240m-12c 4800 GiB 240 GB 12 vCPUs 50 TB $2.8767 /hr $2 100 /mo"
    # on https://www.99stack.com/products/nvme-vps-gpu-nvidia-h100, so the auto-hold is released
    # and the row is a live ranked rate. The hold remains correct whenever that figure is not
    # uniquely listed; the row must not appear in both rates and held_stale.
    PRODUCT_99 = "https://www.99stack.com/products/nvme-vps-gpu-nvidia-h100"
    QUOTE_99 = "G4-gpu-h100-240m-12c 4800 GiB 240 GB 12 vCPUs 50 TB $2.8767 /hr $2 100 /mo"
    rows_99 = [r for r in FEED["rates"] if r["advertiser"] == "99Stack Cloud"]
    held_99 = [h for h in FEED["held_stale"] if h.get("vendor") == "99Stack Cloud"]
    rows_99_h100 = [r for r in rows_99 if r["gpu"] == "H100"]
    held_99_h100 = [x for h in held_99 for x in h.get("records") or [] if x.get("gpu") == "H100"]
    assert not (rows_99_h100 and held_99_h100)
    for r99 in rows_99:
        assert "/a/" not in (r99.get("redeem_url") or "") + (r99.get("referral_url") or "")
        assert "referral_url" not in r99 and "referral_label" not in r99
    if rows_99_h100:
        assert len(rows_99_h100) == 1
        r99 = rows_99_h100[0]
        assert r99["gpu"] == "H100" and r99["tier"] == "On-demand"
        assert r99["hourly_equiv_usd"] == 2.8767
        assert r99.get("basis") == QUOTE_99 or (r99.get("evidence") or {}).get("quote") == QUOTE_99
        assert r99["source_url"] == PRODUCT_99
        assert r99.get("redeem_url") == PRODUCT_99
    else:
        assert held_99
        rec = held_99[0]["records"][0]
        assert rec["hourly_usd"] == 2.8767
        assert rec.get("quote") == QUOTE_99 or QUOTE_99 in (rec.get("quote") or "")
        reasons = " ".join(str(h.get("reason") or "") for h in held_99)
        # Unique-cite hold or generate-time 48h age hold: both are recorded reasons, not a drop.
        assert ("Cited price $2.8767 is no longer uniquely listed" in reasons) or ("stale price" in reasons)
    # Novita product page https://novita.ai/gpu-instance/gpu/rtx-4090 (robots Allow).
    # Official Fetcher 2026-11-26T16:14:23Z: 200, but visible HTML has no $ price figures
    # (client-rendered), so the $0.67 On-demand row is auto-held until a unique listed
    # price can be re-cited. The row must not appear in both rates and held_stale.
    PRODUCT_NV = "https://novita.ai/gpu-instance/gpu/rtx-4090"
    QUOTE_NV = "RTX 4090 On-Demand The specific price is subject to the computing power market. $0.67/GPU/hr"
    rows_nv = [r for r in FEED["rates"] if r["advertiser"] == "Novita AI"]
    held_nv = [h for h in FEED["held_stale"] if h.get("vendor") == "Novita AI"]
    assert not (rows_nv and held_nv)
    if rows_nv:
        assert len(rows_nv) == 1
        rnv = rows_nv[0]
        assert rnv["gpu"] == "RTX 4090" and rnv["tier"] == "On-demand"
        assert rnv["hourly_equiv_usd"] == 0.67
        assert rnv.get("basis") == QUOTE_NV or (rnv.get("evidence") or {}).get("quote") == QUOTE_NV
        assert rnv["source_url"] == PRODUCT_NV
        assert rnv.get("referral_url") == REFERRALS["Novita AI"] and rnv.get("referral_label") == REFERRAL_LABEL
    elif held_nv:
        assert len(held_nv) == 1
        rec = held_nv[0]["records"][0]
        assert held_nv[0]["deal_id"] == "deal-novita-001"
        assert held_nv[0]["source_url"] == PRODUCT_NV
        assert rec["hourly_usd"] == 0.67
        assert rec["quote"] == QUOTE_NV
        assert held_nv[0]["reason"].startswith("Cited price $0.67 is no longer uniquely listed")
        assert "no $ price figures in visible page text" in held_nv[0]["reason"]


def test_codes_are_never_stripped():
    for r in FEED["rates"]:
        if r.get("referral_url") and r["advertiser"] not in REFERRALS:
            assert r["referral_url"] == r["redeem_url"]


def test_has_ref_code_detects_common_params():
    from core.referrals import has_ref_code
    for u in ("https://x.com/?ref=a", "https://x.com/?ref_id=1", "https://x.com/aff.php?aff=5", "https://x.com/a/abc", "https://x.com/?via=lw", "https://x.com/?fpr=lw"):
        assert has_ref_code(u), u
    assert not has_ref_code("https://lambda.ai/pricing")
    assert not has_ref_code("https://lambda.com/pricing")


def test_additive_currency_fields():
    for r in FEED["rates"]:
        assert r["quote_currency"] == "USD" and "fx_date" in r and r["last_verified"] == r["verified_at"]


def _order(data, gpu):
    return [x["rate_id"] for x in core.compare_gpu_prices(data, gpu, limit=25)["results"]]


def test_referral_never_changes_order():
    for gpu in ("H100", "A100", "RTX 4090"):
        base = _order(FEED, gpu)
        stripped = copy.deepcopy(FEED)
        for r in stripped["rates"]:
            r.pop("referral_url", None); r.pop("referral_label", None)
        assert _order(stripped, gpu) == base
        everyone = copy.deepcopy(FEED)
        for r in everyone["rates"]:
            r["referral_url"] = "https://example.com/?ref=x"; r["referral_label"] = REFERRAL_LABEL
        assert _order(everyone, gpu) == base


def test_brief_output_keeps_new_fields(monkeypatch):
    from mcp_server import server
    monkeypatch.setattr(server, "gpu_loader", core.GpuPricesLoader(file=str(ROOT / "api/v1/gpu-prices.json")))
    out = server.compare_gpu_prices("H100", limit=25)
    assert out["mode"] == "brief"
    rows = out["results"]
    assert rows and all(r["quote_currency"] == "USD" and "last_verified" in r and "fx_date" in r for r in rows)
    for r in rows:
        if r["advertiser"] in REFERRALS:
            assert r["referral_url"] == REFERRALS[r["advertiser"]] and r["referral_label"] == REFERRAL_LABEL
    full = server.compare_gpu_prices("H100", limit=25, mode="full")["results"]
    for r in full:
        if r.get("redeem_url") and r.get("affiliate"):
            assert r.get("referral_label") == REFERRAL_LABEL, r["advertiser"]


def test_site_tables_label_every_code_carrying_gpu_row():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    t = (root / "gpu/rtx-4090-rental-price/index.html").read_text()
    for row in re.findall(r"<tr>.*?</tr>", t, re.S):
        if "Vast.ai" in row and "Link" in row:
            assert "Referral link" in row
