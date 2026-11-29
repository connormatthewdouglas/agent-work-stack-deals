---
title: "True cost of 100 hours on an H100: GPU rate plus egress and storage (Nov 28, 2026)"
meta_description: "What 100 GPU-hours on one H100 costs once egress and storage are counted, for a set of 7 providers whose egress and storage terms we cite, one standard on-demand H100 row each; other tracked H100 rows aren't priced here. Stated assumptions, feed dated 2026-11-28, vendor pages cited. Lowest fully priced total of these 7: $299.00. Community and marketplace tiers are listed separately."
slug: /hidden-costs/h100-100-hour-true-cost/
h1: "True cost of 100 hours on an H100: GPU rate plus egress and storage (Nov 28, 2026)"
feed_updated_at: 2026-11-28T20:40:25Z
vendor_pages_read: 2026-11-28
---

# True cost of 100 hours on an H100: GPU rate plus egress and storage (Nov 28, 2026)

On this page's set of 7 providers (one standard on-demand H100 row each, whose egress and storage terms we cite), an H100 is listed at $2.50 to $4.41 an hour; that is the range of these 7, not of every tracked H100 row, and it is not the whole bill. Community Cloud and marketplace tiers, some of them lower, are listed separately and are not in that range. Other tracked H100 rows aren't priced here. This page prices one example job, **100 GPU-hours on 1 H100**, with the extra costs that vendors' own pages state. It is a worked example, not a quote.

## Assumptions (read these first)

- **100 GPU-hours on 1 GPU**, billed while running. The main table, the intro range, and any “cheapest” wording on this page cover a set of 7 providers whose egress and storage terms we cite, one standard on-demand H100 row each; other tracked H100 rows aren't priced here. Spot and interruptible rates are not used here (see [spot interruptions](/hidden-costs/spot-interruption-verda-saladcloud/)).
- **Egress: 100 GB downloaded out of the instance.** An assumption, not a typical figure. Where a vendor's page says no egress fee, egress is $0.00. Where egress is not published, the cell says n/a and no total is shown.
- **Storage: 100 GB kept for one month** (an assumption) at the vendor's published rate, or $0.00 where the vendor says that amount is included. Where the feed has no storage rate for the row, storage is n/a and no total is shown.
- **Compute** is the feed's GPU-hour rate × 100. Prices are a dated snapshot of the Lantern Works GPU price feed (last updated **Nov 28, 2026, 3:40 PM ET (2026-11-28 20:40 UTC)**), not today's verified prices; each row has its own price date. Egress and storage text is from vendor pages (egress read 2026-11-28; storage text carries its own check date below).
- Not included: taxes, extra vCPU/RAM, snapshots, network storage tiers, other regions, free-credit offers. “Cheapest” on this page means cheapest of these 7, counting only rows where every part is known.
- H100 variants differ (SXM, PCIe); compare within a form factor where it matters. Times labelled ET are America/New_York.

## Result

| Vendor | H100 variant · tier | $/GPU-hr | Price date (ET) | Compute (100 h) | Egress (100 GB out) | Storage (100 GB, 1 month) | Total | Referral |
|---|---|---|---|---|---|---|---|---|
| Hyperstack | H100 PCIe · On-demand | $2.50 | Nov 28, 2026, 12:59 PM ET | $250.00 | $0.00 | n/a | n/a | No |
| Civo | H100 SXM · On-demand | $2.99 | Nov 28, 2026, 12:59 PM ET | $299.00 | $0.00 | $0.00 | $299.00 | No |
| RunPod | H100 PCIe · On-demand (Secure Cloud) | $2.89 | Nov 28, 2026, 1:00 PM ET | $289.00 | $0.00 | $10.00 | $299.00 | Yes |
| Thunder Compute | H100 SXM · On-demand | $3.20 | Nov 28, 2026, 1:02 PM ET | $320.00 | $0.00 | $0.00 | $320.00 | Yes |
| Jarvislabs | H100 SXM · On-demand | $3.49 | Nov 28, 2026, 12:59 PM ET | $349.00 | n/a | $10.00 | n/a | No |
| Oblivus | H100 PCIe · On-demand | $3.50 | Nov 28, 2026, 1:00 PM ET | $350.00 | n/a | $0.00 | n/a | No |
| DigitalOcean GPU Droplets | H100 · On-demand | $4.41 | Nov 28, 2026, 12:59 PM ET | $441.00 | $0.00 | n/a | n/a | No |

Cheapest total of these 7, counting only the rows where every part is known: **Civo (H100 SXM, On-demand) and RunPod (H100 PCIe, On-demand (Secure Cloud)) tie at $299.00**. The lowest compute-only rate in this table is Hyperstack at $2.50/GPU-hr, but its total is n/a because its storage rate is not in the feed. On compute alone RunPod's H100 PCIe ($2.89/GPU-hr) is below Civo's H100 SXM ($2.99/GPU-hr); once RunPod's 100 GB of container disk is added, the two totals are $299.00 and $299.00. Different form factors (PCIe vs SXM) are being compared there.

## Community and marketplace tiers

The two rows below are the lowest community and marketplace H100 rows in the feed; they sit outside this page's set of 7, so they are not used for the intro range or for any “cheapest” claim on this page. The feed has others, for example RunPod Community Cloud H100 SXM at $2.69 and H100 NVL at $2.59, and Lium H100 SXM Marketplace secure node at $3.20 (feed last updated Nov 28, 2026, 3:40 PM ET (2026-11-28 20:40 UTC)).

| Vendor | H100 variant · tier | $/GPU-hr | Price date (ET) | Compute (100 h) | Egress (100 GB out) | Storage (100 GB, 1 month) | Total | Referral |
|---|---|---|---|---|---|---|---|---|
| RunPod | H100 PCIe · On-demand (Community Cloud) | $1.99 | Nov 28, 2026, 1:00 PM ET | $199.00 | n/a | n/a | n/a | Yes |
| Lium | H100 PCIe · Marketplace secure node | $1.90 | Nov 28, 2026, 3:40 PM ET | $190.00 | n/a | n/a | n/a | No |

RunPod's Community Cloud row is a referral, and its offer_type in the feed is credit-only (`credit_only_referral`). Community Cloud egress and storage are not assumed to match Secure Cloud; no source on that row states that those terms cover Community Cloud, so egress, storage and the total are n/a (compute only: $199.00). Lium's marketplace row has no published statement found as of 2026-11-28 for egress and no storage rate in the feed, so only the compute subtotal ($190.00) is shown.

## Where each cost comes from

- **Hyperstack** ([price source](https://www.hyperstack.cloud/gpu-pricing)): egress: "Egress/Ingress traffic: Free"; "no additional charges for bandwidth or data transfer" ([https://www.hyperstack.cloud/gpu-pricing](https://www.hyperstack.cloud/gpu-pricing); read 2026-11-28). Storage: storage rate not in the feed for this row, so no storage figure is shown.
- **Civo** ([price source](https://www.civo.com/pricing)): egress: "Data Transfer: Egress and Ingress fees – Free & unlimited" ([https://www.civo.com/pricing](https://www.civo.com/pricing); read 2026-11-28). Storage: 200GB NVMe included in the 1-GPU size. [vendor page](https://www.civo.com/pricing) (vendor text last checked 2026-10-30).
- **RunPod** ([price source](https://www.runpod.io/pricing)): egress: "no fees for data ingress or egress"; billing: "no fees for data transfer" ([https://docs.runpod.io/pods/pricing](https://docs.runpod.io/pods/pricing); [https://docs.runpod.io/accounts-billing/billing](https://docs.runpod.io/accounts-billing/billing); read 2026-11-28). Storage: Container disk $0.10/GB/mo; volume disk $0.10/GB/mo running, $0.20/GB/mo idle; network storage $0.07/GB/mo under 1 TB, $0.05/GB/mo over 1 TB. [vendor page](https://www.runpod.io/pricing) (vendor text last checked 2026-10-27).
- **Thunder Compute** ([price source](https://www.thundercompute.com/pricing)): egress: "Data egress: No egress fees $0.00/GB" ([https://www.thundercompute.com/pricing](https://www.thundercompute.com/pricing); read 2026-11-28). Storage: Instance disk: first 100 GB per GPU included, then $0.219/GB/mo while running; snapshots $0.05/GB/mo. [vendor page](https://www.thundercompute.com/pricing) (vendor text last checked 2026-10-27).
- **Jarvislabs** ([price source](https://jarvislabs.ai/pricing)): egress: "Egress: Moving data out of your instances within the region. Free in-region". Only in-region egress is stated; out-of-region is not, so egress and the total are n/a ([https://jarvislabs.ai/pricing](https://jarvislabs.ai/pricing); read 2026-11-28). Storage: Disks & filesystems $0.10 /GB · month (pricing page). [vendor page](https://jarvislabs.ai/pricing) (vendor text last checked 2026-10-30).
- **Oblivus** ([price source](https://oblivus.com/pricing/)): egress: no published statement found as of 2026-11-28 ([https://oblivus.com/pricing/](https://oblivus.com/pricing/); read 2026-11-28). Storage: Prices are all-in, including vCPUs, RAM and storage (pricing page). [vendor page](https://oblivus.com/pricing/) (vendor text last checked 2026-10-30).
- **DigitalOcean GPU Droplets** ([price source](https://www.digitalocean.com/pricing/gpu-droplets)): egress: GPU Droplets include 10,000–15,000 GiB transfer (e.g. H100/H200/MI300X: 15,000 GiB). Overage $0.01/GiB (Droplet bandwidth rule) ([https://www.digitalocean.com/pricing/gpu-droplets](https://www.digitalocean.com/pricing/gpu-droplets); [https://docs.digitalocean.com/platform/billing/bandwidth/](https://docs.digitalocean.com/platform/billing/bandwidth/); read 2026-11-28). Storage: storage rate not in the feed for this row, so no storage figure is shown.

## Referral disclosure

Rows marked Yes use a vendor referral link in the feed (the feed's referral vendors are RunPod, Thunder Compute, Ucartz, Vast.ai; only those marked Yes have a row here). Lantern Works may earn a commission if you sign up through them. That never changes the price you pay, and affiliate status is not a ranking factor. See the [affiliate disclosure](https://thelanternworks.com/disclosure/). For all 34 vendors' egress statements, see the [egress hub](/hidden-costs/gpu-egress-fees/).

## Data and license

- Price data: [Lantern Works GPU price feed](https://thelanternworks.com/api/v1/gpu-prices.json), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Attribution: Lantern Works (https://thelanternworks.com).
- Egress and storage statements: each vendor's own pages as linked.
- Found a wrong price or statement? [Report it](https://thelanternworks.com/report-price/).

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

### Example call: a sourced H100 job cost

After install, call `estimate_job_cost` with `{ "gpu_family": "H100", "gpus_per_job": 1, "job_hours": 100, "allow_interruptible": false }`. It returns the compute subtotal among tracked providers with assumptions and missing costs listed; add egress and storage from the table above.

JSON without an MCP client: [gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json), [history.json](https://thelanternworks.com/api/v1/gpu-prices/history.json), and the [API docs](https://thelanternworks.com/api/).
