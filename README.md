# Blackbox (`bb`)

Blackbox is a local command recorder and incident analyzer. It wraps any command you run, stores stdout, stderr, exit codes, and CPU/memory samples in a local SQLite database (`~/.bb/bb.db`), and tells you what broke first when a run fails.

## Requirements

- Python 3.10+
- macOS or Linux

## Install

```bash
pip install -e .
```

## Usage

Wrap any command with `bb run --`:

```bash
bb run -- python server.py
bb run -- pytest
```

When a command exits with a non-zero status, Blackbox prints the first detected anomaly and saves the run ID. Inspect it with:

```bash
bb report        # timeline and likely root cause for the latest run
bb diff          # environment, git, port, and config changes since the last passing run
bb ui            # local web dashboard at http://127.0.0.1:7777
```

Other commands:

- `bb runs`: list recorded runs
- `bb show <run_id>`: print the full event timeline for a run
- `bb ports`: list listening ports or kill a port's owner
- `bb doctor`: run local environment checks
- `bb guard`: scan for secrets or install a pre-commit hook
- `bb bisect` / `bb replay`: reproduce a run or run `git bisect` in a temporary worktree
- `bb stats`: show test and error trends across runs
- `bb plugins`: manage JSON-lines plugins

Run `bb --help` for all commands and flags.

## How it works

- `bbx/recorder`: spawns the target process, captures stdout/stderr, redacts secrets, and samples process CPU and memory.
- `bbx/store`: persists runs, events, snapshots, and resource samples in SQLite (WAL mode).
- `bbx/analysis`: normalizes timestamps, detects crashes, fatal logs, error bursts, and memory leaks, and diffs failed runs against the last passing run.
- `bbx/server` & `bbx/ui`: FastAPI backend with Server-Sent Events (`/api/stream`) serving the local dashboard.

## License

MIT. See [LICENSE](LICENSE).
