"""GPU cost calculator page (/tools/gpu-cost-calculator/) + machine-readable /api/v1/gpu-prices.json.

Static and client-side. Rates come only from verified pricing notes in the public feed (core/gpu.py).
"""
from __future__ import annotations

import json
import sys
from datetime import timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from core.gpu import HOURS_PER_MONTH, HOURS_PER_MONTH_NOTE, PRICE_SCOPE, build_rates  # noqa: E402
from core.availability_rate import RATE_FOOTNOTE  # noqa: E402
from core.data_age import CURRENT_MAX_HOURS as CURRENT_MAX_H  # noqa: E402
from core.stack import MAX_GPU_HOURS_MONTH  # noqa: E402
from core.gpu_availability import AVAIL_MAX_AGE_H  # noqa: E402
from core import data_license as _dl  # noqa: E402
from core.data_license import DATA_LICENSE  # noqa: E402

PAGE_PATH = "tools/gpu-cost-calculator"
API_PATH = ROOT / "api" / "v1" / "gpu-prices.json"
HISTORY_PATH = ROOT / "api" / "v1" / "gpu-prices" / "history.json"


_WM = Path(__file__).resolve().parents[1] / "data" / "gpu_availability" / "wider_meta.json"


def write_history(gen) -> dict:
    """/api/v1/gpu-prices/history.json from the committed daily snapshots (data/gpu_pricing/snapshots/)."""
    from core import gpu_history
    hist = gpu_history.build_history(gpu_history.load_snapshots())
    hist["source"] = f"{gen.BASE}/api/v1/gpu-prices.json"
    from core.history_build import apply_build_stamp
    apply_build_stamp(hist, HISTORY_PATH)  # P101: reads the previously published file before it is replaced
    gen.assert_public_clean(hist)
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(json.dumps(hist, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return hist


from core.deals import apply_utc_z, deal_catalog_updated_at, latest_checked_at  # noqa: E402
from core.last_known_stock import FEED_KEYS as _LAST_KNOWN_KEYS  # noqa: E402
from core.check_receipt import FEED_KEYS as _CHECK_RECEIPT_KEYS, PRICE_FEED_KEYS as _PRICE_CHECK_KEYS  # noqa: E402
from core.check_receipt import strip_raw_collector_fields  # noqa: E402  P95 B1
from core.stock_read_state import apply_to_feed  # noqa: E402
from core.gpu_availability import now_utc  # noqa: E402


def _build_clock_iso() -> str:
    """Generate clock as UTC Z, the same pin pages-match applies to feed_updated_at."""
    return now_utc().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _held_paragraph(esc, held: list[dict]) -> str:
    """Owner holds are temporarily held. Not-yet-effective rows get their own note. Other holds stay the stale/thin list."""
    owner, pending, rest, seen = [], [], [], set()
    for h in held or []:
        reason = h.get("reason") or ""
        if reason == "owner_hold":
            if h.get("vendor") not in seen:
                seen.add(h.get("vendor"))
                owner.append(h)
        elif reason.startswith("not yet in effect:"):
            pending.append(h)
        else:
            rest.append(h)
    bits = []
    if owner:
        links = ", ".join(f'<a href="{esc(h["source_url"])}" rel="noopener">{esc(h["vendor"])}</a>' for h in owner)
        bits.append(f"Temporarily held, not a live verified price (never ranked): {links}.")
    if pending:
        # Visible note: public-list prices that the vendor has dated in the future.
        links = ", ".join(
            f'<a href="{esc(h["source_url"])}" rel="noopener">{esc(h["vendor"])}</a> ({esc(h["reason"])})'
            for h in pending
        )
        bits.append(f"Listed on the vendor's public page but not yet in effect (never ranked as a current price): {links}.")
    stale = ", ".join(f'<a href="{esc(h["source_url"])}" rel="noopener">{esc(h["vendor"])}</a> (vendor page last updated {esc(h.get("page_last_updated") or "not stated")})' for h in rest)
    bits.append(f"Held out as stale (published prices not current, never ranked): {stale or 'none'}.")
    return " ".join(bits)


def build_payload(gen, deals: list[dict], feed_updated: str) -> dict:
    data = build_rates(deals)
    if data["problems"]:  # invalid pricing records fail the build instead of silently dropping rates
        raise SystemExit("gpu pricing records invalid:\n  " + "\n  ".join(data["problems"]))
    try:  # availability has its own stamp; it must not move feed_updated_at
        _av = json.loads((Path(gen.ROOT) / "data" / "gpu_availability" / "latest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _av = {}
    # Ranked rows only. Held vendors are not a live verification, so they cannot bump the price stamp.
    price_stamp = latest_checked_at([feed_updated] + [r.get("verified_at") for r in data["rates"]])
    payload = {
        "schema": "lantern-works-gpu-prices/1",
        "license": DATA_LICENSE,
        "report_issue": _dl.REPORT_ISSUE,
        "source_feed": f"{gen.BASE}/api/v1/deals.json",
        # Newest ranked verified_at (or the deal feed time). Not wall-clock, not availability_collected_at, not a held row.
        "feed_updated_at": price_stamp,
        "generation_id": _av.get("generation_id"),
        # Scout wider-GPU batch (scripts/import_scout_wider.py): its own generation, carried alongside the availability one
        "wider_generation_id": (json.loads(_WM.read_text()) if _WM.is_file() else {}).get("wider_generation_id"),
        "availability_collected_at": _av.get("collected_at"),
        "prices_verified_through": latest_checked_at(r.get("verified_at") for r in data["rates"]),
        "deal_feed_updated_at": deal_catalog_updated_at(gen.ROOT) or feed_updated,
        "hours_per_month": HOURS_PER_MONTH,
        "ranking": "Ascending estimated monthly cost for the requested usage. Affiliate status is not a ranking factor.",
        "methodology": [
            "quote_currency is the currency of the vendor's quote (USD for every tracked vendor); fx_date is the FX rate date when a quote was converted to USD (null: no conversion); last_verified is when the price was last confirmed on the vendor page. referral_url/referral_label appear only on vendors with a disclosed referral link and never affect ranking.",
            "Rates come from structured per-vendor pricing records (data/gpu_pricing/<vendor>.json in the repo); each rate has source_url and checked_at, and 'basis' is a summary of the vendor's price line, not a verbatim quote; evidence.quote is the verbatim text found on the source page (or API) at checked_at.",
            "price_check 'manual snapshot' rows (e.g. Clore.ai, whose API blocks the daily job) are not re-checked on the regular cadence: snapshot_at is when they were captured and hold_after is when they are automatically held unless re-checked. price_check 'rotating snapshot' rows (Spheron RTX 5090) are re-read daily, but the vendor rotates the row text, so the quote is the span seen at checked_at. For marketplace rows (Vast.ai, Clore.ai) evidence.quote summarises API fields rather than page text.",
            "A daily job re-reads every source_url (robots.txt respected) and updates a price only where it parsed it from the vendor's own page or API; verified_at is when the price was last parsed, checked_at the last attempt. A rate not re-verified for 7 days is held (held_stale) and never ranked. Price history: /api/v1/gpu-prices/history.json.",
            "billing_unit is per-second, hourly or monthly; price_usd/unit give the hourly (unit 'hour') or flat monthly price; per-second prices are also in price_per_second_usd. interruptible=true means the vendor may preempt the job.",
            "Hourly rates bill while running; monthly rates are flat dedicated servers (ceil(hours/730) servers per GPU).",
            "Vendors with stale published prices (vendor-level `stale`) are listed in held_stale and never ranked. An owner_hold entry is temporarily held: the data file is unchanged, and the price is not a live verified rate. price_effective_at (additive) is the vendor's own stated instant when a listed public price takes effect; until that instant the row is in held_stale and is never ranked as a current price; after it, the field stays on the rate as an annotation. price_status 'marketplace' rates are variable host prices: price_usd is the median per-GPU offer, with lowest_offer_usd and offer_count. min_gpus > 1 means the instance is only sold with that many GPUs; estimates charge at least that many.",
            "effective_at (additive) is when the vendor started charging the current price, separate from last_verified: effective_at_basis 'vendor_stated' = the vendor's own date (price_effective_at); 'first_observed' = verified_at of the first daily snapshot showing the current price after a different one (an upper bound); null when real data cannot date it. min_bill_usd_per_hour = min_gpus x hourly_equiv_usd (min_bill_basis hourly_rate, per_second_rate, or monthly_equivalent for flat monthly servers); null when an input is missing. Neither affects ranking.",
            "All prices are per GPU. Multi-GPU servers (gpu_count > 1) are divided by gpu_count; server_price_usd / server_hourly_usd give the whole-server price. Each rate's evidence {source_url, quote, checked_at} is the last live check of the vendor page.",
            "Totals exclude storage, egress, extra vCPU and taxes; each vendor's published egress/storage/interruption terms (or \"not published\") are in vendors[].extras with source_url. Confirm on the vendor page before spending.",
            _dl.REPORT_ISSUE_NOTE,
        ],
        "rates": data["rates"],
        "vendors": data["vendors"],
        "free_credits": data["free_credits"],
        "unpriced": data["unpriced"],
        "held_stale": data["held_stale"],
        "price_scope": PRICE_SCOPE,
    }
    from core.availability_rate import overlay_published_rates, window_summary
    from core.ids import content_build_id
    payload["rates"] = overlay_published_rates(payload["rates"], API_PATH)
    # P61 (additive): file-level window counts and a content digest; generation_id is unchanged.
    apply_utc_z(payload)
    # P82: bake stock_read_state / outcome at the payload stamp (re-applied after finalize).
    apply_to_feed(payload)
    from core.provider_outage import apply_to_feed as apply_provider_outages
    apply_provider_outages(payload)  # P91: after P82/P87 row fields exist
    from core.offer_identity import feed_lag_fields
    payload.update(feed_lag_fields(payload))  # P89: after the finalized stamp
    from core.reader_clock_age import STATIC_KEY, static_doc
    payload[STATIC_KEY] = static_doc()  # P93: constant how-to-compute text; no read-time age in the file
    payload["availability_window_summary"] = window_summary(payload["rates"])
    # P95 B1: no strip here. write() finalizes the stamp and re-bakes the receipts (apply_to_feed, provider outages)
    # on this payload, and that re-bake still needs the private collector inputs. write() strips before publishing.
    payload["content_build_id"] = content_build_id(payload["rates"])
    gen.assert_public_clean(payload)
    return payload


_STOCK_READ_FEED_KEYS = (
    "stock_read_state",
    "stock_read_outcome",
    "stock_read_outcome_reason",
    "stock_read_state_as_of",
) + tuple(_LAST_KNOWN_KEYS) + tuple(_CHECK_RECEIPT_KEYS) + tuple(_PRICE_CHECK_KEYS) + ("provider_outage_ref",)  # P87, P95, P91


def _without_stock_read_fields(value):
    """Drop P82 fields derived at feed_updated_at so they cannot move the stamp."""
    if isinstance(value, list):
        return [_without_stock_read_fields(v) for v in value]
    if isinstance(value, dict):
        out = {k: _without_stock_read_fields(v) for k, v in value.items() if k not in _STOCK_READ_FEED_KEYS}
        return out
    return value


def _prices_unchanged(prev: dict, payload: dict) -> bool:
    """True when ranked rates and holds are the same. A regen then keeps feed_updated_at.

    Timestamps are compared after UTC-Z normalization so a format-only rewrite (+00:00 -> Z)
    is not treated as a price change and does not advance the stamp.
    P82 stock_read_* fields are derived from those rows at the stamp and are ignored here.
    """
    import copy
    return all(
        apply_utc_z(_without_stock_read_fields(copy.deepcopy(prev.get(k))))
        == apply_utc_z(_without_stock_read_fields(copy.deepcopy(payload.get(k))))
        for k in ("rates", "held_stale", "vendors", "unpriced")
    )


def _finalize_feed_updated_at(payload: dict, prev: dict | None, clock: str, rows_at=None) -> None:
    """Keep feed_updated_at a clock that reproduces the published rows.

    price_stamp (newest ranked verified_at) must not move for an availability-only
    collected_at. But when published rows change — including an availability stale
    flip — the stamp must advance to at least the generate clock (LW_AVAIL_NOW).
    The 2026-11-16 Lium collector wrote 07:15:31Z (Lium checked_at) while generate
    ran ~07:16:26Z and flipped Vast A100 stale at the 25-minute horizon; pages-match
    pins LW_AVAIL_NOW to feed_updated_at, so the committed rows did not match.

    When rows look unchanged, still advance if the kept stamp would not reproduce
    them (the inconsistent file already on disk).
    """
    price_stamp = payload.get("feed_updated_at")
    if isinstance(prev, dict) and _prices_unchanged(prev, payload) and prev.get("feed_updated_at"):
        stamp = prev["feed_updated_at"]
        reproducible = True
        if rows_at is not None and stamp != clock:
            reproducible = _prices_unchanged(rows_at(stamp), payload)
        if reproducible:
            payload["feed_updated_at"] = stamp
            if prev.get("prices_verified_through"):
                payload["prices_verified_through"] = prev["prices_verified_through"]
            return
    # Rows changed, or the previous stamp would not produce these rows.
    payload["feed_updated_at"] = latest_checked_at([price_stamp, clock]) or clock


def write(gen, deals: list[dict], feed_updated: str) -> str:
    payload = build_payload(gen, deals, feed_updated)
    prev = None  # P114: previously published feed, when there is one
    if API_PATH.is_file():
        try:
            prev = json.loads(API_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prev = None
        if isinstance(prev, dict):
            def _rows_at(stamp: str):
                import os
                saved = os.environ.get("LW_AVAIL_NOW")
                try:
                    os.environ["LW_AVAIL_NOW"] = stamp
                    return build_payload(gen, deals, feed_updated)
                finally:
                    if saved is None:
                        os.environ.pop("LW_AVAIL_NOW", None)
                    else:
                        os.environ["LW_AVAIL_NOW"] = saved
            _finalize_feed_updated_at(payload, prev, _build_clock_iso(), rows_at=_rows_at)
            apply_utc_z(payload)
            apply_to_feed(payload)
            from core.provider_outage import apply_to_feed as apply_provider_outages
            apply_provider_outages(payload)
            from core.offer_identity import feed_lag_fields
            payload.update(feed_lag_fields(payload))
            from core.reader_clock_age import STATIC_KEY, static_doc
            payload[STATIC_KEY] = static_doc()  # P93
    # P95 B1: after every receipt (rates and provider_outages) is computed, and before anything is written, remove the
    # raw collector receipt fields and the private inputs key, then recompute content_build_id on the public payload.
    strip_raw_collector_fields(payload)
    from core.ids import content_build_id
    payload["content_build_id"] = content_build_id(payload["rates"])
    # P114: advance the cleared provider-outage history (data/provider_outage_history.json) from the previously
    # published feed to this one, and publish provider_outage_history. Display only; active outage arrays unchanged.
    from core.outage_history import attach_to_feed as attach_outage_history
    attach_outage_history(payload, prev if isinstance(prev, dict) else None)
    write_history(gen)
    API_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    esc = gen.esc
    data_js = json.dumps(payload["rates"], ensure_ascii=False).replace("</", "<\\/")
    vendors_js = json.dumps(
        {v["vendor"]: {"billing_granularity": v.get("billing_granularity")} for v in payload["vendors"]},
        ensure_ascii=False,
    ).replace("</", "<\\/")
    credits_js = json.dumps(
        [{"advertiser": c["advertiser"], "unit": c.get("unit") or "", "url": f"{gen.BASE}/deals/{gen.slug_for(c['deal_id'])}/"}
         for c in payload["free_credits"]],
        ensure_ascii=False,
    ).replace("</", "<\\/")
    from core.gpu import FAMILIES
    gpus = sorted({r["gpu"] for r in payload["rates"]} | {f for f in FAMILIES.values() if any(r["gpu"].startswith(f + " ") for r in payload["rates"])})
    opts = "".join(f'<option value="{esc(g)}">{esc(g)}</option>' for g in gpus)
    # Opt-in tiers present in the feed, after on-demand (the MCP compare_gpu_prices default).
    tier_labels = {
        "on-demand": "On-demand",
        "interruptible": "Spot / interruptible (the vendor may preempt the job)",
        "marketplace": "Marketplace (variable host prices)",
        "community": "Community-hosted",
        "reserved": "Reserved / term commitment",
        "dedicated-monthly": "Dedicated monthly",
    }
    tier_order = ("on-demand", "interruptible", "marketplace", "community", "reserved", "dedicated-monthly")
    present = {r.get("tier_class") for r in payload["rates"]} | {"on-demand"}
    tier_opts = "".join(
        f'<option value="{esc(tc)}"{ " selected" if tc == "on-demand" else ""}>{esc(tier_labels.get(tc, tc))}</option>'
        for tc in tier_order if tc in present
    )
    unpriced = ", ".join(f'<a href="{gen.BASE}/deals/{gen.slug_for(u["deal_id"])}/">{esc(u["advertiser"])}</a>'
                         for u in payload["unpriced"]) or "none"
    credits = "".join(f'<li><a href="{gen.BASE}/deals/{gen.slug_for(c["deal_id"])}/">{esc(c["advertiser"])}</a>: {esc(c["unit"] or "")}</li>'
                      for c in payload["free_credits"])
    api = f"{gen.BASE}/api/v1/gpu-prices.json"
    body = f"""  <nav class="crumbs"><a href="{gen.BASE}/">Lantern Works</a> › <a href="{gen.BASE}/categories/gpu-compute/">GPU &amp; compute</a> › GPU cost calculator</nav>
  <h1>GPU cost calculator</h1>
  <p>Estimate monthly GPU cost from prices published by vendors in the Lantern Works feed. Choose a GPU model and enter workload hours and GPU count to see a comparable quote; nothing is named until those are set. The default price tier is on-demand, the same default as the MCP <code>compare_gpu_prices</code> tool. Spot/interruptible rates (the vendor may preempt the job) and marketplace rates are opt-in and labelled. Every row shows how its cost was calculated and the vendor quote it came from. Results are sorted by your estimated cost, cheapest among tracked providers first (vendors we don't track may cost less). The named rate is a single-GPU instance; serverless and multi-GPU minimum rows stay in the table and are not named. Referral links don't change the order.</p>
  <form id="calc" onsubmit="return false" aria-label="GPU cost inputs">
    <label>GPU hours per month <input id="hours" type="number" min="0.01" max="{MAX_GPU_HOURS_MONTH}" step="1" value="" placeholder="e.g. 100" inputmode="numeric"></label> <small>A full average month is {HOURS_PER_MONTH} hours ({HOURS_PER_MONTH_NOTE}). Enter 720 for a 30-day month such as November.</small>
    <label>GPUs <input id="gpus" type="number" min="1" max="64" step="1" value="" placeholder="e.g. 1" inputmode="numeric"></label>
    <label>GPU model <select id="gpu"><option value="">Select a GPU</option>{opts}</select></label>
    <label>Min VRAM (GB) <select id="vram"><option value="">Any</option><option>24</option><option>48</option><option>80</option></select></label>
    <label>Price tier <select id="tier" aria-label="Price tier">{tier_opts}</select></label>
    <label><input id="flat" type="checkbox" checked> Include flat monthly servers</label>
  </form>
  <p><span id="summary" aria-live="polite"></span> <a id="permalink" href="?">Link to this estimate</a></p>
  <section id="quote" class="callout" hidden></section>
  <div class="tscroll"><table class="howto" id="results"><thead><tr><th>Est. / month (for the hours you enter; {HOURS_PER_MONTH} h average month, November = 720 h)</th><th>GPU</th><th>Vendor</th><th>Billing</th><th>Calculation</th><th>Vendor quote (verified)</th><th>Link</th></tr></thead><tbody></tbody></table></div>
  <noscript><p>The calculator needs JavaScript. The same data is at <a href="{api}">{api}</a>.</p></noscript>

  <h2>Calculation basis</h2>
  <ul>
    <li>Hourly: rate × hours × GPUs. Billed while the instance runs.</li>
    <li>Marketplace medians are computed from in-stock listings only.</li>
    <li>Hours per month is a stated parameter: the hours box is the workload you enter. A full month in this calculator is {HOURS_PER_MONTH} hours ({HOURS_PER_MONTH_NOTE}).</li>
    <li>Monthly dedicated servers: flat price × ceil(hours ÷ {HOURS_PER_MONTH}) × GPUs, whatever your usage.</li>
    <li>Excludes storage, egress, extra vCPU, taxes and promo credits. Prices are "from" prices; confirm on the vendor page before spending.</li>
    <li>{RATE_FOOTNOTE}</li>
  </ul>
{__import__("gpu_pages").accuracy_html(gen, payload["rates"])}  <p>Model guides and comparisons: <a href="{gen.BASE}/gpu/price-comparison/">all GPU prices</a> · {__import__("gpu_pages").links_html(gen.BASE, deals)}</p>
  <h2>Free GPU-adjacent credits</h2>
  <ul>{credits}</ul>
  <h2>Not priced yet</h2>
  <p>These GPU deals have no verified, structured GPU price in the feed, so they're left out instead of guessed: {unpriced}.</p>
  <p>{_held_paragraph(esc, payload["held_stale"])}</p>
  <h2>For agents</h2>
  <p>Machine-readable rates: <a href="{api}">{api}</a> (each rate has <code>deal_id</code>, <code>price_usd</code>, <code>unit</code>, <code>hourly_equiv_usd</code>, <code>basis</code>, <code>verified_at</code>). Inputs can be preset in the URL, e.g. <code>?hours=300&amp;gpus=1&amp;gpu=H100&amp;tier=on-demand</code>. The share link keeps gpu, hours, GPU count and tier.</p>
  <script>
  const R={data_js}, V={vendors_js}, C={credits_js}, H={HOURS_PER_MONTH}, BASE={json.dumps(gen.BASE)};
  __ELIG__
  const $=id=>document.getElementById(id), fmt=n=>"$"+n.toLocaleString("en-US",{{minimumFractionDigits:2,maximumFractionDigits:2}});
  const q=new URLSearchParams(location.search);
  for (const k of ["hours","gpus","gpu","vram","tier"]) if (q.get(k)!==null) $(k).value=q.get(k);
  if (q.get("flat")==="0") $("flat").checked=false;
  if (!$("tier").value) $("tier").value="on-demand";
  function esc(s){{return String(s??"").replace(/[&<>"]/g,c=>({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}}[c]))}}
  function ratePhrase(r){{
    const ar=r&&r.availability_rate_7d; if(!ar) return null;
    const n=ar.known_checks, k=ar.in_stock_checks;
    if(!(n>0) || k==null || k<0 || k>n) return null;
    const unit=n===1?"check":"checks";
    let t=k===0?`not observed in stock in ${{n}} ${{unit}}`:`observed in stock in ${{k}} of ${{n}} ${{unit}}`;
    const small=ar.sample_status==="insufficient_sample"||ar.sufficient_sample===false||n<=10||(Number.isFinite(ar.observed_hours)&&ar.observed_hours<24);
    if(small) t+=` (small sample, N=${{n}}; treat availability as price-only)`;
    return t;
  }}
  function zeroOfN(r){{
    const ar=r&&r.availability_rate_7d; if(!ar||ar.in_stock_checks!==0) return null;
    return ratePhrase(r);
  }}
  // BILL_START (T42): same billing contract as core.gpu.estimate: whole servers/instances only, never fractional GPUs
  function bill(r,h,g){{
    const per=r.gpu_count||1, servers=Math.ceil(Math.max(g,r.min_gpus||1)/per), gg=servers*per;
    if(r.unit==="hour"){{
      let calc=`$${{r.price_usd}}/hr × ${{h}} h × ${{gg}} GPU`;
      if(gg>g) calc+=` (${{g}} requested, ${{gg}} billed: `+(per>1?`sold only as whole ${{per}}-GPU servers, ${{servers}} instance${{servers>1?"s":""}})`:`minimum ${{gg}} GPUs per instance)`);
      if(r.price_status==="marketplace") calc+=`; variable marketplace median, from in-stock listings only, lowest offer $${{r.lowest_offer_usd}}/hr`;
      return {{cost:Math.round(r.price_usd*h*gg*100)/100,calc,requested_gpus:g,billed_gpus:gg,instances:servers}};
    }}
    const n=Math.max(1,Math.ceil(h/H))*gg;
    const calc=per>1?`$${{r.price_usd}}/GPU-mo × ${{n}} GPU-month(s) (sold as ${{per}}-GPU servers at $${{Number(r.server_price_usd).toLocaleString("en-US",{{minimumFractionDigits:2,maximumFractionDigits:2}})}}/mo; ${{g}} requested, ${{gg}} billed), flat regardless of hours`:`$${{r.price_usd}}/mo × ${{n}} server(s), flat regardless of hours`;
    return {{cost:Math.round(r.price_usd*n*100)/100,calc,requested_gpus:g,billed_gpus:gg,instances:servers}};
  }}
  // BILL_END
  function incrementLabel(r){{
    const g=(V[r.advertiser]||{{}}).billing_granularity;
    return (g==null||g==="")?"billing increment: unknown":"billing increment: "+g;
  }}
  function mcpSnippet(m,g,tier,v){{
    const args={{gpu:m,gpus:g}};
    if(v) args.min_usable_memory_gb=v;
    if(tier==="on-demand") args.on_demand_only=true;
    else {{
      args.on_demand_only=false;
      if(tier==="reserved"||tier==="dedicated-monthly") args.include_reserved=true;
    }}
    return "compare_gpu_prices("+JSON.stringify(args,null,2)+")";
  }}
  function reservedMonthly(r,g){{
    const b=bill(r,H,g), hourly=r.hourly_equiv_usd!=null?r.hourly_equiv_usd:r.price_usd;
    if(r.unit==="month") return {{cost:b.cost,billed:b.billed_gpus,hourly:hourly,flat:true}};
    return {{cost:Math.round(hourly*H*b.billed_gpus*100)/100,billed:b.billed_gpus,hourly:hourly,flat:false}};
  }}
  function breakEvenHtml(m,g){{
    const match=r=>r.gpu===m||r.gpu.startsWith(m+" ");
    const keys=[];
    R.filter(match).forEach(r=>{{ const k=r.advertiser+"\0"+r.gpu; if(!keys.includes(k)) keys.push(k); }});
    const days=H/24, weekdays=21.7, parts=[];
    for (const k of keys){{
      const [advertiser,gpu]=k.split("\0");
      const reserved=R.filter(r=>r.advertiser===advertiser&&r.gpu===gpu&&(r.tier_class==="reserved"||r.tier_class==="dedicated-monthly"));
      const ods=R.filter(r=>r.advertiser===advertiser&&r.gpu===gpu&&r.tier_class==="on-demand"&&r.hourly_equiv_usd!=null).sort((a,b)=>a.hourly_equiv_usd-b.hourly_equiv_usd);
      if(!reserved.length||!ods.length) continue;
      const odH=ods[0].hourly_equiv_usd;
      for (const r of reserved){{
        const rm=reservedMonthly(r,g);
        if(!odH||!rm.cost) continue;
        const hDay=rm.cost/(odH*days*rm.billed), hWd=rm.cost/(odH*weekdays*rm.billed), util=rm.cost/(odH*H*rm.billed);
        let s=`Reservation break-even for ${{esc(advertiser)}} ${{esc(gpu)}} vs that vendor's on-demand rate at ${{fmt(odH)}}/GPU-hr: the reserved rate (“${{esc(r.tier)}}”, ${{fmt(rm.hourly)}}/GPU-hr) costs ${{fmt(rm.cost)}} for a ${{H}}-hour month. It breaks even at ${{(util*100).toFixed(1)}}% of calendar time, which is ${{hDay.toFixed(1)}} hours/day (every day) or ${{hWd.toFixed(1)}} hours/weekday (using 21.7 weekdays/month).`;
        if(hWd>24) s+=` ${{hWd.toFixed(1)}} hours/weekday is more than 24, so weekday-only use does not break even.`;
        s+=rm.flat?` Assumption: reserved monthly cost is the sourced flat monthly price × billed GPUs.`:` Assumption: reserved monthly cost is the reserved hourly rate × ${{H}} hours (the feed's hours_per_month) × billed GPUs. Reserved rows in this feed are priced hourly; this treats that rate as a full-month commitment.`;
        parts.push("<p>"+esc(s)+"</p>");
      }}
    }}
    return parts.join("");
  }}
  function renderQuote(pick,h,g,m,tier,v){{
    const box=$("quote");
    if(!box) return;
    if(!m||!Number.isFinite(h)||!Number.isInteger(g)){{ box.hidden=true; box.innerHTML=""; return; }}
    const mcp="<h2>Same query via MCP</h2><pre><code>"+esc(mcpSnippet(m,g,tier,v))+"</code></pre>";
    if(!pick){{ box.hidden=false; box.innerHTML=mcp; return; }}
    const billed=pick.billed_gpus, requested=pick.requested_gpus, hourly=pick.hourly_equiv_usd!=null?pick.hourly_equiv_usd:pick.price_usd;
    let billedLine=`Requested ${{requested}} GPU${{requested===1?"":"s"}}; billed ${{billed}} GPU${{billed===1?"":"s"}}. Compute subtotal ${{fmt(pick.cost)}} is for the ${{billed}} billed GPU${{billed===1?"":"s"}}.`;
    if(billed>requested) billedLine+=` The vendor's minimum rental is ${{pick.min_gpus||1}} GPU${{(pick.min_gpus||1)===1?"":"s"}}`+(pick.gpu_count>1?` sold as whole ${{pick.gpu_count}}-GPU servers`:"")+` (${{pick.instances}} instance${{pick.instances===1?"":"s"}}).`;
    const credits=C.filter(c=>c.advertiser===pick.advertiser);
    const creditHtml=credits.length?"<p>Sourced credit or provider context: "+credits.map(c=>`<a href="${{esc(c.url)}}">${{esc(c.advertiser)}}</a>: ${{esc(c.unit)}}`).join("; ")+".</p>":"";
    box.hidden=false;
    box.innerHTML=`<h2>Comparable quote</h2>
      <p><strong>${{esc(pick.advertiser)}} ${{esc(pick.gpu)}}</strong> (${{esc(pick.tier)}}). Normalized hourly price: ${{fmt(hourly)}}/GPU-hr. ${{esc(incrementLabel(pick))}}.</p>
      <p>${{esc(billedLine)}}</p>
      <p>Compute subtotal: ${{fmt(pick.cost)}} for ${{h}} hours × ${{billed}} billed GPU${{billed===1?"":"s"}}. Not included: storage, egress, idle time beyond the hours entered, and taxes.</p>
      ${{creditHtml}}
      <p>Next: <a href="${{esc(pick.source_url)}}" rel="noopener">vendor price source</a>.</p>
      ${{breakEvenHtml(m,g)}}
      ${{mcp}}`;
  }}
  // T47: same stock rule as core.eligibility / stale_guard: a claim counts only until availability_expires_at
  // (region-derived claims until regions_expires_at); expired or missing = unknown, which is not sold out.
  function stockOf(r){{
    const a=r.availability||{{}}; if(a.in_stock!==true&&a.in_stock!==false) return null;
    let x=a.availability_expires_at?Date.parse(a.availability_expires_at):NaN;
    const rx=a.regions_expires_at?Date.parse(a.regions_expires_at):NaN;
    if(a.derived_from_regions&&!isNaN(rx)&&(isNaN(x)||rx<x)) x=rx;
    if(!isNaN(x)&&Date.now()>x) return null;
    if(a.checked_at&&Date.now()-Date.parse(a.checked_at)>{AVAIL_MAX_AGE_H}*3600e3) return null;
    return a.in_stock;
  }}
  function run(){{
    // re24 (2): same input contract as the MCP/engine (invalid_argument), no silent clamping
    const hs=String($("hours").value).trim(), gs=String($("gpus").value).trim(), h=Number(hs), g=Number(gs), m=$("gpu").value, v=+$("vram").value||0, flat=$("flat").checked, tier=$("tier").value||"on-demand";
    const share=()=>{{ const p=new URLSearchParams(); if(hs)p.set("hours",hs); if(gs)p.set("gpus",gs); if(m)p.set("gpu",m); if(v)p.set("vram",String(v)); p.set("tier",tier); if(!flat)p.set("flat","0"); $("permalink").href="?"+p; }};
    if(!m||hs===""||gs===""){{ $("results").tBodies[0].innerHTML='<tr><td colspan="7">Choose a GPU model and enter workload hours and GPU count to see a comparable quote.</td></tr>'; $("summary").textContent="Choose a GPU model and enter workload hours and GPU count to see a comparable quote."; renderQuote(null,NaN,NaN,"",tier,v); share(); return; }}
    const bad=!(hs!==""&&Number.isFinite(h)&&h>0&&h<={MAX_GPU_HOURS_MONTH})?"hours must be a number > 0 and <= {MAX_GPU_HOURS_MONTH}":!(gs!==""&&Number.isInteger(g)&&g>=1)?"gpus must be an integer >= 1":"";
    if(bad){{ $("results").tBodies[0].innerHTML='<tr><td colspan="7">Invalid input: '+bad+'. No estimate shown.</td></tr>'; $("summary").textContent="invalid_argument: "+bad; renderQuote(null,NaN,NaN,"",tier,v); return; }}
    const rows=R.filter(r=>(r.gpu===m||r.gpu.startsWith(m+" "))&&(!v||(r.vram_gb||0)>=v)&&(flat||r.unit==="hour")&&r.tier_class===tier).map(r=>{{
      const ageH=(Date.now()-Date.parse(r.verified_at||r.checked_at||""))/36e5;
      return {{...r,...bill(r,h,g),old:!(ageH<={CURRENT_MAX_H}),ageD:Math.round(ageH/24),stock:stockOf(r)}};
    }}).sort((a,b)=>(a.old-b.old)||((a.tier_class==="reserved")-(b.tier_class==="reserved"))||((a.stock===false)-(b.stock===false))||a.cost-b.cost||a.advertiser.localeCompare(b.advertiser));
    // re28: a price older than {CURRENT_MAX_H} h never ranks or heads the summary; listed separately
    const cur=rows.filter(r=>!r.old&&r.tier_class!=="reserved"), curIn=cur.filter(r=>r.stock!==false), nOld=rows.filter(r=>r.old).length;
    const named=cur.filter(r=>headlineEligible(r, g)), pick=named[0];
    $("results").tBodies[0].innerHTML=rows.map((r,i)=>(r.old&&(i===0||!rows[i-1].old)?'<tr><th colspan="7" id="stale-rates">Stale prices (older than {CURRENT_MAX_H} h): not ranked; confirm on the vendor page</th></tr>':"")+(!r.old&&r.tier_class==="reserved"&&(i===0||rows[i-1].tier_class!=="reserved")?'<tr><th colspan="7" id="reserved-rates">Reserved and term-commitment prices: need a reservation or minimum term (see Billing), so they are listed separately, sorted by estimated cost</th></tr>':"")+`<tr><td><strong>${{fmt(r.cost)}}</strong>${{r.old?` <em>stale price (${{Number.isFinite(r.ageD)?r.ageD+" days old":"check time unknown"}})</em>`:""}}</td><td>${{esc(r.gpu)}}${{r.vram_gb?` ${{r.vram_gb}} GB`:""}}${{r.stock===false?' <small class="oos">('+(zeroOfN(r)||'out of stock when checked')+(ratePhrase(r)&&!zeroOfN(r)?'; '+ratePhrase(r):'')+'; ranked after available/unknown rows)</small>':r.stock===true?' <small>(in stock when checked'+(ratePhrase(r)?'; '+ratePhrase(r):'')+')</small>':' <small>(stock unknown'+(ratePhrase(r)?'; '+ratePhrase(r):'')+')</small>'}}</td><td><a href="${{esc(r.redeem_url)}}" rel="${{r.affiliate?"nofollow sponsored noopener":"noopener"}}" data-deal="${{esc(r.deal_id)}}">${{esc(r.advertiser)}}</a></td><td>${{esc(r.tier)}}${{isServerlessRate(r)&&String(r.tier||"").toLowerCase().indexOf("serverless")<0?" [serverless]":""}}, ${{esc(r.billing)}}</td><td>${{esc(r.calc)}}</td><td><a href="${{esc(r.source_url)}}" rel="noopener">“${{esc(r.basis)}}”</a> · ${{esc((r.verified_at||"").slice(0,10))}}</td><td>${{r.affiliate?"Referral link":"Direct link"}}</td></tr>`).join("")||'<tr><td colspan="7">No priced option matches.</td></tr>';
    $("summary").textContent=!rows.length?"No priced option matches these filters.":pick?`${{rows.length}} options. Cheapest among tracked providers${{curIn.length?"":" (all matching rows "+(zeroOfN(pick)||"out of stock when checked")+")"}}: ${{pick.advertiser}} ${{pick.gpu}} at ${{fmt(pick.cost)}} for ${{h}} h/month (hours you entered; a full average month is ${{H}} h, 24 × 365 / 12; a 30-day month such as November is 720 h).`+(nOld?` ${{nOld}} stale price(s) older than {CURRENT_MAX_H} h are listed separately, not ranked.`:""):cur.length?`${{rows.length}} options. No rate with a GPU minimum of ${{g}} or fewer to name; serverless rows stay in the table.`+(nOld?` ${{nOld}} stale price(s) older than {CURRENT_MAX_H} h are listed separately, not ranked.`:""):nOld?`All ${{nOld}} matching prices are older than {CURRENT_MAX_H} h (stale), so no current cheapest among tracked providers is named.`:`${{rows.length}} options; only reserved or term-commitment prices match, listed separately.`;
    renderQuote(pick,h,g,m,tier,v);
    share();
  }}
  $("calc").addEventListener("input",run); run();
  $("calc").addEventListener("input",()=>document.dispatchEvent(new CustomEvent("lw:event",{{detail:"calculator"}})),{{once:true}});
  </script>
"""
    sys.path.insert(0, str(ROOT / "scripts")) if str(ROOT / "scripts") not in sys.path else None
    from embed_page import eligibility_js  # noqa: E402
    body = body.replace("__ELIG__", eligibility_js().rstrip())
    out = ROOT / PAGE_PATH / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(gen.page_shell("GPU cost calculator — Lantern Works",
                                  "Estimate monthly GPU cost (A100, H100, RTX 4090 and more) from verified prices of tracked vendors, with the calculation shown and the cheapest among tracked providers first.",
                                  f"{gen.BASE}/{PAGE_PATH}/", body), encoding="utf-8")
    return PAGE_PATH
