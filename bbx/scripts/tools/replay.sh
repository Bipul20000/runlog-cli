#!/usr/bin/env bash
# Replay a recorded run in a temporary worktree: replay.sh <git_head> <cmd...>
set -u
HEAD_SHA="${1:-}"
shift 1 || true
if [ -z "$HEAD_SHA" ] || [ $# -eq 0 ]; then
  echo "Usage: replay.sh <git_head> <cmd...>" >&2
  exit 2
fi

if ! git cat-file -e "${HEAD_SHA}^{commit}" 2>/dev/null; then
  echo "Commit $HEAD_SHA not found locally." >&2
  exit 1
fi

WT_DIR="$(mktemp -d)"
cleanup() {
  git worktree remove --force "$WT_DIR" >/dev/null 2>&1 || rm -rf "$WT_DIR"
}
trap cleanup EXIT INT TERM

git worktree add --detach "$WT_DIR" "$HEAD_SHA" >/dev/null 2>&1 || exit 1
cd "$WT_DIR" || exit 1
"$@"
