# Architecture

`runlog-cli` is split into five layers under `bbx/`:

## 1. Recorder (`bbx/recorder/`)
- `runner.py` spawns the target command, captures stdout and stderr, forwards signals (`SIGINT`, `SIGTERM`, `SIGHUP`), and samples process CPU and memory via `psutil`.
- `redact.py` strips tokens, API keys, passwords, and private keys from captured lines before they are written to disk.

## 2. Storage (`bbx/store/`)
- `db.py` manages a local SQLite database at `~/.bb/bb.db` in WAL mode.
- `migrations/0001_initial.sql` defines tables for runs, events, environment snapshots, resource samples, and incidents.

## 3. Collectors (`bbx/collectors/` and `bbx/scripts/`)
- `snapshot.py` captures environment state before and after a run.
- Portable Bash scripts in `bbx/scripts/` collect git state (`git_state.sh`), system info (`sysinfo.sh`), listening ports (`ports.sh`), and run HTTP/TCP probes (`probe/http.sh`, `probe/tcp.sh`).

## 4. Analysis (`bbx/analysis/`)
- `timestamps.py` and `level.py` normalize timestamps and infer log severity (`INFO`, `WARN`, `ERROR`, `FATAL`).
- `detectors.py` scans events for crashes, fatal logs, error bursts, and memory leaks, then builds an incident report with the earliest anomaly.
- `diff.py` compares a failed run's snapshot against the last passing run (lockfiles, config files, listening ports, git HEAD).
- `junit.py` and `stats.py` parse JUnit XML and compute test/error trends with `pandas` and `numpy`.

## 5. CLI and Dashboard (`bbx/cli/` and `bbx/server/`)
- `bbx/cli/main.py` exposes all `bb` commands via Typer.
- `bbx/server/app.py` serves a FastAPI backend on `127.0.0.1:7777` with Host/Origin checks and Server-Sent Events (`/api/stream`) for the static frontend in `bbx/ui/static/`.
