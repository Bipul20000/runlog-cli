# runlog-cli (`bb`)

## What it is

`runlog-cli` is a local command recorder and failure analyzer written in Python. It wraps any command you run, stores stdout, stderr, exit codes, and CPU/memory samples in a local SQLite database (`~/.bb/bb.db`), and gives you a CLI and web dashboard to inspect what happened.

## Why I built it / What problem it solves

When running local multi-process setups (API server, background workers, database, test runners), failures are hard to trace after the fact:
- Terminal logs scroll away or get lost when a process exits.
- One failing service triggers cascading errors in other services, hiding which error happened first.
- It is unclear what changed in your environment (git commit, lockfiles, config files, or listening ports) since the last time the command passed.

## Getting started (step by step)

Requires Python 3.10+ on macOS or Linux.

### Step 1: Clone the repository

```bash
git clone https://github.com/Bipul20000/runlog-cli.git
cd runlog-cli
```

### Step 2: Install

```bash
pip install -e .
bb version
```

Once installed, `bb` is available globally in that Python environment. You can `cd` into **any other project folder** on your machine and run `bb` there—you do not need to stay inside the `runlog-cli` folder. (If you use virtual environments, `bb` works whenever that environment is active, or you can install it with `pipx install .` to use it everywhere without activating a venv.)

### Step 3: Go to your project and record a command

Open any project you are working on and wrap your command with `bb run --`:

```bash
cd /path/to/your-project
bb run -- python server.py
```

Or run your test suite through it:

```bash
bb run -- pytest
```

### Step 4: Inspect a failure

When a command exits with a non-zero status, `runlog-cli` prints the first detected anomaly and saves the run ID. You can then inspect it:

```bash
bb report        # timeline and likely root cause for the latest run
bb diff          # git, port, lockfile, and config changes since the last passing run
```

### Step 5: Open the local dashboard

```bash
bb ui
```

Open `http://127.0.0.1:7777` in your browser to view timelines, resource usage, ports, and diffs.

Run `bb --help` to see all available commands.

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
- [Configuration & plugins](docs/configuration.md)
- [Plugin examples](docs/plugins-examples/)

## License

MIT — see [LICENSE](LICENSE).
