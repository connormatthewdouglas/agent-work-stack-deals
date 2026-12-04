"""P90: never-read availability cells say 'not checked', not an empty or em-dash cell."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import gpu_pages as gp  # noqa: E402


class _G:
    @staticmethod
    def esc(s, quote=False):
        return str(s)


def test_never_read_avail_cell_says_not_checked():
    row = {"advertiser": "ExampleCo", "availability": {"in_stock": None, "status": "unknown"}}
    assert gp.stock_row_state(row) == gp.STOCK_STATE_NEVER_READ
    cell = gp._avail_cell(_G, row)
    assert cell == "not checked"
    assert "—" not in cell
    assert cell.strip() != ""


def test_table_row_keeps_p86_never_read_class_and_badge():
    row = {
        "advertiser": "ExampleCo",
        "gpu": "H100",
        "tier": "On-demand",
        "hourly_equiv_usd": 2.0,
        "availability": {"in_stock": None, "status": "unknown"},
        "verified_at": "2026-12-04T19:30:07Z",
        "source_url": "https://example.com",
    }
    # Badge and class stay P86; the visible cell text is the P90 phrase.
    assert gp.row_stock_class(row) == "no-stock-reading"
    badge = gp.stock_status_badge_html(row)
    assert "Never read" in badge
    assert "stock-status-badge--never-read" in badge
    cell = gp._avail_cell(_G, row)
    assert "not checked" in cell


def test_silent_and_stale_cells_are_not_replaced_with_not_checked():
    silent = {
        "advertiser": "ExampleCo",
        "availability": {
            "in_stock": None,
            "status": "unknown",
            "checked_at": "2026-12-04T18:00:00Z",
            "stock_read_at": "2026-12-04T18:00:00Z",
        },
    }
    stale = {
        "advertiser": "ExampleCo",
        "availability": {
            "in_stock": True,
            "status": "unknown (stale availability, last checked 1:00 AM ET)",
            "availability_stale": True,
            "checked_at": "2026-12-03T20:00:00Z",
        },
    }
    assert gp.stock_row_state(silent) == gp.STOCK_STATE_SILENT
    assert "not checked" not in gp._avail_cell(_G, silent)
    assert "unknown (no signal)" in gp._avail_cell(_G, silent)
    assert gp.stock_row_state(stale) == gp.STOCK_STATE_STALE
    assert "not checked" not in gp._avail_cell(_G, stale)
    assert "stale availability" in gp._avail_cell(_G, stale)


def test_generated_gpu_pages_use_not_checked_not_bare_emdash():
    """After regen, never-read cells on /gpu/ rate tables are explicit."""
    pages = list((ROOT / "gpu").rglob("index.html"))
    assert pages
    found = 0
    leftover = []
    for path in pages:
        text = path.read_text(encoding="utf-8")
        if 'data-label="Availability"' not in text:
            continue
        if "not checked" in text:
            found += 1
        if "— never read" in text:
            leftover.append(str(path.relative_to(ROOT)))
    assert found >= 1
    assert leftover == []
