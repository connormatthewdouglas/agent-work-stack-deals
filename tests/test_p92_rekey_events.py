"""P92 (tianxin-assistant, Brain #1726): explicit rekey events in history.json changes[]."""
import copy
import json
from pathlib import Path

from core import gpu_history as H
from core.deals import gpu_history_view, price_changes
from core.rekey_events import build_rekey_events, is_rekey

ROOT = Path(__file__).resolve().parents[1]


def _row(key, price=1.0, verified="2026-12-01T00:00:00Z", node=None, status="ranked"):
    vendor, gpu, tier, vram, count = key.split("|")
    r = {"key": key, "vendor": vendor, "gpu": gpu, "tier": tier,
         "vram_gb": None if vram == "None" else int(vram), "gpu_count": int(count),
         "billing_unit": "hourly", "price_usd": price, "hourly_usd": price, "status": status,
         "verified_at": verified, "source_url": "https://example.com/p"}
    if node:
        r["node_id"] = node
    return r


def _snap(day, *rows):
    return {"schema": "x", "date": day, "rows": list(rows)}


def _stored(snap):
    """Mimic load_snapshots: remember the stored key, then apply the committed read-time corrections."""
    s = copy.deepcopy(snap)
    for row in s["rows"]:
        row["stored_key"] = row["key"]
        row["tier"] = H.TIER_ALIASES.get(row["tier"], row["tier"])
        row["key"] = H.series_key(row["vendor"], row["gpu"], row["tier"], row["vram_gb"], row["gpu_count"])
    return s


def test_tier_label_rename_is_one_rekey_event_with_old_and_new_key():
    a = _stored(_snap("2026-10-28", _row("RunPod|A100 PCIe|Community Cloud|80|1", 1.19)))
    b = _stored(_snap("2026-10-29", _row("RunPod|A100 PCIe|On-demand (Community Cloud)|80|1", 1.19)))
    h = H.build_history([a, b])
    rk = [c for c in h["changes"] if is_rekey(c)]
    assert len(rk) == 1
    e = rk[0]
    assert e["old_key"] == "RunPod|A100 PCIe|Community Cloud|80|1"
    assert e["new_key"] == "RunPod|A100 PCIe|On-demand (Community Cloud)|80|1" == e["key"]
    assert e["at"] == "2026-10-29" == e["date"]
    assert e["reason"] == "tier_label_renamed" and e["proof"] == "canonical_key_unchanged"
    assert e["seq"] is None and e["seq_null_reason"] == "rekey_events_unsequenced"
    assert e["event_id"].endswith(":rekey")


def test_same_node_id_under_new_key_is_a_rekey():
    a = _snap("2026-12-04", _row("Lium|RTX A6000|Marketplace secure node|48|1", 0.42, node="ec0c"))
    b = _snap("2026-12-05", _row("Lium|RTX A6000|Marketplace secure node (lowest minimum bill)|48|1", 0.42, node="ec0c"),
              _row("Lium|RTX A6000|Marketplace secure node|48|4", 0.40, node="4a4a"))
    rk = [c for c in H.build_history([a, b])["changes"] if is_rekey(c)]
    assert len(rk) == 1
    assert rk[0]["proof"] == "same_node_id" and rk[0]["reason"] == "same_node_id"
    assert rk[0]["same_node"] is True
    assert rk[0]["old_key"].endswith("Marketplace secure node|48|1")


def test_unproven_family_pair_is_not_guessed_into_a_rekey():
    # Same family, one key leaving and one entering, no node id, no committed correction: not a rekey.
    a = _snap("2026-11-10", _row("Lium|B200|Marketplace secure node|180|8", 6.0))
    b = _snap("2026-11-11", _row("Lium|B200|Marketplace secure node|180|1", 6.0))
    assert [c for c in H.build_history([a, b])["changes"] if is_rekey(c)] == []


def test_different_node_ids_are_not_a_rekey():
    a = _snap("2026-12-04", _row("Lium|B200|Marketplace secure node|180|8", 6.0, node="aaa"))
    b = _snap("2026-12-05", _row("Lium|B200|Marketplace secure node|180|1", 6.0, node="bbb"))
    assert [c for c in H.build_history([a, b])["changes"] if is_rekey(c)] == []


def test_node_id_shared_across_a_gap_is_not_a_rekey():
    a = _snap("2026-12-04", _row("Lium|H100 SXM|Marketplace spot node (interruptible)|80|1", 2.0, node="n1"))
    gap = _snap("2026-12-05", _row("Other|H100|On-demand|80|1", 3.0))
    b = _snap("2026-12-06", _row("Lium|H100 SXM|Marketplace spot node (interruptible; lowest minimum bill)|80|1", 2.0,
                                 node="n1"))
    assert [c for c in H.build_history([a, gap, b])["changes"] if is_rekey(c)] == []


def test_old_key_still_present_is_not_a_rekey():
    a = _snap("2026-12-04", _row("Lium|X|A|80|1", 1.0, node="n1"))
    b = _snap("2026-12-05", _row("Lium|X|A|80|1", 1.0, node="n2"), _row("Lium|X|B|80|1", 1.0, node="n1"))
    assert [c for c in H.build_history([a, b])["changes"] if is_rekey(c)] == []


def test_price_move_rows_seqs_and_last_seq_are_unchanged_by_rekeys():
    a = _stored(_snap("2026-10-28", _row("RunPod|A100 PCIe|Community Cloud|80|1", 1.0), _row("V|H100|On-demand|80|1", 2.0)))
    b = _stored(_snap("2026-10-29", _row("RunPod|A100 PCIe|On-demand (Community Cloud)|80|1", 1.0),
                      _row("V|H100|On-demand|80|1", 2.5)))
    c = _stored(_snap("2026-10-30", _row("RunPod|A100 PCIe|On-demand (Community Cloud)|80|1", 1.2),
                      _row("V|H100|On-demand|80|1", 2.5)))
    h = H.build_history([a, b, c])
    pm = [x for x in h["changes"] if not is_rekey(x)]
    rk = [x for x in h["changes"] if is_rekey(x)]
    assert len(pm) == 2 and len(rk) == 1
    assert sorted(x["seq"] for x in pm) == [1, 2]
    assert h["last_seq"] == 2
    dates = [x["date"] for x in h["changes"]]
    assert dates == sorted(dates, reverse=True)
    # same-date placement: the rekey follows that date's price moves
    d29 = [x.get("event_type", "price") for x in h["changes"] if x["date"] == "2026-10-29"]
    assert d29 == ["price", "rekey"]


def test_mcp_since_returns_rekey_rows_and_cursor_skips_them():
    from core.ids import encode_cursor
    a = _stored(_snap("2026-10-28", _row("RunPod|A100 PCIe|Community Cloud|80|1", 1.0), _row("V|H100|On-demand|80|1", 2.0)))
    b = _stored(_snap("2026-10-29", _row("RunPod|A100 PCIe|On-demand (Community Cloud)|80|1", 1.0),
                      _row("V|H100|On-demand|80|1", 2.5)))
    h = H.build_history([a, b])
    r = price_changes(None, h, since="2026-10-28", kinds=["rekey"])
    assert len(r["changes"]) == 1
    row = r["changes"][0]
    assert row["direction"] == "rekey" and row["event_type"] == "rekey"
    assert row["old_key"] == "RunPod|A100 PCIe|Community Cloud|80|1" and row["seq"] is None
    cur, seen = encode_cursor(0, None), []
    while True:
        p = price_changes(None, h, cursor=cur, limit=10)
        seen += [x["event_id"] for x in p["changes"]]
        if not p.get("has_more"):
            break
        cur = p["next_cursor"]
    assert len(seen) == 1 and not any(e.endswith(":rekey") for e in seen)


def test_include_history_view_separates_rekeys():
    a = _snap("2026-12-04", _row("Lium|RTX A6000|Marketplace secure node|48|1", 0.42, node="ec0c"))
    b = _snap("2026-12-05", _row("Lium|RTX A6000|Marketplace secure node (lowest minimum bill)|48|1", 0.42, node="ec0c"))
    view = gpu_history_view(H.build_history([a, b]), "RTX A6000", [])
    assert view["recent_changes"] == []
    assert len(view["recent_rekeys"]) == 1 and view["recent_rekeys"][0]["reason"] == "same_node_id"


def test_watch_candidates_exclude_rekeys():
    from hosted.src import watch as W
    a = _snap("2026-12-04", _row("Lium|RTX A6000|Marketplace secure node|48|1", 0.42, node="ec0c"))
    b = _snap("2026-12-05", _row("Lium|RTX A6000|Marketplace secure node (lowest minimum bill)|48|1", 0.30, node="ec0c"))
    h = H.build_history([a, b])
    assert any(is_rekey(c) for c in h["changes"])
    evs = W.candidate_events(None, h, "2026-12-05")
    assert all(e["direction"] in W.KINDS for e in evs)


def test_published_history_has_proven_rekeys_and_unchanged_price_moves():
    pub = json.loads((ROOT / "api/v1/gpu-prices/history.json").read_text())
    built = H.build_history(H.load_snapshots())
    pm = [c for c in built["changes"] if not is_rekey(c)]
    pub_pm = [c for c in pub["changes"] if not is_rekey(c)]
    assert pm == pub_pm
    assert built["series"] == pub["series"]
    assert built["last_seq"] == len(pm)
    rk = [c for c in pub["changes"] if is_rekey(c)]
    # Gauge P92 review N1: rekeys rebuilt from the committed snapshots must equal the published rekeys.
    assert [c for c in built["changes"] if is_rekey(c)] == rk
    assert built["changes"] == pub["changes"]
    for e in rk:
        assert e["old_key"] and e["new_key"] and e["at"] == e["date"] and e["reason"] and e["proof"]
        assert e["seq"] is None
    seqs = [c["seq"] for c in pub["changes"] if isinstance(c.get("seq"), int)]
    assert sorted(seqs) == list(range(1, len(seqs) + 1))
