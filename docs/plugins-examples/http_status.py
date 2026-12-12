#!/usr/bin/env python3
# bb:mode=oneshot
# bb:interval=10s
# bb:timeout=5s
# bb:enabled=true
import json
import urllib.request

url = "http://127.0.0.1:8000/health"
try:
    with urllib.request.urlopen(url, timeout=3) as resp:
        print(json.dumps({"level": "info", "msg": f"GET {url} -> {resp.status}", "source": "http-status"}))
except Exception as exc:
    print(json.dumps({"level": "warn", "msg": f"GET {url} failed: {exc}", "source": "http-status"}))
