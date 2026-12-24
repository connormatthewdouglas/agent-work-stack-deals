"""Homepage movers: honest snapshot-span heading and GPU-count labels on look-alike mover rows."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import home_page  # noqa: E402
from core.gpu_changes import change_title  # noqa: E402


def _c(vendor, gpu, tier, count, vram, change="down", old=1.15, new=0.21, pct=-81.7):
    return {
        "key": f"{vendor}|{gpu}|{tier}|{vram}|{count}", "vendor": vendor, "gpu": gpu, "tier": tier,
        "gpu_count": count, "change": change, "change_kind": "price", "composition_flag": None,
        "old_hourly_usd": old, "new_hourly_usd": new, "pct": pct, "source_url": "https://example.test/pricing",
    }


def _titles(rows):
    return [home_page.mover_title(c, lab, change_title(c)) for c, lab in zip(rows, home_page.mover_config_labels(rows))]


def test_one_day_span_keeps_since_yesterday():
    assert home_page.movers_heading("2026-12-23", "2026-12-24") == "What moved since yesterday"
    assert home_page.movers_heading("2026-12-15", "2026-12-16") == "What moved since yesterday"


def test_multi_day_span_names_baseline_date():
    h = home_page.movers_heading("2026-12-16", "2026-12-24")
    assert h == "What moved since 2026-12-16"
    assert "since yesterday" not in h
    assert home_page.movers_heading("2026-12-22", "2026-12-24") == "What moved since 2026-12-22"


def test_missing_or_unparseable_dates_fall_back():
    for prev, cur in [(None, "2026-12-24"), ("2026-12-16", None), ("", "2026-12-24"),
                      ("yesterday", "2026-12-24"), ("2026-13-40", "2026-12-24"),
                      ("2026-12-24", "2026-12-24"), ("2026-12-25", "2026-12-24")]:
        assert home_page.movers_heading(prev, cur) == "Recent price moves", (prev, cur)


def test_multi_gpu_rows_get_gpu_count_labels_and_unique_rows_stay_clean():
    rows = [
        _c("Runcrate", "RTX A4000", "On-demand instance (1x GPU)", 1, 16),
        _c("Runcrate", "RTX A4000", "On-demand instance (2x GPU)", 2, 16, new=0.22, pct=-80.9),
        _c("Runcrate", "RTX A4000", "On-demand instance (4x GPU)", 4, 16, new=0.22, pct=-80.9),
        _c("Runcrate", "RTX 3090", "On-demand instance (2x GPU)", 2, 24, old=0.42, new=0.23, pct=-45.2),
        _c("Verda (formerly DataCrunch)", "L40S", "Spot instance (1x GPU)", 1, 48, old=0.979, new=0.596, pct=-39.1),
    ]
    assert home_page.mover_config_labels(rows) == ["1×", "2×", "4×", "", ""]
    t = _titles(rows)
    assert t[0].startswith("RTX A4000 (1×) at Runcrate dropped 81.7%")
    assert t[1].startswith("RTX A4000 (2×) at Runcrate dropped 80.9%")
    assert t[2].startswith("RTX A4000 (4×) at Runcrate dropped 80.9%")
    assert t[3] == change_title(rows[3]) and t[4] == change_title(rows[4])
    assert len(set(t)) == len(t)


def test_same_vendor_and_gpu_with_different_counts_in_top_rows_are_labelled():
    rows = [
        _c("Runcrate", "RTX A4000", "On-demand instance (1x GPU)", 1, 16),
        _c("Runcrate", "L40S", "On-demand instance (2x GPU)", 2, 48, old=1.86, new=0.93, pct=-50.0),
        _c("Runcrate", "RTX A4000", "On-demand instance (2x GPU)", 2, 16, new=0.22, pct=-80.9),
    ]
    assert home_page.mover_config_labels(rows) == ["1×", "", "2×"]


def test_gpu_count_ties_fall_back_to_vram_then_tier():
    # Same count, different stated VRAM: GPU count plus VRAM.
    rows = [
        _c("Verda (formerly DataCrunch)", "A100 SXM", "Spot instance (1x GPU)", 1, 80, old=1.292, new=0.827, pct=-36.0),
        _c("Verda (formerly DataCrunch)", "A100 SXM", "Spot instance (1x GPU)", 1, 40, old=0.866, new=0.604, pct=-30.3),
    ]
    assert home_page.mover_config_labels(rows) == ["1×, 80GB", "1×, 40GB"]
    # Same count and VRAM, different tier: GPU count, VRAM and tier.
    rows = [
        _c("Verda (formerly DataCrunch)", "L40S", "Spot instance (1x GPU)", 1, 48, old=0.979, new=0.596, pct=-39.1),
        _c("Verda (formerly DataCrunch)", "L40S", "On-demand instance (1x GPU)", 1, 48, old=1.2, new=0.9, pct=-25.0),
    ]
    labs = home_page.mover_config_labels(rows)
    assert labs == ["1×, 48GB, Spot instance (1x GPU)", "1×, 48GB, On-demand instance (1x GPU)"]
    assert len(set(_titles(rows))) == 2


def test_identical_titles_never_survive_when_rows_share_vendor_and_gpu():
    rows = [
        _c("Lium", "RTX 4090", "Marketplace spot node (interruptible)", 1, 24, pct=-20.0),
        _c("Lium", "RTX 4090", "Marketplace secure node", 1, 24, pct=-20.0),
    ]
    assert change_title(rows[0]) == change_title(rows[1])
    assert len(set(_titles(rows))) == 2


def _moved_section(html):
    m = re.search(r'<section aria-labelledby="moved">(.*?)</section>', html, re.S)
    assert m, "homepage movers section missing"
    return m.group(1)


def test_rendered_homepage_heading_matches_snapshot_span():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    sec = _moved_section(html)
    h2 = re.search(r'<h2 id="moved">(.*?)</h2>', sec).group(1)
    ch = json.loads((ROOT / "api" / "v1" / "gpu-price-changes.json").read_text(encoding="utf-8"))
    assert h2 == home_page.movers_heading(ch["previous_date"], ch["date"])
    from datetime import date
    span = (date.fromisoformat(ch["date"]) - date.fromisoformat(ch["previous_date"])).days
    if span > 1:
        assert h2 == f"What moved since {ch['previous_date']}"
        assert "since yesterday" not in sec
    elif span == 1:
        assert h2 == "What moved since yesterday"


def test_rendered_homepage_mover_rows_are_distinct_and_labelled():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    sec = _moved_section(html)
    texts = re.findall(r"<li><a [^>]*>(.*?)</a></li>", sec)
    assert len(texts) == len(set(texts)), texts
    ch = json.loads((ROOT / "api" / "v1" / "gpu-price-changes.json").read_text(encoding="utf-8"))
    moved = [c for c in ch["changes"] if c["change"] in ("down", "up")][:5]
    import html as htmlmod
    expected = [htmlmod.escape(_t, quote=True) for _t in _titles(moved)]
    # html.escape in the generator may or may not escape quotes the same way; compare unescaped too.
    got = [htmlmod.unescape(t) for t in texts]
    assert got == _titles(moved), (got, expected)
    groups = {}
    for c in moved:
        groups.setdefault((c["vendor"], c["gpu"]), []).append(c)
    for (vendor, gpu), members in groups.items():
        if len(members) > 1 and len({m.get("gpu_count") for m in members}) == len(members):
            for m in members:
                assert any(g.startswith(f"{gpu} ({m['gpu_count']}×) at {vendor}") for g in got), (gpu, m["gpu_count"], got)
