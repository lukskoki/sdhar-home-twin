"""The backend's HTTP side (FastAPI; the interactive page is at /docs) and the dashboard.

  GET  /api/state     the twin's state now: residents, the model's estimates, data quality
  GET  /api/status    is the service up, is it connected, how many messages it has read
  GET  /api/limits    every limit the rules use, and where each comes from
  GET  /api/alerts    the active alerts, or the history (?status=resolved|closed|active, ?limit=)
  GET  /api/metrics   the stored daily care metrics (?user=, ?start=, ?end= as YYYY-MM-DD), and this
                      run's days so far (`live`, which the coverage guard may not have stored)
  GET  /api/validation        EVALUATION ONLY (uses the dataset's labels): per stored day the accuracy of
                              the estimates and the care metrics from labels vs from the model, and the
                              confusion matrix (backend/validation.py)
  GET  /api/validation/span   the accuracy over any UTC span of one run (?run_id=&user=&start=&end=)
  WS   /ws            pushes the state whenever it changes (at most service.ws_pushes_per_s a second)
  GET  /              the dashboard (frontend/), times shown in Europe/Madrid
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from backend import validation
from backend.service import TwinService
from backend.store import daily_rows, parse_ts, recent_alerts
from backend.twin import views

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def create_app(service: TwinService, pushes_per_s: float = 2.0, frontend: Path = FRONTEND) -> FastAPI:
    app = FastAPI(title="SDHAR-HOME twin backend", description=__doc__)

    @app.get("/api/state", summary="The twin's state now")
    def state() -> dict:
        return views.state(service.state)

    @app.get("/api/status", summary="Is the service up, and what has it done")
    def status() -> dict:
        return {"status": "ok", **service.status()}

    @app.get("/api/limits", summary="Every limit the rules use, and where it comes from")
    def limits() -> dict:
        return asdict(service.limits)

    @app.get("/api/alerts", summary="Active alerts now, or the stored history")
    def alerts(status: str | None = None, limit: int = 50) -> dict:
        if status is None:
            return {"active": views.active_alerts(service.state), "recent": list(service.recent)}
        return {"alerts": recent_alerts(service.store.path, limit=limit, status=status)}

    @app.get("/api/metrics", summary="Daily care metrics per resident and local date")
    def metrics(user: str | None = None, start: str | None = None, end: str | None = None) -> dict:
        live = [r for (u, d), r in sorted(service.live.items(), key=lambda kv: (kv[0][1], kv[0][0]))
                if (user is None or u == user) and (start is None or d >= start) and (end is None or d <= end)]
        return {"tz": "Europe/Madrid", "run_id": service.state.run_id, "version": service.metrics_version,
                "days": daily_rows(service.store.path, user, start, end), "live": live}

    @app.get("/api/validation", summary="EVALUATION ONLY: the twin against the dataset's labels, per stored day")
    def validation_report(user: str | None = None) -> dict:
        return validation.report(service.store.path, service.rules, service.limits.routines, user)

    @app.get("/api/validation/span", summary="EVALUATION ONLY: accuracy over a UTC span of one run")
    def validation_span(run_id: int, user: str, start: str, end: str) -> dict:
        try:
            t0, t1 = (parse_ts(validation.normal_ts(s)) for s in (start, end))
        except ValueError as exc:
            raise HTTPException(400, f"start and end must be UTC times like 2022-06-10T00:00:00Z ({exc})")
        return validation.span(service.store.path, run_id, user, t0, t1)

    @app.websocket("/ws")
    async def ws(socket: WebSocket) -> None:
        await socket.accept()
        seen = -1
        try:
            while True:
                if service.version != seen:
                    seen = service.version
                    await socket.send_json({"type": "state", "state": views.state(service.state),
                                            "recent_alerts": list(service.recent),
                                            "metrics_version": service.metrics_version})
                await asyncio.sleep(1.0 / pushes_per_s)
        except (WebSocketDisconnect, RuntimeError):
            return

    @app.middleware("http")
    async def revalidate(request, call_next):
        # the page's files: the browser asks again each time (a cheap 304 via the ETag), so a rebuilt
        # backend never runs with yesterday's app.js or style.css from the cache
        response = await call_next(request)
        if not request.url.path.startswith("/api"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    if frontend.exists():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app
