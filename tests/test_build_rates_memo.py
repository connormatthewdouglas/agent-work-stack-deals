"""CI speed (Dec 15 2026): core.gpu.build_rates memoizes its default call on a content fingerprint of its inputs.

The memo must never change a result: a cached answer equals a fresh build, a changed input file or LW_* env
rebuilds, a caller mutating its result cannot leak into the next call, and explicit vendor_docs/now bypass it.
"""
import copy
import json
import shutil
from pathlib import Path

import pytest

from core import gpu

ROOT = Path(__file__).resolve().parents[1]
FEED = json.loads((ROOT / "deals.json").read_text(encoding="utf-8"))
DEALS = FEED["deals"] if isinstance(FEED, dict) else FEED


@pytest.fixture
def fresh_cache():
    gpu._BUILD_RATES_CACHE.clear()
    yield
    gpu._BUILD_RATES_CACHE.clear()


def test_cached_result_equals_fresh_build(fresh_cache):
    first = gpu.build_rates(DEALS)
    assert len(gpu._BUILD_RATES_CACHE) == 1
    second = gpu.build_rates(DEALS)
    assert second == first == gpu._build_rates_uncached(DEALS)


def test_caller_mutation_does_not_leak_into_later_calls(fresh_cache):
    expected = gpu._build_rates_uncached(DEALS)
    a = gpu.build_rates(DEALS)
    a["rates"].clear()
    a["problems"].append("mutated by caller")
    b = gpu.build_rates(DEALS)  # cache hit
    assert b == expected
    b["rates"].append({"x": 1})
    assert gpu.build_rates(DEALS) == expected


def _copy_inputs(tmp_path, monkeypatch):
    data = tmp_path / "data"
    shutil.copytree(ROOT / "data", data)
    prices = tmp_path / "api" / "v1" / "gpu-prices"
    if (ROOT / "api" / "v1" / "gpu-prices").exists():
        shutil.copytree(ROOT / "api" / "v1" / "gpu-prices", prices)
    monkeypatch.setattr(gpu, "__file__", str(tmp_path / "core" / "gpu.py"))
    monkeypatch.setattr(gpu, "PRICING_DIR", data / "gpu_pricing")
    return data


def test_changed_vendor_file_rebuilds(fresh_cache, tmp_path, monkeypatch):
    data = _copy_inputs(tmp_path, monkeypatch)
    before = gpu.build_rates(DEALS)
    assert before == gpu._build_rates_uncached(DEALS)
    vendor = next(p for p in sorted((data / "gpu_pricing").glob("*.json"))
                  if any(isinstance(r.get("hourly_usd"), (int, float)) and not r.get("stale")
                         for r in json.loads(p.read_text(encoding="utf-8")).get("records", [])))
    doc = json.loads(vendor.read_text(encoding="utf-8"))
    for r in doc["records"]:
        if isinstance(r.get("hourly_usd"), (int, float)) and not r.get("stale"):
            r["hourly_usd"] = round(r["hourly_usd"] * 1.5, 4)
            if isinstance(r.get("price_usd"), (int, float)):
                r["price_usd"] = round(r["price_usd"] * 1.5, 4)
            break
    vendor.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    after = gpu.build_rates(DEALS)
    fresh = gpu._build_rates_uncached(DEALS)
    assert after == fresh
    assert after != before, "the price move must change build_rates output, else this test proves nothing"


def test_changed_lw_env_rebuilds(fresh_cache, monkeypatch):
    gpu.build_rates(DEALS)
    n = len(gpu._BUILD_RATES_CACHE)
    monkeypatch.setenv("LW_BUILD_HORIZON_MIN", "999")
    got = gpu.build_rates(DEALS)
    assert got == gpu._build_rates_uncached(DEALS)
    assert len(gpu._BUILD_RATES_CACHE) == n + 1


def test_explicit_vendor_docs_or_now_bypass_the_cache(fresh_cache):
    from datetime import datetime, timezone
    docs = gpu.load_vendor_files()
    gpu.build_rates(DEALS, docs)
    gpu.build_rates(DEALS, None, datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert gpu._BUILD_RATES_CACHE == {}
    assert gpu.build_rates(DEALS, copy.deepcopy(docs)) == gpu._build_rates_uncached(DEALS, docs)
