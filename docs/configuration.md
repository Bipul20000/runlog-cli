# Configuration & Plugins

## Configuration Keys

Inspect your active configuration paths and values with:

```bash
bb config path
bb config get
```

| Key | Description |
|---|---|
| `project_name` | Name of the current project |
| `retention_days` | Number of days to keep runs before `bb prune` removes them |
| `max_db_size_mb` | Maximum target size for `~/.bb/bb.db` |
| `redact_enabled` | Whether secret redaction runs on captured output |
| `silent_gap_floor_s` | Minimum silent gap (seconds) used during timeline analysis |
| `error_burst_count` | Number of errors required to trigger an error burst anomaly |
| `error_burst_window_s` | Time window (seconds) for error burst detection |

## Database Location

By default, all runs, events, snapshots, and incident reports are stored in:

```text
~/.bb/bb.db
```

## Plugins

`runlog-cli` supports custom oneshot plugins that emit JSON-lines (`{"level": "info", "msg": "...", "source": "..."}`) to stdout.

- List discovered plugins: `bb plugins list`
- Test a plugin: `bb plugins test <filename>`
- See `docs/plugins-examples/` for working Bash and Python examples (`disk_watch.sh`, `docker_health.sh`, `git_dirty_watch.sh`, `http_status.py`).
