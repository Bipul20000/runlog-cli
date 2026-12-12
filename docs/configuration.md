# Configuration & Plugins

## Configuration Loading Order

`runlog-cli` loads configuration from TOML files in the following order (later values override earlier ones):

1. Built-in defaults (`bbx/config.py`)
2. Global config: `~/.bb/config.toml` (or `$BB_HOME/config.toml`)
3. Project config: `<project_root>/bb.toml`

Inspect your active paths and merged values with:

```bash
bb config path
bb config get
bb config get retention_days
```

## Runtime Data Directory (`~/.bb/`)

Set `BB_HOME` to override the default `~/.bb` location:

| Path | Purpose |
|---|---|
| `~/.bb/bb.db` | SQLite database (WAL mode) storing runs, events, snapshots, resources, and incidents |
| `~/.bb/config.toml` | Global user configuration |
| `~/.bb/secret.key` | Per-install 32-byte HMAC key (`0600` permissions) for privacy-safe env hashing |
| `~/.bb/plugins/` | Global executable plugins |
| `~/.bb/logs/` | Daemon logs (`daemon.log`, `daemon.err`) |

## `bb.toml` / `config.toml` Reference

```toml
[project]
name = "my-service"

[analysis]
silent_gap_floor = "10s"         # supports ms, s, m, or numeric seconds
snapshot_globs = ["config/*.yml"]

[analysis.error_burst]
count = 5                        # errors with matching signature to trigger a burst
window = "3s"                    # sliding time window

[retention]
days = 30                        # default cutoff for `bb prune`
max_size_mb = 2048

[recorder]
redact = true                    # strip secrets before storing events
redact_patterns = ["custom_[0-9a-z]+"]

[plugins]
env_allowlist = ["DOCKER_HOST"]  # extra env vars exposed to plugins

[[process]]
name = "api"
cmd = "uvicorn app:main --port 8000"
depends_on = ["db"]
quiet = false
```

### Key Summary

| Key | Default | Description |
|---|---|---|
| `project.name` | `""` | Project label stored in config / `bb up` sessions |
| `analysis.silent_gap_floor` | `10.0` (s) | Minimum silent gap used in timeline analysis |
| `analysis.error_burst.count` | `5` | Matching error threshold to flag `error_burst` |
| `analysis.error_burst.window` | `3.0` (s) | Sliding window duration for `error_burst` |
| `analysis.snapshot_globs` | `[]` | Extra file globs included in SHA-256 snapshot tracking |
| `retention.days` | `30` | Default retention age in days |
| `retention.max_size_mb` | `2048` | Target database size cap |
| `recorder.redact` | `true` | Enable built-in + custom secret redaction |
| `recorder.redact_patterns` | `[]` | Additional regex strings appended to `Redactor` |
| `plugins.env_allowlist` | `[]` | Host env var names allowed into plugin subprocesses |

---

## Authoring Plugins

Plugins are executable scripts placed in `~/.bb/plugins/` (global) or `<project_root>/.bb/plugins/` (project-local).

### Discovery & Metadata Headers

`bb plugins list` discovers files with the executable bit set (`chmod +x`). Metadata directives are read from `#` comments in the first 10 lines:

```bash
#!/usr/bin/env bash
# bb:mode=oneshot
# bb:interval=30s
# bb:timeout=5s
# bb:enabled=true
```

| Header | Default | Description |
|---|---|---|
| `bb:mode=` | `oneshot` | Execution mode |
| `bb:interval=` | `10.0` (s) | Poll interval |
| `bb:timeout=` | `5.0` (s) | Subprocess execution timeout |
| `bb:enabled=` | `true` | Set `false` to disable without deleting |

### Output Contract (JSON Lines)

Each line written to `stdout` must be a JSON object containing at least `"msg"` or `"anomaly"`:

```json
{"level": "warn", "msg": "disk 92% full", "source": "disk-watch", "fields": {"pct": 92}}
```

### Environment Sandboxing

Plugins run with a restricted environment containing only `PATH`, `HOME`, `BB_PROJECT_ROOT`, and keys explicitly configured in `plugins.env_allowlist`. Validate any plugin locally with:

```bash
bb plugins test <filename>
```

Working Bash and Python examples are included in `docs/plugins-examples/` (`disk_watch.sh`, `docker_health.sh`, `git_dirty_watch.sh`, `http_status.py`).
