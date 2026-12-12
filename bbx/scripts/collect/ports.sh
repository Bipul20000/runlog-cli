#!/usr/bin/env bash
# Collect listening TCP ports as JSON lines (macOS + Linux).
set -u
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=../lib/common.sh
. "$SCRIPT_DIR/../lib/common.sh"

if command -v lsof >/dev/null 2>&1; then
  lsof -nP -iTCP -sTCP:LISTEN 2>/dev/null | awk 'NR>1 {
    proc=$1; pid=$2; name=$9;
    n=split(name, parts, ":");
    port=parts[n];
    if (port ~ /^[0-9]+$/) {
      printf "{\"port\":%s,\"pid\":%s,\"proc\":\"%s\"}\n", port, pid, proc
    }
  }'
elif command -v ss >/dev/null 2>&1; then
  ss -ltnp 2>/dev/null | awk 'NR>1 {
    addr=$4;
    n=split(addr, parts, ":");
    port=parts[n];
    if (port ~ /^[0-9]+$/) {
      printf "{\"port\":%s,\"pid\":0,\"proc\":\"unknown\"}\n", port
    }
  }'
fi
