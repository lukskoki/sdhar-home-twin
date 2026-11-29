"""The model service's HTTP side (FastAPI; the interactive page is at /docs).

MQTT is the main way in and out (see docs/mqtt.md). The HTTP side is for checking on the
service, for a backend that would rather ask than subscribe, and for feeding it without a broker.
"""
from __future__ import annotations

import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from common.schema import EVENT_COLUMNS, USERS
from ml.schema import ACTIVITIES, UNKNOWN
from ml.service.core import ActivityService, event_row, utc

MAX_PREDICT_MINUTES = 2 * 24 * 60


class Event(BaseModel):
    ts: str | float = Field(description="UTC time: ISO 8601 text, or seconds since 1970")
    sensor_id: str = Field(description="ambient sensor id (c1, m3, p1, ...) or the resident for BLE and wristband")
    sensor_type: str = Field(description="contact, movement, vibration, power, temperature, humidity, "
                                         "illuminance, presence (BLE room), bpm or steps")
    room: str | None = Field(None, description="the BLE room for presence events")
    value: float | None = Field(None, description="the reading (door 0 = open, power in W, BLE distance, ...)")
    state: str | None = None


class Clock(BaseModel):
    now: str | float = Field(description="the replay's simulated time (UTC)")


class PredictRequest(BaseModel):
    events: list[Event] = Field(description="events from at least 240 min before the first minute")
    minutes: list[str | float] = Field(description="the minutes to estimate, in order")


def _rows(events: list[Event]) -> list[tuple]:
    try:
        return [event_row(e.ts, e.sensor_id, e.sensor_type, e.room, e.value, e.state) for e in events]
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, f"bad event: {exc}") from exc


def create_app(service: ActivityService, bridge=None) -> FastAPI:
    model = service.model
    app = FastAPI(title="SDHAR-HOME activity model", version=model.version, description=__doc__)

    @app.get("/health", summary="Is the service up, and what has it done")
    def health() -> dict:
        return {"status": "ok", **service.status(), "mqtt": bridge.status() if bridge is not None else None}

    @app.get("/model", summary="What the model is, how it was trained and how well it did")
    def model_card() -> dict:
        m = model.meta
        return {"version": model.version, "kind": m["kind"], "features": len(model.features),
                "trained_on_days": m.get("trained_on_days"), "tuned_on_days": m.get("tuned_on_days"),
                "activities": ACTIVITIES, "unknown": UNKNOWN, "unknown_below": model.tau,
                "residents": USERS, "hmm_filter": model.use_filter,
                "validation_scores": m.get("validation", {}).get("scores")}

    @app.get("/activity", summary="The newest estimate of every resident")
    def activity() -> dict:
        return {"clock": service.status()["clock"], "residents": [service.latest[u] for u in USERS
                                                                  if u in service.latest]}

    @app.get("/activity/{user}", summary="The newest estimate of one resident")
    def activity_of(user: str) -> dict:
        e = service.latest.get(user)
        if e is None:
            raise HTTPException(404, f"no estimate for {user!r} yet (residents: {', '.join(USERS)})")
        return e

    @app.post("/events", summary="Add events, as the replay would publish them")
    def add_events(events: list[Event]) -> dict:
        rows = _rows(events)
        for r in rows:
            service.add_event(*r)
        return {"added": len(rows)}

    @app.post("/clock", summary="Move the simulated clock; returns the estimates of the minutes it passed")
    def clock(c: Clock) -> dict:
        try:
            return {"estimates": service.clock(c.now)}
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, f"bad time: {exc}") from exc

    @app.post("/reset", summary="Forget all events and estimates")
    def reset() -> dict:
        service.reset()
        return {"reset": True}

    @app.post("/predict", summary="Estimates for given events and minutes, without touching the live state")
    def predict(req: PredictRequest) -> dict:
        try:
            minutes = pd.DatetimeIndex([utc(m) for m in req.minutes]).floor("min")
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, f"bad minute: {exc}") from exc
        if not 0 < len(minutes) <= MAX_PREDICT_MINUTES:
            raise HTTPException(422, f"give 1 to {MAX_PREDICT_MINUTES} minutes")
        cols = [c for c in EVENT_COLUMNS if c != "day"]
        ev = pd.DataFrame(_rows(req.events), columns=cols)
        ev["ts"] = pd.to_datetime(ev["ts"], utc=True).dt.as_unit("ns")
        ev["value"] = pd.to_numeric(ev["value"], errors="coerce")
        ev = ev.sort_values("ts", kind="stable").reset_index(drop=True)
        return {"estimates": model.predict_frame(ev, minutes).to_dict("records")}

    return app
