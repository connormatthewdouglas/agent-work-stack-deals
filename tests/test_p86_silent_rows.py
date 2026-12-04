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
    assert "stock-status-badge--silent" in html
    assert "No stock signal" in html
    assert 'aria-label="Read, but the vendor published no stock information"' in html
    # Not colour-only and not mis-labelled as a stock-checked or never-read row.
    runc_tr = html.split("RunC.AI", 1)[0].rsplit("<tr", 1)[-1]
    assert "stock-silent" in runc_tr
    assert "stock-checked" not in runc_tr
    assert "no-stock-reading" not in runc_tr
    assert "Never read" not in runc_tr.split("</tr>", 1)[0]


def test_legend_lists_four_real_states_and_links_methodology(monkeypatch):
    monkeypatch.setattr(gp, "read_clock", lambda: NOW)
    html = gp._table_one(
        _gen(),
        [_rate(), _runc_like()],
        {gp._key(_rate()): 1825.0, gp._key(_runc_like()): 306.6},
    )
    assert 'class="stock-status-legend"' in html
    assert "Listed and fresh" in html
    assert "Read, nothing published" in html
    assert "Stale" in html
    assert "Never read" in html
    assert "https://thelanternworks.com/methodology/#stock-row-status" in html
    assert "visually separated" in html
    assert html.count('id="stock-status-legend"') == 1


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
    assert "No stock reading" in html
    assert "Never read" in html
    assert 'class="stock-stale"' in html
    assert "stock-status-badge--stale" in html
    assert 'aria-label="Stale: last good stock reading is older than the freshness window"' in html
    quiet = html.split("Quiet Cloud", 1)[1].split("</tr>", 1)[0]
    assert "no-stock-reading" in html.split("Quiet Cloud", 1)[0].rsplit("<tr", 1)[-1]
    assert "never read" in quiet.lower() or "No stock reading" in quiet


def test_generated_pages_mark_runc_silent_and_include_legend():
    """After regen, live pages that list RunC.AI use the silent class, badge, and legend."""
    pages = [
        ROOT / "gpu" / "rtx-4090-rental-price" / "index.html",
        ROOT / "reports" / "vendors" / "runc-ai" / "index.html",
    ]
    found = False
    for path in pages:
        if not path.exists():
            continue
        html = path.read_text(encoding="utf-8")
        if "RunC.AI" not in html:
            continue
        found = True
        assert "stock-silent" in html, path
        assert "No stock signal" in html, path
        assert "stock-status-legend" in html, path
        assert "Listed and fresh" in html, path
        assert "Read, nothing published" in html, path
        assert "/methodology/#stock-row-status" in html, path
        # The data row itself is silent, not stock-checked (ignore CSS in <style>).
        assert '<tr class="stock-silent">' in html, path
        # A RunC.AI vendor-report row, or a rental-page vendor cell, carries the badge.
        assert "stock-status-badge--silent" in html, path
    assert found, "expected generated RunC.AI pages after regen"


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
        assert "Frosty" not in s
