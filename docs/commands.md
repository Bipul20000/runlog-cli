# Command Reference

Run `bb --help` or `bb <command> --help` for full flags.

## Recording and Inspection

- `bb run -- <command>`: run a command, record output and resource usage, and flag the first anomaly on failure.
- `bb up [bb.toml]`: start all processes defined in `bb.toml` as one session.
- `bb tail <file>`: tail an existing log file into `runlog-cli`.
- `bb watch <url>`: run a health probe loop and record results.
- `bb runs`: list recorded runs.
- `bb show <run_id>`: print the event timeline for a run.
- `bb report [run_id]`: print the incident report and likely root cause.
- `bb diff [run_id]`: compare a run's snapshot against the last passing run.

## Dashboard and Analytics

- `bb ui`: start the local web dashboard on `http://127.0.0.1:7777`.
- `bb stats`: show test and error trends across runs.

## Environment and Debugging Tools

- `bb ports`: list listening ports or kill a port's owner (`--kill <port>`).
- `bb net [run_id]`: show recorded outbound network events.
- `bb doctor`: run local environment health checks.
- `bb guard`: scan for secrets or install a pre-commit hook.
- `bb bisect`: run automated `git bisect` in a temporary worktree.
- `bb replay <run_id>`: reproduce a recorded run in a temporary worktree.

## Data, Config, and Plugins

- `bb export <run_id>`: export a run bundle as a `.bbpack` zip file.
- `bb import <file.bbpack>`: import a `.bbpack` run bundle.
- `bb prune --older-than <days>`: delete old runs from `~/.bb/bb.db`.
- `bb config path` / `bb config get [key]`: inspect `runlog-cli` paths and settings.
- `bb plugins list` / `bb plugins test <name>`: manage JSON-lines plugins (see `docs/plugins-examples/`).
- `bb daemon <install|uninstall|status>`: manage the optional background sampler daemon.
