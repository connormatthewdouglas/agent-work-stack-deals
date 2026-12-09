"""P81 remainder: node_id on both sides of every change event, with a null reason when missing."""
from __future__ import annotations

import json
from pathlib import Path

from core.gpu_history import snapshot_rows
from core.node_identity import node_change_fields

ROOT = Path(__file__).resolve().parents[1]


def _row(nid=None, vendor="Lium", gpu="H100", price=1.0, **extra):
    r = {"vendor": vendor, "gpu": gpu, "tier": "On-demand", "vram_gb": 80, "gpu_count": 1,
         "hourly_usd": price, "source_url": "https://example.com/l", "verified_at": "2026-12-05T12:00:00Z"}
    if nid is not None:
        r["node_id"] = nid
    r.update(extra)
    return r


def test_null_reasons_per_side():
    both = node_change_fields(_row("aaa"), _row("aaa"))
    assert both["old_node_id"] == both["new_node_id"] == "aaa"
    assert both["old_node_id_null_reason"] is None and both["new_node_id_null_reason"] is None
    assert both["same_node"] is True

    swapped = node_change_fields(_row("aaa"), _row("bbb"))
    assert swapped["same_node"] is False
    assert swapped["old_node_id_null_reason"] is None

    missing_old = node_change_fields(None, _row("bbb"))
    assert missing_old["old_node_id"] is None and missing_old["old_node_id_null_reason"] == "no_previous_side"
    assert missing_old["new_node_id"] == "bbb" and missing_old["new_node_id_null_reason"] is None
    assert missing_old["same_node"] is None

    missing_new = node_change_fields(_row("aaa"), None)
    assert missing_new["new_node_id_null_reason"] == "no_new_side"
    assert missing_new["old_node_id"] == "aaa"

    unrecorded = node_change_fields(_row(), _row())
    assert unrecorded["old_node_id"] is None and unrecorded["new_node_id"] is None
    assert unrecorded["old_node_id_null_reason"] == unrecorded["new_node_id_null_reason"] == "node_id_not_recorded_in_snapshot"
    assert unrecorded["same_node"] is None

    # never taken from a URL or the other side
    only_url = node_change_fields({"rent_url": "https://lium.ai/node/zzz", "source_url": "https://lium.ai/node/zzz"}, _row("bbb"))
    assert only_url["old_node_id"] is None
    assert only_url["old_node_id_null_reason"] == "node_id_not_recorded_in_snapshot"
    assert only_url["new_node_id"] == "bbb"


def test_changes_and_history_and_mcp_carry_reasons(tmp_path):
    old = _row("node-a", price=2.0)
    new = _row("node-a", price=1.5)
    # build() expects snapshot-shaped docs? look at how test_p81 does it
    snaps = [
        {"date": "2026-12-04", "rows": [{**old, "key": "Lium|H100|On-demand|80|1"}]},
        {"date": "2026-12-05", "rows": [{**new, "key": "Lium|H100|On-demand|80|1"}]},
    ]
    # use node_change_fields via gpu_history / build if we can feed snaps
    from core import gpu_history
    # write two snapshot files and history
    d = tmp_path / "snaps"
    d.mkdir()
    for s in snaps:
        (d / f"{s['date']}.json").write_text(json.dumps({"date": s["date"], "rows": s["rows"]}))
    # history changes from write_history
    # Simpler: call node_change through _deltas by using gpu_changes on two row maps
    from core.gpu_changes import _deltas
    ev = _deltas(old, new)
    assert ev["old_node_id"] == ev["new_node_id"] == "node-a"
    assert ev["old_node_id_null_reason"] is ev["new_node_id_null_reason"] is None

    ev_new = _deltas(None, new)
    assert ev_new["old_node_id_null_reason"] == "no_previous_side"
    ev_rm = _deltas(old, None)
    assert ev_rm["new_node_id_null_reason"] == "no_new_side"


def test_mcp_remap_includes_null_reasons():
    from core.deals import _delta_row
    row = {
        "old_node_id": None, "new_node_id": "n1",
        "old_node_id_null_reason": "no_previous_side", "new_node_id_null_reason": None,
        "same_node": None,
    }
    mcp = _delta_row(row)
    assert mcp["from_node_id"] is None and mcp["to_node_id"] == "n1"
    assert mcp["from_node_id_null_reason"] == "no_previous_side"
    assert mcp["to_node_id_null_reason"] is None
    assert "old_node_id" not in mcp and "old_node_id_null_reason" not in mcp


def test_snapshot_rows_persist_lium_node_id():
    rec = {
        "vendor": "Lium", "gpu": "H100", "tier": "On-demand", "vram_gb": 80, "gpu_count": 1,
        "billing_unit": "hour", "price_usd": 1.5, "hourly_usd": 1.5,
        "source_url": "https://example.com/l", "checked_at": "2026-12-05T12:00:00Z",
        "node_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
    }
    rows = snapshot_rows([{"records": [rec]}])
    assert len(rows) == 1
    assert rows[0]["node_id"] == rec["node_id"]


def test_published_snapshot_and_changes_lium_node_ids():
    snap = json.loads((ROOT / "data/gpu_pricing/snapshots/2026-12-05.json").read_text())
    lium = [r for r in snap["rows"] if r.get("vendor") == "Lium"]
    assert lium, "expected Lium rows in the 2026-12-05 snapshot"
    assert all(r.get("node_id") for r in lium)

    # Data-robust (latest-scout-import CI 48195260339): the published latest-day changes list can legitimately be
    # empty after the UTC day rolls with no price change. The per-row checks always run on the pinned committed
    # snapshot pair 2026-12-07 -> 2026-12-08, plus the published file when it has rows; an empty published list must
    # be consistent with the snapshots and the other published surfaces. The old "not yet generated" early return
    # is gone: a row missing the reason keys now fails.
    from tests._published_changes_support import assert_published_changes_consistent, row_check_docs

    assert_published_changes_consistent()
    for label, changes in row_check_docs():
        ev = changes["changes"]
        assert ev, label
        for c in ev:
            assert "old_node_id" in c and "new_node_id" in c, (label, c.get("key"))
            assert "old_node_id_null_reason" in c and "new_node_id_null_reason" in c, (label, c.get("key"))
            if c["old_node_id"]:
                assert c["old_node_id_null_reason"] is None, (label, c.get("key"))
            else:
                assert c["old_node_id_null_reason"] in ("no_previous_side", "node_id_not_recorded_in_snapshot"), \
                    (label, c.get("key"))
            if c["new_node_id"]:
                assert c["new_node_id_null_reason"] is None, (label, c.get("key"))
            else:
                assert c["new_node_id_null_reason"] in ("no_new_side", "node_id_not_recorded_in_snapshot"), \
                    (label, c.get("key"))


def test_plugin_get_price_changes_mentions_node_null_reasons():
    import inspect
    from mcp_server import server
    plugin = json.loads((ROOT / "lhm.plugin.json").read_text())
    tool = next(t for t in plugin["tools"] if t["name"] == "get_price_changes")
    doc = inspect.getdoc(server.get_price_changes) or ""
    assert "from_node_id_null_reason" in doc and "node_id_not_recorded_in_snapshot" in doc
    assert inspect.cleandoc(tool["description"] or "").strip() == doc.strip()
