# Architecture

`runlog-cli` (`bb`) is a local-first command recorder and incident analyzer. All state is stored locally in a single SQLite database (`~/.bb/bb.db`) configured in WAL (Write-Ahead Logging) mode so reads from `bb ui` or `bb report` never block active recordings.

## End-to-End Data Flow

```mermaid
flowchart LR
    CMD["bb run -- <cmd>"] --> SNAP["Pre-run Snapshot\n(bbx/scripts/collect/*.sh)"]
    CMD --> PROC["Process Runner\n(bbx/recorder/runner.py)"]
    PROC --> REDACT["Secret Redaction\n(bbx/recorder/redact.py)"]
    REDACT --> DB[("SQLite WAL\n~/.bb/bb.db")]
    SNAP --> DB
    DB --> ANALYZE["Anomaly Detectors & Diff\n(bbx/analysis/)"]
    ANALYZE --> CLI["CLI Output\n(bb report / bb diff)"]
    DB --> SERVER["FastAPI + SSE\n(bbx/server/app.py)"]
    SERVER --> UI["Web Dashboard\n(bbx/ui/static/)"]
```

## 1. Process Recording (`bbx/recorder/`)

- **`runner.py`**:
  - Spawns the target command and attaches non-blocking readers to `stdout` and `stderr` using `selectors`.
  - Forwards `SIGINT`, `SIGTERM`, and `SIGHUP` to the child process so `Ctrl+C` behaves identically to running the command directly.
  - Runs a background sampler thread using `psutil` to record process CPU percentage and RSS memory at `--sample-interval` (default `1.0s`).
  - Records the final exit code and duration when the process terminates.
- **`redact.py`**:
  - Scans every captured line before persistence and replaces sensitive values (API tokens, bearer headers, passwords, private key blocks) with `[REDACTED]`.

## 2. Environment Collectors (`bbx/collectors/` and `bbx/scripts/`)

Before and after a run, `snapshot.py` invokes portable Bash 3.2+ scripts in `bbx/scripts/collect/`:
- `git_state.sh`: current branch, `HEAD` commit hash, and dirty working tree status.
- `ports.sh`: currently listening TCP ports and owning PIDs.
- `sysinfo.sh`: OS, Python version, and host metadata.

Additional probes in `bbx/scripts/probe/` (`http.sh`, `tcp.sh`) and tools in `bbx/scripts/tools/` (`guard.sh`, `bisect.sh`, `replay.sh`, `install_launchd.sh`) power `bb watch`, `bb guard`, `bb bisect`, `bb replay`, and `bb daemon`.

## 3. Storage Layer (`bbx/store/`)

- `db.py` manages connections, schema migrations (`migrations/0001_initial.sql`), and queries.
- Core tables:
  - `runs`: run ID, command, working directory, start/end timestamps, exit code, status (`PASS` / `FAILED`), session, and tags.
  - `events`: timestamped log lines (`ts_ns`, `seq`, `source`, `level`, `msg`) linked to `run_id`.
  - `snapshots`: JSON environment snapshots captured per run.
  - `resources`: periodic CPU and memory samples per run.
  - `incidents`: computed anomaly reports and root-cause verdicts.

## 4. Analysis & Diff Engine (`bbx/analysis/`)

- **`timestamps.py` & `level.py`**: normalizes timestamps to nanoseconds and infers log severity (`INFO`, `WARN`, `ERROR`, `FATAL`) when lines do not already carry a structured level.
- **`signatures.py`**: normalizes error messages into stable signatures (stripping line numbers, memory addresses, and timestamps) so repeated errors group together.
- **`detectors.py`**: runs four detectors on a failed run's events and resources:
  1. **Crash**: non-zero exit code or signal termination.
  2. **Fatal log**: first `FATAL` / `CRITICAL` / `PANIC` event.
  3. **Error burst**: N or more errors with the same signature within a short time window.
  4. **Memory leak**: sustained upward RSS memory trend across resource samples.
  It selects the earliest anomaly as the likely root cause and attaches rule-based next steps.
- **`diff.py`**: compares a failed run's snapshot against the most recent passing run for the same project, ranking changes by risk (`high` for lockfile/config/missing-port changes, `medium` for `git HEAD` changes).
- **`junit.py` & `stats.py`**: parses JUnit XML test reports and computes pass/fail trends using `pandas` and `numpy`.

## 5. Web Dashboard (`bbx/server/` and `bbx/ui/`)

- `bbx/server/app.py` serves a FastAPI application on `127.0.0.1:7777` with Host/Origin header validation.
- Exposes REST endpoints (`/api/runs`, `/api/runs/{id}/events`, `/api/runs/{id}/report`, `/api/runs/{id}/diff`, `/api/runs/{id}/resources`, `/api/ports`, `/api/net`) and a Server-Sent Events stream (`/api/stream`) for live updates.
- `bbx/ui/static/` (`index.html`, `app.js`, `styles.css`) is a zero-build static frontend.
