---
title: "Does Thunder Compute charge for egress? (read Nov 29, 2026)"
meta_description: "Thunder Compute's pricing page (read 2026-11-29) lists data egress as “No egress fees” at $0.00/GB. A FAQ on the same page agrees. H100 rates included."
slug: /hidden-costs/does-thunder-compute-charge-egress/
h1: "Does Thunder Compute charge for egress?"
feed_updated_at: 2026-12-14T16:40:04Z
vendor_pages_read: 2026-11-29
---

# Does Thunder Compute charge for egress?

**Short answer:** No, not on the terms its pricing page states. The page lists “Data egress” as “No egress fees” at $0.00/GB. A FAQ on the same page asks whether Thunder Compute charges data egress fees and answers, “No, Thunder Compute does not bill for data egress.”

## What Thunder Compute's page says

> Data egress No egress fees $0.00 /GB

Source: [https://www.thundercompute.com/pricing](https://www.thundercompute.com/pricing), read 2026-11-29 (pricing table (extracted text)).

> Does Thunder Compute charge data egress fees? No, Thunder Compute does not bill for data egress.

Source: [https://www.thundercompute.com/pricing](https://www.thundercompute.com/pricing), read 2026-11-29 (FAQ).

A 2026-11-28 research read quoted “Data egress: No egress fees $0.00/GB” from the same URL. The 2026-11-29 re-read still has that table line (extracted here without the colon) and also has the FAQ sentence above, which was not in the earlier excerpt.

## Scope

- Both quotes are from the Thunder Compute pricing page. The page does not limit the no-fee line to a named region.
- Third-party egress tables are not used here.

## This vendor's rates in the Lantern Works feed

This vendor's single-GPU H100 rows in the snapshot (all of them, not a hand-picked subset). Prices are a dated snapshot of the Lantern Works GPU price feed, last updated **Dec 14, 2026, 11:40 AM ET (2026-12-14 16:40 UTC)**, not today's verified prices. Each row has its own price date. **GPU-hour price only:** taxes and extra resources are not in these rates. Spot, community, marketplace and on-demand are kept in separate tables. Times labelled ET are America/New_York.

### On-demand

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| H100 SXM | On-demand | $3.20 | Dec 14, 2026, 10:04 AM ET | 1 | [Vendor page](https://www.thundercompute.com/pricing) | Yes |

## Referral disclosure

Some rows in the feed link to a vendor with a referral link: RunPod, Thunder Compute, Ucartz, Vast.ai. This vendor's rows above use a referral link, and the feed marks their offer_type as credit-only. Lantern Works may earn a commission if you sign up through them. That never changes the price you pay, and affiliate status is not a ranking factor. See the [affiliate disclosure](https://thelanternworks.com/disclosure/).

## See also

- [Do GPU cloud providers charge for egress? (34 vendors)](/hidden-costs/gpu-egress-fees/)
- [True cost of 100 hours on an H100](/hidden-costs/h100-100-hour-true-cost/)

## Data and license

- Price data: [Lantern Works GPU price feed](https://thelanternworks.com/api/v1/gpu-prices.json), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Attribution: Lantern Works (https://thelanternworks.com).
- Egress statements: each vendor's own pages as linked, read 2026-11-29.
- Found a wrong statement or price? [Report it](https://thelanternworks.com/report-price/).

## Get these prices from the MCP server

Copy-paste install (no API key). More clients are on the [Install (MCP)](https://thelanternworks.com/install/) page. The hosted URL's `?ref=` tag only marks which snippet was used.

Hosted endpoint (Streamable HTTP):

```bash
claude mcp add --transport http lantern-works-gpu-prices "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme"
```

Local (stdio, via `uvx`):

```bash
claude mcp add lantern-works-deals -- uvx lantern-works-deals-mcp
```

You can also run `uvx lantern-works-deals-mcp` as the local command, or add the hosted URL `https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme` in any MCP client.

### Example call: tracked H100 on-demand rates

After install, call `compare_gpu_prices` with `{ "gpu": "H100", "on_demand_only": true }`. It returns GPU-hour rates among tracked providers, not this vendor's egress terms. Check the quotes above before you add data-transfer costs.

JSON without an MCP client: [gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json), [history.json](https://thelanternworks.com/api/v1/gpu-prices/history.json), and the [API docs](https://thelanternworks.com/api/).
