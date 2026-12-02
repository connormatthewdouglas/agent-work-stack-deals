# Vendor isolation (ops patch)

Repo changes (classifier, `vendor_health.py`, `check_feed_integrity.py`, tests, `LW_JOB_GATE` hook) land with the branch.

The box job runner `ops/lw_job.sh` lives **outside** the repo. This directory has:

- `lw_job.sh.orig` — backup of the live script as of the pack
- `lw_job.sh.patched` — proposed script
- `lw_job.sh.patch` — unified diff

**Do not install on the live ops script until Mart/Gauge approve and Bjorn sets timing.**

Apply (after approval):

```bash
cp /workspace/lanternworks/ops/lw_job.sh /workspace/lanternworks/ops/lw_job.sh.bak-vendor-isolation
cd /workspace/lanternworks/ops
# if the live script is still identical to orig:
patch -p0 < /path/to/docs/vendor-isolation/lw_job.sh.patch
# or install the patched file after a byte-compare of the live script to orig
```

`ok()` still removes only `ALERT-<job>.txt`. Vendor-health alerts are `ALERT-vendor-health-<job>.txt` and a machine-readable `ops/logs/vendor-health-<job>-*.json`.

See also `QUARANTINE-RELEASE.md` for how to release a sticky vendor-level stale hold.
