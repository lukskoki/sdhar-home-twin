"""The activity model behind a simulated clock: what the service runs, without MQTT or HTTP.

Give it every replayed event (add_event) and the replay's clock (clock). Each time the clock passes
one or more whole minutes, it estimates every resident's activity for each of those minutes, in
order, and hands the estimates to `on_estimates` (the MQTT side publishes them). A clock that goes
back, or jumps more than MAX_JUMP ahead, is a seek: the service forgets the old position and
starts again from the new one.

Events must arrive before the clock message that passes their time, which is how the replay sends
them. The estimate for minute m uses only events up to m, as in ml.predict.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

import pandas as pd

from common.schema import ROOM_NAMES, iso
from ml.features import LOOKBACK_MIN
from ml.predict import ActivityModel, OnlinePredictor
from ml.schema import MODEL_DIR

log = logging.getLogger("ml.service")
ONE_MIN = pd.Timedelta(minutes=1)
MAX_JUMP = pd.Timedelta(hours=6)        # a longer jump ahead is a seek, not minutes to catch up on
KEEP_ON_SEEK = pd.Timedelta(minutes=2)  # events this close to the new position survive a seek


def utc(ts) -> pd.Timestamp:
    """A time as a UTC timestamp: ISO text such as '2022-06-10T06:31:00Z' (text without a time zone
    counts as UTC) or seconds since 1970."""
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        t = pd.Timestamp(ts, unit="s")
    else:
        t = pd.Timestamp(ts)
    if pd.isna(t):
        raise ValueError(f"not a time: {ts!r}")
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def event_row(ts, sensor_id, sensor_type, room=None, value=None, state=None) -> tuple:
    """One event in the form ml.predict reads: (ts, sensor_id, sensor_type, room, value, state).
    BLE rooms may also use the dataset's own Spanish names (cocina, salon1, not_home, ...)."""
    sensor_type = str(sensor_type)
    if room is not None:
        room = str(room)
        if sensor_type == "presence":
            room = ROOM_NAMES.get(room, room)
            state = room if state is None else state
    value = None if value is None else float(value)
    return utc(ts), str(sensor_id), sensor_type, room, value, None if state is None else str(state)


class ActivityService:
    """One OnlinePredictor driven by the replay's clock, safe to call from several threads."""

    def __init__(self, model: ActivityModel | None = None,
                 on_estimates: Callable[[list[dict]], None] | None = None):
        self.model = model or ActivityModel.load(MODEL_DIR)
        self.live = OnlinePredictor(self.model)
        self.on_estimates = on_estimates
        self.lock = threading.Lock()
        self.started = time.time()
        self.events_received = 0
        self.minutes_estimated = 0
        self.seeks = 0
        self._forget()

    def _forget(self) -> None:
        self.last_minute: pd.Timestamp | None = None   # the newest minute estimated
        self.history_from: pd.Timestamp | None = None  # since when the service has seen events
        self.latest: dict[str, dict] = {}              # the newest estimate of each resident

    def reset(self) -> None:
        """Forget all events and estimates (the next clock message starts afresh)."""
        with self.lock:
            self.live.reset()
            self._forget()

    def add_event(self, ts, sensor_id, sensor_type, room=None, value=None, state=None) -> None:
        row = event_row(ts, sensor_id, sensor_type, room, value, state)
        with self.lock:
            self.live.buffer.add(*row)
            self.events_received += 1

    def clock(self, now) -> list[dict]:
        """The replay's simulated time. Returns the estimates of every whole minute the clock has
        passed since the last call (minute by minute, every resident) and hands them to
        on_estimates. The first call, and the first after a seek, estimates the minute of `now`."""
        t = utc(now)
        minute = t.floor("min")
        with self.lock:
            last = self.last_minute
            if last is not None and last <= minute <= last + MAX_JUMP:
                minutes = pd.date_range(last + ONE_MIN, minute, freq="1min")
                if len(minutes) == 0:
                    return []
            else:
                if last is not None:          # a seek: keep only the events of the new position
                    log.info("replay jumped from %s to %s: starting afresh", last, minute)
                    self.seeks += 1
                    keep = [r for r in self.live.buffer.rows if abs(r[0] - t) <= KEEP_ON_SEEK]
                    self.live.reset()
                    for r in keep:
                        self.live.buffer.add(*r)
                rows = self.live.buffer.rows
                first = min((r[0] for r in rows), default=minute)
                self.history_from = min(first.floor("min"), minute)
                minutes = pd.DatetimeIndex([minute])
            est = self.live.step_minutes(minutes)
            for e in est:
                self._note_short_history(e)
            self.last_minute = minute
            self.minutes_estimated += len(minutes)
            self.latest = {**self.latest, **{e["user"]: e for e in est}}
        if est and self.on_estimates is not None:
            self.on_estimates(est)
        return est

    def _note_short_history(self, e: dict) -> None:
        seen = (pd.Timestamp(e["minute"]) - self.history_from) / ONE_MIN
        if seen < LOOKBACK_MIN:
            e["warnings"] = e["warnings"] + [
                f"short history: {seen:.0f} min since the replay started or jumped "
                f"(some inputs look back {LOOKBACK_MIN} min)"]

    def status(self) -> dict:
        last = self.last_minute
        return {"model_version": self.model.version,
                "clock": None if last is None else iso(last),
                "events_received": self.events_received,
                "events_buffered": len(self.live.buffer.rows),
                "minutes_estimated": self.minutes_estimated,
                "seeks": self.seeks,
                "uptime_s": round(time.time() - self.started)}
