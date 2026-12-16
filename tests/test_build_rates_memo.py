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


# Fixture vendor record built in the test (RunC.AI RTX 4090 as recorded on 2026-12-14), with a known verified_at.
# The live row crossed its 48h hold at 2026-12-16T10:29:14Z and moved to held_stale, so the test must not look it up
# in the live feed. Only this vendor file is replaced inside the copied inputs; deals.json stays the committed one.
FIXTURE_VERIFIED_AT = "2026-12-14T10:29:14+00:00"
FIXTURE_VENDOR_DOC = json.loads(r'''
{
  "vendor": "RunC.AI",
  "deal_id": null,
  "source_url": "https://www.runc.ai/gpu/rtx-4090/",
  "checked_at": "2026-12-14T10:27:03+00:00",
  "billing_granularity": null,
  "extras": {
    "egress": {
      "status": "unknown",
      "text": "Not published on the pricing page.",
      "source_url": "https://www.runc.ai/gpu/rtx-4090/",
      "checked_at": "2026-10-29T23:14:39+00:00"
    },
    "storage": {
      "status": "unknown",
      "text": "Not published on the pricing page.",
      "source_url": "https://www.runc.ai/gpu/rtx-4090/",
      "checked_at": "2026-10-29T23:14:39+00:00"
    },
    "interruption": {
      "status": "published",
      "text": "Pay-as-you-go on-demand hourly price; no interruptible tier listed for this row.",
      "source_url": "https://www.runc.ai/gpu/rtx-4090/",
      "checked_at": "2026-10-29T23:14:39+00:00"
    }
  },
  "records": [
    {
      "vendor": "RunC.AI",
      "gpu": "RTX 4090",
      "vram_gb": 24,
      "price_usd": 0.42,
      "billing_unit": "hourly",
      "hourly_usd": 0.42,
      "interruptible": false,
      "tier": "On-demand",
      "form_factor": null,
      "quote": "1x RTX 4090 CPU 16 Cores RAM 64 GB VRAM 24 GB Hourly $0.42/hr",
      "source_url": "https://www.runc.ai/gpu/rtx-4090/",
      "checked_at": "2026-12-14T10:29:14+00:00",
      "evidence": {
        "source_url": "https://www.runc.ai/gpu/rtx-4090/",
        "quote": "1x RTX 4090 CPU 16 Cores RAM 64 GB VRAM 24 GB Hourly $0.42/hr",
        "checked_at": "2026-12-14T10:29:14+00:00"
      },
      "verified_at": "2026-12-14T10:29:14+00:00",
      "region": "Multi-region (page: 5 regions incl. California, London, Singapore; price not region-specific)",
      "availability": {
        "in_stock": null,
        "checked_at": "2026-10-29T23:14:39+00:00",
        "source": "https://www.runc.ai/gpu/rtx-4090/",
        "note": "unknown: the public page publishes no stock signal and RunC.AI has no no-signup availability API"
      },
      "last_failed_check_at": "2026-12-14T14:59:57+00:00"
    }
  ]
}
''')


def _fixture_inputs(tmp_path, monkeypatch):
    data = _copy_inputs(tmp_path, monkeypatch)
    doc = copy.deepcopy(FIXTURE_VENDOR_DOC)
    recs = [r for r in doc["records"] if r.get("gpu") == "RTX 4090"]
    assert len(recs) == 1 and doc["vendor"] == "RunC.AI"
    assert (recs[0].get("verified_at") or recs[0]["checked_at"]) == FIXTURE_VERIFIED_AT
    (data / "gpu_pricing" / "runc-ai.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return data


def _fixture_row_state(out):
    ranked = [r for r in out["rates"] if r.get("advertiser") == "RunC.AI" and r.get("gpu") == "RTX 4090"]
    held = [(h, x) for h in out["held_stale"] if h.get("vendor") == "RunC.AI" for x in h.get("records", [])
            if x.get("gpu") == "RTX 4090"]
    return ranked, held


def test_memo_follows_the_wall_clock_across_the_48h_aging_boundary(fresh_cache, monkeypatch, tmp_path):
    """Unpinned (no LW_AVAIL_NOW), build_rates reads datetime.now through now_utc(). The same inputs on either side of a
    fixture row's 48h aging boundary give different output (ranked before, held stale after), and the memo must return
    the right one for each clock."""
    from datetime import datetime, timedelta, timezone
    from core import gpu_availability
    monkeypatch.delenv("LW_AVAIL_NOW", raising=False)
    _fixture_inputs(tmp_path, monkeypatch)
    verified = datetime.fromisoformat(FIXTURE_VERIFIED_AT)
    boundary = verified + timedelta(hours=48)
    before, after = boundary - timedelta(minutes=5), boundary + timedelta(minutes=5)
    clock = {"now": before}
    monkeypatch.setattr(gpu_availability, "now_utc", lambda: clock["now"])

    a1 = gpu.build_rates(DEALS)  # miss: builds and stores at `before`
    assert a1 == gpu._build_rates_uncached(DEALS)
    ranked, held = _fixture_row_state(a1)
    assert len(ranked) == 1 and held == []  # 5 min before the boundary the fixture row is ranked
    clock["now"] = after
    b1 = gpu.build_rates(DEALS)  # must not reuse the result built at `before`
    fresh_after = gpu._build_rates_uncached(DEALS)
    assert b1 == fresh_after
    assert b1 != a1, "the 48h boundary must change build_rates output, else this test proves nothing"
    ranked, held = _fixture_row_state(b1)
    assert ranked == [] and len(held) == 1  # 5 min after it the fixture row is held stale, not ranked
    assert str(held[0][0].get("reason", "")).startswith("stale price")
    clock["now"] = before
    a2 = gpu.build_rates(DEALS)  # back to `before`: the memoized `before` result, not the `after` one
    assert a2 == a1 == gpu._build_rates_uncached(DEALS)
    ranked, held = _fixture_row_state(a2)
    assert len(ranked) == 1 and held == []
    clock["now"] = after
    assert gpu.build_rates(DEALS) == fresh_after


def test_memo_key_changes_with_the_resolved_clock_at_microsecond_precision(fresh_cache, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from core import gpu_availability
    monkeypatch.delenv("LW_AVAIL_NOW", raising=False)
    t = datetime(2026, 12, 16, 1, 0, 0, 123456, tzinfo=timezone.utc)
    k1 = gpu._build_rates_fingerprint(DEALS)
    monkeypatch.setattr(gpu_availability, "now_utc", lambda: t)
    k2 = gpu._build_rates_fingerprint(DEALS)
    monkeypatch.setattr(gpu_availability, "now_utc", lambda: t + timedelta(microseconds=1))
    k3 = gpu._build_rates_fingerprint(DEALS)
    monkeypatch.setattr(gpu_availability, "now_utc", lambda: t)
    assert gpu._build_rates_fingerprint(DEALS) == k2
    assert len({k1, k2, k3}) == 3
