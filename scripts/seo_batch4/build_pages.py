#!/usr/bin/env python3
"""Write pages/does-*/page.md for the 10 vendor egress pages."""
from __future__ import annotations
import json
from pathlib import Path
try:
    from .compute import DIR, load_snapshots, fmt_et, fmt_et_short, row_from_rate
    from . import vendors as V
except ImportError:
    from compute import DIR, load_snapshots, fmt_et, fmt_et_short, row_from_rate
    import vendors as V

MCP = {
    "hosted_add": 'claude mcp add --transport http lantern-works-gpu-prices "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme"',
    "uvx_add": "claude mcp add lantern-works-deals -- uvx lantern-works-deals-mcp",
    "hosted_url": "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme",
}


def usd(s) -> str:
    """Format a source rate, keeping published significant digits. Do not round per-GB rates to cents."""
    text = str(s).strip()
    if text.startswith("$"):
        text = text[1:]
    if "." in text:
        whole, frac = text.split(".", 1)
        stripped = frac.rstrip("0")
        # Strip only padding zeros (e.g. 0.0850000000 -> 0.085), keep a published trailing zero (0.0150).
        if len(frac) - len(stripped) >= 2:
            frac = stripped if stripped else "00"
            if len(frac) == 1:
                frac += "0"
        text = f"{whole}.{frac}"
    else:
        text = f"{text}.00"
    return f"${text}"


def display_bucket(row: dict, raw: dict) -> str:
    tier = (row.get("tier") or "")
    tc = (raw.get("tier_class") or "")
    low = tier.lower()
    if "community" in low or tc == "community":
        return "community"
    if raw.get("interruptible") or "spot" in low or tc == "interruptible":
        return "spot"
    if row["bucket"] == "marketplace" or tc == "marketplace" or "marketplace" in low:
        return "marketplace"
    if row["bucket"] == "reserved" or "reservation" in low:
        return "reserved"
    return "on-demand"


def vendor_rows(prices: dict, advertiser: str) -> list[dict]:
    out = []
    for r in prices["rates"]:
        if r["advertiser"] != advertiser:
            continue
        row = row_from_rate(r)
        row["_raw"] = r
        row["display_bucket"] = display_bucket(row, r)
        row["canonical"] = r.get("canonical_model")
        row["offer_type"] = r.get("offer_type") or ""
        row["gpu_count"] = r.get("gpu_count")
        row["min_gpus"] = r.get("min_gpus")
        out.append(row)
    return out


def pick_rows(rows: list[dict], mode: str) -> tuple[list[dict], str]:
    """Return rows to show and a note."""
    h100_1x = [r for r in rows if r["canonical"] in ("H100", "H100 NVL") and r["single_gpu"] and r["price_usd"] is not None]
    h100_any = [r for r in rows if r["canonical"] in ("H100", "H100 NVL") and r["price_usd"] is not None]
    if mode == "h100" and h100_1x:
        return h100_1x, "This vendor's single-GPU H100 rows in the snapshot (all of them, not a hand-picked subset)."
    if mode == "h100_or_note":
        shown = h100_any[:]
        # also include cheapest 1x other on-demand if no 1x H100
        other = None
        if not any(r["single_gpu"] for r in h100_any):
            others = [r for r in rows if r["single_gpu"] and r["display_bucket"] == "on-demand" and r["price_usd"] is not None]
            if others:
                other = min(others, key=lambda r: r["price_usd"])
                shown.append(other)
        if other is not None:
            note = (
                "This vendor has no single-GPU H100 row in the snapshot. The H100 row below is the feed's 8-GPU on-demand instance (price is per GPU-hour). "
                f"The other row is this vendor's lowest single-GPU on-demand rate in the snapshot, {other['gpu']} at {other['price']}/GPU-hr, and it is not an H100."
            )
        elif any(r["single_gpu"] and r["canonical"] in ("H100", "H100 NVL") for r in shown):
            note = "This vendor's H100 rows in the snapshot."
        else:
            note = "This vendor has no single-GPU H100 row in the snapshot. The H100 row below is the feed's 8-GPU on-demand instance (price is per GPU-hour)."
        return shown, note
    # other: all rows if few, else cheapest per bucket
    if len(rows) <= 6:
        return [r for r in rows if r["price_usd"] is not None], "This vendor has no H100 row in the snapshot. The rows below are this vendor's tracked rates in the feed, not H100."
    out = []
    for b in V.BUCKET_ORDER:
        cands = [r for r in rows if r["display_bucket"] == b and r["price_usd"] is not None]
        if cands:
            out.append(min(cands, key=lambda r: (0 if r["single_gpu"] else 1, r["price_usd"])))
    return out, "This vendor has no H100 row in the snapshot. Each row is this vendor's lowest tracked rate in that tier, not an H100."


def table_for(rows: list[dict], bucket: str) -> str | None:
    subset = [r for r in rows if r["display_bucket"] == bucket]
    if not subset:
        return None
    subset = sorted(subset, key=lambda r: (r["price_usd"], r["gpu"], r["tier"]))
    label = {
        "on-demand": "On-demand",
        "community": "Community Cloud (non-interruptible in the feed; listed separately from on-demand and from spot)",
        "spot": "Spot / interruptible",
        "marketplace": "Marketplace",
        "reserved": "Reserved",
    }[bucket]
    lines = [
        f"### {label}",
        "",
        "| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in subset:
        gpus = "1" if r["single_gpu"] else f"{r['gpu_count'] or '?'} (not a 1x row)"
        lines.append(
            f"| {r['gpu']} | {r['tier']} | {r['price']} | {r['verified_et']} | {gpus} | [Vendor page]({r['source_url']}) | {'Yes' if r['referral'] else 'No'} |"
        )
    return "\n".join(lines)


def aws_rate_block() -> str:
    p = json.loads((DIR / "sources" / "refetch" / "aws_us_east_nvirginia_outbound.json").read_text())
    ob = p["outbound"]
    return (
        f"US East (N. Virginia) internet-out tiers from AWS's official data-transfer price map "
        f"([datatransfer.json]({p['source_url']})), read {V.ACCESS_DATE}. "
        f"The map file's own publication stamp is {p['hawkFilePublicationDate'].replace('T',' ').replace('Z',' UTC')}.\n\n"
        f"- Next 10 TB (map starting range {ob['Next 10 TB']['StartingRange']} GB, ending {ob['Next 10 TB']['EndingRange']} GB): {usd(ob['Next 10 TB']['price'])}/GB\n"
        f"- Next 40 TB (starting range {ob['Next 40 TB']['StartingRange']} GB, ending {ob['Next 40 TB']['EndingRange']} GB): {usd(ob['Next 40 TB']['price'])}/GB\n"
        f"- Next 100 TB (starting range {ob['Next 100 TB']['StartingRange']} GB, ending {ob['Next 100 TB']['EndingRange']} GB): {usd(ob['Next 100 TB']['price'])}/GB\n"
        f"- Greater than 150 TB (starting range {ob['Greater than 150 TB']['StartingRange']} GB): {usd(ob['Greater than 150 TB']['price'])}/GB\n"
    )


def quote_blocks(ven: dict) -> str:
    parts = []
    for q in ven["quotes"]:
        block = f"> {q['text']}\n\nSource: [{q['url']}]({q['url']}), read {V.ACCESS_DATE} ({q['where']})."
        if q.get("after"):
            block += " " + q["after"]
        parts.append(block)
    if ven.get("none_pages"):
        for url, where in ven["none_pages"]:
            parts.append(f"Re-read of the {where} ([{url}]({url}), {V.ACCESS_DATE}): no published statement found as of {V.ACCESS_DATE} for GPU-instance egress.")
    if ven.get("aws_map"):
        parts.append(aws_rate_block())
    return "\n\n".join(parts)


def page_body(ven: dict, prices: dict) -> str:
    fu, fe = prices["feed_updated_at"], fmt_et(prices["feed_updated_at"])
    lic = prices["license"]
    rows = vendor_rows(prices, ven["advertiser"])
    shown, shown_note = pick_rows(rows, ven["show"])
    sections = [table_for(shown, b) for b in V.BUCKET_ORDER]
    tables = "\n\n".join(s for s in sections if s) or "_No priced rows for this vendor in the snapshot._"
    refs = ", ".join(V.REFERRAL_VENDORS)
    if ven.get("referral_vendor"):
        offer = ven.get("offer_note")
        extra = f" This vendor's rows above use a referral link"
        if offer:
            extra += f", and the feed marks their offer_type as {offer}"
        extra += "."
    else:
        extra = " This vendor's rows above are not marked as referral links."
    scope = "\n".join(f"- {s}" for s in ven["scope"])
    none_line = f" The phrase “no published statement found as of {V.ACCESS_DATE}” is used where a page was re-read and still does not state an instance policy." if ven["answer_kind"] == "none" else ""
    if len(ven["meta"]) > 160:
        raise RuntimeError(f"meta_description for {ven['key']} is {len(ven['meta'])} chars")
    body = f"""---
title: "{ven['title']}"
meta_description: "{ven['meta']}"
slug: {ven['slug']}
h1: "Does {ven['name']} charge for egress?"
feed_updated_at: {fu}
vendor_pages_read: {V.ACCESS_DATE}
---

# Does {ven['name']} charge for egress?

**Short answer:** {ven['short']}

## What {ven['name']}'s page says

{quote_blocks(ven)}

{ven['prior']}

## Scope

{scope}

## This vendor's rates in the Lantern Works feed

{shown_note} Prices are a dated snapshot of the Lantern Works GPU price feed, last updated **{fe}**, not today's verified prices. Each row has its own price date. **GPU-hour price only:** taxes and extra resources are not in these rates. Spot, community, marketplace and on-demand are kept in separate tables. Times labelled ET are America/New_York.

{tables}

## Referral disclosure

Some rows in the feed link to a vendor with a referral link: {refs}.{extra} Lantern Works may earn a commission if you sign up through them. That never changes the price you pay, and affiliate status is not a ranking factor. See the [affiliate disclosure](https://thelanternworks.com/disclosure/).

## See also

- [Do GPU cloud providers charge for egress? (34 vendors)]({V.HUB})
- [True cost of 100 hours on an H100]({V.H100_PAGE})

## Data and license

- Price data: [Lantern Works GPU price feed](https://thelanternworks.com/api/v1/gpu-prices.json), licensed [CC BY 4.0]({lic['data_license_url']}). Attribution: {lic['attribution']}.
- Egress statements: each vendor's own pages as linked, read {V.ACCESS_DATE}.
- Found a wrong statement or price? [Report it](https://thelanternworks.com/report-price/).

## Get these prices from the MCP server

Copy-paste install (no API key). More clients are on the [Install (MCP)](https://thelanternworks.com/install/) page. The hosted URL's `?ref=` tag only marks which snippet was used.

Hosted endpoint (Streamable HTTP):

```bash
{MCP['hosted_add']}
```

Local (stdio, via `uvx`):

```bash
{MCP['uvx_add']}
```

You can also run `uvx lantern-works-deals-mcp` as the local command, or add the hosted URL `{MCP['hosted_url']}` in any MCP client.

### Example call: tracked H100 on-demand rates

After install, call `compare_gpu_prices` with `{{ "gpu": "H100", "on_demand_only": true }}`. It returns GPU-hour rates among tracked providers, not this vendor's egress terms. Check the quotes above before you add data-transfer costs.

JSON without an MCP client: [gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json), [history.json](https://thelanternworks.com/api/v1/gpu-prices/history.json), and the [API docs](https://thelanternworks.com/api/).
"""
    return body


def main():
    prices, _ = load_snapshots()
    for ven in V.VENDORS:
        if len(ven["meta"]) > 160:
            raise SystemExit(f"meta too long {ven['key']} {len(ven['meta'])}")
        out = DIR / "pages" / f"does-{ven['key']}-charge-egress"
        out.mkdir(parents=True, exist_ok=True)
        text = page_body(ven, prices)
        (out / "page.md").write_text(text)
        print("wrote", ven["slug"], len(text), "meta", len(ven["meta"]))


if __name__ == "__main__":
    main()
