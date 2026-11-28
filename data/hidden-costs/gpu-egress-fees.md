---
title: "Do GPU cloud providers charge for egress? 34 vendors checked (Nov 28, 2026)"
meta_description: "Egress fees for 34 GPU rental vendors: 14 state no egress fee, 9 publish a price or allowance, 1 is free in-region only (out-of-region not stated), 10 have no published statement found. Each claim cites the vendor's own page, read 2026-11-28."
slug: /hidden-costs/gpu-egress-fees/
h1: "Do GPU cloud providers charge for egress? 34 vendors checked (Nov 28, 2026)"
feed_updated_at: 2026-11-28T20:40:25Z
egress_read_date: 2026-11-28
---

# Do GPU cloud providers charge for egress? 34 vendors checked (Nov 28, 2026)

Egress is the fee some clouds charge to move data out of your instance. For GPU work it hits when you download checkpoints, datasets or outputs. Compute price per GPU-hour does not include it. This page lists what **34 GPU rental vendors** say about egress on their own pages.

**Result:** 14 of 34 state no egress fee for compute, 9 publish a price or a transfer allowance, 1 is free in-region only (out-of-region not stated), and 10 have no published statement found as of 2026-11-28. Vendors in the last group are not assumed to be free or paid.

## How to read this

- **Source and date:** every vendor claim below is taken from the vendor's own page (linked) as read on 2026-11-28 (Lantern Works research read, not a live check). Vendor pages change; confirm on the page before you spend. No third-party price tables are used.
- **"No published statement found as of 2026-11-28"** means the page or docs read did not mention GPU-instance egress. It does not mean egress is free.
- **Free** here means the vendor's page says no egress fee. Some entries are partial (see the Caveat column).
- **Free in-region only** means the vendor's page states in-region egress is free and does not state an out-of-region rate. That is not treated as “no egress fee”.
- **Spot vs on-demand:** the egress statements below are vendor-wide policies and are not split by tier; the H100 table at the end keeps the on-demand rates separate.
- Times labelled ET are America/New_York.

## States no egress fee (14)

| Vendor | What the vendor's page says (read 2026-11-28) | Caveat | Vendor page(s) |
|---|---|---|---|
| Beam | "There are no egress or bandwidth fees on any plan." | — | [https://www.beam.cloud/pricing](https://www.beam.cloud/pricing) |
| Cirrascale | "no ingress/egress data fees"; "No egress or ingress data transfer fees" | — | [https://www.cirrascale.com/pricing](https://www.cirrascale.com/pricing); [https://www.cirrascale.com/](https://www.cirrascale.com/) |
| Civo | "Data Transfer: Egress and Ingress fees – Free & unlimited" | — | [https://www.civo.com/pricing](https://www.civo.com/pricing) |
| CloudRift | "no egress charges"; "no separate egress, ingress, or API-call charges" | — | [https://www.cloudrift.ai/pricing](https://www.cloudrift.ai/pricing) |
| CoreWeave | "no ingress, egress, or transfer fees"; "Egress … Free" | Stated in the storage section of the pricing page. | [https://www.coreweave.com/pricing](https://www.coreweave.com/pricing) |
| Hyperstack | "Egress/Ingress traffic: Free"; "no additional charges for bandwidth or data transfer" | — | [https://www.hyperstack.cloud/gpu-pricing](https://www.hyperstack.cloud/gpu-pricing) |
| Lambda | "Transparent pricing with no egress fees." | — | [https://lambda.ai/instances](https://lambda.ai/instances) |
| Nebius | "Networking: Egress/Ingress traffic – Free". Object storage Standard egress $0.015/GiB | Compute networking is free per the page; object storage Standard egress is a separate $0.015/GiB line. | [https://nebius.com/prices](https://nebius.com/prices) |
| OVHcloud (US) | Price data on the page: "Outgoing public traffic … included, $0" for US regions | US regions only; other regions were not checked, and some non-US regions are metered. | [https://us.ovhcloud.com/public-cloud/prices/](https://us.ovhcloud.com/public-cloud/prices/) |
| Runpod | "no fees for data ingress or egress"; billing: "no fees for data transfer" | — | [https://docs.runpod.io/pods/pricing](https://docs.runpod.io/pods/pricing); [https://docs.runpod.io/accounts-billing/billing](https://docs.runpod.io/accounts-billing/billing) |
| Salad (SaladCloud) | "Bandwidth is not metered" (SaladCloud docs FAQ) | — | [https://docs.salad.com/llms-full.txt](https://docs.salad.com/llms-full.txt); [https://docs.salad.com/container-engine/explanation/billing-pricing/billing](https://docs.salad.com/container-engine/explanation/billing-pricing/billing) |
| Spheron | FAQ: price "covers … network bandwidth … There are no hidden fees or surcharges." | The FAQ says the price covers network bandwidth with no hidden fees; the page does not use the word “egress”. | [https://www.spheron.network/pricing/](https://www.spheron.network/pricing/) |
| TensorDock | "no ingress/egress fees" | — | [https://www.tensordock.com/](https://www.tensordock.com/) |
| Thunder Compute | "Data egress: No egress fees $0.00/GB" | — | [https://www.thundercompute.com/pricing](https://www.thundercompute.com/pricing) |

## Free in-region only; out-of-region not stated (1)

| Vendor | What the vendor's page says (read 2026-11-28) | Caveat | Vendor page(s) |
|---|---|---|---|
| Jarvislabs | "Egress: Moving data out of your instances within the region. Free in-region" | Free in-region; out-of-region egress is not stated. | [https://jarvislabs.ai/pricing](https://jarvislabs.ai/pricing) |

## Publishes a price or allowance (9)

| Vendor | What the vendor's page says (read 2026-11-28) | Caveat | Vendor page(s) |
|---|---|---|---|
| AWS | First 100 GB/mo free (all services). Internet out from US East (N. Virginia): $0.09/GB next 10 TB → $0.085 next 40 TB → $0.07 next 100 TB → $0.05 over 150 TB | — | [https://aws.amazon.com/ec2/pricing/on-demand/](https://aws.amazon.com/ec2/pricing/on-demand/); [https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/datatransfer/USD/current/datatransfer.json](https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/datatransfer/USD/current/datatransfer.json) |
| Azure | Internet egress (Microsoft network), from N. America/Europe: first 100 GB/mo free, then $0.087/GB next 10 TB (tiers down to $0.08). ISP-routing option from $0.08/GB | — | [https://azure.microsoft.com/en-us/pricing/details/bandwidth/](https://azure.microsoft.com/en-us/pricing/details/bandwidth/) |
| DigitalOcean (GPU Droplets) | GPU Droplets include 10,000–15,000 GiB transfer (e.g. H100/H200/MI300X: 15,000 GiB). Overage $0.01/GiB (Droplet bandwidth rule) | Transfer allowance per Droplet; overage rate comes from DigitalOcean's Droplet bandwidth docs. | [https://www.digitalocean.com/pricing/gpu-droplets](https://www.digitalocean.com/pricing/gpu-droplets); [https://docs.digitalocean.com/platform/billing/bandwidth/](https://docs.digitalocean.com/platform/billing/bandwidth/) |
| E2E Networks | Pricing page: "Data transfer charged at $0.045/GB" (₹3.00/GB), listed next to object storage and CDN | Listed next to object storage and CDN; unclear whether it applies to GPU nodes. | [https://www.e2enetworks.com/pricing](https://www.e2enetworks.com/pricing) |
| Koyeb | 1 TB/mo included on plans; extra bandwidth $0.02/GB (EU/US), $0.04/GB (Asia). FAQ also says outbound "not charged yet … 100GB free, then $0.04/GB" | Koyeb's pricing page and FAQ differ; the pricing page is cited. | [https://www.koyeb.com/pricing](https://www.koyeb.com/pricing); [https://www.koyeb.com/docs/faqs/pricing](https://www.koyeb.com/docs/faqs/pricing) |
| Modal | Network egress $0.04/GiB. Included: 1 TiB/mo (Starter), 10 TiB (Team), 100 TiB (Enterprise) | — | [https://modal.com/pricing](https://modal.com/pricing) |
| Nova Cloud | "Bandwidth – $2.00/TB" (not included in the listed GPU prices) | — | [https://nova-cloud.ai/](https://nova-cloud.ai/) |
| Ucartz | Bandwidth allowance and port speed listed per plan | Per-plan bandwidth allowance and port speed; no per-GB overage found. | [https://www.ucartz.com/gpu-dedicated-servers](https://www.ucartz.com/gpu-dedicated-servers) |
| Vast.ai | "Data transfer costs vary by host and include both upload and download traffic. Charges apply per byte transferred." Shown per offer | No single rate; shown per offer and varies by host. | [https://docs.vast.ai/documentation/instances/pricing](https://docs.vast.ai/documentation/instances/pricing) |

## No published statement found (10)

| Vendor | What the vendor's page says (read 2026-11-28) | Caveat | Vendor page(s) |
|---|---|---|---|
| 99stack | no published statement found as of 2026-11-28 | — | [https://www.99stack.com/products/nvme-vps-gpu-nvidia-h100](https://www.99stack.com/products/nvme-vps-gpu-nvidia-h100) |
| Clore.ai | no published statement found as of 2026-11-28 | A host marketplace; nothing found on the marketplace or docs pages read. | [https://clore.ai/marketplace](https://clore.ai/marketplace); [https://docs.clore.ai/guides/getting-started/pricing](https://docs.clore.ai/guides/getting-started/pricing) |
| Hot Aisle | no published statement found as of 2026-11-28 (Pricing page lists GPU rates only; no egress statement found) | — | [https://hotaisle.xyz/pricing/](https://hotaisle.xyz/pricing/) |
| Lium | no published statement found as of 2026-11-28 (No egress statement found on pricing or docs. Lium's blog discusses *other clouds'* egress) | — | [https://lium.io/pricing](https://lium.io/pricing); [https://docs.lium.io/](https://docs.lium.io/) |
| Novita AI | no published statement found as of 2026-11-28 (No egress statement on the GPU instance or pricing pages fetched) | — | [https://novita.ai/gpu-instance/gpu/rtx-4090](https://novita.ai/gpu-instance/gpu/rtx-4090) |
| Oblivus | no published statement found as of 2026-11-28 (Pricing page lists GPU rates and network speeds (100 Gbps Ethernet) but no egress price) | — | [https://oblivus.com/pricing/](https://oblivus.com/pricing/) |
| Runc.ai | no published statement found as of 2026-11-28 | — | [https://www.runc.ai/gpu/rtx-4090/](https://www.runc.ai/gpu/rtx-4090/) |
| Runcrate | no published statement found as of 2026-11-28 | — | [https://www.runcrate.ai/](https://www.runcrate.ai/) |
| SimplePod | no published statement found as of 2026-11-28 | — | [https://simplepod.ai/pricing](https://simplepod.ai/pricing) |
| Verda (ex-DataCrunch) | no published statement found as of 2026-11-28 (Instance egress isn't stated on the pricing, docs or FAQ pages fetched. Object storage: "Egress, ingress and API requests are free") | Instance egress is not stated. Verda's object-storage page says egress, ingress and API requests are free; that is storage, not instances. | [https://verda.com/pricing](https://verda.com/pricing); [https://verda.com/object-storage](https://verda.com/object-storage); [https://docs.verda.com/welcome-to-verda/pricing-and-billing/](https://docs.verda.com/welcome-to-verda/pricing-and-billing/) |

## Egress status next to H100 on-demand rates

Single-GPU on-demand H100 rows from the Lantern Works GPU price feed, last updated **Nov 28, 2026, 3:40 PM ET (2026-11-28 20:40 UTC)** (a dated snapshot, not today's verified prices). Each rate has its own price date. **GPU-hour price only:** egress, storage, extra vCPU/RAM and taxes are not in these rates. "Cheapest" anywhere on this site means cheapest among tracked providers.

| Vendor | H100 variant | Tier | $/GPU-hr | Price date (ET) | Source | Referral | Egress status (table above) |
|---|---|---|---|---|---|---|---|
| Hyperstack | H100 PCIe | On-demand | $2.50 | Nov 28, 2026, 12:59 PM ET | [Vendor page](https://www.hyperstack.cloud/gpu-pricing) | No | States no egress fee |
| Hyperstack | H100 NVLink | On-demand | $2.60 | Nov 28, 2026, 12:59 PM ET | [Vendor page](https://www.hyperstack.cloud/gpu-pricing) | No | States no egress fee |
| 99Stack Cloud | H100 | On-demand | $2.8767 | Nov 28, 2026, 12:58 PM ET | [Vendor page](https://www.99stack.com/products/nvme-vps-gpu-nvidia-h100) | No | No published statement found |
| RunPod | H100 PCIe | On-demand (Secure Cloud) | $2.89 | Nov 28, 2026, 1:00 PM ET | [Vendor page](https://www.runpod.io/pricing) | Yes | States no egress fee |
| Civo | H100 SXM | On-demand | $2.99 | Nov 28, 2026, 12:59 PM ET | [Vendor page](https://www.civo.com/pricing) | No | States no egress fee |
| Hyperstack | H100 SXM | On-demand | $3.20 | Nov 28, 2026, 12:59 PM ET | [Vendor page](https://www.hyperstack.cloud/gpu-pricing) | No | States no egress fee |
| Thunder Compute | H100 SXM | On-demand | $3.20 | Nov 28, 2026, 1:02 PM ET | [Vendor page](https://www.thundercompute.com/pricing) | Yes | States no egress fee |
| Jarvislabs | H100 SXM | On-demand | $3.49 | Nov 28, 2026, 12:59 PM ET | [Vendor page](https://jarvislabs.ai/pricing) | No | Free in-region only; out-of-region not stated |
| Oblivus | H100 PCIe | On-demand | $3.50 | Nov 28, 2026, 1:00 PM ET | [Vendor page](https://oblivus.com/pricing/) | No | No published statement found |
| Lambda | H100 PCIe | On-demand instance (1x GPU) | $3.79 | Nov 28, 2026, 1:00 PM ET | [Vendor page](https://lambda.com/pricing) | No | States no egress fee |
| E2E Networks | H100 | On-demand | $3.99 | Nov 28, 2026, 12:59 PM ET | [Vendor page](https://www.e2enetworks.com/pricing) | No | Publishes a price or allowance |
| RunPod | H100 SXM | On-demand (Secure Cloud) | $4.39 | Nov 28, 2026, 1:00 PM ET | [Vendor page](https://www.runpod.io/pricing) | Yes | States no egress fee |
| DigitalOcean GPU Droplets | H100 | On-demand | $4.41 | Nov 28, 2026, 12:59 PM ET | [Vendor page](https://www.digitalocean.com/pricing/gpu-droplets) | No | Publishes a price or allowance |
| Nebius | H100 | On-demand | $4.50 | Nov 28, 2026, 1:00 PM ET | [Vendor page](https://nebius.com/prices) | No | States no egress fee |
| Lambda | H100 SXM | On-demand instance (1x GPU) | $4.89 | Nov 28, 2026, 1:00 PM ET | [Vendor page](https://lambda.com/pricing) | No | States no egress fee |
| Verda (formerly DataCrunch) | H100 SXM | On-demand instance (1x GPU) | $5.293 | Nov 28, 2026, 1:02 PM ET | [Vendor page](https://verda.com/pricing) | No | No published statement found |
| Lyceum | H100 | On-demand GPU (per GPU hour) | $6.19 | Nov 28, 2026, 1:51 PM ET | [Vendor page](https://lyceum.technology/resources/pricing/) | No | Not among the 34 vendors checked |

## Referral disclosure

Some rows in the feed link to the vendor with a referral link: RunPod, Thunder Compute, Ucartz, Vast.ai. Lantern Works may earn a commission if you sign up through them. That never changes the price you pay, and affiliate status is not a ranking factor. See the [affiliate disclosure](https://thelanternworks.com/disclosure/).

## Data and license

- Price data: [Lantern Works GPU price feed](https://thelanternworks.com/api/v1/gpu-prices.json), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Attribution: Lantern Works (https://thelanternworks.com).
- Egress statements: Lantern Works research read of each vendor's own pages on 2026-11-28.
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

### Example call: cheapest tracked H100 on-demand rates

After install, call `compare_gpu_prices` with `{ "gpu": "H100", "on_demand_only": true }`. It returns the GPU-hour rates only; check each vendor's egress above before you add data-transfer costs.

JSON without an MCP client: [gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json), [history.json](https://thelanternworks.com/api/v1/gpu-prices/history.json), and the [API docs](https://thelanternworks.com/api/).
