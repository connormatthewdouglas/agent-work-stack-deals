"""Feed-level stale banner (Bjorn ask-o2cigb, Brain #2026).

Static pages are built while feed_updated_at is fresh and can then sit frozen on Cloudflare Pages and age past
48 h without a rebuild. So the banner works twice:
  * build time: if the build clock (LW_AVAIL_NOW, else wall clock) is more than DEGRADED_HOURS after
    feed_updated_at, the banner is written visible and the "current" copy is rewritten;
  * read time: a small inline script compares the reader's clock with data-feed-updated-at and, once the raw
    elapsed time is more than DEGRADED_HOURS * 3600 * 1000 ms, shows the banner and rewrites the same copy.
Applies to the homepage, /gpu/price-comparison/, the /gpu/*-rental-price/ pages and the /gpu/cheapest-*-rental/ pages.
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.data_age import DEGRADED_HOURS  # noqa: E402

BEGIN, END = "<!-- feed-stale-banner -->", "<!-- /feed-stale-banner -->"
JS_BEGIN, JS_END = "<!-- feed-stale-js -->", "<!-- /feed-stale-js -->"
LIMIT_MS = DEGRADED_HOURS * 3600 * 1000

BRAND_FRESH = "GPU prices, refreshed regularly, with each price's age shown"
FOOTER_FRESH = "Prices are refreshed regularly, with each price's age shown;"

CSS = ("<style>.feed-stale-banner{margin:.75rem 0;padding:.6rem .9rem;border:2px solid #9a3412;border-left-width:6px;"
       "background:#fff7ed;color:#7c2d12;border-radius:4px}.feed-stale-banner strong{color:#7c2d12}</style>")

JS = (JS_BEGIN + "\n<script>(function(){var b=document.getElementById('feed-stale-banner');if(!b)return;"
      "var t=Date.parse(b.getAttribute('data-feed-updated-at')||'');if(!t)return;"
      "function apply(){if(Date.now()-t<=" + str(LIMIT_MS) + ")return false;b.hidden=false;"
      "var e=document.querySelectorAll('[data-feed-fresh]');for(var i=0;i<e.length;i++){var s=e[i].getAttribute('data-feed-stale');"
      "if(s!==null&&e[i].textContent!==s)e[i].textContent=s;}"
      "var h=document.querySelectorAll('h1[data-feed-today]');for(var j=0;j<h.length;j++){var x=h[j].textContent;"
      "if(x.indexOf(' today ')>=0)h[j].textContent=x.replace(' today ',' ');}return true;}"
      "if(apply())return;var w=t+" + str(LIMIT_MS) + "-Date.now();if(w<2147483647)setTimeout(apply,w+1000);})();</script>\n"
      + JS_END)


def _parse(raw: str) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def build_clock() -> datetime:
    v = os.environ.get("LW_AVAIL_NOW")
    t = _parse(v) if v else None
    return t or datetime.now(timezone.utc)


def is_stale(feed_updated_at: str, now: datetime) -> bool:
    t = _parse(feed_updated_at)
    if t is None:
        return False
    return (now - t).total_seconds() * 1000 > LIMIT_MS


def target_pages(root: Path) -> list[Path]:
    pages = [root / "index.html", root / "gpu" / "price-comparison" / "index.html"]
    pages += sorted(root.glob("gpu/*-rental-price/index.html"))
    pages += sorted(root.glob("gpu/cheapest-*-rental/index.html"))
    # SEO audit 2026-12-24 (6.2): also /gpu/, /cost/ and /cost/*, /compare/ and /compare/*.
    pages += [root / "gpu" / "index.html"]
    for sub in ("cost", "compare"):
        pages += sorted((root / sub).glob("**/index.html"))
    seen, out = set(), []
    for p in pages:
        if p.is_file() and p not in seen:
            seen.add(p)
            out.append(p)
    return out


def banner_html(stamp: str, stale: bool) -> str:
    s = html.escape(stamp)
    hidden = "" if stale else " hidden"
    return (f"{BEGIN}{CSS}<div id=\"feed-stale-banner\" class=\"feed-stale-banner\" role=\"alert\" "
            f"data-feed-updated-at=\"{s}\"{hidden}><strong>Feed stale since <time datetime=\"{s}\">{s}</time>.</strong> "
            f"This page was built from a GPU price feed that is more than {DEGRADED_HOURS} hours old, "
            f"so the prices below may no longer be current. Confirm on the vendor page before you rent.</div>{END}")


def _mark(t: str, fresh: str, stale_text: str, stale: bool) -> str:
    """Wrap one copy string in a span carrying both wordings; show the stale wording at build time if stale."""
    shown = stale_text if stale else fresh
    return (f'<span data-feed-fresh="{html.escape(fresh, quote=True)}" data-feed-stale="{html.escape(stale_text, quote=True)}">'
            f"{shown}</span>")


def _strip(t: str) -> str:
    t = re.sub(re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", "", t, flags=re.S)
    t = re.sub(re.escape(JS_BEGIN) + r".*?" + re.escape(JS_END) + r"\n?", "", t, flags=re.S)
    t = re.sub(r'<span data-feed-fresh="([^"]*)" data-feed-stale="[^"]*">(.*?)</span>',
               lambda m: html.unescape(m.group(1)), t, flags=re.S)
    # A stale build dropped " today " from the headline; restore it so a re-apply starts from the fresh wording.
    t = re.sub(r'<h1 data-feed-today="1">(Cheapest [^<]*?)(?<! today) (among tracked providers)</h1>',
               r"<h1>\1 today \2</h1>", t)
    t = t.replace('<h1 data-feed-today="1">', "<h1>")
    return t


def apply_page(t: str, stamp: str, stale: bool) -> str:
    t = _strip(t)
    s = html.escape(stamp)
    # banner right after the site header/nav, before the page content
    anchor = '<div id="content">'
    if anchor in t:
        t = t.replace(anchor, banner_html(stamp, stale) + "\n" + anchor, 1)
    else:
        # Homepage: no content wrapper; put the banner after the header and both nav rows.
        navs = list(re.finditer(r'<nav class="sitenav[^"]*"[^>]*>.*?</nav>\n?', t, flags=re.S))
        if navs:
            at = navs[-1].end()
            t = t[:at] + banner_html(stamp, stale) + "\n" + t[at:]
        else:
            t = re.sub(r"(<body[^>]*>\n)", lambda m: m.group(1) + banner_html(stamp, stale) + "\n", t, count=1)
    brand = f'<span class="brand-tag">{BRAND_FRESH}</span>'
    if brand in t:
        t = t.replace(brand, '<span class="brand-tag">' + _mark(t, BRAND_FRESH, f"GPU prices, feed stale since {s}, with each price's age shown", stale) + "</span>", 1)
    if FOOTER_FRESH in t:
        t = t.replace(FOOTER_FRESH, _mark(t, FOOTER_FRESH, f"Prices are from a feed stale since {s}, with each price's age shown;", stale), 1)
    spread = ">Today's spread (per GPU-hour, USD)<"
    if spread in t:
        t = t.replace(spread, ">" + _mark(t, "Today's spread (per GPU-hour, USD)", f"Price spread at the last feed update, {s} (feed stale; per GPU-hour, USD)", stale) + "<", 1)
    t = re.sub(r"<h1>(Cheapest [^<]*?) today (among tracked providers)</h1>",
               lambda m: ('<h1 data-feed-today="1">' + m.group(1) + ("" if stale else " today") + " " + m.group(2)
                          + "</h1>"), t)
    t = t.replace("</body>", JS + "\n</body>", 1)
    return t


def inject(root: Path, now: datetime | None = None) -> int:
    feed = json.loads((root / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    stamp = str(feed.get("feed_updated_at") or "")
    if not _parse(stamp):
        return 0
    stale = is_stale(stamp, now or build_clock())
    n = 0
    for p in target_pages(root):
        t = p.read_text(encoding="utf-8")
        t2 = apply_page(t, stamp, stale)
        if t2 != t:
            p.write_text(t2, encoding="utf-8")
        n += 1
    return n
