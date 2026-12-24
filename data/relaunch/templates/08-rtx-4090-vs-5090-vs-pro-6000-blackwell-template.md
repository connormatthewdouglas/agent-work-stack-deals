# RTX 4090 vs RTX 5090 vs RTX PRO 6000 Blackwell: GPU Rental Cost Comparison

**Proposed slug:** `/compare/rtx-4090-vs-5090-vs-pro-6000-blackwell/` (matches the existing `/compare/` convention)
**Status:** Draft (not published).
**Title tag (proposed):** RTX 4090 vs RTX 5090 vs RTX PRO 6000 Blackwell: GPU Rental Cost
**Meta description (proposed):** Compare rental prices for the 24 GB RTX 4090, 32 GB RTX 5090 and 96 GB RTX PRO 6000 Blackwell per GPU-hour, with cost per GB of VRAM and 100-hour and 730-hour compute-only estimates, across on-demand, spot and marketplace tiers.

{{STALE_BANNER}}

{{FEED_STATUS_LINE}}

## Short answer

- **RTX 4090** (Ada Lovelace, consumer): 24 GB GDDR6X, 450 W, PCIe Gen 4.
- **RTX 5090** (Blackwell, consumer): 32 GB GDDR7, 1,792 GB/s, 575 W, PCIe Gen 5, with FP4 support.
- **RTX PRO 6000 Blackwell** (professional / data center): 96 GB GDDR7 with ECC, PCIe Gen 5, FP4 support. The Workstation Edition and Server Edition are rated up to 600 W; the Max-Q Workstation Edition is rated 300 W.
- The RTX PRO 6000 Blackwell has three to four times the VRAM of the consumer cards and ECC memory. The consumer cards usually cost less per hour. Compare **$/GB VRAM-hr** if memory is your limit, and cost per hour if 24 GB or 32 GB is enough.

## Hardware specs (NVIDIA official sources, retrieved 2026-12-24)

| Spec | GeForce RTX 4090 | GeForce RTX 5090 | RTX PRO 6000 Blackwell Workstation Edition | RTX PRO 6000 Blackwell Max-Q Workstation Edition | RTX PRO 6000 Blackwell Server Edition |
|---|---|---|---|---|---|
| Architecture | Ada Lovelace | Blackwell | Blackwell | Blackwell | Blackwell |
| Market | Consumer graphics card | Consumer graphics card | Professional workstation | Professional workstation (low power) | Data center |
| GPU memory | 24 GB GDDR6X | 32 GB GDDR7 | 96 GB GDDR7 with ECC | 96 GB GDDR7 with ECC | 96 GB GDDR7 with ECC |
| Memory bandwidth | Not listed on NVIDIA's current RTX 4090 spec page | 1,792 GB/s | 1,792 GB/s | 1,792 GB/s | 1,597 GB/s |
| AI formats | 4th-generation Tensor Cores; 1,321 AI TOPS | 5th-generation Tensor Cores, FP4; 3,352 AI TOPS | 5th-generation Tensor Cores, FP4 | 5th-generation Tensor Cores, FP4 | FP4 Tensor Core 4 PFLOPS; FP8 Tensor Core 2 PFLOPS |
| Max power | 450 W Total Graphics Power | 575 W Total Graphics Power | 600 W | 300 W | Up to 600 W (configurable) |
| Host interface | PCI Express Gen 4 | PCI Express Gen 5 | PCIe 5.0 x16 | PCIe Gen 5 | PCIe Gen 5 |

Sources: [NVIDIA GeForce RTX 4090 page](https://www.nvidia.com/en-us/geforce/graphics-cards/40-series/rtx-4090/) (specifications); [NVIDIA GeForce RTX 5090 page](https://www.nvidia.com/en-us/geforce/graphics-cards/50-series/rtx-5090/); [NVIDIA GeForce RTX 50 Series compare specs](https://www.nvidia.com/en-us/geforce/graphics-cards/compare/?section=compare-specs) (RTX 5090 memory bandwidth 1792 GB/sec); [NVIDIA RTX PRO 6000 Blackwell Workstation Edition page](https://www.nvidia.com/en-us/products/workstations/professional-desktop-gpus/rtx-pro-6000/) and its [datasheet](https://www.nvidia.com/content/dam/en-zz/Solutions/data-center/rtx-pro-6000-blackwell-workstation-edition/workstation-blackwell-rtx-pro-6000-workstation-edition-nvidia-us-3519208-web.pdf); [NVIDIA RTX PRO 6000 Blackwell Max-Q Workstation Edition page](https://www.nvidia.com/en-us/products/workstations/professional-desktop-gpus/rtx-pro-6000-max-q/); [NVIDIA RTX PRO 6000 Blackwell Server Edition page](https://www.nvidia.com/en-us/data-center/rtx-pro-6000-blackwell-server-edition/). All retrieved 2026-12-24. NVIDIA's current RTX 4090 pages do not publish a memory bandwidth figure, so none is given here.

## Price comparison by tier

All prices are per GPU-hour in USD, from the Lantern Works feed [gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json), `feed_updated_at` **{{FEED_UPDATED_AT}}** ({{FEED_UPDATED_AT_ET}}). {{PRICE_DATE_NOTE}}

**How rows are grouped**

- **On-demand**, **spot / interruptible**, and **community / marketplace** are shown separately and never mixed.
- Only single-GPU offers (`gpu_count` = 1) are used in the tier tables.
- **RTX 4090** = feed GPU name "RTX 4090". **RTX 5090** = "RTX 5090".
- **RTX PRO 6000 Blackwell** = feed GPU names "RTX PRO 6000", "RTX PRO 6000 Workstation", "RTX PRO 6000 Max-Q", "RTX PRO 6000 Server" and "RTX PRO 6000 Blackwell" (the name EverXCloud uses), all with `vram_gb` 96. The "Feed GPU name" column shows which edition each vendor lists. Rows named "RTX PRO 6000" do not say which edition, so they stay in this group with that name shown.
- **Not included:** "RTX 6000 Ada" (48 GB), "RTX A6000" (48 GB) and "Quadro RTX 6000" (24 GB) are different GPUs and never enter these tables.
- Shared-GPU rows (MIG slices or fractional shares), multi-GPU instance rows, and reserved or dedicated-monthly plans are left out of the tier tables and counted in the separated-rows section.
- **$/GB VRAM-hr** = hourly price ÷ the row's `vram_gb`. **100-hour** and **730-hour** costs = hourly price × 100 and × 730. These are **compute-only** estimates: they exclude storage, egress, taxes, idle time and interruption. 730 hours is 24/7 for a 30.4-day month.
- Vendors marked **(referral)** have a Lantern Works referral link (feed `affiliate: true`). EverXCloud rows, once in the feed, are marked **(no referral)**.

{{SUMMARY_TABLE}}

### On-demand

{{ONDEMAND_TABLE}}

### Spot / interruptible

{{SPOT_TABLE}}

### Community / marketplace (not on-demand, not spot)

{{COMMUNITY_TABLE}}

### Separated rows (multi-GPU, reserved / monthly, shared slices, similar "RTX 6000" names)

{{OTHER_VARIANTS_TABLE}}

{{EVERX_CALLOUT}}

## Which card fits which workload

This is a general guide based on the NVIDIA specs above, not a benchmark. Check fit on your own model and software.

- **RTX 4090 (24 GB):** a lower-cost consumer card for models and batches that fit in 24 GB, such as smaller LLMs, quantized models, image generation and development work.
- **RTX 5090 (32 GB):** 8 GB more memory than the RTX 4090, higher memory bandwidth than the RTX 4090 generation, and FP4 support. It suits workloads that need a little more VRAM than 24 GB.
- **RTX PRO 6000 Blackwell (96 GB, ECC):** fits much larger models, longer contexts or bigger batches on one GPU, and has ECC memory. It usually costs more per hour, so compare the 730-hour compute-only cost and the $/GB VRAM-hr figure. The edition (Workstation, Max-Q or Server) is set by the host; check the "Feed GPU name" column.
- **Consumer vs professional hosts:** RTX 4090 and RTX 5090 rentals are often on community or marketplace hosts. Check each host's interruption terms and reliability.

## Hidden costs to check

- **Storage and egress:** the feed prices are GPU-hour only.
- **Spot / interruptible:** the provider can reclaim these GPUs.
- **Community / marketplace hosts:** availability and reliability vary by host.
- **Shared slices:** MIG or fractional-GPU offers cost less but give only part of the card's memory. They are excluded from the tables above.

## Referral disclosure

{{REFERRAL_DISCLOSURE}}

## Refresh after the feed unfreezes

{{REFRESH_BLOCK}}

To refresh, run:

```
python3 generate_comparisons.py --feed https://thelanternworks.com/api/v1/gpu-prices.json --out-dir .
python3 generate_comparisons.py --check --out-dir .   # exit 0 = all comparison pages match the feed
```

The script refills every price, derived cost, date, banner, EverXCloud callout and disclosure from the feed. It also picks up EverXCloud rows automatically once they are in the Lantern Works feed.

## Data license

Price data: Lantern Works GPU price feed, licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Attribute "Lantern Works (https://thelanternworks.com)".
