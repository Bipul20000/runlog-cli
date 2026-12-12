#!/usr/bin/env bash
# Portable Bash 3.2+ helpers for Blackbox collectors

set -u

bb_os() {
  uname -s 2>/dev/null || echo "unknown"
}

bb_json_escape() {
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  s="${s//$'\n'/\\n}"
  s="${s//$'\r'/\\r}"
  s="${s//$'\t'/\\t}"
  printf '%s' "$s"
}

bb_now_ns() {
  if command -v python3 >/dev/null 2>&1; then
    python3 -c 'import time; print(time.time_ns())'
  else
    printf '%s000000000\n' "$(date +%s)"
  fi
}
