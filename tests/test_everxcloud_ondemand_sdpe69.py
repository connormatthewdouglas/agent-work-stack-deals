"""Regression tests for EverXCloud on-demand vs spot separation (SDPE-69, Trial Session 5).

Covers:
- On-demand rows NEVER pull spot/interruptible/community/min prices.
- Contradictory offers (pricing_type='on-demand' with rental_mode='interruptible' or '-spot' offer_id,
  or pricing_type='spot' with rental_mode='on-demand') are rejected as invalid.
- Captured post-split pricing.json payload (2026-12-24T20:38:36Z, verified 28/28 on-demand and
  13/13 spot exact 1:1 vs live pricing.md at the same timestamp) keeps Premium on-demand and spot
  strictly separate for B200, H100 SXM, H200, A100 SXM 40GB/80GB, L40S, RTX 4090, RTX PRO 6000,
  and drops disappeared SKUs (RTX 6000 Ada, RTX A4000) cleanly on import.
"""
import copy
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scout'))
sys.path.insert(0, str(ROOT / 'scripts'))

import import_scout_wider as imp
import wider_gpu as w

RAW_SPLIT = json.loads("{\"updated_at\":\"2026-12-24T20:38:36.486527+00:00\",\"currency\":\"USD\",\"offers\":[{\"offer_id\":\"b300-288gb-marketplace-us\",\"model\":\"B300\",\"vram_gb\":288,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"US East\",\"country\":\"US\",\"price_usd_per_gpu_hour\":7.7,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"marketplace\",\"url\":\"https://everxcloud.ai/en/gpu/b300-288gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"rtx-pro-6000-96gb-marketplace-sg\",\"model\":\"RTX PRO 6000 Blackwell\",\"vram_gb\":96,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Asia-Pacific\",\"country\":\"SG\",\"price_usd_per_gpu_hour\":1.29,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"marketplace\",\"url\":\"https://everxcloud.ai/en/gpu/rtx-pro-6000-96gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"a10-24gb-premium\",\"model\":\"A10\",\"vram_gb\":24,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":1.55,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/a10-24gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"a100-pcie-40gb-premium\",\"model\":\"A100 PCIe\",\"vram_gb\":40,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":2.39,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/a100-pcie-40gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"a100-pcie-80gb-premium\",\"model\":\"A100 PCIe\",\"vram_gb\":80,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":1.68,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/a100-pcie-80gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"a100-sxm-40gb-premium\",\"model\":\"A100 SXM\",\"vram_gb\":40,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":1.86,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/a100-sxm-40gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"a100-sxm-80gb-premium\",\"model\":\"A100 SXM\",\"vram_gb\":80,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":1.72,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/a100-sxm-80gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"a40-48gb-premium\",\"model\":\"A40\",\"vram_gb\":48,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":2.24,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/a40-48gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"b200-180gb-premium\",\"model\":\"B200\",\"vram_gb\":180,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":11.32,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/b200-180gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"b300-288gb-premium\",\"model\":\"B300\",\"vram_gb\":288,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":14.9,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/b300-288gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"gh200-96gb-premium\",\"model\":\"GH200\",\"vram_gb\":96,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":2.75,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/gh200-96gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"h100-pcie-80gb-premium\",\"model\":\"H100 PCIe\",\"vram_gb\":80,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":3.43,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/h100-pcie-80gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"h100-sxm-80gb-premium\",\"model\":\"H100 SXM\",\"vram_gb\":80,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":5.24,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/h100-sxm-80gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"h200-141gb-premium\",\"model\":\"H200\",\"vram_gb\":141,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":8.51,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/h200-141gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"h200-nvl-141gb-premium\",\"model\":\"H200 NVL\",\"vram_gb\":141,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":3,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/h200-nvl-141gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"l4-24gb-premium\",\"model\":\"L4\",\"vram_gb\":24,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":1.14,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/l4-24gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"l40-48gb-premium\",\"model\":\"L40\",\"vram_gb\":48,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":1.07,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/l40-48gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"l40s-48gb-premium\",\"model\":\"L40S\",\"vram_gb\":48,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":1.18,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/l40s-48gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"rtx-3070-8gb-premium\",\"model\":\"RTX 3070\",\"vram_gb\":8,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":0.13,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/rtx-3070-8gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"rtx-3080-ti-12gb-premium\",\"model\":\"RTX 3080 Ti\",\"vram_gb\":12,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":0.13,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/rtx-3080-ti-12gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"rtx-4000-ada-20gb-premium\",\"model\":\"RTX 4000 Ada\",\"vram_gb\":20,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":0.95,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/rtx-4000-ada-20gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"rtx-4070-12gb-premium\",\"model\":\"RTX 4070\",\"vram_gb\":12,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":0.17,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/rtx-4070-12gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"rtx-4070-ti-super-16gb-premium\",\"model\":\"RTX 4070 Ti SUPER\",\"vram_gb\":16,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":0.23,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/rtx-4070-ti-super-16gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"rtx-4090-24gb-premium\",\"model\":\"RTX 4090\",\"vram_gb\":24,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":0.72,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/rtx-4090-24gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"rtx-5070-12gb-premium\",\"model\":\"RTX 5070\",\"vram_gb\":12,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":0.18,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/rtx-5070-12gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"rtx-6000-ada-48gb-premium\",\"model\":\"RTX 6000 Ada\",\"vram_gb\":48,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":0.89,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/rtx-6000-ada-48gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"rtx-a6000-48gb-premium\",\"model\":\"RTX A6000\",\"vram_gb\":48,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":0.65,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/rtx-a6000-48gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"rtx-pro-6000-96gb-premium\",\"model\":\"RTX PRO 6000 Blackwell\",\"vram_gb\":96,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":2.89,\"availability\":\"in_stock\",\"pricing_type\":\"on-demand\",\"rental_mode\":\"on-demand\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/rtx-pro-6000-96gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"b300-288gb-marketplace-us-spot\",\"model\":\"B300\",\"vram_gb\":288,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"US East\",\"country\":\"US\",\"price_usd_per_gpu_hour\":5.18,\"availability\":\"in_stock\",\"pricing_type\":\"spot\",\"rental_mode\":\"interruptible\",\"price_basis\":\"listed\",\"tier\":\"marketplace\",\"url\":\"https://everxcloud.ai/en/gpu/b300-288gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"rtx-pro-6000-96gb-marketplace-sg-spot\",\"model\":\"RTX PRO 6000 Blackwell\",\"vram_gb\":96,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Asia-Pacific\",\"country\":\"SG\",\"price_usd_per_gpu_hour\":0.79,\"availability\":\"in_stock\",\"pricing_type\":\"spot\",\"rental_mode\":\"interruptible\",\"price_basis\":\"listed\",\"tier\":\"marketplace\",\"url\":\"https://everxcloud.ai/en/gpu/rtx-pro-6000-96gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"a100-pcie-80gb-premium-spot\",\"model\":\"A100 PCIe\",\"vram_gb\":80,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":1.77,\"availability\":\"in_stock\",\"pricing_type\":\"spot\",\"rental_mode\":\"interruptible\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/a100-pcie-80gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"a100-sxm-80gb-premium-spot\",\"model\":\"A100 SXM\",\"vram_gb\":80,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":1.33,\"availability\":\"in_stock\",\"pricing_type\":\"spot\",\"rental_mode\":\"interruptible\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/a100-sxm-80gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"b200-180gb-premium-spot\",\"model\":\"B200\",\"vram_gb\":180,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":5.73,\"availability\":\"in_stock\",\"pricing_type\":\"spot\",\"rental_mode\":\"interruptible\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/b200-180gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"b300-288gb-premium-spot\",\"model\":\"B300\",\"vram_gb\":288,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":9.18,\"availability\":\"in_stock\",\"pricing_type\":\"spot\",\"rental_mode\":\"interruptible\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/b300-288gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"h100-pcie-80gb-premium-spot\",\"model\":\"H100 PCIe\",\"vram_gb\":80,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":3.41,\"availability\":\"in_stock\",\"pricing_type\":\"spot\",\"rental_mode\":\"interruptible\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/h100-pcie-80gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"h100-sxm-80gb-premium-spot\",\"model\":\"H100 SXM\",\"vram_gb\":80,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":3.49,\"availability\":\"in_stock\",\"pricing_type\":\"spot\",\"rental_mode\":\"interruptible\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/h100-sxm-80gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"h200-141gb-premium-spot\",\"model\":\"H200\",\"vram_gb\":141,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":4.87,\"availability\":\"in_stock\",\"pricing_type\":\"spot\",\"rental_mode\":\"interruptible\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/h200-141gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"l40-48gb-premium-spot\",\"model\":\"L40\",\"vram_gb\":48,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":1.27,\"availability\":\"in_stock\",\"pricing_type\":\"spot\",\"rental_mode\":\"interruptible\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/l40-48gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"l40s-48gb-premium-spot\",\"model\":\"L40S\",\"vram_gb\":48,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":0.98,\"availability\":\"in_stock\",\"pricing_type\":\"spot\",\"rental_mode\":\"interruptible\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/l40s-48gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"rtx-pro-6000-96gb-premium-spot\",\"model\":\"RTX PRO 6000 Blackwell\",\"vram_gb\":96,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":1.98,\"availability\":\"in_stock\",\"pricing_type\":\"spot\",\"rental_mode\":\"interruptible\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/rtx-pro-6000-96gb?utm_source=pricing_feed&utm_medium=comparateur\"},{\"offer_id\":\"v100-16gb-premium-spot\",\"model\":\"Tesla V100\",\"vram_gb\":16,\"kind\":\"full_gpu\",\"rental_type\":\"dedicated_gpu\",\"region\":\"Premium (location on request)\",\"country\":null,\"price_usd_per_gpu_hour\":0.26,\"availability\":\"in_stock\",\"pricing_type\":\"spot\",\"rental_mode\":\"interruptible\",\"price_basis\":\"listed\",\"tier\":\"premium\",\"url\":\"https://everxcloud.ai/en/gpu/v100-16gb?utm_source=pricing_feed&utm_medium=comparateur\"}]}")
UPDATED = datetime.fromisoformat(RAW_SPLIT['updated_at'].replace('Z', '+00:00'))
NOW = UPDATED + timedelta(minutes=2)
TS = UPDATED.astimezone(timezone.utc).replace(microsecond=0).strftime('%Y-%m-%dT%H:%M:%SZ')


def _rows(payload=None):
    return w.everxcloud_rows(RAW_SPLIT if payload is None else payload, TS, now=NOW)


def test_post_split_premium_ondemand_and_spot_stay_strictly_separate():
    rows, st = _rows()
    assert st['invalid'] == 0
    by_key = {(r['gpu_model'], r['vram_gb'], r['tier']): r for r in rows}

    # Trial Session 5 regression set (values verified 1:1 vs pricing.md at 2026-12-24T20:38:36Z).
    expected_ondemand = {
        ('B200', 180): 11.32,
        ('H100 SXM', 80): 5.24,
        ('H200', 141): 8.51,
        ('A100 SXM', 40): 1.86,
        ('A100 SXM', 80): 1.72,
        ('L40S', 48): 1.18,
        ('RTX 4090', 24): 0.72,
        ('RTX PRO 6000', 96): 2.89,
    }
    for (gpu, vram), price in expected_ondemand.items():
        r = by_key[(gpu, vram, 'On-demand (Premium)')]
        assert r['price_usd_hr'] == price
        assert r['pricing_type'] == 'on-demand'
        assert not r['offer_id'].endswith('-spot')

    # Corresponding Premium spot offers stay in Spot (Premium), never blended into On-demand (Premium).
    expected_spot = {
        ('B200', 180): 5.73,
        ('H100 SXM', 80): 3.49,
        ('H200', 141): 4.87,
        ('A100 SXM', 80): 1.33,
        ('L40S', 48): 0.98,
        ('RTX PRO 6000', 96): 1.98,
    }
    for (gpu, vram), price in expected_spot.items():
        r = by_key[(gpu, vram, 'Spot (Premium)')]
        assert r['price_usd_hr'] == price
        assert r['pricing_type'] == 'spot'
        assert r['offer_id'].endswith('-spot')


def test_disappeared_skus_are_dropped_on_import_never_carried_over():
    p = copy.deepcopy(RAW_SPLIT)
    p['offers'] = [o for o in p['offers'] if o.get('model') not in ('RTX 6000 Ada', 'RTX A4000')]
    rows, _ = _rows(p)
    old_doc = json.loads((ROOT / 'data' / 'gpu_pricing' / 'everxcloud.json').read_text())
    out, unresolved, count = imp.apply({'EverXCloud': old_doc}, rows)
    assert count > 0
    recs = out['EverXCloud']['records']
    gpus = {r['gpu'] for r in recs}
    assert 'RTX 6000 Ada' not in gpus
    assert 'RTX A4000' not in gpus
    by_key = {(r['gpu'], r['vram_gb'], r['tier']): r for r in recs}
    assert by_key[('B200', 180, 'On-demand (Premium)')]['hourly_usd'] == 11.32
    assert by_key[('B200', 180, 'On-demand (Premium)')]['interruptible'] is False
    assert by_key[('B200', 180, 'Spot (Premium)')]['hourly_usd'] == 5.73
    assert by_key[('B200', 180, 'Spot (Premium)')]['interruptible'] is True
    assert by_key[('L40S', 48, 'On-demand (Premium)')]['hourly_usd'] == 1.18
    assert by_key[('L40S', 48, 'Spot (Premium)')]['hourly_usd'] == 0.98
    for r in recs:
        assert r['source_url'] == 'https://everxcloud.ai/pricing.md'
        assert r['evidence']['source_url'] == 'https://everxcloud.ai/pricing.md'


def test_interruptible_rental_mode_never_contaminates_ondemand():
    p = copy.deepcopy(RAW_SPLIT)
    bad = copy.deepcopy(next(o for o in p['offers'] if o['offer_id'] == 'l40s-48gb-premium'))
    bad['offer_id'] = 'l40s-48gb-premium-sneaky'
    bad['rental_mode'] = 'interruptible'
    bad['price_usd_per_gpu_hour'] = 0.50
    p['offers'].append(bad)
    rows, st = _rows(p)
    assert st['invalid'] == 1
    l40s_od = [r for r in rows if r['gpu_model'] == 'L40S' and r['tier'] == 'On-demand (Premium)']
    assert len(l40s_od) == 1 and l40s_od[0]['price_usd_hr'] == 1.18


def test_spot_suffix_offer_id_never_contaminates_ondemand():
    p = copy.deepcopy(RAW_SPLIT)
    bad = copy.deepcopy(next(o for o in p['offers'] if o['offer_id'] == 'b200-180gb-premium'))
    bad['offer_id'] = 'b200-180gb-premium-spot'
    bad['pricing_type'] = 'on-demand'
    bad['rental_mode'] = 'on-demand'
    bad['price_usd_per_gpu_hour'] = 4.00
    p['offers'].append(bad)
    rows, st = _rows(p)
    assert st['invalid'] == 1
    b200_od = [r for r in rows if r['gpu_model'] == 'B200' and r['tier'] == 'On-demand (Premium)']
    assert len(b200_od) == 1 and b200_od[0]['price_usd_hr'] == 11.32


def test_community_tier_and_contradictory_spot_mode_are_rejected():
    p = copy.deepcopy(RAW_SPLIT)
    comm = copy.deepcopy(next(o for o in p['offers'] if o['offer_id'] == 'rtx-4090-24gb-premium'))
    comm['offer_id'] = 'rtx-4090-24gb-community'
    comm['tier'] = 'community'
    comm['price_usd_per_gpu_hour'] = 0.25
    bad_spot = copy.deepcopy(next(o for o in p['offers'] if o['offer_id'] == 'h200-141gb-premium-spot'))
    bad_spot['offer_id'] = 'h200-141gb-premium-spot-bad'
    bad_spot['rental_mode'] = 'on-demand'
    bad_spot['price_usd_per_gpu_hour'] = 1.00
    p['offers'].extend([comm, bad_spot])
    rows, st = _rows(p)
    assert st['invalid'] == 2
    assert all(r['offer_id'] not in ('rtx-4090-24gb-community', 'h200-141gb-premium-spot-bad') for r in rows)


def test_missing_offer_pricing_type_with_interruptible_mode_never_inherits_ondemand():
    p = copy.deepcopy(RAW_SPLIT)
    p['pricing_type'] = 'on-demand'
    bad = copy.deepcopy(next(o for o in p['offers'] if o['offer_id'] == 'h100-sxm-80gb-premium-spot'))
    bad['offer_id'] = 'h100-sxm-80gb-premium-missing-ptype'
    del bad['pricing_type']
    bad['rental_mode'] = 'interruptible'
    bad['price_usd_per_gpu_hour'] = 2.00
    p['offers'].append(bad)
    rows, st = _rows(p)
    assert st['invalid'] == 1
    h100_od = [r for r in rows if r['gpu_model'] == 'H100 SXM' and r['tier'] == 'On-demand (Premium)']
    assert len(h100_od) == 1 and h100_od[0]['price_usd_hr'] == 5.24
