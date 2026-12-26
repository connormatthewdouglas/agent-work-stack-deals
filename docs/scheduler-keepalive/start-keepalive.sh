#!/bin/bash
# Idempotent: starts the detached scheduler keep-alive loop if it is not already running (P127 #2, staged).
# No cron/systemd on this box (PID 1 is tini, systemd offline, crontab missing), so the keep-alive is a setsid/nohup loop
# that survives the shell that started it and holds ops/locks/scheduler-keepalive.lock (single instance).
OPS="${LW_KEEPALIVE_OPS:-/workspace/lanternworks/ops}"
HERE="$(cd "$(dirname "$0")" && pwd)"
KA="$OPS/scheduler_keepalive.py"; [ -f "$KA" ] || KA="$HERE/scheduler_keepalive.py"
mkdir -p "$OPS/logs" "$OPS/locks"
pidf="$OPS/logs/scheduler-keepalive.pid"
if [ -f "$pidf" ]; then
  pid=$(cat "$pidf" 2>/dev/null)
  if [ -n "$pid" ] && [ -r "/proc/$pid/cmdline" ] && tr '\0' ' ' < "/proc/$pid/cmdline" | grep -q 'scheduler_keepalive.py --loop'; then
    echo "scheduler-keepalive loop already running pid $pid"; exit 0
  fi
fi
setsid nohup python3 "$KA" --loop >> "$OPS/logs/scheduler-keepalive.out" 2>&1 < /dev/null &
sleep 1
echo "scheduler-keepalive loop started pid $(cat "$pidf" 2>/dev/null || echo '?')"
