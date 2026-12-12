#!/usr/bin/env bash
# Collect git repository state as a single JSON line.
set -u
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=../lib/common.sh
. "$SCRIPT_DIR/../lib/common.sh"

TARGET_DIR="${1:-.}"
if ! git -C "$TARGET_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  printf '{"in_git":false}\n'
  exit 0
fi

HEAD_SHA="$(git -C "$TARGET_DIR" rev-parse HEAD 2>/dev/null || echo "")"
BRANCH="$(git -C "$TARGET_DIR" rev-parse --abbrev-ref HEAD 2>/dev/null || echo "")"
DIRTY=0
if [ -n "$(git -C "$TARGET_DIR" status --porcelain 2>/dev/null)" ]; then
  DIRTY=1
fi

printf '{"in_git":true,"head":"%s","branch":"%s","dirty":%s}\n' \
  "$(bb_json_escape "$HEAD_SHA")" \
  "$(bb_json_escape "$BRANCH")" \
  "$DIRTY"
