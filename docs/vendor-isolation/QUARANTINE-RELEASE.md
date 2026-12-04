# Releasing a sticky vendor-health quarantine

`refresh_gpu_prices` skips any vendor file with a vendor-level `stale` object
(`held (vendor-level, untouched)`). After a vendor-health failure, that flag is
left in place on purpose: last-good rows stay in `held_stale` until a human
releases the vendor and a new official scrape verifies a price.

## Release steps

1. Confirm the underlying test is green, or decide the last-good hold should end
   (for example the assertion was updated, or the source page was re-cited).
2. In `data/gpu_pricing/<vendor>.json`, **delete the vendor-level `stale` object only**.
   Do not invent or refresh `checked_at`, `verified_at`, quotes, or evidence.
3. Re-run the official job (`gpu-refresh` or `scout-import`) so a new scrape can
   be parsed and verified. Do not hand-edit prices.
4. The next successful vendor-health run (no failures for that vendor) removes
   `ops/logs/ALERT-vendor-health-<job>.txt`.

Do not remove `stale` just to "unstick" a still-failing test — that would
republish a row the health check rejects. Prefer fixing or updating the
assertion, then releasing.

Test ids that triggered the hold live in the ALERT/report, not in `stale.reason`
(the reason is stable so a later identical quarantine does not churn the vendor
file or defeat "No data changes").
