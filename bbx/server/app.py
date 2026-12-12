"""FastAPI application, REST API, and SSE stream (Section 13)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from bbx import __version__
from bbx.analysis.detectors import build_incident_report
from bbx.analysis.diff import diff_snapshots
from bbx.collectors.snapshot import run_bash_collector
from bbx.store import Store

STATIC_DIR = Path(__file__).resolve().parent.parent / "ui" / "static"

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "testserver"}


def create_app(db_path: Path | None = None) -> FastAPI:
    app = FastAPI(title="Blackbox API", version=__version__, docs_url="/api/docs")

    @app.middleware("http")
    async def check_host_origin(request: Request, call_next: Any) -> Any:
        host = (request.headers.get("host") or "").split(":")[0].lower()
        if host and host not in ALLOWED_HOSTS:
            return JSONResponse({"detail": "Forbidden host"}, status_code=403)
        origin = request.headers.get("origin")
        if origin:
            orig_host = origin.split("://", 1)[-1].split(":")[0].split("/")[0].lower()
            if orig_host not in ALLOWED_HOSTS:
                return JSONResponse({"detail": "Forbidden origin"}, status_code=403)
        return await call_next(request)

    def get_store() -> Store:
        return Store(db_path)

    @app.get("/api/health")
    def api_health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/runs")
    def api_runs(
        project: str | None = None,
        status: str | None = None,
        limit: int = Query(50, ge=1, le=500),
        before: int | None = None,
    ) -> list[dict[str, Any]]:
        store = get_store()
        try:
            return store.list_runs(project_root=project, status=status, limit=limit, before_id=before)
        finally:
            store.close()

    @app.get("/api/runs/{run_id}")
    def api_run_detail(run_id: int) -> dict[str, Any]:
        store = get_store()
        try:
            run = store.get_run(run_id)
            if not run:
                raise HTTPException(status_code=404, detail="Run not found")
            anomalies = store.get_anomalies(run_id)
            return {"run": run, "anomalies": anomalies}
        finally:
            store.close()

    @app.get("/api/runs/{run_id}/events")
    def api_run_events(
        run_id: int,
        source: str | None = None,
        level: str | None = None,
        after_seq: int | None = None,
        limit: int = Query(500, ge=1, le=5000),
    ) -> list[dict[str, Any]]:
        levels = [level] if level else None
        store = get_store()
        try:
            return store.get_events(run_id, source=source, levels=levels, after_seq=after_seq, limit=limit)
        finally:
            store.close()

    @app.get("/api/runs/{run_id}/report")
    def api_run_report(run_id: int) -> dict[str, Any]:
        store = get_store()
        try:
            inc = store.get_incident(run_id)
            if inc:
                return {"report_md": inc["report_md"], "report": json.loads(inc["report_json"])}
            run = store.get_run(run_id)
            if not run:
                raise HTTPException(status_code=404, detail="Run not found")
            events = store.get_events(run_id, limit=5000)
            anomalies = store.get_anomalies(run_id)
            md, js = build_incident_report(run, events, anomalies)
            return {"report_md": md, "report": json.loads(js)}
        finally:
            store.close()

    @app.get("/api/runs/{run_id}/diff")
    def api_run_diff(run_id: int, against: str = "last-green") -> dict[str, Any]:
        store = get_store()
        try:
            red_run = store.get_run(run_id)
            if not red_run:
                raise HTTPException(status_code=404, detail="Run not found")
            red_snap = store.get_snapshot(run_id, "failure") or store.get_snapshot(run_id, "start")
            if not red_snap:
                return {"changes": [], "note": "No snapshot for run"}
            green_run = (
                store.get_last_green_run(
                    project_root=red_run["project_root"],
                    name=red_run["name"],
                    command_json=red_run["command"],
                    before_started_ns=int(red_run["started_ns"]),
                )
                if against == "last-green"
                else store.get_run(int(against))
            )
            if not green_run:
                return {"changes": [], "note": "No green baseline found"}
            green_snap = store.get_snapshot(int(green_run["id"]), "start")
            if not green_snap:
                return {"changes": [], "note": "Green run has no snapshot"}
            changes = diff_snapshots(json.loads(green_snap["data"]), json.loads(red_snap["data"]))
            return {"green_run_id": green_run["id"], "changes": changes}
        finally:
            store.close()

    @app.get("/api/runs/{run_id}/resources")
    def api_run_resources(run_id: int) -> list[dict[str, Any]]:
        store = get_store()
        try:
            return store.get_resource_samples(run_id)
        finally:
            store.close()

    @app.get("/api/sessions/{session_id}/timeline")
    def api_session_timeline(session_id: int) -> list[dict[str, Any]]:
        store = get_store()
        try:
            return store.get_session_events(session_id)
        finally:
            store.close()

    @app.get("/api/ports")
    def api_ports() -> list[dict[str, Any]]:
        return run_bash_collector("collect/ports.sh")

    @app.post("/api/ports/{port}/kill")
    def api_kill_port(port: int) -> dict[str, Any]:
        import os
        import signal as sig

        rows = run_bash_collector("collect/ports.sh")
        matches = [r for r in rows if int(r.get("port", -1)) == port]
        if not matches:
            raise HTTPException(status_code=404, detail=f"No listener on port {port}")
        pid = int(matches[0]["pid"])
        os.kill(pid, sig.SIGTERM)
        return {"killed": True, "port": port, "pid": pid}

    @app.get("/api/net")
    def api_net(run_id: int | None = None) -> list[dict[str, Any]]:
        store = get_store()
        try:
            return store.get_net_events(run_id=run_id)
        finally:
            store.close()

    @app.get("/api/stream")
    async def api_stream(request: Request) -> StreamingResponse:
        async def event_gen() -> AsyncIterator[str]:
            last_id = 0
            while not await request.is_disconnected():
                store = get_store()
                try:
                    runs = store.list_runs(limit=5)
                finally:
                    store.close()
                if runs and int(runs[0]["id"]) != last_id:
                    last_id = int(runs[0]["id"])
                    yield f"event: run_update\ndata: {json.dumps(runs[0])}\n\n"
                else:
                    yield ": keepalive\n\n"
                await asyncio.sleep(1.5)

        return StreamingResponse(event_gen(), media_type="text/event-stream")

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(str(STATIC_DIR / "index.html"))

    return app
