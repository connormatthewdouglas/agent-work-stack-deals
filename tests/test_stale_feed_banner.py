"""Feed-level stale banner: build-time (>48 h at build) and browser read-time (>48 h after a frozen build)."""
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import stale_feed_banner as sfb  # noqa: E402

FEED = json.loads((ROOT / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))
STAMP = FEED["feed_updated_at"]
FEED_T = datetime.fromisoformat(STAMP.replace("Z", "+00:00"))
LIMIT = timedelta(hours=sfb.DEGRADED_HOURS)
NODE = shutil.which("node")


def _targets():
    return [p.relative_to(ROOT).as_posix() for p in sfb.target_pages(ROOT)]


def _banner(t: str) -> str:
    m = re.search(r'<div id="feed-stale-banner"[^>]*>', t)
    assert m, "banner missing"
    return m.group(0)


def test_threshold_is_degraded_hours():
    assert sfb.DEGRADED_HOURS == 48
    assert sfb.LIMIT_MS == 48 * 3600 * 1000


def test_targets_cover_homepage_and_comparison_pages():
    t = _targets()
    assert "index.html" in t and "gpu/price-comparison/index.html" in t
    assert "gpu/h100-rental-price/index.html" in t
    assert "gpu/cheapest-h100-rental/index.html" in t
    assert len(t) >= 30


def test_committed_fresh_build_has_hidden_banner_and_current_copy():
    for rel in _targets():
        t = (ROOT / rel).read_text(encoding="utf-8")
        b = _banner(t)
        assert f'data-feed-updated-at="{STAMP}"' in b, rel
        assert 'role="alert"' in b, rel
        assert " hidden" in b, rel
        assert f"Feed stale since <time datetime=\"{STAMP}\">" in t, rel
        assert "<!-- feed-stale-js -->" in t, rel
        assert "refreshed regularly" in t, rel
        assert "Not re-verified" not in t
    home = (ROOT / "index.html").read_text(encoding="utf-8")
    assert ">Today's spread (per GPU-hour, USD)</span>" in home
    assert home.index("</nav>") < home.index(sfb.BEGIN) < home.index("<h1>")
    h1 = re.search(r"<h1>([^<]*)</h1>", (ROOT / "gpu/h100-rental-price/index.html").read_text(encoding="utf-8"))
    assert h1 and " today" not in h1.group(1) and "prices checked " in h1.group(1)


def _copy_site(dst: Path) -> None:
    (dst / "api/v1").mkdir(parents=True)
    shutil.copy(ROOT / "api/v1/gpu-prices.json", dst / "api/v1/gpu-prices.json")
    shutil.copy(ROOT / "index.html", dst / "index.html")
    for sub in ("gpu", "cost", "compare"):
        shutil.copytree(ROOT / sub, dst / sub)


def test_build_time_stale_shows_banner_and_drops_current_claims(tmp_path):
    _copy_site(tmp_path)
    assert sfb.inject(tmp_path, now=FEED_T + LIMIT + timedelta(seconds=1)) == len(_targets())
    for rel in _targets():
        t = (tmp_path / rel).read_text(encoding="utf-8")
        assert " hidden" not in _banner(t), rel
        assert t.count(sfb.BEGIN) == 1 and t.count(sfb.JS_BEGIN) == 1, rel
        assert "refreshed regularly" not in re.sub(r'data-feed-fresh="[^"]*"', "", t), rel
        assert f"feed stale since {STAMP}" in t, rel
    home = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "Today's spread" not in re.sub(r'data-feed-fresh="[^"]*"', "", home)
    assert f"Price spread at the last feed update, {STAMP} (feed stale" in home
    h100 = (tmp_path / "gpu/h100-rental-price/index.html").read_text(encoding="utf-8")
    assert "<h1>Cheapest H100 rental among tracked providers (prices checked " in h100
    stale_once = {rel: (tmp_path / rel).read_text(encoding="utf-8") for rel in _targets()}
    sfb.inject(tmp_path, now=FEED_T + LIMIT + timedelta(days=3))
    assert all((tmp_path / rel).read_text(encoding="utf-8") == v for rel, v in stale_once.items())
    # back to a fresh build clock restores the fresh output exactly
    sfb.inject(tmp_path, now=FEED_T)
    assert all((tmp_path / rel).read_text(encoding="utf-8") == (ROOT / rel).read_text(encoding="utf-8") for rel in _targets())


def test_build_time_exactly_48h_is_not_stale(tmp_path):
    _copy_site(tmp_path)
    sfb.inject(tmp_path, now=FEED_T + LIMIT)
    assert " hidden" in _banner((tmp_path / "index.html").read_text(encoding="utf-8"))


NODE_HARNESS = r"""
const fs = require('fs');
const html = fs.readFileSync(process.argv[2], 'utf8');
const nowMs = Number(process.argv[3]);
const m = html.match(/<!-- feed-stale-js -->\n<script>([\s\S]*?)<\/script>/);
const tag = html.match(/<div id="feed-stale-banner"[^>]*>/)[0];
const stamp = tag.match(/data-feed-updated-at="([^"]+)"/)[1];
const banner = {hidden: /\shidden/.test(tag), getAttribute: k => k === 'data-feed-updated-at' ? stamp : null};
const spans = []; let x;
const rs = /data-feed-fresh="([^"]*)" data-feed-stale="([^"]*)">([^<]*)</g;
while ((x = rs.exec(html))) spans.push({f: x[1], s: x[2], textContent: x[3], getAttribute(k) { return k === 'data-feed-fresh' ? this.f : this.s; }});
const h1s = []; const rh = /<h1[^>]*>([^<]*)<\/h1>/g;
while ((x = rh.exec(html))) h1s.push({textContent: x[1]});
global.document = {getElementById: id => id === 'feed-stale-banner' ? banner : null,
  querySelectorAll: q => q === '[data-feed-fresh]' ? spans : (q === 'h1[data-feed-today]' ? h1s : [])};
const RealDate = Date; global.Date = class extends RealDate { static now() { return nowMs; } };
let timer = null; global.setTimeout = (f, ms) => { timer = ms; };
eval(m[1]);
const dec = s => s.replace(/&#x27;/g, "'").replace(/&amp;/g, '&');
console.log(JSON.stringify({hidden: banner.hidden, spans: spans.map(s => dec(s.textContent)), h1: h1s.map(h => h.textContent), timer}));
"""


def _run_node(rel: str, delta_ms: int) -> dict:
    import tempfile
    ms = int(FEED_T.timestamp() * 1000) + delta_ms
    with tempfile.TemporaryDirectory() as d:
        harness = Path(d) / "harness.js"
        harness.write_text(NODE_HARNESS, encoding="utf-8")
        out = subprocess.run([NODE, str(harness), str(ROOT / rel), str(ms)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(NODE is None, reason="node not installed")
@pytest.mark.parametrize("delta_ms,stale", [(0, False), (48 * 3600 * 1000, False), (48 * 3600 * 1000 + 1, True), (9 * 24 * 3600 * 1000, True)])
def test_client_side_banner_after_48h(delta_ms, stale):
    home = _run_node("index.html", delta_ms)
    assert home["hidden"] is (not stale)
    if stale:
        assert f"GPU prices, feed stale since {STAMP}, with each price's age shown" in home["spans"]
        assert any(s.startswith("Price spread at the last feed update") for s in home["spans"])
        assert not any("Today's spread" in s or "refreshed regularly" in s for s in home["spans"])
    else:
        assert "Today's spread (per GPU-hour, USD)" in home["spans"]
        assert any("refreshed regularly" in s for s in home["spans"])
    page = _run_node("gpu/h100-rental-price/index.html", delta_ms)
    assert page["hidden"] is (not stale)
    assert len(page["h1"]) == 1 and page["h1"][0].startswith("Cheapest H100 rental among tracked providers (prices checked ")
    assert "today" not in page["h1"][0]
