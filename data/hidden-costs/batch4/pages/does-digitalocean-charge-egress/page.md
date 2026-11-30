---
title: "Does DigitalOcean charge for egress? (read Nov 29, 2026)"
meta_description: "DigitalOcean GPU Droplets include a transfer allowance (15,000 GiB on the H100 plan). Extra outbound transfer is $0.01/GiB. Read 2026-11-29."
slug: /hidden-costs/does-digitalocean-charge-egress/
h1: "Does DigitalOcean charge for egress?"
feed_updated_at: 2026-11-30T16:40:02Z
vendor_pages_read: 2026-11-29
---

# Does DigitalOcean charge for egress?

**Short answer:** Yes, beyond a published allowance. The GPU Droplets pricing page lists a transfer amount on each plan, including 15,000 GiB on the NVIDIA HGX H100 plan (and on H200, MI300X and MI325X) and 10,000 GiB on L40S, RTX 6000 Ada and RTX 4000 Ada. DigitalOcean's bandwidth docs say each Droplet plan includes free outbound data transfer and that additional outbound transfer is billed at $0.01 per GiB; inbound transfer to Droplets is free. Those docs discuss Droplet plans in general and do not use the words “GPU Droplets.”

## What DigitalOcean's page says

> Transfer 15,000 GiB

Source: [https://www.digitalocean.com/pricing/gpu-droplets](https://www.digitalocean.com/pricing/gpu-droplets), read 2026-11-29 (GPU Droplets pricing, including the NVIDIA HGX H100 plan (extracted table text)).

> Each Droplet plan includes an amount of free outbound data transfer. Additional outbound transfer is billed at $0.01 per GiB. Inbound transfer to Droplets is free.

Source: [https://docs.digitalocean.com/platform/billing/bandwidth/](https://docs.digitalocean.com/platform/billing/bandwidth/), read 2026-11-29 (Bandwidth billing docs, Droplets section).

A 2026-11-28 research read had the same $0.01/GiB overage and the 15,000 GiB allowance for H100/H200/MI300X. The 2026-11-29 re-read of the same GPU Droplets pricing page also lists 15,000 GiB on MI325X and 10,000 GiB on RTX 4000 Ada (as well as on L40S and RTX 6000 Ada). The bandwidth docs page itself is marked “Last verified 17 Nov 2026.”

## Scope

- The 15,000 GiB and 10,000 GiB figures are plan allowances on the GPU Droplets pricing page, not a promise that every GPU Droplet has the same amount.
- The $0.01/GiB overage sentence is the general Droplet bandwidth rule; the bandwidth docs do not separately name GPU Droplets.
- The docs also say transfer allowance is pooled at the team level and does not roll over; this page does not restate every pooling rule.
- Third-party egress tables are not used here.

## This vendor's rates in the Lantern Works feed

This vendor's single-GPU H100 rows in the snapshot (all of them, not a hand-picked subset). Prices are a dated snapshot of the Lantern Works GPU price feed, last updated **Nov 30, 2026, 11:40 AM ET (2026-11-30 16:40 UTC)**, not today's verified prices. Each row has its own price date. **GPU-hour price only:** taxes and extra resources are not in these rates. Spot, community, marketplace and on-demand are kept in separate tables. Times labelled ET are America/New_York.

### On-demand

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| H100 | On-demand | $4.41 | Nov 28, 2026, 12:59 PM ET | 1 | [Vendor page](https://www.digitalocean.com/pricing/gpu-droplets) | No |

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
