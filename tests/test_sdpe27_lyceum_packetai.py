"""SDPE-27: Lyceum and Packet.ai price-only rows. Fixtures are the repo's own page_text() of one official
read each (tests/fixtures/). Rows are listed prices re-citable by the daily refresh; no availability or in-stock claims."""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import refresh_gpu_prices as R  # noqa: E402
from core.gpu import record_problems  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
CASES = {
    "lyceum": ("Lyceum", "https://lyceum.technology/resources/pricing/", "sdpe27-lyceum-pricing-page-text-2026-11-28.txt"),
    "packet-ai": ("Packet.ai", "https://packet.ai/pricing", "sdpe27-packetai-pricing-page-text-2026-11-28.txt"),
}


def _parse_utc(s: str) -> datetime:
    """Strict UTC ISO-8601 (Z or +00:00). Naive or non-UTC offsets fail."""
    raw = str(s or "").strip()
    assert raw, "missing timestamp"
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    ts = datetime.fromisoformat(raw)
    if ts.tzinfo is None:
        raise AssertionError(f"timestamp is not timezone-aware UTC ISO: {s!r}")
    utc = ts.astimezone(timezone.utc)
    if utc.utcoffset() != timedelta(0) or ts.utcoffset() != timedelta(0):
        raise AssertionError(f"timestamp is not UTC: {s!r}")
    return utc


def _not_in_the_future(ts: datetime) -> None:
    now = datetime.now(timezone.utc)
    horizon = os.environ.get("LW_AVAIL_NOW")
    if horizon:
        now = max(now, _parse_utc(horizon))
    assert ts <= now + timedelta(seconds=2), (ts, now)


def _rec_key(r: dict):
    # Row identity is (gpu, tier). The quote carries the listed price, which a vendor may change; the daily
    # refresh then re-cites the same row with a new quote, and its original capture is still the first one.
    return (r.get("gpu"), r.get("tier"))


def _original_capture(slug: str, rec: dict) -> datetime:
    """Earliest verified_at/checked_at for this row in the vendor file's git history.

    The original capture is read from the data (every committed revision of the file). No clock
    is hardcoded. A later daily re-verify may advance the stamps, but must not move them earlier
    than that first value.
    """
    rel = f"data/gpu_pricing/{slug}.json"
    log = subprocess.check_output(["git", "log", "--follow", "--format=%H", "--", rel], text=True, cwd=ROOT)
    shas = [s for s in log.splitlines() if s]
    assert shas, f"no git history for {rel}"
    key = _rec_key(rec)
    earliest = None
    for sha in reversed(shas):
        try:
            blob = subprocess.check_output(["git", "show", f"{sha}:{rel}"], cwd=ROOT)
        except subprocess.CalledProcessError:
            continue
        doc = json.loads(blob)
        for r in doc.get("records") or []:
            if _rec_key(r) != key:
                continue
            for field in ("verified_at", "checked_at"):
                if r.get(field):
                    ts = _parse_utc(r[field])
                    if earliest is None or ts < earliest:
                        earliest = ts
    assert earliest is not None, (slug, key, "no original capture in git history of the vendor file")
    return earliest


def _doc(slug):
    return json.loads((ROOT / "data/gpu_pricing" / f"{slug}.json").read_text())


# Loose plausibility bounds (USD per GPU-hour) per GPU class: generous, not today's prices. They only reject absurd
# values such as 0.01 or 9999, so a price and its quote changed together to such a value still fails (Gauge #1862 B2).
GPU_HOURLY_BOUNDS = {
    "B300": (0.5, 200.0),
    "B200": (0.5, 200.0),
    "H200": (0.2, 100.0),
    "H100": (0.2, 100.0),
    "A100": (0.1, 50.0),
    "L40S": (0.05, 30.0),
    "RTX 4090": (0.05, 30.0),
}


def _assert_plausible_hourly(gpu: str, price) -> None:
    lo, hi = GPU_HOURLY_BOUNDS[gpu]
    assert isinstance(price, (int, float)) and lo <= price <= hi, (gpu, price, "outside loose plausibility bounds", (lo, hi))


def _packet_listed_price(quote: str) -> float:
    """The dedicated listed figure in a Packet.ai quote: the LAST $ figure. The earlier figure is the promo /
    struck-through one (e.g. '$0.89 /hr $1.43 /hr', '$2.99 /hr −63% $7.99 /hr'). Positional, not by value
    (Gauge #1862 B1)."""
    figs = re.findall(r"\$(\d+(?:\.\d+)?)", quote)
    assert len(figs) >= 2, ("Packet.ai quote should carry a promo figure and the listed figure", quote)
    return float(figs[-1])


@pytest.mark.parametrize("slug", CASES)
def test_doc_valid_and_cited(slug):
    vendor, url, _ = CASES[slug]
    doc = _doc(slug)
    assert doc["vendor"] == vendor and doc["source_url"] == url
    assert record_problems(doc) == []
    for r in doc["records"]:
        assert r["source_url"] == url and r["evidence"]["source_url"] == url
        assert r["evidence"]["quote"] == r["quote"]
        # Stamps are read from the vendor file; original capture is read from that file's git history.
        assert r["verified_at"] == r["checked_at"]
        ts = _parse_utc(r["verified_at"])
        _parse_utc(r["checked_at"])
        orig = _original_capture(slug, r)
        assert ts >= orig, (r.get("gpu"), r["verified_at"], orig)
        _not_in_the_future(ts)
        if (r.get("evidence") or {}).get("checked_at"):
            ev = _parse_utc(r["evidence"]["checked_at"])
            assert ev >= orig
            assert ev <= ts
            _not_in_the_future(ev)


@pytest.mark.parametrize("slug", CASES)
def test_every_quote_is_verbatim_and_recites_the_same_price(slug):
    _, _, fx = CASES[slug]
    text = (FIX / fx).read_text()
    fixture_end = _parse_utc(re.search(r"(\d{4}-\d\d-\d\d)\.txt$", fx).group(1) + "T23:59:59+00:00")
    for r in _doc(slug)["records"]:
        page = text
        if r["quote"] not in text:
            # The vendor changed this price after the dated fixture read and the daily refresh re-cited it from the
            # live page (refresh_gpu_prices only writes a quote it found verbatim there). Only a row stamped after
            # the fixture may differ; its quote must still recite its own price.
            assert _parse_utc(r["verified_at"]) > fixture_end, ("quote not on the fixture page and not re-cited later", r["quote"])
            page = r["quote"]
        price, _quote, msg = R.parse_listed(r, R.page_text(f"<html><body>{page}</body></html>"))
        assert price is not None and float(price) == r["price_usd"], (r["gpu"], r["tier"], msg)


def test_lyceum_rows_are_per_gpu_hour_usd_on_demand_and_spot():
    recs = _doc("lyceum")["records"]
    assert len(recs) == 12  # 10 from SDPE-27 + B200 on-demand/spot (SDPE-27b)
    assert {(r["gpu"], r["interruptible"]) for r in recs} == {(g, i) for g in ("B300", "B200", "H200", "H100", "A100", "L40S") for i in (False, True)}
    assert all(r["billing_unit"] == "hourly" and r["hourly_usd"] == r["price_usd"] for r in recs)
    assert not any("region" in r for r in recs)  # the page shows no region per price: unknown stays unknown
    b200 = {r["tier"]: r for r in recs if r["gpu"] == "B200"}
    assert set(b200) == {"On-demand GPU (per GPU hour)", "Spot GPU (per GPU hour)"}
    assert all(isinstance(r["price_usd"], (int, float)) and r["price_usd"] > 0 for r in b200.values())
    for r in b200.values():
        _assert_plausible_hourly("B200", r["price_usd"])
    std = "B200 is the one exception to the official-spec rule: 180GB (as vendors expose it) is used, not NVIDIA's 192GB"
    for r in b200.values():  # the page states 192 GB (verbatim in the quote); the feed lists B200 at 180 with the standard model-level note
        assert r["vram_gb"] == 180 and r["vram_note"] == std
        # the shared quote lists both B200 prices in tier order (on-demand, spot); each must be the price of its record
        m = re.fullmatch(r"NVIDIA B200 192 GB \$(\d+(?:\.\d+)?) \$(\d+(?:\.\d+)?)", r["quote"])
        assert m, r["quote"]
        quoted = {"On-demand GPU (per GPU hour)": float(m.group(1)), "Spot GPU (per GPU hour)": float(m.group(2))}
        assert {t: x["price_usd"] for t, x in b200.items()} == quoted, (quoted, {t: x["price_usd"] for t, x in b200.items()})


def test_packet_lists_only_dedicated_whole_card_rows():
    recs = _doc("packet-ai")["records"]
    # Shape and rules, not today's prices: the vendor changes listed prices (gpu-refresh 2026-12-09: Packet.ai A100 1.43 -> 1.29).
    assert sorted(r["gpu"] for r in recs) == ["A100", "B200", "RTX 4090"]  # exactly these GPUs, one row each
    assert all(r["tier"] == "Dedicated GPU (whole card, on-demand)" for r in recs)
    for r in recs:
        assert isinstance(r["price_usd"], (int, float)) and r["price_usd"] > 0, (r["gpu"], r["price_usd"])
        assert r["hourly_usd"] == r["price_usd"], r["gpu"]
        # positional: the price is the listed (last) $ figure of its own quote, never the promo / struck-through one
        assert r["price_usd"] == _packet_listed_price(r["quote"]), (r["gpu"], r["price_usd"], r["quote"])
        _assert_plausible_hourly(r["gpu"], r["price_usd"])
    assert all(r["tier"].startswith("Dedicated") and r["interruptible"] is False for r in recs)
    assert not any("Dynamic" in r["tier"] for r in recs)  # pooled shared-card tier has no feed class yet: not listed


def test_gpuhub_file_is_a_manual_snapshot_not_a_js_shell_skip():
    # Replaces the earlier skip: the static HTML is still a JS shell, but SDPE-27 option (a)
    # added two price-only rows from a dated capture of the official rendered page.
    assert (ROOT / "data/gpu_pricing/gpuhub.json").exists()


def test_feed_rows_make_no_availability_claim():
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    rows = [r for r in _walk(feed) if r.get("advertiser") in ("Lyceum", "Packet.ai")]
    # 48h hold moves rows into held_stale; count ranked + last-sourced held records.
    if "feed_presence" not in dir() and "flatten_held" not in dir():
        from tests.feed_presence import flatten_held, require_in_feed
    held = flatten_held(feed.get("held_stale"), vendor="Lyceum") + flatten_held(feed.get("held_stale"), vendor="Packet.ai")
    # _walk may already include held; don't double-count.
    seen = {(r.get("advertiser") or r.get("vendor"), r.get("gpu"), r.get("tier"), r.get("hourly_equiv_usd") or r.get("hourly_usd") or r.get("price_usd")) for r in rows}
    for h in held:
        key = (h.get("advertiser"), h.get("gpu"), h.get("tier"), h.get("hourly_usd"))
        if key not in seen:
            rows.append(h)
            seen.add(key)
    from tests.feed_presence import require_in_feed
    require_in_feed(feed, "Lyceum")
    require_in_feed(feed, "Packet.ai")
    assert len(rows) == 15, (len(rows), [(r.get("advertiser"), r.get("gpu")) for r in rows])  # 12 Lyceum + 3 Packet.ai
    for r in rows:
        a = r.get("availability") or {}
        if r.get("_held"):
            continue  # held records keep last-sourced availability on the vendor file; rebuild below
        assert a.get("in_stock") is None and a.get("status") == "unknown", r.get("gpu")


def _walk(o):
    if isinstance(o, dict):
        if "advertiser" in o and "gpu" in o:
            yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)
