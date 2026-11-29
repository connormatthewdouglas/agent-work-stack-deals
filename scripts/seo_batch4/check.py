#!/usr/bin/env python3
"""Check batch-4 per-vendor egress pages against refetch text, quotes, and the feed.

  python3 check.py                      # saved snapshot (default)
  python3 check.py --feed <path|URL>    # any gpu-prices.json
"""
from __future__ import annotations
import argparse, json, sys, urllib.error, urllib.request
from pathlib import Path
try:
    from .compute import DIR, fmt_et
    from . import vendors as V
    from . import build_pages as B
except ImportError:
    from compute import DIR, fmt_et
    import vendors as V
    import build_pages as B

# Default: the same checkout feed generate_seo_pages used to build the pages.
ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / "api" / "v1" / "gpu-prices.json"
REFETCH = DIR / "sources" / "refetch"
FORBIDDEN = ["github.com", "frosty", "connormatthewdouglas", "connor douglas", "delve", "agent-work-stack-deals", "gpuperhour", "getdeploying", "powergpu"]


def load(src):
    if src.startswith(("http://", "https://")):
        with urllib.request.urlopen(urllib.request.Request(src, headers={"User-Agent": "lw-page-check/1"}), timeout=60) as r:
            return json.loads(r.read().decode())
    return json.loads(Path(src).read_text())


def front(t):
    out = {}
    for ln in t[4:t.find("\n---\n", 4)].splitlines():
        if ":" in ln:
            k, v = ln.split(":", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def check_vendor(ven, prices, errs):
    path = DIR / "pages" / f"does-{ven['key']}-charge-egress" / "page.md"
    w = ven["key"]
    if not path.is_file():
        errs.append(f"{w}: missing page"); return
    t = path.read_text()
    low = t.lower()
    fm = front(t)
    meta = fm.get("meta_description") or ""
    if len(meta) > 160:
        errs.append(f"{w}: meta_description is {len(meta)} chars (>160)")
    if fm.get("slug") != ven["slug"]:
        errs.append(f"{w}: slug {fm.get('slug')!r}")
    if fm.get("feed_updated_at") != prices["feed_updated_at"]:
        errs.append(f"{w}: front-matter feed_updated_at {fm.get('feed_updated_at')!r} != feed {prices['feed_updated_at']!r}")
    if fm.get("vendor_pages_read") != V.ACCESS_DATE:
        errs.append(f"{w}: vendor_pages_read")
    if fmt_et(prices["feed_updated_at"]) not in t:
        errs.append(f"{w}: feed_updated_at (ET) missing")
    if ven["short"].split(".")[0] not in t and ven["short"][:80] not in t:
        # short answer should appear
        if ven["short"] not in t:
            errs.append(f"{w}: short answer text missing")
    for q in ven["quotes"]:
        if q["text"] not in t and V.norm(q["text"]) not in V.norm(t):
            errs.append(f"{w}: quote missing from page: {q['text'][:80]}")
        src = REFETCH / q["file"]
        if not src.is_file():
            errs.append(f"{w}: refetch file missing {q['file']}")
        elif V.norm(q["text"]) not in V.norm(src.read_text()):
            errs.append(f"{w}: quote not in refetch {q['file']}: {q['text'][:80]}")
        if q["url"] not in t:
            errs.append(f"{w}: quote URL missing {q['url']}")
    for u in ven["urls"]:
        if u not in t:
            errs.append(f"{w}: url missing {u}")
    if ven["answer_kind"] == "none":
        phrase = f"no published statement found as of {V.ACCESS_DATE}"
        if phrase not in low:
            errs.append(f"{w}: missing {phrase!r}")
    if ven.get("aws_map"):
        rates = json.loads((REFETCH / "aws_us_east_nvirginia_outbound.json").read_text())
        # usd() must not round 0.085 to $0.09
        if B.usd("0.0850000000") != "$0.085" or B.usd("0.0900000000") != "$0.09" or B.usd("0.0150") != "$0.0150" or B.usd("0.01") != "$0.01":
            errs.append(f"{w}: usd() is rounding or dropping published digits")
        for label, rec in rates["outbound"].items():
            money = B.usd(rec["price"])  # unrounded, significant digits from the source string
            if money not in t:
                errs.append(f"{w}: AWS map rate {label} {money} missing (source {rec['price']})")
        if rates["source_url"] not in t:
            errs.append(f"{w}: AWS map URL missing")
        n40 = next((ln for ln in t.splitlines() if ln.startswith("- Next 40 TB")), "")
        if "$0.085" not in n40 or "$0.09" in n40:
            errs.append(f"{w}: Next 40 TB line must print unrounded $0.085, got {n40!r}")
    # feed rows shown must match the feed
    rows = B.vendor_rows(prices, ven["advertiser"])
    shown, _ = B.pick_rows(rows, ven["show"])
    if not shown:
        errs.append(f"{w}: no feed rows selected")
    for r in shown:
        line_bits = (f"| {r['gpu']} | {r['tier']} | {r['price']} | {r['verified_et']} |")
        if line_bits not in t:
            errs.append(f"{w}: feed row missing/differed: {line_bits}")
        # referral flag on that line
        line = next((ln for ln in t.splitlines() if ln.startswith(f"| {r['gpu']} | {r['tier']} | {r['price']} |")), None)
        if line and ( "| Yes |" in line) != bool(r["referral"]):
            errs.append(f"{w}: referral flag mismatch for {r['gpu']} {r['tier']}")
    if ven.get("referral_vendor"):
        yes_lines = [ln for ln in t.splitlines() if ln.startswith("|") and "| Yes |" in ln]
        if not yes_lines:
            errs.append(f"{w}: expected a referral Yes in the rate table")
        if ven.get("offer_note") == "credit-only" and "credit-only" not in low:
            errs.append(f"{w}: missing credit-only offer_type note")
    # boilerplate
    for s in (V.HUB, V.H100_PAGE, "CC BY 4.0", "America/New_York", "not today's verified prices",
              "GPU-hour price only", "claude mcp add --transport http lantern-works-gpu-prices",
              "uvx lantern-works-deals-mcp", "compare_gpu_prices", '"gpu": "H100"',
              "affiliate disclosure", ", ".join(V.REFERRAL_VENDORS)):
        if s not in t and s.lower() not in low:
            errs.append(f"{w}: missing {s!r}")
    for s in FORBIDDEN + list(ven.get("must_not") or []):
        if s.lower() in low:
            errs.append(f"{w}: forbidden/dropped string {s!r}")
    if "today's verified" in low.replace("not today's verified", ""):
        errs.append(f"{w}: unscope 'today's verified' claim")
    disc = t.split("## Referral disclosure", 1)[1].split("## ", 1)[0] if "## Referral disclosure" in t else ""
    if "rows below" in disc:
        errs.append(f"{w}: referral disclosure still says 'rows below'")
    if "rows above" not in disc:
        errs.append(f"{w}: referral disclosure missing 'rows above'")
    if "“lowest” on this page means" in low or '"lowest" on this page means' in low:
        errs.append(f"{w}: leftover 'Lowest' definition without naming a row")
    if ven["key"] == "nebius" and "check the documentation for details" not in low:
        errs.append(f"{w}: missing Intelligent-tier footnote caveat")
    if ven["key"] == "digitalocean":
        if "MI325X" not in t or "RTX 4000 Ada" not in t:
            errs.append(f"{w}: missing MI325X or RTX 4000 Ada allowance note")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--feed", default=str(DEFAULT))
    a = ap.parse_args()
    try:
        prices = load(a.feed)
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"ERROR: could not load feed {a.feed}: {e}")
        return 2
    print(f"Checking {len(V.VENDORS)} vendor pages against {a.feed}\n  feed_updated_at = {prices['feed_updated_at']}")
    errs = []
    if len(V.VENDORS) != 10:
        errs.append(f"expected 10 vendors, got {len(V.VENDORS)}")
    for ven in V.VENDORS:
        if len(ven["meta"]) > 160:
            errs.append(f"{ven['key']}: source meta is {len(ven['meta'])} chars")
        check_vendor(ven, prices, errs)
    if errs:
        print(f"FAIL: {len(errs)} mismatch(es)")
        for e in errs:
            print("  -", e)
        return 1
    print("PASS: 10 vendor egress pages: scoped quotes, refetch text, feed figures, meta length and boilerplate all check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
