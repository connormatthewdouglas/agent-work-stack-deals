---
title: "Does CoreWeave charge for egress? (read Nov 29, 2026)"
meta_description: "CoreWeave's pricing page (read 2026-11-29) lists data transfer to the internet and within CoreWeave as free, and says storage has no egress fees."
slug: /hidden-costs/does-coreweave-charge-egress/
h1: "Does CoreWeave charge for egress?"
feed_updated_at: 2026-11-30T16:10:21Z
vendor_pages_read: 2026-11-29
---

# Does CoreWeave charge for egress?

**Short answer:** Not on the terms its pricing page states in the Networking table: “Data transfer between CoreWeave and internet Free” and “Data transfer within CoreWeave Free.” The Storage section of the same page also says “no ingress, egress, or transfer fees,” and lists “Egress and Input Output Operations per Second - Free” on storage products.

## What CoreWeave's page says

> Data transfer between CoreWeave and internet Free

Source: [https://www.coreweave.com/pricing](https://www.coreweave.com/pricing), read 2026-11-29 (Networking pricing table).

> Data transfer within CoreWeave Free

Source: [https://www.coreweave.com/pricing](https://www.coreweave.com/pricing), read 2026-11-29 (Networking pricing table).

> With no ingress, egress, or transfer fees

Source: [https://www.coreweave.com/pricing](https://www.coreweave.com/pricing), read 2026-11-29 (Storage section).

> Egress and Input Output Operations per Second - Free

Source: [https://www.coreweave.com/pricing](https://www.coreweave.com/pricing), read 2026-11-29 (Storage product table).

A 2026-11-28 research read of the same URL quoted only the storage-section wording and noted that the statement sat in the storage section. A 2026-11-29 re-read of the same page also includes the Networking pricing table quoted above. This page does not claim the vendor changed a published rate; it records an official statement on the live page that was not in the earlier write-up.

## Scope

- The internet and intra-CoreWeave transfer lines are from the Networking table. The “no ingress, egress, or transfer fees” sentence and the “Egress and Input Output Operations per Second - Free” line are from the Storage section.
- A “Zero Egress Migration” line on the same site is about moving data to CoreWeave and is not used here as a statement about outbound instance transfer.
- Third-party egress tables are not used here.

## This vendor's rates in the Lantern Works feed

This vendor has no single-GPU H100 row in the snapshot. The H100 row below is the feed's 8-GPU on-demand instance (price is per GPU-hour). The other row is this vendor's lowest single-GPU on-demand rate in the snapshot, GH200 at $6.50/GPU-hr, and it is not an H100. Prices are a dated snapshot of the Lantern Works GPU price feed, last updated **Nov 30, 2026, 11:10 AM ET (2026-11-30 16:10 UTC)**, not today's verified prices. Each row has its own price date. **GPU-hour price only:** taxes and extra resources are not in these rates. Spot, community, marketplace and on-demand are kept in separate tables. Times labelled ET are America/New_York.

### On-demand

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| H100 | On-demand, 8-GPU instance | $6.155 | Nov 28, 2026, 12:59 PM ET | 8 (not a 1x row) | [Vendor page](https://www.coreweave.com/pricing) | No |
| GH200 | On-demand | $6.50 | Nov 28, 2026, 12:59 PM ET | 1 | [Vendor page](https://www.coreweave.com/pricing) | No |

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
