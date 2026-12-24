---
title: "EverXCloud vs other GPU cloud providers: prices compared (Lantern Works feed, Dec 24, 2026)"
meta_description: "EverXCloud Premium and Marketplace GPU prices compared with other tracked providers' on-demand, spot and community/marketplace rates, all from the Lantern Works GPU price feed dated 2026-12-24T15:31:44Z."
slug: /compare/everxcloud-gpu-prices/
slug_note: "Proposed. Existing pair pages use /compare/<vendor>-vs-<vendor>-gpu-prices/."
h1: "EverXCloud vs other GPU cloud providers"
lantern_works_feed_updated_at: 2026-12-24T15:31:44Z
everxcloud_rows_in_feed: 26
status: "DRAFT (not published)."
---

# EverXCloud vs other GPU cloud providers

**Price data:** all prices on this page, for EverXCloud and for the other providers, come from one snapshot of the Lantern Works GPU price feed ([gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json)), `feed_updated_at` **2026-12-24T15:31:44Z** (Dec 24, 2026, 10:31 AM ET). The EverXCloud rows in that snapshot were last verified 2026-12-24T13:40:03Z (Dec 24, 2026, 8:40 AM ET). Because every price comes from the same snapshot, the columns can be compared directly. Prices change, so check the vendor page before you buy.

## How to read the tables

- Prices are USD per GPU-hour for a single GPU. Multi-GPU rows are excluded.
- **On-demand, spot/interruptible, and community/marketplace rows are never compared with each other.** EverXCloud Premium and EverXCloud Marketplace are also kept separate, as EverXCloud's own feed asks.
- EverXCloud listed prices include tax where applicable. Other providers' feed rates are GPU-hour price only and exclude taxes, so for some buyers the tax treatment differs.
- Matching: same GPU model and same VRAM. For H100 and A100, only rows whose GPU name states PCIe or SXM are matched to the PCIe or SXM row. Rows named just "H100" or "A100" (form factor not stated) are not assigned to either.
- The other-provider columns exclude EverXCloud and show the lowest ranked single-GPU row in that bucket, the provider, and how many ranked rows were in that cell.
- "Cheapest" on this page means cheapest among tracked providers, not the whole market.
- EverXCloud rows in the feed: 26. EverXCloud is covered independently: Lantern Works has no affiliate or referral link with EverXCloud.

## On-demand

| GPU (VRAM) | EverXCloud Premium on-demand (no referral) | EverXCloud Marketplace on-demand (no referral) | Other providers: cheapest single-GPU on-demand | Other providers: cheapest community / marketplace row (not on-demand) |
|---|---|---|---|---|
| H100 PCIe 80 GB | $3.40 | not listed | $2.70 Hyperstack (H100 PCIe, 80 GB); 3 rows | $1.99 Lium (H100 PCIe, 80 GB); 1 row [marketplace] |
| H100 SXM 80 GB | $3.42 | not listed | $2.99 Civo (H100 SXM, 80 GB); 6 rows | $2.60 Lium (H100 SXM, 80 GB); 1 row [marketplace] |
| H200 141 GB | $4.80 | not listed | $4.47 DigitalOcean GPU Droplets (H200, 141 GB); 6 rows | $3.85 Lium (H200, 141 GB); 1 row [marketplace] |
| H200 NVL 141 GB | $3.00 | not listed | $4.67 Runcrate (H200 NVL, 141 GB); 1 row | $3.39 Lium (H200 NVL, 141 GB); 1 row [marketplace] |
| B200 180 GB | $5.66 | not listed | $7.99 Lambda (B200, 180 GB); 4 rows | $5.98 RunPod (referral) (B200, 180 GB); 1 row [community] |
| B300 288 GB | $9.11 | $7.70 (US East) | $9.29 RunPod (referral) (B300, 288 GB); 3 rows | $6.94 RunPod (referral) (B300, 288 GB); 1 row [community] |
| A100 PCIe 80 GB | $1.68 | not listed | $1.40 Hyperstack (A100 PCIe, 80 GB); 2 rows | no ranked row |
| A100 SXM 80 GB | $1.26 | not listed | $1.75 Hyperstack (A100 SXM, 80 GB); 3 rows | $1.176 Vast.ai (referral) (A100 SXM, 80 GB); 2 rows [marketplace] |
| A100 PCIe 40 GB | $2.39 | not listed | $1.99 Lambda (A100 PCIe, 40 GB); 1 row | no ranked row |
| A100 SXM 40 GB | $1.86 | not listed | $1.509 Verda (formerly DataCrunch) (A100 SXM, 40 GB); 3 rows | no ranked row |
| L40S 48 GB | $0.98 | not listed | $0.65 CloudRift (L40S, 48 GB); 8 rows | $1.06 Spheron (L40S, 48 GB); 1 row [marketplace] |
| L40 48 GB | $1.07 | not listed | $0.79 Thunder Compute (referral) (L40, 48 GB); 2 rows | no ranked row |
| L4 24 GB | $1.14 | not listed | $0.58 Runcrate (L4, 24 GB); 2 rows | no ranked row |
| RTX 3090 24 GB | $0.24 | not listed | $0.23 Runcrate (RTX 3090, 24 GB); 1 row | $0.16 Lium (RTX 3090, 24 GB); 1 row [marketplace] |
| RTX 4090 24 GB | $0.51 | not listed | $0.39 Packet.ai (RTX 4090, 24 GB); 4 rows | $0.28 Lium (RTX 4090, 24 GB); 2 rows [marketplace] |
| RTX A6000 48 GB | $0.62 | not listed | $0.35 Thunder Compute (referral) (RTX A6000, 48 GB); 4 rows | $0.55 Lium (RTX A6000, 48 GB); 1 row [marketplace] |
| RTX PRO 6000 Blackwell 96 GB | $1.90 | $1.29 (Asia-Pacific) | $2.14 Runcrate (RTX PRO 6000, 96 GB); 4 rows | $1.39 Lium (RTX PRO 6000 Server, 96 GB); 4 rows [marketplace] |
| RTX 6000 Ada 48 GB | $0.89 | not listed | $0.86 Runcrate (RTX 6000 Ada, 48 GB); 4 rows | $0.74 RunPod (referral) (RTX 6000 Ada, 48 GB); 2 rows [community] |
| A10 24 GB | $1.55 | not listed | $1.29 Lambda (A10, 24 GB); 2 rows | no ranked row |
| A40 48 GB | $2.24 | not listed | $0.59 RunPod (referral) (A40, 48 GB); 2 rows | no ranked row |
| GH200 96 GB | $2.75 | not listed | $2.59 Lambda (GH200, 96 GB); 3 rows | no ranked row |
| RTX A4000 16 GB | $0.18 | not listed | $0.15 Hyperstack (RTX A4000, 16 GB); 3 rows | $0.17 RunPod (referral) (RTX A4000, 16 GB); 1 row [community] |

Notes:

- B300: Verda lists a B300 row at 268 GB, which is not matched to the 288 GB rows here.
- RTX PRO 6000: other providers list "RTX PRO 6000", "RTX PRO 6000 Workstation", "RTX PRO 6000 Max-Q" and "RTX PRO 6000 Server" rows (all 96 GB). The cell shows the lowest row and its feed GPU name.
- EverXCloud Marketplace RTX 4090 and RTX 5090 are not in this snapshot.
- Only GPUs that EverXCloud has in this snapshot are listed.

**Lower listed price in the same snapshot, bucket by bucket:**

- **EverXCloud Premium on-demand:** lower listed price than the lowest other tracked provider in the same bucket for H200 NVL 141 GB, B200 180 GB, B300 288 GB, A100 SXM 80 GB, RTX PRO 6000 Blackwell 96 GB.
- **EverXCloud Marketplace on-demand:** lower listed price than the lowest other tracked provider in the same bucket for RTX PRO 6000 Blackwell 96 GB.
- **EverXCloud Marketplace spot:** lower listed price than the lowest other tracked provider in the same bucket for B300 288 GB, RTX PRO 6000 Blackwell 96 GB.

A lower listed hourly price does not include storage, egress, taxes or interruption risk. See the fees table below.

## Spot / interruptible

| GPU | EverXCloud Marketplace spot (no referral) | Other providers: cheapest single-GPU interruptible (spot) |
|---|---|---|
| B300 288 GB | $5.18 (US East) | $7.39 Lyceum (B300, 288 GB); 1 row |
| RTX PRO 6000 Blackwell 96 GB | $0.79 (Asia-Pacific) | $1.259 Verda (formerly DataCrunch) (RTX PRO 6000, 96 GB); 2 rows |

EverXCloud spot rows are Marketplace interruptible offers, which can be stopped at any time without notice and are billed until stopped (Lantern Works feed vendor extras for EverXCloud, checked 2026-12-24). EverXCloud Premium has no spot rows in this snapshot.

## Fees and terms side by side

| Provider | Data transfer (egress) | Storage notes | Source date |
|---|---|---|---|
| EverXCloud (no referral) | Not published in pricing.json. | Not published in pricing.json. | Lantern Works feed vendor extras, checked 2026-12-24 |
| Hyperstack | Pricing page: egress/ingress traffic is free (no additional charges for bandwidth or data transfer). Third-party tables list $0.08/GB; Hyperstack's own page says free. Recheck monthly. | Not published on the pricing page. | Lantern Works feed vendor extras, checked 2026-10-29, 2026-11-29 |
| Lambda | Instances page: "no egress fees". | Not verified in this pass. | Lantern Works feed vendor extras, checked 2026-10-27, 2026-11-29 |
| RunPod (referral) | Docs: no fees for data ingress or egress. | Container disk $0.10/GB/mo; volume disk $0.10/GB/mo running, $0.20/GB/mo idle; network storage $0.07/GB/mo under 1 TB, $0.05/GB/mo over 1 TB. | Lantern Works feed vendor extras, checked 2026-10-27, 2026-11-29 |
| Thunder Compute (referral) | No egress fees ($0.00/GB). | Instance disk: first 100 GB per GPU included, then $0.219/GB/mo while running; snapshots $0.05/GB/mo. | Lantern Works feed vendor extras, checked 2026-10-27 |

These statements come from the `vendors[].extras` records in the same Lantern Works feed snapshot (`feed_updated_at` 2026-12-24T15:31:44Z), each with its own checked date. EverXCloud's own FAQ (read 2026-12-24) says there is "no charge for data transfer into or out of your instances", that local disk is included, and that optional persistent volumes are billed separately at the price shown in the Portal.

## Referral disclosure

Some providers in the Lantern Works feed have referral links (RunPod, Thunder Compute, Ucartz, Vast.ai), and Lantern Works may earn a commission if you sign up through them. Referral status never affects ranking. Rows from those providers are marked "(referral)" above. **EverXCloud:** Lantern Works has no affiliate or referral link with EverXCloud. EverXCloud is covered independently, and Lantern Works earns no commission on clicks or sign-ups; EverXCloud links are direct links. See the [affiliate disclosure](https://thelanternworks.com/disclosure/).

## Sources

- Lantern Works GPU price feed: [https://thelanternworks.com/api/v1/gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json), `feed_updated_at` 2026-12-24T15:31:44Z, retrieved 2026-12-24. Licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); attribution: Lantern Works (https://thelanternworks.com).
- EverXCloud terms: [FAQ](https://everxcloud.ai/en/faq), [Interruptible terms](https://everxcloud.ai/en/legal/interruptible), [SLA](https://everxcloud.ai/en/legal/sla), read 2026-12-24.
- Found a wrong price? [Report it](https://thelanternworks.com/report-price/).
