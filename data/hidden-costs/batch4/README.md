# SEO batch 4 data pack

Vendor quotes and refetch text are Pulse's Gauge-GO'd 2026-11-29 pack
(Brain #1434, source `/workspace/pulse/reports/seo-batch4-vendor-egress-2026-11-29/`).
Quotes are frozen. GPU-hour tables in `pages/does-*/page.md` are generated
from the checkout's `api/v1/gpu-prices.json` by `scripts/seo_batch4_pages.py`
(via `scripts/seo_batch4/build_pages.py`) and must not be hand-edited.

Check:

```
python3 scripts/seo_batch4/check.py
python3 scripts/seo_batch4/check.py --feed https://thelanternworks.com/api/v1/gpu-prices.json
```
