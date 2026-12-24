"""Price-age rounding parity: threshold checks use the precise age, like the page JavaScript.

core.data_age used to compare the 0.1 h rounded display value (data_age_hours) against 48 h / 168 h /
max_data_age_hours. Rounding to 0.1 h moves a cutoff by up to 0.05 h (3 min), so for up to 3 minutes after a
row passed 48 h Python still treated it as fresh while the homepage JavaScript (scripts/home_page.py JS,
precise (now - verified_at) / 3600000 > 48) already treated it as degraded. data_age_hours itself stays
rounded to 0.1 h (display contract).
"""
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core import data_age
from core import gpu as core_gpu

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

FEED = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())
FEED_AT = datetime.fromisoformat(FEED["feed_updated_at"].replace("Z", "+00:00"))
NOW = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)


def _row(hours_old, vendor="V", price=1.0, now=NOW):
    ts = (now - timedelta(hours=hours_old)).isoformat().replace("+00:00", "Z")
    return {"advertiser": vendor, "gpu": "A100", "vram_gb": 80, "hourly_equiv_usd": price, "price_usd": price,
            "unit": "hour", "tier": "On-demand", "tier_class": "on-demand", "verified_at": ts, "checked_at": ts}


MIN = 1 / 60


@pytest.mark.parametrize("hours_old, display, degraded", [
    (48.0, 48.0, False),                 # exactly 48 h: not degraded (strict >)
    (48.0 + 1 * MIN, 48.0, True),        # 48 h 01 min: rounds to 48.0, precise > 48
    (48.0 + 2 * MIN, 48.0, True),        # 48 h 02 min: rounds to 48.0, precise > 48
    (48.0 + 3 * MIN, 48.0, True),        # exactly 48.05 h: rounds half-to-even to 48.0, precise > 48
    (48.0 + 4 * MIN, 48.1, True),        # rounds up to 48.1
    (48.0 - 1 * MIN, 48.0, False),       # just under: fresh
])
def test_degraded_uses_precise_age_display_stays_rounded(hours_old, display, degraded):
    f = data_age.age_fields(_row(hours_old), NOW)
    assert f["data_age_hours"] == display
    assert f["degraded"] is degraded
    assert data_age.lead_key(_row(hours_old), NOW)[0] is degraded


@pytest.mark.parametrize("hours_old, stale", [
    (168.0, False),
    (168.0 + 2 * MIN, True),
    (168.0 - 1 * MIN, False),
])
def test_stale_and_168h_cut_use_precise_age(hours_old, stale):
    row = _row(hours_old)
    assert data_age.age_fields(row, NOW)["stale"] is stale
    assert data_age.too_old(row, data_age.CURRENT_MAX_HOURS, NOW) is stale
    cur, old = data_age.split_current([row], None, NOW)
    assert (len(old) == 1) is stale


def test_max_data_age_filter_uses_precise_age():
    row = _row(24.0 + 2 * MIN)
    assert data_age.age_fields(row, NOW)["data_age_hours"] == 24.0
    assert data_age.too_old(row, 24.0, NOW) is True
    assert data_age.too_old(_row(24.0), 24.0, NOW) is False


def test_undated_row_unchanged():
    assert data_age.exact_age_hours({}, NOW) is None
    assert data_age.age_fields({}, NOW) == {"data_age_hours": None, "degraded": True, "stale": True}
    assert data_age.too_old({}, 48, NOW) is True


def test_build_hold_uses_precise_age():
    doc = {}  # auto-refresh vendor (not manual_snapshot)
    assert core_gpu._price_too_old(_row(48.0 + 2 * MIN), doc, NOW) is True
    assert core_gpu._price_too_old(_row(48.0), doc, NOW) is False
    assert core_gpu._price_too_old(_row(48.0 - 1 * MIN), doc, NOW) is False


def _js_home(feed_at: datetime, tmp_path) -> dict:
    import home_page
    src = re.search(r"<script>\s*(.*?)\s*</script>", home_page.JS, re.S).group(1)
    feed = dict(FEED, feed_updated_at=feed_at.isoformat().replace("+00:00", "Z"))
    runner = r'''
const fs = require("fs");
const feed = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const src = fs.readFileSync(process.argv[3], "utf8");
function cell(){ const strong = {textContent: ""}; return {textContent: "", querySelector: (s) => s === "strong" ? strong : null, _s: strong}; }
const rows = {};
for (const k of ["h100", "a100", "rtx-4090"]) {
  const c = {".lo": cell(), ".med": cell(), ".hi": cell(), ".n": cell(), ".who": cell()};
  rows[k] = {querySelector: (sel) => sel === ".lo strong" ? c[".lo"]._s : (c[sel] || null), _c: c};
}
global.document = {querySelectorAll: () => [], querySelector: (sel) => {
  const m = sel.match(/tr\[data-fam="([^"]+)"\]/); return m ? rows[m[1]] : null; }};
global.fetch = async () => ({ok: true, json: async () => feed});
eval(src);
(async () => {
  for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r));
  const out = {};
  for (const k in rows) { const c = rows[k]._c; out[k] = {med: c[".med"].textContent, n: c[".n"].textContent}; }
  process.stdout.write(JSON.stringify(out));
})();
'''
    fp, sp, rp = tmp_path / "feed.json", tmp_path / "home.js", tmp_path / "runner.js"
    fp.write_text(json.dumps(feed)); sp.write_text(src); rp.write_text(runner)
    p = subprocess.run(["node", str(rp), str(fp), str(sp)], capture_output=True, text=True, cwd=str(ROOT))
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


# Simulated clocks (feed clock = the JS clock, LW_AVAIL_NOW = the Python clock): the feed stamp plus five
# instants inside the ~3-minute windows just after rows cross 48 h (Runcrate A100 at ~48.03 h, the main
# 2026-12-14 15:00Z cohort, and a late RTX 4090 row).
SIM_TIMES = [
    FEED_AT,
    datetime(2026, 12, 16, 10, 31, 3, tzinfo=timezone.utc),
    datetime(2026, 12, 16, 14, 25, 3, tzinfo=timezone.utc),
    datetime(2026, 12, 16, 15, 2, 3, tzinfo=timezone.utc),
    datetime(2026, 12, 16, 15, 5, 3, tzinfo=timezone.utc),
    datetime(2026, 12, 17, 21, 24, 3, tzinfo=timezone.utc),
]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
@pytest.mark.parametrize("at", SIM_TIMES, ids=[t.strftime("%m%dT%H%M") for t in SIM_TIMES])
def test_homepage_python_median_matches_js_at_simulated_clocks(monkeypatch, tmp_path, at):
    import home_page
    from core.money import usd  # noqa: F401
    monkeypatch.setenv("LW_AVAIL_NOW", at.isoformat())
    py = {s["slug"]: s for s in home_page.spread(FEED["rates"])}
    js = _js_home(at, tmp_path)
    for k in ("h100", "a100", "rtx-4090"):
        assert js[k]["med"] == f"${py[k]['median']:.2f}", (k, at, py[k]["median"], js[k])
        assert js[k]["n"].startswith(str(py[k]["n"])), (k, at, py[k]["n"], js[k])


def test_a100_median_in_runcrate_rounding_window(monkeypatch):
    """2026-12-16T14:25:03Z: Runcrate A100 80GB is 48.03 h old. Rounded it reads 48.0 (fresh), precise > 48
    (degraded), so before the fix Python kept all 17 rows (median $1.75) while the JS kept 15 (median $1.49)."""
    import home_page
    at = datetime(2026, 12, 16, 14, 25, 3, tzinfo=timezone.utc)
    monkeypatch.setenv("LW_AVAIL_NOW", at.isoformat())
    # Historical Dec 16 clock on the captured Dec 15 feed (the live feed's Runcrate rows were re-read on Dec 24).
    dec15 = json.loads((ROOT / "tests" / "fixtures" / "dec15_price_gate" / "gpu-prices.json").read_text())
    assert dec15["feed_updated_at"] == "2026-12-15T23:53:03Z"
    rc = [r for r in dec15["rates"] if r["advertiser"] == "Runcrate" and r["gpu"].startswith("A100") and r.get("vram_gb") == 80]
    assert rc
    for r in rc:
        f = data_age.age_fields(r, at)
        assert f["data_age_hours"] == 48.0 and f["degraded"] is True
    a = {s["slug"]: s for s in home_page.spread(dec15["rates"])}["a100"]
    assert a["n"] == 15 and round(a["median"], 2) == 1.49
