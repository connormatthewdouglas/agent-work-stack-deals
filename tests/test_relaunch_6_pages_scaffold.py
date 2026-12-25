"""Scaffolding for the six relaunch pages (Pulse 2026-12-24 drafts 02, 03, 05-08).

Default build: every page gated off, nothing written. Activated against fixture data: all six render with
the right structure, canonical, meta, sitemap entries and hub links.
"""
from __future__ import annotations

import copy
import json
import re
import shutil
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from html import unescape
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import generate_seo_pages as gen  # noqa: E402
import relaunch_pages as rp  # noqa: E402
import vendor_sample_reports as vsr  # noqa: E402
from core import repo_links as _rl  # noqa: E402  (privacy checks exempt only the public repo URL)

BASE = "https://thelanternworks.com"
SLUGS = {
    "everxcloud-vendor": "reports/vendors/everxcloud",
    "everxcloud-compare": "compare/everxcloud-gpu-prices",
    "p05": "compare/h100-vs-h200-vs-b200-hourly-cost",
    "p06": "compare/l40s-vs-rtx-5090-24-7-inference",
    "p07": "compare/a100-vs-h100-vs-l40s-hourly-cost",
    "p08": "compare/rtx-4090-vs-5090-vs-pro-6000-blackwell",
}
NOW = rp.parse_ts(json.loads((ROOT / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))["feed_updated_at"]) + timedelta(days=5)  # more than 48 h after the committed feed

VENDOR_COPY = """---
title: "EverXCloud GPU pricing: Premium, Marketplace, spot and fees"
meta_description: "EverXCloud GPU rental prices per GPU-hour from the Lantern Works feed."
h1: "EverXCloud GPU pricing"
---

# EverXCloud GPU pricing

**Short answer:** EverXCloud sells GPU rentals by the hour.

## GPU catalog and hourly prices

| GPU | $/GPU-hr |
|---|---|
| H100 SXM | $3.42 |

## Referral disclosure

Lantern Works has no affiliate link with EverXCloud. See the [affiliate disclosure](https://thelanternworks.com/disclosure/).
"""

COMPARE_COPY = """---
title: "EverXCloud vs other GPU cloud providers: prices compared"
meta_description: "EverXCloud prices set beside tracked providers' rates from the Lantern Works feed."
h1: "EverXCloud vs other GPU cloud providers"
---

# EverXCloud vs other GPU cloud providers

> **Read the dates first.** Each price shows its date.

## How to read the tables

- On-demand and spot are never mixed.

## On-demand

| GPU | EverXCloud Premium on-demand |
|---|---|
| H100 SXM 80 GB | $3.42 |

## Sources

- [Report a wrong price](https://thelanternworks.com/report-price/)
"""


def _registry() -> dict:
    return json.loads((ROOT / "data/relaunch/pages.json").read_text(encoding="utf-8"))


def _feed() -> dict:
    return json.loads((ROOT / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))


def _with_everx(feed: dict) -> dict:
    feed = copy.deepcopy(feed)
    src = next(r for r in feed["rates"] if r.get("gpu") == "H100 SXM" and r.get("gpu_count") == 1)
    for gpu, tier_class, px, ff in (("H100 SXM", "on-demand", 3.42, "SXM"), ("B200", "on-demand", 5.73, "SXM"),
                                    ("L40S", "interruptible", 0.55, "PCIe")):
        row = copy.deepcopy(src)
        row.update({"advertiser": "EverXCloud", "gpu": gpu, "canonical_model": gpu.split()[0], "tier_class": tier_class,
                    "hourly_equiv_usd": px, "price_usd": px, "form_factor": ff, "affiliate": False,
                    "interruptible": tier_class == "interruptible", "source_url": "https://everxcloud.ai/pricing.json"})
        feed["rates"].append(row)
    v = copy.deepcopy(feed["vendors"][0])
    v.update({"vendor": "EverXCloud", "source_url": "https://everxcloud.ai/pricing.json"})
    feed["vendors"].append(v)
    return feed


site_paths = {}


@pytest.fixture
def site(tmp_path):
    """Temp site root with the committed feed, the registry and the templates."""
    (tmp_path / "api/v1").mkdir(parents=True)
    shutil.copy(ROOT / "api/v1/gpu-prices.json", tmp_path / "api/v1/gpu-prices.json")
    shutil.copytree(ROOT / "data/relaunch", tmp_path / "data/relaunch")
    (tmp_path / "compare").mkdir()
    _draft(tmp_path)
    _ensure_vendor_report(tmp_path)
    return tmp_path


def _set_feed(site: Path, feed: dict) -> None:
    (site / "api/v1/gpu-prices.json").write_text(json.dumps(feed), encoding="utf-8")


def _draft(site: Path) -> None:
    """Fixture registries start with every entry in draft, whatever the committed registry says."""
    reg = _registry()
    for p in reg["pages"]:
        p["copy_status"] = "draft"
    (site / "data/relaunch/pages.json").write_text(json.dumps(reg), encoding="utf-8")


def _activate(site: Path, ids, copies=True) -> None:
    reg = json.loads((site / "data/relaunch/pages.json").read_text(encoding="utf-8"))
    for p in reg["pages"]:
        if p["id"] in ids:
            p["copy_status"] = "cleared"
    (site / "data/relaunch/pages.json").write_text(json.dumps(reg), encoding="utf-8")
    if copies:
        (site / "data/relaunch/copy").mkdir(exist_ok=True)
        if "everxcloud-vendor" in ids:
            (site / "data/relaunch/copy/everxcloud-vendor.md").write_text(VENDOR_COPY, encoding="utf-8")
        if "everxcloud-compare" in ids:
            (site / "data/relaunch/copy/everxcloud-compare.md").write_text(COMPARE_COPY, encoding="utf-8")


def _page(site: Path, pid: str) -> str:
    return (site / SLUGS[pid] / "index.html").read_text(encoding="utf-8")


def _vendor_report(site: Path) -> None:
    vsr.write_all(gen, site)


def _without_everx(feed: dict) -> dict:
    """Copy of the feed with every EverXCloud rate, held-stale row and vendor entry removed."""
    feed = copy.deepcopy(feed)
    feed["rates"] = [r for r in feed.get("rates") or [] if not rp.is_everx(r.get("advertiser"))]
    if "held_stale" in feed:
        feed["held_stale"] = [h for h in feed["held_stale"] or []
                              if not (isinstance(h, dict) and rp.is_everx(h.get("vendor")))]
    if "vendors" in feed:
        feed["vendors"] = [v for v in feed["vendors"] or []
                           if not (isinstance(v, dict) and rp.is_everx(v.get("vendor")))]
    return feed


def _ensure_vendor_report(site: Path) -> None:
    """Mirror the real build order: vendor_sample_reports.write_all runs before relaunch_pages.write_all,
    so when the fixture feed has EverXCloud rows its vendor sample report must already exist."""
    feed = json.loads((site / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))
    if rp.everx_in_feed(feed):
        _vendor_report(site)


# ------------------------------------------------------------------ registry and default build


def test_registry_lists_the_six_pulse_slugs_all_cleared():
    reg = _registry()
    assert {p["id"]: p["path"] for p in reg["pages"]} == SLUGS
    assert all(p["copy_status"] == "cleared" for p in reg["pages"])
    for name in ("everxcloud-vendor.md", "everxcloud-compare.md"):
        assert (ROOT / "data/relaunch/copy" / name).is_file(), name
    for p in reg["pages"]:
        if p["render"] == "template":
            assert (ROOT / p["template"]).is_file()


def test_draft_registry_writes_nothing(site):
    assert rp.write_all(gen, site, now=NOW) == []
    feed = json.loads((site / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))
    for pid, path in SLUGS.items():
        if pid == "everxcloud-vendor" and rp.everx_in_feed(feed):
            # The vendor sample report written by vendor_sample_reports stays; it must not be scaffold copy.
            assert (site / path / "index.html").is_file()
            assert rp.MARKER not in (site / path / "index.html").read_text(encoding="utf-8")
            continue
        assert not (site / path).exists(), path


LIVE = {
    "p05": "compare/h100-vs-h200-vs-b200-hourly-cost",
    "p06": "compare/l40s-vs-rtx-5090-24-7-inference",
    "p07": "compare/a100-vs-h100-vs-l40s-hourly-cost",
    "p08": "compare/rtx-4090-vs-5090-vs-pro-6000-blackwell",
}


def test_committed_build_publishes_cleared_evergreen_pages():
    sitemap = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    hub = (ROOT / "compare/index.html").read_text(encoding="utf-8")
    for pid, path in LIVE.items():
        assert (ROOT / path / "index.html").is_file(), pid
        assert sitemap.count(f"<loc>{BASE}/{path}/</loc>") == 1, pid
        assert hub.count(f'href="{BASE}/{path}/"') == 1, pid


def test_committed_everxcloud_pages_follow_feed_presence():
    feed = _feed()
    present = rp.everx_in_feed(feed)
    sitemap = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    for pid in ("everxcloud-vendor", "everxcloud-compare"):
        path = SLUGS[pid]
        if present:
            assert (ROOT / path / "index.html").is_file(), pid
            assert sitemap.count(f"<loc>{BASE}/{path}/</loc>") == 1, pid
        else:
            assert not (ROOT / path).exists(), pid
            assert f"{BASE}/{path}/" not in sitemap, pid
    if present:
        assert f'href="{BASE}/compare/everxcloud-gpu-prices/"' in (ROOT / "compare/index.html").read_text(encoding="utf-8")
        assert f'href="{BASE}/reports/vendors/everxcloud/"' in (ROOT / "reports/vendors/index.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("pid", list(LIVE))
def test_committed_evergreen_pages_are_clean(pid):
    t = (ROOT / LIVE[pid] / "index.html").read_text(encoding="utf-8")
    visible = unescape(re.sub(r"<[^>]+>", " ", t))
    for name in ("Scout", "Gauge", "Bjorn", "Atrium", "Pulse", "Mart"):
        assert not re.search(rf"\b{name}\b", t), (pid, name)
    assert not rp.PERSONAL_RE.search(_rl.strip_public_repo_urls(t))
    assert "{{" not in t
    assert "Refresh after the feed unfreezes" not in t
    assert "Stale price data" not in t
    assert "<h2>Feed freshness</h2>" in t
    assert "48 h" in visible
    assert not re.search(r"\b24 h(ours)?\b", visible)
    assert rp.MARKER in t


def test_evergreen_tables_match_pulse_refreshed_drafts_on_same_feed():
    """When Pulse's refreshed snapshot is available locally, tables and prose must match its filled 05-08 drafts."""
    pulse = Path("/workspace/pulse/reports/relaunch-2026-12-24")
    snap = pulse / "raw/live-1224/gpu-prices.json"
    if not snap.is_file():
        pytest.skip("Pulse refreshed snapshot not on this machine")
    feed = json.loads(snap.read_text(encoding="utf-8"), parse_float=Decimal)
    names = {
        "p05": "05-h100-vs-h200-vs-b200-hourly-cost",
        "p06": "06-l40s-vs-rtx-5090-24-7-inference",
        "p07": "07-a100-vs-h100-vs-l40s-hourly-cost",
        "p08": "08-rtx-4090-vs-5090-vs-pro-6000-blackwell",
    }
    for pid, n in names.items():
        filled = pulse / f"{n}.md"
        if feed["feed_updated_at"] not in filled.read_text(encoding="utf-8"):
            pytest.skip("Pulse drafts were filled from a different feed snapshot")
        ours = rp.fill_template((ROOT / "data/relaunch/templates" / f"{n}-template.md").read_text(encoding="utf-8"),
                                pid, feed, rp.parse_ts(feed["feed_updated_at"]))
        _, ours_body = rp.strip_draft_header(ours)
        _, their_body = rp.strip_draft_header(filled.read_text(encoding="utf-8"))
        # Requested wording fix (2026-12-24): "EverXCloud rows, once in the feed, are marked" -> "EverXCloud rows are marked".
        their_body = their_body.replace("EverXCloud rows, once in the feed, are marked", "EverXCloud rows are marked")
        norm = lambda x: [l.rstrip() for l in x.splitlines() if l.strip()]
        assert norm(ours_body) == norm(their_body), pid


def test_everxcloud_in_feed_alone_does_not_publish_unreviewed_compare_copy(site):
    _set_feed(site, _with_everx(_feed()))
    _vendor_report(site)
    assert rp.write_all(gen, site, now=NOW) == []
    assert (site / "reports/vendors/everxcloud/index.html").is_file()  # generated sample report, live feed data
    assert rp.MARKER not in (site / "reports/vendors/everxcloud/index.html").read_text(encoding="utf-8")
    for pid in ("everxcloud-compare", "p05", "p06", "p07", "p08"):
        assert not (site / SLUGS[pid]).exists(), pid


def test_cleared_compare_copy_waits_for_everxcloud_rows(site):
    _set_feed(site, _without_everx(_feed()))  # this case is "no EverXCloud rows", whatever the committed feed holds
    _activate(site, ["everxcloud-compare"])
    assert rp.write_all(gen, site, now=NOW) == []
    assert not (site / SLUGS["everxcloud-compare"]).exists()


def test_cleared_status_without_copy_file_stays_inactive(site):
    _activate(site, ["everxcloud-vendor", "everxcloud-compare"], copies=False)
    for f in (site / "data/relaunch/copy").glob("*.md"):
        f.unlink()
    _set_feed(site, _with_everx(_feed()))
    _vendor_report(site)
    assert rp.write_all(gen, site, now=NOW) == []
    assert not (site / SLUGS["everxcloud-compare"]).exists()


@pytest.mark.parametrize("everx", [False, True], ids=["no-everxcloud-rows", "everxcloud-rows"])
def test_fixture_build_works_with_and_without_everxcloud_rows(site, everx):
    """The temp-site fixture and relaunch writer behave the same whether the feed has 0 or some EverXCloud rows."""
    base = _without_everx(_feed())
    feed = _with_everx(base) if everx else base
    assert rp.everx_in_feed(feed) is everx
    _set_feed(site, feed)
    if not everx:  # drop any sample report the fixture made from a committed EverXCloud feed
        shutil.rmtree(site / SLUGS["everxcloud-vendor"], ignore_errors=True)
    _ensure_vendor_report(site)
    vendor = site / SLUGS["everxcloud-vendor"] / "index.html"
    assert vendor.is_file() is everx
    # Draft registry: nothing scaffolded, no error.
    assert rp.write_all(gen, site, now=NOW) == []
    for pid in ("everxcloud-compare", "p05", "p06", "p07", "p08"):
        assert not (site / SLUGS[pid]).exists(), pid
    # Cleared evergreen pages render either way.
    _activate(site, list(LIVE))
    rp.write_all(gen, site, now=NOW)
    for pid in LIVE:
        assert (site / SLUGS[pid] / "index.html").is_file(), pid
        assert "<h2>Feed freshness</h2>" in _page(site, pid), pid
    # Cleared EverXCloud compare copy publishes only when EverXCloud rows are in the feed.
    _activate(site, ["everxcloud-compare"])
    rp.write_all(gen, site, now=NOW)
    assert (site / SLUGS["everxcloud-compare"] / "index.html").is_file() is everx


def test_everxcloud_rows_without_vendor_sample_report_still_refused(site):
    """Guardrail kept: EverXCloud in the feed but no vendor sample report is still a refusal."""
    _set_feed(site, _with_everx(_without_everx(_feed())))
    shutil.rmtree(site / SLUGS["everxcloud-vendor"], ignore_errors=True)
    with pytest.raises(rp.ScaffoldError, match="vendor sample report was not generated"):
        rp.write_all(gen, site, now=NOW)


# ------------------------------------------------------------------ all six active


@pytest.fixture
def active_site(site):
    _set_feed(site, _with_everx(_feed()))
    _vendor_report(site)
    _activate(site, list(SLUGS))
    paths = rp.write_all(gen, site, now=NOW)
    site_paths[site] = paths
    return site


def test_all_six_render_when_active(active_site):
    for pid, path in SLUGS.items():
        assert (active_site / path / "index.html").is_file(), pid
    assert sorted(site_paths[active_site]) == sorted(p for k, p in SLUGS.items() if k != "everxcloud-vendor")


@pytest.mark.parametrize("pid", list(SLUGS))
def test_canonical_meta_and_h1(active_site, pid):
    t = _page(active_site, pid)
    url = f"{BASE}/{SLUGS[pid]}/"
    assert f'<link rel="canonical" href="{url}" />' in t
    assert '<meta name="robots" content="index,follow" />' in t
    title = unescape(re.search(r"<title>(.*?)</title>", t).group(1))
    desc = unescape(re.search(r'name="description" content="(.*?)"', t).group(1))
    assert title and desc and len(desc) <= 240
    assert t.count("<h1>") == 1
    assert 'property="og:title"' in t and 'name="twitter:card"' in t or 'property="og:url"' in t
    assert rp.MARKER in t
    assert not rp.DRAFT_RE.search(t.split("<body>", 1)[1])
    assert not rp.PERSONAL_RE.search(_rl.strip_public_repo_urls(t))
    ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', t, re.S).group(1))
    assert ld["@type"] == "BreadcrumbList" and ld["itemListElement"][-1]["item"] == url


def test_titles_and_descriptions_match_pulse_proposals(active_site):
    reg = {p["id"]: p for p in _registry()["pages"]}
    for pid in ("p05", "p06", "p07", "p08"):
        t = _page(active_site, pid)
        assert f"<title>{reg[pid]['title']}</title>" in t
        assert f'content="{reg[pid]["meta_description"]}"' in t
        assert f"<h1>{reg[pid]['h1']}</h1>" in t
    assert "<h1>EverXCloud GPU pricing</h1>" in _page(active_site, "everxcloud-vendor")
    assert "<h1>EverXCloud vs other GPU cloud providers</h1>" in _page(active_site, "everxcloud-compare")


SECTIONS = {
    "p05": ["Short answer", "Hardware specs (NVIDIA official sources, retrieved 2026-12-24)", "Price comparison by tier",
            "On-demand", "Spot / interruptible", "Community / marketplace (not on-demand, not spot)",
            "Other H100 / H200 variants (kept separate)", "Which GPU fits which workload", "Hidden costs to check",
            "Referral disclosure", "Data license"],
    "p06": ["Short answer", "Price comparison by tier", "Commitment plans (excluded from the tier tables)",
            "Hidden costs for 24/7 inference", "Referral disclosure", "Data license"],
    "p07": ["Short answer", "Price comparison by tier", "A100 40 GB (kept separate from A100 80 GB)",
            "EverXCloud on this page", "Hidden costs to check", "Referral disclosure", "Data license"],
    "p08": ["Short answer", "Price comparison by tier",
            "Separated rows (multi-GPU, reserved / monthly, shared slices, similar \"RTX 6000\" names)",
            "EverXCloud on this page", "Which card fits which workload", "Referral disclosure", "Data license"],
    "everxcloud-vendor": ["GPU catalog and hourly prices", "Referral disclosure"],
    "everxcloud-compare": ["How to read the tables", "On-demand", "Sources"],
}


@pytest.mark.parametrize("pid", list(SLUGS))
def test_sections_match_pulse_structure(active_site, pid):
    t = _page(active_site, pid)
    heads = [unescape(re.sub("<[^>]+>", "", h)) for h in re.findall(r"<h[23][^>]*>(.*?)</h[23]>", t)]
    for s in SECTIONS[pid]:
        assert s in heads, (pid, s, heads)
    assert "<table" in t


def test_template_tables_are_filled_from_fixture_feed(active_site):
    t = _page(active_site, "p05")
    assert "<th>GPU</th><th>Tier</th><th>Cheapest offer</th>" in t
    assert "Last verified (UTC)" in t
    assert "{{" not in t
    feed = json.loads((active_site / "api/v1/gpu-prices.json").read_text(), parse_float=Decimal)
    filled = rp.fill_template((ROOT / "data/relaunch/templates/05-h100-vs-h200-vs-b200-hourly-cost-template.md").read_text(),
                              "p05", feed, NOW)
    assert "EverXCloud (no referral)" in filled
    assert "EverXCloud (no referral)" in t
    assert "generate_comparisons.py" not in t
    assert "To refresh, run" not in t


def test_freshness_section_follows_build_clock_without_stale_banner(site):
    _activate(site, ["p06"])
    feed = _feed()
    rp.write_all(gen, site, now=rp.parse_ts(feed["feed_updated_at"]))
    t = _page(site, "p06")
    assert "Stale price data" not in t
    assert "This snapshot is less than 48 hours old." in t
    rp.write_all(gen, site, now=NOW)
    t = _page(site, "p06")
    assert "Stale price data" not in t
    assert "This snapshot is more than 48 hours old" in t
    assert "<h2>Feed freshness</h2>" in t


def test_related_links_only_to_active_pages(site):
    _activate(site, ["p05"])
    rp.write_all(gen, site, now=NOW)
    t = _page(site, "p05")
    assert f'href="{BASE}/compare/"' in t
    for pid in ("p06", "p07", "p08", "everxcloud-compare"):
        assert f"/{SLUGS[pid]}/" not in t


def test_related_links_between_active_pages(active_site):
    t = _page(active_site, "everxcloud-compare")
    for pid in ("everxcloud-vendor", "p05", "p06", "p07", "p08"):
        assert f'href="{BASE}/{SLUGS[pid]}/"' in t, pid


def test_internal_links_on_active_pages_resolve(active_site):
    # compare hub + vendor hub exist in the temp root only as dirs; check links into the repo tree instead.
    import check_internal_links as cil
    for pid in SLUGS:
        t = _page(active_site, pid)
        for href in re.findall(r'href="(https://thelanternworks\.com/[^"#?]*)"', t):
            path = href[len(BASE):]
            target = path.strip("/")
            if target in SLUGS.values() or target in ("compare", "reports/vendors", "reports", ""):
                continue
            assert cil.resolve(path), (pid, href)


def test_cleared_vendor_copy_replaces_sample_report_and_is_sitemapped(site):
    _set_feed(site, _with_everx(_feed()))
    _vendor_report(site)
    _activate(site, ["everxcloud-vendor"])
    paths = rp.write_all(gen, site, now=NOW)
    assert paths == []  # vendor_sample_reports already lists this path for the sitemap
    assert "<h1>EverXCloud GPU pricing</h1>" in _page(site, "everxcloud-vendor")


def test_deactivating_removes_scaffold_pages_but_keeps_vendor_sample_report(active_site):
    _draft(active_site)
    assert rp.write_all(gen, active_site, now=NOW) == []
    for pid in ("everxcloud-compare", "p05", "p06", "p07", "p08"):
        assert not (active_site / SLUGS[pid]).exists(), pid
    assert (active_site / "reports/vendors/everxcloud/index.html").is_file()


def test_sitemap_and_hubs_pick_up_active_pages():
    """Full generator run in a temp copy with all six activated and EverXCloud rows in the feed."""
    import os
    import subprocess
    tmp = Path(os.environ.get("PYTEST_TMP", "/tmp")) / f"relaunch-full-{os.getpid()}"
    if tmp.exists():
        shutil.rmtree(tmp)
    shutil.copytree(ROOT, tmp, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
    try:
        lam = json.loads((tmp / "data/gpu_pricing/lambda.json").read_text(encoding="utf-8"))
        doc = {k: copy.deepcopy(v) for k, v in lam.items() if k != "records"}
        doc.update({"vendor": "EverXCloud", "deal_id": None, "source_url": "https://everxcloud.ai/pricing.json"})
        for k in ("egress", "storage", "interruption"):
            doc["extras"][k]["source_url"] = "https://everxcloud.ai/pricing.json"
        doc["records"] = []
        for gpu, vram, px, ff, spot in (("H100 SXM", 80, 3.42, "SXM", False), ("B200", 180, 5.73, "SXM", False),
                                       ("L40S", 48, 0.55, "PCIe", True)):
            rec = copy.deepcopy(lam["records"][0])
            stamp = "2026-12-15T20:00:00+00:00"
            rec.update({"vendor": "EverXCloud", "gpu": gpu, "vram_gb": vram, "price_usd": px, "hourly_usd": px,
                        "interruptible": spot, "tier": "Spot (interruptible)" if spot else "On-demand", "form_factor": ff,
                        "quote": f"EverXCloud {gpu} ${px}", "source_url": "https://everxcloud.ai/pricing.json",
                        "checked_at": stamp, "verified_at": stamp})
            rec.pop("vram_note", None)
            rec["evidence"] = {"source_url": "https://everxcloud.ai/pricing.json", "quote": rec["quote"], "checked_at": stamp}
            doc["records"].append(rec)
        (tmp / "data/gpu_pricing/everxcloud.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
        _activate(tmp, list(SLUGS))
        env = dict(os.environ, LW_AVAIL_NOW=_feed()["feed_updated_at"])
        r = subprocess.run([sys.executable, "scripts/generate_seo_pages.py"], cwd=tmp, env=env,
                           capture_output=True, text=True, timeout=600)
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
        sitemap = (tmp / "sitemap.xml").read_text(encoding="utf-8")
        hub = (tmp / "compare/index.html").read_text(encoding="utf-8")
        vhub = (tmp / "reports/vendors/index.html").read_text(encoding="utf-8")
        for pid, path in SLUGS.items():
            assert (tmp / path / "index.html").is_file(), pid
            assert sitemap.count(f"<loc>{BASE}/{path}/</loc>") == 1, pid
        for pid in ("everxcloud-compare", "p05", "p06", "p07", "p08"):
            assert f'href="{BASE}/{SLUGS[pid]}/"' in hub, pid
        # No lw-price-block on these pages, so the hub lists them under tool and API comparisons.
        assert hub.count(f'href="{BASE}/compare/everxcloud-gpu-prices/"') == 1
        assert f'href="{BASE}/reports/vendors/everxcloud/"' in vhub
        assert "<h1>EverXCloud GPU pricing</h1>" in (tmp / "reports/vendors/everxcloud/index.html").read_text()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ Bjorn ask-kstfzr: no draft headers, no bot names, 48 h rule


def test_draft_header_lines_are_stripped():
    md = ("# Title\n\n**Proposed slug:** `/compare/x/`\n**Status:** Draft (not published).\n"
          "**Title tag (proposed):** T\n**Meta description (proposed):** D\n\nBody.\n")
    h1, body = rp.strip_draft_header(md)
    assert h1 == "Title" and body.strip() == "Body."
    meta, rest = rp.split_front_matter('---\ntitle: "T"\nstatus: "DRAFT (not published)."\nslug_note: "Proposed."\n---\n\n# H\n\nText.\n')
    assert "DRAFT" not in rest and "Proposed" not in rest


@pytest.mark.parametrize("pid", list(SLUGS))
def test_active_pages_have_no_draft_headers_or_bot_names(active_site, pid):
    t = _page(active_site, pid)
    visible = unescape(re.sub(r"<[^>]+>", " ", t))
    for name in ("Scout", "Gauge", "Bjorn", "Atrium", "Pulse", "Mart"):
        assert not re.search(rf"\b{name}\b", visible), (pid, name)
        assert not re.search(rf"\b{name}\b", t), (pid, name)
    for marker in ("Draft", "DRAFT", "not published", "Proposed slug", "proposed)", "{{", "generate_comparisons.py"):
        assert marker not in visible, (pid, marker)


def test_bot_name_in_cleared_copy_refuses_to_publish(site):
    _set_feed(site, _with_everx(_feed()))
    _vendor_report(site)
    _activate(site, ["p05", "everxcloud-compare"])
    (site / "data/relaunch/copy/everxcloud-compare.md").write_text(COMPARE_COPY + "\nReviewed by Gauge.\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="internal bot name"):
        rp.write_all(gen, site, now=NOW)


def test_draft_marker_in_cleared_copy_refuses_to_publish(site):
    _set_feed(site, _with_everx(_feed()))
    _vendor_report(site)
    _activate(site, ["everxcloud-compare"])
    (site / "data/relaunch/copy/everxcloud-compare.md").write_text(
        COMPARE_COPY + "\n<!-- POST-UNFREEZE-REFRESH -->\nValue: {{LW_FEED_UPDATED_AT_AFTER_UNFREEZE}}\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="draft marker"):
        rp.write_all(gen, site, now=NOW)


def test_stale_threshold_is_48h_degraded_hours():
    from core import data_age
    assert rp.STALE_HOURS == Decimal(data_age.DEGRADED_HOURS) == Decimal(48)
    feed = _feed()
    fu = rp.parse_ts(feed["feed_updated_at"])
    from datetime import timedelta
    assert rp.feed_state(feed, fu + timedelta(hours=48))[0] is False
    assert rp.feed_state(feed, fu + timedelta(hours=48, seconds=1))[0] is True


@pytest.mark.parametrize("pid", ["p05", "p06", "p07", "p08"])
def test_template_pages_use_48h_wording(site, pid):
    _activate(site, [pid])
    rp.write_all(gen, site, now=NOW)
    t = unescape(_page(site, pid))
    assert "48 h" in t
    assert "more than 48 hours old" in t  # fixture build clock NOW is days after the fixture feed
    assert "24 h" not in t and "24 hours" not in t
    assert "Refresh after the feed unfreezes" not in t
    assert "Stale price data" not in t
    assert "frozen / stale" not in t


# ------------------------------------------------------------------ EverXCloud pages regenerate from the live feed

EVERX_PAGES = ("everxcloud-compare", "everxcloud-vendor")


def _live_everx_feed() -> dict:
    feed = _feed()
    assert rp.everx_in_feed(feed), "committed feed must carry EverXCloud rows for this check"
    return feed


def _drop_one_everx_row(feed: dict, new_ts: str) -> dict:
    feed = copy.deepcopy(feed)
    idx = [i for i, r in enumerate(feed["rates"]) if rp.is_everx(r.get("advertiser"))]
    # drop one EverXCloud on-demand row whose GPU is also listed by another provider, so tables change visibly
    drop = next(i for i in idx if feed["rates"][i].get("tier_class") == "on-demand")
    del feed["rates"][drop]
    feed["feed_updated_at"] = new_ts
    return feed


def _visible(t: str) -> str:
    return unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<script.*?</script>", "", t, flags=re.S)))


def test_everxcloud_pages_regenerate_when_feed_changes(site):
    base = _live_everx_feed()
    n0 = sum(1 for r in base["rates"] if rp.is_everx(r.get("advertiser")))
    _activate(site, list(SLUGS), copies=False)
    _set_feed(site, base)
    _vendor_report(site)
    rp.write_all(gen, site, now=rp.parse_ts(base["feed_updated_at"]))
    before = {pid: _visible(_page(site, pid)) for pid in EVERX_PAGES}
    assert f"EverXCloud rows in the feed: {n0}" in before["everxcloud-compare"]

    new_ts = "2026-12-25T03:15:00Z"
    changed = _drop_one_everx_row(base, new_ts)
    n1 = sum(1 for r in changed["rates"] if rp.is_everx(r.get("advertiser")))
    assert n1 == n0 - 1
    _set_feed(site, changed)
    _vendor_report(site)
    rp.write_all(gen, site, now=rp.parse_ts(new_ts))
    for pid in EVERX_PAGES:
        t = _page(site, pid)
        vis = _visible(t)
        assert new_ts in t, pid
        everx_row_ts = {r.get("verified_at") for r in changed["rates"]} | {r.get("checked_at") for r in changed["rates"]}
        if base["feed_updated_at"] not in everx_row_ts:
            assert base["feed_updated_at"] not in t, pid
        else:
            assert f"feed_updated_at {base['feed_updated_at']}" not in t, pid
        assert "15:31:44Z" not in t, pid
        assert "10:31 AM ET" not in vis, pid
    cmp_vis = _visible(_page(site, "everxcloud-compare"))
    assert f"EverXCloud rows in the feed: {n1}" in cmp_vis
    assert f"EverXCloud rows in the feed: {n0}" not in cmp_vis
    ven_vis = re.sub(r"\s+", " ", _visible(_page(site, "everxcloud-vendor")))
    assert f"price feed ({n1} rows as of feed_updated_at {new_ts})" in ven_vis
    assert f"tracks {n1} EverXCloud rows" in ven_vis
    assert f"tracks {n0} EverXCloud rows" not in ven_vis
    assert f"({n0} rows as of" not in ven_vis


def test_committed_everxcloud_pages_match_committed_feed():
    feed = _live_everx_feed()
    fu = feed["feed_updated_at"]
    n = sum(1 for r in feed["rates"] if rp.is_everx(r.get("advertiser")))
    for pid in EVERX_PAGES:
        t = (ROOT / SLUGS[pid] / "index.html").read_text(encoding="utf-8")
        assert fu in t, pid
        if fu != "2026-12-24T15:31:44Z":
            assert "15:31:44Z" not in t, pid
    assert f"EverXCloud rows in the feed: {n}" in _visible((ROOT / SLUGS["everxcloud-compare"] / "index.html").read_text(encoding="utf-8"))
    assert f"tracks {n} EverXCloud rows" in re.sub(r"\s+", " ", _visible(
        (ROOT / SLUGS["everxcloud-vendor"] / "index.html").read_text(encoding="utf-8")))


def test_everxcloud_compare_matches_cleared_copy_on_its_snapshot():
    """On the snapshot the cleared copy was built from, the live render must reproduce that copy."""
    snap = Path("/workspace/pulse/reports/relaunch-2026-12-24/raw/live-1224/gpu-prices.json")
    cleared = ROOT / "data/relaunch/copy/everxcloud-compare.md"
    if not snap.is_file():
        pytest.skip("snapshot not on this machine")
    feed = json.loads(snap.read_text(encoding="utf-8"), parse_float=Decimal)
    ref = cleared.read_text(encoding="utf-8")
    if feed["feed_updated_at"] not in ref:
        pytest.skip("cleared copy was built from a different snapshot")
    norm = lambda x: [l.rstrip() for l in rp.strip_draft_header(rp.split_front_matter(x)[1])[1].splitlines() if l.strip()]
    ours = norm(rp.build_everx_compare_md(feed))
    theirs = [l.replace(", retrieved 2026-12-24.", ", snapshot date 2026-12-24.") for l in norm(ref)]
    assert ours == theirs


def test_no_once_in_the_feed_wording():
    files = list((ROOT / "data/relaunch").rglob("*.md")) + [ROOT / SLUGS[p] / "index.html" for p in SLUGS]
    for f in files:
        if f.is_file():
            assert "once in the feed" not in f.read_text(encoding="utf-8").lower(), f
    for pid in ("p07", "p08"):
        assert "EverXCloud rows are marked" in (ROOT / SLUGS[pid] / "index.html").read_text(encoding="utf-8"), pid
