"""No current hourly rate must not crash the generate (scout-import 2026-12-24 10:30 UTC).

When every price had aged past its hold, gpu_pages._today_rates([]) raised
ValueError: max() iterable argument is empty, and generate_seo_pages failed before the feed integrity gate could
report the row-count collapse. The three comparison pages now publish an honest no-current-data page: no price
table, no invented date. With current hourly rates present, the pages are unchanged.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import generate_seo_pages as gen  # noqa: E402
import gpu_pages  # noqa: E402

PAGES = [
    ("write_h100_vs", gpu_pages.H100_VS),
    ("write_per_vram", gpu_pages.PER_VRAM),
    ("write_runpod_tiers", gpu_pages.RUNPOD_TIERS),
]


def _rates():
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    return [dict(r) for r in feed["rates"]]


def test_today_rates_returns_no_day_when_no_hourly_rate_is_current():
    assert gpu_pages._today_rates([]) == (None, [])
    monthly = [dict(r, unit="month") for r in _rates()]
    assert gpu_pages._today_rates(monthly) == (None, [])


def test_today_rates_unchanged_when_hourly_rates_exist():
    rates = _rates()
    hourly = [r for r in rates if r["unit"] == "hour"]
    assert hourly
    day, rs = gpu_pages._today_rates(rates)
    assert rs == hourly and day == max((r["verified_at"] or "")[:10] for r in hourly)


def test_no_current_hourly_rate_writes_honest_no_current_data_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(gpu_pages, "ROOT", tmp_path)
    for fn, path in PAGES:
        assert getattr(gpu_pages, fn)(gen, []) == path
        html = (tmp_path / path / "index.html").read_text(encoding="utf-8")
        assert "No current data" in html
        assert "Prices checked through" not in html  # no date presented as a check date
        assert "<tbody>" not in html and "<table" not in html  # no price table, empty or stale
        assert "/hr" not in html and "$" not in html.split("<body", 1)[-1].split("<h2>More</h2>")[0]


def test_comparison_pages_still_render_tables_with_current_rates(tmp_path, monkeypatch):
    monkeypatch.setattr(gpu_pages, "ROOT", tmp_path)
    rates = _rates()
    for fn, path in PAGES:
        getattr(gpu_pages, fn)(gen, rates)
        html = (tmp_path / path / "index.html").read_text(encoding="utf-8")
        assert "Prices checked through" in html
