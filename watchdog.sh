#!/bin/bash
# Watchdog for RR Proxy — restarts the proxy if it's not listening on PORT
# Add to crontab: */2 * * * * /path/to/hermes-round-robin/watchdog.sh
#
# Env vars (override defaults):
#   RR_PROXY_PORT   — port to check (default: 20428)
#   RR_PROXY_SCRIPT — path to rr_proxy_server.py (default: ./rr_proxy_server.py in script dir)
#   RR_PROXY_LOG    — log file for proxy stdout/stderr (default: /tmp/rr-proxy.log)
#   WATCHDOG_LOG    — log file for watchdog actions (default: /tmp/rr-proxy-watchdog.log)

set -u

PORT="${RR_PROXY_PORT:-20428}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="${RR_PROXY_SCRIPT:-$SCRIPT_DIR/rr_proxy_server.py}"
PROXY_LOG="${RR_PROXY_LOG:-/tmp/rr-proxy.log}"
WATCHDOG_LOG="${WATCHDOG_LOG:-/tmp/rr-proxy-watchdog.log}"

ts() { date '+%Y-%m-%d %H:%M:%S'; }

# Check if port is listening
if ! command -v lsof >/dev/null 2>&1; then
  echo "[$(ts)] ERROR: lsof not installed. Install with: apt install lsof" >> "$WATCHDOG_LOG"
  exit 1
fi

if lsof -i ":$PORT" >/dev/null 2>&1; then
  # Healthy — nothing to do
  exit 0
fi

# Not listening — restart
echo "[$(ts)] Port $PORT not listening, restarting RR Proxy..." >> "$WATCHDOG_LOG"

# Kill any stale instances
pkill -f "rr_proxy_server\.py" 2>/dev/null
sleep 1

# Start fresh — use setsid so the process detaches from cron shell
if [ ! -f "$SCRIPT" ]; then
  echo "[$(ts)] ERROR: $SCRIPT not found" >> "$WATCHDOG_LOG"
  exit 1
fi

nohup python3 "$SCRIPT" > "$PROXY_LOG" 2>&1 &
PID=$!
disown $PID 2>/dev/null || true

echo "[$(ts)] Started RR Proxy with PID $PID" >> "$WATCHDOG_LOG"

# Give it 2s to bind, then verify
sleep 2
if lsof -i ":$PORT" >/dev/null 2>&1; then
  echo "[$(ts)] RR Proxy is up on port $PORT (PID $PID)" >> "$WATCHDOG_LOG"
else
  echo "[$(ts)] WARNING: RR Proxy started (PID $PID) but port $PORT still not listening. Check $PROXY_LOG" >> "$WATCHDOG_LOG"
fi
