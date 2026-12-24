# A100 vs H100 vs L40S Hourly Cost: 70B Inference and LoRA Fine-Tuning

**Proposed slug:** `/compare/a100-vs-h100-vs-l40s-hourly-cost/` (matches the existing `/compare/` convention)
**Status:** Draft (not published).
**Title tag (proposed):** A100 vs H100 vs L40S Hourly Cost: 70B Inference and LoRA Fine-Tuning
**Meta description (proposed):** Compare A100 80 GB, H100 PCIe, H100 SXM and L40S rental prices per GPU-hour, with cost per GB of VRAM and 100-hour and 730-hour compute-only estimates, and VRAM and precision tradeoffs for 70B inference and LoRA fine-tuning.

{{STALE_BANNER}}

{{FEED_STATUS_LINE}}

## Short answer

- **A100 80 GB** (Ampere) has 80 GB HBM2e. It supports TF32, BF16 and FP16 Tensor Cores, but not FP8. It comes as PCIe (300 W) and SXM (400 W).
- **H100** (Hopper) also has 80 GB, and adds an FP8 Transformer Engine. H100 PCIe is rated 350 W; H100 SXM up to 700 W with NVLink at 900 GB/s.
- **L40S** (Ada Lovelace) has 48 GB GDDR6 with ECC, 350 W, PCIe Gen4, and an FP8 Transformer Engine. It has no NVLink.
- For a 70B model, the main question is whether the weights, KV cache and (for fine-tuning) optimizer state fit in one GPU's memory at the precision you use. The second question is cost per hour and per GB of VRAM. The tables below answer the cost question from the feed. This page gives no throughput (tokens/sec) figures.

## Hardware specs (NVIDIA official sources, retrieved 2026-12-24)

| Spec | A100 80 GB PCIe | A100 80 GB SXM | H100 PCIe | H100 SXM | L40S |
|---|---|---|---|---|---|
| Architecture | Ampere | Ampere | Hopper | Hopper | Ada Lovelace |
| GPU memory | 80 GB HBM2e | 80 GB HBM2e | 80 GB HBM2e | 80 GB | 48 GB GDDR6 with ECC |
| Memory bandwidth | 1,935 GB/s | 2,039 GB/s | 2,000 GB/s | 3.35 TB/s | 864 GB/s |
| FP8 | Not on Ampere (Tensor Cores: TF32, BF16, FP16, INT8) | Not on Ampere (Tensor Cores: TF32, BF16, FP16, INT8) | Supported (Hopper Transformer Engine) | FP8 Tensor Core 3,958 TFLOPS (with sparsity) | FP8 Transformer Engine: 733 TFLOPS (1,466 with sparsity) |
| BF16 Tensor Core | 312 TFLOPS (624 with sparsity) | 312 TFLOPS (624 with sparsity) | Not listed in the PCIe product brief | 1,979 TFLOPS (with sparsity) | 362.05 TFLOPS (733 with sparsity) |
| Max power / TDP | 300 W | 400 W | 350 W | Up to 700 W (configurable) | 350 W |
| Interconnect | NVLink Bridge for 2 GPUs, 600 GB/s; PCIe Gen4 64 GB/s | NVLink 600 GB/s; PCIe Gen4 64 GB/s | PCIe Gen5; NVLink bridge between two cards, 900 GB/s bidirectional | NVLink 900 GB/s; PCIe Gen5 128 GB/s | PCIe Gen4 x16, 64 GB/s bidirectional; no NVLink |
| MIG | Up to 7 instances | Up to 7 instances | Supported (seven instances) | Up to 7 instances | No |

Sources: [NVIDIA A100 product page](https://www.nvidia.com/en-us/data-center/a100/) (80 GB PCIe and SXM columns); [NVIDIA H100 PCIe GPU Product Brief PB-11133-001_v02](https://www.nvidia.com/content/dam/en-zz/Solutions/gtcs22/data-center/h100/PB-11133-001_v01.pdf); [NVIDIA H100 product page](https://www.nvidia.com/en-us/data-center/h100/); [NVIDIA L40S product page](https://www.nvidia.com/en-us/data-center/l40s/). All retrieved 2026-12-24. The A100 also exists as a 40 GB version. A100 40 GB rows in the feed are listed in their own section below and are never mixed with A100 80 GB rows.

## Price comparison by tier

All prices are per GPU-hour in USD, from the Lantern Works feed [gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json), `feed_updated_at` **{{FEED_UPDATED_AT}}** ({{FEED_UPDATED_AT_ET}}). {{PRICE_DATE_NOTE}}

**How rows are grouped**

- **On-demand**, **spot / interruptible**, and **community / marketplace** are shown separately and never mixed.
- Only single-GPU offers (`gpu_count` = 1) are used in the tier tables.
- **A100 80 GB PCIe** = "A100 PCIe" rows with `vram_gb` 80. **A100 80 GB SXM** = "A100 SXM" rows with `vram_gb` 80. **A100 80 GB (form factor not stated)** = rows named "A100" or "A100 NVLink" with `vram_gb` 80. The vendor does not say PCIe or SXM for these, so they are not counted in the PCIe or SXM groups.
- **Any A100 row with `vram_gb` 40** goes to the separate A100 40 GB section.
- **H100 PCIe** and **H100 SXM** follow the same rules as the H100 vs H200 vs B200 page. H100 rows with no stated form factor, and H100 NVL, are listed separately.
- Reserved and dedicated-monthly plans, multi-GPU instance rows and shared-GPU (MIG slice) rows are left out of the tier tables and counted in the separated-rows section.
- **$/GB VRAM-hr** = hourly price ÷ the row's `vram_gb`. **100-hour** and **730-hour** costs = hourly price × 100 and × 730. These are **compute-only** estimates: they exclude storage, egress, taxes, idle time and interruption. 730 hours is 24/7 for a 30.4-day month.
- Vendors marked **(referral)** have a Lantern Works referral link (feed `affiliate: true`). EverXCloud rows, once in the feed, are marked **(no referral)**.

{{SUMMARY_TABLE}}

### On-demand

{{ONDEMAND_TABLE}}

### Spot / interruptible

{{SPOT_TABLE}}

### Community / marketplace (not on-demand, not spot)

{{COMMUNITY_TABLE}}

### A100 40 GB (kept separate from A100 80 GB)

{{A100_40GB_TABLE}}

### Other separated rows (form factor not stated, NVL, multi-GPU, reserved, shared slices)

{{OTHER_VARIANTS_TABLE}}

{{EVERX_CALLOUT}}

## 70B inference and LoRA fine-tuning: VRAM, precision and cost tradeoffs

This section compares memory and precision only. It does not measure speed. Whether a setup fits depends on the model, quantization format, context length, batch size and serving framework, so test your own configuration.

**Weight memory for a 70B-parameter model (arithmetic only: parameters × bytes per parameter, before KV cache and runtime overhead)**

| Weight precision | Bytes per parameter | Weights only, 70B parameters |
|---|---|---|
| BF16 / FP16 | 2 | about 140 GB |
| 8-bit | 1 | about 70 GB |
| 4-bit | 0.5 | about 35 GB |

- **BF16 / FP16 70B inference** needs about 140 GB for weights alone, which is more than one 80 GB A100/H100 or one 48 GB L40S. It needs multiple GPUs, for example 2 × 80 GB.
- **8-bit 70B inference** needs about 70 GB for weights. That leaves little room on one 80 GB A100 or H100 once the KV cache and overhead are added, and it does not fit on one 48 GB L40S.
- **4-bit 70B inference** needs about 35 GB for weights. That can fit on one 80 GB A100 or H100 with room for KV cache, or on one 48 GB L40S if the context and batch are modest. Two 48 GB L40S cards give 96 GB in total, but only if the framework splits the model across both cards.
- **Precision support:** H100 and L40S have an FP8 Transformer Engine. A100 supports TF32, BF16, FP16 and INT8 Tensor Core math but not FP8. If your serving stack uses FP8, that favors H100 or L40S. Quantized 4-bit and 8-bit formats are handled by the inference software, and support varies by framework.
- **LoRA fine-tuning** trains small adapter weights while the base model stays frozen, so it needs less extra memory than full fine-tuning. Even so, the frozen base weights, activations and adapter gradients must fit. A 4-bit base model (QLoRA-style) lowers the base-weight memory. Compare the hourly prices above for the GPU that fits your setup, and multiply by your expected run time.
- **Cost comparison:** use **$/GB VRAM-hr** when memory is the constraint, and cost per hour when one GPU is enough. For multi-GPU setups, multiply the per-GPU price by the number of GPUs. Multi-GPU instance prices can differ from single-GPU prices and are excluded from the tables above.

## Hidden costs to check

- **Storage and egress:** the feed prices are GPU-hour only. Model storage and outbound data transfer are often billed separately.
- **Spot / interruptible:** the provider can reclaim these GPUs. Checkpoint fine-tuning runs.
- **Community / marketplace hosts:** availability and reliability vary by host.
- **Multi-GPU minimums:** some offers are sold only as 2-, 4- or 8-GPU instances.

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
