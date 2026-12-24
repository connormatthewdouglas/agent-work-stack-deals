"""The /methodology/ page explains the three distinct age rules and matches the code constants."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _const(name: str, rel: str) -> int:
    src = (ROOT / rel).read_text(encoding="utf-8")
    return int(re.search(rf"^{name}\s*=\s*(\d+)", src, re.M).group(1))


def _section() -> str:
    page = (ROOT / "methodology" / "index.html").read_text(encoding="utf-8")
    start = page.index('<h3 id="age-rules">')
    end = page.index('<h2 id="stock-expiry">', start)
    return page[start:end]


def test_methodology_lists_three_age_rules():
    sec = _section()
    assert "Three different age rules" in sec
    for label in ("Build-time hold", "Read-time ordering", "Release-gate check"):
        assert label in sec, label
    assert "Frosty" not in sec


def test_methodology_age_limits_match_code_constants():
    sec = _section()
    degraded = _const("DEGRADED_HOURS", "core/data_age.py")
    stale_days = _const("STALE_DAYS", "core/gpu.py")
    warn = _const("FEED_WARN_H", "tests/release_gate/t41_staleness.py")
    fail = _const("STALE_FAIL_H", "tests/release_gate/t41_staleness.py")
    build = sec[sec.index("Build-time hold"): sec.index("Read-time ordering")]
    read = sec[sec.index("Read-time ordering"): sec.index("Release-gate check")]
    gate = sec[sec.index("Release-gate check"):]
    assert f"older than {degraded} hours is moved to <code>held_stale</code>" in build
    assert f"keeps its prices for {stale_days} days ({stale_days * 24} hours)" in build
    assert "manual_snapshot" in build
    assert f"<code>degraded</code> (older than {degraded} hours)" in read
    assert "<code>stale_fallback</code>" in read
    assert f"older than {stale_days * 24} hours is not ranked" in read
    assert f"older than {warn} hours gives a warning" in gate
    assert f"older than {fail} hours" in gate
    assert "<code>feed_updated_at</code>" in gate


def test_methodology_names_every_manual_snapshot_vendor():
    import json
    sec = _section()
    names = []
    for f in (ROOT / "data" / "gpu_pricing").glob("*.json"):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(doc, dict) and doc.get("manual_snapshot"):
            names.append(doc.get("vendor") or f.stem)
    assert names
    for n in names:
        assert n in sec, n


def test_held_bullet_matches_48h_hold_and_7_day_manual_exception():
    page = (ROOT / "methodology" / "index.html").read_text(encoding="utf-8")
    held = page[page.index('<h2 id="held">'): page.index('<h3 id="age-rules">')]
    degraded = _const("DEGRADED_HOURS", "core/data_age.py")
    stale_days = _const("STALE_DAYS", "core/gpu.py")
    assert f"Not re-verified for {degraded} hours (daily and batch prices):" in held
    assert f"Manual-snapshot vendors are the exception and are held after {stale_days} days." in held
    assert 'href="#age-rules"' in held
    assert "Not re-verified for 7 days" not in page
