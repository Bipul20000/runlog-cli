"""Unit tests for the SQLite store and migrations."""

from __future__ import annotations

import json
from pathlib import Path

from bbx.store import Store, apply_migrations, connect


def test_migrations_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    conn = connect(db_path)
    first = apply_migrations(conn)
    assert 1 in first
    second = apply_migrations(conn)
    assert second == []
    conn.close()


def test_store_run_and_events(tmp_path: Path) -> None:
    store = Store(tmp_path / "bb.db")
    try:
        run_id = store.create_run(
            project_root=str(tmp_path),
            name="pytest",
            command=["pytest", "-q"],
            cwd=str(tmp_path),
        )
        assert run_id > 0

        store.insert_events(
            [
                {
                    "run_id": run_id,
                    "session_id": None,
                    "seq": 1,
                    "capture_ns": 1000,
                    "source_ns": None,
                    "ts_ns": 1000,
                    "source": "pytest",
                    "stream": "stdout",
                    "level": "info",
                    "message": "hello world",
                    "fields": json.dumps({}),
                }
            ]
        )
        events = store.get_events(run_id)
        assert len(events) == 1
        assert events[0]["message"] == "hello world"

        store.finish_run(run_id, exit_code=0, signal_num=None, status="passed")
        run = store.get_run(run_id)
        assert run is not None
        assert run["status"] == "passed"
        assert run["exit_code"] == 0
    finally:
        store.close()
