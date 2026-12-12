"""Unit and integration tests for Phase 1 (recorder, redaction, detectors)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from bbx.analysis.detectors import build_incident_report, run_phase1_detectors
from bbx.analysis.level import infer_level
from bbx.recorder.redact import redact_line
from bbx.recorder.runner import run_command
from bbx.store import Store


def test_redaction_patterns() -> None:
    assert "[REDACTED:aws_key]" in redact_line("AWS_ACCESS_KEY=AKIAIOSFODNN7EXAMPLE")
    assert "[REDACTED:bearer]" in redact_line("Authorization: Bearer super_secret_token_12345")
    assert "[REDACTED:password_kv]" in redact_line("password=mysecretpass")
    assert "super_secret_token_12345" not in redact_line(
        "Authorization: Bearer super_secret_token_12345"
    )


def test_level_inference() -> None:
    lvl, fields = infer_level('{"level": "error", "msg": "boom"}')
    assert lvl == "error"
    assert fields["msg"] == "boom"

    lvl2, _ = infer_level("level=warn something happened")
    assert lvl2 == "warn"

    lvl3, _ = infer_level("plain stderr message", stream="stderr")
    assert lvl3 == "warn"

    lvl4, _ = infer_level("FATAL: out of memory")
    assert lvl4 == "fatal"


def test_run_command_passthrough_and_redaction(tmp_path: Path) -> None:
    store = Store(tmp_path / "bb.db")
    try:
        run_id, code = run_command(
            [
                sys.executable,
                "-c",
                "import sys; print('hello'); print('token=ghp_12345678901234567890123456', file=sys.stderr)",
            ],
            store=store,
            quiet_summary=True,
        )
        assert code == 0
        events = store.get_events(run_id)
        assert len(events) == 2
        msgs = {e["message"] for e in events}
        assert "hello" in msgs
        err_msgs = [e["message"] for e in events if e["stream"] == "stderr"]
        assert len(err_msgs) == 1
        assert "ghp_12345678901234567890123456" not in err_msgs[0]
        assert "[REDACTED:" in err_msgs[0]
    finally:
        store.close()


def test_chaos_app_db_failure_report(tmp_path: Path) -> None:
    store = Store(tmp_path / "bb.db")
    chaos_path = Path(__file__).resolve().parents[2] / "demo" / "chaos_app" / "app.py"
    try:
        run_id, code = run_command(
            [sys.executable, str(chaos_path), "--break", "db"],
            store=store,
            quiet_summary=True,
        )
        assert code == 1
        inc = store.get_incident(run_id)
        assert inc is not None
        data = json.loads(inc["report_json"])
        assert data["first_anomaly"] is not None
        assert "5432" in data["first_anomaly"]["summary"] or "db-sim" in data["first_anomaly"]["summary"]
    finally:
        store.close()
