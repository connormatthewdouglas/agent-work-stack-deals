"""/methodology/: how prices are collected, verified and held, in plain words. Every rule here is read from the
code (core/gpu.py constants, the daily refresh clock) or the feed's own `methodology` list, so it can't drift."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path
import sys as _rl_sys
_rl_sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from core import repo_links as rl  # noqa: E402
_rl_sys.path.insert(0, str(Path(__file__).resolve().parent))
from api_docs_page import snapshot_retention  # noqa: E402

PATH = "methodology"
ROOT = Path(__file__).resolve().parents[1]


def _is_manual(path: Path) -> bool:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(doc, dict) and bool(doc.get("manual_snapshot"))


def _const(name: str, src: str) -> int:
    return int(re.search(rf"^{name}\s*=\s*(\d+)", src, re.M).group(1))


# Box ops/scheduler.py runs gpu-refresh at these UTC times (same as the retired GitHub cron).
_BOX_REFRESH_CRONS = ("23 10", "47 14")  # 10:23 UTC primary, 14:47 UTC fallback


def _crons() -> list[str]:
    wf = (ROOT / ".github" / "workflows" / "gpu-refresh.yml").read_text(encoding="utf-8")
    found = re.findall(r'cron:\s*"(\d+ \d+) \* \* \*"', wf)
    return found if len(found) >= 2 else list(_BOX_REFRESH_CRONS)


def _hhmm(c: str) -> str:
    m, h = c.split()
    return f"{int(h):02d}:{int(m):02d} UTC"


def like_for_like(rates: list[dict], hours: int) -> list[dict]:
    """T34 dollar demo: same canonical_model + stated form factor + VRAM + GPUs per instance, on-demand,
    non-interruptible listed rates only (reserved/spot/marketplace never enter). Per-GPU hourly_equiv_usd;
    one (cheapest) rate per vendor; groups need >= 3 vendors. Sorted by monthly gap, largest first."""
    groups: dict = {}
    for r in rates:
        if (r.get("tier_class") != "on-demand" or r.get("interruptible") or r.get("price_status") != "listed"
                or r.get("hourly_equiv_usd") is None or r.get("form_factor") in (None, "", "not stated")):
            continue
        key = (r["canonical_model"], r["form_factor"], r["vram_gb"], r.get("gpu_count") or 1)
        best = groups.setdefault(key, {})
        if r["advertiser"] not in best or r["hourly_equiv_usd"] < best[r["advertiser"]]["hourly_equiv_usd"]:
            best[r["advertiser"]] = r
    out = []
    for (model, form, vram, n), vend in groups.items():
        if len(vend) < 3:
            continue
        s = sorted(vend.values(), key=lambda r: (r["hourly_equiv_usd"], r["advertiser"]))
        lo, hi = s[0], s[-1]
        out.append({"model": model, "form": form, "vram": vram, "gpus": n, "vendors": len(vend), "lo": lo, "hi": hi,
                    "gap_month": round((hi["hourly_equiv_usd"] - lo["hourly_equiv_usd"]) * hours)})
    return sorted(out, key=lambda x: (-x["gap_month"], x["model"]))


def _hr(v: float) -> str:
    p = f"{v:.3f}"
    return "$" + (p[:-1] if p.endswith("0") else p)


def _demo_html(base: str) -> str:
    doc = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    hours = int(doc.get("hours_per_month") or 730)
    rows = like_for_like(doc["rates"], hours)
    if not rows:
        # Keep the section even when no current 3-vendor same-spec group remains
        # (T41-12 48h hold can drop a group). Do not invent a demo from held rows.
        e = html.escape
        return f"""
  <h2 id="like-for-like">A like-for-like example, in dollars</h2>
  <p>No current like-for-like group among ranked rates: a group needs at least three on-demand, non-interruptible listed rates that share model, form factor, memory and GPUs per instance. Held last-sourced prices are not used for this demo. Computed from the <a href="{base}/api/v1/gpu-prices.json">GPU price feed</a> as of {e(doc.get("feed_updated_at", ""))}.</p>
"""
    e = html.escape

    def cell(r):
        return (f'<a href="{e(r["source_url"])}" rel="noopener">{e(r["advertiser"])}</a> {_hr(r["hourly_equiv_usd"])}/hr'
                f' (${r["hourly_equiv_usd"] * hours:,.0f}/mo)')
    trs = "".join(f'<tr><td>{e(x["model"])} {e(x["form"])} {x["vram"]} GB, {x["gpus"]}-GPU instance</td><td>{x["vendors"]}</td>'
                  f'<td>{cell(x["lo"])}</td><td>{cell(x["hi"])}</td><td><strong>${x["gap_month"]:,}/mo per GPU</strong></td></tr>'
                  for x in rows)
    t = rows[0]
    return f"""
  <h2 id="like-for-like">A like-for-like example, in dollars</h2>
  <p>The same GPU can cost very different amounts depending on the vendor. Today's largest gap between tracked providers for an identical setup ({e(t["model"])} {e(t["form"])} {t["vram"]} GB, {t["gpus"]}-GPU instance, on-demand): {cell(t["lo"])} vs {cell(t["hi"])}, about <strong>${t["gap_month"]:,} per GPU per month</strong> apart.</p>
  <p>Rows are grouped only when model, form factor, memory and GPUs per instance all match, and only pay-as-you-go (on-demand, non-interruptible) rates are compared; reserved, spot and marketplace rates are left out. Prices are per GPU-hour from each vendor's own page and exclude storage, egress and taxes; a month is {hours} hours (the feed's <code>hours_per_month</code>, an average month of 24 × 365 / 12); a 30-day month such as November is 720 hours, running around the clock. Groups need at least three vendors. Computed from the <a href="{base}/api/v1/gpu-prices.json">GPU price feed</a> as of {e(doc.get("feed_updated_at", ""))}, so it moves when prices move. "Lowest" means lowest among tracked providers, not the whole market.</p>
  <div class="tscroll"><table><thead><tr><th>Same setup</th><th>Vendors</th><th>Lowest</th><th>Highest</th><th>Gap</th></tr></thead><tbody>{trs}</tbody></table></div>
"""


def write(g) -> str:
    base = g.BASE
    src = (ROOT / "core" / "gpu.py").read_text(encoding="utf-8")
    stale, market = _const("STALE_DAYS", src), _const("MIN_MARKET_OFFERS", src)
    degraded_h = _const("DEGRADED_HOURS", (ROOT / "core" / "data_age.py").read_text(encoding="utf-8"))
    t41_src = (ROOT / "tests" / "release_gate" / "t41_staleness.py").read_text(encoding="utf-8")
    t41_warn, t41_fail = _const("FEED_WARN_H", t41_src), _const("STALE_FAIL_H", t41_src)
    manual_vendors = sorted(
        html.escape(json.loads(f.read_text(encoding="utf-8")).get("vendor") or f.stem)
        for f in (ROOT / "data" / "gpu_pricing").glob("*.json")
        if _is_manual(f)
    )
    horizon = _const("BUILD_HORIZON_MIN", (ROOT / "core" / "gpu_availability.py").read_text(encoding="utf-8"))
    crons = _crons()
    primary, fallback = _hhmm(crons[0]), _hhmm(crons[1])
    ret = snapshot_retention()
    if ret:
        miss = ret["missing"]
        miss_txt = (
            f" Days that were never collected have no file (in this build: {html.escape(', '.join(miss))})."
            if miss else " In this build every calendar day in that range has a file."
        )
        retention_p = (
            f"  <p>The published snapshot files and <code>history.json</code> include every collected day from "
            f"{html.escape(ret['first'])} through {html.escape(ret['last'])} ({html.escape(str(ret['count']))} files in this build). "
            f"There is no published retention cap or pruning step in the history builder.{miss_txt} "
            f"Delisted rates stay in <code>history.json</code> <code>series[]</code> as points with <code>status</code> "
            f"<code>removed</code> and the last known price; they are absent from later snapshot files. A rate can reappear later.</p>"
        )
    else:
        retention_p = (
            "  <p>The published snapshot archive starts 2026-10-27 and is not a file for every calendar day; "
            "the index lists the days on file. Delisted rates stay in <code>history.json</code> <code>series[]</code> "
            "as points with <code>status</code> <code>removed</code> and the last known price.</p>"
        )
    change_hist = f"""  <h2 id="change-history">Recomputing a price move</h2>
  <p>Every same-key up/down price move in <a href="{base}/api/v1/gpu-prices/history.json"><code>/api/v1/gpu-prices/history.json</code></a> already carries the old price (<code>from_hourly_usd</code>) and the new price (<code>to_hourly_usd</code>), so the move can be recomputed later: percent change is <code>(new − old) / old × 100</code>, rounded to one decimal. That history list does not include resize-only events or a family node reshuffle as a single row; since P92 it includes proven rekey events as rows with <code>event_type</code> <code>rekey</code>. The full old and new listing rows (price, provider, GPU, tier, and <code>verified_at</code>) are in the dated files at <a href="{base}/data/snapshots/index.json">/data/snapshots/YYYY-MM-DD.json</a>. The previous date is the last day listed in the index before the change's <code>date</code>, which is not always the previous calendar day. When the latest-day feed has <code>previous_key</code> (a 1:1 family reshape, <code>change_kind</code> <code>resize</code>, <code>both</code> or <code>rekey</code>), use that key for the earlier snapshot. How to pull both sides, a worked example, and the limits of the latest-day changes feed are on the <a href="{base}/api/#change-history">API</a> page.</p>
{retention_p}
"""
    body = f"""  <nav class="crumbs"><a href="{base}/">Lantern Works</a> › Methodology</nav>
  <h1>How Lantern Works collects and checks prices</h1>
  <p>This page explains, in plain words, where every price on this site comes from, how it is checked, when it is held back, and how you may reuse the data. The same rules are in the <code>methodology</code> field of the <a href="{base}/api/v1/gpu-prices.json">GPU price feed</a>.</p>

  <h2 id="placement">Customers buy data, never placement</h2>
  <p>Lantern Works sells data. Money never buys a better rank, a different price, a friendlier freshness label, or a kinder verdict. This applies to paying vendor customers and to affiliate or referral links.</p>
  <p>Rankings and order on this site come only from the price and freshness rules on this page; no vendor can pay to rank higher. Some links are referral links (labelled), and Lantern Works may earn a commission if you sign up through one, but that never changes the order of a list or the price you pay. Affiliate status is not a ranking factor.</p>
  <h3>What money does not change</h3>
  <ul>
    <li>Ranking or sort order on the site, in the JSON feeds, or in MCP results.</li>
    <li>The price we show. Every price comes from the vendor's public page or API, with a source link and a check time.</li>
    <li>Freshness labels (<code>verified_at</code>, <code>checked_at</code>, held, stale, unpriced).</li>
    <li>Verdicts, including "cheapest," holds, mismatches, and <a href="{base}/receipts/">Receipts</a> (MCP server test reports — separate from GPU quote verification receipts).</li>
  </ul>
  <h3>What is allowed</h3>
  <ul>
    <li>Buying data from us. Paying does not get you different prices, a faster refresh, or a better rank.</li>
    <li>Labelled affiliate or referral links, with a non-affiliate URL alongside where we have one. See our <a href="{base}/disclosure/">affiliate disclosure</a>.</li>
    <li>If we offer a "Tracked on Lantern Works" badge for listed vendors to place on their own site, it will link to their public Lantern Works page and will not be sold as a ranking or quality mark.</li>
  </ul>
  <h3>What is not allowed</h3>
  <ul>
    <li>Paying to rank higher, appear first, or be default-selected.</li>
    <li>Paying to change, delay, or hide a price, a freshness label, a hold, or a verdict.</li>
    <li>Paying to add or remove a competitor, or to change how a competitor is labelled.</li>
    <li>Paid sponsorships or advertisements of any kind. These are not offered for now.</li>
    <li>Unlabelled paid mentions.</li>
    <li>Fresher data, different prices, or a different methodology for paying vendors than for everyone else.</li>
    <li>A paid "verified" badge that implies a better rank or a better price. The site's existing "verified" / "unverified" marks are about whether we have a <code>verified_at</code> on an offer, not about payment. Public/non-affiliate badges mark free tiers and vendor-published coupons only.</li>
  </ul>
  <p>Rankings follow the published methodology on this page. Every price is copied from the vendor's own page or API, with a source link and a check time; money never sets or changes a price. Paying is not an input to ranking, freshness, or verdicts.</p>

  <h2 id="collected">How prices are collected</h2>
  <ul>
    <li>Every price comes from the vendor's own public pricing page or API. Each rate keeps a link to that page (<code>source_url</code>) and the exact text found there (<code>evidence.quote</code>).</li>
    <li>A scheduled job re-reads every source page once a day. It respects each site's robots.txt and waits between requests.</li>
    <li>Prices are never guessed. If there is no single verified price, the price is left empty and a short label describes the pricing model instead.</li>
    <li>All GPU prices are per GPU. A multi-GPU server's price is divided by its number of GPUs; the whole-server price is kept alongside.</li>
    <li>For marketplaces where hosts set their own prices, the listed price is the median offer, shown with the lowest offer and the number of offers.</li>
    <li>Cost estimates leave out storage, data transfer (egress), extra CPU and taxes. Each vendor's published terms for these, or "not published", are listed with their source.</li>
  </ul>

  <h2 id="verified">How prices are verified</h2>
  <ul>
    <li>A price is updated only when the job actually read it from the vendor's page or API. <code>verified_at</code> is when the price was last read successfully; <code>checked_at</code> is the last attempt.</li>
    <li>A few vendors block automated checks. Their rows are manual snapshots: <code>snapshot_at</code> says when they were captured, and they are held automatically after <code>hold_after</code> unless checked again.</li>
    <li>Before any change goes live, the site's tests must pass. A separate daily check confirms that every source page is reachable and still shows the quoted price.</li>
    <li>Ranking is by estimated cost for the requested use. Whether a link is a referral link is never a ranking factor; referral links are labeled.</li>
  </ul>

  <h2 id="held">When prices are held</h2>
  <p>A held price is still listed with its reason, but it is never ranked or called the cheapest.</p>
  <ul>
    <li><strong>Not re-verified for {degraded_h} hours (daily and batch prices):</strong> the rate is held until a fresh check succeeds. Manual-snapshot vendors are the exception and are held after {stale} days. See <a href="#age-rules">Three different age rules</a> below.</li>
    <li><strong>Thin marketplace:</strong> a marketplace rate with fewer than {market} available offers is held, because a handful of listings is not a reliable price.</li>
    <li><strong>Stale vendor page:</strong> if a vendor's published prices are out of date, all of that vendor's rates are held.</li>
  </ul>

  <h3 id="age-rules">Three different age rules</h3>
  <p>Three separate checks look at age, and they use different limits because they answer different questions: whether a price can be ranked when the feed is built, how a tool orders prices when you ask, and whether a release is fresh enough to ship.</p>
  <ul>
    <li><strong>Build-time hold (which prices are ranked in the feed).</strong> When the feed is built, a daily-refresh or batch price (<code>price_check</code> <code>daily</code> or <code>batch</code>) whose price is older than {degraded_h} hours is moved to <code>held_stale</code> and never ranked. Age is measured from the row's <code>verified_at</code> (or <code>checked_at</code> if missing), against the build time. Manual snapshots are the exception: a vendor file marked <code>manual_snapshot</code> keeps its prices for {stale} days ({stale * 24} hours) after <code>verified_at</code>, because those prices are captured by hand or by a separate collector rather than the daily page refresh. In this build the manual-snapshot vendors are {', '.join(manual_vendors)}. Their rows carry <code>price_check</code> <code>manual snapshot</code>, <code>snapshot_at</code> and <code>hold_after</code>.</li>
    <li><strong>Read-time ordering (how tools rank prices when you ask).</strong> The published file does not change between builds, so a price can pass {degraded_h} hours after publication. When a tool such as <code>compare_gpu_prices</code> ranks results, each row gets <code>data_age_hours</code>, <code>degraded</code> (older than {degraded_h} hours) and <code>stale</code> (older than {stale * 24} hours), measured on the reader's clock. A degraded row is still shown and flagged, but it is never ranked first while a fresh matching row exists. If every matching row is degraded, the top row is a degraded price: the result sets <code>stale_fallback</code> to <code>true</code> and the summary says it is not a current price. By default a price older than {stale * 24} hours is not ranked or named cheapest; it is listed in <code>stale_prices</code>, and if every match is that old, no current cheapest is named. This read-time rule orders results; it does not remove rows from the published feed.</li>
    <li><strong>Release-gate check (whether a build may ship).</strong> The T41 release gate checks the age of the built feed's own <code>feed_updated_at</code>, not each row. By default it checks the feed in the local checkout. A feed older than {t41_warn} hours gives a warning, and a feed older than {t41_fail} hours ({stale} days) fails the gate. A warning does not hold or remove any price; it only flags that the whole feed has not been rebuilt recently.</li>
  </ul>
  <p>So a price can be ranked in the feed, ranked lower by a tool a day later, and still be part of a feed that passes the release gate with a warning. The limits differ on purpose: the build hold decides what is published as current, the read-time rule decides what leads an answer, and the release gate decides whether the feed as a whole is too old to ship.</p>

  <h2 id="stock-expiry">When a stock claim expires</h2>
  <p>A published in-stock or sold-out claim is still valid at the exact instant in <code>availability_expires_at</code> (UTC). It is treated as unknown only after that instant: not in stock, and not sold out. The clock is UTC. There is no grace period and no clock-skew tolerance. Static pages and feeds drop a claim that would expire within {horizon} minutes so the published file does not outlive it; tools that read the feed still have to apply the expiry time themselves. The same <a href="{base}/api/#availability-expiry">rule is documented on the API page</a>.</p>
  <p>How old a price is (<code>data_age_hours</code>) is measured from that row's own last price verification (<code>verified_at</code>, or <code>checked_at</code> if <code>verified_at</code> is missing), not from when the feed file was written.</p>

  <h2 id="stock-row-status">How stock status is shown on price tables</h2>
  <p>On GPU price tables, each vendor row is one of four states taken from the feed's existing availability fields (never invented):</p>
  <ul>
    <li><strong>Listed and fresh:</strong> a current in-stock or out-of-stock reading, still inside the freshness window.</li>
    <li><strong>Read, nothing published:</strong> we read the vendor page (see the last-read date on the row) and it published no stock signal (<code>in_stock</code> is null and a stock <code>checked_at</code> or <code>stock_read_at</code> is present). The last-read date is that check timestamp, not a claim that the read is current. RunC.AI is an example: the public page has no stock signal and no no-signup availability API. A vendor-labelled static page label with unknown availability is this state, not “listed and fresh”. This is not a sold-out claim, and it is not a stale prior reading.</li>
    <li><strong>Stale:</strong> the last good stock reading is older than the freshness window (<code>availability_stale</code>, or a status of “unknown (stale availability…)”). Static pages leave out claims within {horizon} minutes of expiry (collector cadence plus deploy); that cutoff is only for static output, not a consumer-side grace.</li>
    <li><strong>Never read:</strong> no stock check timestamp is on the row. This is not the same as stale, and not a claim that the vendor is sold out.</li>
  </ul>
  <p>These states are shown with a text badge (and an accessible name) plus row styling — a hatched background for “read, nothing published”, a dotted edge for stale, and a muted row for never read — not colour alone. Each table has a legend. Sort order is unchanged.</p>

  <h2 id="reserved">Why reserved rates are not "cheapest"</h2>
  <p>Some vendors publish lower prices that need a reservation, a contract or a minimum term. Those prices are real, so they are shown, but they are not comparable with pay-as-you-go rates you can start and stop at any time. They are always listed separately, after every pay-as-you-go rate, and are never counted when this site calls a rate the cheapest among tracked providers.</p>

{_demo_html(base)}
  <h2 id="cadence">Update schedule</h2>
  <ul>
    <li>GPU prices are refreshed once a day. The job is scheduled for {primary}, with a backup run at {fallback} that only runs if the first one did not.</li>
    <li>Scheduled runs can start late. If the last refresh is more than a day old, an automatic check flags it.</li>
    <li>Each refresh is saved as a daily snapshot. The dated files are published at <a href="{base}/data/snapshots/index.json">/data/snapshots/YYYY-MM-DD.json</a> (the <a href="{base}/data/snapshots/index.json">index</a> lists the days on file; the series starts 2026-10-27 and is not a file for every calendar day). What changed between snapshots is published at <a href="{base}/api/v1/gpu-price-changes.json">/api/v1/gpu-price-changes.json</a> (<a href="{base}/gpu/changes/">changes page</a>) and the full history at <a href="{base}/api/v1/gpu-prices/history.json">/api/v1/gpu-prices/history.json</a>.</li>
    <li>The deal feed shows when it was last updated (<code>updated_at</code>), and every deal shows when it was last verified (<code>verified_at</code>).</li>
  </ul>
{change_hist}
  <h2 id="license">License</h2>
  <p>The price and deal data (the JSON feeds under <code>/api/v1/</code>, <code>deals.json</code>, the dated daily snapshots at <code>/data/snapshots/</code>, the price history and the tables on this site) are licensed under <a href="https://creativecommons.org/licenses/by/4.0/" rel="license noopener">Creative Commons Attribution 4.0 (CC BY 4.0)</a>; see <a href="{rl.file_url('LICENSE-DATA')}" rel="noopener">LICENSE-DATA</a>. You may copy, share and adapt the data, including commercially, as long as you credit <strong>Lantern Works</strong> and link to <a href="{base}/">{html.escape(base.replace("https://", ""))}</a>, for example: &ldquo;GPU price data: Lantern Works, CC BY 4.0&rdquo;. Each JSON feed carries the same terms in its <code>license</code> field.</p>
  <p>The code (this site's generators and the MCP server package) is released under the <a href="{rl.file_url('LICENSE')}" rel="license noopener">MIT License</a>. Prices change; always confirm on the vendor's page before spending.</p>
  <p>Report a wrong price: <a href="{base}/report-price/">/report-price/</a> ({rl.issue_form_html(' rel="noopener"')}agents see <a href="{rl.file_url('docs/REPORT-WRONG-PRICE.md')}" rel="noopener">docs/REPORT-WRONG-PRICE.md</a>).</p>

  <p class="meta">More: <a href="{base}/for-agents/">For agents</a> (feed schema) · <a href="{base}/install/">Install the MCP server</a> · <a href="{base}/embed/">Embed a price badge</a> · <a href="{base}/hidden-costs/">Hidden costs</a>{rl.sep_root_link('Source code')}</p>
"""
    out = Path(g.ROOT) / PATH / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(g.page_shell("Methodology: how Lantern Works collects, verifies and holds prices",
                                "Where Lantern Works prices come from, how they are refreshed regularly, with each price's age shown, when they are held, why reserved rates are not ranked cheapest, and the license (CC BY 4.0 data, MIT code).",
                                f"{base}/{PATH}/", body), encoding="utf-8")
    return PATH
