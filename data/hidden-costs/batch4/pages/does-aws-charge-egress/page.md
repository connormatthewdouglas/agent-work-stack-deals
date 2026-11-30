---
title: "Does AWS charge for egress? (read Nov 29, 2026)"
meta_description: "AWS charges for data transfer out. 100 GB/month is free (except China and GovCloud). N. Virginia internet-out rates start at $0.09/GB. Read 2026-11-29."
slug: /hidden-costs/does-aws-charge-egress/
h1: "Does AWS charge for egress?"
feed_updated_at: 2026-11-30T04:10:06Z
vendor_pages_read: 2026-11-29
---

# Does AWS charge for egress?

**Short answer:** Yes. The EC2 on-demand pricing page says AWS customers receive 100 GB of free data transfer out to the internet each month, aggregated across all AWS services and regions except China and GovCloud. Beyond that, internet-out rates vary by region. This page quotes only US East (N. Virginia) from AWS's own data-transfer price map: $0.09/GB for the next 10 TB, then $0.085, $0.07 and $0.05/GB in the later tiers.

## What AWS's page says

> AWS customers receive 100 GB of free data transfer out to the internet free each month, aggregated across all AWS Services and Regions (except China and GovCloud).

Source: [https://aws.amazon.com/ec2/pricing/on-demand/](https://aws.amazon.com/ec2/pricing/on-demand/), read 2026-11-29 (Data Transfer section).

US East (N. Virginia) internet-out tiers from AWS's official data-transfer price map ([datatransfer.json](https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/datatransfer/USD/current/datatransfer.json)), read 2026-11-29. The map file's own publication stamp is 2026-11-19 10:58:41 UTC.

- Next 10 TB (map starting range 0 GB, ending 10240 GB): $0.09/GB
- Next 40 TB (starting range 10240 GB, ending 51200 GB): $0.085/GB
- Next 100 TB (starting range 51200 GB, ending 153600 GB): $0.07/GB
- Greater than 150 TB (starting range 153600 GB): $0.05/GB


A 2026-11-28 research read had the same 100 GB/month free wording and the same US East (N. Virginia) tier prices from the same official price map. A 2026-11-29 re-read matches those figures. The price-map file's own publication stamp is 2026-11-19 (ingestion 2026-11-20). The static HTML of the EC2 page does not include the $0.09 table as extractable text; those rates are taken from the official map, not invented from a screenshot.

## Scope

- The 100 GB monthly free transfer is the EC2 page's own wording and excludes China and GovCloud.
- The $0.09 / $0.085 / $0.07 / $0.05 figures are US East (N. Virginia) “DataTransfer External Outbound” tiers only. Other regions have their own rows in the same map and are not quoted here.
- Inter-region transfer is a separate charge and is not priced on this page.
- This feed snapshot has no AWS H100 row; the compute table below is the feed's only AWS row (an A10G instance in US East (N. Virginia)), not an H100.
- Third-party egress tables are not used here.

## This vendor's rates in the Lantern Works feed

This vendor has no H100 row in the snapshot. The rows below are this vendor's tracked rates in the feed, not H100. Prices are a dated snapshot of the Lantern Works GPU price feed, last updated **Nov 29, 2026, 11:10 PM ET (2026-11-30 04:10 UTC)**, not today's verified prices. Each row has its own price date. **GPU-hour price only:** taxes and extra resources are not in these rates. Spot, community, marketplace and on-demand are kept in separate tables. Times labelled ET are America/New_York.

### On-demand

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| A10G | On-demand EC2 instance g5.xlarge (1x A10G, 4 vCPU, 16 GiB, 250 GB NVMe; whole-instance price), US East (N. Virginia) | $1.006 | Nov 28, 2026, 12:59 PM ET | 1 | [Vendor page](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/us-east-1/index.csv) | No |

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
