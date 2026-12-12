# Command Reference

Every `runlog-cli` command starts with `bb` and can be run from any project directory once installed. All recorded data is stored locally in `~/.bb/bb.db` (SQLite in WAL mode).

Pass `--help` to any command (for example, `bb run --help`) to see its exact flags. Most read/inspection commands also support `--json` for machine-readable output.

---

## Recording Commands

### `bb run`

Wraps any shell command, records its output and resource usage, and runs anomaly detection when it finishes.

- **When to use it:** Whenever you run a server, build script, migration, or test suite and want a permanent record in case it fails.
- **Syntax:**
  ```bash
  bb run [OPTIONS] -- <command> [args...]
  ```
- **Common options:**
  - `--name <label>`: Attach a custom label to the run.
  - `--session <name>`: Group multiple runs under one session name.
  - `--tag <tag>`: Add one or more tags (can be repeated).
  - `--sample-interval <seconds>`: How often to sample CPU/memory (default `1.0`).
  - `--quiet`: Suppress the summary line at the end.
- **What happens:**
  1. Captures a pre-run environment snapshot (git HEAD, listening ports, lockfiles, config files).
  2. Spawns the command, forwards `SIGINT`/`SIGTERM`/`SIGHUP`, and captures stdout/stderr.
  3. Redacts secrets (tokens, API keys, passwords, private keys) before writing events to `~/.bb/bb.db`.
  4. Samples process CPU and memory via `psutil`.
  5. If the exit code is non-zero, runs anomaly detectors and prints the first detected anomaly and run ID.
- **Example:**
  ```bash
  bb run -- python server.py
  bb run --name api-tests -- pytest -q
  ```
- **Output:** Streams your command's normal stdout/stderr live, followed by a summary line on failure such as:
  `bb: run #12 FAILED (exit 1) -> first anomaly: Fatal log in python: ... Run: bb report 12`

---

### `bb up`

Starts all processes defined in a `bb.toml` file together as a single tracked session.

- **When to use it:** When your project requires multiple processes running at once (for example, an API server, a worker, and a frontend dev server) and you want their logs and failures correlated in one timeline.
- **Syntax:**
  ```bash
  bb up [bb.toml]
  ```
- **Input:** Path to a `bb.toml` file (defaults to `bb.toml` in the current directory).
- **What happens:** Launches each defined process under the same session ID, records all streams into `~/.bb/bb.db`, and stops cleanly on `Ctrl+C`.

---

### `bb tail`

Tails an existing log file and ingests its lines as events into `runlog-cli`.

- **When to use it:** When a service is already writing to a log file (for example, `/var/log/app.log` or `logs/worker.log`) and you cannot restart it under `bb run`.
- **Syntax:**
  ```bash
  bb tail <file_path> [--name <source>]
  ```
- **What happens:** Reads new lines from `<file_path>`, infers log levels (`INFO`, `WARN`, `ERROR`, `FATAL`), redacts secrets, and stores them in `~/.bb/bb.db` so they appear in `bb report` and `bb ui`.

---

### `bb watch`

Runs a periodic HTTP or TCP health-check probe and records results to `health_checks`.

- **When to use it:** To monitor a local service endpoint while debugging intermittent drops or slow startup.
- **Syntax:**
  ```bash
  bb watch <target> [--every 5.0] [--name watch] [--expect 200] [--count 0]
  ```
- **Input:** `<target>` can be an `http://...` / `https://...` URL (uses `probe/http.sh`) or `host:port` (uses `probe/tcp.sh`). `--count 0` runs until `Ctrl+C`.
- **What happens:** Polls `<target>` every `--every` seconds, logs latency and status (`OK` / `FAIL`), and inserts rows into `health_checks`.

---

## Inspection & Failure Analysis Commands

### `bb runs`

Lists previously recorded runs from `~/.bb/bb.db`.

- **When to use it:** To find a specific run ID, check recent pass/fail history, or filter runs by status.
- **Syntax:**
  ```bash
  bb runs [OPTIONS]
  ```
- **Output:** A table showing run ID, command, status (`PASS` / `FAILED`), exit code, duration, and timestamp.

---

### `bb show`

Prints the raw recorded event timeline for a specific run.

- **When to use it:** When you want to read the full captured stdout/stderr lines with timestamps and inferred log levels.
- **Syntax:**
  ```bash
  bb show <run_id>
  ```
- **Output:** Chronological list of events (`timestamp`, `source`, `level`, `message`).

---

### `bb report`

Generates an incident report for a failed run, highlighting the first anomaly and likely root cause.

- **When to use it:** Right after `bb run` reports a failure, to see *what broke first* instead of reading hundreds of cascading error lines.
- **Syntax:**
  ```bash
  bb report [run_id]
  ```
- **Input:** Optional `run_id` (defaults to the most recent run).
- **What happens:**
  1. Runs detectors for process crashes, fatal logs, error bursts, and memory leaks.
  2. Identifies the earliest anomaly with a confidence level (`high`, `medium`, `low`).
  3. Prints a timeline of key events and rule-based next steps (for example, `bb ports` for `ECONNREFUSED`).
- **Output:**
  ```text
  # Incident: run #4 (python3) FAILED [2026-12-12 20:41:44 UTC]
  Verdict: Fatal log in python3: FATAL db-sim: connection to server on 5432 refused at +0.1s is the likely root cause (confidence: high)
  ```

---

### `bb diff`

Compares a run's environment snapshot against the last passing ("green") run or a specific run ID.

- **When to use it:** When a command worked yesterday or an hour ago and suddenly broke, and you want to know what changed in your environment.
- **Syntax:**
  ```bash
  bb diff [run_id] [--against last-green] [--json]
  ```
- **Input:** Optional `run_id` (defaults to the latest run). `--against` accepts `last-green` or a specific baseline `RUN_ID`.
- **What happens:** Compares the pre-run/failure snapshot of the target run against the baseline run, checking:
  - **High risk:** Env var removed or HMAC hash changed, changed lockfiles, changed config files, previously listening ports that are no longer open.
  - **Medium risk:** New env var added, changed `git HEAD` commit.
  - **Low risk:** System differences (`disk_free_gb`).
- **Output:** A ranked list of detected changes with risk levels (`HIGH`, `MEDIUM`, `LOW`).

---

## Dashboard & Analytics

### `bb ui`

Starts the local FastAPI web dashboard.

- **When to use it:** When you prefer a visual interface for browsing runs, reading timelines, inspecting CPU/memory charts, checking open ports, and viewing diffs.
- **Syntax:**
  ```bash
  bb ui [--port 7777] [--no-open]
  ```
- **What happens:** Starts a local HTTP server bound strictly to `127.0.0.1` (default port `7777`) with `Host`/`Origin` protection and Server-Sent Events (`/api/stream`) for live updates as new runs finish. Opens the browser automatically unless `--no-open` is passed.

---

### `bb stats`

Displays test and error analytics across recorded runs.

- **When to use it:** To spot flaky tests or slow test regressions over time.
- **Syntax:**
  ```bash
  bb stats [flaky|slow|errors] [--days 14] [--json]
  ```
- **What happens:** Aggregates `test_results` (requiring at least 5 runs per test) using `numpy`:
  - `flaky`: flags tests with status-flip score `>= 0.2` across `>= 2` distinct failing runs.
  - `slow`: flags tests where the median of the last 3 runs exceeds `1.5x` the prior 95th percentile (`p95`).

---

## Environment & Debugging Utilities

### `bb ports`

Lists currently listening TCP ports and their owning processes, or kills a process holding a port.

- **When to use it:** When you hit `EADDRINUSE` (port already in use) or `ECONNREFUSED` (checking if a service is actually listening).
- **Syntax:**
  ```bash
  bb ports [--json]
  bb ports --kill <port> [--yes]
  ```
- **Output:** Port number, PID, and process name. With `--kill <port>`, prompts for confirmation (unless `--yes` is passed) and sends `SIGTERM` to the owning PID.

---

### `bb net`

Shows recorded outbound network events for a run.

- **When to use it:** To see which external hosts or ports a command attempted to contact.
- **Syntax:**
  ```bash
  bb net [--run <run_id>] [--json]
  ```

---

### `bb doctor`

Runs local environment health checks.

- **When to use it:** To verify your local setup (Python version, SQLite database accessibility, required tools, `.env` vs `.env.example` drift).
- **Syntax:**
  ```bash
  bb doctor
  ```
- **Output:** Pass/warn/fail status for each check.

---

### `bb guard`

Scans staged git changes for leaked secrets or installs a git pre-commit hook.

- **When to use it:** Before committing code, to catch accidentally pasted AWS keys, GitHub tokens, `sk-` tokens, or private keys.
- **Syntax:**
  ```bash
  bb guard [install|uninstall|scan]
  ```

---

### `bb bisect`

Runs an automated `git bisect` inside an isolated temporary git worktree.

- **When to use it:** When a test or command used to pass in an older commit and you want to find the exact commit that broke it without dirtying your current working tree.
- **Syntax:**
  ```bash
  bb bisect --good <rev> [--bad HEAD] -- <command...>
  ```
- **What happens:** Creates a temporary detached `git worktree`, runs `git bisect run <command...>` inside it, and removes the temporary worktree automatically on exit.

---

### `bb replay`

Reproduces a previously recorded run inside a temporary git worktree.

- **When to use it:** To re-run a past failure in isolation at the exact commit where it was recorded.
- **Syntax:**
  ```bash
  bb replay <run_id>
  ```

---

## Data, Config, Plugins & Daemon

### `bb export` / `bb import`

Exports a recorded run (events, snapshot, incident report) into a portable `.bbpack` zip bundle, or imports one into your local database.

- **When to use it:** When sharing a failure with a teammate so they can inspect your `bb report` and `bb ui` locally.
- **Syntax:**
  ```bash
  bb export <run_id> --out run.bbpack
  bb import run.bbpack
  ```

---

### `bb prune`

Deletes old runs from `~/.bb/bb.db` to keep disk usage small.

- **When to use it:** Periodically, or if your local database grows large.
- **Syntax:**
  ```bash
  bb prune --older-than 30
  ```

---

### `bb config`

Inspects `runlog-cli` configuration paths and effective settings.

- **Syntax:**
  ```bash
  bb config path
  bb config get [key]
  ```

---

### `bb plugins`

Lists and tests custom JSON-lines plugins.

- **When to use it:** When you want to feed custom health checks (disk space, Docker container status, HTTP endpoints) into `runlog-cli`. See `docs/plugins-examples/` for sample scripts.
- **Syntax:**
  ```bash
  bb plugins list
  bb plugins test <plugin_name>
  ```

---

### `bb daemon`

Manages the optional background sampler daemon (macOS `launchd`).

- **Syntax:**
  ```bash
  bb daemon status
  bb daemon install
  bb daemon uninstall
  ```

---

### `bb version`

Prints the installed `runlog-cli` version (`bb 0.1.0`).
