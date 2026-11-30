"""The backend's HTTP side (FastAPI; the interactive page is at /docs) and the dashboard.

  GET  /api/state     the twin's state now: residents, the model's estimates, data quality
  GET  /api/status    is the service up, is it connected, how many messages it has read
  GET  /api/limits    every limit the rules use, and where each comes from
  WS   /ws            pushes the state whenever it changes (at most service.ws_pushes_per_s a second)
  GET  /              the dashboard (frontend/), times shown in Europe/Madrid
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from backend.service import TwinService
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

    @app.websocket("/ws")
    async def ws(socket: WebSocket) -> None:
        await socket.accept()
        seen = -1
        try:
            while True:
                if service.version != seen:
                    seen = service.version
                    await socket.send_json({"type": "state", "state": views.state(service.state)})
                await asyncio.sleep(1.0 / pushes_per_s)
        except (WebSocketDisconnect, RuntimeError):
            return

    if frontend.exists():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app
