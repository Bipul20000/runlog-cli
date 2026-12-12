# runlog-cli (`bb`)

## What it is

`runlog-cli` is a local command recorder and failure analyzer written in Python. It wraps any command you run, stores stdout, stderr, exit codes, and CPU/memory samples in a local SQLite database (`~/.bb/bb.db`), and gives you a CLI and web dashboard to inspect what happened.

## Why I built it / What problem it solves

When running local multi-process setups (API server, background workers, database, test runners), failures are hard to trace after the fact:
- Terminal logs scroll away or get lost when a process exits.
- One failing service triggers cascading errors in other services, hiding which error happened first.
- It is unclear what changed in your environment (git commit, lockfiles, config files, or listening ports) since the last time the command passed.

## How it solves it

1. **Record (`bb run -- <command>`)**:
   - Takes an environment snapshot (git HEAD, listening ports, lockfiles, config files) using Bash collectors in `bbx/scripts/collect/`.
   - Spawns your command, captures stdout/stderr, forwards signals (`SIGINT`, `SIGTERM`, `SIGHUP`), and samples process CPU and memory via `psutil`.
   - Strips tokens, API keys, passwords, and private keys (`bbx/recorder/redact.py`) before writing events to SQLite (`~/.bb/bb.db` in WAL mode).
2. **Analyze (`bb report`)**:
   - Normalizes timestamps and infers log severity (`INFO`, `WARN`, `ERROR`, `FATAL`).
   - Runs detectors (`bbx/analysis/detectors.py`) for crashes, fatal logs, error bursts, and memory leaks, then builds a timeline highlighting the earliest anomaly.
3. **Diff (`bb diff`)**:
   - Compares the failed run's environment snapshot against the last passing run to surface changed lockfiles, config files, git commits, or missing listening ports.
4. **Inspect (`bb ui`)**:
   - Starts a local FastAPI server on `127.0.0.1:7777` with Server-Sent Events (`/api/stream`) serving a web dashboard for timelines, resource graphs, ports, and diffs.

## What it provides

- **Command recording**: `bb run -- <cmd>`, `bb up` (multi-process via `bb.toml`), `bb tail`, `bb watch`.
- **Failure analysis**: `bb report`, `bb show <run_id>`, `bb diff`, `bb stats`.
- **Local web UI**: `bb ui` (timeline, incident view, resource usage, ports, and trends).
- **Debugging utilities**: `bb ports` (list/kill port owners), `bb net`, `bb doctor`, `bb guard` (secret scanner), `bb bisect`, `bb replay`.
- **Portability & plugins**: `bb export` / `bb import` (`.bbpack` bundles) and `bb plugins` (JSON-lines plugins).

## Install

Requires Python 3.10+ on macOS or Linux.

```bash
pip install -e .
```

## Quick usage

```bash
bb run -- python server.py
bb run -- pytest
bb report
bb diff
bb ui
```

Run `bb --help` to see all commands and flags.

## Project layout

- `bbx/cli/`: Typer CLI entry point (`main.py`).
- `bbx/recorder/`: Process runner, signal forwarding, and secret redaction.
- `bbx/store/`: SQLite WAL database wrapper and SQL migrations.
- `bbx/collectors/` & `bbx/scripts/`: Environment snapshotters and portable Bash 3.2+ probes.
- `bbx/analysis/`: Anomaly detectors, snapshot diffing, JUnit XML parsing, and stats.
- `bbx/server/` & `bbx/ui/`: FastAPI backend and static web dashboard.
- `bbx/plugins/`: JSON-lines plugin runner.

## Docs

- [Command reference](docs/commands.md)
- [Architecture](docs/architecture.md)
- [Plugin examples](docs/plugins-examples/)

## License

MIT — see [LICENSE](LICENSE).
