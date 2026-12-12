# Blackbox (`bb`)

Blackbox records stdout, stderr, exit codes, and resource usage for local commands in a SQLite database (`~/.bb/bb.db`). When a command fails, it finds the first anomaly, builds a timeline, and compares the run against the last passing run.

## What you need

- Python 3.10 or newer
- macOS or Linux (Windows is untested)

## Install

```bash
pip install -e .
bb version
```

You should see:

```text
bb 0.1.0
```

## Quick start

Run the included demo app with a simulated database failure:

```bash
bb run -- python3 demo/chaos_app/app.py --break db
```

Output:

```text
db-sim: starting postgres simulator on 127.0.0.1:5432
api: listening on http://127.0.0.1:8000
worker: connected to queue
FATAL db-sim: connection to server on 5432 refused
ERROR api: ECONNREFUSED 127.0.0.1:5432
ERROR api: ECONNREFUSED 127.0.0.1:5432
ERROR api: ECONNREFUSED 127.0.0.1:5432
ERROR api: ECONNREFUSED 127.0.0.1:5432
ERROR api: ECONNREFUSED 127.0.0.1:5432
ERROR api: ECONNREFUSED 127.0.0.1:5432
bb: run #4 FAILED (exit 1) -> first anomaly: Fatal log in python3: FATAL db-sim: connection to server on 5432 refused. Run: bb report 4
```

Then inspect the incident report for that run:

```bash
bb report 4
```

Output:

```text
# Incident: run #4 (python3) FAILED [2026-12-12 20:41:44 UTC]
Verdict: Fatal log in python3: FATAL db-sim: connection to server on 5432 refused at +0.1s is the likely root cause (confidence: high)

## Timeline (key events)
20:41:44.078  python3    FATAL FATAL db-sim: connection to server on 5432 refused
20:41:44.133  python3    ERROR ERROR api: ECONNREFUSED 127.0.0.1:5432
20:41:44.133  python3    ERROR ERROR api: ECONNREFUSED 127.0.0.1:5432
20:41:44.133  python3    ERROR ERROR api: ECONNREFUSED 127.0.0.1:5432
20:41:44.133  python3    ERROR ERROR api: ECONNREFUSED 127.0.0.1:5432
20:41:44.133  python3    ERROR ERROR api: ECONNREFUSED 127.0.0.1:5432
20:41:44.133  python3    ERROR ERROR api: ECONNREFUSED 127.0.0.1:5432

## Suggested next steps (rule-based)
1. Check if the target service is listening (`bb ports`).
```

## Main commands

- `bb run -- <command>`: record a command, redact secrets, and flag the first anomaly on failure.
- `bb report [run_id]`: print the timeline and likely root cause for a run.
- `bb diff [run_id]`: compare a run's environment snapshot against the last passing run.
- `bb ui`: start the local web dashboard on `http://127.0.0.1:7777`.
- `bb ports`: list listening ports or kill a port's owner.
- `bb doctor`: run local environment health checks.
- `bb guard`: scan for secrets or install a pre-commit hook.
- `bb bisect` / `bb replay`: reproduce a recorded run or run `git bisect` in a temporary worktree.
- `bb stats`: show test and error counts across runs.
- `bb plugins`: manage JSON-lines plugins (see `docs/plugins-examples/`).

Run `bb --help` to see all commands and options.

## Tests

Install dev dependencies and run pytest:

```bash
pip install -e ".[dev]"
pytest -q
```

All 13 unit tests pass.

## Known issues

- `ruff check bbx tests` currently reports lint issues, mostly lines over 100 characters.
- Windows is untested.

## License

MIT. See [LICENSE](LICENSE).
