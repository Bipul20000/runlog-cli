"""SQLite storage and migration runner for Blackbox."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from bbx.config import ensure_bb_home, get_db_path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def now_ns() -> int:
    """Return current UTC time in nanoseconds since epoch."""
    return time.time_ns()


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with WAL mode and foreign keys enabled."""
    if db_path is None:
        ensure_bb_home()
        db_path = get_db_path()
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def apply_migrations(conn: sqlite3.Connection) -> list[int]:
    """Apply pending SQL migrations idempotently. Returns applied versions."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version INTEGER PRIMARY KEY, applied_ns INTEGER NOT NULL)"
    )
    rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
    applied = {int(r["version"]) for r in rows}

    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    newly_applied: list[int] = []
    for path in migration_files:
        prefix = path.name.split("_", 1)[0]
        if not prefix.isdigit():
            continue
        version = int(prefix)
        if version in applied:
            continue
        sql = path.read_text(encoding="utf-8")
        with conn:
            conn.executescript(sql)
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, applied_ns) VALUES (?, ?)",
                (version, now_ns()),
            )
        newly_applied.append(version)
    return newly_applied


class Store:
    """High-level wrapper around the Blackbox SQLite database."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or get_db_path()
        self.conn = connect(self.db_path)
        apply_migrations(self.conn)

    def close(self) -> None:
        self.conn.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self.conn:
            yield self.conn

    # --- Sessions ---

    def create_session(
        self,
        name: str | None,
        project_root: str | None,
        started_ns: int | None = None,
    ) -> int:
        ts = started_ns or now_ns()
        with self.tx() as c:
            cur = c.execute(
                "INSERT INTO sessions (name, project_root, started_ns) VALUES (?, ?, ?)",
                (name, project_root, ts),
            )
            assert cur.lastrowid is not None
            return int(cur.lastrowid)

    def end_session(self, session_id: int, ended_ns: int | None = None) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE sessions SET ended_ns = ? WHERE id = ?",
                (ended_ns or now_ns(), session_id),
            )

    def get_session(self, session_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return dict(row) if row else None

    def get_session_by_name(self, name: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM sessions WHERE name = ? ORDER BY started_ns DESC LIMIT 1",
            (name,),
        ).fetchone()
        return dict(row) if row else None

    # --- Runs ---

    def create_run(
        self,
        *,
        project_root: str,
        name: str,
        command: list[str],
        cwd: str,
        session_id: int | None = None,
        kind: str = "run",
        git_head: str | None = None,
        git_dirty: bool | None = None,
        tags: list[str] | None = None,
        started_ns: int | None = None,
    ) -> int:
        ts = started_ns or now_ns()
        dirty_int = None if git_dirty is None else (1 if git_dirty else 0)
        with self.tx() as c:
            cur = c.execute(
                """
                INSERT INTO runs (
                    session_id, project_root, name, command, cwd, started_ns,
                    status, kind, git_head, git_dirty, tags
                ) VALUES (?, ?, ?, ?, ?, ?, 'running', ?, ?, ?, ?)
                """,
                (
                    session_id,
                    project_root,
                    name,
                    json.dumps(command),
                    cwd,
                    ts,
                    kind,
                    git_head,
                    dirty_int,
                    json.dumps(tags or []),
                ),
            )
            assert cur.lastrowid is not None
            return int(cur.lastrowid)

    def finish_run(
        self,
        run_id: int,
        *,
        exit_code: int | None,
        signal_num: int | None,
        status: str,
        ended_ns: int | None = None,
    ) -> None:
        with self.tx() as c:
            c.execute(
                """
                UPDATE runs
                SET ended_ns = ?, exit_code = ?, signal = ?, status = ?
                WHERE id = ?
                """,
                (ended_ns or now_ns(), exit_code, signal_num, status, run_id),
            )

    def get_run(self, run_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return dict(row) if row else None

    def list_runs(
        self,
        *,
        project_root: str | None = None,
        status: str | None = None,
        limit: int = 20,
        before_id: int | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if project_root is not None:
            clauses.append("project_root = ?")
            params.append(project_root)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if before_id is not None:
            clauses.append("id < ?")
            params.append(before_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        rows = self.conn.execute(
            f"SELECT * FROM runs {where} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
        return [dict(r) for r in rows]

    def get_last_run(self, status: str | None = None) -> dict[str, Any] | None:
        if status:
            row = self.conn.execute(
                "SELECT * FROM runs WHERE status = ? ORDER BY id DESC LIMIT 1", (status,)
            ).fetchone()
        else:
            row = self.conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def get_last_green_run(
        self,
        *,
        project_root: str,
        name: str,
        command_json: str,
        before_started_ns: int,
    ) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT r.* FROM runs r
            WHERE r.project_root = ?
              AND r.name = ?
              AND r.command = ?
              AND r.status = 'passed'
              AND r.started_ns < ?
              AND NOT EXISTS (
                SELECT 1 FROM anomalies a
                WHERE a.run_id = r.id AND a.severity >= 3
              )
            ORDER BY r.started_ns DESC
            LIMIT 1
            """,
            (project_root, name, command_json, before_started_ns),
        ).fetchone()
        return dict(row) if row else None

    # --- Events ---

    def insert_events(self, events: list[dict[str, Any]]) -> None:
        if not events:
            return
        with self.tx() as c:
            c.executemany(
                """
                INSERT INTO events (
                    run_id, session_id, seq, capture_ns, source_ns, ts_ns,
                    source, stream, level, message, fields
                ) VALUES (
                    :run_id, :session_id, :seq, :capture_ns, :source_ns, :ts_ns,
                    :source, :stream, :level, :message, :fields
                )
                """,
                events,
            )

    def get_events(
        self,
        run_id: int,
        *,
        source: str | None = None,
        levels: list[str] | None = None,
        after_seq: int | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        clauses = ["run_id = ?"]
        params: list[Any] = [run_id]
        if source is not None:
            clauses.append("source = ?")
            params.append(source)
        if levels:
            placeholders = ",".join("?" for _ in levels)
            clauses.append(f"level IN ({placeholders})")
            params.extend(levels)
        if after_seq is not None:
            clauses.append("seq > ?")
            params.append(after_seq)
        params.append(limit)
        rows = self.conn.execute(
            f"SELECT * FROM events WHERE {' AND '.join(clauses)} ORDER BY seq ASC LIMIT ?",
            params,
        ).fetchall()
        return [dict(r) for r in rows]

    def get_session_events(self, session_id: int, limit: int = 5000) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT * FROM events
            WHERE session_id = ?
            ORDER BY ts_ns ASC, source ASC, seq ASC
            LIMIT ?
            """,
            (session_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    # --- Anomalies ---

    def insert_anomaly(
        self,
        *,
        run_id: int | None,
        session_id: int | None,
        detector: str,
        severity: int,
        ts_ns: int,
        source: str,
        summary: str,
        evidence: dict[str, Any],
        confidence: str,
    ) -> int:
        with self.tx() as c:
            cur = c.execute(
                """
                INSERT INTO anomalies (
                    run_id, session_id, detector, severity, ts_ns,
                    source, summary, evidence, confidence
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    session_id,
                    detector,
                    severity,
                    ts_ns,
                    source,
                    summary,
                    json.dumps(evidence),
                    confidence,
                ),
            )
            assert cur.lastrowid is not None
            return int(cur.lastrowid)

    def get_anomalies(self, run_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM anomalies WHERE run_id = ? ORDER BY ts_ns ASC", (run_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def get_session_anomalies(self, session_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM anomalies WHERE session_id = ? ORDER BY ts_ns ASC", (session_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    # --- Snapshots ---

    def insert_snapshot(
        self, run_id: int, kind: str, data: dict[str, Any], ts_ns: int | None = None
    ) -> int:
        with self.tx() as c:
            cur = c.execute(
                "INSERT INTO snapshots (run_id, kind, ts_ns, data) VALUES (?, ?, ?, ?)",
                (run_id, kind, ts_ns or now_ns(), json.dumps(data)),
            )
            assert cur.lastrowid is not None
            return int(cur.lastrowid)

    def get_snapshot(self, run_id: int, kind: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM snapshots WHERE run_id = ? AND kind = ? ORDER BY id DESC LIMIT 1",
            (run_id, kind),
        ).fetchone()
        return dict(row) if row else None

    # --- Resource samples ---

    def insert_resource_sample(
        self,
        *,
        run_id: int,
        ts_ns: int,
        pid: int,
        cpu_pct: float,
        rss_bytes: int,
        threads: int,
        open_fds: int,
    ) -> None:
        with self.tx() as c:
            c.execute(
                """
                INSERT INTO resource_samples (
                    run_id, ts_ns, pid, cpu_pct, rss_bytes, threads, open_fds
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, ts_ns, pid, cpu_pct, rss_bytes, threads, open_fds),
            )

    def get_resource_samples(self, run_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM resource_samples WHERE run_id = ? ORDER BY ts_ns ASC", (run_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    # --- Health checks ---

    def insert_health_check(
        self,
        *,
        session_id: int | None,
        run_id: int | None,
        name: str,
        target: str,
        ts_ns: int,
        ok: bool,
        latency_ms: float | None,
        detail: str | None = None,
    ) -> None:
        with self.tx() as c:
            c.execute(
                """
                INSERT INTO health_checks (
                    session_id, run_id, name, target, ts_ns, ok, latency_ms, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, run_id, name, target, ts_ns, 1 if ok else 0, latency_ms, detail),
            )

    # --- Net events ---

    def insert_net_event(
        self,
        *,
        run_id: int | None,
        ts_ns: int,
        pid: int | None,
        proc: str | None,
        direction: str,
        remote: str,
        state: str,
        detail: str | None = None,
    ) -> None:
        with self.tx() as c:
            c.execute(
                """
                INSERT INTO net_events (
                    run_id, ts_ns, pid, proc, direction, remote, state, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, ts_ns, pid, proc, direction, remote, state, detail),
            )

    def get_net_events(self, run_id: int | None = None, limit: int = 500) -> list[dict[str, Any]]:
        if run_id is not None:
            rows = self.conn.execute(
                "SELECT * FROM net_events WHERE run_id = ? ORDER BY ts_ns DESC LIMIT ?",
                (run_id, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM net_events ORDER BY ts_ns DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    # --- Test results ---

    def insert_test_results(self, run_id: int, results: list[dict[str, Any]]) -> None:
        if not results:
            return
        with self.tx() as c:
            c.executemany(
                """
                INSERT INTO test_results (run_id, test_id, status, duration_ms, message)
                VALUES (:run_id, :test_id, :status, :duration_ms, :message)
                """,
                [{"run_id": run_id, **r} for r in results],
            )

    # --- Incidents ---

    def insert_incident(
        self,
        *,
        run_id: int | None,
        session_id: int | None,
        first_anomaly_id: int | None,
        report_md: str,
        report_json: str,
        created_ns: int | None = None,
    ) -> int:
        with self.tx() as c:
            cur = c.execute(
                """
                INSERT INTO incidents (
                    run_id, session_id, created_ns, first_anomaly_id, report_md, report_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    session_id,
                    created_ns or now_ns(),
                    first_anomaly_id,
                    report_md,
                    report_json,
                ),
            )
            assert cur.lastrowid is not None
            return int(cur.lastrowid)

    def get_incident(self, run_id: int) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM incidents WHERE run_id = ? ORDER BY id DESC LIMIT 1", (run_id,)
        ).fetchone()
        return dict(row) if row else None

    # --- Prune ---

    def prune_older_than(self, days: int) -> int:
        cutoff_ns = now_ns() - days * 86400 * 1_000_000_000
        with self.tx() as c:
            cur = c.execute("DELETE FROM runs WHERE started_ns < ?", (cutoff_ns,))
            return cur.rowcount
