"""receipt-expiry-1214: a published row whose stock claim has expired must stop reading stock_check "ok", whatever the
snapshot age. CI 49243685548 (scout-data f7fd44612): RunPod H100 PCIe Secure had a lapsed claim (availability_stale,
stock_read_state read_expired) whose latest read had no signal (availability_reason no_source), and the receipt
published ok because the expiry step skipped rows with a recorded failure reason."""
import copy
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.check_receipt import check_receipt_fields  # noqa: E402
from core.stock_read_state import feed_stock_read_fields  # noqa: E402

RUNPOD_LAPSED_NO_SIGNAL = {
    "advertiser": "RunPod", "gpu": "H100 PCIe", "tier": "On-demand (Secure Cloud)",
    "availability": {
        "status": "unknown (stale availability, last checked 2026-12-13 19:47 ET)", "in_stock": None,
        "checked_at": "2026-12-14T06:48:37Z", "origin": "scout", "availability_status": "unknown",
        "availability_reason": "no_source", "availability_reason_detail": "api_null_signal",
        "source": "https://api.runpod.io/graphql gpuTypes.lowestPrice(secureCloud:true)",
        "last_known_in_stock": True, "last_known_at": "2026-12-14T00:47:12Z", "availability_stale": True,
        "availability_expires_at": "2026-12-14T14:48:37Z", "last_known_expires_at": "2026-12-14T08:47:12Z",
    },
    # the baked receipt of the published row: the collector attempt read ok
    "stock_check_outcome": "ok", "stock_check_outcome_reason": None,
    "stock_check_at": "2026-12-14T06:48:36Z", "stock_check_at_basis": "collector_attempted_at",
    "stock_check_request_id": "runpod-20261214T064836Z-095ea264",
}


def test_lapsed_claim_with_no_signal_read_and_baked_ok_reads_stale():
    row = copy.deepcopy(RUNPOD_LAPSED_NO_SIGNAL)
    out = feed_stock_read_fields(row, "2026-12-14T08:49:27Z")
    assert out["stock_read_state"] == "read_expired"
    assert (out["stock_check_outcome"], out["stock_check_outcome_reason"]) == ("stale", "claim_expired")


def _claim(expires: datetime, **kw):
    av = {"origin": "scout", "in_stock": True, "checked_at": (expires - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
          "availability_expires_at": expires.strftime("%Y-%m-%dT%H:%M:%SZ"), "check_attempt_outcome": "ok"}
    av.update(kw)
    return {"advertiser": "Civo", "gpu": "A100", "tier": "On-demand", "availability": av}


EXP = datetime(2026, 12, 14, 7, 0, 0, tzinfo=timezone.utc)


def test_claim_expiring_before_serve_time_is_downgraded_to_stale():
    r = check_receipt_fields(_claim(EXP), EXP + timedelta(seconds=1))
    assert (r["stock_check_outcome"], r["stock_check_outcome_reason"]) == ("stale", "claim_expired")


def test_claim_exactly_at_its_expiry_boundary_is_still_ok():
    # stock_age.claim_expired: expired only when the clock is AFTER availability_expires_at (same rule as read_expired)
    r = check_receipt_fields(_claim(EXP), EXP)
    assert (r["stock_check_outcome"], r["stock_check_outcome_reason"]) == ("ok", None)


def test_claim_still_valid_at_serve_time_stays_ok():
    r = check_receipt_fields(_claim(EXP), EXP - timedelta(minutes=30))
    assert (r["stock_check_outcome"], r["stock_check_outcome_reason"]) == ("ok", None)


def test_collector_failed_still_beats_an_expired_claim():
    r = check_receipt_fields(_claim(EXP, check_attempt_outcome="failed"), EXP + timedelta(hours=1))
    assert r["stock_check_outcome"] == "failed"


def test_committed_feed_never_shows_ok_on_an_expired_claim():
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    bad = [(r["advertiser"], r["gpu"], r["tier"]) for r in feed["rates"]
           if r.get("stock_read_state") == "read_expired" and r.get("stock_check_outcome") == "ok"]
    assert not bad, bad
