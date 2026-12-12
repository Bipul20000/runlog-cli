# Local HTTP & SSE API Reference

When you run `bb ui` (default `http://127.0.0.1:7777`), `runlog-cli` starts a FastAPI server backed by `~/.bb/bb.db`. Interactive OpenAPI docs are also available at `http://127.0.0.1:7777/api/docs` while the server is running.

## Security Headers

All endpoints pass through `check_host_origin` middleware:
- `Host` header (ignoring port) must be one of `127.0.0.1`, `localhost`, or `testserver`.
- If an `Origin` header is present, its hostname must also be one of `127.0.0.1`, `localhost`, or `testserver`.
- Requests failing either check receive `403 Forbidden`.

---

## Endpoints

### `GET /api/health`
Returns server status and package version.

```json
{"status": "ok", "version": "0.1.0"}
```

### `GET /api/runs`
List recorded runs in reverse chronological order.

- **Query parameters:**
  - `project` (`string`, optional): filter by `project_root`.
  - `status` (`string`, optional): filter by `running`, `passed`, `failed`, `killed`, or `crashed`.
  - `limit` (`int`, default `50`, `1..500`): maximum rows returned.
  - `before` (`int`, optional): cursor pagination (`id < before`).

### `GET /api/runs/{run_id}`
Returns the run record and its detected anomalies (`{"run": {...}, "anomalies": [...]}`). Returns `404` if not found.

### `GET /api/runs/{run_id}/events`
Returns captured log/system events for a run ordered by `seq ASC`.

- **Query parameters:**
  - `source` (`string`, optional): filter by process/source name.
  - `level` (`string`, optional): filter by `debug`, `info`, `warn`, `error`, or `fatal`.
  - `after_seq` (`int`, optional): return events with `seq > after_seq`.
  - `limit` (`int`, default `500`, `1..5000`).

### `GET /api/runs/{run_id}/report`
Returns the saved incident report (`{"report_md": "...", "report": {...}}`), or builds it on demand if not yet cached in `incidents`.

### `GET /api/runs/{run_id}/diff`
Compares the run's environment snapshot against a baseline.

- **Query parameters:**
  - `against` (`string`, default `"last-green"`): `"last-green"` or a specific numeric `run_id`.
- **Response:** `{"green_run_id": 10, "changes": [{"risk": "high", "category": "lockfile", "detail": "..."}]}`.

### `GET /api/runs/{run_id}/resources`
Returns time-series `resource_samples` (`ts_ns`, `pid`, `cpu_pct`, `rss_bytes`, `threads`, `open_fds`) ordered by `ts_ns ASC`.

### `GET /api/sessions/{session_id}/timeline`
Returns all events across all runs in a session ordered by `(ts_ns, source, seq)`.

### `GET /api/ports`
Runs `collect/ports.sh` and returns currently listening TCP ports (`[{"port": 5432, "pid": 1234, "proc": "postgres"}]`).

### `POST /api/ports/{port}/kill`
Finds the PID listening on `{port}` and sends `SIGTERM`. Returns `{"killed": true, "port": 5432, "pid": 1234}` or `404` if no listener is found.

### `GET /api/net`
Returns recorded outbound network events, optionally filtered by `?run_id=<id>`.

### `GET /api/stream`
Server-Sent Events (`text/event-stream`) stream polling every `1.5s`. Emits `event: run_update` with the latest run JSON whenever a new run appears, or `: keepalive` comments otherwise.
