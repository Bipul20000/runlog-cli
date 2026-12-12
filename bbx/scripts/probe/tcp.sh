#!/usr/bin/env bash
# TCP health probe: probe/tcp.sh <host:port>
set -u
TARGET="${1:-}"
HOST="${TARGET%%:*}"
PORT="${TARGET##*:}"
if [ -z "$HOST" ] || [ -z "$PORT" ]; then
  printf '{"ok":false,"detail":"invalid host:port"}\n'
  exit 0
fi

if command -v nc >/dev/null 2>&1; then
  if nc -z -w 2 "$HOST" "$PORT" >/dev/null 2>&1; then
    printf '{"ok":true,"target":"%s"}\n' "$TARGET"
  else
    printf '{"ok":false,"target":"%s","detail":"connection refused"}\n' "$TARGET"
  fi
else
  if python3 -c "import socket,sys; s=socket.create_connection((sys.argv[1],int(sys.argv[2])),2); s.close()" "$HOST" "$PORT" 2>/dev/null; then
    printf '{"ok":true,"target":"%s"}\n' "$TARGET"
  else
    printf '{"ok":false,"target":"%s","detail":"connection refused"}\n' "$TARGET"
  fi
fi
