#!/usr/bin/env bash
# HTTP health probe: probe/http.sh <url> [expect_code]
set -u
URL="${1:-}"
EXPECT="${2:-200}"
if [ -z "$URL" ]; then
  printf '{"ok":false,"detail":"missing url"}\n'
  exit 0
fi

OUT="$(curl -s -o /dev/null -w '%{http_code} %{time_total}' --max-time 5 "$URL" 2>/dev/null || echo "000 0")"
CODE="${OUT%% *}"
TIME_S="${OUT##* }"
LAT_MS="$(awk -v t="$TIME_S" 'BEGIN {printf "%.2f", t * 1000}')"

if [ "$CODE" = "$EXPECT" ]; then
  printf '{"ok":true,"code":%s,"latency_ms":%s}\n' "$CODE" "$LAT_MS"
else
  printf '{"ok":false,"code":%s,"latency_ms":%s,"detail":"expected %s got %s"}\n' "$CODE" "$LAT_MS" "$EXPECT" "$CODE"
fi
