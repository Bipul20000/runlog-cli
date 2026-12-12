#!/usr/bin/env bash
# Environment doctor checks: prints JSON lines {check, status, detail, fix_hint}
set -u

DISK_KB="$(df -k . 2>/dev/null | awk 'NR==2 {print $4}')"
DISK_GB=$(( ${DISK_KB:-0} / 1048576 ))
if [ "$DISK_GB" -lt 2 ]; then
  printf '{"check":"disk_space","status":"warn","detail":"%s GB free","fix_hint":"Free up disk space"}\n' "$DISK_GB"
else
  printf '{"check":"disk_space","status":"ok","detail":"%s GB free","fix_hint":""}\n' "$DISK_GB"
fi

if [ -f ".env.example" ]; then
  MISSING=0
  while IFS='=' read -r k _; do
    case "$k" in
      ""|\#*) continue ;;
    esac
    if [ -z "${!k:-}" ]; then
      MISSING=$((MISSING + 1))
    fi
  done < .env.example
  if [ "$MISSING" -gt 0 ]; then
    printf '{"check":"env_vars","status":"warn","detail":"%s vars from .env.example not in env","fix_hint":"Export missing vars or check .env"}\n' "$MISSING"
  else
    printf '{"check":"env_vars","status":"ok","detail":"All .env.example vars present","fix_hint":""}\n'
  fi
fi

if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  printf '{"check":"git_repo","status":"ok","detail":"Inside git repository","fix_hint":""}\n'
else
  printf '{"check":"git_repo","status":"warn","detail":"Not a git repository","fix_hint":"git init"}\n'
fi
