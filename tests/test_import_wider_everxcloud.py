"""EverXCloud offers[] provider (SDPE-59): Scout collector rows import into data/gpu_pricing/everxcloud.json
with honest provenance (feed updated_at, offer_id, tier separation, out-of-stock/MIG exclusion) and safe failure holds."""
import copy
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scout"))
sys.path.insert(0, str(ROOT / "scripts"))
import import_scout_wider as imp  # noqa: E402
import wider_gpu as w  # noqa: E402
from core.gpu import record_problems  # noqa: E402
from core.ids import rate_id  # noqa: E402

RAW = json.loads((ROOT / "scout" / "fixtures" / "everxcloud_pricing_20261224.json").read_text())
UPDATED = datetime.fromisoformat(RAW["updated_at"].replace("Z", "+00:00"))
SEEN = "2026-12-24T10:18:03Z"


def _doc():
    return {
        "vendor": "EverXCloud",
        "deal_id": None,
        "source_url": "https://everxcloud.ai/pricing.json",
        "checked_at": SEEN,
        "billing_granularity": None,
        "extras": {
            "egress": {"status": "unknown", "text": "Not published in pricing.json.", "source_url": "https://everxcloud.ai/pricing.json", "checked_at": SEEN},
            "storage": {"status": "unknown", "text": "Not published in pricing.json.", "source_url": "https://everxcloud.ai/pricing.json", "checked_at": SEEN},
            "interruption": {"status": "published", "text": "Interruptible (spot) rentals can be stopped at any time without notice and are billed until stop.", "source_url": "https://everxcloud.ai/pricing.json", "checked_at": SEEN},
        },
        "records": [],
    }


def _batch(payload=RAW):
    rows, _ = w.everxcloud_rows(payload, "2026-12-24T10:20:00Z", now=UPDATED + timedelta(minutes=2))
    return rows


def test_everxcloud_is_an_importable_batch_only_vendor():
    assert imp.FILES["EverXCloud"] == "everxcloud.json"
    assert "EverXCloud" in imp.BATCH_ONLY_VENDORS


def test_batch_rows_import_with_provenance_and_tier_separation():
    out, unresolved, total = imp.apply({"EverXCloud": _doc()}, _batch())
    doc = out["EverXCloud"]
    assert record_problems(doc) == []
    # 34 collector rows -> 24 supported GPU families imported, 10 consumer/workstation GPUs held as unsupported GPU
    assert total == len(doc["records"]) == 24
    assert len(unresolved) == 10
    assert all("unsupported GPU" in u["reason"] for u in unresolved)

    # Every record has unique rate_id and valid provenance
    rate_ids = set()
    for r in doc["records"]:
        assert r["vendor"] == "EverXCloud"
        assert r["batch"] == "wider-gpu" and r["price_check"] == "batch"
        # SDPE-69 (Bjorn ask-r24lnc; pin change approved by Bjorn ask-iw2wn7): citation is EverXCloud's human-readable
        # live price list pricing.md; the machine feed pricing.json stays in source_detail with offer_id and payload sha256.
        assert r["source_url"] == r["evidence"]["source_url"] == "https://everxcloud.ai/pricing.md"
        assert r["checked_at"] == r["verified_at"] == r["evidence"]["checked_at"] == SEEN
        assert r["evidence_kind"] == "verbatim" and r["quote"] == r["evidence"]["quote"]
        assert len(r["quote"]) <= 200
        amts = {float(x) for x in re.findall(r"\$\s*([0-9][0-9,]*\.?[0-9]*)", r["evidence"]["quote"])}
        assert r["hourly_usd"] in amts
        assert r["source_detail"].startswith("https://everxcloud.ai/pricing.json offer_id=")
        assert "offer_id=" in r["source_detail"] and "payload sha256" in r["source_detail"]
        if r["tier"].startswith("Spot"):
            assert r["interruptible"] is True
        else:
            assert r["interruptible"] is False
        if "Premium" in r["tier"]:
            assert r["region"] == "unknown"
        else:
            assert r["region"] in ("US East", "Asia-Pacific")
        rid = rate_id({"vendor": r["vendor"], "gpu": r["gpu"], "tier": r["tier"], "vram_gb": r["vram_gb"], "gpu_count": r.get("gpu_count", 1)})
        rate_ids.add(rid)
    assert len(rate_ids) == 24


def test_import_is_idempotent():
    first, _, _ = imp.apply({"EverXCloud": _doc()}, _batch())
    again, _, _ = imp.apply(first, _batch())
    assert again["EverXCloud"] == first["EverXCloud"]


def test_empty_or_held_batch_leaves_everxcloud_file_untouched():
    base, _, _ = imp.apply({"EverXCloud": _doc()}, _batch())
    old = copy.deepcopy(base["EverXCloud"])
    held = [dict(r, feed_status="held_probe_error", probe_error="URLError") for r in _batch()]
    for rows in ([], held):
        out, unresolved, total = imp.apply({"EverXCloud": copy.deepcopy(old)}, rows)
        assert "EverXCloud" not in out and total == 0
        assert any(u["vendor"] == "EverXCloud" and "left unchanged" in u["reason"] for u in unresolved)


def test_stale_feed_raises_and_never_stamps_fresh_timestamp():
    with pytest.raises(ValueError):
        w.everxcloud_rows(RAW, "x", now=UPDATED + timedelta(hours=w.EVERXCLOUD_MAX_PAYLOAD_AGE_H, seconds=1))


def test_bootstrap_creates_everxcloud_doc_when_missing_and_skips_when_empty():
    out_empty, _, total_empty = imp.apply({"EverXCloud": None}, [])
    assert "EverXCloud" not in out_empty and total_empty == 0

    out, unresolved, total = imp.apply({"EverXCloud": None}, _batch())
    doc = out["EverXCloud"]
    assert record_problems(doc) == [] and total == len(doc["records"]) == 24 and len(unresolved) == 10
    assert doc["checked_at"] == SEEN
    assert doc["extras"]["egress"]["status"] == "unknown" and doc["extras"]["egress"]["checked_at"] == SEEN
