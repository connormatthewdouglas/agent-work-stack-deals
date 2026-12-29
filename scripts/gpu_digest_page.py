"""/gpu/digest/: HTML view of the weekly (and daily) GPU price-moves digest.

Everything on the page is computed at build time from api/v1/gpu-price-digest.json (the F5 digest feed),
api/v1/gpu-prices.json (vendor pricing pages, feed_updated_at) and the set of /gpu/*-rental-price/ pages
spec_pages just wrote. Nothing is hardcoded and nothing reads the wall clock: ages are measured against the
prices feed's feed_updated_at. Fails closed on a missing feed or an unknown digest schema.
An empty or thin window is stated as such, never padded.
"""
from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "api" / "v1"
PATH = "gpu/digest"
SCHEMAS = ("lantern-works-gpu-price-digest/1",)
NY = ZoneInfo("America/New_York")
THIN_BELOW = 3  # fewer moves than this in a window is called thin on the page
EXAMPLE_CALL = 'get_price_moves(period="weekly", limit=10, direction="down")'
HOSTED_REF = "gpu-digest"


def _parse(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc)


def et(iso: str | None) -> str:
    """'Nov 28, 2026, 7:54 AM ET' (EST/EDT aware; the label says ET)."""
    if not iso:
        return "unknown"
    d = _parse(iso).astimezone(NY)
    return f"{d:%b} {d.day}, {d.year}, {d.hour % 12 or 12}:{d:%M} {'AM' if d.hour < 12 else 'PM'} ET"


def age_label(verified_at: str | None, reference_at: str) -> str:
    """Age of a price at the prices feed's update time (build-time reference, not the clock)."""
    if not verified_at:
        return "unknown"
    secs = (_parse(reference_at) - _parse(verified_at)).total_seconds()
    if secs < 0:
        return "checked after feed update"
    mins = int(secs // 60)
    if mins < 60:
        return f"{mins} min"
    hours, rem = divmod(mins, 60)
    if hours < 48:
        return f"{hours} h {rem} min" if rem else f"{hours} h"
    return f"{hours // 24} d {hours % 24} h"


def load_digest() -> dict:
    doc = json.loads((API / "gpu-price-digest.json").read_text(encoding="utf-8"))  # raises if missing
    if doc.get("schema") not in SCHEMAS:
        raise SystemExit(f"gpu_digest_page: digest schema {doc.get('schema')!r} not in {list(SCHEMAS)!r}; keeping last good build")
    return doc


def _money(x) -> str:
    from core.money import usd
    return usd(x)


def _signed_money(delta: float) -> str:
    return ("+" if delta >= 0 else "−") + _money(abs(delta))


def _signed_pct(pct: float) -> str:
    return ("+" if pct >= 0 else "−") + f"{abs(pct):.1f}%"


def build_model(digest: dict, prices: dict, gpu_page_for) -> dict:
    """Pure data model for the page. gpu_page_for(gpu) -> absolute /gpu/*-rental-price/ URL or None."""
    ref = prices["feed_updated_at"]
    vendors = {v["vendor"]: v.get("source_url") for v in prices.get("vendors", [])}
    sections = []
    for period, label in (("weekly", "Last 7 days"), ("daily", "Last day")):
        block = digest.get(period) or {}
        moves = block.get("moves") or []
        rows = []
        for m in moves:
            start, end = m.get("start_usd"), m.get("end_usd")
            if start is None or end is None or m.get("pct") is None:
                continue
            rows.append({
                "rank": m.get("rank"),
                "vendor": m["vendor"], "gpu": m["gpu"], "tier": m.get("tier") or "",
                "gpu_count": m.get("gpu_count") or 1,
                "direction": "up" if end > start else "down",
                "start": start, "end": end, "delta": round(end - start, 6), "pct": m["pct"],
                "verified_at": m.get("verified_at"),
                "age": age_label(m.get("verified_at"), ref),
                "gpu_page": gpu_page_for(m["gpu"]),
                "vendor_page": vendors.get(m["vendor"]) or m.get("source_url"),
            })
        if period == "weekly":
            window = f"{block.get('window_start')} to {block.get('window_end')}"
        else:
            window = f"{block.get('previous_date')} to {block.get('date')}"
        sections.append({
            "period": period, "label": label, "window": window,
            "count": len(rows), "considered": block.get("considered"),
            "rises": [r for r in rows if r["direction"] == "up"],
            "drops": [r for r in rows if r["direction"] == "down"],
        })
    days = [d for d in ((digest.get("weekly") or {}).get("window_end"), (digest.get("daily") or {}).get("date")) if d]
    return {"digest_day": max(days) if days else None, "feed_updated_at": ref, "sections": sections,
            "methodology": (digest.get("methodology") or [])[1:2]}


def _table(gen, rows: list[dict]) -> str:
    esc = gen.esc
    body = []
    for r in rows:
        gpu = (f'<a href="{esc(r["gpu_page"])}">{esc(r["gpu"])}</a>' if r["gpu_page"] else esc(r["gpu"]))
        vendor = (f'<a href="{esc(r["vendor_page"])}" rel="noopener">{esc(r["vendor"])}</a>' if r["vendor_page"] else esc(r["vendor"]))
        links = []
        if r["gpu_page"]:
            links.append(f'<a href="{esc(r["gpu_page"])}">{esc(r["gpu"])} rental prices</a>')
        if r["vendor_page"]:
            links.append(f'<a href="{esc(r["vendor_page"])}" rel="noopener">{esc(r["vendor"])} pricing page</a>')
        count = f" ({r['gpu_count']}-GPU node, price per GPU)" if r["gpu_count"] != 1 else ""
        body.append(
            f"<tr><td>{vendor}</td><td>{gpu}{esc(count)}</td><td>{esc(r['tier'])}</td>"
            f"<td>{_money(r['start'])} → {_money(r['end'])}</td>"
            f"<td>{_signed_money(r['delta'])} ({_signed_pct(r['pct'])})</td>"
            f"<td>{esc(et(r['verified_at']))}<br><small>age at feed update: {esc(r['age'])}</small></td>"
            f"<td>{' · '.join(links)}</td></tr>")
    return ('<div class="tscroll"><table class="howto sticky1"><thead><tr><th>Vendor</th><th>GPU</th><th>Tier</th>'
            "<th>Old → new ($/GPU-hr)</th><th>Change</th><th>New price checked (ET)</th><th>Links</th></tr></thead>"
            f"<tbody>{''.join(body)}</tbody></table></div>")


def _section(gen, s: dict) -> str:
    esc = gen.esc
    head = f"<h2>{esc(s['label'])} ({esc(s['window'])})</h2>"
    if s["count"] == 0:
        return (head + f"<p>No price moves among tracked providers cleared the 2% threshold in this window"
                + (f" ({s['considered']} tracked price series considered)" if s["considered"] is not None else "")
                + ". The digest is empty for this period; nothing is shown in its place.</p>")
    out = [head]
    summary = f"{len(s['rises'])} rise{'s' if len(s['rises']) != 1 else ''} and {len(s['drops'])} drop{'s' if len(s['drops']) != 1 else ''} among tracked providers"
    if s["considered"] is not None:
        summary += f" (top {s['count']} by size of move, from {s['considered']} tracked price series considered)"
    out.append(f"<p>{esc(summary)}.</p>")
    if s["count"] < THIN_BELOW:
        out.append(f"<p><strong>Thin window:</strong> only {s['count']} move{'s' if s['count'] != 1 else ''} cleared the threshold, so treat this as a small sample.</p>")
    for title, rows, none in (("Biggest rises", s["rises"], "No rises in this window."),
                              ("Biggest drops", s["drops"], "No drops in this window.")):
        out.append(f"<h3>{title}</h3>" + (_table(gen, rows) if rows else f"<p>{none}</p>"))
    return "".join(out)


def install_block(gen) -> str:
    import install_page as ip
    hosted = f"{ip.HOSTED}?ref={HOSTED_REF}"
    return (
        "<h2>Get these moves from the MCP server</h2>"
        "<p>Free, read-only, no API key. More clients are on the "
        f'<a href="{gen.BASE}/install/">Install (MCP)</a> page. The hosted URL\'s <code>?ref=</code> tag only marks which snippet was used.</p>'
        "<p>Hosted endpoint (Streamable HTTP), nothing to install:</p>"
        + ip._pre(f"claude mcp add --transport http lantern-works-deals {hosted}")
        + "<p>Local (stdio, via <code>uvx</code>):</p>"
        + ip._pre("claude mcp add lantern-works-deals -- uvx lantern-works-deals-mcp")
        + f"<p>You can also run <code>uvx lantern-works-deals-mcp</code> as the local command, or add the hosted URL <code>{html.escape(hosted)}</code> in any MCP client.</p>"
        "<p>Example call: the biggest price drops over the last 7 days among tracked providers.</p>"
        + ip._pre(EXAMPLE_CALL)
        + f'<p>The tool returns the same moves as the <a href="{gen.BASE}/api/v1/gpu-price-digest.json">digest JSON</a>, with each row\'s vendor source and check time. '
        f'See the <a href="{gen.BASE}/api/">API docs</a>.</p>')


def render(gen, model: dict, accuracy: str = "") -> str:
    b = gen.BASE
    esc = gen.esc
    parts = [
        f'<nav class="crumbs"><a href="{b}/">Lantern Works</a> › <a href="{b}/gpu/">GPU prices</a> › Price moves digest</nav>',
        "<h1>GPU price moves digest</h1>",
        f'<p class="meta">Biggest GPU rental price moves per GPU-hour among tracked providers. Digest data through {esc(model["digest_day"] or "unknown")}; '
        f'prices feed generated {esc(et(model["feed_updated_at"]))}. Each price shows when it was last checked and can change after that time.</p>',
    ]
    import price_change_headline
    if (API / "gpu-price-changes.json").exists():
        parts.append(price_change_headline.daily_block(API.parent.parent))
    for s in model["sections"]:
        parts.append(_section(gen, s))
    if model["methodology"]:
        parts.append("<h2>How moves are counted</h2><p>" + esc(model["methodology"][0]) + "</p>")
    if accuracy:
        parts.append(accuracy)
    parts.append(
        "<h2>Feeds</h2><ul>"
        f'<li><a href="{b}/api/v1/gpu-price-digest.json">Digest JSON</a> (<code>/api/v1/gpu-price-digest.json</code>)</li>'
        f'<li><a href="{b}/api/v1/gpu-price-digest.xml">Digest XML</a> (RSS, <code>/api/v1/gpu-price-digest.xml</code>)</li>'
        f'<li><a href="{b}/gpu/changes.xml">Daily price changes RSS</a> and the <a href="{b}/gpu/changes/">price changes page</a></li>'
        "</ul>"
        f'<p><a href="{b}/gpu/">GPU price hub</a> · <a href="{b}/docs/watch-gpu-prices/">Watch GPU prices (docs)</a> · '
        f'<a href="{b}/report-price/">Report a wrong price</a></p>'
        "<p class=\"meta\">Links go to each vendor's own pricing page. Data is CC BY 4.0, attribution Lantern Works. "
        "Prices exclude storage, data egress and taxes; confirm on the vendor page before you spend.</p>")
    parts.append(install_block(gen))
    return "\n".join(parts)


def write(gen, feeds: dict, quals: dict) -> str:
    import gpu_pages as gp
    import spec_pages as sp
    digest = load_digest()
    prices = feeds["prices"]

    def gpu_page_for(gpu: str):
        fam = sp.family(gpu)
        return sp.gpu_url(gen, fam) if fam in quals else None

    model = build_model(digest, prices, gpu_page_for)
    canon = f"{gen.BASE}/{PATH}/"
    ld = [{"@type": "Dataset", "name": "GPU price moves digest", "url": canon, "dateModified": model["digest_day"],
           "license": "https://creativecommons.org/licenses/by/4.0/",
           "distribution": [{"@type": "DataDownload", "contentUrl": f"{gen.BASE}/api/v1/gpu-price-digest.json", "encodingFormat": "application/json"},
                            {"@type": "DataDownload", "contentUrl": f"{gen.BASE}/api/v1/gpu-price-digest.xml", "encodingFormat": "application/rss+xml"}]}]
    return sp.write(gen, PATH, "GPU price moves digest (weekly and daily) | Lantern Works",
                    f"Biggest GPU rental price drops and rises in the latest daily and 7-day windows (data through {model['digest_day'] or 'unknown'}) among tracked providers, with old and new per-GPU-hour prices, price age and vendor pricing pages.",
                    canon, render(gen, model, gp.accuracy_html(gen, sp.rankable(prices))), ld)
