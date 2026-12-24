"""P86: read-but-silent vendor rows look distinct, and tables carry a four-state legend."""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import gpu_pages as gp  # noqa: E402


NOW = datetime(2026, 12, 4, 6, 40, 33, tzinfo=timezone.utc)


def _esc(s):
    return escape(str(s or ""), quote=True)


def _gen():
    return SimpleNamespace(esc=_esc, BASE="https://thelanternworks.com",
                           slug_for=lambda deal_id: str(deal_id or "example"))


def _rate(**kw):
    row = {
        "advertiser": "Example Cloud",
        "gpu": "H100 SXM",
        "vram_gb": 80,
        "tier": "On-demand",
        "tier_class": "on-demand",
        "unit": "hour",
        "price_usd": 2.5,
        "hourly_equiv_usd": 2.5,
        "monthly_cost_usd": 250.0,
        "server_price_usd": 2.5,
        "gpu_count": 1,
        "min_gpus": 1,
        "price_status": "listed",
        "source_url": "https://example.invalid/pricing",
        "redeem_url": "https://example.invalid/pricing",
        "affiliate": False,
        "checked_at": "2026-12-03T14:58:58Z",
        "verified_at": "2026-12-03T14:58:58Z",
        "evidence": {"quote": "H100 $2.50/hr", "checked_at": "2026-12-03T14:58:58Z"},
        "availability": {
            "status": "available when checked",
            "in_stock": True,
            "checked_at": "2026-12-03T14:58:58Z",
        },
        "interruptible": False,
        "canonical_model": "H100",
        "form_factor": "SXM",
        "deal_id": "example-h100",
        "billing": "hourly",
        "billing_unit": "hourly",
    }
    row.update(kw)
    return row


def _runc_like():
    """RunC.AI-shaped row: we read the page, the vendor published no stock signal."""
    return _rate(
        advertiser="RunC.AI",
        gpu="RTX 4090",
        vram_gb=24,
        price_usd=0.42,
        hourly_equiv_usd=0.42,
        monthly_cost_usd=42.0,
        server_price_usd=0.42,
        canonical_model="RTX 4090",
        form_factor="not stated",
        source_url="https://www.runc.ai/gpu/rtx-4090/",
        redeem_url="https://www.runc.ai/gpu/rtx-4090/",
        availability={
            "status": "unknown",
            "in_stock": None,
            "checked_at": "2026-10-29T23:14:39Z",
            "source": "https://www.runc.ai/gpu/rtx-4090/",
            "note": "The public page publishes no stock signal and RunC.AI has no no-signup availability API",
            "max_age_hours": 8.0,
            "availability_expires_at": "2026-10-30T07:14:39Z",
            "availability_expires_claim": "checked_at",
        },
    )


def _tr(html: str, needle: str) -> str:
    """The full <tr>...</tr> that contains needle, so legend text cannot satisfy the assert."""
    idx = html.find(needle)
    assert idx != -1, needle
    start = html.rfind("<tr", 0, idx)
    end = html.find("</tr>", idx)
    assert start != -1 and end != -1
    return html[start:end + 5]


def _nova_static(**kw):
    """Nova Cloud RTX 4090: vendor-labelled static page label, unknown availability, last checked 2026-10-29."""
    row = _rate(
        advertiser="Nova Cloud",
        gpu="RTX 4090",
        vram_gb=24,
        price_usd=0.42,
        hourly_equiv_usd=0.42,
        monthly_cost_usd=42.0,
        server_price_usd=0.42,
        canonical_model="RTX 4090",
        form_factor="not stated",
        source_url="https://nova-cloud.ai/pricing",
        redeem_url="https://nova-cloud.ai/pricing",
        availability={
            "status": "vendor-labelled in stock (static page label, not a capacity check)",
            "in_stock": None,
            "basis": "vendor_static_label",
            "checked_at": "2026-10-29T23:15:22Z",
            "source": "https://nova-cloud.ai/pricing",
            "note": "The vendor's own page labels this offer in stock; that label is static page markup, not a live capacity check, so it is treated as unknown availability.",
            "max_age_hours": 8.0,
            "availability_expires_at": "2026-10-30T07:15:22Z",
            "availability_expires_claim": "checked_at",
        },
    )
    row.update(kw)
    return row


def test_stock_row_state_uses_existing_fields_only():
    fresh = _rate()
    silent = _runc_like()
    stale = _rate(
        advertiser="Stale Cloud",
        availability={
            "status": "unknown (stale availability, last checked 2026-12-03 22:03 ET)",
            "in_stock": None,
            "availability_stale": True,
            "checked_at": "2026-12-04T03:03:50Z",
        },
    )
    never = _rate(
        advertiser="Quiet Cloud",
        availability={"status": "unknown", "in_stock": None, "note": "No availability signal"},
    )
    assert gp.stock_row_state(fresh) == gp.STOCK_STATE_FRESH
    assert gp.stock_row_state(silent) == gp.STOCK_STATE_SILENT
    assert gp.stock_row_state(stale) == gp.STOCK_STATE_STALE
    assert gp.stock_row_state(never) == gp.STOCK_STATE_NEVER_READ
    # A no-signal check with an old expiry is still silent, not stale: there was no stock claim.
    assert "stale" not in (silent["availability"].get("status") or "")
    assert not silent["availability"].get("availability_stale")


def test_silent_row_has_class_and_accessible_badge(monkeypatch):
    monkeypatch.setattr(gp, "read_clock", lambda: NOW)
    html = gp._table_one(
        _gen(),
        [_rate(), _runc_like()],
        {gp._key(_rate()): 1825.0, gp._key(_runc_like()): 306.6},
    )
    assert 'class="stock-checked"' in html
    assert 'class="stock-silent"' in html
    runc_tr = _tr(html, "RunC.AI")
    assert 'class="stock-silent"' in runc_tr
    assert "stock-status-badge--silent" in runc_tr
    assert "No stock signal" in runc_tr
    assert "last read 2026-10-29 23:14 UTC" in runc_tr
    assert "published no stock signal" in runc_tr
    assert "stock-checked" not in runc_tr
    assert "no-stock-reading" not in runc_tr
    assert "Never read" not in runc_tr
    assert "Listed and fresh" not in runc_tr


def test_legend_lists_four_real_states_and_links_methodology(monkeypatch):
    monkeypatch.setattr(gp, "read_clock", lambda: NOW)
    html = gp._table_one(
        _gen(),
        [_rate(), _runc_like()],
        {gp._key(_rate()): 1825.0, gp._key(_runc_like()): 306.6},
    )
    from core.gpu_availability import BUILD_HORIZON_MIN
    assert 'class="stock-status-legend"' in html
    assert "Listed and fresh" in html
    assert "Read, nothing published" in html
    assert "we read the vendor page (see last-read date) and it published no stock signal" in html
    assert "Stale" in html
    assert f"within {int(BUILD_HORIZON_MIN)} minutes of expiry" in html
    assert "Never read" in html
    assert "https://thelanternworks.com/methodology/#stock-row-status" in html
    assert "visually separated" in html
    import re
    ids = re.findall(r'id="(stock-status-legend[^"]*)"', html)
    assert len(ids) == 1 and ids[0].startswith("stock-status-legend")


def test_never_read_and_stale_keep_distinct_labels(monkeypatch):
    monkeypatch.setattr(gp, "read_clock", lambda: NOW)
    never = _rate(
        advertiser="Quiet Cloud",
        gpu="H100 PCIe",
        availability={"status": "unknown", "in_stock": None, "note": "No availability signal"},
    )
    stale = _rate(
        advertiser="Stale Cloud",
        gpu="A100 SXM",
        availability={
            "status": "unknown (stale availability, last checked 2026-12-03 22:03 ET)",
            "in_stock": None,
            "availability_stale": True,
            "checked_at": "2026-12-04T03:03:50Z",
        },
    )
    html = gp._table_one(
        _gen(),
        [_rate(), never, stale],
        {gp._key(_rate()): 1825.0, gp._key(never): 1825.0, gp._key(stale): 1825.0},
    )
    assert 'class="no-stock-reading"' in html
    quiet = _tr(html, "Quiet Cloud")
    assert 'class="no-stock-reading"' in quiet
    assert "No stock reading" in quiet
    assert "Never read" in quiet
    assert "stock-status-badge--never-read" in quiet
    assert "stock-status-badge--never_read" not in html
    stale_tr = _tr(html, "Stale Cloud")
    assert 'class="stock-stale"' in stale_tr
    assert "stock-status-badge--stale" in stale_tr
    assert 'aria-label="Stale: last good stock reading is older than the freshness window"' in stale_tr


def test_generated_pages_mark_runc_silent_and_include_legend():
    """Check the ranked state against the page, and check that a held row is absent."""
    import json
    import re
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))
    active = [r for r in feed["rates"] if r["advertiser"] == "RunC.AI" and r["gpu"] == "RTX 4090"]
    held = [h for h in feed["held_stale"] if h["vendor"] == "RunC.AI" and h["reason"]
            and any(r["gpu"] == "RTX 4090" for r in h["records"])]
    assert active or held, "RunC.AI 4090 disappeared without a documented hold"
    pages = [
        ROOT / "gpu" / "rtx-4090-rental-price" / "index.html",
        ROOT / "reports" / "vendors" / "runc-ai" / "index.html",
    ]
    assert pages[0].is_file()
    found = False
    for path in pages:
        if not path.exists():
            continue
        html = path.read_text(encoding="utf-8")
        price_rows = [tr for tr in re.findall(r'<tr class="(?:stock-checked|stock-silent|stock-stale|no-stock-reading)".*?</tr>', html, re.S)
                      if ("RunC.AI" in tr or "runc.ai/" in tr) and (path == pages[0] or "4090" in tr)]
        if not active:
            assert not price_rows, (path, "held RunC.AI rate leaked into a stock table")
            continue
        assert price_rows, path
        found = True
        states = {gp.stock_row_state(r) for r in active}
        for state in states:
            assert any(f'class="{gp._STOCK_ROW_CLASSES[state]}"' in tr for tr in price_rows), (path, state)
        if gp.STOCK_STATE_SILENT not in states:
            assert not any('class="stock-silent"' in tr for tr in price_rows), path
            continue
        assert "stock-silent" in html, path
        assert "No stock signal" in html, path
        assert "stock-status-legend" in html, path
        assert "Listed and fresh" in html, path
        assert "Read, nothing published" in html, path
        assert "/methodology/#stock-row-status" in html, path
        # The data row itself is silent, not stock-checked (ignore CSS in <style>).
        assert '<tr class="stock-silent">' in html, path
        # Prefer the price-row <tr>, not the page title: find a silent row that names RunC or its URL.
        silent_rows = [s for s in html.split("<tr") if 'class="stock-silent"' in s and ("RunC.AI" in s or "runc.ai" in s)]
        assert silent_rows, path
        runc_tr = "<tr" + silent_rows[0].split("</tr>", 1)[0] + "</tr>"
        assert "stock-status-badge--silent" in runc_tr, path
        assert "No stock signal" in runc_tr, path
        assert "last read " in runc_tr, path
        ids = re.findall(r'id="(stock-status-legend[^"]*)"', html)
        assert ids and len(ids) == len(set(ids)), (path, ids)
        if "Nova Cloud" in html:
            nova_rows = [s for s in html.split("<tr") if "Nova Cloud" in s and 'class="stock-silent"' in s]
            assert nova_rows, path
            nova_tr = "<tr" + nova_rows[0].split("</tr>", 1)[0] + "</tr>"
            assert "stock-status-badge--silent" in nova_tr, path
            assert "No stock signal" in nova_tr, path
            assert 'class="stock-checked"' not in nova_tr, path
    assert found == bool(active), "generated price rows must track RunC.AI eligibility"


def test_vendor_labelled_unknown_row_is_silent_with_badge(monkeypatch):
    """B1: Nova Cloud RTX 4090 static label + unknown availability is silent, not listed-and-fresh."""
    monkeypatch.setattr(gp, "read_clock", lambda: NOW)
    nova = _nova_static()
    assert gp.stock_row_state(nova) == gp.STOCK_STATE_SILENT
    html = gp._table_one(_gen(), [_rate(), nova], {gp._key(_rate()): 1825.0, gp._key(nova): 306.6})
    nova_tr = _tr(html, "Nova Cloud")
    assert 'class="stock-silent"' in nova_tr
    assert "stock-status-badge--silent" in nova_tr
    assert "No stock signal" in nova_tr
    assert "last read 2026-10-29 23:15 UTC" in nova_tr
    assert "stock-checked" not in nova_tr
    assert "Listed and fresh" not in nova_tr


def test_no_vendor_labelled_feed_row_is_classified_fresh():
    """No vendor-labelled static row in the live feed gets a false fresh treatment."""
    import json
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    labelled = []
    for r in feed.get("rates") or []:
        a = r.get("availability") or {}
        st = str(a.get("status") or "")
        if a.get("basis") == "vendor_static_label" or st.startswith("vendor-labelled"):
            labelled.append(r)
            assert gp.stock_row_state(r) != gp.STOCK_STATE_FRESH, (r.get("advertiser"), r.get("gpu"), a)
            if a.get("checked_at") or a.get("stock_read_at"):
                assert gp.stock_row_state(r) == gp.STOCK_STATE_SILENT, (r.get("advertiser"), r.get("gpu"))
    # The known Nova Cloud case must be in the current feed for this check to have bite.
    assert any(r.get("advertiser") == "Nova Cloud" for r in labelled)


def test_legend_ids_are_unique_when_two_tables_share_a_page():
    html = (
        gp.no_stock_note_html([_rate()], "https://thelanternworks.com")
        + gp.no_stock_note_html([_runc_like()], "https://thelanternworks.com")
    )
    import re
    ids = re.findall(r'id="(stock-status-legend[^"]*)"', html)
    assert len(ids) == 2 and len(set(ids)) == 2
    assert all(i.startswith("stock-status-legend") for i in ids)


def test_methodology_documents_the_four_states():
    page = ROOT / "methodology" / "index.html"
    src = (ROOT / "scripts" / "methodology_page.py").read_text(encoding="utf-8")
    assert 'id="stock-row-status"' in src
    assert "Read, nothing published" in src
    assert "Never read" in src
    assert "Frosty" not in src
    if page.exists():
        s = page.read_text(encoding="utf-8")
        assert 'id="stock-row-status"' in s
        assert "RunC.AI" in s
        assert "availability_stale" in s
        assert "last-read date" in s
        assert "BUILD_HORIZON_MIN" in (ROOT / "scripts" / "methodology_page.py").read_text(encoding="utf-8")
        assert "Frosty" not in s


def test_generated_pages_distinguish_an_expired_price_from_a_dropped_row(tmp_path, monkeypatch):
    import json
    import pytest
    pages = tmp_path / "gpu/rtx-4090-rental-price"
    pages.mkdir(parents=True)
    page = pages / "index.html"
    page.write_text("<table></table>")
    target = tmp_path / "api/v1/gpu-prices.json"
    target.parent.mkdir(parents=True)
    held = dict(vendor="RunC.AI", reason="stale price (2 days old)", records=[dict(gpu="RTX 4090")])
    target.write_text(json.dumps(dict(rates=[], held_stale=[held])))
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    test_generated_pages_mark_runc_silent_and_include_legend()
    page.write_text('<tr class="stock-silent"><td>RunC.AI</td></tr>')
    with pytest.raises(AssertionError, match="leaked"):
        test_generated_pages_mark_runc_silent_and_include_legend()
    target.write_text(json.dumps(dict(rates=[], held_stale=[])))
    with pytest.raises(AssertionError, match="disappeared"):
        test_generated_pages_mark_runc_silent_and_include_legend()
