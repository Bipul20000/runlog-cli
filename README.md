# Blackbox (`bb`)

A local command recorder and failure analyzer written in Python. It wraps any command you run, logs stdout, stderr, exit codes, and CPU/memory usage to a local SQLite database (`~/.bb/bb.db`), and points out what broke first when something fails.

I built this because debugging multi-process local setups (API + worker + DB) usually means digging through scrolled-away terminal logs after a crash. Blackbox keeps a local history so you can see the first error and what changed since the last passing run.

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

Run `bb --help` to see all commands (`ports`, `doctor`, `guard`, `bisect`, `replay`, `stats`, `plugins`).

## Docs

- [Command reference](docs/commands.md)
- [Architecture](docs/architecture.md)
- [Plugin examples](docs/plugins-examples/)
- [Changelog](CHANGELOG.md)

## License

MIT — see [LICENSE](LICENSE).
