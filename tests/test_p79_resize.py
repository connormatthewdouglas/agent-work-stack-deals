"""P79: a node resize is one price-change row with change_kind, not removed+new."""
from __future__ import annotations

from core.gpu_changes import build_changes, change_kind_for, change_title, count_changes, family_key
from core.deals import price_changes


def _row(vendor, gpu, tier, vram, n, price, **kw):
    r = {"vendor": vendor, "gpu": gpu, "tier": tier, "vram_gb": vram, "gpu_count": n,
         "hourly_usd": price, "status": "ranked", "source_url": "https://lium.example/p",
         "verified_at": kw.pop("verified_at", "2026-11-29T00:00:00Z")}
    r["key"] = f"{vendor}|{gpu}|{tier}|{vram}|{n}"
    r.update(kw)
    return r


def _snaps(prev_rows, cur_rows):
    return [{"date": "2026-11-28", "rows": prev_rows}, {"date": "2026-11-29", "rows": cur_rows}]


def test_lium_resize_is_one_both_row_not_removed_plus_new():
    # Real 2026-11-28 → 2026-11-29 shape: H200 8x $3.50 became 1x $4.154.
    prev = [_row("Lium", "H200", "Marketplace secure node", 141, 8, 3.5, verified_at="2026-11-28T00:00:00Z")]
    cur = [_row("Lium", "H200", "Marketplace secure node", 141, 1, 4.154, verified_at="2026-11-29T00:00:00Z")]
    d = build_changes(_snaps(prev, cur))
    assert len(d["changes"]) == 1
    c = d["changes"][0]
    assert c["change"] == "up" and c["change_kind"] == "both"
    assert c["gpu_count"] == 1 and c["previous_gpu_count"] == 8
    assert c["previous_key"] == "Lium|H200|Marketplace secure node|141|8"
    assert c["key"] == "Lium|H200|Marketplace secure node|141|1"
    assert c["old_hourly_usd"] == 3.5 and c["new_hourly_usd"] == 4.154
    assert d["counts"]["up"] == 1 and d["counts"]["new"] == 0 and d["counts"]["removed"] == 0 and d["counts"]["resize"] == 0


def test_resize_only_same_hourly_is_change_resize():
    prev = [_row("Lium", "H100", "Marketplace secure node", 80, 8, 1.0)]
    cur = [_row("Lium", "H100", "Marketplace secure node", 80, 1, 1.0)]
    c = build_changes(_snaps(prev, cur))["changes"][0]
    assert c["change"] == "resize" and c["change_kind"] == "resize"
    assert c["previous_gpu_count"] == 8 and c["gpu_count"] == 1
    assert c["old_hourly_usd"] == 1.0 and c["new_hourly_usd"] == 1.0
    assert "node resized" in change_title(c) and "8x → 1x" in change_title(c)
    assert count_changes([c])["resize"] == 1
    assert count_changes([c])["up"] == 0 and count_changes([c])["down"] == 0


def test_unambiguous_pair_only_does_not_invent_matches():
    # Two sizes leave, one arrives: do not guess a pairing.
    prev = [_row("Lium", "H100", "Marketplace secure node", 80, 1, 1.0),
            _row("Lium", "H100", "Marketplace secure node", 80, 8, 0.9)]
    cur = [_row("Lium", "H100", "Marketplace secure node", 80, 4, 1.1)]
    d = build_changes(_snaps(prev, cur))
    kinds = sorted(c["change"] for c in d["changes"])
    assert kinds == ["new", "removed", "removed"]
    assert all(c["change_kind"] == "stock" for c in d["changes"])
    assert d["counts"]["new"] == 1 and d["counts"]["removed"] == 2 and d["counts"]["resize"] == 0


def test_distinct_lambda_sizes_are_not_collapsed():
    # 1x and 8x both present both days are two products, not a resize.
    prev = [_row("Lambda", "H100 SXM", "On-demand (8x GPU)", 80, 8, 2.0),
            _row("Lambda", "H100 SXM", "On-demand", 80, 1, 2.5)]
    cur = [_row("Lambda", "H100 SXM", "On-demand (8x GPU)", 80, 8, 1.8),
           _row("Lambda", "H100 SXM", "On-demand", 80, 1, 2.5)]
    d = build_changes(_snaps(prev, cur))
    assert len(d["changes"]) == 1
    assert d["changes"][0]["change"] == "down" and d["changes"][0]["change_kind"] == "price"
    assert "previous_gpu_count" not in d["changes"][0]


def test_same_key_price_move_is_change_kind_price():
    prev = [_row("A", "H100", "On-demand", 80, 1, 2.0)]
    cur = [_row("A", "H100", "On-demand", 80, 1, 1.5)]
    c = build_changes(_snaps(prev, cur))["changes"][0]
    assert c["change"] == "down" and c["change_kind"] == "price"
    assert "previous_gpu_count" not in c


def test_true_new_and_removed_are_stock():
    prev = [_row("A", "H100", "On-demand", 80, 1, 2.0)]
    cur = [_row("B", "A100", "On-demand", 80, 1, 1.0)]
    d = build_changes(_snaps(prev, cur))
    by = {c["change"]: c for c in d["changes"]}
    assert by["new"]["change_kind"] == "stock"
    assert by["removed"]["change_kind"] == "stock"


def test_mcp_daily_feed_passes_change_kind_and_kinds_resize():
    prev = [_row("Lium", "H100", "Marketplace secure node", 80, 8, 1.0)]
    cur = [_row("Lium", "H100", "Marketplace secure node", 80, 1, 1.0)]
    latest = build_changes(_snaps(prev, cur))
    rows = price_changes(latest, None, since=None)["changes"]
    assert rows[0]["change_kind"] == "resize" and rows[0]["direction"] == "resize"
    assert rows[0]["previous_gpu_count"] == 8
    only = price_changes(latest, None, since=None, kinds=["resize"])["changes"]
    assert len(only) == 1
    none = price_changes(latest, None, since=None, kinds=["down"])["changes"]
    assert none == []


def test_family_key_ignores_gpu_count():
    a = _row("Lium", "H200", "Marketplace secure node", 141, 8, 3.5)
    b = _row("Lium", "H200", "Marketplace secure node", 141, 1, 4.1)
    assert family_key(a) == family_key(b)
    assert change_kind_for(a, b) == "both"


def test_change_text_resize_pct_none_lium_5090_secure_node():
    """Real 2026-11-29 shape: Marketplace secure node 8 → 3, same hourly, pct is None."""
    import html
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "scripts"))
    import spec_pages

    class _Gen:
        esc = staticmethod(html.escape)

    k = "Lium|RTX 5090|Marketplace secure node|32|3"
    row = {
        "vendor": "Lium", "gpu": "RTX 5090", "tier": "Marketplace secure node",
        "change": "resize", "change_kind": "resize", "pct": None,
        "previous_gpu_count": 8, "gpu_count": 3,
        "old_hourly_usd": 0.5, "new_hourly_usd": 0.5, "key": k,
    }
    text = spec_pages.change_text(_Gen, {k: row}, k, "2026-11-28")
    assert text == "instance size changed 8x to 3x GPUs"
    assert "nodes" not in text
    price = {**row, "change": "up", "change_kind": "price", "pct": 25.0,
             "previous_gpu_count": None, "old_hourly_usd": 0.4}
    assert spec_pages.change_text(_Gen, {k: price}, k, "2026-11-28") == "up +25% since 2026-11-28"


def test_official_generate_seo_pages_succeeds_on_current_feed(tmp_path):
    import json
    import os
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    dst = tmp_path / "repo"
    shutil.copytree(root, dst, ignore=shutil.ignore_patterns(
        ".git", "__pycache__", ".pytest_cache", "node_modules"))
    stamp = json.loads((dst / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))["feed_updated_at"]
    env = os.environ.copy()
    env["LW_AVAIL_NOW"] = stamp
    r = subprocess.run(
        [sys.executable, "scripts/generate_seo_pages.py"],
        cwd=dst, env=env, capture_output=True, text=True, timeout=300,
    )
    assert r.returncode == 0, (r.stderr or r.stdout)[-2000:]
