#!/usr/bin/env bash
# bb:mode=oneshot
# bb:interval=30s
# bb:timeout=5s
# bb:enabled=true
PCT=$(df -P . | awk 'NR==2 {gsub("%","",$5); print $5}')
LVL="info"
if [ "${PCT:-0}" -ge 90 ]; then LVL="warn"; fi
printf '{"level":"%s","msg":"disk %s%% full","source":"disk-watch","fields":{"pct":%s}}\n' "$LVL" "$PCT" "$PCT"
