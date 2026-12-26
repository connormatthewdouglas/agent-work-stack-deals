#!/usr/bin/env python3
"""Daily GPU price refresh (run by .github/workflows/gpu-refresh.yml).

For each tracked record in data/gpu_pricing/<vendor>.json, re-read the vendor's own public pricing page/API and
update the price ONLY where it was actually parsed:

* AWS Price List (data/gpu_pricing/aws.json, collector=aws_price_list): the public no-auth regional offer CSV on pricing.us-east-1.amazonaws.com is streamed and filtered to Linux, shared tenancy, on-demand, CapacityStatus Used, unit Hrs; the matching instance type's PricePerUnit is the live rate. Offer Version, Publication Date and RateCode are stored on evidence. Fetch or parse failure leaves the row (and its verified timestamps) unchanged.
* Civo reserved (6/12/24-month commitment) rows: re-read on https://www.civo.com/pricing from the verbatim visible Small-row ladder (the same table the live source check sees). Product-page flight JSON is not used as a listed-price source: those 6/12/24-month cells are not in the no-JS visible HTML. A missed parse leaves verified_at / checked_at unchanged and records last_failed_check_at.
* Listed prices: the record's last evidence quote is turned into a pattern (its words must appear in the same
  order on today's page, prices become capture groups). The record's price is updated only if that context is
  found and gives exactly one value. The new evidence {source_url, quote, checked_at} is the matched page text.
* Marketplace medians (Vast.ai): the same public offers API and filter as before (verified, rentable, not rented,
  on-demand, exact VRAM, per GPU); a median is published only with >= MIN_MARKET_OFFERS offers.
* Anything unreadable keeps its old price, verified_at and checked_at; last_failed_check_at records the attempt. A rate not verified for
  STALE_DAYS gets an automatic hold (stale.auto = true): listed under held_stale, never ranked or "verified",
  until a later run parses it again. A successful (HTTP 200) listed read that cannot uniquely re-cite also
  auto-holds immediately when the same quote context is now ambiguous, or when a hyphenated plan/SKU from the
  evidence quote is still visible but the cited price figure is gone: the last sourced number is kept but not
  served or ranked until a unique listed price can be re-cited. A redesigned page with the line gone still
  waits for STALE_DAYS (#265). An unreachable page is not immediate-held this way.
* Manual holds (vendor-level stale such as TensorDock, record-level holds without auto) are left untouched.
* Marketplace (Vast) records use the automatic rule: held (stale.auto) below MIN_MARKET_OFFERS qualifying offers,
  released with a fresh median, quote and checked_at once MIN_MARKET_OFFERS+ return.
* A change larger than MAX_AUTO_CHANGE_PCT is not applied automatically (flagged for a human instead), unless
  data/price_confirmations.json has a matching unexpired entry for that exact row (vendor, gpu, tier) whose
  confirmed_price equals the live parsed price. Expired or mismatched entries are ignored and logged.

Politeness: robots.txt is honoured, one request per URL per run, REQUEST_GAP_S between requests, plain UA that
identifies Lantern Works and links the repo. Then today's snapshot is written (data/gpu_pricing/snapshots/).
"""
from __future__ import annotations

import argparse
import json
import re
import uuid
import statistics
import sys
import time
from decimal import Decimal, InvalidOperation
import urllib.error
import urllib.request
import urllib.robotparser
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from core.gpu import HOURS_PER_MONTH, MAX_QUOTE, MIN_MARKET_OFFERS, PRICING_DIR, STALE_DAYS  # noqa: E402
from core.owner_hold import is_held  # noqa: E402
from core import gpu_history  # noqa: E402
from core import aws_price_list  # noqa: E402
from core import http_fetch  # noqa: E402
from core import cancel_terms  # noqa: E402

UA = "LanternWorksPriceCheck/1.1 (+https://github.com/connormatthewdouglas/agent-work-stack-deals)"
REQUEST_GAP_S = 3.0
MAX_AUTO_CHANGE_PCT = 50.0
CONFIRMATIONS_PATH = ROOT / "data" / "price_confirmations.json"
PRICE_RE = re.compile(r"\$\s?([\d,]*\.?\d+)")
FACTOR = {"per-second": 3600, "hourly": 1, "monthly": 1 / HOURS_PER_MONTH}


def _walk_desc(o, out: list) -> None:
    """JSON-LD (the vendor's own structured data): collect every 'description' string."""
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "description" and isinstance(v, str):
                out.append(v)
            else:
                _walk_desc(v, out)
    elif isinstance(o, list):
        for v in o:
            _walk_desc(v, out)


class _Text(HTMLParser):
    """Visible text (skips script/style/svg and aria-hidden subtrees) + meta/og/JSON-LD descriptions."""
    SKIP = {"script", "style", "noscript", "svg", "template"}
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.meta, self.skip, self.ld = [], [], 0, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and (a.get("name") or a.get("property") or "").lower() in ("description", "og:description"):
            self.meta.append(a.get("content") or "")
        if tag in self.VOID:
            return
        if tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self.ld = []
        if self.skip or tag in self.SKIP or (a.get("aria-hidden") or "").lower() == "true":
            self.skip += 1

    def handle_startendtag(self, tag, attrs):
        if tag == "meta":
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == "script" and self.ld is not None:
            try:
                _walk_desc(json.loads("".join(self.ld)), self.meta)
            except ValueError:
                pass
            self.ld = None
        if tag not in self.VOID and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if self.ld is not None:
            self.ld.append(data)
        if not self.skip:
            self.parts.append(data)


def page_text(body: str) -> str:
    p = _Text()
    try:
        p.feed(body)
        p.close()
    except Exception:
        pass
    norm = lambda s: " ".join(s.replace("\u2060", "").split())
    return norm(" ".join(p.parts)) + " || " + " || ".join(norm(m) for m in p.meta)


def quote_pattern(quote: str) -> tuple[re.Pattern, list[str]]:
    """Regex from an evidence quote: words literal (any whitespace between), each $price a capture group."""
    q = " ".join(quote.replace("\u2060", "").split())
    parts, prices, pos = [], [], 0
    for m in PRICE_RE.finditer(q):
        parts.append(q[pos:m.start()])
        prices.append(m.group(1))
        pos = m.end()
    parts.append(q[pos:])
    lit = lambda s: r"\s*".join(re.escape(w) for w in s.split())
    # "..." (or "…") in a quote marks elided page text between two literal fragments (bounded, non-greedy).
    gap = lambda s: r"[\s\S]{0,600}?".join(lit(x) for x in re.split(r"\.\.\.|…", s))
    rx = ""
    for i, part in enumerate(parts):
        rx += gap(part)
        if i < len(prices):
            rx += r"\s*\$\s?([\d,]*\.?\d+)\s*"
    return re.compile(rx), prices


def _shape(q: str) -> str:
    return " ".join(PRICE_RE.sub("$", q or "").split())


def _current_quote(display: str, matched: str | None, old, new_s: str) -> str:
    """Display quote after a check: when it is the same line as the page match (same words, prices aside), use the
    page text so every price on it is current; otherwise swap just this record's price."""
    if matched and r_shape_eq(display, matched):
        return matched
    return display if float(new_s) == old else _swap_quote_price(display, old, new_s)


def r_shape_eq(a: str, b: str) -> bool:
    return _shape(a) == _shape(b)


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def price_index(r: dict, quote: str) -> int | None:
    """Which $ figure in the evidence quote is this record's price (by value; tier words break ties)."""
    _, prices = quote_pattern(quote)
    idx = [i for i, p in enumerate(prices) if abs(_num(p) - r["price_usd"]) < 1e-9]
    if len(idx) == 1:
        return idx[0]
    if len(idx) > 1:
        q = " ".join(quote.split())
        segs = PRICE_RE.split(q)[0::2]  # literal text before each price
        tw = (r.get("tier") or "").split()[0].lower() if r.get("tier") else ""
        hit = [i for i in idx if tw and tw in segs[i].lower().split()[-3:]]
        if len(hit) == 1:
            return hit[0]
    return None


# Scout wider-GPU batch rows (price_check "batch", written by scripts/import_scout_wider.py) are re-read only when Scout
# pushes a batch. Refresh must not fetch, judge, hold, or stamp them.
REFRESH_SKIP_PRICE_CHECKS = frozenset({"batch"})
PRICE_REFRESH_RECEIPT_PREFIX = "price-refresh"


def new_price_check_request_id(vendor: str, started: datetime | None = None) -> str:
    """P103 per-vendor-source price-check receipt id: price-refresh-<vendor-slug>-<YYYYMMDDTHHMMSSZ>-<8 hex>."""
    t = (started or datetime.now(timezone.utc)).astimezone(timezone.utc)
    slug = re.sub(r"[^a-z0-9]+", "-", str(vendor).split(" (formerly")[0].lower()).strip("-") or "vendor"
    return f"{PRICE_REFRESH_RECEIPT_PREFIX}-{slug}-{t.strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"


ROTATING = "rotating snapshot"  # price_check value: the page rotates the spec words (RAM/vCPU/NVMe) on every read
# Gauge spheron84: Spheron's /pricing/ rows rotate RAM/vCPU/NVMe per read; treated as rotating without a data edit.
ROTATING_SOURCES = {"Spheron": "spheron.network/pricing"}
ROTATING_CONFIRM_S = 60  # a rotating-snapshot price changes only when two reads >= 60 s apart agree


def is_rotating(r: dict, vendor: str | None = None) -> bool:
    if r.get("price_check") == ROTATING:
        return True
    src = ROTATING_SOURCES.get(vendor or r.get("vendor") or "")
    return bool(src and src in (r.get("source_url") or ""))


def rotating_regex(gpu: str, vram_gb) -> re.Pattern:
    """GPU name, then (an optional architecture word) its VRAM 'NN GB', then the row's first '$X /hr'. RAM, vCPU and
    NVMe figures in between are bounded filler and never matched."""
    lit = r"\s*".join(re.escape(w) for w in gpu.split())
    vram = rf"[^$]{{0,40}}?\b{int(vram_gb)}\s*GB\b" if vram_gb else ""
    return re.compile(r"(?<![\w-])" + lit + r"(?![\w-])" + vram + r"[^$]{0,160}?\$\s?([\d,]*\.?\d+)\s*/\s*hr")


def parse_rotating(r: dict, text: str) -> tuple[str | None, str | None, str]:
    """-> (price, matched row text, message). The record's own price wins if present; otherwise one distinct value
    is the candidate new price; several values are ambiguous. The matched text is display evidence only."""
    gpu = r.get("gpu") or ""
    if not gpu:
        return None, None, "rotating snapshot without a gpu name"
    hits = [(_num(m.group(1)), " ".join(m.group(0).split())) for m in rotating_regex(gpu, r.get("vram_gb")).finditer(text)]
    if not hits:
        return None, None, "quoted context not found on page"
    old = r.get("price_usd")
    same = [h for h in hits if old is not None and abs(h[0] - old) < 1e-9]
    if same:
        v, q = same[0]
    elif len({h[0] for h in hits}) == 1:
        v, q = hits[0]
    else:
        return None, None, f"ambiguous: {len({h[0] for h in hits})} different values for the same context"
    return f"{v:g}", q[:MAX_QUOTE], "parsed (rotating snapshot: gpu + VRAM + $/hr)"


# Vendor relabelled a plan on its page (same row, same specs, same per-GPU price). Tried only when the original
# context is not found; the new evidence quote is the matched page text, as usual. Prices are never mapped.
LABEL_ALIASES = {
    "lambda.com/pricing": [("NVIDIA B200 SXM6 180 GB 208", "NVIDIA HGX B200 180 GB 208"),  # 2026-11-02: 8x plans -> "HGX"
                           ("NVIDIA H100 SXM 80 GB 208", "NVIDIA HGX H100 80 GB 208"),
                           ("NVIDIA A100 SXM 80 GB 240", "NVIDIA HGX A100 80 GB 240")],
    # 2026-11-17: lambda.ai/pricing permanently 301s to lambda.com/pricing; keep the old host key
    # so a leftover citation still gets the same label aliases.
    "lambda.ai/pricing": [("NVIDIA B200 SXM6 180 GB 208", "NVIDIA HGX B200 180 GB 208"),
                          ("NVIDIA H100 SXM 80 GB 208", "NVIDIA HGX H100 80 GB 208"),
                          ("NVIDIA A100 SXM 80 GB 240", "NVIDIA HGX A100 80 GB 240")],
    # 2026-11-15: same l40s-90 SKU and $1.8 / $1,296 prices; page corrected "HBM2" to "GDDR6".
    "ovhcloud.com/public-cloud/prices": [("1x L40S ( 48 GB HBM2)", "1x L40S ( 48 GB GDDR6)")],
}

# Vendor moved the same listed prices to a new URL; the old evidence sentence is gone.
# Tried only when the original context is not found; the new evidence quote is the
# matched page text, as usual. Prices are never mapped. Each string must appear as
# visible text on the new page.
ALTERNATE_QUOTES = {
    # 2026-11-17: L40S dropped off https://www.cloudrift.ai/pricing (Pages 44163509151 /
    # issue #273). Same $0.69 / $0.62 / $0.59 figures are on https://www.cloudrift.ai/l40
    # (a 1-week $0.66 term is also visible there; it is not a tracked row).
    "cloudrift.ai/l40": [
        "Yes, on demand at $0.69 per GPU-hour, billed by the second, in instances of up to eight GPUs. Reserved terms bring it to $0.66/hr for 1 week, $0.62/hr for 1 month, and $0.59/hr for 3 months.",
    ],
    # 2026-11-18: RTX 5090 chart labels on https://www.cloudrift.ai/pricing changed
    # from "1 mo" / "3 mo" / "On-Demand" (unicode hyphen) to "1 Month" /
    # "3 Month" / "On-Demand"; the same $0.65 / $0.59 / $0.55 figures remain
    # as visible text (robots Allow: /).
    "cloudrift.ai/pricing": [
        "NVIDIA RTX 5090 32 GB VRAM On-Demand $0.65 1 Month $0.59 3 Month $0.55",
    ],
    # 2026-11-26: E2E pricing table now shows an INR figure before the USD
    # price (e.g. "NVIDIA H100 80 26 250 ₹379.05 $3.99"). The USD amounts are
    # unchanged; the old evidence quotes expected "$" immediately after the
    # RAM column, so parse_listed could not re-cite. Visible text from
    # https://www.e2enetworks.com/pricing (GET 2026-11-26T13:31:49Z, robots Allow: /).
    "e2enetworks.com/pricing": [
        "NVIDIA H100 80 26 250 ₹379.05 $3.99",
        "NVIDIA A100 80 16 115 ₹189.00 $2.10",
        "NVIDIA A100 40 16 115 ₹179.00 $1.98",
        "NVIDIA T4 16 12 50 ₹30.00 $0.45",
    ],
}


def _aliased_quotes(r: dict, quote: str) -> list[str]:
    q = " ".join(quote.split())
    return [q.replace(old, new) for src, pairs in LABEL_ALIASES.items() if src in (r.get("source_url") or "")
            for old, new in pairs if old in q]


def _alternate_quotes(r: dict) -> list[str]:
    src = r.get("source_url") or ""
    out = []
    for key, alts in ALTERNATE_QUOTES.items():
        if key in src:
            out.extend(alts)
    return out


def parse_listed(r: dict, text: str) -> tuple[str | None, str | None, str]:
    """-> (new price string, matched quote, message). price None = unreadable."""
    if is_rotating(r):
        return parse_rotating(r, text)
    quote = r["evidence"]["quote"]
    rx, _ = quote_pattern(quote)
    i = price_index(r, quote)
    n = r.get("gpu_count", 1) or 1
    per_gpu = False
    if i is None and n > 1:  # vendor quotes a per-GPU price for a multi-GPU instance (e.g. Lambda 8x)
        i = price_index({**r, "price_usd": r["hourly_usd"]}, quote)
        per_gpu = i is not None
    if i is None:
        return None, None, "evidence quote does not identify this record's price"
    vals, quotes = set(), []
    for m in rx.finditer(text):
        vals.add(_num(m.group(i + 1)))
        quotes.append(" ".join(m.group(0).split()))
    if not vals:
        for aq in _aliased_quotes(r, quote):
            arx, _ = quote_pattern(aq)
            if any(True for _ in arx.finditer(text)):
                rx = arx
                for m in rx.finditer(text):
                    vals.add(_num(m.group(i + 1)))
                    quotes.append(" ".join(m.group(0).split()))
                break
    if not vals:
        # Full replacement quotes (URL move). Re-index: the new sentence may list
        # extra terms (CloudRift L40S added a 1-week $0.66).
        for aq in _alternate_quotes(r):
            ai = price_index(r, aq)
            if ai is None:
                continue
            arx, _ = quote_pattern(aq)
            found = list(arx.finditer(text))
            if not found:
                continue
            rx, i = arx, ai
            for m in found:
                vals.add(_num(m.group(i + 1)))
                quotes.append(" ".join(m.group(0).split()))
            break
    if not vals:
        return None, None, "quoted context not found on page"
    if len(vals) > 1:
        return None, None, f"ambiguous: {len(vals)} different values for the same context"
    m = next(rx.finditer(text))
    v = m.group(i + 1).replace(",", "")
    if per_gpu:
        v = f"{round(_num(v) * n, 4):g}"
    return v, quotes[0][:MAX_QUOTE], "parsed"

# Hyphenated plan / SKU tokens as they appear in listed quotes (e.g. 99Stack G4-gpu-h100-240m-12c).
_PLAN_SKU_RE = re.compile(r"\b[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+\b")


def _cited_price_figures(r: dict) -> list[str]:
    """Visible $ figure spellings that represent this record's cited price (not sibling amounts)."""
    figures: list[str] = []
    price = r.get("price_usd")
    if price is None:
        return figures
    for raw in (f"{price:g}", f"{price:.4f}", f"{price:.3f}", f"{price:.2f}"):
        s = raw.rstrip("0").rstrip(".") if "." in raw else raw
        if s and s not in figures:
            figures.append(s)
    quote = (r.get("evidence") or {}).get("quote") or r.get("quote") or ""
    for m in PRICE_RE.finditer(quote):
        raw = m.group(1)
        if abs(_num(raw) - price) < 1e-9 and raw not in figures:
            figures.append(raw)
    return figures


def cited_price_visible(r: dict, text: str) -> bool:
    """True when one of the cited price figures appears as a number token in visible page text."""
    if not text:
        return False
    for fig in _cited_price_figures(r):
        if re.search(rf"(?<![\d.]){re.escape(fig)}(?![\d])", text):
            return True
    return False


def listed_plan_skus(r: dict) -> list[str]:
    quote = (r.get("evidence") or {}).get("quote") or r.get("quote") or ""
    seen, out = set(), []
    for m in _PLAN_SKU_RE.finditer(quote):
        sku = m.group(0)
        if sku not in seen:
            seen.add(sku)
            out.append(sku)
    return out


def listed_plan_still_visible(r: dict, text: str) -> bool:
    if not text:
        return False
    return any(sku in text for sku in listed_plan_skus(r))


def listed_page_marker(r: dict) -> str:
    """Visible token expected on a real listed product page for this vendor row (the GPU name)."""
    return " ".join(str(r.get("gpu") or "").split())


# Known form-factor suffix digits after a bare 'SXM' marker (SXM2/SXM4/SXM5/SXM6).
# 'H100 SXM' on a page written as 'H100 SXM5' is the same product family; a trailing
# digit was previously rejected by the exact-name word boundary (#370 nit 2).
_SXM_SUFFIX_VARIANTS = "2-6"


def listed_page_marker_visible(r: dict, text: str | None) -> bool:
    """True when the vendor's known page marker appears in visible text.

    If the marker ends in bare 'SXM' (not already SXM+digit), an optional known
    suffix digit (2-6) is allowed. Other trailing word characters still do not match.
    """
    marker = listed_page_marker(r)
    if not marker or not text:
        return False
    pat = re.escape(marker)
    if re.search(r"(?i)SXM$", marker) and not re.search(r"(?i)SXM\d$", marker):
        pat += rf"[{_SXM_SUFFIX_VARIANTS}]?"
    return bool(re.search(rf"(?<![\w-]){pat}(?![\w-])", text, re.I))


def should_hold_unreadable_listed(r: dict, text: str | None, msg: str) -> bool:
    """Immediate auto-hold when a 200 listed parse cannot uniquely re-cite a withdrawn figure.

    Ambiguous context, a still-listed hyphenated plan whose cited $ figure is gone, or a
    200 page that shows the vendor's known page marker (the GPU name expected on the real
    product page) but has no $ price figures at all, must not keep serving the last sourced
    number. A 200 interstitial or bot-check page that lacks the marker is a failed read:
    no new hold and no fresh checked_at / verified_at. A vanished line on a page that still
    shows other $ amounts, with no plan token, still waits for STALE_DAYS. text is None when
    the page was not read (unreachable).
    """
    if not text:
        return False
    if str(msg or "").startswith("ambiguous:"):
        return True
    if listed_plan_still_visible(r, text) and not cited_price_visible(r, text):
        return True
    if not PRICE_RE.search(text):
        return listed_page_marker_visible(r, text)
    return False


def unreadable_listed_hold_reason(r: dict, msg: str, stamp: str, text: str | None = None) -> str:
    sku = (listed_plan_skus(r) or [None])[0]
    if sku and listed_plan_still_visible(r, text or ""):
        detail = f"plan {sku} still listed; "
    elif text and not PRICE_RE.search(text):
        detail = "no $ price figures in visible page text; "
    else:
        detail = ""
    return (f"Cited price ${r['price_usd']} is no longer uniquely listed on {r['source_url']} "
            f"({detail}parse: {msg}) at {stamp}; held, not shown or ranked, until a unique listed "
            "price can be re-cited.")


def market_stats(body: str, vram_gb: int) -> list[float] | None:
    try:
        offers = json.loads(body).get("offers") or []
        return sorted(o["dph_total"] / max(1, o.get("num_gpus") or 1) for o in offers
                      if o.get("verified", True) and o.get("verification", "verified") == "verified"
                      and not o.get("is_bid") and o.get("rentable", True) and not o.get("rented")
                      and o.get("gpu_ram") and round(o["gpu_ram"] / 1024) == vram_gb)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


class Fetcher:
    def __init__(self, gap: float = REQUEST_GAP_S):
        self.gap, self.last, self.cache, self.robots = gap, 0.0, {}, {}

    def allowed(self, url: str) -> bool:
        host = "{0.scheme}://{0.netloc}".format(urlsplit(url))
        if host not in self.robots:
            rp = urllib.robotparser.RobotFileParser(host + "/robots.txt")
            try:
                st, body = self._get(host + "/robots.txt")
                rp.parse(body.splitlines() if st == 200 else [])
                if st in (401, 403):
                    rp.disallow_all = True
            except Exception:
                rp.parse([])
            self.robots[host] = rp
        return self.robots[host].can_fetch(UA, url)

    def _get(self, url: str) -> tuple[int | None, str]:
        wait = self.gap - (time.monotonic() - self.last)
        if wait > 0:
            time.sleep(wait)
        self.last = time.monotonic()
        if aws_price_list.is_offer_url(url):
            return aws_price_list.fetch_filtered_csv(url, ua=UA, timeout=aws_price_list.DEFAULT_TIMEOUT_S)
        return http_fetch.get(
            url,
            headers={"User-Agent": UA, "Accept": "text/html,application/json,*/*"},
            timeout=30,
        )

    def get(self, url: str) -> tuple[int | None, str]:
        if url not in self.cache:
            self.fetched_at = getattr(self, "fetched_at", {})
            self.fetched_at[url] = datetime.now(timezone.utc)
            self.cache[url] = (None, "disallowed by robots.txt") if not self.allowed(url) else self._get(url)
        return self.cache[url]

    def reread(self, url: str, min_gap_s: float) -> tuple[int | None, str]:
        """A fresh read at least min_gap_s after the first (cached) one, for the rotating-snapshot two-read rule."""
        first = getattr(self, "fetched_at", {}).get(url)
        if first:
            wait = min_gap_s - (datetime.now(timezone.utc) - first).total_seconds()
            if wait > 0:
                time.sleep(wait)
        if not self.allowed(url):
            return None, "disallowed by robots.txt"
        return self._get(url)


# Vendor pages that swap the live rate line for an explicit no-capacity sentence (Spheron, 2026-11-02).
NO_CAPACITY = {"Spheron": r"On Spheron the NVIDIA {gpu} has no capacity right now\.?|Spheron Your price \$\s?[\d.]+\s?/hr Last known\s*-\s*No capacity now"}
NO_CAPACITY_REASON = "no capacity per vendor page"
# Vendor pages that withdraw a published rate for "priced upon request" (CloudRift A100, 2026-11-04). {gpu} = model word.
PRICE_WITHDRAWN = {"CloudRift": r"the {gpu} is priced upon request"}


def no_capacity_sentence(vendor: str, gpu: str, text: str) -> str | None:
    """The vendor's exact no-capacity sentence for this GPU, as shown on the page, or None."""
    pat = NO_CAPACITY.get(vendor)
    m = re.search(pat.replace("{gpu}", re.escape(gpu)), text) if pat else None
    return m.group(0) if m else None


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _set_price(r: dict, new: float) -> None:
    n = r.get("gpu_count", 1)
    r["price_usd"] = new
    r["hourly_usd"] = round(new * FACTOR[r["billing_unit"]] / n, 4)
    if n > 1:
        r["server_hourly_usd"] = round(new * FACTOR[r["billing_unit"]], 4)


# Public-page disclaimer used by Lambda (canonical URL https://lambda.com/pricing; lambda.ai/pricing 301s there):
# "These prices take effect November 16, 2026, at 00:00 UTC. Until then, log in to your
# Lambda Cloud account to see current pricing." The collector is GET-only and reads that
# public page, so the parsed figures are the future list, not the login-only current list.
PRICE_EFFECTIVE_RE = re.compile(
    r"These prices take effect ([A-Za-z]+ \d{1,2}, \d{4}), at (\d{2}:\d{2}) UTC"
)


def parse_price_effective_at(text: str) -> datetime | None:
    """Vendor-stated UTC instant when the listed prices take effect, or None if the page does not say."""
    if not text:
        return None
    m = PRICE_EFFECTIVE_RE.search(text)
    if not m:
        return None
    try:
        dt = datetime.strptime(f"{m.group(1)} {m.group(2)}", "%B %d, %Y %H:%M")
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc)


def _swap_quote_price(quote: str, old: float, new_s: str) -> str:
    for m in PRICE_RE.finditer(quote):
        if abs(_num(m.group(1)) - old) < 1e-9:
            fmt = f"{float(new_s):,.{len(new_s.split('.')[1]) if '.' in new_s else 0}f}" if "," in m.group(1) else new_s
            return quote[:m.start(1)] + fmt + quote[m.end(1):]
    return quote


def _parse_iso(s: str | None) -> datetime | None:
    if not s or not isinstance(s, str):
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _price_eq(a, b) -> bool:
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except (InvalidOperation, TypeError, ValueError):
        return False


def load_price_confirmations(path: Path | None = None) -> list[dict]:
    p = Path(path) if path is not None else CONFIRMATIONS_PATH
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return list(data.get("confirmations") or [])
    raise ValueError(f"{p}: expected a list or an object with confirmations")


def confirmation_for(r: dict, vendor: str, live_price: float, now: datetime,
                     entries: list[dict]) -> tuple[dict | None, str]:
    """Unexpired confirmation for this exact row whose price equals live_price, or (None, why).

    why is 're-check by hand' when no entry exists (today's wording). Expired or mismatched
    entries are not applied; why explains the first/only failure, or joins several.
    """
    matches = [e for e in entries
               if e.get("vendor") == vendor and e.get("gpu") == r.get("gpu") and e.get("tier") == r.get("tier")]
    if not matches:
        return None, "re-check by hand"
    reasons: list[str] = []
    for e in matches:
        exp = _parse_iso(e.get("expires_at"))
        if exp is None:
            reasons.append("confirmation has no valid expires_at")
            continue
        if now >= exp:
            reasons.append(f"confirmation expired at {e.get('expires_at')}")
            continue
        cur = str(e.get("currency") or "").strip().upper()
        if cur and cur != "USD":
            reasons.append(f"confirmation currency is {e.get('currency')}, feed is USD")
            continue
        if not _price_eq(e.get("confirmed_price"), live_price):
            reasons.append(f"confirmation is {e.get('confirmed_price')} {e.get('currency') or 'USD'}, "
                           f"live parsed ${live_price}")
            continue
        return e, ""
    return None, reasons[0] if len(reasons) == 1 else "; ".join(reasons)


def _confirmation_ref(entry: dict) -> dict:
    """Additive source-record reference (not evidence; live quote/verified_at stay on the live read)."""
    out = {}
    for k in ("confirmed_by", "confirmed_at", "reread_by", "reread_at", "expires_at",
              "confirmed_price", "currency", "source_url"):
        if entry.get(k) is not None and entry.get(k) != "":
            out[k] = entry[k]
    return out



def refresh(docs: list[dict], fetcher, now: datetime, stale_days: int = STALE_DAYS,
             confirmations: list[dict] | None = None) -> list[dict]:
    """Mutates docs in place. Returns one result row per record (for the run report)."""
    stamp, report = _iso(now), []
    source_receipt_ids: dict[tuple[str, str], str] = {}
    if confirmations is None:
        confirmations = load_price_confirmations()
    for doc in docs:
        if is_held(doc.get("vendor")):
            # Owner hold: do not fetch, reprice, restamp, or record a new history point.
            report += [{"vendor": doc["vendor"], "gpu": r["gpu"], "tier": r["tier"], "result": "owner hold, untouched"}
                       for r in doc.get("records") or []]
            continue
        if doc.get("stale"):
            report += [{"vendor": doc["vendor"], "gpu": r["gpu"], "tier": r["tier"], "result": "held (vendor-level, untouched)"}
                       for r in doc["records"]]
            continue
        if doc.get("manual_snapshot") and not aws_price_list.is_doc(doc):
            # Not auto-refreshed (Clore.ai: API 401s CI; Vast parser doesn't apply). Staleness hold still applies below.
            # AWS Price List docs (collector=aws_price_list) used to be manual snapshots; they now go through the
            # normal refresh path below, with the specialized offer-CSV parser.
            for r in doc["records"]:
                r.setdefault("verified_at", r["evidence"]["checked_at"])
                if not r.get("stale") and now - datetime.fromisoformat(r["verified_at"]) > timedelta(days=stale_days):
                    r["stale"] = {"reason": f"Manual snapshot not re-verified for > {stale_days} days", "auto": True}
            report += [{"vendor": doc["vendor"], "gpu": r["gpu"], "tier": r["tier"], "result": "manual snapshot (not auto-refreshed)"}
                       for r in doc["records"]]
            continue
        # Vendor checked_at moves only when every record we tried to re-read was actually re-verified.
        # A partial read (one row parsed, another unreachable or over the auto-change cap) leaves it unchanged.
        attempted = succeeded = 0
        for r in doc["records"]:
            if r.get("price_check") in REFRESH_SKIP_PRICE_CHECKS:
                # Untouched: no fetch, no verdict, no auto-hold, no stamp, no receipt id. Scout's next batch re-reads it.
                report.append({"vendor": doc["vendor"], "gpu": r["gpu"], "tier": r["tier"], "old": r["hourly_usd"],
                               "result": f"skipped ({r['price_check']} row, re-read only by Scout batch)"})
                continue
            row = {"vendor": doc["vendor"], "gpu": r["gpu"], "tier": r["tier"], "old": r["hourly_usd"]}
            r.setdefault("verified_at", r["evidence"]["checked_at"])
            text = None
            manual_hold = r.get("stale") and not r["stale"].get("auto")
            st, body = fetcher.get(r["source_url"])
            # verified_at = when THIS page was actually fetched (not the run start), when the fetcher records it
            fat = (getattr(fetcher, "fetched_at", None) or {}).get(r["source_url"])
            fstamp = _iso(fat) if fat else stamp
            new_s, quote, msg = None, None, ""
            price_list_meta = None
            if st != 200:
                msg = f"unreachable ({st or body})"
            elif aws_price_list.is_doc(doc) or aws_price_list.is_offer_url(r.get("source_url")):
                if manual_hold:
                    msg = "held (manual), untouched"
                else:
                    new_s, quote, msg, price_list_meta = aws_price_list.parse_record(r, body)
            elif r.get("price_status") == "marketplace":
                per = market_stats(body, r["vram_gb"])
                if per is None:
                    msg = "marketplace API not parseable"
                elif manual_hold:
                    msg = f"held (manual); live {len(per)} offers"
                elif len(per) < MIN_MARKET_OFFERS:
                    msg = f"marketplace too thin ({len(per)} < {MIN_MARKET_OFFERS} offers)"
                    r["stale"] = {"reason": f"Marketplace too thin to publish: {len(per)} verified rentable on-demand "
                                            f"{r['gpu']} {r['vram_gb']}GB offers at {stamp} (need {MIN_MARKET_OFFERS}).", "auto": True}
                else:
                    med, lo = round(statistics.median(per), 4), round(per[0], 4)
                    name = re.search(r"%22gpu_name%22%3A%7B%22eq%22%3A%22(.*?)%22", r["source_url"])
                    name = urllib.parse.unquote(name.group(1)) if name else r["gpu"]
                    quote = (f"Vast public offers API: {len(per)} verified rentable on-demand {name} {r['vram_gb']}GB "
                             f"offers; per-GPU dph_total median ${med:.4f}/hr, min ${lo:.4f}/hr")
                    new_s, msg = f"{med:.4f}", "parsed"
                    r["lowest_offer_usd"], r["offer_count"] = lo, len(per)
            elif manual_hold:
                msg = "held (manual), untouched"
            else:
                text = page_text(body)
                pw = PRICE_WITHDRAWN.get(doc["vendor"])
                pw = pw and re.search(pw.replace("{gpu}", re.escape(r["gpu"].split()[0])), text, re.I)
                if pw:
                    # price no longer published: auto hold (released by the next successful parse), price/quote untouched
                    r["stale"] = {"reason": f"Rate withdrawn on {r['source_url']} (page: \"{pw.group(0)}\") at {stamp}; "
                                            "held, not shown or ranked, until a price is published again.", "auto": True}
                nc = no_capacity_sentence(doc["vendor"], r["gpu"], text)
                if nc:
                    # Gauge T73 fix7 #1: the vendor says no capacity now. Keep the last sourced price and quote (never
                    # rewritten), mark the row out of stock with the read time; core/gpu.py keeps it out of rankings.
                    r["no_capacity"] = {"reason": NO_CAPACITY_REASON, "read_at": fstamp, "source_url": r["source_url"], "page_text": nc}
                    msg = NO_CAPACITY_REASON
                else:
                    new_s, quote, msg = parse_listed({**r, "vendor": doc["vendor"]}, text)
                    if new_s is not None and is_rotating(r, doc["vendor"]) and abs(float(new_s) - r["price_usd"]) > 1e-9:
                        # Gauge spheron84: the page flips values between reads; change only when a second read
                        # >= ROTATING_CONFIRM_S later agrees (no second read available -> not applied)
                        rr = getattr(fetcher, "reread", None)
                        st2, body2 = rr(r["source_url"], ROTATING_CONFIRM_S) if rr else (None, "")
                        v2 = parse_rotating(r, page_text(body2))[0] if st2 == 200 else None
                        if v2 != new_s:
                            row["result"] = (f"NOT applied: rotating snapshot read {new_s} then {v2} "
                                             f"(needs two reads >= {ROTATING_CONFIRM_S}s apart to agree)")
                            new_s = None
                    if new_s is not None:
                        r.pop("no_capacity", None)
            if new_s is not None:
                new = float(new_s)
                old = r["price_usd"]
                pct = (new - old) / old * 100 if old else 0
                # A per-GPU quote cannot substantiate a changed whole-instance total in the
                # current evidence gate. Fail closed instead of writing an unpublishable price.
                n = r.get("gpu_count", 1) or 1
                quoted = [_num(m.group(1)) for m in PRICE_RE.finditer(quote or "")]
                if n > 1 and abs(new - old) > 1e-9 and not any(abs(v - new) < 1e-9 for v in quoted):
                    r["stale"] = {"reason": "Changed per-GPU vendor quote cannot substantiate the whole-instance total "
                                            "under the current evidence contract; held until re-sourced with supported evidence.", "auto": True}
                    row.update(result="HELD: changed whole-instance total missing from vendor quote")
                    new_s = None
                elif abs(pct) > MAX_AUTO_CHANGE_PCT:
                    conf, why = confirmation_for(r, doc["vendor"], new, now, confirmations)
                    if conf is None:
                        row.update(result=f"NOT applied: {old} -> {new} ({pct:+.1f}%) exceeds {MAX_AUTO_CHANGE_PCT:.0f}%; {why}")
                        new_s = None
                    else:
                        row["confirmation"] = conf
                if new_s is not None:
                    if abs(new - old) > 1e-9:
                        # use the text matched on the page: a quote holding several prices (e.g. on-demand + spot on one line)
                        # must not keep a sibling's old price (that broke the live source check on 2026-10-29)
                        r["quote"] = _current_quote(r["quote"], quote, old, new_s)
                        _set_price(r, new)
                    if abs(new - old) <= 1e-9:
                        r["quote"] = _current_quote(r["quote"], quote, old, new_s)  # sibling prices on the line may move
                        # URL move: the stored display line is gone, so adopt the matched
                        # visible sentence even if the price is unchanged. Not for rotating
                        # snapshots, which keep the last display line when the price is the same.
                        if (quote and not is_rotating(r, doc["vendor"])
                                and not r_shape_eq(r.get("quote") or "", quote)):
                            rx, _ = quote_pattern(r.get("quote") or "")
                            if not rx.search(text or ""):
                                r["quote"] = quote[:MAX_QUOTE]
                    if quote and r.get("price_status") == "marketplace":
                        r["quote"] = quote  # count/median/min all from this one API snapshot (Vast basis drifted 2026-10-29)
                    if quote and (aws_price_list.is_doc(doc) or aws_price_list.is_offer_url(r.get("source_url"))):
                        r["quote"] = quote  # Price List identity (version, publication date, RateCode) lives in this allowed field
                    eq = quote
                    if quote and re.search(r"\.\.\.|…", r["evidence"]["quote"]):  # keep the elided form (stays matchable)
                        eq = r["evidence"]["quote"]
                        if abs(new - old) > 1e-9:
                            eq = _swap_quote_price(eq, old, new_s)
                        r["quote"] = eq
                    r["evidence"] = {**{k: v for k, v in (r.get("evidence") or {}).items() if k not in ("source_url", "quote", "checked_at")},
                                     "source_url": r["source_url"], "quote": eq, "checked_at": fstamp}  # keep extra cited quotes (e.g. Modal preemption)
                    # AWS Price List Version, Publication Date and RateCode stay in evidence.quote
                    # (allowed field). Do not add extra evidence keys — record_problems rejects them.
                    r["verified_at"] = r["checked_at"] = fstamp
                    src_key = (doc["vendor"], r["source_url"])
                    if src_key not in source_receipt_ids:
                        source_receipt_ids[src_key] = new_price_check_request_id(doc["vendor"], fat or now)
                    r["check_request_id"] = source_receipt_ids[src_key]
                    if r.get("stale", {}).get("auto"):
                        del r["stale"]
                    row.update(result="changed" if abs(new - old) > 1e-9 else "unchanged", new=r["hourly_usd"])
                    if row.get("confirmation"):
                        r["price_confirmation"] = _confirmation_ref(row["confirmation"])
                    eff = parse_price_effective_at(text) if text else None
                    if eff is not None:
                        r["price_effective_at"] = _iso(eff)
                    succeeded += 1
            if not manual_hold:
                attempted += 1
            if new_s is None:
                if not manual_hold:
                    # Gauge strat2: a row that failed re-verification keeps its checked_at (no bump); the failed attempt
                    # is recorded separately (additive) so the feed never implies a check that did not confirm the price
                    r["last_failed_check_at"] = stamp
                age = now - datetime.fromisoformat(r["verified_at"])
                if not r.get("stale") and should_hold_unreadable_listed(r, text, msg):
                    r["stale"] = {"reason": unreadable_listed_hold_reason(r, msg, stamp, text), "auto": True}
                elif not r.get("stale") and age > timedelta(days=stale_days):
                    r["stale"] = {"reason": f"Price not re-verified on the vendor page since {r['verified_at'][:10]} "
                                            f"(> {stale_days} days); held out of rankings until re-verified.", "auto": True}
                row.setdefault("result", f"unreadable: {msg}" + ("; HELD (stale)" if r.get("stale", {}).get("auto") else ""))
                if manual_hold:
                    row["result"] = msg
            report.append(row)
        if attempted and succeeded == attempted:
            doc["checked_at"] = stamp
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", help="write a Markdown run summary here")
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()
    files = sorted(PRICING_DIR.glob("*.json"))
    docs = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    now = datetime.now(timezone.utc)
    rep = refresh(docs, Fetcher(), now)
    if not a.no_write:
        for f, d in zip(files, docs):
            f.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        gpu_history.write_snapshot(docs, now.date().isoformat())
    counts = {}
    for row in rep:
        k = row["result"].split(":")[0].split(" (")[0]
        counts[k] = counts.get(k, 0) + 1
    summary = ", ".join(f"{v} {k}" for k, v in sorted(counts.items()))
    lines = [f"GPU price refresh {_iso(now)}: {len(rep)} records: {summary}", ""]
    lines += [f"- {r['vendor']} {r['gpu']} ({r['tier']}): {r['result']}"
              + (f" {r['old']} -> {r['new']}" if r.get("result") == "changed" else "")
              + (f" [confirm {c.get('confirmed_by')} at {c.get('confirmed_at')}]"
                 if (c := r.get("confirmation")) else "")
              for r in rep]
    print("\n".join(lines))
    if a.report:
        Path(a.report).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())



def probe_cloudrift_reserved_cancel_terms(source: str | None, *, source_url: str = cancel_terms.CLOUDRIFT_TERMS_URL,
                                          collected_at: str, fetch_ok: bool, reason: str | None = None) -> dict:
    """Cancellation terms for CloudRift reserved (1 Month / 3 Month) rows.

    Terms are read from the vendor's published Legal Terms page, not the price
    chart. A failed fetch is unreadable and never stamps terms_read_at or the
    reserved row's verified_at / checked_at. Existing evidence quotes stay put.
    """
    return cancel_terms.probe_from_page(
        "CloudRift", source, source_url=source_url, terms_read_at=collected_at,
        fetch_ok=fetch_ok, reason=reason,
    )


def attach_cloudrift_reserved_cancel_terms(records: list[dict], cancellation: dict) -> list[dict]:
    return cancel_terms.attach_to_reserved_records(records, cancellation, vendor="CloudRift")
