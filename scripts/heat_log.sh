#!/bin/sh
# Heat-test logger for a pivot unit (Task 12): one CSV line per minute with
# time, CPU temperature, throttle flags and uptime. Stop with Ctrl-C / kill.
# Usage: scripts/heat_log.sh /var/lib/pivoteye/heat.csv
set -eu
out="${1:-heat.csv}"
[ -f "$out" ] || echo "utc,cpu_c,throttled,uptime_s" > "$out"
while true; do
  t=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  c=$(vcgencmd measure_temp | sed "s/temp=//; s/'C//")
  th=$(vcgencmd get_throttled | sed 's/throttled=//')
  up=$(cut -d' ' -f1 /proc/uptime)
  echo "$t,$c,$th,$up" >> "$out"
  sleep 60
done
