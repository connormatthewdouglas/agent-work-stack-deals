#!/bin/bash
# One keep-alive check (P127 #2, staged). Exit 0 = healthy or restarted; 1 = backoff / capped / restart-failed.
OPS="${LW_KEEPALIVE_OPS:-/workspace/lanternworks/ops}"
HERE="$(cd "$(dirname "$0")" && pwd)"
KA="$OPS/scheduler_keepalive.py"; [ -f "$KA" ] || KA="$HERE/scheduler_keepalive.py"
exec python3 "$KA" --ops "$OPS" "$@"
