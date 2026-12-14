---
title: "Does RunPod charge for egress? (read Nov 29, 2026)"
meta_description: "RunPod's Pods pricing and billing docs (read 2026-11-29) say there are no fees for data ingress, egress, or data transfer. H100 rates included."
slug: /hidden-costs/does-runpod-charge-egress/
h1: "Does RunPod charge for egress?"
feed_updated_at: 2026-12-14T15:30:03Z
vendor_pages_read: 2026-11-29
---

# Does RunPod charge for egress?

**Short answer:** Not on the terms its Pods docs state. The Pods pricing doc says Pods are billed for compute and storage “with no fees for data ingress or egress.” The billing doc says compute and storage “are billed per second, with no fees for data transfer.” The public pricing page does not mention egress.

## What RunPod's page says

> Pods are billed by the second for compute and storage, with no fees for data ingress or egress.

Source: [https://docs.runpod.io/pods/pricing](https://docs.runpod.io/pods/pricing), read 2026-11-29 (Pods pricing doc).

> All compute and storage charges are billed per second, with no fees for data transfer.

Source: [https://docs.runpod.io/accounts-billing/billing](https://docs.runpod.io/accounts-billing/billing), read 2026-11-29 (Billing doc).

A 2026-11-28 research read quoted the same two documentation sentences. A re-read of https://www.runpod.io/pricing on 2026-11-29 still has no egress statement; this page cites the docs, not that pricing page.

## Scope

- The quoted sentences are about Pods (compute and storage billing). They do not name Secure Cloud or Community Cloud separately; this page does not assume the terms differ by cloud type, and it does not invent a split the docs do not make.
- The public pricing page is not the source of the no-fee claim.
- Third-party egress tables are not used here.

## This vendor's rates in the Lantern Works feed

This vendor's single-GPU H100 rows in the snapshot (all of them, not a hand-picked subset). Prices are a dated snapshot of the Lantern Works GPU price feed, last updated **Dec 14, 2026, 10:30 AM ET (2026-12-14 15:30 UTC)**, not today's verified prices. Each row has its own price date. **GPU-hour price only:** taxes and extra resources are not in these rates. Spot, community, marketplace and on-demand are kept in separate tables. Times labelled ET are America/New_York.

### On-demand

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| H100 PCIe | On-demand (Secure Cloud) | $2.89 | Dec 14, 2026, 10:02 AM ET | 1 | [Vendor page](https://www.runpod.io/pricing) | Yes |
| H100 NVL | On-demand (Secure Cloud) | $3.19 | Dec 14, 2026, 10:02 AM ET | 1 | [Vendor page](https://www.runpod.io/pricing) | Yes |
| H100 SXM | On-demand (Secure Cloud) | $4.39 | Dec 14, 2026, 10:02 AM ET | 1 | [Vendor page](https://www.runpod.io/pricing) | Yes |

### Community Cloud (non-interruptible in the feed; listed separately from on-demand and from spot)

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| H100 PCIe | On-demand (Community Cloud) | $1.99 | Dec 14, 2026, 10:02 AM ET | 1 | [Vendor page](https://www.runpod.io/pricing) | Yes |
| H100 NVL | On-demand (Community Cloud) | $2.59 | Dec 14, 2026, 10:02 AM ET | 1 | [Vendor page](https://www.runpod.io/pricing) | Yes |
| H100 SXM | On-demand (Community Cloud) | $2.69 | Dec 14, 2026, 10:02 AM ET | 1 | [Vendor page](https://www.runpod.io/pricing) | Yes |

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
