#!/usr/bin/env bash
# Collect basic system info as a single JSON line (macOS + Linux).
set -u
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=../lib/common.sh
. "$SCRIPT_DIR/../lib/common.sh"

OS_NAME="$(uname -s 2>/dev/null || echo unknown)"
ARCH="$(uname -m 2>/dev/null || echo unknown)"
DISK_KB="$(df -k . 2>/dev/null | awk 'NR==2 {print $4}')"
DISK_GB=0
if [ -n "$DISK_KB" ]; then
  DISK_GB=$((DISK_KB / 1048576))
fi

printf '{"os":"%s","arch":"%s","disk_free_gb":%s}\n' \
  "$(bb_json_escape "$OS_NAME")" \
  "$(bb_json_escape "$ARCH")" \
  "$DISK_GB"
