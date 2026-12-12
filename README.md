# Blackbox (`bb`)

Blackbox is a local command recorder and failure analyzer written in Python. It wraps any command you run, logs stdout, stderr, exit codes, and CPU/memory usage to a local SQLite database (`~/.bb/bb.db`), and points out what broke first when something fails.

I built this because debugging multi-process local setups (API + worker + DB) usually means digging through scrolled-away terminal logs after a crash. Blackbox keeps a local history so you can see the first error and what changed since the last passing run.

## How it works

1. **Record (`bb run -- <command>`)**:
   - Captures an environment snapshot (git HEAD, listening ports, lockfiles, config files) using Bash collectors in `bbx/scripts/collect/`.
   - Spawns your command, captures stdout/stderr, forwards signals (`SIGINT`, `SIGTERM`, `SIGHUP`), and samples process CPU and memory via `psutil`.
   - Strips tokens, API keys, passwords, and private keys (`bbx/recorder/redact.py`) before writing events to SQLite (`~/.bb/bb.db` in WAL mode).
2. **Analyze (`bb report`)**:
   - Normalizes timestamps and infers log severity (`INFO`, `WARN`, `ERROR`, `FATAL`).
   - Runs detectors (`bbx/analysis/detectors.py`) for crashes, fatal logs, error bursts, and memory leaks, then builds a timeline highlighting the earliest anomaly.
3. **Diff (`bb diff`)**:
   - Compares the failed run's environment snapshot against the last passing run to surface changed lockfiles, config files, git commits, or missing listening ports.
4. **Inspect (`bb ui`)**:
   - Starts a local FastAPI server on `127.0.0.1:7777` with Server-Sent Events (`/api/stream`) serving a web dashboard for timelines, resource graphs, ports, and diffs.

## Install

Requires Python 3.10+ on macOS or Linux.

```bash
pip install -e .
```

## Usage

```bash
bb run -- python server.py
bb run -- pytest
```

When a command fails, Blackbox prints the first anomaly and saves the run ID:

```bash
bb report        # timeline and likely root cause for the latest run
bb diff          # git, port, lockfile, and config changes since the last green run
bb ui            # local web dashboard at http://127.0.0.1:7777
```

Run `bb --help` to see all commands (`runs`, `show`, `ports`, `net`, `doctor`, `guard`, `bisect`, `replay`, `stats`, `plugins`).

## Project layout

- `bbx/cli/`: Typer CLI entry point (`main.py`).
- `bbx/recorder/`: Process runner, signal forwarding, and secret redaction.
- `bbx/store/`: SQLite WAL database wrapper and SQL migrations.
- `bbx/collectors/` & `bbx/scripts/`: Environment snapshotters and portable Bash 3.2+ probes.
- `bbx/analysis/`: Anomaly detectors, snapshot diffing, JUnit XML parsing, and stats.
- `bbx/server/` & `bbx/ui/`: FastAPI backend and static web dashboard.
- `bbx/plugins/`: JSON-lines plugin runner.
- `tests/unit/`: `pytest` unit test suite.
- `demo/chaos_app/`: Local multi-process failure simulator for trying out `bb run` and `bb report`.

## Docs

- [Command reference](docs/commands.md)
- [Architecture](docs/architecture.md)
- [Plugin examples](docs/plugins-examples/)
- [Contributing](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)

## License

MIT — see [LICENSE](LICENSE).
