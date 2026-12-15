"""A RunPod type-wide in_stock hint with no confirmed region is not a usable read (importer N2 nulls in_stock).
When the row's last good read is stale, the hint must not promote that old value to stock_read_outcome in_stock.
Seen 2026-12-15: RunPod A100 SXM Community Cloud, hint at 09:27:40Z, last good read 2026-10-30T13:37:35Z."""
from core.stock_read_state import ATTEMPT_FAILED, IN_STOCK, stock_read_outcome_fields

NOW = "2026-12-15T14:20:41Z"


def _hint(last_at, last=True):
    return {"availability": {
        "in_stock": None, "checked_at": "2026-12-15T09:27:40Z", "availability_reason": "in_stock",
        "availability_status": "in_stock", "status": "unknown", "origin": "scout",
        "source": "https://api.runpod.io/graphql gpuTypes.lowestPrice(secureCloud:false)",
        "last_known_in_stock": last, "last_known_at": last_at,
        "note": "unknown: RunPod's API gave a GPU-type-wide stock hint but no region of this cloud type was confirmed in stock at check time",
    }}


def test_stale_last_known_is_not_promoted_by_a_type_wide_hint():
    f = stock_read_outcome_fields(_hint("2026-10-30T13:37:35Z"), NOW)
    assert f["stock_read_outcome"] == ATTEMPT_FAILED
    assert f["stock_read_outcome_reason"] == "type_wide_hint_no_region_confirmed"
    f = stock_read_outcome_fields(_hint("2026-10-30T13:37:35Z", last=False), NOW)
    assert f["stock_read_outcome"] == ATTEMPT_FAILED


def test_last_known_still_inside_its_window_keeps_the_p82_outcome():
    f = stock_read_outcome_fields(_hint("2026-12-15T12:00:00Z"), NOW)
    assert f["stock_read_outcome"] == IN_STOCK and f["stock_read_outcome_reason"] == "last_known_in_stock"
