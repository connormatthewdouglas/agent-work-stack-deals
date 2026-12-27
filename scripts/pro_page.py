"""/pro/: Lantern Pro ($19/mo) landing page.

Offer scope (Dec 26 decision): $19/mo Lantern Pro (immediate personalized
compute assessment, ongoing price and stock-drop alerts where vendors report stock,
weekly Stay / Switch / Wait / Verify first compute brief). Team ($99-$149/mo) is
listed only as coming later / on request. No checkout: online payment is not live,
so the only call to action is an email request for a free sample assessment or
early access, sent to the Lantern Works contact address published in README.md.

Stock coverage numbers are computed from api/v1/gpu-prices.json at generation time
so the caveat stays true as the feed changes.
"""
from __future__ import annotations

import json
from pathlib import Path

PATH = "pro"
ROOT = Path(__file__).resolve().parents[1]
CONTACT = "lanternworks@agentmail.to"  # published Lantern Works contact (README.md "Contact")
MAILTO = f"mailto:{CONTACT}?subject=Lantern%20Pro%20sample%20assessment"
KNOWN_STOCK = ("available when checked", "out of stock when checked")


def stock_coverage(feed: dict) -> tuple[int, int, list[str]]:
    """(rows with a current known stock reading, ranked rows, providers with such rows)."""
    rates = feed.get("rates") or []
    known = [r for r in rates if (r.get("availability") or {}).get("status") in KNOWN_STOCK]
    providers = sorted({str(r.get("advertiser") or "") for r in known} - {""})
    return len(known), len(rates), providers


def _join(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def write(g) -> str:
    base = g.BASE
    esc = g.esc
    feed = json.loads((Path(g.ROOT) / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    known, total, providers = stock_coverage(feed)
    if total and providers:
        stock_line = (f"In the current feed, {known} of {total} ranked rates have a current known stock reading, "
                      f"across {len(providers)} providers ({esc(_join(providers))}). For the other rows, stock is "
                      "unknown, unreported or from an expired check; unknown does not mean in stock or sold out.")
    else:
        stock_line = ("Most providers in the price feed publish no stock data; where stock is unknown, "
                      "that does not mean in stock or sold out.")
    cta = (f'<p class="pro-cta"><a class="btn" href="{MAILTO}"><strong>Request a free sample compute assessment '
           f'or early access</strong></a></p>\n  <p>Or email <a href="{MAILTO}">{CONTACT}</a> with the subject '
           '"Lantern Pro sample assessment". Tell us your workload, GPU family, hours per month and current provider if you like.</p>')
    body = f"""  <nav class="crumbs"><a href="{base}/">Lantern Works</a> › Lantern Pro</nav>
  <h1>Lantern Pro: $19/mo</h1>
  <p>A personalized compute check for individual builders, founders and ML engineers: see how your current GPU spend compares with verified live market rates, get alerted when prices or stock change, and get a weekly brief that says whether to stay, switch, wait or verify first.</p>
  {cta}
  <p class="meta"><small>Online checkout is not open yet. Early access is arranged by email; nothing is charged from this page.</small></p>

  <h2 id="included">What Lantern Pro includes</h2>
  <ul>
    <li><strong>Immediate personalized compute assessment on signup.</strong> Your workload, GPU family, hours per month and current spend, compared with verified live market rates from the <a href="{base}/gpu/">Lantern Works GPU price feed</a>.</li>
    <li><strong>Ongoing price and stock-drop alerts.</strong> Price-drop alerts on the rates you follow, and stock-drop alerts only where vendors report stock. Many providers publish no stock data, so stock alerts are not available for every rate.</li>
    <li><strong>Weekly Stay / Switch / Wait / Verify first compute brief.</strong> Backed by the Lantern Works live feed and its verification history: <strong>Stay</strong> (your current option is still competitive), <strong>Switch</strong> (a comparable option is clearly cheaper and looks obtainable), <strong>Wait</strong> (prices are falling or a cheaper interruptible option fits), <strong>Verify first</strong> (stock, billing or extra costs are not confirmed, so check before acting).</li>
  </ul>

  <h2 id="sample">What a weekly brief looks like</h2>
  <p>Each brief uses the same template as the sample assessment: your current provider, GPU, GPU count, tier and monthly hours, with price moves for your GPUs over the last 7 days, comparable alternatives in the same tier, 7-day stock and reliability where providers publish it, and billing, egress and storage notes where verified. Switching costs and your workload requirements are taken into account before any Switch call.</p>
  <p>On-demand, spot/interruptible and community/marketplace prices are kept separate and never mixed. Prices are USD per GPU-hour, compute only: storage, egress, extra vCPU/RAM and taxes are excluded unless stated. "Cheapest" means cheapest among tracked providers, not the whole market.</p>
  <p><strong>Stock caveat.</strong> {stock_line}</p>

  <h2 id="team">Teams</h2>
  <p>Lantern Pro Team ($99–$149/mo) is <strong>coming later / on request</strong>. It is not available to buy today; mention it in your email if you are interested.</p>

  <h2 id="request">Request a free sample or early access</h2>
  {cta}

  <p class="meta">Some provider links on Lantern Works are referral links; referral status never affects ranking. <a href="{base}/disclosure/">Affiliate disclosure</a> · <a href="{base}/methodology/">How prices are checked</a> · Price data is licensed <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>. Prices and stock change; check the provider's own page before renting.</p>
"""
    out = Path(g.ROOT) / PATH / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    title = "Lantern Pro ($19/mo): compute checks and alerts"
    desc = ("Lantern Pro, $19/mo: a personalized compute assessment on signup, price and stock-drop alerts "
            "where vendors report stock, and a weekly Stay / Switch / Wait / Verify first compute brief.")
    out.write_text(g.page_shell(title, desc, f"{base}/{PATH}/", body), encoding="utf-8")
    return PATH
