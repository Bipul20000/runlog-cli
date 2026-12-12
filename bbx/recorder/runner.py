"""Command recorder (`bb run`) with pty/pipe capture, batching, redaction, and sampling."""

from __future__ import annotations

import json
import os
import pty
import queue
import selectors
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import psutil

from bbx.analysis.detectors import build_incident_report, find_first_anomaly, run_phase1_detectors
from bbx.analysis.level import infer_level, is_stack_continuation
from bbx.config import load_config
from bbx.recorder.redact import Redactor
from bbx.store import Store, now_ns

MAX_MSG_BYTES = 16 * 1024
BACKPRESSURE_LIMIT = 50_000


def _find_project_root(cwd: Path) -> Path:
    cur = cwd.resolve()
    for parent in [cur, *cur.parents]:
        if (parent / ".git").exists() or (parent / "bb.toml").exists():
            return parent
    return cur


def run_command(
    cmd: list[str],
    *,
    name: str | None = None,
    session_id: int | None = None,
    tags: list[str] | None = None,
    sample_interval: float = 1.0,
    kind: str = "run",
    store: Store | None = None,
    quiet_summary: bool = False,
) -> tuple[int, int]:
    """Run `cmd` under Blackbox recording. Returns (run_id, exit_code)."""
    if not cmd:
        raise ValueError("Command cannot be empty")

    cwd = Path.cwd()
    project_root = _find_project_root(cwd)
    cfg = load_config(project_root)
    redactor = Redactor(extra_patterns=cfg.extra_redact_patterns, enabled=cfg.redact_enabled)
    proc_name = name or Path(cmd[0]).name

    own_store = store is None
    if store is None:
        store = Store()

    run_id = store.create_run(
        project_root=str(project_root),
        name=proc_name,
        command=cmd,
        cwd=str(cwd),
        session_id=session_id,
        kind=kind,
        tags=tags,
    )

    ev_queue: queue.Queue[dict[str, Any] | None] = queue.Queue()
    seq_counter = 0
    seq_lock = threading.Lock()
    stop_event = threading.Event()

    def next_seq() -> int:
        nonlocal seq_counter
        with seq_lock:
            seq_counter += 1
            return seq_counter

    def writer_loop() -> None:
        batch: list[dict[str, Any]] = []
        last_flush = time.monotonic()
        dropped = 0
        while True:
            timeout = max(0.01, 0.1 - (time.monotonic() - last_flush))
            try:
                item = ev_queue.get(timeout=timeout)
            except queue.Empty:
                item = None

            if item is None:
                if batch:
                    store.insert_events(batch)
                    batch.clear()
                    last_flush = time.monotonic()
                if stop_event.is_set() and ev_queue.empty():
                    break
                continue

            if ev_queue.qsize() > BACKPRESSURE_LIMIT and item.get("level") == "debug":
                dropped += 1
                continue

            batch.append(item)
            if len(batch) >= 200 or (time.monotonic() - last_flush) >= 0.1:
                if dropped > 0:
                    batch.append(
                        {
                            "run_id": run_id,
                            "session_id": session_id,
                            "seq": next_seq(),
                            "capture_ns": now_ns(),
                            "source_ns": None,
                            "ts_ns": now_ns(),
                            "source": "blackbox",
                            "stream": "system",
                            "level": "warn",
                            "message": f"recorder_dropped {dropped} debug events",
                            "fields": json.dumps({"dropped": dropped}),
                        }
                    )
                    dropped = 0
                store.insert_events(batch)
                batch.clear()
                last_flush = time.monotonic()

    writer_thread = threading.Thread(target=writer_loop, daemon=True)
    writer_thread.start()

    def enqueue_line(raw_line: str, stream_name: str) -> None:
        capture_ts = now_ns()
        line = raw_line.rstrip("\r\n")
        redacted = redactor.redact(line)
        truncated = False
        if len(redacted.encode("utf-8", errors="replace")) > MAX_MSG_BYTES:
            redacted = redacted.encode("utf-8", errors="replace")[:MAX_MSG_BYTES].decode(
                "utf-8", errors="ignore"
            )
            truncated = True
        level, fields = infer_level(redacted, stream=stream_name)
        if truncated:
            fields["truncated"] = True
        ev_queue.put(
            {
                "run_id": run_id,
                "session_id": session_id,
                "seq": next_seq(),
                "capture_ns": capture_ts,
                "source_ns": None,
                "ts_ns": capture_ts,
                "source": proc_name,
                "stream": stream_name,
                "level": level,
                "message": redacted,
                "fields": json.dumps(fields),
            }
        )

    use_pty = sys.stdout.isatty()
    proc: subprocess.Popen[bytes]
    master_fd: int | None = None

    try:
        sys.stdin.fileno()
        stdin_arg: Any = sys.stdin
    except (AttributeError, OSError, ValueError):
        stdin_arg = subprocess.DEVNULL

    if use_pty:
        master_fd, slave_fd = pty.openpty()
        proc = subprocess.Popen(
            cmd,
            stdin=stdin_arg,
            stdout=slave_fd,
            stderr=slave_fd,
            close_fds=True,
        )
        os.close(slave_fd)
    else:
        proc = subprocess.Popen(
            cmd,
            stdin=stdin_arg,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )

    # Forward signals to child
    old_handlers: dict[int, Any] = {}

    def _forward_sig(signum: int, _frame: Any) -> None:
        if proc.poll() is None:
            proc.send_signal(signum)

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        try:
            old_handlers[sig] = signal.signal(sig, _forward_sig)
        except (ValueError, OSError):
            pass

    # Resource sampler thread
    sampler_stop = threading.Event()

    def sampler_loop() -> None:
        try:
            ps_proc = psutil.Process(proc.pid)
            ps_proc.cpu_percent(interval=None)
        except psutil.Error:
            return
        while not sampler_stop.is_set():
            if sampler_stop.wait(sample_interval):
                break
            try:
                if not ps_proc.is_running():
                    break
                cpu = ps_proc.cpu_percent(interval=None)
                mem = ps_proc.memory_info()
                threads = ps_proc.num_threads()
                try:
                    fds = ps_proc.num_fds()
                except (psutil.Error, AttributeError):
                    fds = 0
                store.insert_resource_sample(
                    run_id=run_id,
                    ts_ns=now_ns(),
                    pid=proc.pid,
                    cpu_pct=float(cpu),
                    rss_bytes=int(mem.rss),
                    threads=int(threads),
                    open_fds=int(fds),
                )
            except psutil.Error:
                break

    sampler_thread = threading.Thread(target=sampler_loop, daemon=True)
    sampler_thread.start()

    # Stream reading loop
    try:
        if use_pty and master_fd is not None:
            buf = b""
            while True:
                try:
                    chunk = os.read(master_fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
                buf += chunk
                while b"\n" in buf:
                    line_b, buf = buf.split(b"\n", 1)
                    enqueue_line(line_b.decode("utf-8", errors="replace"), "stdout")
            if buf:
                enqueue_line(buf.decode("utf-8", errors="replace"), "stdout")
            os.close(master_fd)
        else:
            sel = selectors.DefaultSelector()
            buffers: dict[int, tuple[bytes, str, Any]] = {}
            if proc.stdout is not None:
                fd_out = proc.stdout.fileno()
                sel.register(fd_out, selectors.EVENT_READ, "stdout")
                buffers[fd_out] = (b"", "stdout", sys.stdout.buffer)
            if proc.stderr is not None:
                fd_err = proc.stderr.fileno()
                sel.register(fd_err, selectors.EVENT_READ, "stderr")
                buffers[fd_err] = (b"", "stderr", sys.stderr.buffer)

            while sel.get_map():
                for key, _ in sel.select():
                    fd = key.fd
                    stream_name = str(key.data)
                    chunk = os.read(fd, 4096)
                    if not chunk:
                        rem, sname, _ = buffers[fd]
                        if rem:
                            enqueue_line(rem.decode("utf-8", errors="replace"), sname)
                        sel.unregister(fd)
                        continue
                    rem, sname, out_buf = buffers[fd]
                    out_buf.write(chunk)
                    out_buf.flush()
                    rem += chunk
                    while b"\n" in rem:
                        line_b, rem = rem.split(b"\n", 1)
                        enqueue_line(line_b.decode("utf-8", errors="replace"), sname)
                    buffers[fd] = (rem, sname, out_buf)
            sel.close()
    finally:
        for sig, handler in old_handlers.items():
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):
                pass

    rc = proc.wait()
    sampler_stop.set()
    sampler_thread.join(timeout=1.0)
    stop_event.set()
    ev_queue.put(None)
    writer_thread.join(timeout=5.0)

    sig_num: int | None = None
    if rc < 0:
        sig_num = -rc
        exit_code = 128 + sig_num
        status = "killed" if sig_num in (signal.SIGKILL, signal.SIGTERM) else "crashed"
    elif rc == 0:
        exit_code = 0
        status = "passed"
    else:
        exit_code = rc
        status = "failed"

    store.finish_run(run_id, exit_code=exit_code, signal_num=sig_num, status=status)

    if status != "passed":
        run_row = store.get_run(run_id)
        events = store.get_events(run_id, limit=5000)
        if run_row:
            anomalies = run_phase1_detectors(
                run_row,
                events,
                error_burst_count=cfg.analysis.error_burst_count,
                error_burst_window_s=cfg.analysis.error_burst_window_s,
            )
            anomaly_dicts: list[dict[str, Any]] = []
            for a in anomalies:
                aid = store.insert_anomaly(
                    run_id=run_id,
                    session_id=session_id,
                    detector=a.detector,
                    severity=a.severity,
                    ts_ns=a.ts_ns,
                    source=a.source,
                    summary=a.summary,
                    evidence=a.evidence,
                    confidence=a.confidence,
                )
                anomaly_dicts.append(
                    {
                        "id": aid,
                        "detector": a.detector,
                        "severity": a.severity,
                        "ts_ns": a.ts_ns,
                        "source": a.source,
                        "summary": a.summary,
                        "evidence": a.evidence,
                        "confidence": a.confidence,
                    }
                )
            first, _ = find_first_anomaly(anomaly_dicts)
            report_md, report_json = build_incident_report(run_row, events, anomaly_dicts)
            store.insert_incident(
                run_id=run_id,
                session_id=session_id,
                first_anomaly_id=first["id"] if first else None,
                report_md=report_md,
                report_json=report_json,
            )
            if not quiet_summary:
                first_msg = first["summary"] if first else f"exit {exit_code}"
                sys.stderr.write(
                    f"bb: run #{run_id} {status.upper()} (exit {exit_code}) -> "
                    f"first anomaly: {first_msg}. Run: bb report {run_id}\n"
                )
                sys.stderr.flush()

    if own_store:
        store.close()
    return run_id, exit_code
