---
title: "Does Vast.ai charge for egress? (read Nov 29, 2026)"
meta_description: "Vast.ai docs (read 2026-11-29) say data transfer costs vary by host, cover upload and download, and are charged per byte. No single rate."
slug: /hidden-costs/does-vast-ai-charge-egress/
h1: "Does Vast.ai charge for egress?"
feed_updated_at: 2026-12-14T15:37:55Z
vendor_pages_read: 2026-11-29
---

# Does Vast.ai charge for egress?

**Short answer:** Yes, but not at a single published rate. The docs say data transfer costs vary by host, include both upload and download traffic, and that charges apply per byte transferred. They tell you to review bandwidth rates during instance selection.

## What Vast.ai's page says

> Data transfer costs vary by host and include both upload and download traffic. Charges apply per byte transferred.

Source: [https://docs.vast.ai/guides/instances/pricing](https://docs.vast.ai/guides/instances/pricing), read 2026-11-29 (Bandwidth section).

> Review bandwidth rates during instance selection as these can significantly impact total costs for data-intensive workloads.

Source: [https://docs.vast.ai/guides/instances/pricing](https://docs.vast.ai/guides/instances/pricing), read 2026-11-29 (Bandwidth section).

A 2026-11-28 research read quoted the same “vary by host” / “per byte transferred” wording from https://docs.vast.ai/documentation/instances/pricing. A 2026-11-29 fetch of that URL redirected to https://docs.vast.ai/guides/instances/pricing; the wording is unchanged.

## Scope

- There is no single $/GB figure on the cited docs page. This page does not invent one, and it does not use per-offer API rates as a vendor-wide price.
- Third-party egress tables are not used here.

## This vendor's rates in the Lantern Works feed

This vendor has no H100 row in the snapshot. The rows below are this vendor's tracked rates in the feed, not H100. Prices are a dated snapshot of the Lantern Works GPU price feed, last updated **Dec 14, 2026, 10:37 AM ET (2026-12-14 15:37 UTC)**, not today's verified prices. Each row has its own price date. **GPU-hour price only:** taxes and extra resources are not in these rates. Spot, community, marketplace and on-demand are kept in separate tables. Times labelled ET are America/New_York.

### Marketplace

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| RTX 4090 | Marketplace on-demand (verified; median per GPU) | $0.4326 | Dec 14, 2026, 10:04 AM ET | 1 | [Vendor page](https://console.vast.ai/api/v0/bundles/?q=%7B%22gpu_name%22%3A%7B%22eq%22%3A%22RTX%204090%22%7D%2C%22rentable%22%3A%7B%22eq%22%3Atrue%7D%2C%22rented%22%3A%7B%22eq%22%3Afalse%7D%2C%22verified%22%3A%7B%22eq%22%3Atrue%7D%2C%22type%22%3A%22on-demand%22%2C%22limit%22%3A1000%7D) | Yes |
| A100 SXM | Marketplace on-demand (verified; median per GPU) | $1.4006 | Dec 14, 2026, 10:04 AM ET | 1 | [Vendor page](https://console.vast.ai/api/v0/bundles/?q=%7B%22gpu_name%22%3A%7B%22eq%22%3A%22A100%20SXM4%22%7D%2C%22rentable%22%3A%7B%22eq%22%3Atrue%7D%2C%22rented%22%3A%7B%22eq%22%3Afalse%7D%2C%22verified%22%3A%7B%22eq%22%3Atrue%7D%2C%22type%22%3A%22on-demand%22%2C%22limit%22%3A1000%7D) | Yes |

## Referral disclosure

Some rows in the feed link to a vendor with a referral link: RunPod, Thunder Compute, Ucartz, Vast.ai. This vendor's rows above use a referral link, and the feed marks their offer_type as standard referral. Lantern Works may earn a commission if you sign up through them. That never changes the price you pay, and affiliate status is not a ranking factor. See the [affiliate disclosure](https://thelanternworks.com/disclosure/).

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
