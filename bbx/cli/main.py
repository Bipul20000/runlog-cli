"""Main Typer CLI entry point for Blackbox (`bb`)."""

from __future__ import annotations

import json
import shlex
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import typer

from bbx import __version__
from bbx.analysis.detectors import build_incident_report
from bbx.analysis.diff import diff_snapshots
from bbx.collectors.snapshot import collect_snapshot, run_bash_collector
from bbx.config import get_config_path, get_db_path, load_config
from bbx.recorder.runner import run_command
from bbx.store import Store, now_ns

app = typer.Typer(
    name="bb",
    help="Blackbox: local-first flight recorder and incident analyzer.",
    no_args_is_help=True,
    add_completion=False,
)

config_app = typer.Typer(help="Manage Blackbox configuration.")
app.add_typer(config_app, name="config")


@app.command()
def version(
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Print the Blackbox version."""
    if json_out:
        typer.echo(json.dumps({"version": __version__}))
    else:
        typer.echo(f"bb {__version__}")


@config_app.command("path")
def config_path(
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Show paths for Blackbox config and database."""
    cfg_p = str(get_config_path())
    db_p = str(get_db_path())
    if json_out:
        typer.echo(json.dumps({"config_path": cfg_p, "db_path": db_p}))
    else:
        typer.echo(f"config: {cfg_p}")
        typer.echo(f"db:     {db_p}")


@config_app.command("get")
def config_get(
    key: str | None = typer.Argument(None, help="Config key (e.g. retention_days)."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Show effective configuration."""
    cfg = load_config()
    data = {
        "project_name": cfg.project_name,
        "retention_days": cfg.retention_days,
        "max_db_size_mb": cfg.max_db_size_mb,
        "redact_enabled": cfg.redact_enabled,
        "silent_gap_floor_s": cfg.analysis.silent_gap_floor_s,
        "error_burst_count": cfg.analysis.error_burst_count,
        "error_burst_window_s": cfg.analysis.error_burst_window_s,
    }
    if key:
        if key not in data:
            typer.echo(f"Unknown key: {key}", err=True)
            raise typer.Exit(code=2)
        val = data[key]
        typer.echo(json.dumps({key: val}) if json_out else str(val))
    else:
        if json_out:
            typer.echo(json.dumps(data))
        else:
            for k, v in data.items():
                typer.echo(f"{k} = {v}")


@app.command()
def prune(
    older_than: int = typer.Option(30, "--older-than", help="Delete runs older than N days."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Remove old runs from the local database."""
    store = Store()
    try:
        deleted = store.prune_older_than(older_than)
    finally:
        store.close()


@app.command()
def diff(
    run_id: int | None = typer.Argument(None, help="Run ID (defaults to last run)."),
    against: str = typer.Option("last-green", "--against", help="Baseline: last-green or RUN_ID."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Compare a run's environment snapshot against the last green run."""
    store = Store()
    try:
        red_run = store.get_run(run_id) if run_id is not None else store.get_last_run()
        if not red_run:
            typer.echo("Run not found.", err=True)
            raise typer.Exit(code=1)
        red_snap_row = store.get_snapshot(int(red_run["id"]), "failure") or store.get_snapshot(
            int(red_run["id"]), "start"
        )
        if not red_snap_row:
            red_snap = collect_snapshot(Path(red_run["project_root"]))
        else:
            red_snap = json.loads(red_snap_row["data"])

        if against == "last-green":
            green_run = store.get_last_green_run(
                project_root=red_run["project_root"],
                name=red_run["name"],
                command_json=red_run["command"],
                before_started_ns=int(red_run["started_ns"]),
            )
        else:
            green_run = store.get_run(int(against))

        if not green_run:
            msg = "No prior green run found for comparison."
            typer.echo(json.dumps({"error": msg, "changes": []}) if json_out else msg)
            return

        green_snap_row = store.get_snapshot(int(green_run["id"]), "start")
        if not green_snap_row:
            msg = f"Green run #{green_run['id']} has no snapshot."
            typer.echo(json.dumps({"error": msg, "changes": []}) if json_out else msg)
            return

        changes = diff_snapshots(json.loads(green_snap_row["data"]), red_snap)
        if json_out:
            typer.echo(json.dumps({"green_run_id": green_run["id"], "changes": changes}))
        else:
            typer.echo(f"Diff: run #{red_run['id']} vs green run #{green_run['id']}")
            if not changes:
                typer.echo("  No differences detected.")
            for c in changes:
                typer.echo(f"  [{c['risk'].upper()}] {c['detail']}")
    finally:
        store.close()


@app.command()
def watch(
    target: str = typer.Argument(..., help="URL (http://...) or host:port to probe."),
    every: float = typer.Option(5.0, "--every", help="Probe interval in seconds."),
    name: str = typer.Option("watch", "--name", help="Probe name."),
    expect: int = typer.Option(200, "--expect", help="Expected HTTP status code."),
    count: int = typer.Option(0, "--count", help="Number of probes (0 = infinite)."),
) -> None:
    """Run a health probe loop and record results."""
    store = Store()
    is_http = target.startswith("http://") or target.startswith("https://")
    i = 0
    try:
        while count == 0 or i < count:
            i += 1
            if is_http:
                rows = run_bash_collector("probe/http.sh", [target, str(expect)])
            else:
                rows = run_bash_collector("probe/tcp.sh", [target])
            res = rows[0] if rows else {"ok": False, "detail": "probe failed"}
            ok = bool(res.get("ok", False))
            lat = res.get("latency_ms")
            store.insert_health_check(
                session_id=None,
                run_id=None,
                name=name,
                target=target,
                ts_ns=now_ns(),
                ok=ok,
                latency_ms=float(lat) if lat is not None else None,
                detail=str(res.get("detail", "")),
            )
            status_str = "OK" if ok else "FAIL"
            typer.echo(f"[{status_str}] {name} ({target}) {res.get('detail', '')}")
            if count != 0 and i >= count:
                break
            time.sleep(every)
    except KeyboardInterrupt:
        pass
    finally:
        store.close()


@app.command()
def tail(
    file_path: Path = typer.Argument(..., help="Log file to tail into Blackbox."),
    name: str | None = typer.Option(None, "--name", help="Source name."),
) -> None:
    """Record an existing log file as events."""
    if not file_path.exists():
        typer.echo(f"File not found: {file_path}", err=True)
        raise typer.Exit(code=1)
    src = name or file_path.name
    store = Store()
    run_id = store.create_run(
        project_root=str(file_path.parent.resolve()),
        name=src,
        command=["tail", "-f", str(file_path)],
        cwd=str(Path.cwd()),
    )
    seq = 0
    try:
        with file_path.open("r", encoding="utf-8", errors="replace") as f:
            while True:
                line = f.readline()
                if not line:
                    time.sleep(0.2)
                    continue
                seq += 1
                ts = now_ns()
                store.insert_events(
                    [
                        {
                            "run_id": run_id,
                            "session_id": None,
                            "seq": seq,
                            "capture_ns": ts,
                            "source_ns": None,
                            "ts_ns": ts,
                            "source": src,
                            "stream": "stdout",
                            "level": "info",
                            "message": line.rstrip("\r\n"),
                            "fields": "{}",
                        }
                    ]
                )
    except KeyboardInterrupt:
        store.finish_run(run_id, exit_code=0, signal_num=None, status="passed")
    finally:
        store.close()


@app.command()
def up(
    config_file: Path = typer.Argument(Path("bb.toml"), help="Path to bb.toml."),
) -> None:
    """Start all processes defined in bb.toml as one session."""
    if not config_file.exists():
        typer.echo(f"Config not found: {config_file}", err=True)
        raise typer.Exit(code=1)
    cfg = load_config(config_file.parent.resolve())
    if not cfg.processes:
        typer.echo("No [[process]] entries found in bb.toml.", err=True)
        raise typer.Exit(code=1)

    store = Store()
    sess_id = store.create_session(cfg.project_name or config_file.parent.name, str(config_file.parent.resolve()))
    procs: list[tuple[str, subprocess.Popen[bytes]]] = []
    try:
        for p in cfg.processes:
            typer.echo(f"Starting {p.name}: {p.cmd}")
            proc = subprocess.Popen(shlex.split(p.cmd))
            procs.append((p.name, proc))
        for pname, proc in procs:
            rc = proc.wait()
            typer.echo(f"{pname} exited with {rc}")
    except KeyboardInterrupt:
        for _pname, proc in procs:
            if proc.poll() is None:
                proc.terminate()
    finally:
        store.end_session(sess_id)
        store.close()


@app.command()
def ui(
    port: int = typer.Option(7777, "--port", help="Port to bind on 127.0.0.1."),
    no_open: bool = typer.Option(False, "--no-open", help="Do not open browser automatically."),
) -> None:
    """Start the Blackbox localhost dashboard."""
    import webbrowser

    import uvicorn

    from bbx.server.app import create_app

    url = f"http://127.0.0.1:{port}"
    typer.echo(f"Blackbox dashboard running at {url}")
    if not no_open:
        webbrowser.open(url)
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")


@app.command()
def stats(
    kind: str = typer.Argument("flaky", help="Analytics kind: flaky | slow | errors."),
    days: int = typer.Option(14, "--days", help="Lookback window in days."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Show test and error analytics."""
    from bbx.analysis.stats import compute_flaky_tests, compute_slow_tests

    store = Store()
    try:
        rows = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM test_results ORDER BY run_id ASC"
            ).fetchall()
        ]
    finally:
        store.close()

    if kind == "flaky":
        res = compute_flaky_tests(rows)
    elif kind == "slow":
        res = compute_slow_tests(rows)
    else:
        res = []

    if json_out:
        typer.echo(json.dumps(res))
    else:
        if not res:
            typer.echo(f"No {kind} items found (or insufficient data).")
        for item in res:
            typer.echo(json.dumps(item))


@app.command()
def ports(
    kill_port: int | None = typer.Option(None, "--kill", help="Send SIGTERM/SIGKILL to process on PORT."),
    yes: bool = typer.Option(False, "--yes", help="Skip confirmation when killing."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """List listening ports or kill a port's owner."""
    import os
    import signal as sig

    rows = run_bash_collector("collect/ports.sh")
    if kill_port is not None:
        matches = [r for r in rows if int(r.get("port", -1)) == kill_port]
        if not matches:
            typer.echo(f"No listener found on port {kill_port}.", err=True)
            raise typer.Exit(code=1)
        pid = int(matches[0]["pid"])
        if not yes and not typer.confirm(f"Kill PID {pid} ({matches[0].get('proc')}) on port {kill_port}?"):
            raise typer.Exit(code=0)
        os.kill(pid, sig.SIGTERM)
        typer.echo(f"Sent SIGTERM to PID {pid} on port {kill_port}.")
        return

    if json_out:
        typer.echo(json.dumps(rows))
    else:
        for r in rows:
            typer.echo(f":{r['port']:<6} PID {r['pid']:<7} {r['proc']}")


@app.command()
def net(
    run_id: int | None = typer.Option(None, "--run", help="Filter by run ID."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Show recorded outbound network events."""
    store = Store()
    try:
        rows = store.get_net_events(run_id=run_id)
    finally:
        store.close()
    if json_out:
        typer.echo(json.dumps(rows))
    else:
        if not rows:
            typer.echo("No network events recorded.")
        for r in rows:
            typer.echo(f"{r['proc']} -> {r['remote']} ({r['state']})")


@app.command()
def doctor(
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Run environment health checks."""
    rows = run_bash_collector("doctor/checks.sh")
    if json_out:
        typer.echo(json.dumps(rows))
    else:
        for r in rows:
            typer.echo(f"[{r['status'].upper()}] {r['check']}: {r['detail']}")
            if r.get("fix_hint"):
                typer.echo(f"       hint: {r['fix_hint']}")


@app.command()
def guard(
    action: str = typer.Argument("scan", help="install | uninstall | scan"),
) -> None:
    """Secret-scanning pre-commit hook and ad hoc scanner."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    res = subprocess.run(["bash", str(SCRIPTS_DIR / "tools" / "guard.sh"), action], check=False)
    raise typer.Exit(code=res.returncode)


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def bisect(
    ctx: typer.Context,
    good: str = typer.Option(..., "--good", help="Known good git revision."),
    bad: str = typer.Option("HEAD", "--bad", help="Known bad git revision."),
) -> None:
    """Run automated git bisect in a temporary worktree."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    cmd = list(ctx.args)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        typer.echo("Usage: bb bisect --good REV --bad REV -- <cmd...>", err=True)
        raise typer.Exit(code=2)
    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "bisect.sh"), good, bad, *cmd], check=False
    )
    raise typer.Exit(code=res.returncode)


@app.command()
def replay(
    run_id: int = typer.Argument(..., help="Run ID to replay."),
) -> None:
    """Reproduce a recorded run in a temporary worktree."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    store = Store()
    try:
        run_row = store.get_run(run_id)
    finally:
        store.close()
    if not run_row:
        typer.echo("Run not found.", err=True)
        raise typer.Exit(code=1)
    head = run_row.get("git_head")
    if not head:
        typer.echo("Run has no recorded git_head.", err=True)
        raise typer.Exit(code=1)
    cmd = json.loads(run_row["command"])
    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "replay.sh"), str(head), *cmd], check=False
    )
    raise typer.Exit(code=res.returncode)


plugins_app = typer.Typer(help="Manage Blackbox plugins.")
app.add_typer(plugins_app, name="plugins")


@plugins_app.command("list")
def plugins_list(json_out: bool = typer.Option(False, "--json", help="Output as JSON.")) -> None:
    """List discovered plugins."""
    from bbx.plugins.runner import discover_plugins

    specs = discover_plugins(Path.cwd())
    data = [
        {"name": s.name, "mode": s.mode, "enabled": s.enabled, "path": str(s.path)}
        for s in specs
    ]
    if json_out:
        typer.echo(json.dumps(data))
    else:
        if not data:
            typer.echo("No plugins found in ~/.bb/plugins/ or .bb/plugins/.")
        for d in data:
            typer.echo(f"{d['name']:<20} mode={d['mode']} enabled={d['enabled']}")


@plugins_app.command("test")
def plugins_test(name: str = typer.Argument(..., help="Plugin filename to test.")) -> None:
    """Run a plugin once and validate its JSON-lines output."""
    from bbx.plugins.runner import discover_plugins, run_plugin_oneshot

    specs = [s for s in discover_plugins(Path.cwd()) if s.name == name]
    if not specs:
        typer.echo(f"Plugin not found: {name}", err=True)
        raise typer.Exit(code=1)
    events, errors, malformed = run_plugin_oneshot(specs[0], project_root=Path.cwd())
    typer.echo(f"events={len(events)} malformed={malformed} stderr_lines={len(errors)}")
    for ev in events:
        typer.echo(f"  {json.dumps(ev)}")
    if malformed > 0:
        raise typer.Exit(code=1)


@app.command()
def daemon(
    action: str = typer.Argument("status", help="install | uninstall | status"),
) -> None:
    """Manage optional background sampler daemon."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "install_launchd.sh"), action], check=False
    )
    raise typer.Exit(code=res.returncode)


@app.command("export")
def export_run(
    run_id: int = typer.Argument(..., help="Run ID to export."),
    out: Path = typer.Option(Path("run.bbpack"), "--out", help="Output .bbpack zip file."),
) -> None:
    """Export a run bundle as a shareable zip."""
    import zipfile

    store = Store()
    try:
        run_row = store.get_run(run_id)
        if not run_row:
            typer.echo("Run not found.", err=True)
            raise typer.Exit(code=1)
        events = store.get_events(run_id, limit=50000)
        anomalies = store.get_anomalies(run_id)
    finally:
        store.close()

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("run.json", json.dumps(run_row, indent=2))
        zf.writestr("events.json", json.dumps(events, indent=2))
        zf.writestr("anomalies.json", json.dumps(anomalies, indent=2))
    typer.echo(f"Exported run #{run_id} to {out}")


@app.command("import")
def import_run(
    pack_file: Path = typer.Argument(..., help="Path to .bbpack zip file."),
) -> None:
    """Import a .bbpack run bundle."""
    import zipfile

    if not pack_file.exists():
        typer.echo(f"File not found: {pack_file}", err=True)
        raise typer.Exit(code=1)
    with zipfile.ZipFile(pack_file, "r") as zf:
        run_row = json.loads(zf.read("run.json"))
        events = json.loads(zf.read("events.json"))
    store = Store()
    try:
        new_id = store.create_run(
            project_root=run_row["project_root"],
            name=run_row["name"],
            command=json.loads(run_row["command"]),
            cwd=run_row["cwd"],
            kind=run_row.get("kind", "run"),
        )
        for ev in events:
            ev["run_id"] = new_id
        store.insert_events(events)
        store.finish_run(
            new_id,
            exit_code=run_row.get("exit_code"),
            signal_num=run_row.get("signal"),
            status=run_row.get("status", "failed"),
        )
    finally:
        store.close()
    typer.echo(f"Imported run as #{new_id}")
    if json_out:
        typer.echo(json.dumps({"deleted_runs": deleted, "older_than_days": older_than}))
    else:
        typer.echo(f"Pruned {deleted} run(s) older than {older_than} days.")


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def run(
    ctx: typer.Context,
    name: str | None = typer.Option(None, "--name", help="Label for this run."),
    session: str | None = typer.Option(None, "--session", help="Session name."),
    tag: list[str] = typer.Option([], "--tag", help="Tags for this run."),
    sample_interval: float = typer.Option(1.0, "--sample-interval", help="Resource sample interval (s)."),
    quiet: bool = typer.Option(False, "--quiet", help="Suppress summary line."),
) -> None:
    """Wrap and record any command."""
    cmd = list(ctx.args)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        typer.echo("Usage: bb run [OPTIONS] -- <command...>", err=True)
        raise typer.Exit(code=2)

    store = Store()
    session_id: int | None = None
    try:
        if session:
            existing = store.get_session_by_name(session)
            session_id = int(existing["id"]) if existing else store.create_session(session, None)
        _run_id, exit_code = run_command(
            cmd,
            name=name,
            session_id=session_id,
            tags=tag,
            sample_interval=sample_interval,
            store=store,
            quiet_summary=quiet,
        )
    finally:
        store.close()


@app.command()
def diff(
    run_id: int | None = typer.Argument(None, help="Run ID (defaults to last run)."),
    against: str = typer.Option("last-green", "--against", help="Baseline: last-green or RUN_ID."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Compare a run's environment snapshot against the last green run."""
    store = Store()
    try:
        red_run = store.get_run(run_id) if run_id is not None else store.get_last_run()
        if not red_run:
            typer.echo("Run not found.", err=True)
            raise typer.Exit(code=1)
        red_snap_row = store.get_snapshot(int(red_run["id"]), "failure") or store.get_snapshot(
            int(red_run["id"]), "start"
        )
        if not red_snap_row:
            red_snap = collect_snapshot(Path(red_run["project_root"]))
        else:
            red_snap = json.loads(red_snap_row["data"])

        if against == "last-green":
            green_run = store.get_last_green_run(
                project_root=red_run["project_root"],
                name=red_run["name"],
                command_json=red_run["command"],
                before_started_ns=int(red_run["started_ns"]),
            )
        else:
            green_run = store.get_run(int(against))

        if not green_run:
            msg = "No prior green run found for comparison."
            typer.echo(json.dumps({"error": msg, "changes": []}) if json_out else msg)
            return

        green_snap_row = store.get_snapshot(int(green_run["id"]), "start")
        if not green_snap_row:
            msg = f"Green run #{green_run['id']} has no snapshot."
            typer.echo(json.dumps({"error": msg, "changes": []}) if json_out else msg)
            return

        changes = diff_snapshots(json.loads(green_snap_row["data"]), red_snap)
        if json_out:
            typer.echo(json.dumps({"green_run_id": green_run["id"], "changes": changes}))
        else:
            typer.echo(f"Diff: run #{red_run['id']} vs green run #{green_run['id']}")
            if not changes:
                typer.echo("  No differences detected.")
            for c in changes:
                typer.echo(f"  [{c['risk'].upper()}] {c['detail']}")
    finally:
        store.close()


@app.command()
def watch(
    target: str = typer.Argument(..., help="URL (http://...) or host:port to probe."),
    every: float = typer.Option(5.0, "--every", help="Probe interval in seconds."),
    name: str = typer.Option("watch", "--name", help="Probe name."),
    expect: int = typer.Option(200, "--expect", help="Expected HTTP status code."),
    count: int = typer.Option(0, "--count", help="Number of probes (0 = infinite)."),
) -> None:
    """Run a health probe loop and record results."""
    store = Store()
    is_http = target.startswith("http://") or target.startswith("https://")
    i = 0
    try:
        while count == 0 or i < count:
            i += 1
            if is_http:
                rows = run_bash_collector("probe/http.sh", [target, str(expect)])
            else:
                rows = run_bash_collector("probe/tcp.sh", [target])
            res = rows[0] if rows else {"ok": False, "detail": "probe failed"}
            ok = bool(res.get("ok", False))
            lat = res.get("latency_ms")
            store.insert_health_check(
                session_id=None,
                run_id=None,
                name=name,
                target=target,
                ts_ns=now_ns(),
                ok=ok,
                latency_ms=float(lat) if lat is not None else None,
                detail=str(res.get("detail", "")),
            )
            status_str = "OK" if ok else "FAIL"
            typer.echo(f"[{status_str}] {name} ({target}) {res.get('detail', '')}")
            if count != 0 and i >= count:
                break
            time.sleep(every)
    except KeyboardInterrupt:
        pass
    finally:
        store.close()


@app.command()
def tail(
    file_path: Path = typer.Argument(..., help="Log file to tail into Blackbox."),
    name: str | None = typer.Option(None, "--name", help="Source name."),
) -> None:
    """Record an existing log file as events."""
    if not file_path.exists():
        typer.echo(f"File not found: {file_path}", err=True)
        raise typer.Exit(code=1)
    src = name or file_path.name
    store = Store()
    run_id = store.create_run(
        project_root=str(file_path.parent.resolve()),
        name=src,
        command=["tail", "-f", str(file_path)],
        cwd=str(Path.cwd()),
    )
    seq = 0
    try:
        with file_path.open("r", encoding="utf-8", errors="replace") as f:
            while True:
                line = f.readline()
                if not line:
                    time.sleep(0.2)
                    continue
                seq += 1
                ts = now_ns()
                store.insert_events(
                    [
                        {
                            "run_id": run_id,
                            "session_id": None,
                            "seq": seq,
                            "capture_ns": ts,
                            "source_ns": None,
                            "ts_ns": ts,
                            "source": src,
                            "stream": "stdout",
                            "level": "info",
                            "message": line.rstrip("\r\n"),
                            "fields": "{}",
                        }
                    ]
                )
    except KeyboardInterrupt:
        store.finish_run(run_id, exit_code=0, signal_num=None, status="passed")
    finally:
        store.close()


@app.command()
def up(
    config_file: Path = typer.Argument(Path("bb.toml"), help="Path to bb.toml."),
) -> None:
    """Start all processes defined in bb.toml as one session."""
    if not config_file.exists():
        typer.echo(f"Config not found: {config_file}", err=True)
        raise typer.Exit(code=1)
    cfg = load_config(config_file.parent.resolve())
    if not cfg.processes:
        typer.echo("No [[process]] entries found in bb.toml.", err=True)
        raise typer.Exit(code=1)

    store = Store()
    sess_id = store.create_session(cfg.project_name or config_file.parent.name, str(config_file.parent.resolve()))
    procs: list[tuple[str, subprocess.Popen[bytes]]] = []
    try:
        for p in cfg.processes:
            typer.echo(f"Starting {p.name}: {p.cmd}")
            proc = subprocess.Popen(shlex.split(p.cmd))
            procs.append((p.name, proc))
        for pname, proc in procs:
            rc = proc.wait()
            typer.echo(f"{pname} exited with {rc}")
    except KeyboardInterrupt:
        for _pname, proc in procs:
            if proc.poll() is None:
                proc.terminate()
    finally:
        store.end_session(sess_id)
        store.close()


@app.command()
def ui(
    port: int = typer.Option(7777, "--port", help="Port to bind on 127.0.0.1."),
    no_open: bool = typer.Option(False, "--no-open", help="Do not open browser automatically."),
) -> None:
    """Start the Blackbox localhost dashboard."""
    import webbrowser

    import uvicorn

    from bbx.server.app import create_app

    url = f"http://127.0.0.1:{port}"
    typer.echo(f"Blackbox dashboard running at {url}")
    if not no_open:
        webbrowser.open(url)
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")


@app.command()
def stats(
    kind: str = typer.Argument("flaky", help="Analytics kind: flaky | slow | errors."),
    days: int = typer.Option(14, "--days", help="Lookback window in days."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Show test and error analytics."""
    from bbx.analysis.stats import compute_flaky_tests, compute_slow_tests

    store = Store()
    try:
        rows = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM test_results ORDER BY run_id ASC"
            ).fetchall()
        ]
    finally:
        store.close()

    if kind == "flaky":
        res = compute_flaky_tests(rows)
    elif kind == "slow":
        res = compute_slow_tests(rows)
    else:
        res = []

    if json_out:
        typer.echo(json.dumps(res))
    else:
        if not res:
            typer.echo(f"No {kind} items found (or insufficient data).")
        for item in res:
            typer.echo(json.dumps(item))


@app.command()
def ports(
    kill_port: int | None = typer.Option(None, "--kill", help="Send SIGTERM/SIGKILL to process on PORT."),
    yes: bool = typer.Option(False, "--yes", help="Skip confirmation when killing."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """List listening ports or kill a port's owner."""
    import os
    import signal as sig

    rows = run_bash_collector("collect/ports.sh")
    if kill_port is not None:
        matches = [r for r in rows if int(r.get("port", -1)) == kill_port]
        if not matches:
            typer.echo(f"No listener found on port {kill_port}.", err=True)
            raise typer.Exit(code=1)
        pid = int(matches[0]["pid"])
        if not yes and not typer.confirm(f"Kill PID {pid} ({matches[0].get('proc')}) on port {kill_port}?"):
            raise typer.Exit(code=0)
        os.kill(pid, sig.SIGTERM)
        typer.echo(f"Sent SIGTERM to PID {pid} on port {kill_port}.")
        return

    if json_out:
        typer.echo(json.dumps(rows))
    else:
        for r in rows:
            typer.echo(f":{r['port']:<6} PID {r['pid']:<7} {r['proc']}")


@app.command()
def net(
    run_id: int | None = typer.Option(None, "--run", help="Filter by run ID."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Show recorded outbound network events."""
    store = Store()
    try:
        rows = store.get_net_events(run_id=run_id)
    finally:
        store.close()
    if json_out:
        typer.echo(json.dumps(rows))
    else:
        if not rows:
            typer.echo("No network events recorded.")
        for r in rows:
            typer.echo(f"{r['proc']} -> {r['remote']} ({r['state']})")


@app.command()
def doctor(
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Run environment health checks."""
    rows = run_bash_collector("doctor/checks.sh")
    if json_out:
        typer.echo(json.dumps(rows))
    else:
        for r in rows:
            typer.echo(f"[{r['status'].upper()}] {r['check']}: {r['detail']}")
            if r.get("fix_hint"):
                typer.echo(f"       hint: {r['fix_hint']}")


@app.command()
def guard(
    action: str = typer.Argument("scan", help="install | uninstall | scan"),
) -> None:
    """Secret-scanning pre-commit hook and ad hoc scanner."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    res = subprocess.run(["bash", str(SCRIPTS_DIR / "tools" / "guard.sh"), action], check=False)
    raise typer.Exit(code=res.returncode)


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def bisect(
    ctx: typer.Context,
    good: str = typer.Option(..., "--good", help="Known good git revision."),
    bad: str = typer.Option("HEAD", "--bad", help="Known bad git revision."),
) -> None:
    """Run automated git bisect in a temporary worktree."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    cmd = list(ctx.args)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        typer.echo("Usage: bb bisect --good REV --bad REV -- <cmd...>", err=True)
        raise typer.Exit(code=2)
    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "bisect.sh"), good, bad, *cmd], check=False
    )
    raise typer.Exit(code=res.returncode)


@app.command()
def replay(
    run_id: int = typer.Argument(..., help="Run ID to replay."),
) -> None:
    """Reproduce a recorded run in a temporary worktree."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    store = Store()
    try:
        run_row = store.get_run(run_id)
    finally:
        store.close()
    if not run_row:
        typer.echo("Run not found.", err=True)
        raise typer.Exit(code=1)
    head = run_row.get("git_head")
    if not head:
        typer.echo("Run has no recorded git_head.", err=True)
        raise typer.Exit(code=1)
    cmd = json.loads(run_row["command"])
    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "replay.sh"), str(head), *cmd], check=False
    )
    raise typer.Exit(code=res.returncode)


plugins_app = typer.Typer(help="Manage Blackbox plugins.")
app.add_typer(plugins_app, name="plugins")


@plugins_app.command("list")
def plugins_list(json_out: bool = typer.Option(False, "--json", help="Output as JSON.")) -> None:
    """List discovered plugins."""
    from bbx.plugins.runner import discover_plugins

    specs = discover_plugins(Path.cwd())
    data = [
        {"name": s.name, "mode": s.mode, "enabled": s.enabled, "path": str(s.path)}
        for s in specs
    ]
    if json_out:
        typer.echo(json.dumps(data))
    else:
        if not data:
            typer.echo("No plugins found in ~/.bb/plugins/ or .bb/plugins/.")
        for d in data:
            typer.echo(f"{d['name']:<20} mode={d['mode']} enabled={d['enabled']}")


@plugins_app.command("test")
def plugins_test(name: str = typer.Argument(..., help="Plugin filename to test.")) -> None:
    """Run a plugin once and validate its JSON-lines output."""
    from bbx.plugins.runner import discover_plugins, run_plugin_oneshot

    specs = [s for s in discover_plugins(Path.cwd()) if s.name == name]
    if not specs:
        typer.echo(f"Plugin not found: {name}", err=True)
        raise typer.Exit(code=1)
    events, errors, malformed = run_plugin_oneshot(specs[0], project_root=Path.cwd())
    typer.echo(f"events={len(events)} malformed={malformed} stderr_lines={len(errors)}")
    for ev in events:
        typer.echo(f"  {json.dumps(ev)}")
    if malformed > 0:
        raise typer.Exit(code=1)


@app.command()
def daemon(
    action: str = typer.Argument("status", help="install | uninstall | status"),
) -> None:
    """Manage optional background sampler daemon."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "install_launchd.sh"), action], check=False
    )
    raise typer.Exit(code=res.returncode)


@app.command("export")
def export_run(
    run_id: int = typer.Argument(..., help="Run ID to export."),
    out: Path = typer.Option(Path("run.bbpack"), "--out", help="Output .bbpack zip file."),
) -> None:
    """Export a run bundle as a shareable zip."""
    import zipfile

    store = Store()
    try:
        run_row = store.get_run(run_id)
        if not run_row:
            typer.echo("Run not found.", err=True)
            raise typer.Exit(code=1)
        events = store.get_events(run_id, limit=50000)
        anomalies = store.get_anomalies(run_id)
    finally:
        store.close()

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("run.json", json.dumps(run_row, indent=2))
        zf.writestr("events.json", json.dumps(events, indent=2))
        zf.writestr("anomalies.json", json.dumps(anomalies, indent=2))
    typer.echo(f"Exported run #{run_id} to {out}")


@app.command("import")
def import_run(
    pack_file: Path = typer.Argument(..., help="Path to .bbpack zip file."),
) -> None:
    """Import a .bbpack run bundle."""
    import zipfile

    if not pack_file.exists():
        typer.echo(f"File not found: {pack_file}", err=True)
        raise typer.Exit(code=1)
    with zipfile.ZipFile(pack_file, "r") as zf:
        run_row = json.loads(zf.read("run.json"))
        events = json.loads(zf.read("events.json"))
    store = Store()
    try:
        new_id = store.create_run(
            project_root=run_row["project_root"],
            name=run_row["name"],
            command=json.loads(run_row["command"]),
            cwd=run_row["cwd"],
            kind=run_row.get("kind", "run"),
        )
        for ev in events:
            ev["run_id"] = new_id
        store.insert_events(events)
        store.finish_run(
            new_id,
            exit_code=run_row.get("exit_code"),
            signal_num=run_row.get("signal"),
            status=run_row.get("status", "failed"),
        )
    finally:
        store.close()
    typer.echo(f"Imported run as #{new_id}")
    raise typer.Exit(code=exit_code)


@app.command()
def runs(
    status: str | None = typer.Option(None, "--status", help="Filter by status."),
    limit: int = typer.Option(20, "--limit", help="Max runs to show."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """List recorded runs."""
    store = Store()
    try:
        rows = store.list_runs(status=status, limit=limit)
    finally:
        store.close()


@app.command()
def diff(
    run_id: int | None = typer.Argument(None, help="Run ID (defaults to last run)."),
    against: str = typer.Option("last-green", "--against", help="Baseline: last-green or RUN_ID."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Compare a run's environment snapshot against the last green run."""
    store = Store()
    try:
        red_run = store.get_run(run_id) if run_id is not None else store.get_last_run()
        if not red_run:
            typer.echo("Run not found.", err=True)
            raise typer.Exit(code=1)
        red_snap_row = store.get_snapshot(int(red_run["id"]), "failure") or store.get_snapshot(
            int(red_run["id"]), "start"
        )
        if not red_snap_row:
            red_snap = collect_snapshot(Path(red_run["project_root"]))
        else:
            red_snap = json.loads(red_snap_row["data"])

        if against == "last-green":
            green_run = store.get_last_green_run(
                project_root=red_run["project_root"],
                name=red_run["name"],
                command_json=red_run["command"],
                before_started_ns=int(red_run["started_ns"]),
            )
        else:
            green_run = store.get_run(int(against))

        if not green_run:
            msg = "No prior green run found for comparison."
            typer.echo(json.dumps({"error": msg, "changes": []}) if json_out else msg)
            return

        green_snap_row = store.get_snapshot(int(green_run["id"]), "start")
        if not green_snap_row:
            msg = f"Green run #{green_run['id']} has no snapshot."
            typer.echo(json.dumps({"error": msg, "changes": []}) if json_out else msg)
            return

        changes = diff_snapshots(json.loads(green_snap_row["data"]), red_snap)
        if json_out:
            typer.echo(json.dumps({"green_run_id": green_run["id"], "changes": changes}))
        else:
            typer.echo(f"Diff: run #{red_run['id']} vs green run #{green_run['id']}")
            if not changes:
                typer.echo("  No differences detected.")
            for c in changes:
                typer.echo(f"  [{c['risk'].upper()}] {c['detail']}")
    finally:
        store.close()


@app.command()
def watch(
    target: str = typer.Argument(..., help="URL (http://...) or host:port to probe."),
    every: float = typer.Option(5.0, "--every", help="Probe interval in seconds."),
    name: str = typer.Option("watch", "--name", help="Probe name."),
    expect: int = typer.Option(200, "--expect", help="Expected HTTP status code."),
    count: int = typer.Option(0, "--count", help="Number of probes (0 = infinite)."),
) -> None:
    """Run a health probe loop and record results."""
    store = Store()
    is_http = target.startswith("http://") or target.startswith("https://")
    i = 0
    try:
        while count == 0 or i < count:
            i += 1
            if is_http:
                rows = run_bash_collector("probe/http.sh", [target, str(expect)])
            else:
                rows = run_bash_collector("probe/tcp.sh", [target])
            res = rows[0] if rows else {"ok": False, "detail": "probe failed"}
            ok = bool(res.get("ok", False))
            lat = res.get("latency_ms")
            store.insert_health_check(
                session_id=None,
                run_id=None,
                name=name,
                target=target,
                ts_ns=now_ns(),
                ok=ok,
                latency_ms=float(lat) if lat is not None else None,
                detail=str(res.get("detail", "")),
            )
            status_str = "OK" if ok else "FAIL"
            typer.echo(f"[{status_str}] {name} ({target}) {res.get('detail', '')}")
            if count != 0 and i >= count:
                break
            time.sleep(every)
    except KeyboardInterrupt:
        pass
    finally:
        store.close()


@app.command()
def tail(
    file_path: Path = typer.Argument(..., help="Log file to tail into Blackbox."),
    name: str | None = typer.Option(None, "--name", help="Source name."),
) -> None:
    """Record an existing log file as events."""
    if not file_path.exists():
        typer.echo(f"File not found: {file_path}", err=True)
        raise typer.Exit(code=1)
    src = name or file_path.name
    store = Store()
    run_id = store.create_run(
        project_root=str(file_path.parent.resolve()),
        name=src,
        command=["tail", "-f", str(file_path)],
        cwd=str(Path.cwd()),
    )
    seq = 0
    try:
        with file_path.open("r", encoding="utf-8", errors="replace") as f:
            while True:
                line = f.readline()
                if not line:
                    time.sleep(0.2)
                    continue
                seq += 1
                ts = now_ns()
                store.insert_events(
                    [
                        {
                            "run_id": run_id,
                            "session_id": None,
                            "seq": seq,
                            "capture_ns": ts,
                            "source_ns": None,
                            "ts_ns": ts,
                            "source": src,
                            "stream": "stdout",
                            "level": "info",
                            "message": line.rstrip("\r\n"),
                            "fields": "{}",
                        }
                    ]
                )
    except KeyboardInterrupt:
        store.finish_run(run_id, exit_code=0, signal_num=None, status="passed")
    finally:
        store.close()


@app.command()
def up(
    config_file: Path = typer.Argument(Path("bb.toml"), help="Path to bb.toml."),
) -> None:
    """Start all processes defined in bb.toml as one session."""
    if not config_file.exists():
        typer.echo(f"Config not found: {config_file}", err=True)
        raise typer.Exit(code=1)
    cfg = load_config(config_file.parent.resolve())
    if not cfg.processes:
        typer.echo("No [[process]] entries found in bb.toml.", err=True)
        raise typer.Exit(code=1)

    store = Store()
    sess_id = store.create_session(cfg.project_name or config_file.parent.name, str(config_file.parent.resolve()))
    procs: list[tuple[str, subprocess.Popen[bytes]]] = []
    try:
        for p in cfg.processes:
            typer.echo(f"Starting {p.name}: {p.cmd}")
            proc = subprocess.Popen(shlex.split(p.cmd))
            procs.append((p.name, proc))
        for pname, proc in procs:
            rc = proc.wait()
            typer.echo(f"{pname} exited with {rc}")
    except KeyboardInterrupt:
        for _pname, proc in procs:
            if proc.poll() is None:
                proc.terminate()
    finally:
        store.end_session(sess_id)
        store.close()


@app.command()
def ui(
    port: int = typer.Option(7777, "--port", help="Port to bind on 127.0.0.1."),
    no_open: bool = typer.Option(False, "--no-open", help="Do not open browser automatically."),
) -> None:
    """Start the Blackbox localhost dashboard."""
    import webbrowser

    import uvicorn

    from bbx.server.app import create_app

    url = f"http://127.0.0.1:{port}"
    typer.echo(f"Blackbox dashboard running at {url}")
    if not no_open:
        webbrowser.open(url)
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")


@app.command()
def stats(
    kind: str = typer.Argument("flaky", help="Analytics kind: flaky | slow | errors."),
    days: int = typer.Option(14, "--days", help="Lookback window in days."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Show test and error analytics."""
    from bbx.analysis.stats import compute_flaky_tests, compute_slow_tests

    store = Store()
    try:
        rows = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM test_results ORDER BY run_id ASC"
            ).fetchall()
        ]
    finally:
        store.close()

    if kind == "flaky":
        res = compute_flaky_tests(rows)
    elif kind == "slow":
        res = compute_slow_tests(rows)
    else:
        res = []

    if json_out:
        typer.echo(json.dumps(res))
    else:
        if not res:
            typer.echo(f"No {kind} items found (or insufficient data).")
        for item in res:
            typer.echo(json.dumps(item))


@app.command()
def ports(
    kill_port: int | None = typer.Option(None, "--kill", help="Send SIGTERM/SIGKILL to process on PORT."),
    yes: bool = typer.Option(False, "--yes", help="Skip confirmation when killing."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """List listening ports or kill a port's owner."""
    import os
    import signal as sig

    rows = run_bash_collector("collect/ports.sh")
    if kill_port is not None:
        matches = [r for r in rows if int(r.get("port", -1)) == kill_port]
        if not matches:
            typer.echo(f"No listener found on port {kill_port}.", err=True)
            raise typer.Exit(code=1)
        pid = int(matches[0]["pid"])
        if not yes and not typer.confirm(f"Kill PID {pid} ({matches[0].get('proc')}) on port {kill_port}?"):
            raise typer.Exit(code=0)
        os.kill(pid, sig.SIGTERM)
        typer.echo(f"Sent SIGTERM to PID {pid} on port {kill_port}.")
        return

    if json_out:
        typer.echo(json.dumps(rows))
    else:
        for r in rows:
            typer.echo(f":{r['port']:<6} PID {r['pid']:<7} {r['proc']}")


@app.command()
def net(
    run_id: int | None = typer.Option(None, "--run", help="Filter by run ID."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Show recorded outbound network events."""
    store = Store()
    try:
        rows = store.get_net_events(run_id=run_id)
    finally:
        store.close()
    if json_out:
        typer.echo(json.dumps(rows))
    else:
        if not rows:
            typer.echo("No network events recorded.")
        for r in rows:
            typer.echo(f"{r['proc']} -> {r['remote']} ({r['state']})")


@app.command()
def doctor(
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Run environment health checks."""
    rows = run_bash_collector("doctor/checks.sh")
    if json_out:
        typer.echo(json.dumps(rows))
    else:
        for r in rows:
            typer.echo(f"[{r['status'].upper()}] {r['check']}: {r['detail']}")
            if r.get("fix_hint"):
                typer.echo(f"       hint: {r['fix_hint']}")


@app.command()
def guard(
    action: str = typer.Argument("scan", help="install | uninstall | scan"),
) -> None:
    """Secret-scanning pre-commit hook and ad hoc scanner."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    res = subprocess.run(["bash", str(SCRIPTS_DIR / "tools" / "guard.sh"), action], check=False)
    raise typer.Exit(code=res.returncode)


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def bisect(
    ctx: typer.Context,
    good: str = typer.Option(..., "--good", help="Known good git revision."),
    bad: str = typer.Option("HEAD", "--bad", help="Known bad git revision."),
) -> None:
    """Run automated git bisect in a temporary worktree."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    cmd = list(ctx.args)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        typer.echo("Usage: bb bisect --good REV --bad REV -- <cmd...>", err=True)
        raise typer.Exit(code=2)
    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "bisect.sh"), good, bad, *cmd], check=False
    )
    raise typer.Exit(code=res.returncode)


@app.command()
def replay(
    run_id: int = typer.Argument(..., help="Run ID to replay."),
) -> None:
    """Reproduce a recorded run in a temporary worktree."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    store = Store()
    try:
        run_row = store.get_run(run_id)
    finally:
        store.close()
    if not run_row:
        typer.echo("Run not found.", err=True)
        raise typer.Exit(code=1)
    head = run_row.get("git_head")
    if not head:
        typer.echo("Run has no recorded git_head.", err=True)
        raise typer.Exit(code=1)
    cmd = json.loads(run_row["command"])
    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "replay.sh"), str(head), *cmd], check=False
    )
    raise typer.Exit(code=res.returncode)


plugins_app = typer.Typer(help="Manage Blackbox plugins.")
app.add_typer(plugins_app, name="plugins")


@plugins_app.command("list")
def plugins_list(json_out: bool = typer.Option(False, "--json", help="Output as JSON.")) -> None:
    """List discovered plugins."""
    from bbx.plugins.runner import discover_plugins

    specs = discover_plugins(Path.cwd())
    data = [
        {"name": s.name, "mode": s.mode, "enabled": s.enabled, "path": str(s.path)}
        for s in specs
    ]
    if json_out:
        typer.echo(json.dumps(data))
    else:
        if not data:
            typer.echo("No plugins found in ~/.bb/plugins/ or .bb/plugins/.")
        for d in data:
            typer.echo(f"{d['name']:<20} mode={d['mode']} enabled={d['enabled']}")


@plugins_app.command("test")
def plugins_test(name: str = typer.Argument(..., help="Plugin filename to test.")) -> None:
    """Run a plugin once and validate its JSON-lines output."""
    from bbx.plugins.runner import discover_plugins, run_plugin_oneshot

    specs = [s for s in discover_plugins(Path.cwd()) if s.name == name]
    if not specs:
        typer.echo(f"Plugin not found: {name}", err=True)
        raise typer.Exit(code=1)
    events, errors, malformed = run_plugin_oneshot(specs[0], project_root=Path.cwd())
    typer.echo(f"events={len(events)} malformed={malformed} stderr_lines={len(errors)}")
    for ev in events:
        typer.echo(f"  {json.dumps(ev)}")
    if malformed > 0:
        raise typer.Exit(code=1)


@app.command()
def daemon(
    action: str = typer.Argument("status", help="install | uninstall | status"),
) -> None:
    """Manage optional background sampler daemon."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "install_launchd.sh"), action], check=False
    )
    raise typer.Exit(code=res.returncode)


@app.command("export")
def export_run(
    run_id: int = typer.Argument(..., help="Run ID to export."),
    out: Path = typer.Option(Path("run.bbpack"), "--out", help="Output .bbpack zip file."),
) -> None:
    """Export a run bundle as a shareable zip."""
    import zipfile

    store = Store()
    try:
        run_row = store.get_run(run_id)
        if not run_row:
            typer.echo("Run not found.", err=True)
            raise typer.Exit(code=1)
        events = store.get_events(run_id, limit=50000)
        anomalies = store.get_anomalies(run_id)
    finally:
        store.close()

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("run.json", json.dumps(run_row, indent=2))
        zf.writestr("events.json", json.dumps(events, indent=2))
        zf.writestr("anomalies.json", json.dumps(anomalies, indent=2))
    typer.echo(f"Exported run #{run_id} to {out}")


@app.command("import")
def import_run(
    pack_file: Path = typer.Argument(..., help="Path to .bbpack zip file."),
) -> None:
    """Import a .bbpack run bundle."""
    import zipfile

    if not pack_file.exists():
        typer.echo(f"File not found: {pack_file}", err=True)
        raise typer.Exit(code=1)
    with zipfile.ZipFile(pack_file, "r") as zf:
        run_row = json.loads(zf.read("run.json"))
        events = json.loads(zf.read("events.json"))
    store = Store()
    try:
        new_id = store.create_run(
            project_root=run_row["project_root"],
            name=run_row["name"],
            command=json.loads(run_row["command"]),
            cwd=run_row["cwd"],
            kind=run_row.get("kind", "run"),
        )
        for ev in events:
            ev["run_id"] = new_id
        store.insert_events(events)
        store.finish_run(
            new_id,
            exit_code=run_row.get("exit_code"),
            signal_num=run_row.get("signal"),
            status=run_row.get("status", "failed"),
        )
    finally:
        store.close()
    typer.echo(f"Imported run as #{new_id}")

    if json_out:
        typer.echo(json.dumps(rows))
        return

    if not rows:
        typer.echo("No runs recorded yet. Run `bb run -- <cmd>`.")
        return

    for r in rows:
        dt = datetime.fromtimestamp(r["started_ns"] / 1_000_000_000, tz=timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        dur = ""
        if r["ended_ns"]:
            dur = f"{(r['ended_ns'] - r['started_ns']) / 1_000_000_000:.1f}s"
        typer.echo(f"#{r['id']:<4} {r['status']:<8} {r['name']:<16} {dur:<8} {dt}")


@app.command()
def show(
    run_id: int = typer.Argument(..., help="Run ID to inspect."),
    source: str | None = typer.Option(None, "--source", help="Filter by source."),
    level: str | None = typer.Option(None, "--level", help="Minimum level (e.g. warn+)."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Print the event timeline for a run."""
    levels: list[str] | None = None
    if level:
        order = ["debug", "info", "warn", "error", "fatal"]
        lvl_clean = level.rstrip("+").lower()
        if lvl_clean in order:
            levels = order[order.index(lvl_clean) :] if level.endswith("+") else [lvl_clean]

    store = Store()
    try:
        events = store.get_events(run_id, source=source, levels=levels, limit=5000)
    finally:
        store.close()


@app.command()
def diff(
    run_id: int | None = typer.Argument(None, help="Run ID (defaults to last run)."),
    against: str = typer.Option("last-green", "--against", help="Baseline: last-green or RUN_ID."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Compare a run's environment snapshot against the last green run."""
    store = Store()
    try:
        red_run = store.get_run(run_id) if run_id is not None else store.get_last_run()
        if not red_run:
            typer.echo("Run not found.", err=True)
            raise typer.Exit(code=1)
        red_snap_row = store.get_snapshot(int(red_run["id"]), "failure") or store.get_snapshot(
            int(red_run["id"]), "start"
        )
        if not red_snap_row:
            red_snap = collect_snapshot(Path(red_run["project_root"]))
        else:
            red_snap = json.loads(red_snap_row["data"])

        if against == "last-green":
            green_run = store.get_last_green_run(
                project_root=red_run["project_root"],
                name=red_run["name"],
                command_json=red_run["command"],
                before_started_ns=int(red_run["started_ns"]),
            )
        else:
            green_run = store.get_run(int(against))

        if not green_run:
            msg = "No prior green run found for comparison."
            typer.echo(json.dumps({"error": msg, "changes": []}) if json_out else msg)
            return

        green_snap_row = store.get_snapshot(int(green_run["id"]), "start")
        if not green_snap_row:
            msg = f"Green run #{green_run['id']} has no snapshot."
            typer.echo(json.dumps({"error": msg, "changes": []}) if json_out else msg)
            return

        changes = diff_snapshots(json.loads(green_snap_row["data"]), red_snap)
        if json_out:
            typer.echo(json.dumps({"green_run_id": green_run["id"], "changes": changes}))
        else:
            typer.echo(f"Diff: run #{red_run['id']} vs green run #{green_run['id']}")
            if not changes:
                typer.echo("  No differences detected.")
            for c in changes:
                typer.echo(f"  [{c['risk'].upper()}] {c['detail']}")
    finally:
        store.close()


@app.command()
def watch(
    target: str = typer.Argument(..., help="URL (http://...) or host:port to probe."),
    every: float = typer.Option(5.0, "--every", help="Probe interval in seconds."),
    name: str = typer.Option("watch", "--name", help="Probe name."),
    expect: int = typer.Option(200, "--expect", help="Expected HTTP status code."),
    count: int = typer.Option(0, "--count", help="Number of probes (0 = infinite)."),
) -> None:
    """Run a health probe loop and record results."""
    store = Store()
    is_http = target.startswith("http://") or target.startswith("https://")
    i = 0
    try:
        while count == 0 or i < count:
            i += 1
            if is_http:
                rows = run_bash_collector("probe/http.sh", [target, str(expect)])
            else:
                rows = run_bash_collector("probe/tcp.sh", [target])
            res = rows[0] if rows else {"ok": False, "detail": "probe failed"}
            ok = bool(res.get("ok", False))
            lat = res.get("latency_ms")
            store.insert_health_check(
                session_id=None,
                run_id=None,
                name=name,
                target=target,
                ts_ns=now_ns(),
                ok=ok,
                latency_ms=float(lat) if lat is not None else None,
                detail=str(res.get("detail", "")),
            )
            status_str = "OK" if ok else "FAIL"
            typer.echo(f"[{status_str}] {name} ({target}) {res.get('detail', '')}")
            if count != 0 and i >= count:
                break
            time.sleep(every)
    except KeyboardInterrupt:
        pass
    finally:
        store.close()


@app.command()
def tail(
    file_path: Path = typer.Argument(..., help="Log file to tail into Blackbox."),
    name: str | None = typer.Option(None, "--name", help="Source name."),
) -> None:
    """Record an existing log file as events."""
    if not file_path.exists():
        typer.echo(f"File not found: {file_path}", err=True)
        raise typer.Exit(code=1)
    src = name or file_path.name
    store = Store()
    run_id = store.create_run(
        project_root=str(file_path.parent.resolve()),
        name=src,
        command=["tail", "-f", str(file_path)],
        cwd=str(Path.cwd()),
    )
    seq = 0
    try:
        with file_path.open("r", encoding="utf-8", errors="replace") as f:
            while True:
                line = f.readline()
                if not line:
                    time.sleep(0.2)
                    continue
                seq += 1
                ts = now_ns()
                store.insert_events(
                    [
                        {
                            "run_id": run_id,
                            "session_id": None,
                            "seq": seq,
                            "capture_ns": ts,
                            "source_ns": None,
                            "ts_ns": ts,
                            "source": src,
                            "stream": "stdout",
                            "level": "info",
                            "message": line.rstrip("\r\n"),
                            "fields": "{}",
                        }
                    ]
                )
    except KeyboardInterrupt:
        store.finish_run(run_id, exit_code=0, signal_num=None, status="passed")
    finally:
        store.close()


@app.command()
def up(
    config_file: Path = typer.Argument(Path("bb.toml"), help="Path to bb.toml."),
) -> None:
    """Start all processes defined in bb.toml as one session."""
    if not config_file.exists():
        typer.echo(f"Config not found: {config_file}", err=True)
        raise typer.Exit(code=1)
    cfg = load_config(config_file.parent.resolve())
    if not cfg.processes:
        typer.echo("No [[process]] entries found in bb.toml.", err=True)
        raise typer.Exit(code=1)

    store = Store()
    sess_id = store.create_session(cfg.project_name or config_file.parent.name, str(config_file.parent.resolve()))
    procs: list[tuple[str, subprocess.Popen[bytes]]] = []
    try:
        for p in cfg.processes:
            typer.echo(f"Starting {p.name}: {p.cmd}")
            proc = subprocess.Popen(shlex.split(p.cmd))
            procs.append((p.name, proc))
        for pname, proc in procs:
            rc = proc.wait()
            typer.echo(f"{pname} exited with {rc}")
    except KeyboardInterrupt:
        for _pname, proc in procs:
            if proc.poll() is None:
                proc.terminate()
    finally:
        store.end_session(sess_id)
        store.close()


@app.command()
def ui(
    port: int = typer.Option(7777, "--port", help="Port to bind on 127.0.0.1."),
    no_open: bool = typer.Option(False, "--no-open", help="Do not open browser automatically."),
) -> None:
    """Start the Blackbox localhost dashboard."""
    import webbrowser

    import uvicorn

    from bbx.server.app import create_app

    url = f"http://127.0.0.1:{port}"
    typer.echo(f"Blackbox dashboard running at {url}")
    if not no_open:
        webbrowser.open(url)
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")


@app.command()
def stats(
    kind: str = typer.Argument("flaky", help="Analytics kind: flaky | slow | errors."),
    days: int = typer.Option(14, "--days", help="Lookback window in days."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Show test and error analytics."""
    from bbx.analysis.stats import compute_flaky_tests, compute_slow_tests

    store = Store()
    try:
        rows = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM test_results ORDER BY run_id ASC"
            ).fetchall()
        ]
    finally:
        store.close()

    if kind == "flaky":
        res = compute_flaky_tests(rows)
    elif kind == "slow":
        res = compute_slow_tests(rows)
    else:
        res = []

    if json_out:
        typer.echo(json.dumps(res))
    else:
        if not res:
            typer.echo(f"No {kind} items found (or insufficient data).")
        for item in res:
            typer.echo(json.dumps(item))


@app.command()
def ports(
    kill_port: int | None = typer.Option(None, "--kill", help="Send SIGTERM/SIGKILL to process on PORT."),
    yes: bool = typer.Option(False, "--yes", help="Skip confirmation when killing."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """List listening ports or kill a port's owner."""
    import os
    import signal as sig

    rows = run_bash_collector("collect/ports.sh")
    if kill_port is not None:
        matches = [r for r in rows if int(r.get("port", -1)) == kill_port]
        if not matches:
            typer.echo(f"No listener found on port {kill_port}.", err=True)
            raise typer.Exit(code=1)
        pid = int(matches[0]["pid"])
        if not yes and not typer.confirm(f"Kill PID {pid} ({matches[0].get('proc')}) on port {kill_port}?"):
            raise typer.Exit(code=0)
        os.kill(pid, sig.SIGTERM)
        typer.echo(f"Sent SIGTERM to PID {pid} on port {kill_port}.")
        return

    if json_out:
        typer.echo(json.dumps(rows))
    else:
        for r in rows:
            typer.echo(f":{r['port']:<6} PID {r['pid']:<7} {r['proc']}")


@app.command()
def net(
    run_id: int | None = typer.Option(None, "--run", help="Filter by run ID."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Show recorded outbound network events."""
    store = Store()
    try:
        rows = store.get_net_events(run_id=run_id)
    finally:
        store.close()
    if json_out:
        typer.echo(json.dumps(rows))
    else:
        if not rows:
            typer.echo("No network events recorded.")
        for r in rows:
            typer.echo(f"{r['proc']} -> {r['remote']} ({r['state']})")


@app.command()
def doctor(
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Run environment health checks."""
    rows = run_bash_collector("doctor/checks.sh")
    if json_out:
        typer.echo(json.dumps(rows))
    else:
        for r in rows:
            typer.echo(f"[{r['status'].upper()}] {r['check']}: {r['detail']}")
            if r.get("fix_hint"):
                typer.echo(f"       hint: {r['fix_hint']}")


@app.command()
def guard(
    action: str = typer.Argument("scan", help="install | uninstall | scan"),
) -> None:
    """Secret-scanning pre-commit hook and ad hoc scanner."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    res = subprocess.run(["bash", str(SCRIPTS_DIR / "tools" / "guard.sh"), action], check=False)
    raise typer.Exit(code=res.returncode)


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def bisect(
    ctx: typer.Context,
    good: str = typer.Option(..., "--good", help="Known good git revision."),
    bad: str = typer.Option("HEAD", "--bad", help="Known bad git revision."),
) -> None:
    """Run automated git bisect in a temporary worktree."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    cmd = list(ctx.args)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        typer.echo("Usage: bb bisect --good REV --bad REV -- <cmd...>", err=True)
        raise typer.Exit(code=2)
    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "bisect.sh"), good, bad, *cmd], check=False
    )
    raise typer.Exit(code=res.returncode)


@app.command()
def replay(
    run_id: int = typer.Argument(..., help="Run ID to replay."),
) -> None:
    """Reproduce a recorded run in a temporary worktree."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    store = Store()
    try:
        run_row = store.get_run(run_id)
    finally:
        store.close()
    if not run_row:
        typer.echo("Run not found.", err=True)
        raise typer.Exit(code=1)
    head = run_row.get("git_head")
    if not head:
        typer.echo("Run has no recorded git_head.", err=True)
        raise typer.Exit(code=1)
    cmd = json.loads(run_row["command"])
    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "replay.sh"), str(head), *cmd], check=False
    )
    raise typer.Exit(code=res.returncode)


plugins_app = typer.Typer(help="Manage Blackbox plugins.")
app.add_typer(plugins_app, name="plugins")


@plugins_app.command("list")
def plugins_list(json_out: bool = typer.Option(False, "--json", help="Output as JSON.")) -> None:
    """List discovered plugins."""
    from bbx.plugins.runner import discover_plugins

    specs = discover_plugins(Path.cwd())
    data = [
        {"name": s.name, "mode": s.mode, "enabled": s.enabled, "path": str(s.path)}
        for s in specs
    ]
    if json_out:
        typer.echo(json.dumps(data))
    else:
        if not data:
            typer.echo("No plugins found in ~/.bb/plugins/ or .bb/plugins/.")
        for d in data:
            typer.echo(f"{d['name']:<20} mode={d['mode']} enabled={d['enabled']}")


@plugins_app.command("test")
def plugins_test(name: str = typer.Argument(..., help="Plugin filename to test.")) -> None:
    """Run a plugin once and validate its JSON-lines output."""
    from bbx.plugins.runner import discover_plugins, run_plugin_oneshot

    specs = [s for s in discover_plugins(Path.cwd()) if s.name == name]
    if not specs:
        typer.echo(f"Plugin not found: {name}", err=True)
        raise typer.Exit(code=1)
    events, errors, malformed = run_plugin_oneshot(specs[0], project_root=Path.cwd())
    typer.echo(f"events={len(events)} malformed={malformed} stderr_lines={len(errors)}")
    for ev in events:
        typer.echo(f"  {json.dumps(ev)}")
    if malformed > 0:
        raise typer.Exit(code=1)


@app.command()
def daemon(
    action: str = typer.Argument("status", help="install | uninstall | status"),
) -> None:
    """Manage optional background sampler daemon."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "install_launchd.sh"), action], check=False
    )
    raise typer.Exit(code=res.returncode)


@app.command("export")
def export_run(
    run_id: int = typer.Argument(..., help="Run ID to export."),
    out: Path = typer.Option(Path("run.bbpack"), "--out", help="Output .bbpack zip file."),
) -> None:
    """Export a run bundle as a shareable zip."""
    import zipfile

    store = Store()
    try:
        run_row = store.get_run(run_id)
        if not run_row:
            typer.echo("Run not found.", err=True)
            raise typer.Exit(code=1)
        events = store.get_events(run_id, limit=50000)
        anomalies = store.get_anomalies(run_id)
    finally:
        store.close()

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("run.json", json.dumps(run_row, indent=2))
        zf.writestr("events.json", json.dumps(events, indent=2))
        zf.writestr("anomalies.json", json.dumps(anomalies, indent=2))
    typer.echo(f"Exported run #{run_id} to {out}")


@app.command("import")
def import_run(
    pack_file: Path = typer.Argument(..., help="Path to .bbpack zip file."),
) -> None:
    """Import a .bbpack run bundle."""
    import zipfile

    if not pack_file.exists():
        typer.echo(f"File not found: {pack_file}", err=True)
        raise typer.Exit(code=1)
    with zipfile.ZipFile(pack_file, "r") as zf:
        run_row = json.loads(zf.read("run.json"))
        events = json.loads(zf.read("events.json"))
    store = Store()
    try:
        new_id = store.create_run(
            project_root=run_row["project_root"],
            name=run_row["name"],
            command=json.loads(run_row["command"]),
            cwd=run_row["cwd"],
            kind=run_row.get("kind", "run"),
        )
        for ev in events:
            ev["run_id"] = new_id
        store.insert_events(events)
        store.finish_run(
            new_id,
            exit_code=run_row.get("exit_code"),
            signal_num=run_row.get("signal"),
            status=run_row.get("status", "failed"),
        )
    finally:
        store.close()
    typer.echo(f"Imported run as #{new_id}")

    if json_out:
        typer.echo(json.dumps(events))
        return

    for ev in events:
        t = datetime.fromtimestamp(ev["ts_ns"] / 1_000_000_000, tz=timezone.utc).strftime(
            "%H:%M:%S.%f"
        )[:-3]
        typer.echo(f"{t}  {ev['source']:<12} {ev['level'].upper():<5} {ev['message']}")


@app.command()
def report(
    run_id: int | None = typer.Argument(None, help="Run ID (defaults to last run)."),
    fmt: str = typer.Option("terminal", "--format", help="Format: terminal | md | json."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Show the incident report for a run."""
    if json_out:
        fmt = "json"
    store = Store()
    try:
        run_row = store.get_run(run_id) if run_id is not None else store.get_last_run()
        if not run_row:
            typer.echo("Run not found.", err=True)
            raise typer.Exit(code=1)
        inc = store.get_incident(int(run_row["id"]))
        if inc:
            typer.echo(inc["report_json"] if fmt == "json" else inc["report_md"])
        else:
            events = store.get_events(int(run_row["id"]), limit=5000)
            anomalies = store.get_anomalies(int(run_row["id"]))
            md, js = build_incident_report(run_row, events, anomalies)
            typer.echo(js if fmt == "json" else md)
    finally:
        store.close()


@app.command()
def diff(
    run_id: int | None = typer.Argument(None, help="Run ID (defaults to last run)."),
    against: str = typer.Option("last-green", "--against", help="Baseline: last-green or RUN_ID."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Compare a run's environment snapshot against the last green run."""
    store = Store()
    try:
        red_run = store.get_run(run_id) if run_id is not None else store.get_last_run()
        if not red_run:
            typer.echo("Run not found.", err=True)
            raise typer.Exit(code=1)
        red_snap_row = store.get_snapshot(int(red_run["id"]), "failure") or store.get_snapshot(
            int(red_run["id"]), "start"
        )
        if not red_snap_row:
            red_snap = collect_snapshot(Path(red_run["project_root"]))
        else:
            red_snap = json.loads(red_snap_row["data"])

        if against == "last-green":
            green_run = store.get_last_green_run(
                project_root=red_run["project_root"],
                name=red_run["name"],
                command_json=red_run["command"],
                before_started_ns=int(red_run["started_ns"]),
            )
        else:
            green_run = store.get_run(int(against))

        if not green_run:
            msg = "No prior green run found for comparison."
            typer.echo(json.dumps({"error": msg, "changes": []}) if json_out else msg)
            return

        green_snap_row = store.get_snapshot(int(green_run["id"]), "start")
        if not green_snap_row:
            msg = f"Green run #{green_run['id']} has no snapshot."
            typer.echo(json.dumps({"error": msg, "changes": []}) if json_out else msg)
            return

        changes = diff_snapshots(json.loads(green_snap_row["data"]), red_snap)
        if json_out:
            typer.echo(json.dumps({"green_run_id": green_run["id"], "changes": changes}))
        else:
            typer.echo(f"Diff: run #{red_run['id']} vs green run #{green_run['id']}")
            if not changes:
                typer.echo("  No differences detected.")
            for c in changes:
                typer.echo(f"  [{c['risk'].upper()}] {c['detail']}")
    finally:
        store.close()


@app.command()
def watch(
    target: str = typer.Argument(..., help="URL (http://...) or host:port to probe."),
    every: float = typer.Option(5.0, "--every", help="Probe interval in seconds."),
    name: str = typer.Option("watch", "--name", help="Probe name."),
    expect: int = typer.Option(200, "--expect", help="Expected HTTP status code."),
    count: int = typer.Option(0, "--count", help="Number of probes (0 = infinite)."),
) -> None:
    """Run a health probe loop and record results."""
    store = Store()
    is_http = target.startswith("http://") or target.startswith("https://")
    i = 0
    try:
        while count == 0 or i < count:
            i += 1
            if is_http:
                rows = run_bash_collector("probe/http.sh", [target, str(expect)])
            else:
                rows = run_bash_collector("probe/tcp.sh", [target])
            res = rows[0] if rows else {"ok": False, "detail": "probe failed"}
            ok = bool(res.get("ok", False))
            lat = res.get("latency_ms")
            store.insert_health_check(
                session_id=None,
                run_id=None,
                name=name,
                target=target,
                ts_ns=now_ns(),
                ok=ok,
                latency_ms=float(lat) if lat is not None else None,
                detail=str(res.get("detail", "")),
            )
            status_str = "OK" if ok else "FAIL"
            typer.echo(f"[{status_str}] {name} ({target}) {res.get('detail', '')}")
            if count != 0 and i >= count:
                break
            time.sleep(every)
    except KeyboardInterrupt:
        pass
    finally:
        store.close()


@app.command()
def tail(
    file_path: Path = typer.Argument(..., help="Log file to tail into Blackbox."),
    name: str | None = typer.Option(None, "--name", help="Source name."),
) -> None:
    """Record an existing log file as events."""
    if not file_path.exists():
        typer.echo(f"File not found: {file_path}", err=True)
        raise typer.Exit(code=1)
    src = name or file_path.name
    store = Store()
    run_id = store.create_run(
        project_root=str(file_path.parent.resolve()),
        name=src,
        command=["tail", "-f", str(file_path)],
        cwd=str(Path.cwd()),
    )
    seq = 0
    try:
        with file_path.open("r", encoding="utf-8", errors="replace") as f:
            while True:
                line = f.readline()
                if not line:
                    time.sleep(0.2)
                    continue
                seq += 1
                ts = now_ns()
                store.insert_events(
                    [
                        {
                            "run_id": run_id,
                            "session_id": None,
                            "seq": seq,
                            "capture_ns": ts,
                            "source_ns": None,
                            "ts_ns": ts,
                            "source": src,
                            "stream": "stdout",
                            "level": "info",
                            "message": line.rstrip("\r\n"),
                            "fields": "{}",
                        }
                    ]
                )
    except KeyboardInterrupt:
        store.finish_run(run_id, exit_code=0, signal_num=None, status="passed")
    finally:
        store.close()


@app.command()
def up(
    config_file: Path = typer.Argument(Path("bb.toml"), help="Path to bb.toml."),
) -> None:
    """Start all processes defined in bb.toml as one session."""
    if not config_file.exists():
        typer.echo(f"Config not found: {config_file}", err=True)
        raise typer.Exit(code=1)
    cfg = load_config(config_file.parent.resolve())
    if not cfg.processes:
        typer.echo("No [[process]] entries found in bb.toml.", err=True)
        raise typer.Exit(code=1)

    store = Store()
    sess_id = store.create_session(cfg.project_name or config_file.parent.name, str(config_file.parent.resolve()))
    procs: list[tuple[str, subprocess.Popen[bytes]]] = []
    try:
        for p in cfg.processes:
            typer.echo(f"Starting {p.name}: {p.cmd}")
            proc = subprocess.Popen(shlex.split(p.cmd))
            procs.append((p.name, proc))
        for pname, proc in procs:
            rc = proc.wait()
            typer.echo(f"{pname} exited with {rc}")
    except KeyboardInterrupt:
        for _pname, proc in procs:
            if proc.poll() is None:
                proc.terminate()
    finally:
        store.end_session(sess_id)
        store.close()


@app.command()
def ui(
    port: int = typer.Option(7777, "--port", help="Port to bind on 127.0.0.1."),
    no_open: bool = typer.Option(False, "--no-open", help="Do not open browser automatically."),
) -> None:
    """Start the Blackbox localhost dashboard."""
    import webbrowser

    import uvicorn

    from bbx.server.app import create_app

    url = f"http://127.0.0.1:{port}"
    typer.echo(f"Blackbox dashboard running at {url}")
    if not no_open:
        webbrowser.open(url)
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")


@app.command()
def stats(
    kind: str = typer.Argument("flaky", help="Analytics kind: flaky | slow | errors."),
    days: int = typer.Option(14, "--days", help="Lookback window in days."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Show test and error analytics."""
    from bbx.analysis.stats import compute_flaky_tests, compute_slow_tests

    store = Store()
    try:
        rows = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM test_results ORDER BY run_id ASC"
            ).fetchall()
        ]
    finally:
        store.close()

    if kind == "flaky":
        res = compute_flaky_tests(rows)
    elif kind == "slow":
        res = compute_slow_tests(rows)
    else:
        res = []

    if json_out:
        typer.echo(json.dumps(res))
    else:
        if not res:
            typer.echo(f"No {kind} items found (or insufficient data).")
        for item in res:
            typer.echo(json.dumps(item))


@app.command()
def ports(
    kill_port: int | None = typer.Option(None, "--kill", help="Send SIGTERM/SIGKILL to process on PORT."),
    yes: bool = typer.Option(False, "--yes", help="Skip confirmation when killing."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """List listening ports or kill a port's owner."""
    import os
    import signal as sig

    rows = run_bash_collector("collect/ports.sh")
    if kill_port is not None:
        matches = [r for r in rows if int(r.get("port", -1)) == kill_port]
        if not matches:
            typer.echo(f"No listener found on port {kill_port}.", err=True)
            raise typer.Exit(code=1)
        pid = int(matches[0]["pid"])
        if not yes and not typer.confirm(f"Kill PID {pid} ({matches[0].get('proc')}) on port {kill_port}?"):
            raise typer.Exit(code=0)
        os.kill(pid, sig.SIGTERM)
        typer.echo(f"Sent SIGTERM to PID {pid} on port {kill_port}.")
        return

    if json_out:
        typer.echo(json.dumps(rows))
    else:
        for r in rows:
            typer.echo(f":{r['port']:<6} PID {r['pid']:<7} {r['proc']}")


@app.command()
def net(
    run_id: int | None = typer.Option(None, "--run", help="Filter by run ID."),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Show recorded outbound network events."""
    store = Store()
    try:
        rows = store.get_net_events(run_id=run_id)
    finally:
        store.close()
    if json_out:
        typer.echo(json.dumps(rows))
    else:
        if not rows:
            typer.echo("No network events recorded.")
        for r in rows:
            typer.echo(f"{r['proc']} -> {r['remote']} ({r['state']})")


@app.command()
def doctor(
    json_out: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """Run environment health checks."""
    rows = run_bash_collector("doctor/checks.sh")
    if json_out:
        typer.echo(json.dumps(rows))
    else:
        for r in rows:
            typer.echo(f"[{r['status'].upper()}] {r['check']}: {r['detail']}")
            if r.get("fix_hint"):
                typer.echo(f"       hint: {r['fix_hint']}")


@app.command()
def guard(
    action: str = typer.Argument("scan", help="install | uninstall | scan"),
) -> None:
    """Secret-scanning pre-commit hook and ad hoc scanner."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    res = subprocess.run(["bash", str(SCRIPTS_DIR / "tools" / "guard.sh"), action], check=False)
    raise typer.Exit(code=res.returncode)


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def bisect(
    ctx: typer.Context,
    good: str = typer.Option(..., "--good", help="Known good git revision."),
    bad: str = typer.Option("HEAD", "--bad", help="Known bad git revision."),
) -> None:
    """Run automated git bisect in a temporary worktree."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    cmd = list(ctx.args)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        typer.echo("Usage: bb bisect --good REV --bad REV -- <cmd...>", err=True)
        raise typer.Exit(code=2)
    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "bisect.sh"), good, bad, *cmd], check=False
    )
    raise typer.Exit(code=res.returncode)


@app.command()
def replay(
    run_id: int = typer.Argument(..., help="Run ID to replay."),
) -> None:
    """Reproduce a recorded run in a temporary worktree."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    store = Store()
    try:
        run_row = store.get_run(run_id)
    finally:
        store.close()
    if not run_row:
        typer.echo("Run not found.", err=True)
        raise typer.Exit(code=1)
    head = run_row.get("git_head")
    if not head:
        typer.echo("Run has no recorded git_head.", err=True)
        raise typer.Exit(code=1)
    cmd = json.loads(run_row["command"])
    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "replay.sh"), str(head), *cmd], check=False
    )
    raise typer.Exit(code=res.returncode)


plugins_app = typer.Typer(help="Manage Blackbox plugins.")
app.add_typer(plugins_app, name="plugins")


@plugins_app.command("list")
def plugins_list(json_out: bool = typer.Option(False, "--json", help="Output as JSON.")) -> None:
    """List discovered plugins."""
    from bbx.plugins.runner import discover_plugins

    specs = discover_plugins(Path.cwd())
    data = [
        {"name": s.name, "mode": s.mode, "enabled": s.enabled, "path": str(s.path)}
        for s in specs
    ]
    if json_out:
        typer.echo(json.dumps(data))
    else:
        if not data:
            typer.echo("No plugins found in ~/.bb/plugins/ or .bb/plugins/.")
        for d in data:
            typer.echo(f"{d['name']:<20} mode={d['mode']} enabled={d['enabled']}")


@plugins_app.command("test")
def plugins_test(name: str = typer.Argument(..., help="Plugin filename to test.")) -> None:
    """Run a plugin once and validate its JSON-lines output."""
    from bbx.plugins.runner import discover_plugins, run_plugin_oneshot

    specs = [s for s in discover_plugins(Path.cwd()) if s.name == name]
    if not specs:
        typer.echo(f"Plugin not found: {name}", err=True)
        raise typer.Exit(code=1)
    events, errors, malformed = run_plugin_oneshot(specs[0], project_root=Path.cwd())
    typer.echo(f"events={len(events)} malformed={malformed} stderr_lines={len(errors)}")
    for ev in events:
        typer.echo(f"  {json.dumps(ev)}")
    if malformed > 0:
        raise typer.Exit(code=1)


@app.command()
def daemon(
    action: str = typer.Argument("status", help="install | uninstall | status"),
) -> None:
    """Manage optional background sampler daemon."""
    from bbx.collectors.snapshot import SCRIPTS_DIR

    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "tools" / "install_launchd.sh"), action], check=False
    )
    raise typer.Exit(code=res.returncode)


@app.command("export")
def export_run(
    run_id: int = typer.Argument(..., help="Run ID to export."),
    out: Path = typer.Option(Path("run.bbpack"), "--out", help="Output .bbpack zip file."),
) -> None:
    """Export a run bundle as a shareable zip."""
    import zipfile

    store = Store()
    try:
        run_row = store.get_run(run_id)
        if not run_row:
            typer.echo("Run not found.", err=True)
            raise typer.Exit(code=1)
        events = store.get_events(run_id, limit=50000)
        anomalies = store.get_anomalies(run_id)
    finally:
        store.close()

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("run.json", json.dumps(run_row, indent=2))
        zf.writestr("events.json", json.dumps(events, indent=2))
        zf.writestr("anomalies.json", json.dumps(anomalies, indent=2))
    typer.echo(f"Exported run #{run_id} to {out}")


@app.command("import")
def import_run(
    pack_file: Path = typer.Argument(..., help="Path to .bbpack zip file."),
) -> None:
    """Import a .bbpack run bundle."""
    import zipfile

    if not pack_file.exists():
        typer.echo(f"File not found: {pack_file}", err=True)
        raise typer.Exit(code=1)
    with zipfile.ZipFile(pack_file, "r") as zf:
        run_row = json.loads(zf.read("run.json"))
        events = json.loads(zf.read("events.json"))
    store = Store()
    try:
        new_id = store.create_run(
            project_root=run_row["project_root"],
            name=run_row["name"],
            command=json.loads(run_row["command"]),
            cwd=run_row["cwd"],
            kind=run_row.get("kind", "run"),
        )
        for ev in events:
            ev["run_id"] = new_id
        store.insert_events(events)
        store.finish_run(
            new_id,
            exit_code=run_row.get("exit_code"),
            signal_num=run_row.get("signal"),
            status=run_row.get("status", "failed"),
        )
    finally:
        store.close()
    typer.echo(f"Imported run as #{new_id}")


if __name__ == "__main__":
    app()
