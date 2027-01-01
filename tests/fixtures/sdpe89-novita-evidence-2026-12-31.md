# Novita AI RTX 4090 source evidence

- `sdpe89-novita-rtx-4090-404-2026-12-31.html`: HTTP 404 response from https://novita.ai/gpu-instance/gpu/rtx-4090, captured around 10:42 AM ET on Dec 31, 2026. The same URL returned HTTP 404 without a redirect at 11:18 AM ET.
- `sdpe89-novita-gpus-console-explore-2026-12-31.html`: HTTP 200 server HTML from https://novita.ai/gpus-console/explore, captured at 11:19 AM ET on Dec 31, 2026. No RTX 4090 price is present in this HTML.
- `sdpe89-novita-gpus-console-explore-2026-12-31.webp`: browser screenshot of https://novita.ai/gpus-console/explore without signing in, at 11:22 AM ET on Dec 31, 2026. The content area is blank.

Additional observations reported with that browser check: the console pricing page (`console/pricing-console?gpu=1`) showed only storage prices, and https://novita.ai/pricing showed only Model API and Agent Sandbox pricing.

The retired vendor record is preserved unchanged in `data/gpu_pricing_history/novita.json`. Restore it only when Novita restores a public price and the price can be verified through the normal refresh path.
