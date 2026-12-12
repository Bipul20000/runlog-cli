#!/usr/bin/env bash
# bb:mode=oneshot
# bb:interval=15s
# bb:timeout=5s
# bb:enabled=true
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  printf '{"level":"info","msg":"docker daemon healthy","source":"docker-health"}\n'
else
  printf '{"level":"warn","msg":"docker daemon unreachable","source":"docker-health"}\n'
fi
