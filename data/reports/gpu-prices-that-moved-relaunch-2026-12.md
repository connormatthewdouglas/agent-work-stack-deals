---
title: "GPU prices that moved across the December 2026 feed freeze (relaunch update)"
meta_description: "Which tracked GPU rental prices moved between the last pre-freeze snapshot (2026-12-16) and the first refreshed snapshot, with on-demand, spot and marketplace rows kept separate."
slug: /reports/gpu-prices-that-moved-relaunch-2026-12/
canonical_note: "First-party post on thelanternworks.com. If cross-posted to dev.to or Hashnode, set canonical_url to the first-party URL."
status: "DRAFT (not published)."
baseline_snapshot: "2026-12-16"
baseline_feed_updated_at: "2026-12-16T04:31:18Z"
post_unfreeze_snapshot: "2026-12-24"
post_unfreeze_feed_updated_at: "2026-12-24T22:51:01Z"
---

# GPU prices that moved across the December 2026 feed freeze

**Feed status: refreshed after the freeze.** The Lantern Works GPU price feed was last updated 2026-12-24T22:51:01Z (Dec 24, 2026, 5:51 PM ET); the latest daily history snapshot is 2026-12-24. Moves below compare the 2026-12-16 baseline snapshot with the 2026-12-24 snapshot.

The Lantern Works GPU price feed stopped refreshing after its **2026-12-16** daily snapshot. The feed file from that build carries `feed_updated_at` **2026-12-16T04:31:18Z** (Dec 15, 2026, 11:31 PM ET). This relaunch update compares that last pre-freeze snapshot with the first refreshed snapshot after the freeze (2026-12-16 → 2026-12-24) and lists the tracked GPU rental rates that moved in between.

**Scope:** tracked providers only, not the whole market. "Cheapest" means cheapest among tracked providers. On-demand, spot/interruptible, and community/marketplace rows are reported in separate tables and never mixed. Reserved and monthly-billed rows are excluded. Prices are USD per GPU-hour, exactly as stored in the feed (not rounded for display).

## Before the freeze: baseline at the 2026-12-16 snapshot

- Baseline feed: `feed_updated_at` 2026-12-16T04:31:18Z. Latest feed: `feed_updated_at` 2026-12-24T22:51:01Z (Dec 24, 2026, 5:51 PM ET).
- History: 48 daily snapshots, 2026-12-24 is the latest one in the history.
- Daily changes feed: 2026-12-24 vs 2026-12-16, 184 changes listed.
- Ranked rows in the feed: 271.

## What the live feed covers (2026-12-24T22:51:01Z)

These counts come straight from the Lantern Works GPU price feed, `feed_updated_at` 2026-12-24T22:51:01Z (Dec 24, 2026, 5:51 PM ET). Prices in it were verified through 2026-12-24T22:39:42Z.

- **Ranked rates:** 271, from 30 providers that have at least one ranked row. The feed lists 36 providers in total.
- **Stock coverage is partial.** Only 39 of the 271 ranked rows have a current, known stock reading (in stock or out of stock when checked), across 8 providers: Civo, EverXCloud, Lambda, Lium, Oblivus, Thunder Compute, Vast.ai, Verda (formerly DataCrunch). Of those, 34 were in stock and 5 were out of stock. For the other 232 rows, stock is unknown, unreported or from an expired check. Unknown does not mean in stock or sold out.
- **True-cost data:** 159 ranked rows, from 11 providers, have verified egress and storage rates that the MCP tool `estimate_job_cost` can use for an all-in estimate. For the other rows, those costs are not verified.
- **EverXCloud:** 25 ranked rows. EverXCloud is an independent provider with no referral link (no referral).
- **Referral providers in the feed:** RunPod, Thunder Compute, Ucartz, Vast.ai.

Cheapest single-GPU rates at the baseline snapshot, by bucket. H100 excludes H100 NVL (94 GB) and H200 excludes H200 NVL, which are separate products. A100 and H100 rows whose form factor the vendor does not state are included. These are **baseline figures dated 2026-12-16**, not current prices.

| GPU | Bucket | Cheapest single-GPU rate at baseline | Vendor | GPU / tier | VRAM | Row last verified | Referral |
|---|---|---|---|---|---|---|---|
| H100 | On-demand | $2.70 | Hyperstack | H100 PCIe, On-demand | 80 GB | Dec 14, 2026, 10:01 AM ET | no |
| H100 | Spot / interruptible | $2.00 | Lium | H100 SXM, Marketplace spot node (interruptible; lowest minimum bill) | 80 GB | Dec 14, 2026, 9:54 PM ET | no |
| H100 | Community / marketplace (not on-demand, not spot) | $1.90 | Lium | H100 PCIe, Marketplace secure node | 80 GB | Dec 14, 2026, 9:54 PM ET | no |
| A100 | On-demand | $0.89 | Jarvislabs | A100, On-demand | 40 GB | Dec 14, 2026, 10:01 AM ET | no |
| A100 | Spot / interruptible | $0.866 | Verda (formerly DataCrunch) | A100 SXM, Spot instance (1x GPU) | 40 GB | Dec 14, 2026, 10:04 AM ET | no |
| A100 | Community / marketplace (not on-demand, not spot) | $1.19 | RunPod | A100 PCIe, On-demand (Community Cloud) | 80 GB | Dec 14, 2026, 10:02 AM ET | yes (referral) |
| H200 | On-demand | $4.47 | DigitalOcean GPU Droplets | H200, On-demand | 141 GB | Dec 14, 2026, 10:00 AM ET | no |
| H200 | Spot / interruptible | $3.701 | Verda (formerly DataCrunch) | H200 SXM, Spot instance (1x GPU) | 141 GB | Dec 14, 2026, 10:04 AM ET | no |
| H200 | Community / marketplace (not on-demand, not spot) | $3.59 | RunPod | H200, On-demand (Community Cloud) | 141 GB | Dec 14, 2026, 10:02 AM ET | yes (referral) |
| B200 | On-demand | $7.99 | Lambda | B200, On-demand instance (1x GPU) | 180 GB | Dec 14, 2026, 10:01 AM ET | no |
| B200 | Spot / interruptible | $5.22 | Verda (formerly DataCrunch) | B200, Spot instance (1x GPU) | 180 GB | Dec 15, 2026, 4:22 PM ET | no |
| B200 | Community / marketplace (not on-demand, not spot) | $5.98 | RunPod | B200, On-demand (Community Cloud) | 180 GB | Dec 15, 2026, 4:22 PM ET | yes (referral) |
| L40S | On-demand | $0.65 | CloudRift | L40S, On-demand | 48 GB | Dec 14, 2026, 10:00 AM ET | no |
| L40S | Spot / interruptible | $0.979 | Verda (formerly DataCrunch) | L40S, Spot instance (1x GPU) | 48 GB | Dec 14, 2026, 10:04 AM ET | no |
| L40S | Community / marketplace (not on-demand, not spot) | $0.79 | RunPod | L40S, On-demand (Community Cloud) | 48 GB | Dec 14, 2026, 10:02 AM ET | yes (referral) |
| RTX 4090 | On-demand | $0.39 | Packet.ai | RTX 4090, Dedicated GPU (whole card, on-demand) | 24 GB | Dec 14, 2026, 10:02 AM ET | no |
| RTX 4090 | Spot / interruptible | $0.16 | SaladCloud | RTX 4090, Lowest (Batch) priority, interruptible | 24 GB | Dec 14, 2026, 10:02 AM ET | no |
| RTX 4090 | Community / marketplace (not on-demand, not spot) | $0.333 | Lium | RTX 4090, Marketplace secure node | 24 GB | Dec 14, 2026, 9:54 PM ET | no |

## Across the freeze window (2026-12-16 → 2026-12-24)

| Bucket | Rows moved | Up | Down |
|---|---|---|---|
| On-demand | 43 | 19 | 24 |
| Spot / interruptible | 15 | 1 | 14 |
| Community / marketplace | 10 | 4 | 6 |
| **All buckets above** | **68** | | |

Also across the window: 59 rows newly ranked after the freeze, 53 rows ranked at baseline but no longer ranked after it. 25 reserved, monthly or non-hourly series were left out.

### On-demand moves

| # | Vendor | GPU | GPUs in row | Tier | Baseline | Post-unfreeze | Change | Row last verified | Referral | Source |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Runcrate | L40S | 8 | On-demand instance (8x GPU) | $0.65 | $2.15 | +230.8% | Dec 24, 2026, 12:57 PM ET | no | [vendor page](https://www.runcrate.ai/api/gpu-pricing) |
| 2 | Runcrate | RTX A4000 | 1 | On-demand instance (1x GPU) | $1.15 | $0.21 | -81.7% | Dec 24, 2026, 12:57 PM ET | no | [vendor page](https://www.runcrate.ai/api/gpu-pricing) |
| 3 | Runcrate | RTX A4000 | 2 | On-demand instance (2x GPU) | $1.15 | $0.22 | -80.9% | Dec 24, 2026, 12:57 PM ET | no | [vendor page](https://www.runcrate.ai/api/gpu-pricing) |
| 4 | Runcrate | RTX A4000 | 4 | On-demand instance (4x GPU) | $1.15 | $0.22 | -80.9% | Dec 24, 2026, 12:57 PM ET | no | [vendor page](https://www.runcrate.ai/api/gpu-pricing) |
| 5 | Runcrate | H100 SXM | 1 | On-demand instance (1x GPU) | $3.98 | $6.24 | +56.8% | Dec 24, 2026, 12:57 PM ET | no | [vendor page](https://www.runcrate.ai/api/gpu-pricing) |
| 6 | Runcrate | H100 SXM | 2 | On-demand instance (2x GPU) | $3.98 | $6.00 | +50.8% | Dec 24, 2026, 12:57 PM ET | no | [vendor page](https://www.runcrate.ai/api/gpu-pricing) |
| 7 | Runcrate | L40S | 2 | On-demand instance (2x GPU) | $1.86 | $0.93 | -50.0% | Dec 24, 2026, 12:57 PM ET | no | [vendor page](https://www.runcrate.ai/api/gpu-pricing) |
| 8 | Runcrate | RTX 3090 | 2 | On-demand instance (2x GPU) | $0.42 | $0.23 | -45.2% | Dec 24, 2026, 12:57 PM ET | no | [vendor page](https://www.runcrate.ai/api/gpu-pricing) |
| 9 | Runcrate | A100 PCIe | 1 | On-demand instance (1x GPU) | $2.86 | $1.75 | -38.8% | Dec 24, 2026, 12:57 PM ET | no | [vendor page](https://www.runcrate.ai/api/gpu-pricing) |
| 10 | Runcrate | L40S | 4 | On-demand instance (4x GPU) | $2.15 | $1.41 | -34.4% | Dec 24, 2026, 12:57 PM ET | no | [vendor page](https://www.runcrate.ai/api/gpu-pricing) |

### Spot / interruptible moves

| # | Vendor | GPU | GPUs in row | Tier | Baseline | Post-unfreeze | Change | Row last verified | Referral | Source |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Lium | RTX 4090 | 1 | Marketplace spot node (interruptible) | $0.42 | $0.25 | -40.5% | Dec 24, 2026, 5:39 PM ET | no | [vendor page](https://lium.io/api/public/v1/nodes) |
| 2 | Verda (formerly DataCrunch) | L40S | 1 | Spot instance (1x GPU) | $0.979 | $0.596 | -39.1% | Dec 24, 2026, 12:08 PM ET | no | [vendor page](https://verda.com/pricing) |
| 3 | Verda (formerly DataCrunch) | A100 SXM | 1 | Spot instance (1x GPU) | $1.292 | $0.827 | -36.0% | Dec 24, 2026, 12:08 PM ET | no | [vendor page](https://verda.com/pricing) |
| 4 | Verda (formerly DataCrunch) | A100 SXM | 1 | Spot instance (1x GPU) | $0.866 | $0.604 | -30.3% | Dec 24, 2026, 12:08 PM ET | no | [vendor page](https://verda.com/pricing) |
| 5 | Verda (formerly DataCrunch) | B200 | 1 | Spot instance (1x GPU) | $5.22 | $3.762 | -27.9% | Dec 24, 2026, 12:58 PM ET | no | [vendor page](https://api.datacrunch.io/v1/instance-types) |
| 6 | Verda (formerly DataCrunch) | RTX PRO 6000 | 1 | Spot instance (1x GPU) | $1.575 | $1.259 | -20.1% | Dec 24, 2026, 12:58 PM ET | no | [vendor page](https://api.datacrunch.io/v1/instance-types) |
| 7 | Lium | RTX 3090 | 1 | Marketplace spot node (interruptible) | $0.15 | $0.12 | -20.0% | Dec 24, 2026, 5:39 PM ET | no | [vendor page](https://lium.io/api/public/v1/nodes) |
| 8 | Verda (formerly DataCrunch) | H100 SXM | 1 | Spot instance (1x GPU) | $2.81 | $2.27 | -19.2% | Dec 24, 2026, 12:08 PM ET | no | [vendor page](https://verda.com/pricing) |
| 9 | Verda (formerly DataCrunch) | RTX A6000 | 1 | Spot instance (1x GPU) | $0.4755 | $0.385 | -19.0% | Dec 24, 2026, 12:08 PM ET | no | [vendor page](https://verda.com/pricing) |
| 10 | Verda (formerly DataCrunch) | V100 | 1 | Spot instance (1x GPU) | $0.1355 | $0.112 | -17.3% | Dec 24, 2026, 12:58 PM ET | no | [vendor page](https://api.datacrunch.io/v1/instance-types) |

### Community / marketplace moves

| # | Vendor | GPU | GPUs in row | Tier | Baseline | Post-unfreeze | Change | Row last verified | Referral | Source |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Lium | RTX A6000 | 1 | Marketplace secure node | $0.42 | $0.55 | +31.0% | Dec 24, 2026, 5:39 PM ET | no | [vendor page](https://lium.io/api/public/v1/nodes) |
| 2 | Lium | RTX 5090 | 8 | Marketplace secure node | $0.50 | $0.40 | -20.0% | Dec 24, 2026, 5:39 PM ET | no | [vendor page](https://lium.io/api/public/v1/nodes) |
| 3 | Lium | RTX PRO 6000 Server | 8 | Marketplace secure node | $1.19 | $1.40 | +17.6% | Dec 24, 2026, 5:39 PM ET | no | [vendor page](https://lium.io/api/public/v1/nodes) |
| 4 | Lium | RTX PRO 6000 Server | 1 | Marketplace secure node (lowest minimum bill) | $1.75 | $1.49 | -14.9% | Dec 24, 2026, 5:39 PM ET | no | [vendor page](https://lium.io/api/public/v1/nodes) |
| 5 | Lium | RTX 5090 | 1 | Marketplace secure node (lowest minimum bill) | $0.58 | $0.50 | -13.8% | Dec 24, 2026, 5:39 PM ET | no | [vendor page](https://lium.io/api/public/v1/nodes) |
| 6 | Lium | H100 SXM | 1 | Marketplace secure node | $2.80 | $2.60 | -7.1% | Dec 24, 2026, 5:39 PM ET | no | [vendor page](https://lium.io/api/public/v1/nodes) |
| 7 | Lium | RTX 4090 | 1 | Marketplace secure node | $0.333 | $0.31 | -6.9% | Dec 24, 2026, 5:39 PM ET | no | [vendor page](https://lium.io/api/public/v1/nodes) |
| 8 | Vast.ai | A100 SXM | 1 | Marketplace on-demand (verified; median per GPU) | $1.4006 | $1.3248 | -5.4% | Dec 24, 2026, 12:08 PM ET | yes (referral) | [vendor page](https://console.vast.ai/api/v0/bundles/?q=%7B%22gpu_name%22%3A%7B%22eq%22%3A%22A100%20SXM4%22%7D%2C%22rentable%22%3A%7B%22eq%22%3Atrue%7D%2C%22rented%22%3A%7B%22eq%22%3Afalse%7D%2C%22verified%22%3A%7B%22eq%22%3Atrue%7D%2C%22type%22%3A%22on-demand%22%2C%22limit%22%3A1000%7D) |
| 9 | Lium | H100 PCIe | 1 | Marketplace secure node | $1.90 | $1.99 | +4.7% | Dec 24, 2026, 5:39 PM ET | no | [vendor page](https://lium.io/api/public/v1/nodes) |
| 10 | Vast.ai | RTX 4090 | 1 | Marketplace on-demand (verified; median per GPU) | $0.4326 | $0.4411 | +2.0% | Dec 24, 2026, 12:08 PM ET | yes (referral) | [vendor page](https://console.vast.ai/api/v0/bundles/?q=%7B%22gpu_name%22%3A%7B%22eq%22%3A%22RTX%204090%22%7D%2C%22rentable%22%3A%7B%22eq%22%3Atrue%7D%2C%22rented%22%3A%7B%22eq%22%3Afalse%7D%2C%22verified%22%3A%7B%22eq%22%3Atrue%7D%2C%22type%22%3A%22on-demand%22%2C%22limit%22%3A1000%7D) |

### Newly ranked after the freeze

| Vendor | GPU | GPUs in row | Tier | Bucket | Price | Referral |
|---|---|---|---|---|---|---|
| EverXCloud | A10 | 1 | On-demand (Premium) | on-demand | $1.55 | no (no referral) |
| EverXCloud | A100 PCIe | 1 | On-demand (Premium) | on-demand | $2.39 | no (no referral) |
| EverXCloud | A100 PCIe | 1 | On-demand (Premium) | on-demand | $1.68 | no (no referral) |
| EverXCloud | A100 SXM | 1 | On-demand (Premium) | on-demand | $0.99 | no (no referral) |
| EverXCloud | A100 SXM | 1 | On-demand (Premium) | on-demand | $1.27 | no (no referral) |
| EverXCloud | A40 | 1 | On-demand (Premium) | on-demand | $2.24 | no (no referral) |
| EverXCloud | B200 | 1 | On-demand (Premium) | on-demand | $5.66 | no (no referral) |
| EverXCloud | B300 | 1 | On-demand (Marketplace) | marketplace | $7.70 | no (no referral) |
| EverXCloud | B300 | 1 | On-demand (Premium) | on-demand | $9.11 | no (no referral) |
| EverXCloud | B300 | 1 | Spot (Marketplace) | spot/interruptible | $5.18 | no (no referral) |
| EverXCloud | GH200 | 1 | On-demand (Premium) | on-demand | $2.75 | no (no referral) |
| EverXCloud | H100 PCIe | 1 | On-demand (Premium) | on-demand | $3.40 | no (no referral) |
| EverXCloud | H100 SXM | 1 | On-demand (Premium) | on-demand | $3.43 | no (no referral) |
| EverXCloud | H200 | 1 | On-demand (Premium) | on-demand | $4.80 | no (no referral) |
| EverXCloud | H200 NVL | 1 | On-demand (Premium) | on-demand | $3.00 | no (no referral) |
| EverXCloud | L4 | 1 | On-demand (Premium) | on-demand | $1.14 | no (no referral) |
| EverXCloud | L40 | 1 | On-demand (Premium) | on-demand | $1.07 | no (no referral) |
| EverXCloud | L40S | 1 | On-demand (Premium) | on-demand | $0.91 | no (no referral) |
| EverXCloud | RTX 4090 | 1 | On-demand (Premium) | on-demand | $0.51 | no (no referral) |
| EverXCloud | RTX 6000 Ada | 1 | On-demand (Premium) | on-demand | $0.89 | no (no referral) |
| EverXCloud | RTX A4000 | 1 | On-demand (Premium) | on-demand | $0.18 | no (no referral) |
| EverXCloud | RTX A6000 | 1 | On-demand (Premium) | on-demand | $0.64 | no (no referral) |
| EverXCloud | RTX PRO 6000 | 1 | On-demand (Marketplace) | marketplace | $1.29 | no (no referral) |
| EverXCloud | RTX PRO 6000 | 1 | On-demand (Premium) | on-demand | $1.90 | no (no referral) |
| EverXCloud | RTX PRO 6000 | 1 | Spot (Marketplace) | spot/interruptible | $0.79 | no (no referral) |
| Lium | A100 SXM | 1 | Marketplace secure node | marketplace | $1.47 | no |
| Lium | B300 | 8 | Marketplace secure node | marketplace | $8.50 | no |
| Lium | B300 | 8 | Marketplace spot node (interruptible) | spot/interruptible | $6.375 | no |
| Lium | H200 | 8 | Marketplace secure node | marketplace | $3.75 | no |
| Lium | H200 | 1 | Marketplace secure node (lowest minimum bill) | marketplace | $3.85 | no |
| Lium | H200 NVL | 4 | Marketplace secure node | marketplace | $3.70 | no |
| Lium | L40S | 8 | Marketplace spot node (interruptible) | spot/interruptible | $0.53 | no |
| Lium | RTX 5090 | 8 | Marketplace spot node (interruptible) | spot/interruptible | $0.38 | no |
| Lium | RTX 5090 | 1 | Marketplace spot node (interruptible; lowest minimum bill) | spot/interruptible | $0.50 | no |
| Lium | RTX PRO 6000 Server | 1 | Marketplace spot node (interruptible) | spot/interruptible | $1.29 | no |
| Runcrate | A100 | 1 | On-demand instance (1x GPU) | on-demand | $1.58 | no |
| Runcrate | A100 | 2 | On-demand instance (2x GPU) | on-demand | $1.58 | no |
| Runcrate | A100 | 4 | On-demand instance (4x GPU) | on-demand | $3.73 | no |
| Runcrate | A100 SXM | 2 | On-demand instance (2x GPU) | on-demand | $2.11 | no |
| Runcrate | A100 SXM | 4 | On-demand instance (4x GPU) | on-demand | $2.11 | no |
| Runcrate | B200 | 1 | On-demand instance (1x GPU) | on-demand | $14.58 | no |
| Runcrate | B200 | 2 | On-demand instance (2x GPU) | on-demand | $14.55 | no |
| Runcrate | B200 | 4 | On-demand instance (4x GPU) | on-demand | $14.54 | no |
| Runcrate | B300 | 1 | On-demand instance (1x GPU) | on-demand | $20.09 | no |
| Runcrate | B300 | 2 | On-demand instance (2x GPU) | on-demand | $20.05 | no |
| Runcrate | B300 | 4 | On-demand instance (4x GPU) | on-demand | $20.03 | no |
| Runcrate | GH200 | 1 | On-demand instance (1x GPU) | on-demand | $3.28 | no |
| Runcrate | H100 | 1 | On-demand instance (1x GPU) | on-demand | $8.31 | no |
| Runcrate | H100 | 2 | On-demand instance (2x GPU) | on-demand | $8.27 | no |
| Runcrate | H100 | 4 | On-demand instance (4x GPU) | on-demand | $8.25 | no |
| Runcrate | H100 PCIe | 2 | On-demand instance (2x GPU) | on-demand | $4.75 | no |
| Runcrate | H100 PCIe | 8 | On-demand instance (8x GPU) | on-demand | $3.87 | no |
| Runcrate | H100 SXM | 4 | On-demand instance (4x GPU) | on-demand | $5.85 | no |
| Runcrate | L4 | 2 | On-demand instance (2x GPU) | on-demand | $1.36 | no |
| Runcrate | MI300X | 1 | On-demand instance (1x GPU) | on-demand | $4.28 | no |
| Runcrate | RTX 4090 | 8 | On-demand instance (8x GPU) | on-demand | $0.87 | no |
| Runcrate | RTX 6000 Ada | 2 | On-demand instance (2x GPU) | on-demand | $1.25 | no |
| Runcrate | RTX 6000 Ada | 8 | On-demand instance (8x GPU) | on-demand | $1.13 | no |
| Runcrate | RTX A6000 | 8 | On-demand instance (8x GPU) | on-demand | $0.81 | no |

### Ranked at baseline, no longer ranked after the freeze

| Vendor | GPU | GPUs in row | Tier | Bucket | Last baseline price | Referral |
|---|---|---|---|---|---|---|
| Jarvislabs | A100 | 1 | On-demand | on-demand | $1.49 | no |
| Jarvislabs | H100 SXM | 1 | On-demand | on-demand | $3.49 | no |
| Jarvislabs | L4 | 1 | On-demand | on-demand | $0.44 | no |
| Lium | A100 SXM | 8 | Marketplace secure node | marketplace | $1.68 | no |
| Lium | B200 | 1 | Marketplace secure node | marketplace | $6.50 | no |
| Lium | H100 SXM | 8 | Marketplace spot node (interruptible) | spot/interruptible | $1.99 | no |
| Lium | H100 SXM | 1 | Marketplace spot node (interruptible; lowest minimum bill) | spot/interruptible | $2.00 | no |
| Lium | H200 | 1 | Marketplace secure node | marketplace | $3.80 | no |
| Lium | H200 NVL | 1 | Marketplace secure node | marketplace | $3.40 | no |
| Lium | H200 NVL | 1 | Marketplace spot node (interruptible) | spot/interruptible | $2.50 | no |
| Lium | L40S | 8 | Marketplace secure node | marketplace | $0.40 | no |
| Lium | RTX 5090 | 1 | Marketplace spot node (interruptible) | spot/interruptible | $0.60 | no |
| Lium | RTX PRO 6000 Server | 4 | Marketplace spot node (interruptible) | spot/interruptible | $1.70 | no |
| Lium | RTX PRO 6000 Server | 2 | Marketplace spot node (interruptible; lowest minimum bill) | spot/interruptible | $1.70 | no |
| Lyceum | B200 | 1 | On-demand GPU (per GPU hour) | on-demand | $10.89 | no |
| Lyceum | B200 | 1 | Spot GPU (per GPU hour) | spot/interruptible | $5.49 | no |
| Packet.ai | B200 | 1 | Dedicated GPU (whole card, on-demand) | on-demand | $7.99 | no |
| RunPod | A100 PCIe | 1 | On-demand (Community Cloud) | community | $1.19 | yes (referral) |
| RunPod | A100 PCIe | 1 | On-demand (Secure Cloud) | on-demand | $2.09 | yes (referral) |
| RunPod | A100 SXM | 1 | On-demand (Community Cloud) | community | $1.39 | yes (referral) |
| RunPod | A100 SXM | 1 | On-demand (Secure Cloud) | on-demand | $2.19 | yes (referral) |
| RunPod | H100 NVL | 1 | On-demand (Community Cloud) | community | $2.59 | yes (referral) |
| RunPod | H100 NVL | 1 | On-demand (Secure Cloud) | on-demand | $3.19 | yes (referral) |
| RunPod | H100 PCIe | 1 | On-demand (Community Cloud) | community | $1.99 | yes (referral) |
| RunPod | H100 PCIe | 1 | On-demand (Secure Cloud) | on-demand | $2.89 | yes (referral) |
| RunPod | H100 SXM | 1 | On-demand (Community Cloud) | community | $2.69 | yes (referral) |
| RunPod | H100 SXM | 1 | On-demand (Secure Cloud) | on-demand | $4.39 | yes (referral) |
| RunPod | H200 | 1 | On-demand (Community Cloud) | community | $3.59 | yes (referral) |
| RunPod | H200 | 1 | On-demand (Secure Cloud) | on-demand | $5.29 | yes (referral) |
| RunPod | L40 | 1 | On-demand (Secure Cloud) | on-demand | $0.82 | yes (referral) |
| RunPod | L40S | 1 | On-demand (Community Cloud) | community | $0.79 | yes (referral) |
| RunPod | L40S | 1 | On-demand (Secure Cloud) | on-demand | $1.09 | yes (referral) |
| RunPod | RTX 3090 | 1 | On-demand (Community Cloud) | community | $0.22 | yes (referral) |
| RunPod | RTX 3090 | 1 | On-demand (Secure Cloud) | on-demand | $0.50 | yes (referral) |
| RunPod | RTX 4090 | 1 | On-demand (Community Cloud) | community | $0.34 | yes (referral) |
| RunPod | RTX 4090 | 1 | On-demand (Secure Cloud) | on-demand | $0.89 | yes (referral) |
| RunPod | RTX 5090 | 1 | On-demand (Community Cloud) | community | $0.69 | yes (referral) |
| RunPod | RTX 5090 | 1 | On-demand (Secure Cloud) | on-demand | $1.39 | yes (referral) |
| RunPod | RTX A5000 | 1 | On-demand (Secure Cloud) | on-demand | $0.27 | yes (referral) |
| RunPod | RTX A6000 | 1 | On-demand (Community Cloud) | community | $0.33 | yes (referral) |
| RunPod | RTX A6000 | 1 | On-demand (Secure Cloud) | on-demand | $0.69 | yes (referral) |
| Runcrate | A100 PCIe | 1 | On-demand instance (1x GPU) | on-demand | $4.57 | no |
| Runcrate | H200 NVL | 4 | On-demand instance (4x GPU) | on-demand | $4.67 | no |
| Runcrate | H200 NVL | 8 | On-demand instance (8x GPU) | on-demand | $4.67 | no |
| Runcrate | RTX 3090 | 4 | On-demand instance (4x GPU) | on-demand | $0.42 | no |
| Runcrate | RTX A5000 | 1 | On-demand instance (1x GPU) | on-demand | $2.04 | no |
| Runcrate | RTX A5000 | 2 | On-demand instance (2x GPU) | on-demand | $2.04 | no |
| Runcrate | RTX A5000 | 4 | On-demand instance (4x GPU) | on-demand | $2.04 | no |
| Runcrate | V100 PCIe | 1 | On-demand instance (1x GPU) | on-demand | $3.35 | no |
| Runcrate | V100 PCIe | 1 | On-demand instance (1x GPU) | on-demand | $3.35 | no |
| Runcrate | V100 PCIe | 2 | On-demand instance (2x GPU) | on-demand | $3.35 | no |
| Runcrate | V100 PCIe | 4 | On-demand instance (4x GPU) | on-demand | $3.35 | no |
| Runcrate | V100 SXM | 8 | On-demand instance (8x GPU) | on-demand | $0.36 | no |

## Method

- Source: the Lantern Works history feed (change-point series, hourly USD per GPU) and the current GPU price feed, which supplies each row's bucket (`tier_class`), referral flag and vendor source link.
- For each series, the price and status at the baseline snapshot (2026-12-16) are compared with those at the latest post-unfreeze snapshot (2026-12-24). A move is counted only when the series was **ranked** at both snapshots and the stored hourly price differs. Percent change = (new − old) / old.
- Rows ranked at only one of the two snapshots are listed as newly ranked or no longer ranked, not as price moves. A row that was held as stale at either end is not treated as a price.
- The window spans the whole freeze, so a move may have happened at any point between the two snapshots. Daily snapshots inside the freeze do not exist, and none are invented. History also has earlier gaps (no snapshots on 2026-11-07, 2026-11-08, 2026-12-12 or 2026-12-13).
- Tables show the 10 largest moves by absolute percent change in each bucket. Ties are ordered by vendor, GPU and tier.
- Each row's "last verified" is when that price was last confirmed on the vendor's page or API. Prices can change after that, so check the vendor page before renting.
- Every figure is produced and checked by `generate_movers.py` (exit 0 = output matches the feeds, 1 = mismatch, 2 = feed unavailable).

## Query these prices from an agent (MCP)

The same Lantern Works price data is available through a free, read-only MCP server. No API key is needed. Setup details: [Lantern Works for agents](https://thelanternworks.com/for-agents/?ref=movers).

Hosted endpoint, nothing to install (Claude Code):

```
claude mcp add --transport http lantern-works-gpu-prices "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=movers"
```

Or run it locally: `uvx lantern-works-deals-mcp` (or `pip install lantern-works-deals-mcp`).

First call, as shown on the for-agents page:

```
estimate_job_cost(gpu_family="A100", job_hours=8)
```

It returns the compute cost of one 8-hour A100 job among tracked providers, lowest current compute subtotal first, with each vendor's source page and check time. Check `missing_costs` (storage, egress, taxes). For recent price moves, `get_price_moves(period="weekly")` returns the biggest daily or 7-day tracked moves. Prices change, so each call uses the current feed.

## Referral disclosure

Some vendors in our feed have referral links, and Lantern Works may earn a commission if you sign up through them. Referral status never affects ranking or which moves are listed. Referral vendors appearing in the tables above: RunPod, Vast.ai. Rows are marked "yes (referral)" where the feed flags them. EverXCloud is an independent provider with no affiliate arrangement with Lantern Works; its rows are marked "no (no referral)". See the [affiliate disclosure](https://thelanternworks.com/disclosure/).

## Data and license

- Price data: [Lantern Works GPU price feed](https://thelanternworks.com/api/v1/gpu-prices.json) and [history](https://thelanternworks.com/api/v1/gpu-prices/history.json), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Attribution: Lantern Works (https://thelanternworks.com).
- GPU-hour price only: storage, egress, extra vCPU/RAM and taxes are not included.
- Spot and on-demand figures are provider-listed rates, not guarantees of availability.
- Found a wrong price? [Report it](https://thelanternworks.com/report-price/).
