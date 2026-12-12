# runlog-cli (`bb`)

`runlog-cli` is a local-first command recorder, failure analyzer, and diagnostics dashboard written in Python with portable Bash 3.2+ collectors and a FastAPI web UI. It wraps any command you run, persists stdout, stderr, exit codes, CPU/memory samples, and environment snapshots in a local SQLite WAL database (`~/.bb/bb.db`), and automatically identifies what broke first and what changed since the last passing run.

---

## Documentation Index

- [Getting started](#getting-started) — install and run your first recorded command
- [Architecture & Internals](docs/architecture.md) — end-to-end data flow, SQLite schema, detectors, diff engine, and security model
- [Command Reference](docs/commands.md) — every `bb` subcommand, flags, inputs, and outputs
- [Local HTTP & SSE API](docs/api.md) — FastAPI endpoints and Server-Sent Events served by `bb ui`
- [Configuration & Plugins](docs/configuration.md) — `bb.toml` / `config.toml` schema, `~/.bb/` layout, and JSON-lines plugins
- [Plugin Examples](docs/plugins-examples/) — sample Bash and Python plugins

---

## What Problem It Solves

Debugging multi-process local setups (API server, database, background workers, test suites) usually fails for three reasons:
1. Terminal scrollback is lost or lacks millisecond timestamps across processes.
2. One upstream failure triggers dozens of downstream errors, hiding which error happened first.
3. It is hard to tell what changed in your environment (lockfiles, config files, env vars, listening ports, or git commits) since the last time the command passed.

`runlog-cli` records your runs locally, redacts secrets before writing to disk, flags the earliest anomaly, and diffs failed runs against the last passing run.

---

## Getting Started

Requires **Python 3.10+** on **macOS** or **Linux**.

### 1. Clone and install

```bash
git clone https://github.com/Bipul20000/runlog-cli.git
cd runlog-cli
pip install -e .
bb version
```

Once installed, `bb` is on your `PATH` and works from **any project directory** on your machine. If you use virtual environments and want `bb` available globally without activating a venv, install with `pipx install .`.

### 2. Record any command

```bash
cd /path/to/your-project
bb run -- python server.py
bb run -- pytest
```

### 3. Inspect a failure

When a command exits with a non-zero status, `runlog-cli` prints the earliest detected anomaly and saves the run ID:

```bash
bb report        # timeline, root-cause verdict, and suggested next steps
bb diff          # risk-ranked env, lockfile, config, port, and git changes vs last passing run
bb ui            # open the local web dashboard at http://127.0.0.1:7777
```

Run `bb --help` to see all available commands.

---

## Architecture Overview

```mermaid
flowchart LR
    CMD["bb run -- <cmd>"] --> SNAP["Environment Collectors\n(bbx/scripts/collect/*.sh)"]
    CMD --> PROC["PTY / Pipe Runner + psutil\n(bbx/recorder/runner.py)"]
    PROC --> RED["Secret Redactor\n(bbx/recorder/redact.py)"]
    RED --> DB[("SQLite WAL\n~/.bb/bb.db")]
    SNAP --> DB
    DB --> ANA["Detectors, Diff & Stats\n(bbx/analysis/)"]
    ANA --> CLI["CLI (bb report / bb diff / bb stats)"]
    DB --> API["FastAPI + SSE\n(bbx/server/app.py)"]
    API --> UI["Web Dashboard\n(bbx/ui/static/)"]
```

- **Recorder (`bbx/recorder/`)**: Uses `pty.openpty()` for interactive TTYs (preserving colors and line buffering) and `selectors` pipes otherwise, forwards `SIGINT`/`SIGTERM`/`SIGHUP`, samples CPU/RSS via `psutil`, redacts secrets, and writes through an async batch queue (`200` rows / `100ms`) with debug-only backpressure dropping above `50,000` queued events.
- **Storage (`bbx/store/`)**: SQLite database in WAL mode with idempotent SQL migrations across 10 tables (`runs`, `events`, `anomalies`, `snapshots`, `resource_samples`, `health_checks`, `net_events`, `test_results`, `incidents`, `sessions`).
- **Collectors (`bbx/collectors/` & `bbx/scripts/`)**: Portable Bash 3.2+ scripts (`git_state.sh`, `ports.sh`, `sysinfo.sh`), SHA-256 lockfile/config tracking, and HMAC-SHA256 env var hashing via `~/.bb/secret.key` (`0600`).
- **Analysis (`bbx/analysis/`)**: Normalizes timestamps (`±5s` check) and log levels, computes `blake2b` error signatures, runs `crash`, `fatal_log`, sliding-window `error_burst`, and `numpy.polyfit` `memory_leak` detectors, diffs against the last green run, and tracks flaky/slow tests from JUnit XML.
- **Web UI (`bbx/server/` & `bbx/ui/`)**: Loopback-only (`127.0.0.1:7777`) FastAPI server with `Host`/`Origin` CSRF/DNS-rebinding protection and SSE live updates (`/api/stream`).

---

## Repository Layout

```text
runlog-cli/
├── pyproject.toml              # Package config & `bb` CLI entry point
├── docs/
│   ├── architecture.md         # Full subsystem & schema documentation
│   ├── commands.md             # Complete CLI command reference
│   ├── api.md                  # FastAPI REST & SSE API reference
│   ├── configuration.md        # TOML config & JSON-lines plugin guide
│   └── plugins-examples/       # Sample Bash & Python plugins
└── bbx/
    ├── cli/                    # Typer CLI commands (`main.py`)
    ├── config.py               # TOML config loader & ~/.bb/ path helpers
    ├── recorder/               # Process runner & secret redactor
    ├── store/                  # SQLite WAL wrapper & SQL migrations
    ├── collectors/             # Environment snapshotter & HMAC hashing
    ├── scripts/                # Portable Bash 3.2+ collectors, probes, & git tools
    ├── analysis/               # Detectors, diff engine, JUnit & NumPy/Pandas stats
    ├── plugins/                # Sandboxed plugin discovery & runner
    ├── server/                 # FastAPI backend & SSE stream
    └── ui/static/              # Zero-build HTML/CSS/JS dashboard
```

---

## License

MIT — see [LICENSE](LICENSE).
