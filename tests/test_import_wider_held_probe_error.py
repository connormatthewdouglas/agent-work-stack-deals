"""Per-vendor isolation (Scout 2026-12-14, Gauge B1): the wider importer must skip rows Scout kept after a vendor probe error
(feed_status held_probe_error) exactly like held_below_min_offers, while normal rows still import. Run: pytest tests/test_import_wider_held_probe_error.py
(or python3 tests/test_import_wider_held_probe_error.py)."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from import_scout_wider import MAX_AGE, apply, normalize_ex  # noqa: E402


def _ago(h):
    return (datetime.now(timezone.utc) - timedelta(hours=h)).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row(**k):
    ts = k.pop("ts", _ago(1))
    base = {"tier": "On-demand instance (1x GPU)", "source_url": "https://verda.com/pricing", "source_detail": "https://api.datacrunch.io/v1/instance-types (1B200.30V)",
            "price_basis": "instance-types price_per_hour (1 GPU)", "collected_at": ts, "verified_at": ts, "checked_at": ts, "batch": "wider-gpu", "gpu_count": 1}
    return {**base, **k}


HELD_PROBE = {"feed_status": "held_probe_error", "probe_error": {"type": "HTTPError", "message": "HTTP Error 401: Unauthorized"},
              "availability_reason": "stale", "availability_reason_detail": "probe_error"}


def _doc(vendor, records=()):
    return {"vendor": vendor, "deal_id": None, "source_url": "https://example.test/pricing", "checked_at": "2026-10-31T13:08:29+00:00", "records": list(records)}


def test_held_probe_error_priced_row_is_skipped_like_thin_market():
    good = _row(vendor="Verda", gpu_model="B200", vram_gb=180, price_usd_hr=8.869)
    assert normalize_ex(good)[0] is not None, "control: the same row without the marker imports"
    held = _row(vendor="Verda", gpu_model="B200", vram_gb=180, price_usd_hr=8.869, ts=_ago(30), **HELD_PROBE)
    rec, why = normalize_ex(held)
    assert rec is None and why and "held" in why and "probe error" in why
    thin = _row(vendor="Vast.ai", gpu_model="L4", vram_gb=22, price_usd_hr=0.6, feed_status="held_below_min_offers")
    rec, why = normalize_ex(thin)
    assert rec is None and "thin market" in why, "held_below_min_offers is still skipped"


def test_batch_import_only_normal_rows_and_held_rows_reported_unresolved():
    rows = [_row(vendor="Verda", gpu_model="B200", vram_gb=180, price_usd_hr=8.869),                      # fresh
            _row(vendor="Verda", gpu_model="B300", vram_gb=268, price_usd_hr=11.35, ts=_ago(30), **HELD_PROBE),  # kept, 30h old
            _row(vendor="Verda", gpu_model="V100", vram_gb=16, price_usd_hr=0.236, ts=_ago(30), **HELD_PROBE),
            _row(vendor="RunPod", gpu_model="B200", vram_gb=180, price_usd_hr=7.99, tier="On-demand (Secure Cloud)",
                 source_url="https://www.runpod.io/pricing", source_detail="https://api.runpod.io/graphql gpuTypes.securePrice id=NVIDIA B200",
                 price_basis="gpuTypes.securePrice (list price, 1 GPU)"),
            _row(vendor="Vast.ai", gpu_model="L4", vram_gb=22, price_usd_hr=0.6, feed_status="held_below_min_offers", offer_count=2)]
    docs = {"Verda": _doc("Verda"), "RunPod": _doc("RunPod"), "Vast.ai": _doc("Vast.ai")}
    out, unresolved, total = apply(docs, rows)
    assert total == 2, total
    assert [r["gpu"] for r in out["Verda"]["records"]] == ["B200"], "held_probe_error rows must not become records"
    assert len(out["RunPod"]["records"]) == 1 and out["Vast.ai"]["records"] == []
    reasons = sorted((u["vendor"], u["gpu_model"], u["reason"].split(":")[0]) for u in unresolved)
    assert ("Verda", "B300", "held") in reasons and ("Verda", "V100", "held") in reasons and ("Vast.ai", "L4", "thin market") in reasons
    # no imported record carries a held marker or was produced from a held row
    for d in out.values():
        for rec in d["records"]:
            assert "probe_error" not in rec and rec.get("feed_status") != "held_probe_error"
    assert MAX_AGE == timedelta(hours=36), "MAX_AGE unchanged"


def test_previous_wider_records_are_replaced_not_resurrected_by_held_rows():
    old = {"vendor": "Verda", "gpu": "B300", "tier": "x", "vram_gb": 268, "batch": "wider-gpu"}
    docs = {"Verda": _doc("Verda", [old])}
    held = [_row(vendor="Verda", gpu_model="B300", vram_gb=268, price_usd_hr=11.35, ts=_ago(30), **HELD_PROBE)]
    out, _, total = apply(docs, held)
    assert total == 0 and out["Verda"]["records"] == [], "the importer's idempotent rewrite is unchanged; held rows add nothing"


if __name__ == "__main__":
    for n, f in sorted(globals().items()):
        if n.startswith("test_") and callable(f):
            f(); print("ok", n)
