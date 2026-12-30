"""P83 follow-up nits (Gauge): rekey copy must mention a rate change; get_price_changes summary names resize/rekey."""
from __future__ import annotations

import html
import sys
from pathlib import Path


from core.deals import price_changes

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import spec_pages  # noqa: E402


class _Gen:
    esc = staticmethod(html.escape)


def test_change_text_rekey_same_price():
    k = "Lium|B200|Marketplace secure node|192|8"
    row = {
        "vendor": "Lium", "gpu": "B200", "tier": "Marketplace secure node",
        "change": "rekey", "change_kind": "rekey", "pct": None,
        "old_hourly_usd": 6.00, "new_hourly_usd": 6.00, "key": k,
        "previous_key": "Lium|B200|old-key|192|8", "gpu_count": 8,
    }
    assert spec_pages.change_text(_Gen, {k: row}, k, "2026-12-03") == (
        "re-keyed (same offer, new series key; rate and size unchanged)"
    )


def test_change_text_rekey_priced_mentions_rate():
    """A priced rekey (B200 6.00 -> 6.45) must not claim the rate is unchanged."""
    k = "Lium|B200|Marketplace secure node|192|8"
    row = {
        "vendor": "Lium", "gpu": "B200", "tier": "Marketplace secure node",
        "change": "rekey", "change_kind": "rekey", "pct": None,
        "old_hourly_usd": 6.00, "new_hourly_usd": 6.45, "key": k,
        "previous_key": "Lium|B200|old-key|192|8", "gpu_count": 8,
    }
    text = spec_pages.change_text(_Gen, {k: row}, k, "2026-12-03")
    assert "rate and size unchanged" not in text
    assert "re-keyed" in text and "size unchanged" in text
    assert "$6.00" in text and "$6.45" in text
    assert "not classified as a price move" in text


def test_get_price_changes_summary_names_resize_and_rekey():
    latest = {
        "date": "2026-12-04", "previous_date": "2026-12-03",
        "changes": [
            {"vendor": "A", "gpu": "H100", "tier": "t", "change": "down",
             "old_hourly_usd": 3.0, "new_hourly_usd": 2.7, "pct": -10.0,
             "source_url": "https://a.example/p", "verified_at": "2026-12-04T10:00:00+00:00"},
            {"vendor": "B", "gpu": "H200", "tier": "t", "change": "resize", "change_kind": "resize",
             "old_hourly_usd": 4.0, "new_hourly_usd": 4.0, "pct": None,
             "previous_gpu_count": 8, "gpu_count": 4,
             "source_url": "https://b.example/p", "verified_at": "2026-12-04T10:01:00+00:00"},
            {"vendor": "C", "gpu": "B200", "tier": "t", "change": "rekey", "change_kind": "rekey",
             "old_hourly_usd": 6.00, "new_hourly_usd": 6.45, "pct": None,
             "source_url": "https://c.example/p", "verified_at": "2026-12-04T10:02:00+00:00"},
        ],
    }
    r = price_changes(latest, None)
    assert r["total"] == 3
    assert (r["price_drops"], r["price_rises"], r["resizes"], r["rekeys"]) == (1, 0, 1, 1)
    assert "1 resized" in r["summary"]
    assert "1 re-keyed" in r["summary"]
    assert "1 unknown or unclassified" in r["summary"]
    # Resize/rekey are in the total but are not up/down price moves.
    assert r["summary"].count("resized") == 1 and r["summary"].count("re-keyed") == 1


def test_get_price_changes_summary_omits_zero_resize_rekey():
    latest = {
        "date": "2026-12-04", "previous_date": "2026-12-03",
        "changes": [
            {"vendor": "A", "gpu": "H100", "tier": "t", "change": "up",
             "old_hourly_usd": 2.0, "new_hourly_usd": 2.2, "pct": 10.0,
             "source_url": "https://a.example/p", "verified_at": "2026-12-04T10:00:00+00:00"},
        ],
    }
    r = price_changes(latest, None)
    assert r["resizes"] == 0 and r["rekeys"] == 0
    assert "resized" not in r["summary"] and "re-keyed" not in r["summary"]
