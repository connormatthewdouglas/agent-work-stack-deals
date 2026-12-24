# H100 vs H200 vs B200 Hourly Cost: On-Demand, Spot and Marketplace Prices

**Proposed slug:** `/compare/h100-vs-h200-vs-b200-hourly-cost/` (matches the existing `/compare/` convention, e.g. `/compare/runpod-vs-verda-gpu-prices/`)
**Status:** Draft (not published).
**Title tag (proposed):** H100 vs H200 vs B200 Hourly Cost: On-Demand, Spot and Marketplace
**Meta description (proposed):** Compare H100 PCIe, H100 SXM, H200 and B200 rental prices per GPU-hour, with cost per GB of VRAM and 100-hour and 730-hour compute-only estimates, from the Lantern Works GPU price feed.

{{STALE_BANNER}}

{{FEED_STATUS_LINE}}

## Short answer

- **H100 PCIe** is the lower-power H100 card (80 GB HBM2e, 350 W). **H100 SXM** has the same 80 GB but more memory bandwidth (3.35 TB/s) and NVLink at 900 GB/s. Prices for the two are kept separate below, because vendors price them differently.
- **H200 SXM** keeps Hopper compute but has 141 GB of HBM3e at 4.8 TB/s. It helps when a model or KV cache does not fit comfortably in 80 GB.
- **B200** (HGX B200) has 180 GB of HBM3E, 7.7 TB/s of memory bandwidth, FP4 Tensor Cores and fifth-generation NVLink at 1.8 TB/s.
- Which one is cheapest per hour changes with the tier (on-demand, spot, or community/marketplace) and with the vendor. Use the tables below, which are rebuilt from the feed.

## Hardware specs (NVIDIA official sources, retrieved 2026-12-24)

| Spec | H100 PCIe | H100 SXM | H200 SXM | B200 (HGX B200) |
|---|---|---|---|---|
| Architecture | Hopper | Hopper | Hopper | Blackwell |
| GPU memory | 80 GB HBM2e | 80 GB | 141 GB HBM3e | 180 GB HBM3E |
| Memory bandwidth | 2,000 GB/s | 3.35 TB/s | 4.8 TB/s | 7.7 TB/s |
| FP8 Tensor Core | Supported (Hopper Transformer Engine); no per-card FP8 figure in the PCIe product brief | 3,958 TFLOPS (with sparsity) | 3,958 TFLOPS (with sparsity) | 9 PFLOPS FP8/FP6 (sparse; dense is half) |
| FP4 Tensor Core | Not supported (Hopper) | Not supported (Hopper) | Not supported (Hopper) | 18 PFLOPS (sparse; dense is half) |
| Max power / TDP | 350 W | Up to 700 W (configurable) | Up to 700 W | Configurable up to 1,000 W |
| GPU-to-GPU interconnect | PCIe Gen5; NVLink bridge between two cards, 900 GB/s bidirectional | NVLink 900 GB/s; PCIe Gen5 128 GB/s | NVLink 900 GB/s; PCIe Gen5 128 GB/s | Fifth-generation NVLink 1.8 TB/s; PCIe Gen5 128 GB/s |
| Form factor | PCIe, dual-slot | SXM | SXM | SXM (HGX) |

Sources: [NVIDIA H100 PCIe GPU Product Brief PB-11133-001_v02](https://www.nvidia.com/content/dam/en-zz/Solutions/gtcs22/data-center/h100/PB-11133-001_v01.pdf); [NVIDIA H100 product page](https://www.nvidia.com/en-us/data-center/h100/); [NVIDIA H200 product page](https://www.nvidia.com/en-us/data-center/h200/) (NVIDIA marks the H200 specs "preliminary"); [NVIDIA Blackwell datasheet](https://dam-cdn.nvd.orangelogic.com/AssetLink/y441155802qub41q118b2852i557jem5.pdf) (linked from the [NVIDIA HGX page](https://www.nvidia.com/en-us/data-center/hgx/)) (per-GPU HGX B200 column); [NVIDIA DGX B200 page](https://www.nvidia.com/en-us/data-center/dgx-b200/) (8 GPUs, 1,440 GB total HBM3e, which is 180 GB per GPU). All retrieved 2026-12-24. NVIDIA does not publish a "192 GB" B200 figure in these sources, so this page uses 180 GB, which matches the 180 GB B200 rows in the Lantern Works feed. H100 NVL (94 GB) and H200 NVL (141 GB, PCIe) are separate products and are listed separately below, not merged into the SXM rows.

## Price comparison by tier

All prices are per GPU-hour in USD, taken from the Lantern Works feed [gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json), `feed_updated_at` **{{FEED_UPDATED_AT}}** ({{FEED_UPDATED_AT_ET}}). {{PRICE_DATE_NOTE}}

**How rows are grouped**

- **On-demand**, **spot / interruptible**, and **community / marketplace** are shown in separate tables and never mixed. Reserved and dedicated-monthly plans are left out because they need a commitment.
- Only single-GPU offers (`gpu_count` = 1) are used, so a per-GPU price from an 8-GPU instance is never compared with a single-card price.
- **H100 PCIe** = feed rows named "H100 PCIe". **H100 SXM** = rows named "H100 SXM", plus rows named just "H100" whose feed `form_factor` is SXM.
- **H100 (form factor not stated)** = rows named "H100" or "H100 NVLink" where the vendor does not say PCIe or SXM. These are listed on their own and not counted in either H100 column.
- **H200** = "H200" and "H200 SXM" (H200 NVL excluded). **B200** = "B200".
- **$/GB VRAM-hr** = hourly price ÷ the row's `vram_gb`. **100-hour** and **730-hour** costs = hourly price × 100 and × 730. These are **compute-only** estimates: they exclude storage, egress, taxes, idle time and (for spot) interruption. 730 hours is 24/7 for a 30.4-day month.
- Vendors marked **(referral)** have a Lantern Works referral link (feed `affiliate: true`).

{{SUMMARY_TABLE}}

### On-demand

{{ONDEMAND_TABLE}}

### Spot / interruptible

{{SPOT_TABLE}}

### Community / marketplace (not on-demand, not spot)

{{COMMUNITY_TABLE}}

### Other H100 / H200 variants (kept separate)

{{OTHER_VARIANTS_TABLE}}

## Which GPU fits which workload

This is a general guide based on the NVIDIA specs above. It is not a benchmark. Check fit and throughput on your own model and serving stack.

- **H100 PCIe tends to win on price for workloads that fit in 80 GB** and do not need NVLink across many GPUs. It is a 350 W PCIe card, so it fits standard servers. Good fits: fine-tuning or inference on models whose weights plus KV cache fit in 80 GB, batch inference, and single-GPU jobs.
- **H100 SXM** has the same 80 GB but 3.35 TB/s of bandwidth and NVLink at 900 GB/s. It suits multi-GPU training and high-throughput inference on 8-GPU HGX nodes, where GPU-to-GPU traffic matters. Pick it over PCIe when the job is bandwidth-bound or spans several GPUs, and the price gap is small.
- **H200 (141 GB HBM3e, 4.8 TB/s)** helps when a model, a long context or a large batch does not fit in 80 GB, or when memory bandwidth limits token throughput. One H200 can avoid splitting a model across two H100s (tensor parallelism), which saves the cost of a second GPU and the communication overhead. Compare the H200 hourly price with 2 × the H100 price for that case.
- **B200 (180 GB HBM3E, 7.7 TB/s, FP4)** pays off when the workload uses FP4 or FP8 inference, needs the extra memory and bandwidth, or runs multi-GPU jobs over NVLink 5 (1.8 TB/s). It costs more per hour in most tiers, so compare **cost per token or per job**, not just cost per hour. A faster GPU can be cheaper overall even at a higher hourly rate. This page does not measure throughput, so test it.

## Hidden costs to check

- **Storage and egress:** the feed prices are GPU-hour only. Persistent volumes, snapshot storage and outbound data transfer are billed separately by many vendors.
- **Spot / interruptible:** the provider can reclaim these GPUs. Checkpoint long jobs.
- **Community / marketplace hosts:** these are third-party or community machines. Availability, host reliability and interruption terms vary by host.
- **Multi-GPU minimums:** some offers are sold only as 2-, 4- or 8-GPU instances. Those are excluded from the tables above.
- **Taxes and region:** prices may exclude tax, and availability differs by region.

## Referral disclosure

{{REFERRAL_DISCLOSURE}}

## Refresh after the feed unfreezes

{{REFRESH_BLOCK}}

To refresh, run:

```
python3 generate_comparisons.py --feed https://thelanternworks.com/api/v1/gpu-prices.json --out-dir .
python3 generate_comparisons.py --check --out-dir .   # exit 0 = page matches the feed
```

The script refills every price, derived cost, date, banner and disclosure from the feed. It also picks up EverXCloud rows automatically once they are in the Lantern Works feed.

## Data license

Price data: Lantern Works GPU price feed, licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Attribute "Lantern Works (https://thelanternworks.com)".
