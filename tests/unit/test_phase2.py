"""Unit tests for Phase 2: timestamps, snapshots, and diff engine."""

from __future__ import annotations

import os
from pathlib import Path

from bbx.analysis.diff import diff_snapshots
from bbx.analysis.timestamps import parse_source_timestamp_ns
from bbx.collectors.snapshot import collect_snapshot


def test_timestamp_normalization() -> None:
    cap_ns = 1_700_000_000_000_000_000
    # 10 hours off -> ignored
    assert parse_source_timestamp_ns("2020-01-01T00:00:00Z hello", cap_ns) is None
    # Within 5s -> accepted
    from datetime import datetime, timezone

    iso = datetime.fromtimestamp(cap_ns / 1_000_000_000, tz=timezone.utc).isoformat()
    parsed = parse_source_timestamp_ns(f"{iso} hello", cap_ns)
    assert parsed is not None
    assert abs(parsed - cap_ns) <= 1_000_000


def test_snapshot_redacts_env_values(tmp_path: Path, monkeypatch: object) -> None:
    monkeypatch.setenv("BB_HOME", str(tmp_path / ".bb"))  # type: ignore[attr-defined]
    monkeypatch.setenv("MY_SUPER_SECRET", "s3cr3t_value_xyz")  # type: ignore[attr-defined]
    snap = collect_snapshot(tmp_path)
    raw = str(snap)
    assert "s3cr3t_value_xyz" not in raw
    assert "MY_SUPER_SECRET" in snap["env"]["names"]
    assert "MY_SUPER_SECRET" in snap["env"]["value_hashes"]


def test_diff_snapshots_risk_ranking() -> None:
    green = {
        "env": {"value_hashes": {"DATABASE_URL": "aaa", "PORT": "111"}},
        "lockfiles": {"package-lock.json": "h1"},
        "files": {},
        "ports": [{"port": 5432}],
        "git": {"head": "1111111111"},
        "system": {"disk_free_gb": 50},
    }
    red = {
        "env": {"value_hashes": {"PORT": "111"}},
        "lockfiles": {"package-lock.json": "h2"},
        "files": {},
        "ports": [],
        "git": {"head": "2222222222"},
        "system": {"disk_free_gb": 49},
    }
    changes = diff_snapshots(green, red)
    risks = [c["risk"] for c in changes]
    assert risks[0] == "high"
    assert any("DATABASE_URL" in c["detail"] for c in changes)
    assert any("5432" in c["detail"] for c in changes)
    assert any("package-lock.json" in c["detail"] for c in changes)
