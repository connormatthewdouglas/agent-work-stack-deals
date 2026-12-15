"""Refresh skips Scout wider-GPU batch rows (price_check in REFRESH_SKIP_PRICE_CHECKS).

scripts/refresh_gpu_prices.py read the API citation of batch rows as a page, so all 73 Runcrate rows came back
"unreadable" and many were auto-held. Batch rows are re-read only when Scout pushes a batch.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PRICING = ROOT / "data" / "gpu_pricing"

spec = importlib.util.spec_from_file_location("rgp_batch", ROOT / "scripts" / "refresh_gpu_prices.py")
m = importlib.util.module_from_spec(spec)
sys.modules["rgp_batch"] = m
spec.loader.exec_module(m)

NOW = datetime(2026, 12, 15, 20, 0, tzinfo=timezone.utc)


class Fetcher:
    """Serves a page with no prices, and records every URL it was asked for."""
    fetched_at: dict = {}

    def __init__(self):
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        return 200, "<html><body><p>Pricing page without the quoted price.</p></body></html>"


def _docs():
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted(PRICING.glob("*.json"))]


def _batch_rows(docs):
    return [(d["vendor"], r) for d in docs for r in d["records"] if r.get("price_check") in m.REFRESH_SKIP_PRICE_CHECKS]


def test_the_skip_constant_is_a_frozenset_of_price_check_values():
    assert isinstance(m.REFRESH_SKIP_PRICE_CHECKS, frozenset)
    assert m.REFRESH_SKIP_PRICE_CHECKS  # at least one marker
    assert all(isinstance(v, str) and v for v in m.REFRESH_SKIP_PRICE_CHECKS)


def test_committed_batch_rows_are_the_108_scout_wider_rows():
    rows = _batch_rows(_docs())
    by_vendor = {}
    for v, _ in rows:
        by_vendor[v] = by_vendor.get(v, 0) + 1
    assert by_vendor == {"Runcrate": 73, "RunPod": 22, "Verda (formerly DataCrunch)": 12, "Oblivus": 1}
    assert len(rows) == 108


def test_refresh_leaves_every_batch_row_untouched_and_never_fetches_it():
    docs = _docs()
    before = copy.deepcopy(docs)
    f = Fetcher()
    report = m.refresh(docs, f, NOW)
    checked = 0
    for (vendor, r0), (_, r1) in zip(_batch_rows(before), _batch_rows(docs)):
        checked += 1
        assert r1 == r0, (vendor, r1["gpu"])  # no unreadable mark, no auto-hold, no stamp
        assert "last_failed_check_at" not in r1 or r1.get("last_failed_check_at") == r0.get("last_failed_check_at")
    assert checked == 108
    skipped = [x for x in report if x["result"].startswith("skipped (")]
    assert len(skipped) == 108
    assert not [x for x in report if x["vendor"] == "Runcrate" and not x["result"].startswith("skipped (")]


def test_runcrate_regression_all_73_rows_get_no_unreadable_verdict_and_no_hold():
    docs = [d for d in _docs() if d["vendor"] == "Runcrate"]
    before = copy.deepcopy(docs)
    report = m.refresh(docs, Fetcher(), NOW)
    assert len(docs[0]["records"]) == 73
    assert docs == before
    assert all(x["result"].startswith("skipped (") for x in report)
    assert not any(r.get("stale") for r in docs[0]["records"])


def test_daily_and_rotating_rows_are_still_processed_as_before():
    docs = _docs()
    report = m.refresh(docs, Fetcher(), NOW)
    others = [x for x in report if not x["result"].startswith("skipped (")]
    assert others, "non-batch rows must still be refreshed"
    processed = {(d["vendor"], r["gpu"], r["tier"]) for d in docs for r in d["records"]
                 if r.get("price_check") not in m.REFRESH_SKIP_PRICE_CHECKS and r.get("last_failed_check_at")}
    assert processed, "a page with no prices must still mark non-batch rows as failed reads"
    for d in docs:
        for r in d["records"]:
            if r.get("price_check") in ("daily", "rotating snapshot", None):
                assert not any(x["vendor"] == d["vendor"] and x["gpu"] == r["gpu"] and x["tier"] == r["tier"]
                               and x["result"].startswith("skipped (") for x in report)


@pytest.mark.parametrize("marker", sorted(m.REFRESH_SKIP_PRICE_CHECKS))
def test_each_marker_in_the_constant_is_skipped(marker):
    rec = copy.deepcopy(json.loads((PRICING / "runcrate.json").read_text(encoding="utf-8"))["records"][0])
    rec["price_check"] = marker
    doc = {"vendor": "Runcrate", "records": [rec]}
    before = copy.deepcopy(doc)
    f = Fetcher()
    report = m.refresh([doc], f, NOW)
    assert doc == before and f.urls == [] and report[0]["result"].startswith("skipped (")


def test_a_row_without_a_skip_marker_is_not_skipped():
    rec = copy.deepcopy(json.loads((PRICING / "runcrate.json").read_text(encoding="utf-8"))["records"][0])
    rec.pop("price_check", None)
    rec.pop("batch", None)
    f = Fetcher()
    report = m.refresh([{"vendor": "Runcrate", "records": [rec]}], f, NOW)
    assert f.urls and not report[0]["result"].startswith("skipped (")
