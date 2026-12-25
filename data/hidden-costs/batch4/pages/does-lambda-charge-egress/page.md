---
title: "Does Lambda charge for egress? (read Nov 29, 2026)"
meta_description: "Lambda's instances page (read 2026-11-29) says “Transparent pricing with no egress fees.” Quotes, scope, and this vendor's H100 rates."
slug: /hidden-costs/does-lambda-charge-egress/
h1: "Does Lambda charge for egress?"
feed_updated_at: 2026-12-25T04:30:04Z
vendor_pages_read: 2026-11-29
---

# Does Lambda charge for egress?

**Short answer:** Not on the terms its instances page states. That page says “Transparent pricing with no egress fees.” The same page also has a storage bullet about keeping files attached between sessions without incurring egress fees; that bullet is about that storage feature, not a separate price list.

## What Lambda's page says

> Transparent pricing with no egress fees.

Source: [https://lambda.com/instances](https://lambda.com/instances), read 2026-11-29 (instances page (lambda.ai/instances redirects here)).

> Keep datasets, checkpoints, and outputs attached between sessions and scale up or down without re-uploading data or incurring egress fees.

Source: [https://lambda.com/instances](https://lambda.com/instances), read 2026-11-29 (Easy storage bullet, same page).

A 2026-11-28 research read quoted “Transparent pricing with no egress fees.” from https://lambda.ai/instances. A 2026-11-29 fetch of that URL redirected to https://lambda.com/instances, where the same sentence is still present. A re-read of https://lambda.com/pricing on 2026-11-29 has no egress statement; this page cites the instances page.

## Scope

- The no-egress-fee sentence is on the GPU instances page, not on lambda.com/pricing.
- The storage bullet is quoted only as it appears, about attached storage between sessions.
- Third-party egress tables are not used here.

## This vendor's rates in the Lantern Works feed

This vendor's single-GPU H100 rows in the snapshot (all of them, not a hand-picked subset). Prices are a dated snapshot of the Lantern Works GPU price feed, last updated **Dec 24, 2026, 11:30 PM ET (2026-12-25 04:30 UTC)**, not today's verified prices. Each row has its own price date. **GPU-hour price only:** taxes and extra resources are not in these rates. Spot, community, marketplace and on-demand are kept in separate tables. Times labelled ET are America/New_York.

### On-demand

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| H100 PCIe | On-demand instance (1x GPU) | $3.79 | Dec 24, 2026, 12:06 PM ET | 1 | [Vendor page](https://lambda.com/pricing) | No |
| H100 SXM | On-demand instance (1x GPU) | $4.89 | Dec 24, 2026, 12:06 PM ET | 1 | [Vendor page](https://lambda.com/pricing) | No |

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
