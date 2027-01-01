"""Pulse-spec pages built only from the public feeds in api/v1/:
- /gpu/{slug}-rental-price/        (per-gpu-pages-spec.md)
- /compare/{a}-vs-{b}-gpu-prices/  (vendor-vs-vendor-spec.md)
- /gpu/changes/ + /gpu/changes.xml (same data as get_price_changes: history.json `changes`)
- /gpu/digest/ (HTML view of api/v1/gpu-price-digest.json; scripts/gpu_digest_page.py)
- /docs/watch-gpu-prices/
Fails closed: a missing feed or an unknown schema version (see SCHEMAS) raises before anything is written.
Reserved tier is never in a "cheapest" headline or a win count.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path
import subprocess
from xml.sax.saxutils import escape as xesc

import gpu_pages as gp

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "api" / "v1"
# Accepted schema versions per feed. history /2 (T38) only adds ids (rate_id, event_id, seq, snapshot_id).
SCHEMAS = {"prices": ("gpu-prices.json", ("lantern-works-gpu-prices/1",)),
           "changes": ("gpu-price-changes.json", ("lantern-works-gpu-price-changes/1",)),
           "history": ("gpu-prices/history.json", ("lantern-works-gpu-price-history/1", "lantern-works-gpu-price-history/2"))}
FAMILY_MAP = {"H100": "H100", "H100 SXM": "H100", "H100 PCIe": "H100", "H100 NVLink": "H100", "H100 NVL": "H100",  # every H100 form on one page (Gauge Nov 1)
              "H200": "H200", "H200 SXM": "H200",
              "A100": "A100", "A100 SXM": "A100", "A100 PCIe": "A100", "A100 NVLink": "A100",
              # SDPE-84: RTX PRO 6000 Workstation / Max-Q rows (Vast.ai, RunPod, Lium) list on the RTX PRO 6000 page,
              # labelled by their own GPU name in the Variant column. "RTX PRO 6000 Server" keeps its own page.
              "RTX PRO 6000 Workstation": "RTX PRO 6000", "RTX PRO 6000 Max-Q": "RTX PRO 6000",
              "V100": "V100", "V100 PCIe": "V100", "V100 SXM2": "V100", "V100 SXM": "V100"}  # T73: RunPod V100 forms on the V100 page
MIN_VENDORS = 3
ALWAYS_PAGE = {"B300", "MI300X", "L4"}  # Pulse report 2026-11-02: page these models whenever the feed has rows, even under MIN_VENDORS
PAIRS = [("RunPod", "Verda (formerly DataCrunch)"), ("Lambda", "RunPod"), ("CoreWeave", "Nebius")]
MIN_SHARED = 3
DISCLOSURE = "Some links are referral links; Lantern Works may earn a commission. Affiliate status is not a ranking factor."
ET = timezone(timedelta(hours=-4))  # display only; label says ET
SPEC_PATHS: list[str] = []
WRITTEN_PATHS: list[str] = []
# Near-duplicate of an older page: rel=canonical points there and the URL stays out of the sitemap.
CANONICAL_OVERRIDE: dict[str, str] = {}  # none: /gpu/<gpu>-rental-price/ pages are canonical




def load_feeds() -> dict:
    out = {}
    for k, (f, schemas) in SCHEMAS.items():
        p = API / f
        d = json.loads(p.read_text(encoding="utf-8"))  # raises if missing -> keep last good build
        if d.get("schema") not in schemas:
            raise SystemExit(f"spec_pages: {f} schema {d.get('schema')!r} not in {list(schemas)!r}; keeping last good build")
        out[k] = d
    return out


def family(gpu: str) -> str:
    return FAMILY_MAP.get(gpu, gpu)


def slug(s: str) -> str:
    return s.lower().replace("(formerly datacrunch)", "").strip().replace(" ", "-").replace(".", "")


def short_vendor(v: str) -> str:
    return v.split(" (formerly")[0]


def key(r) -> str:
    return f"{r['advertiser']}|{r['gpu']}|{r['tier']}|{r['vram_gb']}|{r['gpu_count']}"


def bucket(r) -> str:
    t = (r.get("tier") or "")
    if r.get("tier_class") == "reserved":
        return "Reserved"
    if r.get("billing_unit") == "monthly":
        return "Monthly"
    if "Serverless" in t:
        return "Serverless"
    # SDPE-83 (Bjorn 1226): Lium secure and flex are on-demand / non-interruptible node rentals even though the
    # tier label says "Marketplace". Lium spot (interruptible) and every other marketplace stay in Spot & community.
    if (r.get("advertiser") or r.get("provider")) == "Lium" and r.get("interruptible") is False:
        return "On-demand"
    if r.get("interruptible") or any(w in t for w in ("Spot", "Community", "Marketplace")) or r.get("price_status") == "marketplace":
        return "Spot & community"
    return "On-demand"


BUCKETS = ["On-demand", "Spot & community", "Serverless", "Monthly", "Reserved"]


def rankable(prices):
    return [r for r in prices["rates"] if r.get("hourly_equiv_usd") is not None]


def m(x) -> str:
    from core.money import usd
    return usd(x)


def ts(iso: str) -> str:
    d = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc)
    return f"{d:%Y-%m-%d %H:%M} UTC ({d.astimezone(ET):%H:%M} ET)"


def max_verified(rows) -> str:
    return max((r["verified_at"] for r in rows), key=lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")))


def change_text(gen, ch, k, prev):
    c = ch.get(k)
    if not c:
        return "no change"
    if c["change"] == "new":
        return "newly tracked"
    if c["change"] == "removed":
        return "removed"
    if c["change"] == "resize":
        old_n, new_n = c.get("previous_gpu_count"), c.get("gpu_count")
        txt = f"instance size changed {old_n}x to {new_n}x GPUs"
        a, b = c.get("old_min_bill_usd_per_hour"), c.get("new_min_bill_usd_per_hour")
        return txt + (f"; minimum bill {m(a)} to {m(b)}/hr" if a is not None and b is not None else "")
    if c["change"] == "rekey":
        # P83 nit: a rekey can include a rate change (e.g. B200 $6.00 -> $6.45). Branch like change_title.
        if c.get("old_hourly_usd") == c.get("new_hourly_usd"):
            return "re-keyed (same offer, new series key; rate and size unchanged)"
        a, b = c.get("old_hourly_usd"), c.get("new_hourly_usd")
        rate = f"; rate {m(a)} to {m(b)}" if a is not None and b is not None else ""
        return "re-keyed (new series key, size unchanged; not classified as a price move)" + rate
    return f"{c['change']} {c['pct']:+g}% since {gen.esc(prev)}"


def seven_day_ready(history) -> bool:
    f = datetime.fromisoformat(history["first_snapshot"]); l = datetime.fromisoformat(history["last_snapshot"])
    return (l - f).days >= 7


def price_cell(gen, r) -> str:
    s = m(r["hourly_equiv_usd"])
    if r.get("price_status") == "marketplace":
        s += (f" (median of {r['offer_count']} offers, from in-stock listings only; "
              f"lowest ${r['lowest_offer_usd']:g})")
    phrase = gp.min_gpus_phrase(r)
    if phrase:
        n = gp.min_gpus_count(r)
        extra = f"; server {m(r['server_hourly_usd'])}/hr" if r.get("server_hourly_usd") else ""
        s += f" ({phrase}; sold only as {n}-GPU instances{extra})"
    if r.get("billing_unit") == "monthly":
        s = f"{m(r['price_usd'])}/mo monthly flat"
    if r.get("interruptible"):
        s += " · may be preempted"
    import gpu_display_notes as gdn
    return gdn.annotate_price_text(s, r)


def price_cell_html(gen, r) -> str:
    """price_cell wording with source links; plain text is escaped first."""
    import gpu_display_notes as gdn
    return gdn.annotate_price_html(gen.esc(price_cell(gen, r)), r, gen.esc)


def vendor_link(gen, r) -> str:
    q = gen.esc((r.get("evidence") or {}).get("quote") or "")
    out = f'<a href="{gen.esc(r["source_url"])}" title="{q}" rel="noopener">{gen.esc(r["advertiser"])}</a>'
    return out


def link_word(r) -> str:
    return "Referral link" if (r.get("affiliate") or r.get("referral_label")) else "Direct link"


LIUM_NODES_API = "https://lium.io/api/public/v1/nodes"


def _lium_count(r) -> int | None:
    """The GPU count a Lium feed row is sold at (gpu_count, else min_gpus, else min_rentable_gpu_count)."""
    for k in ("gpu_count", "min_gpus", "min_rentable_gpu_count"):
        v = r.get(k)
        if isinstance(v, bool) or v is None:
            continue
        try:
            n = int(v)
        except (TypeError, ValueError):
            continue
        if n >= 1:
            return n
    return None


LIUM_SEARCH_GPU = {"H100 SXM": "H100 80GB HBM3", "A100 SXM": "A100-SXM4-80GB", "RTX 6000 Ada": "RTX 6000 Ada Generation",
                   "RTX PRO 6000 Server": "RTX PRO 6000 Blackwell Server Edition",
                   "RTX PRO 6000 Workstation": "RTX PRO 6000 Blackwell Workstation Edition",
                   "RTX PRO 6000 Max-Q": "RTX PRO 6000 Blackwell Max-Q Workstation Edition",
                   "RTX PRO 4500": "RTX PRO 4500 Blackwell", "RTX A4000": "RTX A4000", "A100 PCIe": "A100 80GB PCIe"}
LIUM_SEARCH_PREFIX = "https://lium.io/?"
LIUM_BROWSE_PODS = "https://lium.io/browse-pods/"


def lium_search_url(r) -> str:
    """SDPE-84: Lium's live filtered search URL for this row (free machines, cheapest first, UTM attribution)."""
    from urllib.parse import quote, urlencode
    gpu_name = LIUM_SEARCH_GPU.get(r.get("gpu"), r.get("gpu") or "")
    q = ([("gpu", gpu_name)] if gpu_name else [])
    n = _lium_count(r)
    if n is not None:
        q.append(("gpu_count", str(n)))
    q += [("price_mode", "gpu"), ("sort", "price"), ("utm_source", "lanternworks"), ("utm_medium", "listing")]
    return LIUM_SEARCH_PREFIX + urlencode(q, quote_via=quote)


def lium_direct_url(r) -> str | None:
    """Human rent page for a Lium row.

    SDPE-84 (Lium Support 2026-12-27): per-node browse-pods/<id> pages go stale once that node is rented, so the
    Direct link is Lium's live filtered search URL for the row's Lium gpu_model and GPU count. A redeem_url that is
    already that search URL (Core publishes the collector's listing_url as redeem_url) is used as-is. Older rows whose
    redeem_url is still a browse-pods page or the nodes API get the search URL built from the row. source_url and
    evidence.source_url stay the nodes API (provenance). None = leave the link unchanged (not Lium, or a referral).
    """
    if (r.get("advertiser") or r.get("provider")) != "Lium" or r.get("affiliate") or r.get("referral_label"):
        return None
    redeem = r.get("redeem_url")
    if isinstance(redeem, str) and redeem.startswith(LIUM_SEARCH_PREFIX) and "gpu=" in redeem:
        return None
    if isinstance(redeem, str) and redeem and redeem != LIUM_NODES_API and not redeem.startswith(LIUM_BROWSE_PODS):
        return None  # some other Lium page (e.g. a deal link): leave it unchanged
    return lium_search_url(r)


def link_cell(gen, r) -> str:
    """H4: link type in words, plus the redeem link when there is one."""
    w = link_word(r)
    href = lium_direct_url(r) or r.get("redeem_url")
    return f'<a href="{gen.esc(href)}" rel="sponsored nofollow noopener">{w}</a>' if href else w


LEGEND = ("<p class=\"meta\"><strong>Link:</strong> \u201cReferral link\u201d means Lantern Works may earn a commission if you sign up through it; "
          "\u201cDirect link\u201d goes to the vendor with no referral. Neither affects order. ")


def deal_link(gen, r) -> str:
    return f'<a href="{gen.esc(r["redeem_url"])}" rel="sponsored nofollow noopener">Get deal</a>' if r.get("redeem_url") else ""


def recheck_flag(r) -> str:
    return " <small>last re-check failed to parse</small>" if r["verified_at"] < r["checked_at"] else ""


def verified_html(r) -> str:
    """Age of this row's price: its own verified_at, same stamp the rate table uses."""
    return f"<small>{ts(r['verified_at'])}</small>{recheck_flag(r)}"


def faq_block(gen, faqs):
    html = "".join(f"<h3>{gen.esc(q)}</h3><p>{gen.esc(a)}</p>" for q, a in faqs)
    ld = {"@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faqs]}
    return html, ld


def write(gen, path: str, title: str, desc: str, canonical: str, body: str, ld: list, robots: str = "index,follow") -> str:
    body += '\n<script type="application/ld+json">' + json.dumps({"@context": "https://schema.org", "@graph": ld}, ensure_ascii=False) + "</script>\n"
    out = ROOT / path / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(gen.page_shell(title, desc, canonical, body, robots=robots), encoding="utf-8")
    WRITTEN_PATHS.append(path)
    if not str(robots).startswith("noindex"):
        SPEC_PATHS.append(path)
    return path


def feed_links(gen) -> str:
    b = gen.BASE
    return (f'<a href="{b}/api/v1/gpu-prices.json">gpu-prices.json</a> · <a href="{b}/api/v1/gpu-price-changes.json">gpu-price-changes.json</a>'
            f' (<a href="{b}/api/v1/gpu-price-changes.xml">RSS</a>) · <a href="{b}/api/v1/gpu-prices/history.json">history.json</a>')


# ---------- per-GPU ----------
def committed_gpu_dirs(root: Path | None = None) -> set[str]:
    """Published gpu/* page dirs on HEAD (not a dirty worktree). e.g. gpu/a100-rental-price."""
    root = Path(root or ROOT)
    try:
        out = subprocess.check_output(
            ["git", "-C", str(root), "ls-files", "--", "gpu/*/index.html"],
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return set()
    dirs: set[str] = set()
    for line in out.splitlines():
        if line.endswith("/index.html"):
            dirs.add(line[: -len("/index.html")])
    return dirs


def hold_is_eligible(h: dict, now: datetime | None = None) -> bool:
    """48h auto-refresh holds may keep an already-published page. Manual, owner, and >72h expired holds do not."""
    if h.get("reason") == "owner_hold":
        return False
    if h.get("expired"):
        return False
    reason = str(h.get("reason") or "").lower()
    if "manual snapshot" in reason:
        return False
    if h.get("manual_snapshot") or str(h.get("price_check") or "") == "manual snapshot":
        return False
    for rec in h.get("records") or []:
        if rec.get("manual_snapshot") or str(rec.get("price_check") or "") == "manual snapshot":
            return False
    from core.gpu import HOLD_EXPIRE_HOURS
    from core.gpu_availability import now_utc
    stamps = [h.get("checked_at")]
    for rec in h.get("records") or []:
        ev = rec.get("evidence") or {}
        stamps.extend([ev.get("checked_at"), rec.get("checked_at"), rec.get("verified_at")])
    stamps = [s for s in stamps if s]
    if stamps:
        latest = max(stamps, key=lambda s: datetime.fromisoformat(str(s).replace("Z", "+00:00")))
        dt = datetime.fromisoformat(str(latest).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        clock = now or now_utc()
        if clock.tzinfo is None:
            clock = clock.replace(tzinfo=timezone.utc)
        age_h = (clock - dt).total_seconds() / 3600.0
        if age_h > HOLD_EXPIRE_HOURS:
            return False
    return True


def ranked_vendor_count(rows) -> int:
    return len({r["advertiser"] for r in rows if bucket(r) != "Reserved"})


def claims_cheapest(rows) -> bool:
    """'Cheapest' only when at least MIN_VENDORS ranked (non-reserved) advertisers remain."""
    return ranked_vendor_count(rows) >= MIN_VENDORS


def qualifying_families(rates, prices=None, root: Path | None = None) -> dict[str, list]:
    """Families that get a /gpu/<slug>-rental-price/ page.

    New pages still require the ranked-only bar (ALWAYS_PAGE with ranked rows,
    or MIN_VENDORS non-reserved advertisers). Already-published pages are kept
    when they still have ranked rows or eligible 48h holds (T41-12). Manual,
    owner_hold, and expired (>72h) holds do not count, and never create a
    path that was not already on HEAD.
    """
    published = committed_gpu_dirs(root)
    fams: dict[str, list] = {}
    for r in rates:
        fams.setdefault(family(r["gpu"]), []).append(r)
    held_vendors: dict[str, set] = {}
    if prices:
        for h in prices.get("held_stale") or []:
            if not hold_is_eligible(h):
                continue
            for rec in h.get("records") or []:
                gpu = rec.get("gpu") or ""
                if not gpu:
                    continue
                fam = family(gpu)
                held_vendors.setdefault(fam, set()).add(h.get("vendor"))
                if f"gpu/{slug(fam)}-rental-price" in published:
                    fams.setdefault(fam, [])
    out = {}
    for f, rs in fams.items():
        ranked = {r["advertiser"] for r in rs if bucket(r) != "Reserved"}
        held = held_vendors.get(f, set())
        by_rank = (f in ALWAYS_PAGE and bool(rs)) or len(ranked) >= MIN_VENDORS
        keep = (f"gpu/{slug(f)}-rental-price" in published) and (bool(rs) or bool(held))
        if by_rank or keep:
            out[f] = rs
    return out


def gpu_url(gen, fam: str) -> str:
    return f"{gen.BASE}/gpu/{slug(fam)}-rental-price/"


def _single(rows):
    """Headline rows only: single GPU, not reserved, not serverless. Core rank does not do this."""
    return [r for r in rows if gp.headline_eligible(r)]


def on_demand_head(rows) -> dict | None:
    """Cheapest on-demand hourly headline row, in core price rank. Serverless and per-second never qualify."""
    rs = _single(r for r in gp.rank_rates(rows) if bucket(r) == "On-demand" and r.get("billing_unit") == "hourly")
    return rs[0] if rs else None


def spot_head(rows) -> dict | None:
    """Cheapest single-GPU spot/community/marketplace row, in core price rank."""
    rs = _single(r for r in gp.rank_rates(rows) if bucket(r) == "Spot & community")
    return rs[0] if rs else None


def agent_intro(gen, fam: str, claim_cheapest: bool = True) -> str:
    """P12: say what an agent gets in one call. Tool names are the hosted server's (tools/list, 0.6.6); no numbers here."""
    esc, b = gen.esc, gen.BASE
    lead = (f'<p>Lantern Works compares {esc(fam)} rental prices across tracked cloud providers. Each price links to the vendor\'s own page and shows when it was checked.')
    if claim_cheapest:
        lead += ' "Cheapest" means cheapest among tracked providers, not the whole market.'
    return (lead + '</p>\n'
            f'<p><strong>For agents, in one call:</strong> <code>compare_gpu_prices</code> returns this comparison, lowest price first, from the free hosted MCP server (no API key). '
            f'The same server has <code>find_available_gpus</code> (who has N &times; {esc(fam)} with a current in-stock check), <code>estimate_job_cost</code> (a sourced cost for one job), '
            f'<code>create_alert</code> and <code>check_alerts</code> (poll-only price alerts), and price history (<code>get_price_changes</code>, <code>get_price_trend</code>). '
            f'<a href="{b}/install/">Copy-paste install</a> &middot; <a href="{b}/api/">API docs</a> &middot; <a href="{b}/api/v1/gpu/index.json">per-model JSON feeds</a>.</p>')


SEARCH_TITLE_LIMIT = 60
# Readable shortenings tried in order when a long GPU name would push a rental-price <title> past 60 chars.
_TITLE_NAME_SHORTENINGS = ((" Generation", " Gen"), (" Server", " Srv"), (" Edition", " Ed"), (" Workstation", " WS"))


def _fit_title_name(name: str, budget: int) -> str:
    """Return ``name`` unchanged if it fits in ``budget`` chars, else a shortened form of at most ``budget`` chars.

    Ladder: readable word shortenings ("Server" -> "Srv"); then, for the full name and then with leading
    words dropped one at a time (never dropping the model number), close up spaces from the right one at a
    time; only then an ellipsis that keeps the start and the distinguishing end.
    """
    name = " ".join(str(name).split())
    if len(name) <= budget:
        return name
    short = name
    for old, repl in _TITLE_NAME_SHORTENINGS:
        if old in short:
            short = short.replace(old, repl)
            if len(short) <= budget:
                return short

    def variants(text: str):
        yield text
        words = text.split(" ")
        for k in range(len(words) - 1, 0, -1):  # close gaps from the right, one at a time
            yield " ".join(words[:k]) + "".join(words[k:])

    words = short.split(" ")
    for drop in range(0, len(words)):
        rest_words = words[drop:]
        if drop and not any(ch.isdigit() for w in rest_words for ch in w):
            break  # never drop the model number
        for cand in variants(" ".join(rest_words)):
            if len(cand) <= budget:
                return cand
    compact = short.replace(" ", "")
    if len(compact) <= budget:
        return compact
    digit = re.search(r"\d", compact)
    if digit and digit.start() > 0:  # drop a leading brand prefix before cutting into the model number
        compact = compact[digit.start():]
        if len(compact) <= budget:
            return compact
    if budget <= 1:
        return compact[:max(budget, 0)]
    keep = budget - 1
    tail = keep // 2
    head = keep - tail
    return compact[:head] + "…" + (compact[-tail:] if tail else "")


def rental_price_title(fam: str, checked_short: str = "", claim: bool = True) -> str:
    """<title> for /gpu/<model>-rental-price/, always <= 60 characters.

    The wording is unchanged from the original templates whenever the full title fits; only the GPU
    name is shortened (never the "among tracked providers" scope or the checked-date span) when a
    long name plus a multi-day or cross-month date span would exceed the search-title limit.
    """
    if claim:
        if checked_short:
            make = lambda n: f"Cheapest {n} among tracked providers, {checked_short}"
        else:
            make = lambda n: f"Cheapest {n} rental among tracked providers"
    else:
        make = lambda n: f"{n} rental prices among tracked providers"
    title = make(fam)
    if len(title) <= SEARCH_TITLE_LIMIT:
        return title
    budget = SEARCH_TITLE_LIMIT - len(make(""))
    title = make(_fit_title_name(fam, budget))
    if len(title) > SEARCH_TITLE_LIMIT:  # hard bound (e.g. an abnormally long date span)
        title = title[:SEARCH_TITLE_LIMIT - 1].rstrip() + "\u2026"
    return title


_AGE_NOTE = "each price shows its age."
_AGE_NOTE_SHORT = "prices show their age."  # same meaning, 4 characters shorter


def write_gpu_page(gen, fam, rows, feeds, quals) -> str:
    esc = gen.esc
    prices, changes, history = feeds["prices"], feeds["changes"], feeds["history"]
    ch = {c["key"]: c for c in changes["changes"]}
    prev = changes["previous_date"]
    vend = {v["vendor"]: v for v in prices["vendors"]}
    by_b = {b: gp.rank_rates([r for r in rows if bucket(r) == b]) for b in BUCKETS}
    od_row = on_demand_head(rows)
    sp_row = spot_head(rows)
    nv = len({r["advertiser"] for r in rows if bucket(r) != "Reserved"})
    held = [h for h in prices.get("held_stale", []) if any(family(x.get("gpu", "")) == fam for x in h.get("records", []))]
    if rows:
        mv = max_verified(rows)
    else:
        stamps = []
        for h in held:
            stamps.append(h.get("checked_at"))
            for rec in h.get("records") or []:
                ev = rec.get("evidence") or {}
                stamps.extend([ev.get("checked_at"), rec.get("verified_at"), rec.get("checked_at")])
        stamps = [s for s in stamps if s]
        if not stamps:
            stamps = [prices.get("feed_updated_at") or prices.get("prices_verified_through")]
        stamps = [s for s in stamps if s]
        if not stamps:
            raise SystemExit(f"spec_pages: {fam} has no ranked rates and no held check stamp")
        mv = max(stamps, key=lambda s: datetime.fromisoformat(str(s).replace("Z", "+00:00")))
    day = mv[:10]
    canon = CANONICAL_OVERRIDE.get(fam, gpu_url(gen, fam))
    import checked_dates
    _checked = checked_dates.checked_phrase(rows, mv)
    _checked_short = checked_dates.checked_range_short(rows, mv)
    _checked_noyear = f"checked {_checked_short}" if _checked_short else _checked
    claim = claims_cheapest(rows)
    if claim:
        title = rental_price_title(fam, _checked_short, claim=True)
        desc = (f"Cheapest {fam} rental among tracked providers ({_checked_short or _checked}). "
                f"{len(rows)} offers from {len({r['advertiser'] for r in rows})} vendors; each price shows its age.")
    else:
        title = rental_price_title(fam, claim=False)
        desc = (f"{fam} rental prices among tracked providers. "
                + (f"{len(rows)} offers from {len({r['advertiser'] for r in rows})} vendors; each price shows its age."
                   if rows else "No current ranked rate; last sourced prices are listed as held and are not ranked."))
    desc_agents = desc + " Free MCP server and JSON API for agents."
    if len(desc_agents) <= 155:  # P12: keep the 155-char meta limit (tests/test_homepage_lead_key.py); drop the agent clause if a long model name would overflow
        desc = desc_agents
    elif desc.endswith(_AGE_NOTE):
        # A checked range that crosses a month ("Dec 31 \u2013 Jan 1") is 8 characters longer than a single day and can
        # push the agent clause past 155 characters (H100 on Dec 31 to Jan 1: 156). Use the shorter age note before
        # giving up the agent clause; the checked-date wording itself is unchanged.
        short_agents = desc[: -len(_AGE_NOTE)] + _AGE_NOTE_SHORT + " Free MCP server and JSON API for agents."
        if len(short_agents) <= 155:
            desc = short_agents
    body = [f'<nav class="crumbs"><a href="{gen.BASE}/">Lantern Works</a> › <a href="{gen.BASE}/gpu/">GPU prices</a> › {esc(fam)}</nav>',
            (f"<h1>Cheapest {esc(fam)} rental among tracked providers ({esc(_checked)})</h1>" if claim
             else f"<h1>{esc(fam)} rental prices among tracked providers</h1>"),
            agent_intro(gen, fam, claim_cheapest=claim),
            (f'<p class="meta">Prices verified {ts(mv)} · {len(rows)} offers from {len({r["advertiser"] for r in rows})} vendors. Per GPU-hour, among tracked providers only.</p>'
             if rows else
             f'<p class="meta">No current ranked rate (last sourced prices held, not ranked). Check stamp {ts(mv)}.</p>')]
    ranked = gp.rank_rates(gp.estimate(rows, gp.DEFAULT_HOURS))
    split = gp._form_split(gen, ranked, claims_cheapest=claim)  # Gauge Nov 1: same per-form lines (incl. H100 NVL) as /gpu/cheapest-<model>-rental/
    cards = []
    if od_row:
        r = od_row
        extra = f" Sold as {r['min_gpus']}-GPU only ({m(r['server_hourly_usd'])}/hr per server)." if (r.get("min_gpus") or 1) > 1 and r.get("server_hourly_usd") else ""
        extra += gp._mem_note(gen, ranked, r)
        od_h = "Cheapest on-demand among tracked providers" if claim else "On-demand among tracked providers"
        cards.append(f"<div class=\"card\"><h2>{od_h}</h2><p><strong>{m(r['hourly_equiv_usd'])}/GPU-hr</strong> verified {verified_html(r)} · {vendor_link(gen, r)} · {esc(gp._mem_label(ranked, r))} · {esc(r['tier'])}.{extra}</p></div>")
    if sp_row:
        r = sp_row
        note = " May be preempted." if r.get("interruptible") else ""
        if r.get("price_status") == "marketplace":
            note += (f" Median of {r['offer_count']} offers, from in-stock listings only; "
                     f"lowest ${r['lowest_offer_usd']:g}.")
        sp_h = "Cheapest spot / community among tracked providers" if claim else "Spot / community among tracked providers"
        cards.append(f"<div class=\"card\"><h2>{sp_h}</h2><p><strong>{m(r['hourly_equiv_usd'])}/GPU-hr</strong> verified {verified_html(r)} · {vendor_link(gen, r)} · {esc(gp._mem_label(ranked, r))} · {esc(r['tier'])}.{note}</p></div>")
    body += cards
    if split:
        body.append(split)
    body.append(f"<p><em>{DISCLOSURE}</em></p>")
    show7 = seven_day_ready(history)
    from core.gpu import split_by_form, form_of, FORM_FACTOR_ORDER
    groups = []
    for b in BUCKETS:  # gpu_poor #18: H100/A100 get one table per form_factor inside each bucket
        if split_by_form(fam) and len({form_of(r) for r in by_b[b]}) > 1:
            for ff in sorted({form_of(r) for r in by_b[b]}, key=lambda f: FORM_FACTOR_ORDER.index(f) if f in FORM_FACTOR_ORDER else 99):
                groups.append((b, f"{b} \u00b7 {fam} {'form not stated' if ff == 'not stated' else ff}", [r for r in by_b[b] if form_of(r) == ff]))
        else:
            groups.append((b, b, by_b[b]))
    for b, glabel, rs in groups:
        if not rs:
            continue
        has_av = any(((r.get("availability") or {}).get("in_stock") is not None)
                      or ((r.get("availability") or {}).get("availability_stale"))
                      or ((r.get("availability") or {}).get("checked_at"))
                      or ((r.get("availability") or {}).get("stock_read_at"))
                      or gp.stock_row_state(r) in (gp.STOCK_STATE_SILENT, gp.STOCK_STATE_STALE, gp.STOCK_STATE_NEVER_READ)
                      for r in rs)
        hdr = ("<tr><th>Vendor</th><th>Variant</th><th>VRAM</th><th>Tier</th><th>$/GPU-hr</th><th>Since " + esc(prev) + "</th><th>Egress / storage</th><th>Vendor quote</th><th>Verified</th><th>Read</th>"
               + ("<th>Availability (automated check, time shown)</th>" if has_av else "") + "<th>Link</th></tr>")
        trs = []
        for r in rs:
            ex = (vend.get(r["advertiser"]) or {}).get("extras") or {}
            ext = "; ".join(f"{k}: {esc(ex[k]['text'])}" if ex.get(k, {}).get("status") == "published" else f"{k}: not published / not verified" for k in ("egress", "storage"))
            srv = f" <strong>[serverless]</strong>" if gp.is_serverless(r) and "serverless" not in (r.get("tier") or "").lower() else ""
            stock_cls = gp.row_stock_class(r)
            stock_lbl = gp.stock_label_html() if gp.is_never_read_class(stock_cls) and has_av else ""
            badge = gp.stock_status_badge_html(r)
            av_cell = (gp._avail_cell(gen, r) + badge + stock_lbl) if has_av else ""
            vendor_cell = vendor_link(gen, r) + (badge if not has_av else "")
            trs.append(f"<tr class=\"{stock_cls}\"><td data-label=\"Vendor\">{vendor_cell}</td><td data-label=\"Variant\">{esc(r['gpu'])}</td><td data-label=\"VRAM\">{r['vram_gb'] or ''} GB</td><td data-label=\"Tier\">{esc(r['tier'])}{srv}</td><td data-label=\"$/GPU-hr\">{price_cell_html(gen, r)}</td>"
                       f"<td data-label=\"Since {esc(prev)}\">{change_text(gen, ch, key(r), prev)}</td><td data-label=\"Egress / storage\"><small>{ext}</small></td><td data-label=\"Vendor quote\">{gp._quote_html(esc, r)}</td>"
                       f"<td data-label=\"Verified\">{verified_html(r)}</td><td data-label=\"Read\">{gp.read_time_html(r, esc)}</td>" + (f"<td data-label=\"Availability\">{av_cell}</td>" if has_av else "")
                       + f"<td data-label=\"Link\">{link_cell(gen, r)}</td></tr>")
        label = glabel + (" (reservation / term contract; excluded from the price ranking among tracked providers)" if b == "Reserved" else "")
        av_note = ("<strong>Availability:</strong> " + gp.STOCK_EXPLAINER + " " + gp.REGIONS_NOTE
                   if has_av else "<strong>Availability</strong> is hidden because no vendor here publishes a stock signal yet.")
        body.append(f"<h2>{esc(label)}</h2><div class=\"tscroll rates-cards\"><table class=\"howto\"><thead>{hdr}</thead><tbody>{''.join(trs)}</tbody></table></div>"
                    + gp.median_footnote_html(rs) + gp.no_stock_note_html(rs, getattr(gen, "BASE", None))
                    + LEGEND + "<strong>Vendor quote:</strong> a short excerpt of the vendor's pricing page; open it for the full text and source. " + av_note + "</p>")
    if not show7:
        body.append(f"<p><small>7-day change appears once price history spans 7 days (history starts {esc(history['first_snapshot'])}).</small></p>")
    for h in held:
        av = h.get("availability") or {}
        recs = [r for r in (h.get("records") or []) if r and family(r.get("gpu") or "") == fam]
        gpus, lasts, stamps = [], [], [h.get("checked_at")]
        seen = set()
        for rec in recs:
            ev = rec.get("evidence") or {}
            stamps.extend([ev.get("checked_at"), rec.get("checked_at"), rec.get("verified_at")])
            g = rec.get("gpu") or ""
            if g and g not in seen:
                seen.add(g)
                gpus.append(g)
            if isinstance(rec.get("hourly_usd"), (int, float)):
                lasts.append(f"{g} ${rec['hourly_usd']:.2f}/hr".strip() if g else f"${rec['hourly_usd']:.2f}/hr")
        checked = max((s for s in stamps if s), default="")
        checked_note = f", checked {str(checked)[:10]}" if checked else ""
        gpu_s = " ".join(esc(g) for g in gpus)
        last = f"; last sourced {esc(', '.join(lasts))}" if lasts else ""
        g0 = recs[0] if recs else {}
        if h.get("reason") == "owner_hold":
            body.append(f"<p><small>{esc(h['vendor'])} is temporarily held (owner_hold) and is not counted as a live verified price{checked_note}.</small></p>")
            continue
        if str(h.get("reason") or "").startswith("not yet in effect:"):
            body.append(f"<p><small>{esc(h['vendor'])} {gpu_s} not ranked as a current price: "
                        f"{esc(h['reason'])}{checked_note}.</small></p>")
            continue
        if av.get("in_stock") is False:
            src_s = f"${g0.get('hourly_usd', 0):.2f}/hr" if isinstance(g0.get("hourly_usd"), (int, float)) else (last[2:] if last else "")
            body.append(f"<p><small>{esc(h['vendor'])} {gpu_s} not ranked: out of stock, {esc(av.get('reason', ''))} "
                        f"(read {esc(av.get('checked_at', '') or checked)}); last sourced {esc(src_s)}{checked_note}.</small></p>")
            continue
        expired = f" ({esc(h['expired_reason'])})" if h.get("expired") and h.get("expired_reason") else ""
        body.append(f"<p><small>{esc(h['vendor'])} {gpu_s} not ranked: "
                    f"{esc(h.get('reason') or 'held until re-verified')}{last}{expired}{checked_note}.</small></p>")
    faqs = []
    if claim and od_row:
        faqs.append((f"What is the cheapest {fam} among tracked providers per hour?", f"Among tracked providers, {od_row['advertiser']} at {m(od_row['hourly_equiv_usd'])} per GPU-hour on-demand ({gp._mem_label(ranked, od_row)}, {od_row['tier']}), verified {od_row['verified_at'][:10]}."))
    if claim and od_row and sp_row:
        faqs.append((f"Is spot cheaper for {fam}?", f"The cheapest spot/community rate among tracked providers is {m(sp_row['hourly_equiv_usd'])} ({sp_row['advertiser']}) vs {m(od_row['hourly_equiv_usd'])} on-demand. Spot or interruptible capacity may be preempted."))
    faqs.append(("Are egress and storage included?", "No. Totals exclude storage, egress, extra vCPU and taxes; each vendor's published terms (or 'not published') are shown in the table."))
    faqs.append(("How often are prices checked?", "A daily job re-reads every vendor pricing page; a rate not re-verified for 7 days is held and never ranked."))
    fh, fld = faq_block(gen, faqs)
    body.append(__import__("gpu_pages").accuracy_html(gen, rows))
    body.append(__import__("gpu_pages").price_block(gen, rows))
    body.append("<h2>FAQ</h2>" + fh)
    sib = " · ".join(f'<a href="{gpu_url(gen, f)}">{esc(f)}</a>' for f in sorted(quals) if f != fam)
    weekly = {
        "H100": ("cheapest-h100-week-of-2026-11-23", "Cheapest H100 rental this week among tracked providers (week of Nov 23, 2026)"),
        "L40S": ("cheapest-l40s-week-of-2026-11-23", "Cheapest L40S rental this week among tracked providers (week of Nov 23, 2026)"),
        "A100": ("cheapest-a100-week-of-2026-11-23", "Cheapest A100 rental this week among tracked providers (week of Nov 23, 2026)"),
    }
    more = [f"<h2>More</h2><p>Other GPUs: {sib}</p>"]
    if fam in weekly:
        week_slug, label = weekly[fam]
        more.append(
            f'<p>Dated weekly snapshot: <a href="{gen.BASE}/reports/{week_slug}/">{esc(label)}</a>. '
            f'Worked fine-tune examples: <a href="{gen.BASE}/cost/fine-tune-7b-8b-lora/">'
            f"Cost to fine-tune a 7B or 8B model (LoRA)</a>.</p>"
        )
    more.append(
        f'<p><a href="{gen.BASE}/gpu/">GPU price hub</a> · <a href="{gen.BASE}/gpu/changes/">price changes</a> · Data source: {feed_links(gen)}</p>'
    )
    body.append("".join(more))
    hourly = [r for r in rows if bucket(r) not in ("Monthly", "Reserved")]
    # lowPrice is a headline. Multi-GPU minimums stay in the HTML table, not in this offer.
    single_hr = [r for r in hourly if gp.headline_eligible(r)]
    ld = [{"@type": "Product", "name": f"NVIDIA {fam} GPU rental (per GPU-hour)",
           "offers": {"@type": "AggregateOffer", "priceCurrency": "USD",
                      **({"lowPrice": min(r["hourly_equiv_usd"] for r in single_hr),
                          "highPrice": max(r["hourly_equiv_usd"] for r in single_hr)} if single_hr else {}),
                      "offerCount": len(single_hr),
                      "offers": [{"@type": "Offer", "seller": {"@type": "Organization", "name": r["advertiser"]}, "price": r["hourly_equiv_usd"],
                                  "priceCurrency": "USD", "url": r["source_url"], "description": r["tier"]} for r in single_hr]}},
          {"@type": "Dataset", "name": f"{fam} rental prices", "url": canon, "dateModified": mv,
           "distribution": [{"@type": "DataDownload", "contentUrl": f"{gen.BASE}/api/v1/gpu-prices.json", "encodingFormat": "application/json"}]}, fld]
    robots = "index,follow" if rows else "noindex,follow"
    return write(gen, f"gpu/{slug(fam)}-rental-price", title, desc, canon, "\n".join(body), ld, robots=robots)


# ---------- vendor vs vendor ----------
def cells(rates, vendor):
    grouped = {}
    from core.gpu import split_by_form, form_of
    for r in rates:
        if r["advertiser"] != vendor or bucket(r) == "Reserved":
            continue
        # gpu_poor #18: H100/A100 rows pair by form_factor (SXM with SXM, PCIe with PCIe), never across forms
        k = (bucket(r), f"{r.get('canonical_model') or r['gpu']} {form_of(r).replace('not stated', '(form not stated)')}" if split_by_form(r["gpu"]) else r["gpu"], r["vram_gb"])
        grouped.setdefault(k, []).append(r)
    out = {}
    for k, rs in grouped.items():
        ranked = gp.rank_rates(rs)
        eligible = [r for r in ranked if gp.headline_eligible(r)]
        # Prefer a single-GPU instance. If the vendor only publishes an N-GPU row for this key, keep it and label it.
        out[k] = (eligible or ranked)[0]
    return out


def cheaper_line(sa: str, sb: str, ra: dict, rb: dict) -> str:
    """FAQ sentence. A multi-GPU row carries its Nx GPU minimum label."""
    def side(name, r):
        phrase = gp.min_gpus_phrase(r)
        extra = f" ({phrase})" if phrase else ""
        return f"{name} {m(r['hourly_equiv_usd'])}{extra}"
    if ra["hourly_equiv_usd"] == rb["hourly_equiv_usd"]:
        lead = f"Tie at {m(ra['hourly_equiv_usd'])}"
    else:
        winner = sa if ra["hourly_equiv_usd"] < rb["hourly_equiv_usd"] else sb
        lead = f"{winner} is cheaper in our tracked rates"
    return f"{lead}: {side(sa, ra)} vs {side(sb, rb)} per GPU-hour."


def write_pair(gen, a, b, feeds, quals) -> str | None:
    esc = gen.esc
    prices, changes = feeds["prices"], feeds["changes"]
    vend = {v["vendor"]: v for v in prices["vendors"]}
    # Record-level holds leave the vendor's other rows ranked. A vendor-level hold (owner_hold, stale page) removes the vendor.
    held = {h["vendor"] for h in prices.get("held_stale", []) if h.get("scope") != "record"}
    if a not in vend or b not in vend or a in held or b in held:
        return None
    rates = rankable(prices)
    ca, cb = cells(rates, a), cells(rates, b)
    shared = sorted(set(ca) & set(cb), key=lambda k: (BUCKETS.index(k[0]), k[1], k[2] or 0))
    if len(shared) < MIN_SHARED:
        return None
    ch = {c["key"]: c for c in changes["changes"]}; prev = changes["previous_date"]
    sa, sb = short_vendor(a), short_vendor(b)
    path = f"compare/{slug(sa)}-vs-{slug(sb)}-gpu-prices"
    canon = f"{gen.BASE}/{path}/"
    wins = {"a": 0, "b": 0, "t": 0}; per_bucket: dict[str, dict] = {}
    for k in shared:
        x, y = ca[k]["hourly_equiv_usd"], cb[k]["hourly_equiv_usd"]
        w = "t" if x == y else ("a" if x < y else "b")
        wins[w] += 1; per_bucket.setdefault(k[0], {"a": 0, "b": 0, "t": 0})[w] += 1
    gpus = sorted({k[1] for k in shared})
    mv = max_verified([ca[k] for k in shared] + [cb[k] for k in shared]); day = mv[:10]
    title = f"{sa} vs {sb} GPU prices: {len(shared)} GPUs compared | Lantern Works"
    desc = (f"{sa} vs {sb} on {len(gpus)} GPUs ({', '.join(gpus[:4])}): {sa} cheaper on {wins['a']}, {sb} on {wins['b']}"
            + (f", ties {wins['t']}" if wins["t"] else "") + f" among tracked providers. Same-tier, per GPU-hour. Checked {day}.")
    body = [f'<nav class="crumbs"><a href="{gen.BASE}/">Lantern Works</a> › <a href="{gen.BASE}/gpu/">GPU prices</a> › {esc(sa)} vs {esc(sb)}</nav>',
            f"<h1>{esc(a)} vs {esc(b)}: GPU rental prices compared</h1>",
            f'<p class="meta">Prices verified {ts(mv)}. Cheaper means cheaper in our tracked rates.</p>']
    summ = "; ".join(f"{bk}: {sa} {v['a']}, {sb} {v['b']}" + (f", ties {v['t']}" if v["t"] else "") for bk, v in per_bucket.items())
    body.append(f"<div class=\"card\"><h2>Summary</h2><p>{esc(sa)} cheaper in {wins['a']} of {len(shared)}, {esc(sb)} in {wins['b']}, ties {wins['t']}. ({esc(summ)})</p></div>")
    body.append(f"<p><em>{DISCLOSURE}</em></p>")
    for bk in BUCKETS:
        ks = [k for k in shared if k[0] == bk]
        if not ks:
            continue
        trs = []
        for k in ks:
            ra, rb = ca[k], cb[k]; x, y = ra["hourly_equiv_usd"], rb["hourly_equiv_usd"]
            diff = abs(x - y); pct = diff / max(x, y) * 100 if max(x, y) else 0
            win = "tie" if x == y else (sa if x < y else sb)
            fam = family(k[1]); g = f'<a href="{gpu_url(gen, fam)}">{esc(k[1])}</a>' if fam in quals else esc(k[1])
            def _side(r):
                stock = gp.stock_label_html() if not gp.has_stock_reading(r) else ""
                return (f"{price_cell_html(gen, r)} <small>({esc(r['tier'])})</small> verified {verified_html(r)} "
                        f"· {gp.read_time_html(r, esc)}{gp.stock_status_badge_html(r)}{stock} · {link_cell(gen, r)}<br>{gp._quote_html(esc, r)}")
            states = {gp.stock_row_state(ra), gp.stock_row_state(rb)}
            if gp.STOCK_STATE_SILENT in states:
                cls = gp._STOCK_ROW_CLASSES[gp.STOCK_STATE_SILENT]
            elif gp.STOCK_STATE_STALE in states:
                cls = gp._STOCK_ROW_CLASSES[gp.STOCK_STATE_STALE]
            elif gp.STOCK_STATE_NEVER_READ in states:
                cls = gp._STOCK_ROW_CLASSES[gp.STOCK_STATE_NEVER_READ]
            else:
                cls = gp._STOCK_ROW_CLASSES[gp.STOCK_STATE_FRESH]
            trs.append(f"<tr class=\"{cls}\"><td data-label=\"GPU\">{g}</td><td data-label=\"VRAM\">{k[2] or ''} GB</td><td data-label=\"{esc(sa)} $/GPU-hr\">{_side(ra)}</td>"
                       f"<td data-label=\"{esc(sb)} $/GPU-hr\">{_side(rb)}</td><td data-label=\"Diff (vs dearer)\">{m(diff)} ({pct:.0f}%)</td>"
                       f"<td data-label=\"Since {esc(prev)}\">{esc(sa)}: {change_text(gen, ch, key(ra), prev)}<br>{esc(sb)}: {change_text(gen, ch, key(rb), prev)}</td><td data-label=\"Cheaper\"><strong>{esc(win)}</strong></td></tr>")
        pair_rows = [ca[k] for k in ks] + [cb[k] for k in ks]
        body.append(f"<h2>{esc(bk)}</h2><div class=\"tscroll rates-cards\"><table class=\"howto\"><thead><tr><th>GPU</th><th>VRAM</th><th>{vendor_link(gen, ca[ks[0]]).split('</a>')[0]}</a> $/GPU-hr</th>"
                    f"<th>{esc(sb)} $/GPU-hr</th><th>Diff (vs dearer)</th><th>Since {esc(prev)}</th><th>Cheaper</th></tr></thead><tbody>{''.join(trs)}</tbody></table></div>"
                    + gp.median_footnote_html(pair_rows) + gp.no_stock_note_html(pair_rows, getattr(gen, "BASE", None))
                    + LEGEND + "Each price cell has a short excerpt of the vendor's pricing page; open it for the full text and source.</p>")
    only = {v: sorted({k[1] for k in c} - set(gpus)) for v, c in ((sa, ca), (sb, cb))}
    if any(only.values()):
        body.append("<details><summary>GPUs only one vendor prices</summary>" + "".join(f"<p>{esc(v)}: {esc(', '.join(g))}</p>" for v, g in only.items() if g) + "</details>")
    def bill(v):
        d = vend[v]; ex = d.get("extras") or {}
        lines = [f"Billing granularity: {esc(d.get('billing_granularity') or 'not stated in feed')}"]
        for k in ("egress", "storage", "interruption"):
            e = ex.get(k) or {}
            lines.append(f"{k}: " + (f"{esc(e['text'])} (<a href=\"{esc(e['source_url'])}\">source</a>)" if e.get("status") == "published" else "not published / not verified"))
        return f"<div class=\"card\"><h3>{esc(short_vendor(v))}</h3><p>" + "<br>".join(lines) + "</p></div>"
    body.append("<h2>Billing &amp; extras</h2>" + bill(a) + bill(b))
    faqs = [(f"Is {sa} or {sb} cheaper for {k[1]} ({k[0]})?", cheaper_line(sa, sb, ca[k], cb[k])) for k in shared[:3]]
    faqs.append(("Are egress and storage included?", "No. Comparisons are compute-only; totals exclude storage, egress, extra vCPU and taxes. See Billing & extras."))
    fh, fld = faq_block(gen, faqs)
    body.append(__import__("gpu_pages").accuracy_html(gen, [ca[k] for k in shared] + [cb[k] for k in shared]))
    body.append(__import__("gpu_pages").price_block(gen, [ca[k] for k in shared] + [cb[k] for k in shared]))
    body.append("<h2>FAQ</h2>" + fh + f"<h2>More</h2><p><a href=\"{gen.BASE}/gpu/\">GPU price hub</a> · <a href=\"{gen.BASE}/gpu/changes/\">price changes</a> · Data: {feed_links(gen)}</p>")
    def prod(v, c):
        hr = [c[k] for k in shared if k[0] not in ("Monthly",)]
        single_hr = [r for r in hr if gp.headline_eligible(r)]
        agg = {"@type": "AggregateOffer", "priceCurrency": "USD"}
        if single_hr:
            agg["lowPrice"] = min(r["hourly_equiv_usd"] for r in single_hr)
            agg["highPrice"] = max(r["hourly_equiv_usd"] for r in single_hr)
        agg["offerCount"] = len(single_hr)
        agg["offers"] = [{"@type": "Offer", "price": r["hourly_equiv_usd"], "priceCurrency": "USD", "url": r["source_url"],
                          "description": f"{r['gpu']} {r['vram_gb']}GB {r['tier']}"} for r in single_hr]
        return {"@type": "Product", "name": f"{short_vendor(v)} GPU rental (per GPU-hour)", "offers": agg}
    ld = [{"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "position": i + 1, "item": {"@type": "Organization", "name": v, "url": vend[v]["source_url"]}} for i, v in enumerate((a, b))]},
          prod(a, ca), prod(b, cb),
          {"@type": "Dataset", "name": f"{sa} vs {sb} GPU prices", "url": canon, "dateModified": mv,
           "distribution": [{"@type": "DataDownload", "contentUrl": f"{gen.BASE}/api/v1/gpu-prices.json", "encodingFormat": "application/json"}]}, fld]
    return write(gen, path, title, desc, canon, "\n".join(body), ld)


# ---------- changes page + feed ----------
def write_changes(gen, feeds) -> str:
    esc = gen.esc
    h = feeds["history"]
    # P92: rekey events (event_type "rekey") are listed in history.json, not on the price-changes page/RSS.
    chs = sorted((c for c in h.get("changes", []) if c.get("event_type") != "rekey"),
                 key=lambda c: (c["date"], c["vendor"], c["gpu"]), reverse=True)
    canon = f"{gen.BASE}/gpu/changes/"
    trs = "".join(f"<tr><td>{esc(c['date'])}</td><td><a href=\"{esc(c['source_url'])}\" rel=\"noopener\">{esc(c['vendor'])}</a></td><td>{esc(c['gpu'])}</td><td>{esc(c['tier'])}</td>"
                  f"<td>{m(c['from_hourly_usd'])} → {m(c['to_hourly_usd'])}</td><td>{c['change_pct']:+g}%</td></tr>" for c in chs)
    body = (f'<nav class="crumbs"><a href="{gen.BASE}/">Lantern Works</a> › <a href="{gen.BASE}/gpu/">GPU prices</a> › Changes</nav>'
            f"<h1>GPU price changes</h1>{__import__('price_change_headline').daily_doc_block(feeds['changes'])}<p class=\"meta\">Per GPU-hour moves among tracked providers, {esc(h['first_snapshot'])} to {esc(h['last_snapshot'])} ({h['snapshot_count']} daily snapshots). Same data as the <code>get_price_changes</code> MCP tool.</p>"
            f"<p>Subscribe: <a href=\"{gen.BASE}/gpu/changes.xml\">/gpu/changes.xml</a> (RSS) · JSON: {feed_links(gen)}</p>"
            f"<p>Biggest moves of the week and the day, ranked: <a href=\"{gen.BASE}/gpu/digest/\">GPU price moves digest</a>.</p>"
            + (f"<div class=\"tscroll\"><table class=\"howto sticky1\"><thead><tr><th>Date</th><th>Vendor</th><th>GPU</th><th>Tier</th><th>Old → new</th><th>Change</th></tr></thead><tbody>{trs}</tbody></table></div>" if chs else "<p>No price moves recorded yet.</p>")
            + __import__("gpu_pages").accuracy_html(gen, rankable(feeds["prices"]))
            + f"<p><a href=\"{gen.BASE}/docs/watch-gpu-prices/\">How to watch GPU prices from an agent</a></p>")
    write(gen, "gpu/changes", "GPU price changes (daily) | Lantern Works", "Daily GPU rental price moves among tracked providers, with old and new per-GPU-hour prices and vendor sources.", canon, body,
          [{"@type": "Dataset", "name": "GPU price changes", "url": canon, "dateModified": h["last_snapshot"],
            "distribution": [{"@type": "DataDownload", "contentUrl": f"{gen.BASE}/api/v1/gpu-prices/history.json", "encodingFormat": "application/json"}]}])
    items = "".join(
        f"<item><title>{xesc(c['vendor'])} {xesc(c['gpu'])}: ${c['from_hourly_usd']:g} → ${c['to_hourly_usd']:g}/GPU-hr ({c['change_pct']:+g}%)</title>"
        f"<link>{xesc(c['source_url'])}</link><guid isPermaLink=\"false\">{xesc(c['date'] + '|' + c['key'])}</guid>"
        f"<pubDate>{datetime.fromisoformat(c['date']).replace(tzinfo=timezone.utc):%a, %d %b %Y 00:00:00 +0000}</pubDate>"
        f"<description>{xesc(c['tier'])}. Among tracked providers.</description></item>" for c in chs)
    rss = (f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel><title>Lantern Works GPU price changes</title>'
           f"<link>{canon}</link><atom:link href=\"{gen.BASE}/gpu/changes.xml\" rel=\"self\" type=\"application/rss+xml\"/>"
           f"<description>Daily GPU rental price moves among tracked providers.</description>{items}</channel></rss>\n")
    (ROOT / "gpu" / "changes.xml").write_text(rss, encoding="utf-8")
    return "gpu/changes"


def write_watch_doc(gen) -> str:
    b = gen.BASE
    body = f"""<nav class="crumbs"><a href="{b}/">Lantern Works</a> › Docs › Watch GPU prices</nav>
<h1>Watch GPU prices</h1>
<p>Three ways to follow GPU rental price moves among tracked providers. Prices refresh daily.</p>
<h2>1. RSS</h2><p>Add <a href="{b}/gpu/changes.xml">{b}/gpu/changes.xml</a> to any feed reader, or browse <a href="{b}/gpu/changes/">/gpu/changes/</a>.</p>
<h2>2. MCP tool</h2><pre><code>uvx lantern-works-deals-mcp</code></pre>
<p>Or the hosted endpoint (no install): <code>https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=docs-watch</code>. Call <code>get_price_changes(since="YYYY-MM-DD")</code> for every move on or after a date (optional <code>gpu</code> filter); without <code>since</code> it returns the latest day's moves. <code>compare_gpu_prices(gpu="H100", include_history=true)</code> adds per-rate history.</p>
<h2>3. JSON</h2>{__import__('price_change_headline').daily_block(API.parent.parent)}<p>{feed_links(gen)}. The changes feed compares the two latest daily snapshots; history.json carries every change point since {json.loads((API / 'gpu-prices/history.json').read_text())['first_snapshot']}.</p>
<p>Full install options: <a href="{b}/install/">/install/</a>.</p>"""
    return write(gen, "docs/watch-gpu-prices", "Watch GPU prices (RSS, MCP, JSON) | Lantern Works",
                 "Follow daily GPU rental price changes via RSS, the get_price_changes MCP tool, or JSON feeds.", f"{b}/docs/watch-gpu-prices/", body, [])


def _drop_unpublished(root: Path, pattern: str, written: set[str]) -> None:
    """Remove a generated page the last run no longer emits, so a held vendor cannot leave a ranked page behind."""
    import shutil
    base = Path(root)
    for d in base.glob(pattern):
        rel = str(d.relative_to(base))
        if rel not in written and d.is_dir():
            shutil.rmtree(d)


def write_all(gen) -> list[str]:
    SPEC_PATHS.clear()
    WRITTEN_PATHS.clear()
    feeds = load_feeds()
    rates = rankable(feeds["prices"])
    quals = qualifying_families(rates, feeds["prices"])
    for fam, rows in sorted(quals.items()):
        write_gpu_page(gen, fam, rows, feeds, quals)
    from core.owner_hold import is_held
    for a, b in PAIRS:
        if is_held(a) or is_held(b):
            # Keep the URL, but do not rank a held vendor's prices.
            sa, sb = short_vendor(a), short_vendor(b)
            path = f"compare/{slug(sa)}-vs-{slug(sb)}-gpu-prices"
            held_name = a if is_held(a) else b
            esc = gen.esc
            body = (f"<h1>{esc(sa)} vs {esc(sb)} GPU prices</h1>"
                    f"<p>{esc(held_name)} is temporarily held (owner_hold) and is not counted as a live verified price. "
                    "This comparison is not ranked.</p>"
                    '<script type="application/json" id="lw-price-block">'
                    '{"schema":"lantern-works-price-block/1","mcp":"compare_gpu_prices (brief mode)","items":[],'
                    '"note":"temporarily held (owner_hold); not a live verified price"}</script>')
            write(gen, path, f"{sa} vs {sb}: temporarily held",
                  f"{held_name} is temporarily held and is not a live verified price.",
                  f"{gen.BASE}/{path}/", body, [])
            continue
        if write_pair(gen, a, b, feeds, quals) is None:
            # Do not leave a previously generated comparison showing rates that no longer qualify.
            sa, sb = short_vendor(a), short_vendor(b)
            path = f"compare/{slug(sa)}-vs-{slug(sb)}-gpu-prices"
            esc = gen.esc
            body = (f"<h1>{esc(sa)} vs {esc(sb)} GPU prices</h1>"
                    f"<p>This comparison is not shown right now: {esc(sa)} and {esc(sb)} do not currently "
                    f"share at least {MIN_SHARED} live, same-tier GPU rates among tracked providers "
                    "(or one vendor has no live ranked rates). Previously published figures are not kept on this page.</p>"
                    '<script type="application/json" id="lw-price-block">'
                    '{"schema":"lantern-works-price-block/1","mcp":"compare_gpu_prices (brief mode)","items":[],'
                    '"note":"not enough overlapping live rates to compare"}</script>')
            write(gen, path, f"{sa} vs {sb} GPU prices",
                  f"{sa} vs {sb} does not currently have enough overlapping live rates to compare.",
                  f"{gen.BASE}/{path}/", body, [])
    write_changes(gen, feeds)
    import gpu_digest_page
    gpu_digest_page.write(gen, feeds, quals)
    write_watch_doc(gen)
    written = set(WRITTEN_PATHS) or set(SPEC_PATHS)
    _drop_unpublished(Path(gen.ROOT), "gpu/*-rental-price", written)
    dup = {f"gpu/{slug(f)}-rental-price" for f in CANONICAL_OVERRIDE}
    return [p for p in SPEC_PATHS if p not in dup]


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    import generate_seo_pages as gen
    print("\n".join(write_all(gen)))
