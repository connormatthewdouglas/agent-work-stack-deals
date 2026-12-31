"""SEO landing pages for GPU rental prices, generated only from verified rates in core/gpu.py.

/gpu/cheapest-<model>-rental/ exists only for models with >= MIN_OFFERS verified offers from
>= MIN_VENDORS vendors; everything else is covered on /gpu/price-comparison/.
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from html import escape as html_escape
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from core.gpu import vendor_counts_label, PRICE_SCOPE, form_class, load_vendor_files, HOURS_PER_MONTH, HOURS_PER_MONTH_NOTE, MIN_OFFERS, MIN_VENDORS, SERVERLESS, build_rates, estimate, families, family_of, PAGE_ALSO  # noqa: E402
from core.availability_rate import RATE_FOOTNOTE, lapsed_phrase, overlay_published_rates, rate_phrase, zero_of_n_phrase  # noqa: E402
FEED_RATES = Path(__file__).resolve().parents[1] / "api" / "v1" / "gpu-prices.json"

def _page_rates(deals):
    return overlay_published_rates(build_rates(deals)["rates"], FEED_RATES)
from install_page import link_snippet as install_link_snippet

CALC = "tools/gpu-cost-calculator"
DEFAULT_HOURS = 100

# Footnote for every marketplace-median display. Verified against
# scripts/refresh_gpu_prices.py:market_stats (Vast.ai: verified, rentable,
# not-rented, on-demand, non-bid offers) and scripts/build_clore.py (Clore.ai:
# rented is false, on-demand USD listings; spot/bid excluded).
MARKETPLACE_MEDIAN_FOOTNOTE = "Marketplace medians are computed from in-stock listings only."

_READ_CLOCK: datetime | None = None


def parse_row_time(raw) -> datetime | None:
    """Parse a feed ISO timestamp, or None if it is missing or unusable. Never invent one."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        ts = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts


def row_checked_at(r: dict) -> str | None:
    """The feed's per-row observed/checked timestamp, or None. Never invent one."""
    for raw in (r.get("checked_at"), (r.get("evidence") or {}).get("checked_at"), r.get("verified_at")):
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    inner = r.get("row")
    if isinstance(inner, dict) and inner is not r:
        return row_checked_at(inner)
    return None


def has_stock_reading(r: dict) -> bool:
    """True when the feed has a stock check for this row (in, out, unknown-after-check, or stale)."""
    src = r["row"] if isinstance(r.get("row"), dict) and "availability" not in r else r
    a = src.get("availability") or {}
    return (a.get("in_stock") is not None or bool(a.get("checked_at"))
            or bool(a.get("availability_stale")) or bool(a.get("stock_read_at")))


def read_clock() -> datetime:
    """Age clock: the GPU feed's feed_updated_at, not the wall clock (same reason as the badge clock)."""
    global _READ_CLOCK
    if _READ_CLOCK is None:
        try:
            doc = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
            _READ_CLOCK = datetime.fromisoformat(str(doc["feed_updated_at"]).replace("Z", "+00:00"))
        except (OSError, ValueError, KeyError, TypeError):
            _READ_CLOCK = datetime.now(timezone.utc)
    if _READ_CLOCK.tzinfo is None:
        _READ_CLOCK = _READ_CLOCK.replace(tzinfo=timezone.utc)
    return _READ_CLOCK


def format_read_ago(ts: datetime, now: datetime) -> str | None:
    """Relative 'read Nh ago' label, or None when we must not claim 'ago' (timestamp after now)."""
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    sec = (now - ts).total_seconds()
    if sec < -60:
        return None
    if sec < 0:
        sec = 0
    if sec < 3600:
        return f"read {int(sec // 60)}m ago"
    if sec < 48 * 3600:
        return f"read {int(sec // 3600)}h ago"
    return f"read {int(sec // 86400)}d ago"


def read_time_html(r: dict, esc=None, now: datetime | None = None) -> str:
    """Per-row read time: 'read 3h ago' in a <time datetime> element, or 'read time unknown'."""
    esc = esc or (lambda s: html_escape(str(s), quote=True))
    raw = row_checked_at(r)
    if not raw:
        return "read time unknown"
    ts = parse_row_time(raw)
    if ts is None:
        return "read time unknown"
    iso = ts.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    # SEO audit 2026-12-24 (6.3): static HTML never bakes a relative "read Nh ago"; show the absolute UTC read time,
    # which stays true when a build freezes. The <time datetime> attribute is unchanged.
    u = ts.astimezone(timezone.utc)
    label = f"read {u:%Y-%m-%d %H:%M} UTC"
    return f'<time datetime="{esc(iso)}">{esc(label)}</time>'


def stock_label_html() -> str:
    return ' <small class="stock-reading-label">No stock reading</small>'


# P86: four display states taken only from existing availability fields.
# never_read vs stale are distinct (no stock timestamp vs a lapsed claim).
# "silent" is a recorded read (availability.checked_at or stock_read_at) where
# the vendor published no stock signal (in_stock is null, and it is not a stale
# prior claim). A no-signal check is not a stock read (Gauge #385 B1 (a)).
STOCK_STATE_FRESH = "fresh"
STOCK_STATE_SILENT = "silent"
STOCK_STATE_STALE = "stale"
STOCK_STATE_NEVER_READ = "never_read"

_STOCK_ROW_CLASSES = {
    STOCK_STATE_FRESH: "stock-checked",
    STOCK_STATE_SILENT: "stock-silent",
    STOCK_STATE_STALE: "stock-stale",
    STOCK_STATE_NEVER_READ: "no-stock-reading",
}

_STOCK_BADGES = {
    STOCK_STATE_SILENT: ("No stock signal",
                         "Read, but the vendor published no stock information"),
    STOCK_STATE_STALE: ("Stale",
                        "Stale: last good stock reading is older than the freshness window"),
    STOCK_STATE_NEVER_READ: ("Never read",
                             "Never read: no stock check has been taken for this row"),
}


def _availability_of(r: dict) -> dict:
    src = r["row"] if isinstance(r.get("row"), dict) and "availability" not in r else r
    a = src.get("availability") or {}
    return a if isinstance(a, dict) else {}


def stock_row_state(r: dict) -> str:
    """Classify a rate row into fresh, silent, stale, or never_read.

    Uses only existing availability fields. There is no special case for
    vendor-labelled static page labels: a current in_stock true/false claim
    that has not expired is fresh; a recorded read with in_stock null is
    silent; no timestamp is never_read. A static label with unknown
    availability is not 'listed and fresh'.
    """
    a = _availability_of(r)
    status = str(a.get("status") or "")
    if a.get("availability_stale") or status.startswith("unknown (stale"):
        return STOCK_STATE_STALE
    if a.get("in_stock") is not None:
        if _claim_expired(a):
            return STOCK_STATE_STALE
        return STOCK_STATE_FRESH
    # in_stock is null: a check with a timestamp is "read, nothing published",
    # even when an old no-signal expiry has passed (that is not a lapsed claim).
    if a.get("checked_at") or a.get("stock_read_at"):
        return STOCK_STATE_SILENT
    return STOCK_STATE_NEVER_READ


def _claim_expired(a: dict) -> bool:
    from core.stock_age import claim_expired
    return bool(claim_expired(a))


def row_stock_class(r: dict) -> str:
    return _STOCK_ROW_CLASSES[stock_row_state(r)]


def is_never_read_class(stock_cls: str) -> bool:
    return "no-stock-reading" in str(stock_cls).split()


def _stock_badge_modifier(state: str) -> str:
    """CSS modifier uses hyphens (never-read), not the internal underscore state name."""
    return str(state).replace("_", "-")


def stock_last_read_utc(r: dict) -> str | None:
    """Absolute 'YYYY-MM-DD HH:MM UTC' of the stock check, or None. Never invented."""
    a = _availability_of(r)
    raw = a.get("stock_read_at") or a.get("checked_at")
    ts = parse_row_time(raw) if raw else None
    if ts is None:
        return None
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def stock_status_badge_html(r: dict) -> str:
    """Visible text badge + aria-label for silent, stale, and never-read rows."""
    state = stock_row_state(r)
    badge = _STOCK_BADGES.get(state)
    if not badge:
        return ""
    text, aria = badge
    last = stock_last_read_utc(r) if state == STOCK_STATE_SILENT else None
    if last:
        text = f"{text} · last read {last}"
        aria = f"We read the vendor page (last read {last}) and it published no stock signal"
    esc = html_escape
    mod = _stock_badge_modifier(state)
    title = f' title="{esc(aria, quote=True)}"' if last else ""
    return (f' <span class="stock-status-badge stock-status-badge--{esc(mod, quote=True)}"'
            f' aria-label="{esc(aria, quote=True)}"{title}>{esc(text)}</span>')


def _stock_legend_id(rows: list[dict] | None = None, legend_id: str | None = None) -> str:
    """Unique id per table on a page. Prefix stays stock-status-legend."""
    if legend_id:
        return legend_id
    parts = []
    for r in rows or []:
        parts.append((r.get("advertiser"), r.get("gpu"), r.get("tier"), r.get("vram_gb"),
                      r.get("checked_at"), (r.get("availability") or {}).get("checked_at")))
    digest = hashlib.sha1(repr(parts).encode()).hexdigest()[:8]
    return f"stock-status-legend-{digest}"


def stock_status_legend_html(base: str | None = None, rows: list[dict] | None = None,
                             legend_id: str | None = None) -> str:
    """Legend for the four stock-row states. Linked from each price table."""
    from core.gpu_availability import BUILD_HORIZON_MIN
    base = (base or "https://thelanternworks.com").rstrip("/")
    href = f"{html_escape(base, quote=True)}/methodology/#stock-row-status"
    lid = html_escape(_stock_legend_id(rows, legend_id), quote=True)
    horizon = int(BUILD_HORIZON_MIN)
    return (
        f'<div class="stock-status-legend" id="{lid}">'
        "<p><strong>Stock status on this table.</strong> "
        f'See <a href="{href}">methodology: how stock status is shown</a>. '
        "States use the feed's availability fields only; sort order is unchanged.</p>"
        "<ul>"
        '<li><span class="stock-status-swatch stock-status-swatch--fresh" aria-hidden="true"></span>'
        "<span><strong>Listed and fresh</strong> — a current in-stock or out-of-stock "
        "reading, still inside the freshness window.</span></li>"
        '<li><span class="stock-status-swatch stock-status-swatch--silent" aria-hidden="true"></span>'
        "<span><strong>Read, nothing published</strong> — we read the vendor page "
        "(see last-read date) and it published no stock signal (hatched row and a "
        "“No stock signal” badge with the last-read date). This is not a claim that "
        "the read is current.</span></li>"
        '<li><span class="stock-status-swatch stock-status-swatch--stale" aria-hidden="true"></span>'
        f"<span><strong>Stale</strong> — the last good stock reading is older than the "
        f"freshness window. Static pages leave out claims within {horizon} minutes of "
        "expiry (collector cadence plus deploy); that cutoff is only for static output, "
        "not a consumer-side grace.</span></li>"
        '<li><span class="stock-status-swatch stock-status-swatch--never-read" aria-hidden="true"></span>'
        "<span><strong>Never read</strong> — no stock check has been taken for this row. "
        "Rows labelled “No stock reading” are visually separated from stock-checked rows "
        "(label plus muted style); sort order is unchanged.</span></li>"
        "</ul></div>"
    )


def median_footnote_html(rows: list[dict]) -> str:
    if any(r.get("price_status") == "marketplace" or "median" in str(r.get("price_basis") or "").lower() for r in rows):
        return f'<p class="meta" id="median-footnote">{MARKETPLACE_MEDIAN_FOOTNOTE}</p>'
    return ""


def no_stock_note_html(rows: list[dict], base: str | None = None, legend_id: str | None = None) -> str:
    """Legend under a price table, plus the existing never-read note when those rows appear."""
    if not rows:
        return ""
    return stock_status_legend_html(base, rows=rows, legend_id=legend_id)


def _money(x: float) -> str:
    from core.money import usd
    return usd(x)


def _vendor_url(gen, r: dict) -> str:
    return f"{gen.BASE}/deals/{gen.slug_for(r['deal_id'])}/" if r.get("deal_id") else (r.get("source_url") or "")


def _vendor_link(gen, r: dict) -> str:
    rel = "" if r.get("deal_id") else ' rel="noopener"'
    return f"<a href=\"{gen.esc(_vendor_url(gen, r))}\"{rel}>{gen.esc(r['advertiser'])}</a>"


def min_gpus_count(r: dict) -> int:
    """GPUs the row is sold as. Missing or non-integer counts as 1."""
    n = r.get("min_gpus") or 1
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        return 1
    return n


def min_gpus_phrase(r: dict) -> str:
    """Label for a multi-GPU minimum, empty when the row is a single GPU."""
    n = min_gpus_count(r)
    return f"{n}x GPU minimum" if n > 1 else ""


def is_serverless(r: dict) -> bool:
    """True when core.serverless.rate_reason holds the row.

    That is the same rule compare_gpu_prices uses: price_per_second_usd, or SERVERLESS_RE
    on tier, billing_unit, billing, price_basis_label, price_basis, or tier_class.
    The word "function" alone is not a signal. embed/rank.js isServerlessRate ports this.
    """
    from core.serverless import rate_reason
    return rate_reason(r) is not None


def headline_eligible(r: dict, gpus: int = 1) -> bool:
    """Row may be named at a requested GPU count.

    min_gpus uses core.gpu.min_gpus_unmet, the same rule as compare_gpu_prices(gpus=).
    Static headlines pass gpus=1. The calculator passes the selected count. Reserved rows
    and core.serverless.rate_reason rows are out at every count. JSON-LD, the homepage,
    the badge, and the calculator read this helper. A model headline with a GPU name goes
    through compare_gpu_prices instead.
    """
    from core.gpu import min_gpus_unmet
    if min_gpus_unmet(r, gpus):
        return False
    if (r.get("tier_class") or "on-demand") == "reserved":
        return False
    if is_serverless(r):
        return False
    return True


def serverless_mark(r: dict) -> str:
    """Table label. Empty when the tier text already says serverless."""
    if not is_serverless(r):
        return ""
    if "serverless" in (r.get("tier") or "").lower():
        return ""
    return " [serverless]"


def _rate_str(r: dict) -> str:
    phrase = min_gpus_phrase(r)
    if r["unit"] == "hour":
        s = f"{usd(r['price_usd'])}/hr"
        if r.get("price_status") == "marketplace":
            s += (f" (variable marketplace median, from in-stock listings only; "
                  f"lowest offer {usd(r['lowest_offer_usd'])}/hr, {r['offer_count']} offers)")
        if phrase:
            s += f" ({phrase}; sold only as {min_gpus_count(r)}-GPU instances)"
    else:
        n = min_gpus_count(r) if phrase else (r.get("gpu_count") or 1)
        if phrase or n > 1:
            s = f"{_money(r['price_usd'])}/GPU-mo ({n}x GPU minimum, {n}-GPU server {_money(r['server_price_usd'])}/mo)"
        else:
            s = f"{_money(r['price_usd'])}/mo"
    import gpu_display_notes as gdn
    return gdn.annotate_price_text(s, r)


def _rate_cell_html(esc, r: dict) -> str:
    """Rate cell: same wording as _rate_str, with source links when a display note applies."""
    import gpu_display_notes as gdn
    return gdn.annotate_price_html(_rate_str(r), r, esc)



def _billed_gpus(r: dict) -> int:
    """GPUs billed for one request of 1 GPU: whole servers/instances only (same rule as core.gpu.estimate)."""
    import math
    per = r.get("gpu_count") or 1
    return math.ceil(max(1, r.get("min_gpus") or 1) / per) * per


def _total_cell(r: dict, amount: float, hours) -> str:
    """T71: a money total for a row billed as a whole multi-GPU instance says so, so the row never silently switches
    from the per-GPU Rate column to a whole-instance total."""
    g = _billed_gpus(r)
    if g <= 1:
        return _money(amount)
    if r["unit"] == "hour":
        how = f"{g} GPUs × {usd(r['price_usd'])}/hr × {hours} h"
    else:
        how = f"{g} GPUs × {_money(r['price_usd'])}/GPU-mo"
    return f"{_money(amount)} <span class=\"meta\">(whole {g}-GPU instance: {how})</span>"


def _hours_cell(r: dict, amount: float, hours) -> str:
    """T78: a flat monthly plan costs the same at 100 h as at 730 h, so the N h/month column shows a dash and the
    flat-plan label instead of a number that looks like 100 h of use; Full month keeps the flat price."""
    if r["unit"] != "hour":
        return "— <span class=\"meta\">(flat monthly plan: same price at any hours; see Full month)</span>"
    return _total_cell(r, amount, hours)


def _lo_kind(r: dict) -> str:
    """T77: say when the lowest rate in the model summary is a spot/interruptible (or community) tier, as the GPU cost
    calculator does, so the two pages never contradict on what kind of rate it is."""
    if r.get("interruptible") or r.get("tier_class") == "interruptible":
        return f" <span class=\"meta\">({r['tier']}, interruptible)</span>"
    if r.get("tier_class") == "community":
        return f" <span class=\"meta\">({r['tier']})</span>"
    return ""


def _quote_html(esc, r: dict, n: int = 70) -> str:
    """H4: short cleaned excerpt; the full verbatim quote is one click away."""
    q = " ".join(((r.get("evidence") or {}).get("quote") or "").split())
    src = esc(r.get("source_url") or "")
    if r.get("price_status") == "marketplace":  # Vast.ai, Clore.ai: a summary of API fields, not page text
        return f"<a href=\"{src}\" rel=\"noopener\">API fields: {esc(q)}</a>"
    if len(q) <= n:
        return f"<a href=\"{src}\" rel=\"noopener\">\u201c{esc(q)}\u201d</a>"
    short = q[:n].rsplit(" ", 1)[0]
    return (f"<details class=\"quote\"><summary>\u201c{esc(short)}\u2026\u201d</summary>"
            f"<a href=\"{src}\" rel=\"noopener\">\u201c{esc(q)}\u201d</a></details>")


def _rate_tail(r: dict) -> str:
    """Trailing 7d observation, when the feed already has counts."""
    p = rate_phrase(r.get("availability_rate_7d")) or lapsed_phrase(r.get("availability_rate_7d"))
    return f"; {p}" if p else ""



def _expiry_claim_suffix(a: dict) -> str:
    """P76: label which claim the live expiry belongs to, and show an older in-stock claim's own expiry."""
    if not isinstance(a, dict):
        return ""
    from core.gpu_availability import et_time
    bits = []
    exp = a.get("availability_expires_at")
    if exp:
        claim = a.get("availability_expires_claim")
        # Full date+time stamp (P74 lesson): never a relative 'ago' or a time-of-day
        # without a date, which would go stale if the static page sits.
        if claim == "checked_at":
            bits.append(f"current-read expiry {et_time(exp)} (checked_at); after that treat as unknown")
        elif claim == "last_known_at":
            bits.append(f"last-known claim expiry {et_time(exp)} (last_known_at); after that treat as unknown")
        else:
            bits.append(f"valid until {et_time(exp)}; after that treat as unknown")
    lk_exp = a.get("last_known_expires_at")
    if lk_exp and lk_exp != exp:
        bits.append(f"last-known in-stock claim expiry {et_time(lk_exp)} (last_known_at)")
    return ("; " + "; ".join(bits)) if bits else ""


def _avail_cell(gen, r: dict) -> str:
    a = r.get("availability") or {}
    tail = _rate_tail(r)
    if a.get("basis") == "vendor_static_label":
        t = (a.get("checked_at") or "").replace("T", " ")[:16]
        return gen.esc(a["status"] + (f", seen {t} UTC" if t else "") + tail)
    if a.get("availability_stale"):
        age = stock_read_absolute_phrase(a)
        extra = f", {age}" if age and age not in (a.get("status") or "") else ""
        return gen.esc(a["status"] + extra + _expiry_claim_suffix(a) + tail)
    if a.get("in_stock") is None:
        from core.gpu import NO_STOCK_COLLECTION, NO_STOCK_COLLECTION_LABEL
        from core.gpu_availability import et_time
        if any(str(r.get("advertiser") or "").startswith(p) for p in NO_STOCK_COLLECTION):
            return gen.esc(NO_STOCK_COLLECTION_LABEL + tail)
        # Historical trailing 0/N or K/N: unknown prefix + check time, never a bare phrase that looks like a current claim.
        p = rate_phrase(r.get("availability_rate_7d"))
        when = a.get("checked_at") or (r.get("availability_rate_7d") or {}).get("last_check_at")
        if p:
            return gen.esc(f"unknown; {p}, last check {et_time(when)}" + _expiry_claim_suffix(a))
        if lp := lapsed_phrase(r.get("availability_rate_7d")):
            return gen.esc(lp + _expiry_claim_suffix(a))
        t = (a.get("checked_at") or "").replace("T", " ")[:16]
        if t:
            # A no-signal check is not a stock read (Gauge #385 B1 (a)).
            return gen.esc(f"unknown (no signal), checked {t} UTC" + _expiry_claim_suffix(a))
        # Never read: distinct from a check that has expired (P74 / Brain #1172).
        # "not checked" is explicit; a bare em dash reads as an empty in-stock cell (P90).
        return "not checked"
    # 0/N trailing reading: say "not observed in stock in N checks", not "out of stock" / "sold out".
    # Only when the current snapshot is out of stock. A live in-stock row must not take a lagging
    # 0/N series as the current claim (rate_7d is built from git history, so a capture just written
    # in the same lium-collect job is not in the series until the successful commit).
    ar = r.get("availability_rate_7d")
    zero = zero_of_n_phrase(ar) if a.get("in_stock") is False else None
    status = zero or a["status"]
    bits = [status]
    if a.get("stock_level"):
        bits.append(f"stock {a['stock_level']}")
    if a.get("offer_count") is not None:
        bits.append(f"{a['offer_count']} offers")
    if a.get("unrented_servers") is not None:
        bits.append(f"{a['unrented_servers']} unrented servers (one server may hold several GPUs)")
    regions_html = ""
    if a.get("available_regions"):
        from core.gpu_availability import et_hm, et_time
        rtxt = "regions " + "/".join(a["available_regions"][:6]) + ("…" if len(a["available_regions"]) > 6 else "")
        rx = a.get("regions_expires_at")
        if rx:  # v2.9: the region list has its own (1 h) expiry; the in-page script blanks it after that time
            rtxt += f" (regions valid until {et_time(rx)})"
            regions_html = f'<span data-rg-expires="{gen.esc(rx)}">{gen.esc(rtxt)}</span>'
        else:
            bits.append(rtxt)
    elif a.get("regions_expired"):
        bits.append(a.get("regions_note") or "region list expired")
    if a.get("source_label"):
        bits.append(a["source_label"])
    # For a non-zero trailing reading, append K/N (and any small-sample label). 0/N already replaced status.
    # A lagging 0/N on an in-stock row is omitted — it is not a current claim.
    if not zero:
        if p := rate_phrase(ar):
            if not (a.get("in_stock") is True and zero_of_n_phrase(ar)):
                bits.append(p)
    t = (a.get("checked_at") or "").replace("T", " ")[:16]
    sep = " (separate check, time shown)" if r.get("advertiser") == "Vast.ai" else ""
    exp = a.get("availability_expires_at")
    sep += _expiry_claim_suffix(a)
    age = stock_read_absolute_phrase(a, already_shown=t if t else None)
    age_bit = f", {age}" if age else ""
    body = gen.esc(", ".join(bits)) + (", " + regions_html if regions_html else "") + gen.esc((f", snapshot {t} UTC" if t else "") + age_bit + sep)
    if a.get("origin") in ("scout", "record") and t:
        return (f'<span data-av-checked="{gen.esc(a.get("checked_at") or "")}" data-av-expires="{gen.esc(exp or "")}">{body}</span>')
    return body


def _verified_cell(r: dict, esc) -> str:
    if r.get("price_rotates"):  # T87 follow-up: vendor rotates the displayed price over the day
        return esc(f"{(r['verified_at'] or '')[:10]} (rotating marketplace price: last read; Spheron shows different prices through the day)")
    if r.get("price_check") == "manual snapshot":
        return esc(f"manual snapshot {r['snapshot_at'][:16].replace('T', ' ')} UTC; held after {r['hold_after'][:10]} unless re-checked")
    if r.get("price_check") == "rotating snapshot":
        return esc(f"{(r['verified_at'] or '')[:10]} (rotating snapshot: page text changes between checks)")
    return esc(f"{(r['verified_at'] or '')[:10]} (daily)")


from core.gpu_availability import STOCK_EXPLAINER, REGIONS_NOTE as _REGIONS_NOTE  # noqa: E402
REGIONS_NOTE = _REGIONS_NOTE.replace("Scout cycle", "collector cycle")
from core.stock_age import NEVER_READ, stock_age_fields, stock_read_absolute_phrase  # noqa: E402
from core.deals import tie_label, out_of_stock, usd  # noqa: E402  (J3 tie rule shared with the MCP summary)


def _tied_names(gen, rows, best) -> str:
    """J3: the shared tie rule from core/deals.py (same as compare_gpu_prices)."""
    return gen.esc(tie_label(rows, best))


def site_rank_key(r: dict) -> tuple:
    """Table order for rows the page still shows, including multi-GPU and serverless rows.

    Same tuple compare_gpu_prices sorts by after it has filtered: reserved last, region-unresolved
    (pages do not set it), out of stock, hourly price, advertiser, gpu. Affiliate is not an input.
    Headlines do not use this key. They call compare_gpu_prices(..., gpus=) or
    cheapest_by_form_factor(rows, gpus), which apply min_gpus_unmet and rate_reason.
    """
    from core.deals import out_of_stock, tier_class
    return (
        tier_class(r) == "reserved",
        False,
        out_of_stock(r),
        r.get("hourly_equiv_usd"),
        r.get("advertiser") or "",
        r.get("gpu") or "",
    )


def rank_rates(rows: list[dict]) -> list[dict]:
    """site_rank_key order for tables. A cheaper N-GPU or serverless row stays in this list."""
    return sorted(rows, key=site_rank_key)


def first_single(rows: list[dict], *, payg_only: bool = True) -> dict | None:
    """First headline-eligible row. payg_only is retained so callers stay source-compatible; reserved is always out."""
    del payg_only
    for r in rows:
        if headline_eligible(r):
            return r
    return None


def _model_query(rows: list[dict]) -> str | None:
    """A compare_gpu_prices gpu string that matches every row, or None when the rows span models."""
    from core.deals import _tokens
    names = [r.get("gpu") or "" for r in rows if r.get("gpu")]
    sets = [set(_tokens(n)) for n in names]
    if not sets:
        return None
    common = set.intersection(*sets)
    if not common:
        return None
    shortest = min(names, key=len)
    q = [t for t in _tokens(shortest) if t in common]
    return " ".join(q) if q else None


def _pick_cheapest(rs: list[dict]) -> dict | None:
    """Headline for one model: compare_gpu_prices(..., gpus=1).

    The engine drops min_gpus above 1 (excluded_min_gpus), serverless (held_serverless),
    reserved (unless asked), and prices older than the current window. The returned row
    is the original dict, matched by rate_id. A mixed-model list falls back to
    headline_eligible over site_rank_key.
    """
    from core.deals import DealError, compare_gpu_prices
    from core.ids import rate_id
    query = _model_query(rs)
    if query:
        try:
            out = compare_gpu_prices({"rates": rs}, query, gpus=1, limit=1, on_demand_only=False, include_reserved=False)
        except DealError:
            return None
        results = out.get("results") or []
        if not results:
            return None
        want = results[0].get("rate_id")
        for r in rs:
            if rate_id(r) == want:
                return r
        return None
    return first_single(rank_rates(rs), payg_only=True)


def hourly_single(rows: list[dict]) -> list[dict]:
    """Hourly headline-eligible rows in core rank order, for per-hour headlines."""
    return rank_rates([r for r in rows if r.get("unit") == "hour" and headline_eligible(r)])


def _table(gen, rows: list[dict], full: dict[tuple, float], show_filter: bool = True) -> str:
    """H5: reserved/term-commitment rows get their own section, sorted by effective hourly rate with the term shown."""
    payg = [r for r in rows if r.get("tier_class") != "reserved"]
    res = rank_rates([r for r in rows if r.get("tier_class") == "reserved"])
    out = _table_one(gen, payg, full, show_filter=show_filter) if payg else ""
    if res:
        out += ("\n<h3 id=\"reserved-rates\">Reserved and term-commitment prices</h3>\n<p class=\"meta\">These need a reservation or minimum term "
                "(shown in the Type column), so they are kept out of the list above and are not ranked among pay-as-you-go rates. "
                "Sorted by effective hourly rate.</p>\n" + _table_one(gen, res, full, show_filter=False))
    return out


def _report_q(r: dict) -> str:
    """T40: /report-price/ prefill from the row's public identity only (no prices beyond the row)."""
    from urllib.parse import urlencode
    q = {"deal_id": r.get("deal_id") or "", "vendor": r.get("advertiser") or "", "gpu": r.get("gpu") or "",
         "tier": r.get("tier") or "", "vram_gb": r.get("vram_gb") or ""}
    return urlencode({k: v for k, v in q.items() if v})


def _report_link_html(gen, r: dict) -> str:
    """'Wrong price?' on a rate row: point at the on-site form only when that form is live."""
    from core import repo_links as rl
    from core.report_issue import form_live, report_issue_url
    esc = gen.esc
    if rl.is_self() and form_live():
        return f' <a class="meta" rel="nofollow" href="{esc(report_issue_url(r))}">Wrong price?</a>'
    if not rl.is_self():
        return f' <a class="meta" rel="nofollow" href="{gen.BASE}/report-price/?{esc(_report_q(r))}">Wrong price?</a>'
    return ""


def display_gpu(r: dict) -> str:
    """Display label only (row names stay as-is for joins): an H100 row with no form gets 'SXM (HGX)' when the vendor
    quote says HGX (HGX boards are SXM), else 'form not stated', so SXM and PCIe rows never read alike."""
    g = r.get("gpu") or ""
    if g == "H100":
        fc = r.get("form_class") or form_class(g, f"{r.get('basis') or ''} {(r.get('evidence') or {}).get('quote') or ''}")
        return "H100 SXM (HGX)" if fc == "SXM" else "H100 (form not stated)"
    return g


FORM_ORDER = ("SXM", "PCIe", "NVL", "form not stated")


def form_factor_heads(rows: list[dict]) -> list[tuple[str, dict | None]]:
    """Per form, the engine's cheapest_by_form_factor(rows, gpus=1) pick.

    That helper skips reserved rows, min_gpus_unmet(r, 1), and rate_reason, and returns
    nothing unless two forms remain. A single qualifying form is ranked with the same
    out-of-stock-then-price key. A form that exists only as multi-GPU or serverless rows
    is still listed, with no row.
    """
    from core.gpu import FORM_FACTOR_ORDER, form_of, min_gpus_unmet, split_by_form
    from core.deals import cheapest_by_form_factor, out_of_stock
    from core.ids import rate_id
    from core.serverless import rate_reason
    scoped = [r for r in rows if split_by_form(r.get("gpu"))]
    payg = [r for r in scoped if (r.get("tier_class") or "on-demand") != "reserved"]
    eligible = [r for r in payg if not min_gpus_unmet(r, 1) and not rate_reason(r)]
    by_id: dict = {}
    for r in eligible:
        by_id.setdefault(rate_id(r), r)
    picked: dict[str, dict] = {}
    for p in cheapest_by_form_factor(payg, 1):
        row = by_id.get(p["rate_id"])
        if row is not None:
            picked[p["form_factor"]] = row
    if len({form_of(r) for r in eligible}) < 2:
        for r in sorted(eligible, key=lambda r: (out_of_stock(r), r.get("hourly_equiv_usd"), r.get("advertiser") or "", r.get("gpu") or "")):
            picked.setdefault(form_of(r), r)
    forms = sorted({form_of(r) for r in payg}, key=lambda f: FORM_FACTOR_ORDER.index(f) if f in FORM_FACTOR_ORDER else 99)
    return [(f, picked.get(f)) for f in forms]


def _form_line_item(gen, model, label, r) -> str:
    tc = r.get("tier_class") or "on-demand"
    tags = (" <em>(spot/interruptible)</em>" if tc == "interruptible" or r.get("interruptible") else "")
    tags += " <em>(out of stock when checked)</em>" if out_of_stock(r) else ""
    cost = f", {_money(r['monthly_cost_usd'])} for {DEFAULT_HOURS} h" if r.get("monthly_cost_usd") is not None else ""
    return (f"<li><strong>{gen.esc(model)} {gen.esc(label)}</strong>: "
            f"{gen.esc(r['advertiser'])} ({gen.esc(r.get('tier') or '')}) at {gen.esc(_rate_str(r))}{cost}{tags}</li>")


def _form_eligible_rows(rows: list[dict]) -> list[dict]:
    """Same single-GPU, non-reserved, non-serverless set form_factor_heads ranks."""
    from core.gpu import min_gpus_unmet, split_by_form
    from core.serverless import rate_reason
    scoped = [r for r in rows if split_by_form(r.get("gpu"))]
    payg = [r for r in scoped if (r.get("tier_class") or "on-demand") != "reserved"]
    return [r for r in payg if not min_gpus_unmet(r, 1) and not rate_reason(r)]


def _form_split(gen, rows, claims_cheapest: bool = True) -> str:
    """gpu_poor #18: never rank SXM against PCIe as one 'cheapest' (H100, A100). The qualifying row is
    cheapest_by_form_factor's pick among single-GPU rows. min_gpus > 1 never fills the line.

    When one form lists more than one stated memory size (A100 40GB vs 80GB), each size gets its
    own line. A 40GB row is never the sole 'form not stated' cheapest for that form.
    """
    from core.deals import NVLINK_FORM_NOTE
    from core.gpu import form_of, split_by_form
    lines = form_factor_heads(rows)
    if not lines:
        return ""
    scoped = [r for r in rows if split_by_form(r.get("gpu"))]
    model = (scoped[0].get("canonical_model") or scoped[0]["gpu"]).split()[0]
    eligible = _form_eligible_rows(rows)
    items = ""
    for form, r in lines:
        label = "form not stated" if form == "not stated" else form
        if r is None:
            items += (f"<li><strong>{gen.esc(model)} {gen.esc(label)}</strong>: no single-GPU rate among tracked providers.</li>")
            continue
        form_rows = [x for x in eligible if form_of(x) == form]
        sizes = sorted({x.get("vram_gb") for x in form_rows if x.get("vram_gb") is not None})
        if len(sizes) > 1:
            for sz in sizes:
                group = [x for x in form_rows if x.get("vram_gb") == sz]
                pick = min(group, key=lambda x: (out_of_stock(x), x.get("hourly_equiv_usd"), x.get("advertiser") or "", x.get("gpu") or ""))
                items += _form_line_item(gen, model, f"{label} {sz} GB", pick)
        else:
            items += _form_line_item(gen, model, label, r)
    form_h = "Cheapest among tracked providers, by form factor" if claims_cheapest else "Among tracked providers, by form factor"
    line_w = "the cheapest" if claims_cheapest else "the lowest"
    mem_w = " (and memory size, when sizes differ),"
    return (f"  <h2>{form_h}</h2>\n  <p>SXM, PCIe and NVL {gen.esc(model)}s differ in memory bandwidth, interconnect and power, so compare within one form factor. "
            f"Each line is {line_w} single-GPU, non-reserved, non-serverless offer among tracked providers for that form{mem_w} preferring offers not marked out of stock. "
            "Availability comparisons built on a small sample (about 5–10 checks, or less than 24 hours of coverage) are labelled in the Availability column and should be read as price-only; N is stated. "
            "A form with only multi-GPU minimums or serverless rates says no single-GPU rate. "
            "\u201cForm not stated\u201d means the vendor page doesn't say which. " + gen.esc(NVLINK_FORM_NOTE) + "</p>\n  <ul>" + items + "</ul>\n")



def _table_one(gen, rows: list[dict], full: dict[tuple, float], show_filter: bool = True) -> str:
    esc = gen.esc
    trs = []
    from core.gpu import NO_STOCK_COLLECTION
    # Keep the column when every scout claim has expired, when a no-stock-collection vendor is listed,
    # or when a row is silent / never-read, so those labels never silently disappear.
    has_av = any((r.get("availability") or {}).get("in_stock") is not None
                 or (r.get("availability") or {}).get("availability_stale")
                 or (r.get("availability") or {}).get("checked_at")
                 or (r.get("availability") or {}).get("stock_read_at")
                 or stock_row_state(r) in (STOCK_STATE_SILENT, STOCK_STATE_STALE, STOCK_STATE_NEVER_READ)
                 or any(str(r.get("advertiser") or "").startswith(p) for p in NO_STOCK_COLLECTION)
                 for r in rows)
    kinds = {"manual snapshot" if str((r.get("availability") or {}).get("refresh", "")).startswith("manual") else "automated check"
             for r in rows if (r.get("availability") or {}).get("in_stock") is not None
             or (r.get("availability") or {}).get("checked_at")}  # unknown-but-checked rows are shown in the column too
    av_head = "automated check or manual snapshot (Clore)" if len(kinds) > 1 else (kinds.pop() if kinds else "automated check")
    for i, r in enumerate(rows, 1):
        tc = r.get("tier_class") or "on-demand"
        badge = "" if tc == "on-demand" else f" <strong>[{esc(tc)}]</strong>"
        mark = serverless_mark(r).strip()
        srv = f" <strong>[{esc(mark)}]</strong>" if mark else ""
        stock_cls = row_stock_class(r)
        stock_lbl = stock_label_html() if is_never_read_class(stock_cls) and has_av else ""
        badge = stock_status_badge_html(r)
        av_cell = (_avail_cell(gen, r) + badge + stock_lbl) if has_av else ""
        vendor_cell = _vendor_link(gen, r) + (badge if not has_av else "")
        _av = r.get("availability") if isinstance(r.get("availability"), dict) else {}
        _stock_flag = "in" if (_av.get("in_stock") is True and not _av.get("availability_stale")) else "other"
        _fam_key = family_of(r.get("gpu") or "") or (r.get("gpu") or "").lower()
        _vram_num = int(r["vram_gb"]) if isinstance(r.get("vram_gb"), (int, float)) else 0
        _hr_num = f"{float(r['hourly_equiv_usd']):.4f}" if isinstance(r.get("hourly_equiv_usd"), (int, float)) else "999999"
        trs.append(
            f"<tr data-tier=\"{esc(tc)}\" data-gpu=\"{esc(display_gpu(r))}\" data-fam=\"{esc(_fam_key)}\" data-vendor=\"{esc(r['advertiser'])}\" data-vram=\"{_vram_num}\" data-hourly=\"{_hr_num}\" data-stock=\"{_stock_flag}\" class=\"{stock_cls}\"><td data-label=\"#\">{i}</td><td data-label=\"GPU\">{esc(display_gpu(r))}{(' ' + str(r['vram_gb']) + ' GB') if r.get('vram_gb') else ''}</td>"
            f"<td data-label=\"Vendor\">{vendor_cell}</td>"
            f"<td data-label=\"Type\">{esc(r['tier'])}{badge}{srv}</td><td data-label=\"Rate\">{_rate_cell_html(esc, r)}</td>"
            f"<td data-label=\"{DEFAULT_HOURS} h/month\"><strong>{_hours_cell(r, r['monthly_cost_usd'], DEFAULT_HOURS)}</strong></td><td data-label=\"Full month\">{_total_cell(r, full[_key(r)], HOURS_PER_MONTH)}</td>"
            f"<td data-label=\"Vendor quote\">{_quote_html(esc, r)}</td>"
            f"<td data-label=\"Verified\">{_verified_cell(r, esc)}</td>"
            f"<td data-label=\"Read\">{read_time_html(r, esc)}</td>" + (f"<td data-label=\"Availability\">{av_cell}</td>" if has_av else "")
            + f"<td data-label=\"Link\">{'Referral link' if (r.get('affiliate') or r.get('referral_label')) else 'Direct link'}{_report_link_html(gen, r)}</td></tr>")
    tid = "rt" + hashlib.sha1(repr([_key(r) for r in rows]).encode()).hexdigest()[:8]
    filt = (f"<p><label><input type=\"checkbox\" onchange=\"document.querySelectorAll('#{tid} tbody tr').forEach("
            f"function(t){{t.hidden=this.checked&&t.dataset.tier!=='on-demand'}}.bind(this))\"> On-demand only</label> "
            "(hides spot/interruptible, community-hosted, marketplace and flat monthly rates; those are labelled in the Type column)</p>")
    if not show_filter:
        filt = ""
    return (filt + f"<div class=\"tscroll rates-cards\"><table class=\"howto\" id=\"{tid}\"><thead><tr><th>#</th><th>GPU</th><th>Vendor</th><th>Type</th>"
            f"<th>Rate</th><th>{DEFAULT_HOURS} h/month</th><th title=\"hourly rate x {HOURS_PER_MONTH} h ({HOURS_PER_MONTH_NOTE}; x GPUs billed); monthly plans at their flat price\">Full month ({HOURS_PER_MONTH_NOTE}: rate × {HOURS_PER_MONTH}; × GPUs for whole multi-GPU instances; flat plans as listed)</th><th>Vendor quote</th>"
            "<th>Price verified</th><th>Read</th>" + (f"<th>Availability ({av_head}, time shown)</th>" if has_av else "") + "<th>Link</th></tr></thead><tbody>\n" + "\n".join(trs) + "\n</tbody></table></div>"
            + median_footnote_html(rows) + no_stock_note_html(rows, getattr(gen, "BASE", None))
            + "<p class=\"meta\"><strong>Prices are GPU-hour only</strong>: they exclude storage, data egress and taxes. "
            "Each Vendor quote links that vendor's pricing page, where those costs are listed if published. <strong>Link:</strong> \u201cReferral link\u201d means Lantern Works may earn a commission if you sign up through it; \u201cDirect link\u201d goes to the vendor with no referral. Neither affects order. "
            "<strong>Vendor quote:</strong> a short excerpt of the vendor's pricing page; open it for the full text and source. "
            + ("<strong>Availability:</strong> \u201cnot checked\u201d means no stock check has been taken for that offer. "
               + STOCK_EXPLAINER + " " + RATE_FOOTNOTE + " " + REGIONS_NOTE + " " if has_av else
               "<strong>Availability</strong> is hidden because no vendor in this table publishes a stock signal yet; once one does, it shows as an automated check "
               "(" + STOCK_EXPLAINER + " " + RATE_FOOTNOTE + ") ")
            + "Vast.ai offer counts come from a separate check at the time shown, not the price-quote check, so counts and minimums can differ.</p>")


def _jsonld(page_url: str, name: str, rows: list[dict], faqs: list[tuple[str, str]], gen) -> str:
    items = [{"@type": "ListItem", "position": i, "name": f"{r['advertiser']} {r['gpu']} ({r['tier']}) {_rate_str(r)}",
              "url": _vendor_url(gen, r)} for i, r in enumerate(rows, 1)]
    graph = [{"@type": "ItemList", "name": name, "url": page_url, "itemListOrder": "https://schema.org/ItemListOrderAscending",
              "numberOfItems": len(items), "itemListElement": items},
             {"@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q,
                                                   "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faqs]}]
    data = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/ld+json">{data}</script>'


_FROM_PRICE = __import__("re").compile(r"\$([0-9]+(?:\.[0-9]+)?)\s*/\s*([A-Za-z]{1,8})\b")


def price_block(gen, rows: list[dict], deals: list[dict] | None = None) -> str:
    """Brain #247: short machine-readable price block for agents. GPU pages: model, vendor, usd_per_hr, quote_currency,
    checked_at from gpu-prices.json rows, sorted by cost (never by referral). Non-GPU pages: the deal's cited price_usd and
    unit; usd_per_hr is null with a reason unless the cited price is per hour."""
    from core.referrals import referral_fields_for
    items = []
    for r in sorted(rows, key=lambda r: (r["hourly_equiv_usd"], r["advertiser"], r["gpu"])):
        it = {"model": r["gpu"], "vendor": r["advertiser"], "tier": r.get("tier"), "form_factor": r.get("form_factor"),
              "usd_per_hr": r["hourly_equiv_usd"], "quote_currency": "USD", "checked_at": r.get("verified_at"),
              "source_url": r.get("source_url"), **referral_fields_for(r)}
        if min_gpus_count(r) > 1:
            it["min_gpus"] = min_gpus_count(r)
        items.append(it)
    for d in deals or []:
        if not d.get("source_url") or not d.get("verified_at"):
            continue  # Gauge strat2 re1: a block row needs a source and a check date (e.g. DataImpulse has neither)
        cited = d.get("price_usd") is not None
        price, unit, options = d.get("price_usd"), d.get("unit"), None
        if not cited:  # parse a cited "from $X/unit [or $Y/unit]" (9Proxy) without touching the vendor quote
            opts = [(float(a), b.strip()) for a, b in _FROM_PRICE.findall(" ".join(str(d.get(k) or "") for k in ("unit", "title")))]
            opts = list(dict.fromkeys(opts))
            if opts:
                cited, price, unit = True, opts[0][0], f"per {opts[0][1]}"
                options = [{"price_usd": a, "unit": f"per {b}"} for a, b in opts] if len(opts) > 1 else None
        hourly = cited and "hour" in str(unit or "").lower().split(";")[0] and "/mo" not in str(unit or "")
        it = {"model": d.get("title") or d["advertiser"], "vendor": d["advertiser"], "quote_currency": d.get("currency") or "USD",
              "price_usd": price if cited else None, "unit": unit if cited else None,
              "usd_per_hr": price if hourly else None, "price": d.get("price_text"),
              "checked_at": d.get("verified_at"), "source_url": d.get("source_url"), **referral_fields_for(d)}
        if options:
            it["price_options"] = options
        if not hourly:
            it["usd_per_hr_null_reason"] = (f"cited price is {unit}, not per hour" if cited
                                            else "no numeric price cited for this deal")
        items.append(it)
    gpu = bool(rows) and not deals
    data = {"schema": "lantern-works-price-block/1",
            "feeds": ([f"{gen.BASE}/api/v1/gpu-prices.json"] if gpu else [f"{gen.BASE}/api/v1/deals.json", f"{gen.BASE}/api/v1/stack-pricing.json"]),
            "mcp": "compare_gpu_prices (brief mode)" if gpu else "compare_deals / search_deals",
            "items": items}
    js = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/json" id="lw-price-block">{js}</script>\n'


def _faq_html(gen, faqs) -> str:
    return "\n".join(f"<h3>{gen.esc(q)}</h3>\n<p>{gen.esc(a)}</p>" for q, a in faqs)


def _mem_label(rows, r) -> str:
    """J8: name the memory size when the model's rows mix sizes (e.g. A100 40GB vs 80GB)."""
    sizes = {x.get("vram_gb") for x in rows if x.get("vram_gb")}
    if len(sizes) > 1 and r.get("vram_gb") and f"{r['vram_gb']}GB" not in r["gpu"]:
        return f"{r['gpu']} {r['vram_gb']}GB"
    return r["gpu"]


def _mem_note(gen, rows, od) -> str:
    """J8: if the cheapest on-demand row is not the largest memory size, also name the cheapest on-demand row of the
    same GPU name at the largest size (from the feed, not marked out of stock)."""
    sizes = {x.get("vram_gb") for x in rows if x.get("vram_gb")}
    if len(sizes) < 2 or not od.get("vram_gb") or od["vram_gb"] == max(sizes):
        return ""
    base = od["gpu"].split()[0]  # every variant (SXM, PCIe, unlabelled) of the same model at the largest size
    big = [x for x in rows if x["gpu"].split()[0] == base and x.get("vram_gb") == max(sizes)
           and (x.get("tier_class") or "on-demand") == "on-demand" and not out_of_stock(x)
           and headline_eligible(x)]
    if not big:
        return ""
    b = min(big, key=lambda x: (x["monthly_cost_usd"], x["advertiser"]))
    return (f" \u2014 memory sizes differ; cheapest on-demand {gen.esc(base)} {max(sizes)}GB among tracked providers: "
            f"{_tied_names(gen, big, b)} {gen.esc(b['gpu'])} {max(sizes)}GB at {_money(b['monthly_cost_usd'])} per {DEFAULT_HOURS} h")


def _stock_tag(gen, r) -> str:
    """0.3.30: name the stock check only for a fresh in-stock row (stale checks are unknown; the inline script flips it after 8 h)."""
    a = r.get("availability") if isinstance(r.get("availability"), dict) else {}
    if a.get("in_stock") is not True or a.get("availability_stale") or not a.get("checked_at"):
        return ""
    from core.gpu_availability import et_hm, et_time
    exp = a.get("availability_expires_at") or ""
    tail = _expiry_claim_suffix(a)
    return (f' <small data-av-checked="{gen.esc(a["checked_at"])}" data-av-expires="{gen.esc(exp)}">(available when checked at '
            f'{gen.esc(et_time(a["checked_at"]))}{gen.esc(tail)})</small>')


def _od_note(gen, rows, cheapest, claims_cheapest: bool = True) -> str:
    """When the overall cheapest isn't on-demand, say so and name the on-demand rate (audit T9/M6).

    Use "cheapest on-demand" only when claims_cheapest (MIN_VENDORS ranked advertisers);
    otherwise "lowest on-demand", same bar as _form_split.
    """
    tc = cheapest.get("tier_class") or "on-demand"
    if tc == "on-demand":
        return " (on-demand)" + _mem_note(gen, rows, cheapest)
    od = next((r for r in rows if (r.get("tier_class") or "on-demand") == "on-demand" and headline_eligible(r)), None)
    word = "cheapest" if claims_cheapest else "lowest"
    tail = (f"; {word} <strong>on-demand</strong> among tracked providers: {_tied_names(gen, rows, od)} {gen.esc(_mem_label(rows, od))} ({gen.esc(od['tier'])}) at "
            f"{_money(od['monthly_cost_usd'])}{_mem_note(gen, rows, od)}") if od else "; no on-demand rate is tracked for this model"
    return f" — note: that rate is <strong>{gen.esc(tc)}</strong>{tail}"


def _full_map(rates):
    """Full-month cost per row, keyed by the row's full identity. (deal_id, gpu, tier) was NOT unique: vendors without a
    deal_id (Lambda, Verda, DigitalOcean...) collided, so a row could show another row's monthly total. Per row:
    hourly rate x 730 h (average month, 24 × 365 / 12; a 30-day month such as November is 720 h) x GPUs billed (min_gpus when sold only as multi-GPU instances); flat monthly = monthly price."""
    out = {}
    for r in rates:
        k = _key(r)
        assert k not in out, f"duplicate GPU rate identity {k}"
        out[k] = estimate([r], HOURS_PER_MONTH)[0]["monthly_cost_usd"]
    return out


def _freshness(rows) -> str:
    if not rows:
        return "no current ranked rate"
    return max((r["verified_at"] or "")[:10] for r in rows)


def write_model_page(gen, slug: str, fam: dict, all_rates: list[dict]) -> str:
    name = fam["name"]
    # K1: rows not marked out of stock first, out-of-stock after, each group by price (same rule as /cost/ and MCP)
    rows = sorted(estimate(fam["rates"], DEFAULT_HOURS), key=out_of_stock)
    full = _full_map(fam["rates"])
    hourly = hourly_single(rows)
    by_full = sorted(rows, key=lambda r: (out_of_stock(r), full[_key(r)]))
    fresh = _freshness(rows)
    path = f"gpu/cheapest-{slug}-rental"
    url = f"{gen.BASE}/{path}/"
    calc = f"{gen.BASE}/{CALC}/?" + urlencode({"hours": DEFAULT_HOURS, "gpus": 1, "gpu": name})
    cheapest = first_single(rows)
    import spec_pages as _sp
    claim = _sp.claims_cheapest(rows)
    if claim:
        title = f"{name} rental, cheapest among tracked providers: {len(rows)} verified prices ({fresh})"
    elif rows:
        title = f"{name} rental prices among tracked providers: {len(rows)} verified prices ({fresh})"
    else:
        title = f"{name} rental prices among tracked providers (no current ranked rate)"
    shown = hourly[0] if hourly else cheapest
    desc = (f"{name} cloud rental among tracked providers from {_rate_str(shown)}: {len(rows)} verified offers from "
            f"{', '.join(fam['vendors'])}, sorted by monthly cost, with vendor quotes and dates.") if shown else (
            f"{name} cloud rental among tracked providers: no current ranked rate. "
            "Last sourced prices are held and are not ranked.")
    faqs = []
    if claim and hourly:
        h = hourly[0]
        faqs.append((f"What is the cheapest {name} per hour among tracked providers?",
                     f"{h['advertiser']} {h['gpu']} ({h['tier']}) at {_rate_str(h)}, per the vendor's pricing page checked {h['verified_at'][:10]}. "
                     f"That's {_money(h['price_usd'] * DEFAULT_HOURS)} for {DEFAULT_HOURS} GPU hours."))
    f0 = first_single(by_full)
    if f0 is not None:
        faqs.append((f"What does a full month of {name} cost?",
                     f"Running one GPU all month ({HOURS_PER_MONTH_NOTE}), the lowest verified option among tracked providers is {f0['advertiser']} {f0['gpu']} "
                     f"({f0['tier']}) at about {_money(full[_key(f0)])}."))
    if any(r["tier"] == "On-demand (Community Cloud)" for r in rows):
        faqs.append(("What is the difference between RunPod Community Cloud and Secure Cloud?",
                     "Both are per-hour pods. Community Cloud runs on vetted third-party hosts and costs less; Secure Cloud runs in "
                     "RunPod's partner data centers. Pick Secure Cloud for sensitive data or stricter uptime needs."))
    if any(r["tier"] == SERVERLESS for r in rows):
        faqs.append(("How does Modal's per-second price compare with an hourly pod?",
                     "Modal bills GPU time per second only while your function runs, so idle time costs nothing. Its listed rates are for "
                     "preemptible functions; non-preemptible execution is 3x and choosing a region adds 1.15-1.75x (per modal.com/pricing). "
                     "The hourly figure shown is the per-second rate x 3600."))
    if any(r["unit"] == "month" for r in rows):
        faqs.append(("Why are dedicated servers listed with a flat price?",
                     "Dedicated GPU servers bill a fixed monthly price whatever your usage, so they only pay off when the GPU runs most of the month."))
    faqs.append(("What isn't included in these prices?",
                 "Storage, data egress, extra vCPU/RAM and taxes. Prices are list or 'from' prices; confirm on the vendor page before you rent."))
    faqs.append(("How are these prices verified?",
                 "Each row quotes the vendor's own pricing page and shows the date it was checked. Offers without a verified price aren't listed, "
                 "and referral links don't change the order."))
    if cheapest is None:
        lead = "No single-GPU pay-as-you-go rate is tracked for this model. Multi-GPU minimums are listed in the table and are not named as the single-GPU price."
    else:
        singles = [r for r in rows if headline_eligible(r)]
        lead_h = "Cheapest among tracked providers" if claim else "Among tracked providers"
        lead = (f"{lead_h} for {DEFAULT_HOURS} hours a month: <strong>{_tied_names(gen, singles, cheapest)} "
                f"{gen.esc(_mem_label(singles, cheapest))} ({gen.esc(cheapest['tier'])})</strong>{_stock_tag(gen, cheapest)} at "
                f"{_money(cheapest['monthly_cost_usd'])}{_od_note(gen, singles, cheapest, claims_cheapest=claim)}.")
    if claim:
        h1_text = f"{gen.esc(name)} rental: cheapest among tracked providers"
    else:
        h1_text = f"{gen.esc(name)} rental prices among tracked providers"
    meta_text = (f"Prices verified through {fresh} · {len(rows)} offers from {len(fam['vendors'])} vendors · sorted by cost for {DEFAULT_HOURS} GPU hours/month"
                 if rows else "No current ranked rate (last sourced prices held, not ranked).")
    body = f"""  <nav class="crumbs"><a href="{gen.BASE}/">Lantern Works</a> › <a href="{gen.BASE}/gpu/price-comparison/">GPU prices</a> › {gen.esc(name)}</nav>
  <h1>{h1_text}</h1>
  <p class="meta">{meta_text}</p>
  <p>{lead} <a href="{calc}">Change hours or GPU count in the calculator</a>.</p>
{_form_split(gen, rows, claims_cheapest=claim)}{_table(gen, rows, full)}
  <p>Basis: hourly rate × hours; dedicated servers are a flat monthly price. One GPU. Excludes storage, egress and tax.</p>
{accuracy_html(gen, fam['rates'])}{changes_html(gen, slug)}  <h2>FAQ</h2>
{_faq_html(gen, faqs)}
  <h2>More</h2>
  <ul><li><a href="{calc}">GPU cost calculator ({gen.esc(name)} prefilled)</a></li>{_more_links(gen, exclude=path)}<li><a href="{gen.BASE}/compare/cheap-gpu-rental/">GPU rental deals comparison</a></li><li><a href="{gen.BASE}/api/v1/gpu-prices.json">gpu-prices.json</a> for agents</li></ul>
  {_jsonld(url, title, rows, faqs, gen)}
"""
    out = ROOT / path / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    # /gpu/<model>-rental-price/ (spec_pages) is the canonical page for each model; this one stays reachable, out of the sitemap.
    canon = f"{gen.BASE}/gpu/{slug}-rental-price/"
    robots = "index,follow" if rows else "noindex,follow"
    out.write_text(gen.page_shell(title, desc, canon, body + install_link_snippet(gen.BASE), robots=robots), encoding="utf-8")
    return path


def marketplace_median_rows(rates: list[dict]) -> list[dict]:
    """Ranked rows that are marketplace medians (Gauge G4). Same rule as the homepage note."""
    return [r for r in rates if r.get("offer_count") or "median" in str(r.get("price_basis") or "").lower()]


def marketplace_median_phrase(med: list) -> str | None:
    """Homepage wording for how many ranked rows are marketplace medians. None when there are none."""
    if not med:
        return None
    if len(med) == 1:
        return "1 of those rows is a marketplace median"
    return f"{len(med)} of those rows are marketplace medians"


def held_stale_count_note(held: list[dict], held_prices: int) -> str:
    """P136 clarity: held_stale[] counts entries; the held-back count on this page counts price records."""
    entries = len(held)
    records = sum(len(h.get("records") or []) for h in held)
    pl = lambda n, w: f"{n} {w}{'' if n == 1 else 's'}"
    note = (f"Counting note: <code>held_stale[]</code> in gpu-prices.json lists {entries} {'entry' if entries == 1 else 'entries'} "
            f"(one entry per held vendor source or listing), and those entries hold {pl(records, 'price record')} in total")
    if records != held_prices:
        note += f"; the {pl(held_prices, 'price')} held back above {'is' if held_prices == 1 else 'are'} the price records inside the stale or thin-marketplace entries"
    else:
        note += f", which is the {held_prices} counted above"
    return note + ". "


def rate_count_note(gen, deals: list[dict]) -> str:
    """#31: say exactly what the 'N rates from M vendors' headline counts vs the rows in gpu-prices.json."""
    from collections import Counter
    doc = build_rates(deals)
    rates = doc["rates"]
    tc = Counter(r.get("tier_class") or "on-demand" for r in rates)
    parts = ", ".join(f"{n} {k}" for k, n in sorted(tc.items(), key=lambda kv: (-kv[1], kv[0])))
    held = doc.get("held_stale") or []
    owner = [h for h in held if h.get("reason") == "owner_hold"]
    pending = [h for h in held if str(h.get("reason") or "").startswith("not yet in effect:")]
    rest = [h for h in held if h.get("reason") != "owner_hold" and not str(h.get("reason") or "").startswith("not yet in effect:")]
    unp = doc.get("unpriced") or []
    pl = lambda n, w: f"{n} {w}{'' if n == 1 else 's'}"
    med = marketplace_median_rows(rates)  # Gauge G4
    resv = tc.get("reserved", 0)
    out = (f"How we count: {pl(len(rates), 'rate')} from {gen.esc(vendor_counts_label(rates))}, which is every priced row in "
           f"<a href=\"{gen.BASE}/api/v1/gpu-prices.json\">gpu-prices.json</a> ({gen.esc(parts)}). ")
    if med:
        out += (f"{marketplace_median_phrase(med)} "
                f"(each summarises many listings from {gen.esc(', '.join(sorted({r['advertiser'] for r in med})))}, not one offer; "
                f"{MARKETPLACE_MEDIAN_FOOTNOTE[0].lower() + MARKETPLACE_MEDIAN_FOOTNOTE[1:]}). ")
    if resv:
        out += f"{pl(resv, 'reserved or term-contract rate')} {'is' if resv == 1 else 'are'} included in the count but left out of the cheapest among tracked providers ranking. "
    if owner:
        names = ", ".join(sorted({h["vendor"] for h in owner}))
        n = sum(len(h.get("records") or []) for h in owner)
        out += f"Temporarily held, not a live verified price: {pl(n, 'price')} from {gen.esc(names)}. "
    if pending:
        names = ", ".join(sorted({h["vendor"] for h in pending}))
        n = sum(len(h.get("records") or []) for h in pending)
        out += (f"Not counted as current: {pl(n, 'price')} from {gen.esc(names)} listed on the vendor public page "
                f"but not yet in effect (price_effective_at in the future). ")
    if rest:
        held_n = sum(len(h.get("records") or []) for h in rest)
        held_v = sorted({h["vendor"] for h in rest})
        out += f"Not counted: {pl(held_n, 'price')} from {pl(len(held_v), 'vendor')} we're holding back because the page was stale or the marketplace too thin. "
        out += held_stale_count_note(held, held_n)
    if unp:
        out += f"{'Also not counted' if owner or rest or pending else 'Not counted'}: {pl(len(unp), 'vendor')} with no price we could verify."
    return out


def t41_21_rates(rates: list[dict], name: str) -> list[dict]:
    """Rate set T41-21 uses for one price-comparison summary row.

    If `name` is a tracked family, include prefix variants at a word boundary
    (`H200 NVL` on the H200 row). Otherwise exact gpu match only. Mirrors
    tests/release_gate/run_t41.py (T41-21). family_of / PAGE_ALSO are unchanged:
    H200 NVL still has its own row, and offer counts stay family-exact.
    """
    from core.gpu import family_of
    if family_of(name):
        return [r for r in rates if r["gpu"] == name or r["gpu"].startswith(name + " ")]
    return [r for r in rates if r["gpu"] == name]


def lowest_payg(rs: list[dict], now=None) -> dict | None:
    """Named lowest single-GPU pay-as-you-go rate for the price-comparison summary (T41-21).

    Uses core.deals.payg_eligible (168 h stale cut, no lead_key) at now or now_utc(),
    the same helper and clock as the release gate. _pick_cheapest / compare_gpu_prices
    still apply lead_key for tool and homepage ranking and must not fill this cell.
    """
    from core.deals import payg_eligible
    from core.gpu_availability import now_utc
    rows = payg_eligible(rs, now_utc() if now is None else now)
    return rows[0] if rows else None


def _low_cell(gen, lo: dict | None, row_name: str | None = None) -> str:
    """Summary lowest cell. Name the GPU when it differs from the row (T41-21 prefix variants)."""
    if lo is None:
        return "no single-GPU pay-as-you-go rate"
    variant = f" ({gen.esc(lo['gpu'])})" if row_name and lo.get("gpu") and lo["gpu"] != row_name else ""
    return f"{gen.esc(lo['advertiser'])} {gen.esc(_rate_str(lo))}{variant}{_lo_kind(lo)}"


def write_overview(gen, rates: list[dict], fams: dict, pages: dict[str, str]) -> str:
    path = "gpu/price-comparison"
    url = f"{gen.BASE}/{path}/"
    rows = rank_rates(estimate(rates, DEFAULT_HOURS))  # core price rank: reserved last, out of stock last
    full = _full_map(rates)
    fresh = _freshness(rows)
    vendors = sorted({r["advertiser"] for r in rates})
    summary = []
    for slug, f in fams.items():
        own = [r for r in f["rates"] if family_of(r["gpu"]) == slug]  # H100 NVL counts in its own row here
        if not own:
            continue
        lo = lowest_payg(t41_21_rates(rates, f["name"]))  # T41-21: H200 NVL counts toward the H200 lowest cell
        link = f'<a href="{gen.BASE}/{pages[slug]}/">{gen.esc(f["name"])}</a>' if slug in pages else gen.esc(f["name"])
        note = "" if f["page"] else " <em>(few verified offers)</em>"
        summary.append(f"<tr><td>{link}{note}</td><td>{len(own)}</td><td>{gen.esc(', '.join(sorted({r['advertiser'] for r in own})))}</td>"
                       f"<td>{_low_cell(gen, lo, f['name'])}</td></tr>")
    # Every ranked rate is counted exactly once in the model table (audit T6/M3): families first, then each other model.
    others = {}
    for r in rates:
        if family_of(r["gpu"]) is None:
            others.setdefault(r["gpu"], []).append(r)
    for name in sorted(others):
        rs = others[name]
        lo = lowest_payg(t41_21_rates(rates, name))
        summary.append(f"<tr><td>{gen.esc(name)} <em>(few verified offers)</em></td><td>{len(rs)}</td>"
                       f"<td>{gen.esc(', '.join(sorted({r['advertiser'] for r in rs})))}</td>"
                       f"<td>{_low_cell(gen, lo, name)}</td></tr>")
    also = [(slug, src) for src, slug in PAGE_ALSO.items() if fams.get(slug, {}).get("rates")]
    also_note = "".join(f"<p class=\"meta\">{gen.esc(fams[slug]['name'])} ({sum(family_of(r['gpu']) == slug for r in fams[slug]['rates'])}) excludes the "
                        f"{gen.esc(fams[src]['name'])}, listed separately ({sum(family_of(r['gpu']) == src for r in rates)}); "
                        f"the {gen.esc(fams[slug]['name'])} pages list both ({len(fams[slug]['rates'])}).</p>" for slug, src in also)
    counted = sum(sum(family_of(r["gpu"]) == slug for r in f["rates"]) for slug, f in fams.items())  # H100 NVL also lists on H100: count once + sum(len(v) for v in others.values())
    assert counted == len(rates) == gen.live_rate_count(), (counted, len(rates), gen.live_rate_count())
    title = f"GPU rental price comparison: {gen.live_rate_count()} verified rates (H100, H200, A100, L40S, RTX 4090) — {fresh}"
    desc = f"Compare verified cloud GPU rental prices from {', '.join(vendors)}: per-hour and monthly, sorted by cost, with vendor quotes and dates."
    head = _pick_cheapest(rows)
    head_a = (f"Among verified offers, {head['advertiser']} {head['gpu']} ({head['tier']}) at {_rate_str(head)}. The lowest hourly rate isn't always the lowest cost per job; compare VRAM and speed for your model.") if head else "No single-GPU pay-as-you-go rate is tracked."
    faqs = [
        ("Which GPU rental is cheapest per hour among tracked providers?", head_a),
        ("How often are prices checked?", f"Each rate shows the date it was verified against the vendor's pricing page. The newest check on this page is {fresh}."),
        ("Why is my provider missing?", "Only offers with a price we could verify on the vendor's own page are listed. Marketplace providers with live, per-host prices (such as Vast.ai) aren't given a fixed rate."),
        ("Do referral links affect the ranking?", "No. Order is by estimated cost only; referral links are labelled."),
    ]
    model_opts = ['<option value="">All GPU models</option>']
    for slug, f in fams.items():
        if any(family_of(r["gpu"]) == slug for r in f["rates"]):
            model_opts.append(f'<option value="{gen.esc(slug)}">{gen.esc(f["name"])}</option>')
    for name in sorted(others):
        model_opts.append(f'<option value="{gen.esc(name.lower())}">{gen.esc(name)}</option>')
    filter_bar = f"""  <form class="gpu-filter-bar" id="gpu-filter-bar" aria-label="Filter GPU rates" onsubmit="return false">
    <label>Search GPU or vendor<input id="gpc-q" type="search" placeholder="e.g. H100, A100, RunPod" autocomplete="off"></label>
    <label>GPU model<select id="gpc-model">{"".join(model_opts)}</select></label>
    <label>Sort by<select id="gpc-sort"><option value="price">Lowest hourly rate</option><option value="vram">Highest VRAM</option></select></label>
    <label class="check"><input id="gpc-od" type="checkbox"> On-demand only</label>
    <label class="check"><input id="gpc-stock" type="checkbox"> Stock reported only</label>
    <p class="gpu-filter-status" id="gpc-status" aria-live="polite">Showing all {len(rows)} verified rates</p>
  </form>"""
    overview_js = """  <script>
  (function(){
    const form=document.getElementById("gpu-filter-bar");
    const tables=Array.from(document.querySelectorAll(".rates-cards table.howto"));
    if(!form||!tables.length)return;
    const paygTable=tables[0];
    const resTable=tables[1]||null;
    const qEl=document.getElementById("gpc-q");
    const mEl=document.getElementById("gpc-model");
    const sEl=document.getElementById("gpc-sort");
    const odEl=document.getElementById("gpc-od");
    const stEl=document.getElementById("gpc-stock");
    const statusEl=document.getElementById("gpc-status");
    const INITIAL_PAYG=10, STEP=25, INITIAL_RES=5;
    let paygLimit=INITIAL_PAYG, resLimit=INITIAL_RES;
    function makePager(tbl, onMore, onAll){
      const wrap=document.createElement("div");
      wrap.className="rates-pager";
      const more=document.createElement("button");
      more.type="button";
      more.textContent="Show "+STEP+" more";
      more.addEventListener("click",onMore);
      const all=document.createElement("button");
      all.type="button";
      all.className="secondary";
      all.textContent="Show all";
      all.addEventListener("click",onAll);
      const meta=document.createElement("span");
      meta.className="pager-meta";
      wrap.append(more,all,meta);
      tbl.closest(".tscroll").insertAdjacentElement("afterend",wrap);
      return {wrap,more,all,meta};
    }
    const paygRows=Array.from(paygTable.querySelectorAll("tbody tr"));
    paygRows.forEach((tr,i)=>{tr.dataset.origIdx=String(i);});
    const resRows=resTable?Array.from(resTable.querySelectorAll("tbody tr")):[];
    resRows.forEach((tr,i)=>{tr.dataset.origIdx=String(i);});
    const paygPager=makePager(paygTable,()=>{paygLimit+=STEP;apply();},()=>{paygLimit=paygRows.length;apply();});
    const resPager=resTable?makePager(resTable,()=>{resLimit+=STEP;apply();},()=>{resLimit=resRows.length;apply();}):null;
    function matches(tr){
      const q=(qEl.value||"").trim().toLowerCase();
      const mod=mEl.value;
      if(odEl.checked&&tr.dataset.tier!=="on-demand")return false;
      if(stEl.checked&&tr.dataset.stock!=="in")return false;
      if(mod&&tr.dataset.fam!==mod)return false;
      if(q){
        const hay=((tr.dataset.gpu||"")+" "+(tr.dataset.vendor||"")+" "+(tr.textContent||"")).toLowerCase();
        if(!hay.includes(q))return false;
      }
      return true;
    }
    function sortAndPaginate(tbl, allRows, limit, pager, allowFilter){
      const tbody=tbl.querySelector("tbody");
      const mode=sEl.value;
      const ordered=allRows.slice().sort((a,b)=>{
        if(mode==="vram"){
          const dv=(Number(b.dataset.vram)||0)-(Number(a.dataset.vram)||0);
          if(dv!==0)return dv;
        }
        return (Number(a.dataset.origIdx)||0)-(Number(b.dataset.origIdx)||0);
      });
      const frag=document.createDocumentFragment();
      let matched=0, shown=0;
      for(const tr of ordered){
        const ok=allowFilter?matches(tr):true;
        if(ok){
          matched++;
          if(matched<=limit){tr.hidden=false;shown++;}
          else{tr.hidden=true;}
        }else{
          tr.hidden=true;
        }
        frag.appendChild(tr);
      }
      tbody.appendChild(frag);
      if(pager){
        const rem=matched-shown;
        pager.wrap.hidden=(matched===0||rem<=0);
        if(rem>0){
          pager.more.textContent="Show "+Math.min(STEP,rem)+" more";
          pager.all.textContent="Show all ("+matched+")";
          pager.meta.textContent="Showing "+shown+" of "+matched;
        }
      }
      return {matched,shown};
    }
    function apply(){
      const p=sortAndPaginate(paygTable,paygRows,paygLimit,paygPager,true);
      if(resTable)sortAndPaginate(resTable,resRows,resLimit,resPager,false);
      if(statusEl){
        statusEl.textContent=p.matched===0
          ?"No pay-as-you-go rates match these filters."
          :"Showing "+p.shown+" of "+p.matched+" matching pay-as-you-go rates ("+paygRows.length+" total).";
      }
    }
    function resetAndApply(){paygLimit=INITIAL_PAYG;apply();}
    [qEl,mEl,sEl,odEl,stEl].forEach(n=>{if(n){n.addEventListener("input",resetAndApply);n.addEventListener("change",resetAndApply);}});
    apply();
  })();
  </script>"""
    body = f"""  <nav class="crumbs"><a href="{gen.BASE}/">Lantern Works</a> › <a href="{gen.BASE}/categories/gpu-compute/">GPU &amp; compute</a> › GPU price comparison</nav>
  <h1>GPU rental price comparison</h1>
  <p class="meta">Prices verified through {fresh} · {gen.live_rate_count()} rates from {gen.esc(vendor_counts_label(rates))} · sorted by effective hourly cost</p>
  <p class="meta"><small>{rate_count_note(gen, _DEALS)}</small></p>
  <p>Verified per-hour and monthly prices for cloud GPUs, from each vendor's own pricing page. Use the <a href="{gen.BASE}/{CALC}/">GPU cost calculator</a> to price your exact hours.</p>
{filter_bar}
  <details class="model-summary">
    <summary><h2>By GPU model (all {len(rates)} rates)</h2></summary>
    <div class="tscroll"><table class="howto sticky1"><thead><tr><th>Model</th><th>Verified offers</th><th>Vendors</th><th>Lowest pay-as-you-go rate (reserved excluded)</th></tr></thead><tbody>
{chr(10).join(summary)}
    </tbody></table></div>
{also_note}
    <p>Comparisons: {" · ".join(f'<a href="{gen.BASE}/{p}/">{n}</a>' for p, n in _LINKS)}</p>
    <p>Models get their own page once they have at least {MIN_OFFERS} verified offers from {MIN_VENDORS} vendors.</p>
  </details>
  <h2>All verified rates</h2>
{_table(gen, rows, full, show_filter=False)}
{accuracy_html(gen, rates)}  <h2>FAQ</h2>
{_faq_html(gen, faqs)}
  {_jsonld(url, title, rows, faqs, gen)}
{overview_js}
"""
    out = ROOT / path / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(gen.page_shell(title, desc, url, body + install_link_snippet(gen.BASE)), encoding="utf-8")
    return path


# ---------- original comparisons, built only from rates verified on the latest check date ----------

def _key(r):
    """Unique identity of one published rate (vendor + GPU + VRAM + tier + GPUs per server + unit)."""
    return (r["advertiser"], r["gpu"], r.get("vram_gb"), r["tier"], r.get("gpu_count") or 1, r["unit"])


def _today_rates(rates):
    """All current hourly rates (stale vendors are already held out upstream); day = newest check among them.
    Previously only rates checked on the single newest day were used, which emptied the pages whenever one vendor
    was verified a day later than the rest."""
    rs = [r for r in rates if r["unit"] == "hour"]
    if not rs:
        # No current hourly rate at all (every price aged past its hold or was held). day is None, never a made-up
        # date; the comparison pages then publish an honest no-current-data page instead of crashing the generate
        # (scout-import 2026-12-24 10:30 UTC: ValueError: max() iterable argument is empty).
        return None, rs
    return max((r["verified_at"] or "")[:10] for r in rs), rs


def _no_current_rates_page(gen, path, h1, crumb):
    """Honest no-current-data comparison page: no price table, no date presented as a check date."""
    note = ("No hourly GPU rate has a current price in the feed right now: every tracked price is older than its "
            "freshness hold or could not be re-verified. Nothing is shown as current; the comparison returns when "
            "prices are verified again.")
    faqs = [("Which price is cheapest among tracked providers?", f"No current data. {note}"),
            ("Where do these prices come from?", "Each vendor's public pricing page. No rate is current right now.")]
    url = f"{gen.BASE}/{path}/"
    body = f"""  <nav class="crumbs"><a href="{gen.BASE}/">Lantern Works</a> › <a href="{gen.BASE}/gpu/price-comparison/">GPU prices</a> › {gen.esc(crumb)}</nav>
  <h1>{gen.esc(h1)}</h1>
  <p class="meta">No current prices (no hourly rate in the feed is within its freshness hold)</p>
  <p><strong>No current data.</strong> {gen.esc(note)}</p>
  <h2>FAQ</h2>
{_faq_html(gen, faqs)}
  <h2>More</h2>
  <ul>{_more_links(gen, exclude=path)}</ul>"""
    out = ROOT / path / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(gen.page_shell(f"{h1}: no current data", f"{h1}: no current data right now; the comparison returns "
                                  "when prices are verified again.", url, body + install_link_snippet(gen.BASE)),
                   encoding="utf-8")
    return path


def _cmp_page(gen, path, title, desc, h1, crumb, intro, sections, rows_ld, faqs, day):
    url = f"{gen.BASE}/{path}/"
    body = f"""  <nav class="crumbs"><a href="{gen.BASE}/">Lantern Works</a> › <a href="{gen.BASE}/gpu/price-comparison/">GPU prices</a> › {gen.esc(crumb)}</nav>
  <h1>{gen.esc(h1)}</h1>
  <p class="meta">Prices checked through {day} (each row is from its vendor's public pricing page) · sorted by cost · referral status never affects order</p>
  <p>{intro}</p>
{sections}
{accuracy_html(gen, rows_ld)}  <h2>FAQ</h2>
{_faq_html(gen, faqs)}
  <h2>More</h2>
  <ul>{_more_links(gen, exclude=path)}</ul>
  {_jsonld(url, title, rows_ld, faqs, gen)}
  {price_block(gen, rows_ld)}"""
    out = ROOT / path / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(gen.page_shell(title, desc, url, body + install_link_snippet(gen.BASE)), encoding="utf-8")
    return path


def _simple_table(head, rows, row_attrs=None, footnote=""):
    trs = []
    for i, r in enumerate(rows):
        attr = (" " + row_attrs[i]) if row_attrs and i < len(row_attrs) and row_attrs[i] else ""
        trs.append("<tr" + attr + ">" + "".join(f"<td>{c}</td>" for c in r) + "</tr>")
    return ("<div class=\"tscroll\"><table class=\"howto sticky1\"><thead><tr>" + "".join(f"<th>{h}</th>" for h in head)
            + "</tr></thead><tbody>\n" + "\n".join(trs)
            + "\n</tbody></table></div>" + (footnote or ""))


def _vendor_cell(gen, r):
    return _vendor_link(gen, r)


def _quote_cell(gen, r):
    return f"<a href=\"{gen.esc(r['source_url'] or '')}\" rel=\"noopener\">“{gen.esc(r['evidence']['quote'])}”</a>"


TRACKED = "cheapest among tracked providers"


def accuracy_html(gen, rates: list[dict]) -> str:
    """Caveats shown on every GPU page, compare page and the calculator: GPU-hours vs wall-clock, hardware,
    cited egress/storage extras (or 'Not published'), interruptible vs on-demand. Built only from data/gpu_pricing records."""
    esc = gen.esc
    names = {r["advertiser"] for r in rates}
    docs = [d for d in load_vendor_files() if not names or d["vendor"] in names]

    def cell(x):
        if x["status"] != "published":
            return f"Not published: {esc(x['text'])} (<a href=\"{esc(x['source_url'])}\" rel=\"noopener\">checked {esc(x['checked_at'][:10])}</a>)"
        return f"{esc(x['text'])} (<a href=\"{esc(x['source_url'])}\" rel=\"noopener\">source, {esc(x['checked_at'][:10])}</a>)"
    extras = _simple_table(["Vendor", "Egress", "Storage", "Interruption / billing terms"],
                           [[esc(d["vendor"]), cell(d["extras"]["egress"]), cell(d["extras"]["storage"]), cell(d["extras"]["interruption"])]
                            for d in sorted(docs, key=lambda d: d["vendor"])])
    hw = sorted({(r["gpu"], r.get("vram_gb"), r.get("form_factor") or "not stated") for r in rates}, key=lambda t: (t[0], t[2], t[1] or 0))
    hw_txt = "; ".join(f"{esc(g)}{f' {v} GB' if v else ''} ({esc(ff)})" for g, v, ff in hw)
    intr = sorted({f"{r['advertiser']} {r['gpu']}" for r in rates if r.get("interruptible")})
    intr_txt = (f"Interruptible (preemptible) rates listed here: {esc(', '.join(intr))}. All other rates are on-demand: the vendor doesn't publish preemption for them."
                if intr else "Every rate listed here is on-demand; none is marked interruptible by its vendor.")
    return f"""  <h2>Read before comparing</h2>
  <p>Rankings are the {TRACKED} on our check date, not across the whole market. Vendors we don't track may cost less.</p>
  <h3>GPU-hours vs wall-clock time</h3>
  <p>Prices are per GPU-hour: one GPU for one hour. Four GPUs for 10 wall-clock hours is 40 GPU-hours. Per-second billing (serverless) charges only while your code runs; hourly pods bill from start to stop, idle time included; monthly servers bill a flat price whatever you use. A faster GPU can finish the same job in fewer GPU-hours, so the lowest hourly rate isn't always the lowest cost per job.</p>
  <h3>Hardware differences</h3>
  <p>The same GPU name can mean different hardware. SXM modules link GPUs over NVLink and run at higher power limits than PCIe cards, so an H100 SXM is usually faster than an H100 PCIe, especially for multi-GPU training. Interconnect between GPUs and nodes (NVLink, InfiniBand, plain Ethernet) is rarely listed on pricing pages; treat it as unknown unless the vendor states it. VRAM decides which models fit at all. Hardware as listed: {hw_txt}.</p>
  <h3>Egress and storage extras</h3>
  <p>Totals on this page exclude these. Each cell cites the vendor page it came from; "Not published" means the vendor doesn't publish it there.</p>
{extras}
  <h3>Interruptible vs on-demand</h3>
  <p>Interruptible (preemptible or spot) capacity can be stopped by the vendor mid-job and is usually cheaper; on-demand runs until you stop it. {intr_txt}</p>
"""


H100_VS = "compare/runpod-vs-thunder-compute-vs-modal-h100"
PER_VRAM = "compare/cheapest-gpu-per-gb-vram"
RUNPOD_TIERS = "compare/runpod-community-vs-secure-cloud-prices"
_VS_VENDORS = ("RunPod", "Thunder Compute", "Modal")
_VENDOR_FACTS = {  # billing facts read from the same pricing pages on the check date
    "RunPod": "Pods billed per hour (per-second view available); storage extra, network volumes from $0.05/GB/mo.",
    "Thunder Compute": "Instances billed per minute while running; first 100 GB disk per GPU included; no egress fees.",
    "Modal": "Serverless, billed per second while running; listed rates are preemptible (non-preemptible 3x); $30/month free compute on Starter.",
}


def write_h100_vs(gen, rates):
    day, rs = _today_rates(rates)
    if day is None:
        return _no_current_rates_page(gen, H100_VS, "RunPod vs Thunder Compute vs Modal for H100", "RunPod vs Thunder Compute vs Modal (H100)")
    rows = estimate([r for r in rs if r["gpu"].startswith("H100") and r["advertiser"] in _VS_VENDORS], DEFAULT_HOURS)
    full = _full_map(rows)
    best = {}
    for r in rows:
        cur = best.get(r["advertiser"])
        if cur is None or (not headline_eligible(cur) and headline_eligible(r)):
            best[r["advertiser"]] = r
    from core.gpu import form_of, FORM_FACTOR_ORDER
    t1 = ""  # gpu_poor #18: one ranked table per form_factor; SXM and PCIe are never ranked together
    for ff in sorted({form_of(r) for r in rows}, key=lambda f: FORM_FACTOR_ORDER.index(f) if f in FORM_FACTOR_ORDER else 99):
        fr = [r for r in rows if form_of(r) == ff]
        t1 += f"  <h2>H100 {gen.esc('form not stated' if ff == 'not stated' else ff)}</h2>\n" + _simple_table(
            ["#", "Vendor", "H100 option", "Rate", f"{DEFAULT_HOURS} h/month", f"Full month ({HOURS_PER_MONTH_NOTE})", "Vendor quote", "Read"],
            [[i, _vendor_cell(gen, r), f"{gen.esc(r['gpu'])} · {gen.esc(r['tier'])}", gen.esc(_rate_str(r)),
              f"<strong>{_hours_cell(r, r['monthly_cost_usd'], DEFAULT_HOURS)}</strong>", _total_cell(r, full[_key(r)], HOURS_PER_MONTH), _quote_cell(gen, r),
              read_time_html(r, gen.esc) + stock_status_badge_html(r) + (stock_label_html() if not has_stock_reading(r) else "")]
             for i, r in enumerate(fr, 1)],
            row_attrs=[f'class="{row_stock_class(r)}"' for r in fr],
            footnote=median_footnote_html(fr) + no_stock_note_html(fr, getattr(gen, "BASE", None)))
    t2 = _simple_table(["Vendor", "Lowest-priced H100 (tracked)", "Billing and extras"],
                       [[_vendor_cell(gen, r), f"{gen.esc(r['gpu'])} ({gen.esc(r['tier'])}) {gen.esc(_rate_str(r))}", gen.esc(_VENDOR_FACTS[v])]
                        for v, r in best.items()])
    c = first_single(rows)
    secure = [r for r in rows if r["tier"] != "On-demand (Community Cloud)" and headline_eligible(r)]
    faqs = [("Which of RunPod, Thunder Compute and Modal is cheapest among tracked providers for an H100?",
             (f"As of {day}, the lowest listed H100 rate of the three was {c['advertiser']} {c['gpu']} ({c['tier']}) at {_rate_str(c)}, "
              f"or {_money(c['monthly_cost_usd'])} for {DEFAULT_HOURS} GPU hours.") if c else "No single-GPU H100 rate is tracked for these three."),
            ("What is the cheapest tracked H100 outside a community marketplace?",
             f"{secure[0]['advertiser']} {secure[0]['gpu']} ({secure[0]['tier']}) at {_rate_str(secure[0])}." if secure else "None listed."),
            ("When does Modal cost less than an hourly H100?",
             "When your GPU sits idle a lot. Modal charges per second only while code runs, so a spiky inference workload can cost less "
             "even at a higher listed rate. For a GPU busy most of the hour, the lower hourly rate wins."),
            ("What isn't included?", "Storage, extra CPU/RAM, egress and taxes (see the cited extras above). Confirm on each vendor page before you rent.")]
    return _cmp_page(gen, H100_VS, f"RunPod vs Thunder Compute vs Modal for H100: prices checked {day}",
                     f"H100 rental prices on RunPod, Thunder Compute and Modal, checked {day} on each vendor's pricing page, with monthly costs and billing differences.",
                     "RunPod vs Thunder Compute vs Modal for H100", "RunPod vs Thunder Compute vs Modal (H100)",
                     f"Every H100 option these three vendors list publicly, priced for {DEFAULT_HOURS} GPU hours and a full month. Cheapest among tracked providers first.",
                     f"{t1}\n  <h2>How they bill</h2>\n{t2}", rows, faqs, day)


def write_per_vram(gen, rates):
    day, rs = _today_rates(rates)
    if day is None:
        return _no_current_rates_page(gen, PER_VRAM, "Cloud GPU per GB of VRAM: cheapest among tracked providers", "Price per GB of VRAM")
    rows = sorted((r for r in rs if r.get("vram_gb")), key=lambda r: (r["price_usd"] / r["vram_gb"], r["advertiser"], r["gpu"]))
    t = _simple_table(["#", "GPU", "Vendor", "Type", "Rate", "$ per GB VRAM-hour", "Vendor quote", "Read"],
                      [[i, f"{gen.esc(r['gpu'])} {r['vram_gb']} GB", _vendor_cell(gen, r), gen.esc(r["tier"]), gen.esc(_rate_str(r)),
                        f"<strong>${r['price_usd'] / r['vram_gb']:.4f}</strong>", _quote_cell(gen, r),
                        read_time_html(r, gen.esc) + stock_status_badge_html(r) + (stock_label_html() if not has_stock_reading(r) else "")]
                       for i, r in enumerate(rows, 1)],
                      row_attrs=[f'class="{row_stock_class(r)}"' for r in rows],
                      footnote=median_footnote_html(rows) + no_stock_note_html(rows, getattr(gen, "BASE", None)))
    c = first_single(rows)
    big = [r for r in rows if r["vram_gb"] >= 80 and headline_eligible(r)]
    faqs = [("Which cloud GPU is cheapest per GB of VRAM among tracked providers?",
             (f"On {day}: {c['advertiser']} {c['gpu']} {c['vram_gb']} GB ({c['tier']}) at ${c['price_usd'] / c['vram_gb']:.4f} per GB-hour ({_rate_str(c)}).") if c else "No single-GPU rate with a published memory size is tracked."),
            ("Which 80 GB+ GPU is cheapest per GB among tracked providers?",
             f"{big[0]['advertiser']} {big[0]['gpu']} {big[0]['vram_gb']} GB ({big[0]['tier']}) at ${big[0]['price_usd'] / big[0]['vram_gb']:.4f} per GB-hour." if big else "None listed."),
            ("Why rank by VRAM?", "Model size usually decides which GPU you can use at all. Price per GB of VRAM shows the lowest-cost way among tracked providers to fit a "
             "model in memory; it ignores speed, so a faster GPU can still finish a job for less."),
            ("Which rates are included?", f"Only hourly rates checked on {day} on the vendor's own pricing page. Monthly dedicated servers are excluded.")]
    return _cmp_page(gen, PER_VRAM, f"Cloud GPU price per GB of VRAM, cheapest among tracked providers ({day})",
                     f"Cloud GPU rental ranked by price per GB of VRAM per hour: the hourly-billed subset of {gen.live_rate_count()} tracked rates, checked {day} on vendor pricing pages.",
                     "Cloud GPU per GB of VRAM: cheapest among tracked providers", "Price per GB of VRAM",
                     "Hourly rate divided by GPU memory. Useful when you need a model to fit and are deciding which card to rent.",
                     t, rows, faqs, day)


def write_runpod_tiers(gen, rates):
    day, rs = _today_rates(rates)
    if day is None:
        return _no_current_rates_page(gen, RUNPOD_TIERS, "RunPod Community Cloud vs Secure Cloud prices", "RunPod Community vs Secure")
    rp = [r for r in rs if r["advertiser"] == "RunPod"]
    sec = {r["gpu"]: r for r in rp if r["tier"] == "On-demand (Secure Cloud)"}
    pairs = sorted(((sec[r["gpu"]], r) for r in rp if r["tier"] == "On-demand (Community Cloud)" and r["gpu"] in sec),
                   key=lambda p: -(1 - p[1]["price_usd"] / p[0]["price_usd"]))
    if not pairs:
        # No RunPod Secure + Community pair is current (e.g. RunPod's rows aged past the 48 h hold or were unreadable).
        # One vendor's problem must not stop the whole generate (Dec 1 rule): publish an honest no-current-data page,
        # never an empty table or a stale one presented as current.
        note = ("No RunPod Community Cloud / Secure Cloud pair has a current price in the feed right now: RunPod's rows are "
                "older than the 48 h freshness hold or could not be read from runpod.io/pricing. The comparison returns "
                "when RunPod prices are verified again.")
        faqs = [("How much less does RunPod Community Cloud cost?", f"No current data on {day}. {note}"),
                ("What is the difference between Community Cloud and Secure Cloud?",
                 "Community Cloud runs on vetted third-party hosts; Secure Cloud runs in RunPod's partner data centers. Use Secure Cloud for sensitive data or stricter uptime needs."),
                ("Where do these prices come from?", f"runpod.io/pricing. No rate is current on {day}.")]
        return _cmp_page(gen, RUNPOD_TIERS, "RunPod Community Cloud vs Secure Cloud prices: no current data",
                         "RunPod Community Cloud vs Secure Cloud prices: no current data right now; the comparison returns when RunPod prices are verified again.",
                         "RunPod Community Cloud vs Secure Cloud prices", "RunPod Community vs Secure",
                         "Same GPU, two RunPod tiers. No current data.",
                         f"  <p><strong>No current data.</strong> {gen.esc(note)}</p>", [], faqs, day)
    t = _simple_table(["GPU", "Secure Cloud", "Community Cloud", "Saving", f"Saving over {HOURS_PER_MONTH} h ({HOURS_PER_MONTH_NOTE})"],
                      [[f"{gen.esc(s['gpu'])} {s['vram_gb']} GB",
                        gen.esc(_rate_str(s)) + " " + read_time_html(s, gen.esc),
                        gen.esc(_rate_str(c)) + " " + read_time_html(c, gen.esc),
                        f"<strong>{(1 - c['price_usd'] / s['price_usd']) * 100:.0f}%</strong>",
                        _money((s['price_usd'] - c['price_usd']) * HOURS_PER_MONTH)]
                       for s, c in pairs],
                      footnote=median_footnote_html([s for s, c in pairs] + [c for s, c in pairs]))
    top, low = pairs[0], pairs[-1]
    rows_ld = [p[1] for p in pairs]
    faqs = [("How much less does RunPod Community Cloud cost?",
             f"On {day}, between {(1 - low[1]['price_usd'] / low[0]['price_usd']) * 100:.0f}% and {(1 - top[1]['price_usd'] / top[0]['price_usd']) * 100:.0f}% "
             f"below Secure Cloud for the same GPU. The biggest gap was the {top[0]['gpu']}."),
            ("What is the difference between Community Cloud and Secure Cloud?",
             "Community Cloud runs on vetted third-party hosts; Secure Cloud runs in RunPod's partner data centers. Use Secure Cloud for sensitive data or stricter uptime needs."),
            ("Where do these prices come from?", f"runpod.io/pricing, checked {day}. Both tiers are per-hour on-demand pod rates.")]
    return _cmp_page(gen, RUNPOD_TIERS, f"RunPod Community Cloud vs Secure Cloud prices: {len(pairs)} GPUs compared ({day})",
                     f"How much RunPod Community Cloud saves over Secure Cloud per GPU, from runpod.io/pricing checked {day}.",
                     "RunPod Community Cloud vs Secure Cloud prices", "RunPod Community vs Secure",
                     "Same GPU, two RunPod tiers. Sorted by the size of the Community Cloud discount.",
                     t, rows_ld, faqs, day)


_LINKS: list[tuple[str, str]] = []


def _more_links(gen, exclude=None):
    items = [(f"{gen.BASE}/gpu/price-comparison/", "All verified GPU rental prices")] + [(f"{gen.BASE}/{p}/", n) for p, n in _LINKS if p != exclude]
    items += [(f"{gen.BASE}/{CALC}/", "GPU cost calculator"), (f"{gen.BASE}/categories/gpu-compute/", "GPU &amp; compute deals")]
    return "".join(f'<li><a href="{u}">{n}</a></li>' for u, n in items)


def _has_page(slug: str, f: dict, rates: list[dict], prices=None) -> bool:
    """A cheapest-* page only where its canonical /gpu/<slug>-rental-price/ (spec_pages) is also built."""
    import spec_pages
    quals = {spec_pages.slug(x) for x in spec_pages.qualifying_families(rates, prices)}
    return bool(f["page"]) and slug in quals


def _inject_held_families(fams: dict, rates: list[dict], prices) -> dict:
    """Keep an already-published cheapest-* page when the family still qualifies.

    Never turns on a cheapest-* path that is not already on HEAD (L4 rental-price
    can stay up without inventing /gpu/cheapest-l4-rental/).
    """
    import spec_pages
    published = spec_pages.committed_gpu_dirs()
    quals = {spec_pages.slug(x) for x in spec_pages.qualifying_families(rates, prices)}
    for slug in quals:
        if slug not in fams:
            continue
        if fams[slug]["page"]:
            continue
        if f"gpu/cheapest-{slug}-rental" in published:
            fams[slug] = {**fams[slug], "page": True}
    return fams


def _prices_from_deals(deals: list[dict]):
    """Generate writes prices before gpu_pages; fall back to the on-disk feed when called alone."""
    from pathlib import Path
    p = Path(__file__).resolve().parents[1] / "api" / "v1" / "gpu-prices.json"
    if p.exists():
        import json
        return json.loads(p.read_text())
    return {"rates": [], "held_stale": []}


def page_links(deals: list[dict]) -> list[tuple[str, str]]:
    """(path, label) for every GPU landing page and comparison, for hubs and nav."""
    rates = _page_rates(deals)
    prices = _prices_from_deals(deals)
    fams = _inject_held_families(families(rates), rates, prices)
    import spec_pages as _sp
    out = [(f"gpu/cheapest-{slug}-rental",
            (f"{f['name']}: cheapest among tracked providers" if _sp.claims_cheapest(f["rates"])
             else f"{f['name']}: prices among tracked providers"))
           for slug, f in fams.items() if _has_page(slug, f, rates, prices)]
    return out + [(H100_VS, "RunPod vs Thunder Compute vs Modal (H100)"), (PER_VRAM, "GPU price per GB of VRAM"),
                  (RUNPOD_TIERS, "RunPod Community vs Secure Cloud")]


def links_html(base: str, deals: list[dict]) -> str:
    return " · ".join(f'<a href="{base}/{p}/">{n}</a>' for p, n in page_links(deals))


_DEALS: list[dict] = []


def write_all(gen, deals: list[dict]) -> list[str]:
    _DEALS[:] = deals
    rates = _page_rates(deals)
    import gpu_model_json
    gpu_model_json.write(gen, rates)
    prices = _prices_from_deals(deals)
    fams = _inject_held_families(families(rates), rates, prices)
    _LINKS[:] = page_links(deals)
    pages = {slug: write_model_page(gen, slug, f, rates) for slug, f in fams.items() if _has_page(slug, f, rates, prices)}
    import spec_pages
    spec_pages._drop_unpublished(Path(gen.ROOT), "gpu/cheapest-*-rental", set(pages.values()))
    cmps = [write_h100_vs(gen, rates), write_per_vram(gen, rates), write_runpod_tiers(gen, rates)]
    return [write_hub(gen, rates), write_overview(gen, rates, fams, pages)] + cmps  # cheapest-* pages: canonical is the -rental-price page, so not in the sitemap


def _history():
    p = ROOT / "api" / "v1" / "gpu-prices" / "history.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _pct(x) -> str:
    return "" if x is None else f"{x:+.1f}%"


def changes_html(gen, gpu_family: str | None = None, days: int = 30, limit: int = 15) -> str:
    """'Recent price changes' (among tracked providers) from the daily snapshots."""
    from core import gpu_history
    h = _history()
    if not h.get("series"):
        return ""
    ch = [c for c in gpu_history.recent_changes(h, days=days) if c.get("event_type") != "rekey"]  # P92: price moves only
    if gpu_family:
        ch = [c for c in ch if family_of(c["gpu"]) == gpu_family]
    api = f"{gen.BASE}/api/v1/gpu-prices/history.json"
    head = f"  <h2>Recent price changes</h2>\n"
    since = h.get("first_snapshot")
    if not ch:
        return (head + f"  <p>No price changes among tracked providers in the last {days} days "
                f"(daily snapshots since {gen.esc(since or '')}). Full series: <a href=\"{api}\">price history JSON</a>.</p>\n")
    rows = "".join(
        f"<tr><td>{gen.esc(c['date'])}</td><td>{gen.esc(c['vendor'])}</td><td>{gen.esc(c['gpu'])} ({gen.esc(c['tier'])})</td>"
        f"<td>{usd(c['from_hourly_usd'])} → {usd(c['to_hourly_usd'])}/hr</td>"
        f"<td>{_pct(c.get('change_pct'))}</td></tr>"
        for c in ch[:limit])
    import price_change_headline
    shown = f" The table shows the first {len(ch[:limit])}." if len(ch) > limit else ""
    head += ("  " + price_change_headline.block(
        ch, f"All recorded history changes for this page in the last {days} days, excluding re-keys.{shown}") + "\n")
    return (head + f"  <p>Price changes among tracked providers in the last {days} days, per GPU-hour, from daily snapshots "
            f"since {gen.esc(since or '')}. Full series: <a href=\"{api}\">price history JSON</a>.</p>\n"
            "  <div class=\"tscroll\"><table class=\"howto sticky1\"><thead><tr><th>Date</th><th>Provider</th><th>GPU</th><th>Price</th><th>Change</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></div>\n")


def _cov_label(m: dict, pct, target: bool = True) -> str:
    """Headline share (rows with a public stock signal, vs the 80% target) and the all-rows share, both labelled."""
    if not m["measurable"]:
        head = f"no rows with a public stock signal (0 of {m['rows']} rows overall measured)"
        return head
    mark = "" if not target else (" ✓" if m.get("meets_target") else " (below target)")
    return (f"measured {m['measured']} of {m['measurable']} rows with a public stock signal ({pct(m['measured'] / m['measurable'])}){mark}"
            f" · {m['measured']} of {m['rows']} rows overall ({pct(m['measured'] / m['rows'])})")


def availability_coverage_html(gen, rates: list[dict]) -> str:
    """/gpu/: per-model share of rows with a free stock signal that are actually measured, against the 80% target."""
    from core.gpu import availability_coverage
    c = availability_coverage(rates)
    pct = lambda x: "n/a" if x is None else f"{x * 100:.0f}%"
    order = sorted(c["models"].items(), key=lambda kv: (-kv[1]["rows"], kv[0]))
    rows = "".join(f"<tr><td>{gen.esc(k)}</td><td>{m['rows']}</td><td>{m['measurable']}</td><td>{m['measured']}</td>"
                   f"<td>{_cov_label(m, pct)}</td></tr>"
                   for k, m in order)
    by = {}
    for v, why in c["unmeasurable"]:
        by.setdefault(why, []).append(v)
    unm = "".join(f"<li><strong>{gen.esc(why)}</strong>: {gen.esc(', '.join(vs))}</li>" for why, vs in sorted(by.items(), reverse=True))
    t = c["totals"]
    ml = "".join(f"<li>{gen.esc(x['vendor'])} {gen.esc(x['gpu'])}{(' ' + str(x['vram_gb']) + ' GB') if x.get('vram_gb') else ''}: "
                 f"<span class=\"badge\">{gen.esc(x['label'])}</span>{'' if x['measured'] else ' (not measured now)'}</li>"
                 for x in c["marketplace_rows"])
    mkt = (f"  <p class=\"meta\">Marketplace rows counted in coverage, each a <strong>marketplace listing</strong> "
           f"(unrented marketplace servers count as available):</p>\n  <ul>{ml}</ul>\n") if ml else ""
    d = c["dropped_claims"]
    why = []
    if d["price_changed"]:
        why.append(f"{len(d['price_changed'])} dropped by the price check (the price changed after the stock check, so the stock claim is dropped): "
                   + gen.esc(", ".join(d["price_changed"])))
    if d["two_read_gap"]:
        why.append(f"{len(d['two_read_gap'])} not counted because their two stock reads were less than 60 s apart or the second read time is missing: "
                   + gen.esc(", ".join(d["two_read_gap"])))
    if d["expired"]:
        why.append(f"{len(d['expired'])} expired (past the claim lifetime; counted as stale with the last-check time): "
                   + gen.esc(", ".join(d["expired"])))
    drop = (f"  <p class=\"meta\"><strong>Why some stock claims are missing now</strong> (on-demand rows; spot rows are excluded "
            f"above): {'; '.join(why)}.</p>\n") if why else ""
    mv_names = ", ".join(sorted({x["vendor"].split(" (")[0] for x in c["marketplace_rows"]})) or "Vast.ai, Clore.ai"
    return (f"""  <h2 id="availability-coverage">Availability coverage</h2>
  <p>Share of rows with a free public stock signal that we actually measure (available, out of stock, or stale with its last-check time). Target: {pct(c['target'])} per model. Overall: {_cov_label(t, pct, target=False)}.</p>
  <p><strong>Counting rule (owner decision, 2026-11-02):</strong> interruptible (spot) rows do not count toward coverage: they are left out of both the numerator and the denominator ({c['excluded_interruptible_rows']} spot rows excluded). Marketplace rows ({gen.esc(mv_names)}) do count, each labelled &ldquo;marketplace listing&rdquo;; unrented marketplace servers count as available.</p>
  <div class="tscroll"><table class="howto"><thead><tr><th>Model</th><th>Rows</th><th>Measurable rows</th><th>Measured</th><th>Coverage (headline: rows with a public stock signal · all rows)</th></tr></thead><tbody>{rows}</tbody></table></div>
  <p class="meta">Unmeasurable vendors (not counted as gaps):</p>
  <ul>{unm}</ul>
{drop}{mkt}""")


def write_hub(gen, rates: list[dict]) -> str:
    """/gpu/ hub: entry point linking every GPU page, tool and data endpoint."""
    path = "gpu"
    url = f"{gen.BASE}/{path}/"
    fresh = _freshness(rates) if rates else ""
    extra = [(p, n) for p, n in (("compare/cheap-gpu-rental", "Cheap GPU rental deals"),)
             if (ROOT / p / "index.html").exists()]
    li = lambda items: "".join(f'<li><a href="{gen.BASE}/{p}/">{n}</a></li>' for p, n in items)
    cheapest = [(p, n) for p, n in _LINKS if p.startswith("gpu/cheapest-")]
    cmps = [(p, n) for p, n in _LINKS if not p.startswith("gpu/cheapest-")] + extra
    title = "GPU rental prices, calculator and comparisons | Lantern Works"
    desc = "Hub for cloud GPU rental pricing: cost calculator, cheapest-GPU pages by model, side-by-side comparisons and the public GPU pricing API."
    body = f"""  <nav class="crumbs"><a href="{gen.BASE}/">Lantern Works</a> › GPU</nav>
  <h1>GPU rental prices</h1>
  <p class="meta">{gen.live_rate_count()} tracked rates{(" · newest check " + fresh) if fresh else ""} · "cheapest" means cheapest among tracked providers</p>
{changes_html(gen)}{availability_coverage_html(gen, rates)}  <h2>Tools</h2>
  <ul><li><a href="{gen.BASE}/{CALC}/">GPU cost calculator</a></li><li><a href="{gen.BASE}/gpu/price-comparison/">All tracked GPU rental prices</a></li><li><a href="{gen.BASE}/gpu/index/">GPU Price Index</a> (daily median per GPU, CC BY 4.0)</li><li><a href="{gen.BASE}/cost/">GPU rental cost for 10, 100 or 730 hours</a></li><li><a href="{gen.BASE}/gpu/free-credits/">Free GPU and cloud credit programs</a></li></ul>
  <h2>Cheapest GPU by model</h2>
  <ul>{li(cheapest)}</ul>
  <h2>Rental price by GPU</h2>
  <ul>{li([(x, x.split("/")[1].replace("-rental-price", "").upper() + " rental price") for x in __import__("spec_pages").SPEC_PATHS if x.endswith("-rental-price")])}</ul>
  <h2>Comparisons</h2>
  <ul>{li(cmps + [(x, x.split("/")[1].replace("-gpu-prices", "").replace("-", " ").title()) for x in __import__("spec_pages").SPEC_PATHS if x.startswith("compare/")])}</ul>
  <h2>Watch prices</h2>
  <ul><li><a href="{gen.BASE}/gpu/changes/">GPU price changes</a> (<a href="{gen.BASE}/gpu/changes.xml">RSS</a>)</li><li><a href="{gen.BASE}/gpu/digest/">GPU price moves digest</a> (weekly and daily biggest moves; <a href="{gen.BASE}/api/v1/gpu-price-digest.xml">RSS</a>)</li><li><a href="{gen.BASE}/docs/watch-gpu-prices/">Watch GPU prices (docs)</a></li></ul>
  <h2>Deals and data</h2>
  <ul><li><a href="{gen.BASE}/categories/gpu-compute/">GPU &amp; compute deals</a></li><li><a href="{gen.BASE}/api/v1/gpu-prices.json">GPU pricing API (JSON)</a></li><li><a href="{gen.BASE}/api/v1/gpu-prices/history.json">GPU price history (JSON)</a></li><li><a href="{gen.BASE}/api/v1/stack-pricing.json">Stack pricing API (JSON)</a></li></ul>
"""
    out = ROOT / path / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(gen.page_shell(title, desc, url, body + install_link_snippet(gen.BASE)), encoding="utf-8")
    return path
