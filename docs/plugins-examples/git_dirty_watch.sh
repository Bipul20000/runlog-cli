#!/usr/bin/env bash
# bb:mode=oneshot
# bb:interval=30s
# bb:timeout=5s
# bb:enabled=true
COUNT=$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')
printf '{"level":"info","msg":"git dirty files: %s","source":"git-dirty","fields":{"count":%s}}\n' "$COUNT" "$COUNT"
