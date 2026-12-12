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

## Documentation

- [Command reference](docs/commands.md): all `bb` commands and what they do.
- [Architecture](docs/architecture.md): how the recorder, SQLite store, detectors, diff engine, and FastAPI UI work.
- [Plugin examples](docs/plugins-examples/): sample JSON-lines plugins.
- [Contributing](CONTRIBUTING.md): local setup and pull request guidelines.
- [Changelog](CHANGELOG.md): release history.

## License

MIT. See [LICENSE](LICENSE).
