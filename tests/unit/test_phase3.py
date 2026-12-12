"""Unit tests for Phase 3: FastAPI server, Host/Origin security, REST endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from bbx.server.app import create_app
from bbx.store import Store


def test_api_health_and_host_check(tmp_path: Path) -> None:
    db_path = tmp_path / "bb.db"
    store = Store(db_path)
    run_id = store.create_run(
        project_root=str(tmp_path), name="api", command=["python"], cwd=str(tmp_path)
    )
    store.finish_run(run_id, exit_code=1, signal_num=None, status="failed")
    store.close()

    app = create_app(db_path=db_path)
    client = TestClient(app)

    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    # Foreign Host header must be rejected
    r_bad = client.get("/api/health", headers={"Host": "evil.com"})
    assert r_bad.status_code == 403

    r_runs = client.get("/api/runs")
    assert r_runs.status_code == 200
    assert len(r_runs.json()) == 1

    r_rep = client.get(f"/api/runs/{run_id}/report")
    assert r_rep.status_code == 200
    assert "report_md" in r_rep.json()
