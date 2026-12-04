"""The backend's HTTP side (FastAPI; the interactive page is at /docs) and the dashboard.

  GET  /api/state     the twin's state now: residents, the model's estimates, data quality
  GET  /api/status    is the service up, is it connected, how many messages it has read
  GET  /api/limits    every limit the rules use, and where each comes from
  GET  /api/alerts    the active alerts, or the history (?status=resolved|closed|active, ?limit=)
  GET  /api/alerts/history   every alert of the stored days, newest first, with its local date, a label
                      ("breakfast not confirmed") and its outcome (?user=, ?from=, ?to=)
  GET  /api/metrics   the stored daily care metrics (?user=, ?from=, ?to= as inclusive local dates
                      YYYY-MM-DD; ?start=/?end= still work), and this run's days so far (`live`, which
                      the coverage guard may not have stored)
  GET  /api/day       one local day minute by minute for the dashboard's timeline (?date=YYYY-MM-DD,
                      default the live day): per resident the model's estimate and where they were as
                      segments (backend/twin/timeline.py), and the alerts of that day. The live day
                      comes from the current run, up to now; another day from the run its stored
                      metrics come from (else the newest run that recorded it). ?detail=1 adds per
                      resident the room, heart rate and step count minute by minute (twin/detail.py)
  GET  /api/validation        EVALUATION ONLY (uses the dataset's labels): per stored day the accuracy of
                              the estimates and the care metrics from labels vs from the model, and the
                              confusion matrix (backend/validation.py)
  GET  /api/validation/span   the accuracy over any UTC span of one run (?run_id=&user=&start=&end=)
  GET  /api/sos       PROPOSED, not a working integration: how the twin would take part as one constituent
                      system of a care system of systems (backend/sos.py), with its live rules and model
                      versions and example messages from its real outputs
  GET  /api/sos/view  the same document as an HTML page (pretty-printed, collapsible, works offline)
  WS   /ws            pushes the state whenever it changes (at most service.ws_pushes_per_s a second)
  GET  /              the care portal (frontend/app/, docs/frontend-app.md), times in Europe/Madrid;
                      /app/... (its old address) redirects there
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from backend import sos as sos_doc, validation
from backend.rules import rules_version
from backend.service import TwinService
from backend.store import (alert_history, daily_rows, day_alerts, latest_run_with, ledger_rows, parse_ts,
                           recent_alerts)
from backend.twin import detail as day_detail, timeline, views
from backend.twin.metrics import day_span

# the care portal is the only page served; the first dashboard (frontend/index.html) is not served any more
FRONTEND = Path(__file__).resolve().parents[1] / "frontend" / "app"


def local_date_range(from_: str | None, to: str | None, start: str | None, end: str | None) -> tuple:
    """?from=&to= (inclusive local dates, YYYY-MM-DD), or their older names ?start=&end=. A date that is
    not YYYY-MM-DD, both names for one bound, or from after to is a 400, never a silent whole list."""
    out = []
    for new, old, name in ((from_, start, "from"), (to, end, "to")):
        if new is not None and old is not None:
            raise HTTPException(400, f"give either ?{name}= or its older name, not both")
        v = new if new is not None else old
        if v is not None:
            try:
                v = date.fromisoformat(v).isoformat()
            except ValueError:
                raise HTTPException(400, f"?{name}= must be a local date like 2022-06-12, not {v!r}")
        out.append(v)
    if out[0] and out[1] and out[0] > out[1]:
        raise HTTPException(400, f"?from={out[0]} is after ?to={out[1]}")
    return tuple(out)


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
    def metrics(user: str | None = None, from_: str | None = Query(None, alias="from"),
                to: str | None = None, start: str | None = None, end: str | None = None) -> dict:
        start, end = local_date_range(from_, to, start, end)
        live = [r for (u, d), r in sorted(service.live.items(), key=lambda kv: (kv[0][1], kv[0][0]))
                if (user is None or u == user) and (start is None or d >= start) and (end is None or d <= end)]
        days = daily_rows(service.store.path, user, start, end)
        # each day carries the alerts raised for that resident and day (from the same run as its metrics)
        by_day: dict = {}
        for a in alert_history(service.store.path, user, start, end):
            if a["user"]:
                by_day.setdefault((a["user"], a["date"]), []).append(a)
        days = [{**d, "alerts": by_day.get((d["user"], d["date"]), [])} for d in days]
        return {"tz": "Europe/Madrid", "run_id": service.state.run_id, "changes": service.metrics_changes,
                "metrics_version": service.metrics_version,
                "alerts_changes": service.alerts_changes, "days": days, "live": live}

    @app.get("/api/alerts/history", summary="Every alert of the stored days, newest first")
    def alerts_history(user: str | None = None, from_: str | None = Query(None, alias="from"),
                       to: str | None = None) -> dict:
        start, end = local_date_range(from_, to, None, None)
        return {"tz": "Europe/Madrid", "changes": service.alerts_changes,
                "alerts": alert_history(service.store.path, user, start, end)}

    @app.get("/api/day", summary="One local day minute by minute, for the timeline")
    def day(date_: str | None = Query(None, alias="date"), detail: bool = False) -> dict:
        h = service.state
        live_date = views.local_dt(h.now).date() if h.now is not None else None
        if date_ is not None:
            try:
                d = date.fromisoformat(date_)
            except ValueError:
                raise HTTPException(400, f"?date= must be a local date like 2022-06-14, not {date_!r}")
        elif live_date is not None:
            d = live_date
        else:
            stored = daily_rows(service.store.path)
            if not stored:
                raise HTTPException(404, "no day recorded yet")
            d = date.fromisoformat(stored[-1]["date"])
        d0, d1 = day_span(d)
        live = d == live_date
        stored = {r["user"]: r for r in daily_rows(service.store.path, None, d.isoformat(), d.isoformat())}
        residents = []
        for user in sorted(set(h.residents) | set(stored)):
            if live:
                run, source = h.run_id, "live"
            elif user in stored:
                run, source = stored[user]["run_id"], "stored"
            else:
                run, source = latest_run_with(service.store.path, user, d0, d1), "recorded"
            rows = ledger_rows(service.store.path, run, user, d0, d1) if run else []
            until = h.now if live else None
            residents.append({"user": user, "run_id": run, "source": source,
                              **timeline.day(rows, d0, d1, until=until),
                              **(day_detail.day_detail(rows, d0, d1, until=until) if detail else {})})
        alerts = day_alerts(service.store.path, {r["run_id"] for r in residents}, d.isoformat())
        return {"tz": "Europe/Madrid", "date": d.isoformat(), "start": views.iso(d0), "end": views.iso(d1),
                "live": live, "now": views.iso(h.now) if live else None,
                "run_start": views.iso(h.run_start) if live else None,
                "residents": residents, "alerts": alerts}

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

    # the rule code and settings are fixed while the process runs: one version for its lifetime
    running_rules = rules_version()

    def sos_document() -> dict:
        routes = [f"{m} {r.path}" for r in app.routes if getattr(r, "path", "").startswith("/api")
                  for m in sorted(getattr(r, "methods", None) or []) if m != "HEAD"]
        return sos_doc.describe(views.state(service.state), running_rules, routes + ["WS /ws"],
                                recent=list(service.recent), history=alert_history(service.store.path),
                                days=daily_rows(service.store.path), prefix=service.topics.prefix)

    @app.get("/api/sos", summary="PROPOSED: the twin as one constituent of a care system of systems")
    def sos() -> dict:
        return sos_document()

    @app.get("/api/sos/view", summary="PROPOSED: the system-of-systems document as an HTML page",
             response_class=HTMLResponse)
    def sos_view() -> HTMLResponse:
        return HTMLResponse(sos_doc.view_html(sos_document()))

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
                                            "metrics_changes": service.metrics_changes,
                                            "alerts_changes": service.alerts_changes})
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

    # the portal's old address: a bookmark of /app/ (its #/... route is kept by the browser) opens the portal at /
    @app.get("/app", include_in_schema=False)
    @app.get("/app/{rest:path}", include_in_schema=False)
    def old_portal_address(rest: str = "") -> RedirectResponse:
        return RedirectResponse(f"/{rest}", status_code=301)

    if frontend.exists():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app
