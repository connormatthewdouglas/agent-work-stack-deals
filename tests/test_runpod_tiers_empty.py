"""One vendor's problem must not freeze the feed (Dec 1 rule): an empty RunPod Secure/Community pair list used to raise
IndexError in gpu_pages.write_runpod_tiers (pairs[0]) and fail the whole generate (scout-import / lium-collect, Dec 11-13)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import generate_seo_pages as gen  # noqa: E402
import gpu_pages  # noqa: E402


def _rates():
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    return [dict(r) for r in feed["rates"]]


def _write(tmp_path, monkeypatch, rates):
    monkeypatch.setattr(gpu_pages, "ROOT", tmp_path)
    gpu_pages.write_runpod_tiers(gen, rates)
    return (tmp_path / gpu_pages.RUNPOD_TIERS / "index.html").read_text(encoding="utf-8")


def test_no_runpod_rates_writes_an_honest_no_current_data_page(tmp_path, monkeypatch):
    rates = [r for r in _rates() if r["advertiser"] != "RunPod"]
    assert rates and not any(r["advertiser"] == "RunPod" for r in rates)
    html = _write(tmp_path, monkeypatch, rates)
    assert "No current data" in html or "no current data" in html
    assert "<th>Secure Cloud</th>" not in html and "<th>Saving</th>" not in html  # no price table, empty or stale
    assert "% below Secure Cloud" not in html and "The biggest gap" not in html  # no invented saving


def test_runpod_with_only_one_tier_has_no_pair_and_does_not_crash(tmp_path, monkeypatch):
    rates = [r for r in _rates() if not (r["advertiser"] == "RunPod" and r["tier"] == "On-demand (Community Cloud)")]
    html = _write(tmp_path, monkeypatch, rates)
    assert "no current data" in html.lower()


def test_pairs_still_produce_the_comparison_table(tmp_path, monkeypatch):
    rates = _rates()
    sec = {r["gpu"] for r in rates if r["advertiser"] == "RunPod" and r["tier"] == "On-demand (Secure Cloud)"}
    com = {r["gpu"] for r in rates if r["advertiser"] == "RunPod" and r["tier"] == "On-demand (Community Cloud)"}
    if not (sec & com):
        pytest.skip("the committed feed has no RunPod pair")
    html = _write(tmp_path, monkeypatch, rates)
    assert "<th>Secure Cloud</th>" in html and "<th>Saving</th>" in html and "The biggest gap was the" in html
