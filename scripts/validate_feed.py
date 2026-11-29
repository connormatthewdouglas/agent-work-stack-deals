#!/usr/bin/env python3
"""Validate the public deal feed. Exit non-zero on any error (blocks deploy in CI).

Checks:
  - deals.json conforms to schema.json (JSON Schema 2020-12) + timestamp parsing
  - no private commission/payout/compliance keys or values anywhere in public output
  - /api/v1/deals.json is /deals.json with core.deals.cite_guard applied (unsourced prices null)
  - sitemap.xml URLs are on https://thelanternworks.com, no github.io hardcodes in public files
  query.feed_url must be the primary https://thelanternworks.com/deals.json; query.feed_mirror_url is optional (the old gist mirror is gone)
  --gist / --gist-strict : retired no-ops (accepted so leftover CI invocations stay green; nothing is fetched)
  --links  : redeem_url link check, excluding referral/affiliate URLs (403/429/405/timeouts = warning; 404/410/DNS/5xx-after-retries = error)
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import generate_seo_pages as gen  # noqa: E402
from core.referrals import has_ref_code  # noqa: E402

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36 LanternWorksLinkCheck/1.0"
SOFT_STATUSES = {401, 403, 405, 406, 409, 425, 429, 451, 999}  # bot walls / rate limits: warn only
# Pages that intentionally reference the old host (redirect stubs). Keep empty unless needed.
GITHUB_IO_ALLOW: set[str] = set()

errors: list[str] = []
warnings: list[str] = []


def err(m: str) -> None:
    errors.append(m)
    print(f"ERROR: {m}")


def warn(m: str) -> None:
    warnings.append(m)
    print(f"WARN:  {m}")


def check_schema(feed: dict) -> None:
    try:
        import jsonschema
    except ImportError:
        err("jsonschema not installed (pip install jsonschema)")
        return
    schema = json.loads((ROOT / "schema.json").read_text(encoding="utf-8"))
    v = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    for e in sorted(v.iter_errors(feed), key=lambda e: list(e.absolute_path)):
        err(f"schema: {'/'.join(map(str, e.absolute_path)) or '$'}: {e.message[:200]}")
    if feed.get("schema_version") != schema.get("x-schema-version"):
        err(f"schema_version {feed.get('schema_version')} != schema.json x-schema-version {schema.get('x-schema-version')}")
    ids = [d.get("id") for d in feed.get("deals", [])]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        err(f"duplicate deal ids: {sorted(dup)[:10]}")
    deals = feed.get("deals", [])
    for d in deals:
        if d.get("offer_type") not in gen.OFFER_TYPES:
            err(f"{d.get('id')}.offer_type missing/invalid: {d.get('offer_type')!r} (allowed: {', '.join(gen.OFFER_TYPES)})")
        # Truthfulness: nothing may claim verification without a verified_at timestamp.
        if d.get("offer_type") in ("verified_discount", "free_tier", "trial") and not d.get("verified_at") and not d.get("example"):
            err(f"{d.get('id')}: offer_type {d.get('offer_type')} claims verification and requires verified_at (re-verify or use listed_discount/standard_referral)")
        page = ROOT / "deals" / gen.slug_for(d["id"]) / "index.html"
        if page.exists():
            html_text = page.read_text(encoding="utf-8")
            if not d.get("verified_at") and "Verified-on:" in html_text:
                err(f"{d.get('id')}: deal page shows Verified-on but verified_at is null")
            if d.get("verified_at") and f"Verified-on: {str(d['verified_at'])[:10]}" not in html_text:
                err(f"{d.get('id')}: deal page Verified-on date does not match verified_at")
    from collections import Counter
    dist = Counter(d.get("offer_type") for d in deals)
    print("offer_type " + " ".join(f"{k}={dist.get(k, 0)}" for k in gen.OFFER_TYPES))
    n_ver = sum(1 for d in deals if d.get("verified_at"))
    n_upd = sum(1 for d in deals if d.get("updated_at"))
    # Coverage is reported, never failed on: null means "not recorded", and dates are never invented.
    print(f"verified_at coverage={n_ver}/{len(deals)} ({100 * n_ver / max(1, len(deals)):.0f}%) null={len(deals) - n_ver}; "
          f"updated_at coverage={n_upd}/{len(deals)}")
    for d in deals:
        for k in ("updated_at", "verified_at", "expires_at"):
            val = d.get(k)
            if val is None:
                continue
            try:
                datetime.fromisoformat(val.replace("Z", "+00:00"))
            except (ValueError, AttributeError):
                err(f"{d.get('id')}.{k}: not ISO-8601: {val!r}")


def check_private(feed: dict) -> None:
    for leak in gen.find_private_leaks(feed):
        err(f"private leak in deals.json: {leak}")
    private = gen.load_private_model()
    public = [p for p in ROOT.rglob("*") if p.is_file() and p.suffix in (".html", ".json", ".xml", ".txt", ".md")
              and ".git" not in p.parts and "scripts" not in p.parts]
    try:
        gen.assert_outputs_clean(public, private)
    except SystemExit as e:
        err(str(e))
    print(f"private_check files={len(public)} private_model={'present' if private else 'absent'}")


def check_static() -> None:
    a, b = (ROOT / "deals.json").read_bytes(), (ROOT / "api/v1/deals.json").read_bytes() if (ROOT / "api/v1/deals.json").exists() else b""
    if gen.api_v1_bytes(a) != b:
        err("api/v1/deals.json is not deals.json + cite_guard (run scripts/generate_seo_pages.py)")
    sm = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    locs = re.findall(r"<loc>([^<]+)</loc>", sm)
    off = [u for u in locs if not u.startswith(gen.BASE + "/")]
    if off:
        err(f"sitemap has {len(off)} URLs not on {gen.BASE}: {off[:3]}")
    if len(set(locs)) != len(locs):
        err("sitemap has duplicate URLs")
    print(f"sitemap_urls={len(locs)}")
    for p in ROOT.rglob("*"):
        if not p.is_file() or ".git" in p.parts or p.suffix not in (".html", ".json", ".xml", ".txt", ".md", ".py", ".yml"):
            continue
        rel = str(p.relative_to(ROOT))
        if rel in GITHUB_IO_ALLOW or rel == "scripts/validate_feed.py" or rel.startswith("scripts/test_url_migration"):
            continue
        if "github.io" in p.read_text(encoding="utf-8", errors="replace"):
            err(f"github.io hardcode in {rel}")


def check_compliance(feed: dict) -> None:
    """Pulled listings (affiliate-terms conflicts) must be absent everywhere; plain-link and
    manual-signup listings must render as required."""
    ids = {d["id"] for d in feed["deals"]}
    for i in ids:
        if gen.is_pulled(i):
            err(f"pulled listing present in deals.json (sha256 {hashlib.sha256(i.encode()).hexdigest()[:12]})")
    for d in (ROOT / "deals").iterdir():
        if d.is_dir() and gen.is_pulled(f"deal-{d.name}"):
            err(f"pulled listing page still exists: deals/{hashlib.sha256(d.name.encode()).hexdigest()[:12]}")
    sm = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    for slug in re.findall(r"/deals/([^/<]+)/", sm):
        if gen.is_pulled(f"deal-{slug}"):
            err("pulled listing URL in sitemap.xml")
    for d in feed["deals"]:
        page = ROOT / "deals" / gen.slug_for(d["id"]) / "index.html"
        if not page.exists():
            continue
        html = page.read_text(encoding="utf-8")
        if d["id"] in gen.NO_COUPON_WORDING_IDS:
            if d.get("promo_code"):
                err(f"{d['id']}: promo_code not allowed (plain link only)")
            text = re.sub(r"<[^>]+>", " ", re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S))
            if re.search(r"coupon|discount|promo", text, re.I):
                err(f"{d['id']}: coupon/discount wording on a plain-link-only page")
        if d.get("signup") == "manual_only" and "Manual signup only" not in html:
            err(f"{d['id']}: manual_only signup note missing from deal page")


def fetch(url: str, method: str = "GET", timeout: int = 20) -> tuple[int | None, str]:
    req = urllib.request.Request(url, method=method, headers={"User-Agent": UA, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if method == "GET":
                r.read(2048)
            return r.status, ""
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:  # DNS, TLS, timeout
        return None, f"{type(e).__name__}: {str(e)[:120]}"


PRIMARY_FEED_URL = "https://thelanternworks.com/deals.json"


def check_feed_urls(feed: dict) -> None:
    """Require the primary feed URL; do not require or fetch query.feed_mirror_url (gist retired)."""
    n_err = len(errors)
    q = feed.get("query")
    if not isinstance(q, dict):
        err("query object missing")
        return
    feed_url = q.get("feed_url")
    if feed_url != PRIMARY_FEED_URL:
        err(f"query.feed_url must be {PRIMARY_FEED_URL}, not {feed_url!r}")
    # feed_mirror_url may be absent or present; it is never required and never fetched.
    mirror = q.get("feed_mirror_url", None)
    if "feed_mirror_url" in q and not isinstance(mirror, str):
        err(f"query.feed_mirror_url if present must be a string, not {type(mirror).__name__}")
    if len(errors) == n_err:
        print("feed_url=ok feed_mirror_url=optional")


def check_link(url: str) -> tuple[str, str, str]:
    last = ""
    for attempt in range(3):
        status, why = fetch(url, "GET")
        if status is not None and status < 400:
            return "ok", url, str(status)
        if status in SOFT_STATUSES:
            return "soft", url, str(status)
        if status in (404, 410):
            return "error", url, str(status)
        last = str(status) if status else why
        time.sleep(2 * (attempt + 1))
    # persistent 5xx or network errors after retries
    return ("error" if (last and last[:1] == "5") or "NameResolution" in last or "gaierror" in last else "soft"), url, last


def _is_referral_redeem(deal: dict) -> bool:
    """True when redeem_url is a disclosed affiliate/referral link (must not be auto-fetched)."""
    url = deal.get("redeem_url") or ""
    return bool(deal.get("affiliate") or deal.get("referral_url") or has_ref_code(url))


def check_links(feed: dict) -> None:
    # Brain #829: never GET/HEAD referral or affiliate URLs (auto-loading can count as cookie stuffing).
    urls = sorted({d["redeem_url"] for d in feed["deals"] if d.get("redeem_url") and not _is_referral_redeem(d)})
    skipped = sum(1 for d in feed["deals"] if d.get("redeem_url") and _is_referral_redeem(d))
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(check_link, urls))
    n_ok = sum(1 for r in results if r[0] == "ok")
    for kind, url, why in results:
        if kind == "soft":
            warn(f"link {why}: {url}")
        elif kind == "error":
            err(f"link {why}: {url}")
    print(f"links_checked={len(urls)} skipped_referral={skipped} ok={n_ok} soft={sum(r[0]=='soft' for r in results)} errors={sum(r[0]=='error' for r in results)}")


def check_gpu_index() -> None:
    """T21: gpu-price-index.json shape: values null or > 0, vendors >= 1 when set, dates == snapshot dates,
    monthly basis == round(median * 730, 2), license present."""
    p = ROOT / "api" / "v1" / "gpu-price-index.json"
    if not p.exists():
        err("api/v1/gpu-price-index.json missing"); return
    idx = json.loads(p.read_text(encoding="utf-8"))
    if (idx.get("license") != "CC-BY-4.0") or not idx.get("attribution"):
        err("gpu-price-index: license/attribution missing")
    snaps = sorted(f.stem for f in (ROOT / "data" / "gpu_pricing" / "snapshots").glob("*.json"))
    if [d["date"] for d in idx.get("history", [])] != snaps:
        err("gpu-price-index: history dates != snapshot dates")
    for d in idx.get("history", []):
        for s, v in d["series"].items():
            m = v.get("median_usd_per_gpu_hour")
            if m is None:
                continue
            if not m > 0 or (v.get("min_usd_per_gpu_hour") or 0) <= 0 or v.get("vendors", 0) < 1:
                err(f"gpu-price-index {d['date']} {s}: bad value/vendors")
            if v.get("monthly_basis_usd") != round(m * 730, 2):
                err(f"gpu-price-index {d['date']} {s}: monthly_basis_usd != round(median*730, 2)")


FUTURE_SKEW_S = 180  # Gauge G6: no timestamp may be after the build time (+3 min clock skew)


def check_no_future_timestamps(now=None) -> None:
    from datetime import datetime, timezone
    now = now or datetime.now(timezone.utc)
    p = ROOT / "api" / "v1" / "gpu-prices.json"
    if not p.exists():
        return
    d = json.loads(p.read_text(encoding="utf-8"))

    def chk(where, v):
        if not isinstance(v, str) or len(v) < 19 or v[4] != "-" or v[10] != "T":
            return
        try:
            t = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        if (t - now).total_seconds() > FUTURE_SKEW_S:
            err(f"future timestamp: {where} = {v} (build time {now.isoformat(timespec='seconds')})")

    for k in ("feed_updated_at", "prices_verified_through"):
        chk(k, d.get(k))
    for r in d.get("rates") or []:
        for k in ("verified_at", "checked_at"):
            chk(f"{r.get('advertiser')} {r.get('gpu')} {k}", r.get(k))
        chk(f"{r.get('advertiser')} {r.get('gpu')} evidence.checked_at", (r.get("evidence") or {}).get("checked_at"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gist", action="store_true", help="retired: gist mirror is gone; accepted as a no-op")
    ap.add_argument("--gist-strict", action="store_true", help="retired: accepted as a no-op")
    ap.add_argument("--links", action="store_true", help="link-check non-referral redeem URLs")
    a = ap.parse_args()
    feed = json.loads((ROOT / "deals.json").read_text(encoding="utf-8"))
    print(f"deals={len(feed.get('deals', []))}")
    check_schema(feed)
    check_private(feed)
    check_static()
    check_gpu_index()
    check_no_future_timestamps()
    check_compliance(feed)
    check_feed_urls(feed)
    if a.gist or a.gist_strict:
        print("gist_parity=skipped (gist mirror retired; query.feed_mirror_url is not required)")
    if a.links:
        check_links(feed)
    print(f"\nRESULT: {len(errors)} error(s), {len(warnings)} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
