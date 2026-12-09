"""P89 (gigawatt, Colony 3ddecd3e): offer id + checked_at on both sides of a change, and feed lag."""
import json
from pathlib import Path

from core import contract, gpu_changes
from core.deals import freshness, price_changes
from core.gpu_changes import build_changes
from core.gpu_history import build_history, snapshot_rows
from core.offer_identity import (
    FEED_CHANGE_KEYS, LAG_KEYS, MCP_CHANGE_KEYS, feed_lag_fields, offer_change_fields,
)

ROOT = Path(__file__).resolve().parents[1]


def _row(price, offer=None, checked="2026-12-03T22:00:00Z", verified=None, **kw):
    r = {"vendor": "Lium", "gpu": "RTX PRO 6000 Server", "tier": "Marketplace secure node",
         "vram_gb": 96, "gpu_count": 1, "hourly_usd": price, "price_usd": price, "billing_unit": "hourly",
         "status": "ranked", "source_url": "https://lium.io/api/public/v1/nodes",
         "checked_at": checked, "verified_at": verified or checked,
         "key": "Lium|RTX PRO 6000 Server|Marketplace secure node|96|1"}
    if offer is not None:
        r["node_id"] = offer
    r.update(kw)
    return r


def _doc(prev, cur):
    return build_changes([{"date": "2026-12-03", "rows": prev}, {"date": "2026-12-04", "rows": cur}])


def test_same_offer_reprice_vs_different_seller():
    c = _doc([_row(1.70, "node-a")], [_row(1.29, "node-a", checked="2026-12-04T08:39:58Z")])["changes"][0]
    assert c["old_offer_id"] == c["new_offer_id"] == "node-a"
    assert c["same_offer"] is True and c["old_offer_id_basis"] == "node_id"
    assert c["old_checked_at"] == "2026-12-03T22:00:00Z" and c["new_checked_at"] == "2026-12-04T08:39:58Z"
    assert c["old_offer_id_null_reason"] is None and c["new_offer_id_null_reason"] is None
    mcp = price_changes({"date": "2026-12-04", "previous_date": "2026-12-03", "changes": [c]}, None)["changes"][0]
    assert mcp["from_offer_id"] == mcp["to_offer_id"] == "node-a" and mcp["same_offer"] is True
    assert mcp["from_checked_at"] == "2026-12-03T22:00:00Z" and mcp["to_checked_at"] == "2026-12-04T08:39:58Z"
    assert "old_offer_id" not in mcp

    c = _doc([_row(1.70, "node-a")], [_row(1.29, "node-b", checked="2026-12-04T08:39:58Z")])["changes"][0]
    assert c["same_offer"] is False and c["old_offer_id"] == "node-a" and c["new_offer_id"] == "node-b"
    assert c["old_checked_at_basis"] == "checked_at" and c["new_checked_at_basis"] == "checked_at"
    mcp = price_changes({"date": "2026-12-04", "previous_date": "2026-12-03", "changes": [c]}, None)["changes"][0]
    assert mcp["from_checked_at_basis"] == "checked_at" and mcp["to_checked_at_basis"] == "checked_at"
    assert "old_checked_at_basis" not in mcp


def test_same_offer_is_unknown_when_id_bases_differ():
    """N2: the same string under node_id vs machine_id is not treated as the same offer."""
    old = _row(1.70, offer=None)
    new = _row(1.29, offer=None, checked="2026-12-04T08:39:58Z")
    old["node_id"] = "abc"
    new["machine_id"] = "abc"
    c = _doc([old], [new])["changes"][0]
    assert c["old_offer_id"] == c["new_offer_id"] == "abc"
    assert c["old_offer_id_basis"] == "node_id" and c["new_offer_id_basis"] == "machine_id"
    assert c["same_offer"] is None
    mcp = price_changes({"date": "2026-12-04", "previous_date": "2026-12-03", "changes": [c]}, None)["changes"][0]
    assert mcp["same_offer"] is None and mcp["from_offer_id_basis"] == "node_id"


def test_checked_at_basis_prefers_checked_at_and_falls_back_to_verified_at():
    only_v = _row(1.70, "node-a")
    only_v.pop("checked_at", None)
    only_v["verified_at"] = "2026-12-03T22:00:00+00:00"
    both = _row(1.29, "node-a", checked="2026-12-04T08:39:58Z", verified="2026-12-04T07:00:00Z")
    c = _doc([only_v], [both])["changes"][0]
    assert c["old_checked_at"] == "2026-12-03T22:00:00Z" and c["old_checked_at_basis"] == "verified_at"
    assert c["new_checked_at"] == "2026-12-04T08:39:58Z" and c["new_checked_at_basis"] == "checked_at"
    missing = _row(1.29, "node-b")
    missing.pop("checked_at", None)
    missing.pop("verified_at", None)
    f = offer_change_fields(missing, None)
    assert f["old_checked_at"] is None and f["old_checked_at_basis"] is None
    assert f["new_checked_at"] is None and f["new_checked_at_basis"] is None


def test_missing_id_is_null_with_reason_never_invented():
    c = _doc([_row(1.70)], [_row(1.29, checked="2026-12-04T08:39:58Z")])["changes"][0]
    assert c["old_offer_id"] is None and c["new_offer_id"] is None and c["same_offer"] is None
    assert c["old_offer_id_null_reason"] == c["new_offer_id_null_reason"] == "offer_id_not_recorded_in_snapshot"
    # one side only: still null, never copied from the known side
    c = _doc([_row(1.70)], [_row(1.29, "node-b", checked="2026-12-04T08:39:58Z")])["changes"][0]
    assert c["old_offer_id"] is None and c["new_offer_id"] == "node-b" and c["same_offer"] is None
    assert c["old_offer_id_null_reason"] == "offer_id_not_recorded_in_snapshot"
    # whitespace is not an id
    c = _doc([_row(1.70, "  ")], [_row(1.29, "node-b", checked="2026-12-04T08:39:58Z")])["changes"][0]
    assert c["old_offer_id"] is None and c["same_offer"] is None
    # series key is not used as an offer id
    assert offer_change_fields(_row(1.7), _row(1.29))["same_offer"] is None


def test_aggregate_median_is_null_with_aggregate_reason():
    a = _row(1.16, checked="2026-12-03T15:00:40Z", vendor="Vast.ai", gpu="A100 SXM",
             tier="Marketplace on-demand (verified; median per GPU)", vram_gb=80,
             key="Vast.ai|A100 SXM|Marketplace on-demand (verified; median per GPU)|80|1",
             price_status="marketplace", offer_count=7)
    b = dict(a, hourly_usd=1.35, price_usd=1.35, offer_count=14, checked_at="2026-12-04T20:33:34Z",
             verified_at="2026-12-04T20:33:34Z")
    c = _doc([a], [b])["changes"][0]
    assert c["old_offer_id"] is None and c["same_offer"] is None
    assert c["old_offer_id_null_reason"] == "aggregate_row_no_single_offer_id"
    assert c["new_offer_id_null_reason"] == "aggregate_row_no_single_offer_id"
    assert c["old_checked_at"] and c["new_checked_at"]


def test_new_and_removed_sides_have_reasons():
    c_new = build_changes([
        {"date": "2026-12-03", "rows": []},
        {"date": "2026-12-04", "rows": [_row(1.29, "node-b", checked="2026-12-04T08:39:58Z")]},
    ])["changes"][0]
    assert c_new["change"] == "new" and c_new["old_offer_id_null_reason"] == "no_previous_side"
    assert c_new["new_offer_id"] == "node-b" and c_new["old_checked_at"] is None
    c_rm = build_changes([
        {"date": "2026-12-03", "rows": [_row(1.70, "node-a")]},
        {"date": "2026-12-04", "rows": []},
    ])["changes"][0]
    assert c_rm["change"] == "removed" and c_rm["new_offer_id_null_reason"] == "no_new_side"
    assert c_rm["old_offer_id"] == "node-a" and c_rm["new_checked_at"] is None


def test_snapshot_rows_persist_real_ids_only():
    recs = [{"vendor": "Lium", "gpu": "H100", "tier": "Marketplace secure node", "vram_gb": 80,
             "gpu_count": 1, "billing_unit": "hourly", "price_usd": 2.0, "hourly_usd": 2.0,
             "source_url": "https://lium.io/api/public/v1/nodes", "checked_at": "2026-12-04T08:39:58+00:00",
             "verified_at": "2026-12-04T08:39:58+00:00", "node_id": "abc-123"}]
    rows = snapshot_rows([{"records": recs}])
    assert rows[0]["node_id"] == "abc-123" and rows[0]["checked_at"] == "2026-12-04T08:39:58Z"
    bare = snapshot_rows([{"records": [{k: recs[0][k] for k in recs[0] if k != "node_id"}]}])
    assert "node_id" not in bare[0] and "offer_id" not in bare[0]


def test_history_changes_carry_offer_fields():
    def snap(day, price, node, checked):
        return {"date": day, "rows": [_row(price, node, checked=checked)]}
    h = build_history([snap("2026-12-03", 1.70, "node-a", "2026-12-03T22:00:00Z"),
                       snap("2026-12-04", 1.29, "node-b", "2026-12-04T08:39:58Z")])
    c = h["changes"][0]
    assert set(FEED_CHANGE_KEYS) <= set(c)
    assert c["same_offer"] is False and c["old_offer_id"] == "node-a" and c["new_offer_id"] == "node-b"
    mcp = price_changes(None, h, since="2026-12-03")["changes"][0]
    assert mcp["from_offer_id"] == "node-a" and mcp["to_offer_id"] == "node-b" and mcp["same_offer"] is False


def test_feed_lag_is_signed_minutes_and_null_when_missing():
    f = feed_lag_fields({
        "feed_updated_at": "2026-12-04T20:37:50Z",
        "rates": [{"checked_at": "2026-12-04T20:33:43Z"}, {"checked_at": "2026-12-04T08:39:58Z"}],
    })
    assert f["newest_row_checked_at"] == "2026-12-04T20:33:43Z"
    assert f["feed_lag_minutes"] == 4.1 and f["feed_lag_null_reason"] is None
    # availability checked_at is not used
    only_av = feed_lag_fields({"feed_updated_at": "2026-12-04T20:37:50Z",
                               "rates": [{"availability": {"checked_at": "2026-12-04T20:36:00Z"}}]})
    assert only_av["newest_row_checked_at"] is None and only_av["feed_lag_null_reason"] == "no_row_checked_at"
    assert feed_lag_fields({"rates": [{"checked_at": "2026-12-04T20:33:43Z"}]})["feed_lag_null_reason"] == "no_feed_updated_at"
    # a missing stamp is not published as 0
    assert only_av["feed_lag_minutes"] is None


def test_freshness_attaches_lag_when_given_a_feed():
    feed = {"feed_updated_at": "2026-12-04T20:37:50Z", "rates": [{"checked_at": "2026-12-04T20:33:43Z"}]}
    out = freshness("2026-12-04T20:33:43Z", feed=feed)
    assert out["newest_row_checked_at"] == "2026-12-04T20:33:43Z" and out["feed_lag_minutes"] == 4.1
    assert "feed_lag_minutes" not in freshness("2026-12-04T20:33:43Z")


def _assert_change_rows_carry_offer_fields(changes, label):
    assert changes, label
    n_id = 0
    for c in changes:
        assert set(FEED_CHANGE_KEYS) <= set(c), label
        if c["old_offer_id"]:
            n_id += 1
            assert c["old_offer_id_basis"] and c["old_offer_id_null_reason"] is None, label
        else:
            assert c["old_offer_id_null_reason"], label
        if c["new_offer_id"]:
            n_id += 1
            assert c["new_offer_id_basis"] and c["new_offer_id_null_reason"] is None, label
        else:
            assert c["new_offer_id_null_reason"], label
        if c["old_offer_id"] and c["new_offer_id"] and c["old_offer_id_basis"] == c["new_offer_id_basis"]:
            assert c["same_offer"] is (c["old_offer_id"] == c["new_offer_id"]), label
        else:
            assert c["same_offer"] is None, label
        assert c["old_checked_at_basis"] in (None, "checked_at", "verified_at"), label
        assert c["new_checked_at_basis"] in (None, "checked_at", "verified_at"), label
        if c["old_checked_at"]:
            assert c["old_checked_at_basis"] in ("checked_at", "verified_at"), label
        else:
            assert c["old_checked_at_basis"] is None, label
    return n_id


def test_published_changes_and_feed_carry_the_fields():
    # Data-robust (latest-scout-import CI 48195260339): the published latest-day changes list can legitimately be
    # empty after the UTC day rolls with no price change. The per-row offer-id checks always run on the pinned
    # committed snapshot pair 2026-12-07 -> 2026-12-08, plus the published file when it has rows; an empty published
    # list must be consistent with the snapshots and the other published surfaces.
    from tests._published_changes_support import assert_published_changes_consistent, row_check_docs

    assert_published_changes_consistent()
    for label, doc in row_check_docs():
        _assert_change_rows_carry_offer_fields(doc["changes"], label)
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    for k in LAG_KEYS:
        assert k in feed
    assert feed["newest_row_checked_at"]
    assert feed["feed_lag_minutes"] == feed_lag_fields(feed)["feed_lag_minutes"]
    hist = json.loads((ROOT / "api/v1/gpu-prices/history.json").read_text())
    assert hist["changes"] and set(FEED_CHANGE_KEYS) <= set(hist["changes"][0])
    # contract + brief
    props = contract.EXTRA_PROPS["get_price_changes"]["changes"]["items"]["properties"]
    for k in MCP_CHANGE_KEYS:
        assert k in props and k in contract.SPEC["get_price_changes"][4]
    for t in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost", "get_price_changes"):
        assert set(LAG_KEYS) <= set(contract.SPEC[t][3])
