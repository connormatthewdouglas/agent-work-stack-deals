---
title: "EverXCloud GPU pricing: Premium, Marketplace, spot and fees (checked Dec 24, 2026)"
meta_description: "EverXCloud GPU rental prices per GPU-hour from its public price feed, checked 2026-12-24: Premium and Marketplace tiers, spot (interruptible) rates, billing, data transfer and storage terms."
slug: /reports/vendors/everxcloud/
slug_note: "Proposed. Vendor pages on the site use /reports/vendors/<slug>/ (e.g. /reports/vendors/thunder-compute/, /reports/vendors/vast/). EverXCloud is now live in the Lantern Works feed ({{EVERX_FEED_ROWS}} rows as of {{LW_FEED_UPDATED_AT}}); this profile covers the full EverXCloud catalog and terms from EverXCloud's direct pricing.json (2026-12-24T11:53:03Z)."
h1: "EverXCloud GPU pricing"
vendor_pages_read: 2026-12-24
everxcloud_pricing_feed_updated_at: 2026-12-24T11:53:03Z
lantern_works_feed_updated_at: "{{LW_FEED_UPDATED_AT}} (filled from the live feed at build time)"
status: "DRAFT (not published)."
---

# EverXCloud GPU pricing

**Short answer:** EverXCloud sells NVIDIA GPU rentals by the hour from a prepaid USD balance. It lists two separate price tiers: **EverXCloud Premium** (capacity sold directly by EverXCloud) and the **EverXCloud Marketplace** (independent suppliers). In EverXCloud's public price feed, updated **Dec 24, 2026, 6:53 AM ET (2026-12-24T11:53:03Z)** and retrieved by Lantern Works on 2026-12-24, Premium on-demand "from" prices for full GPUs ran from **$0.12/GPU-hr** (RTX 3070 Ti, 8 GB) to **$9.11/GPU-hr** (B300, 288 GB). The Marketplace had two in-stock full-GPU on-demand offers: **B300 $7.70/GPU-hr** (US East) and **RTX PRO 6000 Blackwell $1.29/GPU-hr** (Asia-Pacific). EverXCloud is tracked in the Lantern Works GPU price feed ({{EVERX_FEED_ROWS}} rows as of `feed_updated_at` {{LW_FEED_UPDATED_AT}}); the full-catalog tables on this profile come directly from EverXCloud's public `pricing.json` (`2026-12-24T11:53:03Z`) so unmodeled consumer GPUs and GPU slices are also documented.

## Overview

- EverXCloud describes itself as a marketplace that matches customers to GPU suppliers, plus "EverXCloud Premium" capacity on its own machines or in partner data centers it has verified. Source: [everxcloud.ai/en](https://everxcloud.ai/en) and [everxcloud.ai/en/premium](https://everxcloud.ai/en/premium), read 2026-12-24.
- EverXCloud Inc. is the merchant of record for every rental and invoices every rental. Sources: [payments page](https://everxcloud.ai/en/payments) ("Updated December 23, 2026") and site footer, read 2026-12-24.
- Prices are in USD. The feed says listed prices include tax where applicable: US buyers and VAT-registered businesses pay no tax, and for EU/UK individuals local VAT is included in the listed price, never added on top. Source: `tax` block of [pricing.json](https://everxcloud.ai/pricing.json), retrieved 2026-12-24.

## GPU catalog and hourly prices (EverXCloud feed, updated 2026-12-24T11:53:03Z)

All prices below are EverXCloud's own listed prices per GPU-hour in USD, as published in [https://everxcloud.ai/pricing.json](https://everxcloud.ai/pricing.json) (feed `updated_at` 2026-12-24T11:53:03Z, retrieved 2026-12-24 about 6:53 AM ET). The feed refreshes every 5 minutes, so these figures are a dated read, not a live quote. Tiers are kept separate, as the feed itself instructs ("The two price spaces differ on purpose and are never merged"). On-demand and spot (interruptible) rows are also kept separate. Full GPUs and GPU slices (MIG or shared) are listed separately.

At retrieval the feed held 58 offers: 31 Premium on-demand full-GPU rows, 2 in-stock Marketplace on-demand full-GPU rows, 2 in-stock Marketplace spot full-GPU rows, 10 in-stock Marketplace slice rows (5 on-demand, 5 spot), and 13 out-of-stock Marketplace rows.

### EverXCloud Premium — on-demand (location on request)

| GPU | VRAM | Region | $/GPU-hr (listed, tax-inclusive) | Offer range low–high | Offers | offer_id |
|---|---|---|---|---|---|---|
| RTX 3070 Ti | 8 GB | Premium (location on request) | $0.12 | $0.12–$0.12 | — | `rtx-3070-ti-8gb-premium` |
| RTX 3070 | 8 GB | Premium (location on request) | $0.13 | $0.13–$0.13 | — | `rtx-3070-8gb-premium` |
| RTX 3080 Ti | 12 GB | Premium (location on request) | $0.13 | $0.13–$0.13 | — | `rtx-3080-ti-12gb-premium` |
| RTX 3060 Ti | 8 GB | Premium (location on request) | $0.14 | $0.14–$0.14 | — | `rtx-3060-ti-8gb-premium` |
| RTX 3060 | 12 GB | Premium (location on request) | $0.15 | $0.15–$0.15 | — | `rtx-3060-12gb-premium` |
| RTX 4070 | 12 GB | Premium (location on request) | $0.17 | $0.17–$0.17 | — | `rtx-4070-12gb-premium` |
| RTX 5060 Ti | 16 GB | Premium (location on request) | $0.17 | $0.17–$0.17 | — | `rtx-5060-ti-16gb-premium` |
| RTX 5070 | 12 GB | Premium (location on request) | $0.18 | $0.18–$0.18 | — | `rtx-5070-12gb-premium` |
| RTX A4000 | 16 GB | Premium (location on request) | $0.18 | $0.18–$0.18 | — | `rtx-a4000-16gb-premium` |
| RTX 4070 Ti SUPER | 16 GB | Premium (location on request) | $0.23 | $0.23–$0.23 | — | `rtx-4070-ti-super-16gb-premium` |
| RTX 4090 | 24 GB | Premium (location on request) | $0.51 | $0.51–$0.51 | — | `rtx-4090-24gb-premium` |
| RTX A6000 | 48 GB | Premium (location on request) | $0.64 | $0.64–$0.64 | — | `rtx-a6000-48gb-premium` |
| Quadro RTX 6000 | 24 GB | Premium (location on request) | $0.83 | $0.83–$0.83 | — | `quadro-rtx-6000-24gb-premium` |
| RTX 6000 Ada | 48 GB | Premium (location on request) | $0.89 | $0.89–$0.89 | — | `rtx-6000-ada-48gb-premium` |
| L40S | 48 GB | Premium (location on request) | $0.91 | $0.91–$0.91 | — | `l40s-48gb-premium` |
| A100 SXM | 40 GB | Premium (location on request) | $0.99 | $0.99–$0.99 | — | `a100-sxm-40gb-premium` |
| L40 | 48 GB | Premium (location on request) | $1.07 | $1.07–$1.07 | — | `l40-48gb-premium` |
| L4 | 24 GB | Premium (location on request) | $1.14 | $1.14–$1.14 | — | `l4-24gb-premium` |
| A100 SXM | 80 GB | Premium (location on request) | $1.26 | $1.26–$1.26 | — | `a100-sxm-80gb-premium` |
| A10 | 24 GB | Premium (location on request) | $1.55 | $1.55–$1.55 | — | `a10-24gb-premium` |
| A100 PCIe | 80 GB | Premium (location on request) | $1.68 | $1.68–$1.68 | — | `a100-pcie-80gb-premium` |
| RTX PRO 6000 Blackwell | 96 GB | Premium (location on request) | $1.90 | $1.90–$1.90 | — | `rtx-pro-6000-96gb-premium` |
| A40 | 48 GB | Premium (location on request) | $2.24 | $2.24–$2.24 | — | `a40-48gb-premium` |
| A100 PCIe | 40 GB | Premium (location on request) | $2.39 | $2.39–$2.39 | — | `a100-pcie-40gb-premium` |
| GH200 | 96 GB | Premium (location on request) | $2.75 | $2.75–$2.75 | — | `gh200-96gb-premium` |
| H200 NVL | 141 GB | Premium (location on request) | $3.00 | $3.00–$3.00 | — | `h200-nvl-141gb-premium` |
| H100 PCIe | 80 GB | Premium (location on request) | $3.24 | $3.24–$3.24 | — | `h100-pcie-80gb-premium` |
| H100 SXM | 80 GB | Premium (location on request) | $3.42 | $3.42–$3.42 | — | `h100-sxm-80gb-premium` |
| H200 | 141 GB | Premium (location on request) | $4.80 | $4.80–$4.80 | — | `h200-141gb-premium` |
| B200 | 180 GB | Premium (location on request) | $5.73 | $5.73–$5.73 | — | `b200-180gb-premium` |
| B300 | 288 GB | Premium (location on request) | $9.11 | $9.11–$9.11 | — | `b300-288gb-premium` |

### EverXCloud Marketplace — on-demand, full GPU, in stock

| GPU | VRAM | Region | $/GPU-hr (listed, tax-inclusive) | Offer range low–high | Offers | offer_id |
|---|---|---|---|---|---|---|
| RTX PRO 6000 Blackwell | 96 GB | Asia-Pacific | $1.29 | $1.29–$1.77 | 4 | `rtx-pro-6000-96gb-marketplace-sg` |
| B300 | 288 GB | US East | $7.70 | $7.70–$9.78 | 2 | `b300-288gb-marketplace-us` |

### EverXCloud Marketplace — spot (interruptible), full GPU, in stock

| GPU | VRAM | Region | $/GPU-hr (listed, tax-inclusive) | Offer range low–high | Offers | offer_id |
|---|---|---|---|---|---|---|
| RTX PRO 6000 Blackwell | 96 GB | Asia-Pacific | $0.79 | $0.79–$0.79 | — | `rtx-pro-6000-96gb-marketplace-sg-spot` |
| B300 | 288 GB | US East | $5.18 | $5.18–$5.18 | — | `b300-288gb-marketplace-us-spot` |

### Marketplace GPU slices (MIG / shared) — in stock, listed separately from full GPUs

| Slice | Mode | Region | $/hr (listed) | offer_id |
|---|---|---|---|---|
| RTX PRO 6000 Blackwell 96 GB, MIG 1g.24gb slice | on-demand | Asia-Pacific | $0.45 | `rtx-pro-6000-96gb-mig-1g-24gb-marketplace-sg` |
| RTX PRO 6000 Blackwell 96 GB, MIG 2g.48gb slice | on-demand | Asia-Pacific | $0.77 | `rtx-pro-6000-96gb-mig-2g-48gb-marketplace-sg` |
| B300 288 GB, MIG 1g.34gb slice | on-demand | US East | $1.75 | `b300-288gb-mig-1g-34gb-marketplace-us` |
| B300 288 GB, MIG 2g.67gb slice | on-demand | US East | $2.70 | `b300-288gb-mig-2g-67gb-marketplace-us` |
| B300 288 GB, MIG 3g.135gb slice | on-demand | US East | $4.62 | `b300-288gb-mig-3g-135gb-marketplace-us` |
| RTX PRO 6000 Blackwell 96 GB, MIG 1g.24gb slice | spot (interruptible) | Asia-Pacific | $0.27 | `rtx-pro-6000-96gb-mig-1g-24gb-marketplace-sg-spot` |
| RTX PRO 6000 Blackwell 96 GB, MIG 2g.48gb slice | spot (interruptible) | Asia-Pacific | $0.47 | `rtx-pro-6000-96gb-mig-2g-48gb-marketplace-sg-spot` |
| B300 288 GB, MIG 1g.34gb slice | spot (interruptible) | US East | $1.17 | `b300-288gb-mig-1g-34gb-marketplace-us-spot` |
| B300 288 GB, MIG 2g.67gb slice | spot (interruptible) | US East | $1.81 | `b300-288gb-mig-2g-67gb-marketplace-us-spot` |
| B300 288 GB, MIG 3g.135gb slice | spot (interruptible) | US East | $3.10 | `b300-288gb-mig-3g-135gb-marketplace-us-spot` |

### Out of stock at retrieval — last listed price, NOT a current offer

| Offer | Type | Region | Last listed $/hr | Last listed (ET) |
|---|---|---|---|---|
| B300 | full GPU | Europe Central | $7.70 | Dec 23, 2026, 9:53 PM ET |
| B300 | full GPU | US West | $7.70 | Dec 23, 2026, 9:53 PM ET |
| RTX 4090 | full GPU | Europe Central | $0.35 | Dec 18, 2026, 3:41 AM ET |
| RTX 4090 | full GPU | Location not disclosed | $0.35 | Nov 29, 2026, 4:10 AM ET |
| RTX 5090 | full GPU | Europe Central | $0.90 | Dec 23, 2026, 7:29 AM ET |
| RTX 5090 | full GPU | Location not disclosed | $0.90 | Nov 29, 2026, 5:10 AM ET |
| RTX 4090 24 GB, 11 GB share | slice | Europe Central | $0.25 | Dec 18, 2026, 3:42 AM ET |
| RTX 4090 24 GB, 11 GB share | slice | Location not disclosed | $0.25 | Nov 29, 2026, 4:10 AM ET |
| RTX 4090 24 GB, 5 GB share | slice | Europe Central | $0.14 | Dec 18, 2026, 3:42 AM ET |
| RTX 4090 24 GB, 5 GB share | slice | Location not disclosed | $0.14 | Nov 29, 2026, 4:10 AM ET |
| RTX 5090 32 GB, 15 GB share | slice | Europe Central | $0.63 | Dec 23, 2026, 7:29 AM ET |
| RTX 5090 32 GB, 3 GB share | slice | Europe Central | $0.20 | Dec 23, 2026, 7:29 AM ET |
| RTX 5090 32 GB, 7 GB share | slice | Europe Central | $0.36 | Dec 23, 2026, 7:29 AM ET |

Notes on the catalog:

- Premium rows carry the region "Premium (location on request)". The Premium page says that, as of December 24, 2026, Premium had "31 NVIDIA GPU models and 270 Premium offers in 5 regions (Asia-Pacific, Europe Central, US Central, US East, US West)" ([premium page](https://everxcloud.ai/en/premium), read 2026-12-24). The per-row region is not in the price feed.
- Premium prices are "one row per model at its lowest from price" (feed notes), so a specific Premium machine can cost more.
- Some Premium prices moved during 2026-12-24. An earlier capture of the same feed at `updated_at` 2026-12-24T10:18:03Z (5:18 AM ET) listed, for example, B200 at $7.44, RTX 4090 at $0.72 and H100 PCIe at $3.40, against $5.73, $0.51 and $3.24 in the 11:53:03Z read. Treat any EverXCloud figure as valid only for its stated feed time.
- The feed lists A100 PCIe 40 GB at $2.39, higher than A100 PCIe 80 GB at $1.68, and A100 SXM 40 GB at $0.99, lower than A100 SXM 80 GB at $1.26. These are reported as listed. We have no vendor explanation and do not guess one.
- Out-of-stock rows show a last listed price and a `last_listed_at` date. They are not current offers.
- Ten Premium consumer/workstation GPUs (RTX 3060, 3060 Ti, 3070, 3070 Ti, 3080 Ti, 4070, 4070 Ti SUPER, 5060 Ti, 5070) are not currently modeled in Lantern Works' GPU list, per our 2026-12-24 pricing review.

## Billing, on-demand vs spot

- **Prepaid balance.** Rentals are paid from a prepaid USD balance, topped up by card through Stripe checkout, USDC, or other cryptocurrencies. The balance never goes negative. Source: [payments page](https://everxcloud.ai/en/payments), read 2026-12-24.
- **Metering.** "Usage is priced per hour and metered to the millisecond ... there is no minimum charge." Source: [Terms of Service](https://everxcloud.ai/en/legal/terms), read 2026-12-24. The FAQ says billing stops when you stop the instance ([FAQ](https://everxcloud.ai/en/faq), read 2026-12-24).
- **Launch requirement.** To launch, the available balance must cover at least one hour of total committed hourly spend. If the balance reaches zero, running and stopped instances are terminated. Persistent volumes, if any, are kept for seven days and then deleted unless the balance is topped up. Source: Terms of Service, read 2026-12-24.
- **Stopped instances.** A stopped instance "remains billable only where the Portal indicates that the GPU stays reserved for you while stopped." Source: Terms of Service, read 2026-12-24.
- **On-demand** rows "run until you stop them". **Spot** rows (`rental_mode` "interruptible") are the in-stock interruptible offers. Source: feed notes, retrieved 2026-12-24.
- **Spot / interruptible terms.** "Interruptible: may be stopped at any time without notice. You are only billed for what you actually use." A stop signal may be sent first but is never guaranteed, and data on a stopped interruptible instance may be lost. Source: [Interruptible terms](https://everxcloud.ai/en/legal/interruptible) (version 2026-11-04), read 2026-12-24.
- **Rental models.** The FAQ lists four rental models: On-Demand, Time-Sliced, Pay per task, and Reserved, each in Dedicated or Interruptible mode. Reserved is available only in EverXCloud Premium. Source: FAQ, read 2026-12-24.
- **Other products.** Hour packs (prepaid hours) exist; unused hours expire at the end of their validity period and hour packs are non-refundable once purchased, with stated exceptions. Source: [Refund Policy](https://everxcloud.ai/en/legal/refunds), read 2026-12-24.

## Egress, storage and other hidden-cost terms

| Item | What EverXCloud publishes | Source (read 2026-12-24) |
|---|---|---|
| Buyer fees | "No buyer fees." EverXCloud's commission "is deducted from the supplier, never added to your bill." | [FAQ](https://everxcloud.ai/en/faq), [Network](https://everxcloud.ai/en/network) |
| Data transfer (egress/ingress) | "There are no buyer fees and no charge for data transfer into or out of your instances." | [FAQ](https://everxcloud.ai/en/faq), [home page](https://everxcloud.ai/en) |
| Local disk | "Local disk is included in the hourly price." Local disk data is deleted when the instance is destroyed. | FAQ; Terms of Service |
| Persistent storage | "Optional persistent volumes are billed separately, at the price shown in the Portal before you create one." Unless you order one, "EverXCloud does not provide persistent storage." No public per-GB volume price was found on the pages read. | FAQ; Terms of Service |
| Tax | Included in listed prices where applicable; not added at checkout. | pricing.json `tax` block; [Taxes](https://everxcloud.ai/en/legal/taxes) |
| Refunds | Unused paid balance can be refunded on request. Promotional credit is never refundable or withdrawable. | Refund Policy; payments page |

This puts EverXCloud in the "published: no egress charge" group of the Lantern Works egress survey, based on its own FAQ wording. The volume price is only visible in the Portal, so storage cost beyond local disk cannot be compared from public pages.

## Regions and SLA

- Marketplace regions named in the feed at retrieval: US East, US West, Europe Central, Asia-Pacific, plus "Location not disclosed". Premium rows say "Premium (location on request)"; the Premium page names 5 regions (above).
- **SLA:** 99.5% monthly uptime commitment for each covered instance. Covered instances are on-demand instances from non-interruptible (Dedicated) offers, Dedicated reservations, and matched non-interruptible Spot Order instances. Service credits: 10% of eligible charges if monthly uptime is below 99.5% but at least 99.0%, 25% if below 99.0% but at least 95.0%, and 50% if below 95.0%. **Interruptible offers carry no availability commitment.** Source: [SLA](https://everxcloud.ai/en/legal/sla) (version 2026-11-06), read 2026-12-24.

## Promotions (vendor's own offers, not Lantern Works referral links)

From the `promotions` block of pricing.json, retrieved 2026-12-24:

- First payment bonus: new customers get 20% of their first payment as promotional credit, up to $50, valid 60 days.
- Startup Program: verified startups get top-ups in the first 90 days matched 1:1 in GPU credit, up to $250 (up to $2,500 for VC- or accelerator-backed startups).
- EverXCloud's own customer referral program: invited customers get $5 GPU credit after a first top-up of at least $10; the referrer earns 5% of the invited customer's paid spend for 6 months, as GPU credit.

All three are promotional credit, not withdrawable.

## Pros, cons and who it fits

Based only on the published terms and the 2026-12-24 feed read above:

**Pros**
- No buyer fees, and no charge for data transfer into or out of instances (FAQ).
- Listed prices include tax where applicable.
- Per-millisecond metering with no minimum charge (Terms of Service).
- 99.5% monthly SLA on Dedicated on-demand instances, with published service credits.
- Wide Premium catalog: 31 full-GPU models in the feed, from consumer RTX cards to B300.
- Public machine-readable price feed and a REST API with scoped keys.

**Cons**
- Premium rows do not state a region in the price feed ("location on request").
- Marketplace full-GPU supply was thin at retrieval: 2 in-stock on-demand offers (B300, RTX PRO 6000 Blackwell). Marketplace RTX 4090 and RTX 5090 rows were out of stock.
- Premium prices changed noticeably within the same day (see catalog notes), so quotes age quickly.
- No persistent storage unless you order a volume, and the volume price is only shown in the Portal.
- Prepaid only; the balance must cover at least one hour to launch.
- Interruptible offers have no SLA and can be stopped without notice.

**Who it fits:** users who want tax-inclusive listed prices, no egress charge and per-millisecond billing, and who can work with prepaid credit. Users who need a stated region before launch should ask for the Premium location first. Anyone relying on spot capacity should plan for interruption and data loss.

## Referral disclosure

> **Independent coverage; no affiliate link.** Lantern Works has no affiliate or referral link with EverXCloud. EverXCloud is covered independently, and Lantern Works earns no commission on clicks or sign-ups through EverXCloud links, which are direct links. EverXCloud runs its own customer referral program (described under Promotions above); that is EverXCloud's program for its customers, not a Lantern Works program. See the [affiliate disclosure](https://thelanternworks.com/disclosure/).

## Sources (all retrieved 2026-12-24)

| Source | URL | What it supports |
|---|---|---|
| EverXCloud price feed (JSON), `updated_at` 2026-12-24T11:53:03Z | https://everxcloud.ai/pricing.json | All EverXCloud prices, tiers, stock, tax block, promotions |
| EverXCloud price list (Markdown), "Last updated" 2026-12-24T11:54:25Z | https://everxcloud.ai/pricing.md | Cross-check of listed prices and ranges |
| Home | https://everxcloud.ai/en | Overview, no data-transfer charge |
| Marketplace | https://everxcloud.ai/en/market | Offer listing page |
| Premium | https://everxcloud.ai/en/premium | Premium definition, 31 models / 270 offers / 5 regions as of Dec 24, 2026 |
| Payments and balance | https://everxcloud.ai/en/payments | Prepaid USD balance, payment methods |
| FAQ | https://everxcloud.ai/en/faq | Billing, hidden fees, data transfer, local disk, volumes, rental models |
| Network | https://everxcloud.ai/en/network | No buyer fee, commission paid by supplier |
| Terms of Service | https://everxcloud.ai/en/legal/terms | Millisecond metering, no minimum charge, storage, zero-balance termination |
| Interruptible terms | https://everxcloud.ai/en/legal/interruptible | Spot can stop without notice; data may be lost |
| SLA | https://everxcloud.ai/en/legal/sla | 99.5% commitment, credits, interruptible exclusion |
| Refund Policy | https://everxcloud.ai/en/legal/refunds | Refunds, hour packs, promotional credit |
| Referral program | https://everxcloud.ai/en/referral | EverXCloud's own customer referral terms |

## Data and license

- EverXCloud prices on this page are EverXCloud's published list prices, read 2026-12-24 from its public feed. They are not Lantern Works feed data.
- The Lantern Works GPU price feed is licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (attribution: Lantern Works, https://thelanternworks.com). As of `feed_updated_at` {{LW_FEED_UPDATED_AT}}, the Lantern Works feed tracks {{EVERX_FEED_ROWS}} EverXCloud rows ({{EVERX_FEED_TIER_BREAKDOWN}}); cross-provider comparisons using that shared snapshot are on `/compare/everxcloud-gpu-prices/`.
- Found a wrong statement or price? [Report it](https://thelanternworks.com/report-price/).
