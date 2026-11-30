---
title: "Does Hyperstack charge for egress? (read Nov 29, 2026)"
meta_description: "Hyperstack's pricing page (read 2026-11-29) lists egress/ingress traffic as free and says there are no extra bandwidth charges. H100 rates included."
slug: /hidden-costs/does-hyperstack-charge-egress/
h1: "Does Hyperstack charge for egress?"
feed_updated_at: 2026-11-30T16:10:21Z
vendor_pages_read: 2026-11-29
---

# Does Hyperstack charge for egress?

**Short answer:** No, not on the terms its own pricing page states. The page lists “Egress/Ingress traffic Free” in its other-services table, and a FAQ on the same page says there are no additional charges for bandwidth or data transfer.

## What Hyperstack's page says

> Egress/Ingress traffic Free

Source: [https://www.hyperstack.cloud/gpu-pricing](https://www.hyperstack.cloud/gpu-pricing), read 2026-11-29 (Other Services table).

> Do you charge for bandwidth/data transfer? No, there are no additional charges for bandwidth or data transfer.

Source: [https://www.hyperstack.cloud/gpu-pricing](https://www.hyperstack.cloud/gpu-pricing), read 2026-11-29 (FAQ).

A 2026-11-28 research read of the same page had the same wording (the live table text has no colon after “traffic”).

## Scope

- These statements are on the GPU pricing page and its FAQ; that page does not limit them to a named region.
- Third-party egress tables are not used here.

## This vendor's rates in the Lantern Works feed

This vendor's single-GPU H100 rows in the snapshot (all of them, not a hand-picked subset). Prices are a dated snapshot of the Lantern Works GPU price feed, last updated **Nov 30, 2026, 11:10 AM ET (2026-11-30 16:10 UTC)**, not today's verified prices. Each row has its own price date. **GPU-hour price only:** taxes and extra resources are not in these rates. Spot, community, marketplace and on-demand are kept in separate tables. Times labelled ET are America/New_York.

### On-demand

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| H100 PCIe | On-demand | $2.50 | Nov 28, 2026, 12:59 PM ET | 1 | [Vendor page](https://www.hyperstack.cloud/gpu-pricing) | No |
| H100 NVLink | On-demand | $2.60 | Nov 28, 2026, 12:59 PM ET | 1 | [Vendor page](https://www.hyperstack.cloud/gpu-pricing) | No |
| H100 SXM | On-demand | $3.20 | Nov 28, 2026, 12:59 PM ET | 1 | [Vendor page](https://www.hyperstack.cloud/gpu-pricing) | No |

### Spot / interruptible

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| H100 PCIe | Spot VM | $2.00 | Nov 28, 2026, 12:59 PM ET | 1 | [Vendor page](https://www.hyperstack.cloud/gpu-pricing) | No |

### Reserved

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| H100 SXM | Reservation (starting from) | $2.72 | Nov 28, 2026, 12:59 PM ET | 1 | [Vendor page](https://www.hyperstack.cloud/gpu-pricing) | No |

## Referral disclosure

Some rows in the feed link to a vendor with a referral link: RunPod, Thunder Compute, Ucartz, Vast.ai. This vendor's rows above are not marked as referral links. Lantern Works may earn a commission if you sign up through them. That never changes the price you pay, and affiliate status is not a ranking factor. See the [affiliate disclosure](https://thelanternworks.com/disclosure/).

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
