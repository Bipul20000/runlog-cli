#!/usr/bin/env bash
# Automated git bisect in a temporary worktree: bisect.sh <good> <bad> <cmd...>
set -u
GOOD="${1:-}"
BAD="${2:-HEAD}"
shift 2 || true
if [ -z "$GOOD" ] || [ $# -eq 0 ]; then
  echo "Usage: bisect.sh <good_rev> <bad_rev> <cmd...>" >&2
  exit 2
fi

WT_DIR="$(mktemp -d)"
cleanup() {
  git worktree remove --force "$WT_DIR" >/dev/null 2>&1 || rm -rf "$WT_DIR"
}
trap cleanup EXIT INT TERM

git worktree add --detach "$WT_DIR" "$BAD" >/dev/null 2>&1 || exit 1
cd "$WT_DIR" || exit 1
git bisect start "$BAD" "$GOOD" >/dev/null 2>&1 || exit 1
git bisect run "$@"
RES=$?
git bisect reset >/dev/null 2>&1 || true
exit "$RES"
