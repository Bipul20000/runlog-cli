# Architecture & Internals

`runlog-cli` (`bb`) is a local-first command recorder, failure analyzer, and diagnostics dashboard. It runs completely offline with zero external servers or cloud dependencies, persisting all runs, logs, snapshots, resource telemetry, and incident reports into a single SQLite database (`~/.bb/bb.db`).

---

## System Overview

```mermaid
flowchart LR
    CLI["CLI (bbx/cli/main.py)"] --> REC["Recorder (bbx/recorder/runner.py)"]
    CLI --> COL["Collectors (bbx/collectors/snapshot.py)"]
    COL --> SH["Bash 3.2+ Scripts (bbx/scripts/)"]
    REC --> RED["Secret Redactor (bbx/recorder/redact.py)"]
    REC --> LVL["Level & Timestamp Parser (bbx/analysis/)"]
    RED --> Q["In-Memory Queue + Batch Writer"]
    LVL --> Q
    Q --> DB[("SQLite WAL\n~/.bb/bb.db")]
    COL --> DB
    DB --> ANA["Detectors, Diff & Stats\n(bbx/analysis/)"]
    ANA --> CLI
    DB --> API["FastAPI + SSE\n(bbx/server/app.py)"]
    API --> UI["Static Web UI\n(bbx/ui/static/)"]
```

---

## 1. Command Recording (`bbx/recorder/runner.py`)

When you run `bb run -- <command>`:

1. **Project Root Resolution**: Walks upward from `cwd` looking for `.git` or `bb.toml` so runs executed in subdirectories still group under the same `project_root`.
2. **TTY vs Pipe Capture**:
   - **Interactive terminal (`sys.stdout.isatty() == True`)**: Opens a pseudoterminal via `pty.openpty()`. The child process attaches to `slave_fd` and the parent immediately closes `slave_fd` so `os.read(master_fd)` receives EOF on child exit. Using a PTY preserves ANSI colors, progress bars, and line-buffering behavior.
   - **Non-interactive / piped (`isatty() == False`)**: Spawns the child with `stdout=PIPE` and `stderr=PIPE`, multiplexing reads with `selectors.DefaultSelector` to preserve separate `stdout` and `stderr` stream tags without busy-waiting.
3. **Signal Forwarding**: Registers handlers for `SIGINT`, `SIGTERM`, and `SIGHUP` to forward signals directly to `proc.send_signal(signum)` and restores original handlers in `finally`.
4. **Resource Telemetry**: A background `sampler_loop` thread attaches `psutil.Process(proc.pid)` and records `cpu_pct`, `rss_bytes`, `threads`, and `open_fds` at `--sample-interval` (default `1.0s`).
5. **Async Batch Writer & Backpressure**:
   - Captured lines are pushed to an in-memory `queue.Queue`.
   - `writer_loop` flushes batches inside a single SQLite transaction whenever `len(batch) >= 200` **or** `0.1s` has elapsed.
   - Lines larger than `MAX_MSG_BYTES` (`16 KB`) are UTF-8-safely truncated (`fields["truncated"] = True`).
   - If the queue exceeds `BACKPRESSURE_LIMIT` (`50,000` pending events), `writer_loop` drops incoming `debug`-level lines (never `info`, `warn`, `error`, or `fatal`) and emits a `recorder_dropped` warning event.

---

## 2. Secret Redaction & Log Normalization (`bbx/recorder/redact.py`, `bbx/analysis/`)

Before any event reaches the queue or database:

- **`Redactor` (`redact.py`)**: Scans every line against built-in regex patterns (`aws_key`, `github_token`, `sk_token`, `bearer`, `private_key`, `password_kv`, `secret_kv`) plus any user-defined `redact_patterns` in `bb.toml`, replacing matches with `[REDACTED:<kind>]`.
- **`infer_level` (`level.py`)**: Assigns severity (`debug`, `info`, `warn`, `error`, `fatal`) in 4 stages:
  1. Structured JSON (`level`, `severity`, `lvl` fields).
  2. Logfmt (`level=<value>`).
  3. Known text prefixes (`FATAL`, `CRITICAL`, `panic:`, `ERROR`, `Traceback`, `npm ERR!`, `WARN`, etc.).
  4. Stream fallback (`stderr` defaults to `warn`; `stdout` defaults to `info`).
- **`parse_source_timestamp_ns` (`timestamps.py`)**: Extracts ISO-8601 or `HH:MM:SS` timestamps from log text and accepts them only if within `±5 seconds` of `capture_ns` to prevent embedded historical dates from corrupting timeline ordering.

---

## 3. Environment Snapshotting & Bash Collectors (`bbx/collectors/snapshot.py`, `bbx/scripts/`)

`collect_snapshot` gathers a structured snapshot of the local environment without storing raw secret values:

- **Portable Bash 3.2+ Scripts (`bbx/scripts/collect/`)**:
  - `git_state.sh`: `HEAD` commit SHA, current branch, and `dirty` working tree status.
  - `ports.sh`: listening TCP ports, PIDs, and process names via `lsof` (macOS/Linux) with `ss` fallback on Linux.
  - `sysinfo.sh`: OS name, CPU architecture, and free disk space (`disk_free_gb`).
- **File Integrity Hashes**: Computes `SHA-256` digests (64 KB streaming) for detected lockfiles (`package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, `poetry.lock`, `requirements.txt`, `Pipfile.lock`, `Cargo.lock`, `go.sum`, `Gemfile.lock`) and config files (`.env.example`, `docker-compose*.yml`, `Dockerfile`, and configured `snapshot_globs`).
- **`.env.example` Drift**: Records any variable defined in `.env.example` that is missing from `os.environ`.
- **HMAC-SHA256 Environment Hashing**: Generates a 32-byte per-install key at `~/.bb/secret.key` (`0600` permissions via `os.O_CREAT | os.O_EXCL`). Every `os.environ` value is hashed via `HMAC-SHA256(secret_key, value)` so `bb diff` can detect changed env vars without storing plaintext secrets or allowing rainbow-table guessing of low-entropy values.

---

## 4. Storage Layer & SQLite Schema (`bbx/store/db.py`, `0001_initial.sql`)

Connections use `timeout=30.0`, `check_same_thread=False`, `PRAGMA journal_mode=WAL`, `PRAGMA synchronous=NORMAL`, and `PRAGMA foreign_keys=ON`. WAL mode allows `bb ui` and `bb report` to read concurrently while `bb run` writes batches.

Schema migrations in `bbx/store/migrations/` are numbered (`0001_initial.sql`) and tracked idempotently in `schema_migrations`.

### Tables

| Table | Purpose | Key Columns & Indexes |
|---|---|---|
| `sessions` | Multi-process / grouped sessions | `id`, `name`, `project_root`, `started_ns`, `ended_ns` |
| `runs` | One row per command run | `id`, `session_id`, `project_root`, `name`, `command`, `status`, `exit_code`, `signal`, `git_head`, `git_dirty`, `tags` (`idx_runs_project_cmd`) |
| `events` | Captured log and system lines | `id`, `run_id`, `session_id`, `seq`, `capture_ns`, `source_ns`, `ts_ns`, `source`, `stream`, `level`, `message`, `fields` (`idx_events_run_ts`, `idx_events_session_ts`) |
| `anomalies` | Detected failure anomalies | `id`, `run_id`, `detector`, `severity`, `ts_ns`, `source`, `summary`, `evidence`, `confidence` |
| `snapshots` | Environment snapshots | `id`, `run_id`, `kind` (`start` \| `failure`), `ts_ns`, `data` |
| `resource_samples` | Periodic CPU & memory samples | `id`, `run_id`, `ts_ns`, `pid`, `cpu_pct`, `rss_bytes`, `threads`, `open_fds` (`idx_res_run_ts`) |
| `health_checks` | `bb watch` probe results | `id`, `session_id`, `run_id`, `name`, `target`, `ts_ns`, `ok`, `latency_ms`, `detail` |
| `net_events` | Outbound network events | `id`, `run_id`, `ts_ns`, `pid`, `proc`, `direction`, `remote`, `state`, `detail` |
| `test_results` | Parsed JUnit test outcomes | `id`, `run_id`, `test_id`, `status`, `duration_ms`, `message` (`idx_tests_id`) |
| `incidents` | Generated incident reports | `id`, `run_id`, `session_id`, `created_ns`, `first_anomaly_id`, `report_md`, `report_json` |

---

## 5. Analysis, Anomaly Detectors & Diff Engine (`bbx/analysis/`)

When a run exits with a non-zero exit code or signal (`status != "passed"`):

1. **Signature Normalization (`signatures.py`)**: `normalize_message` replaces UUIDs, timestamps, IPv4 addresses, Unix paths, quoted strings, hex values, and integers with placeholders (`<uuid>`, `<ts>`, `<ip>`, `<path>`, `<str>`, `<hex>`, `<num>`) and hashes the normalized template with an 8-byte `blake2b` digest.
2. **Detectors (`detectors.py`, `stats.py`)**:
   - `crash` (severity `5`): non-zero exit code or POSIX signal termination (`SIGKILL`, `SIGSEGV`, etc.).
   - `fatal_log` (severity `4`): `level == "fatal"` or regex match on `panic`, `segfault`, `segmentation fault`, `oom`, `out of memory`, `killed`.
   - `error_burst` (severity `3` or `4`): sliding two-pointer window over `(source, signature)` finding `>= error_burst_count` (default `5`) errors within `error_burst_window_s` (default `3.0s`).
   - `memory_leak` (severity `3`): `numpy.polyfit` linear regression over `>= 5` resource samples spanning `>= 60s`, flagging `slope > 5.0 MB/min` with `R^2 >= 0.8`.
3. **Root-Cause Selection (`find_first_anomaly`)**: Filters anomalies with `severity >= 3` and picks the **earliest by `ts_ns`** (so the upstream cause is surfaced rather than the final exit crash), building a causal chain of downstream anomalies from other sources within `10s`.
4. **Incident Report (`build_incident_report`)**: Generates Markdown and JSON reports with the verdict, up to 20 key `warn`/`error`/`fatal` events, optional environment diff, and rule-based next steps (`ECONNREFUSED` -> `bb ports`, `EADDRINUSE` -> `bb ports --kill`, etc.).
5. **Green-vs-Red Diff (`diff.py`)**: Matches the latest passing run (`status = 'passed'` with no `severity >= 3` anomalies) for the same `(project_root, name, command)` and ranks changes:
   - **High**: env var removed or HMAC hash changed, lockfile changed, config file changed, previously listening port missing.
   - **Medium**: env var added, `git HEAD` changed.
   - **Low**: system metrics (`disk_free_gb`) changed.
6. **Test Analytics (`junit.py`, `stats.py`)**: Parses JUnit XML files and flags **flaky tests** (`>= 5` runs, status-flip score `>= 0.2`, `>= 2` distinct failing runs) and **slow regressions** (`median(last 3) > 1.5 * p95(prior)`).

---

## 6. Local Web Server & Security Model (`bbx/server/app.py`, `bbx/plugins/runner.py`)

- **Loopback Binding**: `bb ui` binds strictly to `127.0.0.1` (default port `7777`).
- **Host/Origin Middleware**: Rejects requests whose `Host` or `Origin` header is not in `{"127.0.0.1", "localhost", "testserver"}` with `403 Forbidden`, protecting sensitive local actions such as `POST /api/ports/{port}/kill` from CSRF and DNS rebinding.
- **Live Updates**: `GET /api/stream` streams Server-Sent Events (`event: run_update`) every `1.5s` whenever a new run ID is recorded.
- **Plugin Sandboxing**: `run_plugin_oneshot` strips the host shell environment down to `PATH`, `HOME`, `BB_PROJECT_ROOT`, and explicitly allowlisted keys (`plugins.env_allowlist`) before executing user plugins.
