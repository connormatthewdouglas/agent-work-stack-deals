---
title: "Does Verda charge for egress? (read Nov 29, 2026)"
meta_description: "No published statement found as of 2026-11-29 for Verda instance egress. Object storage egress is stated as free; that is storage, not instances."
slug: /hidden-costs/does-verda-charge-egress/
h1: "Does Verda charge for egress?"
feed_updated_at: 2026-11-30T15:20:17Z
vendor_pages_read: 2026-11-29
---

# Does Verda charge for egress?

**Short answer:** No published statement found as of 2026-11-29 for GPU-instance egress. The pricing and billing docs pages re-read on that date do not state an instance egress fee or a no-fee policy. Verda's object-storage page does say egress, ingress and API requests are free; that statement is about object storage, not instances.

## What Verda's page says

> Pay for the data you store. Egress, ingress and API requests are free, with no subscription or minimum commitment.

Source: [https://verda.com/object-storage](https://verda.com/object-storage), read 2026-11-29 (object-storage page (storage, not instances)).

Re-read of the pricing page ([https://verda.com/pricing](https://verda.com/pricing), 2026-11-29): no published statement found as of 2026-11-29 for GPU-instance egress.

Re-read of the pricing and billing docs ([https://docs.verda.com/account/billing/pricing-and-billing/](https://docs.verda.com/account/billing/pricing-and-billing/), 2026-11-29): no published statement found as of 2026-11-29 for GPU-instance egress.

A 2026-11-28 research read also found no instance-egress statement on the pricing, docs or FAQ pages then fetched, and quoted the object-storage page as “Egress, ingress and API requests are free.” A 2026-11-29 re-read still finds no instance statement. The docs URL https://docs.verda.com/welcome-to-verda/pricing-and-billing/ now redirects to https://docs.verda.com/account/billing/pricing-and-billing/. The live object-storage sentence is slightly longer than the earlier excerpt but is the same policy.

## Scope

- “No published statement found as of 2026-11-29” means the instance pages and billing docs re-read did not mention GPU-instance egress. It does not mean instance egress is free.
- The object-storage quote is not applied to instances.
- Third-party pages that describe Verda egress are not used here.

## This vendor's rates in the Lantern Works feed

This vendor's single-GPU H100 rows in the snapshot (all of them, not a hand-picked subset). Prices are a dated snapshot of the Lantern Works GPU price feed, last updated **Nov 30, 2026, 10:20 AM ET (2026-11-30 15:20 UTC)**, not today's verified prices. Each row has its own price date. **GPU-hour price only:** taxes and extra resources are not in these rates. Spot, community, marketplace and on-demand are kept in separate tables. Times labelled ET are America/New_York.

### On-demand

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| H100 SXM | On-demand instance (1x GPU) | $5.508 | Nov 30, 2026, 10:09 AM ET | 1 | [Vendor page](https://verda.com/pricing) | No |

### Spot / interruptible

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| H100 SXM | Spot instance (1x GPU) | $2.754 | Nov 30, 2026, 10:09 AM ET | 1 | [Vendor page](https://verda.com/pricing) | No |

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
