"""Builders of synthetic messages for the twin's tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.twin.messages import ACTIVITY, BPM, CLOCK, LOCATION, SENSOR, STEPS, TRUE_ACTIVITY, Msg
from backend.twin.transition import transition

T0 = datetime(2022, 6, 10, 8, 0, 0, tzinfo=timezone.utc)

BASELINES = {"learned_on_days": [1, 40], "not_detected_s": 1000.0,
             "sleep_cap_s": {"user1": 4 * 3600.0, "user2": 4 * 3600.0}}


def at(minutes: float = 0, seconds: float = 0) -> datetime:
    return T0 + timedelta(minutes=minutes, seconds=seconds)


def clock(t: datetime, speed: float = 60.0) -> Msg:
    return Msg(CLOCK, t, {"sim_ts": t.isoformat(), "speed": speed, "day": 49, "paused": False, "days": [48, 62]})


def sensor(t: datetime, sid: str, stype: str, value=1.0, state=None, room="kitchen") -> Msg:
    return Msg(SENSOR, t, {"ts": t.isoformat(), "sensor_id": sid, "sensor_type": stype, "room": room,
                           "value": value, "state": state})


def ble(t: datetime, user: str, room: str) -> Msg:
    return Msg(LOCATION, t, {"ts": t.isoformat(), "user": user, "room": room, "distance": 1.0})


def bpm(t: datetime, user: str, value: float) -> Msg:
    return Msg(BPM, t, {"ts": t.isoformat(), "user": user, "value": value})


def steps(t: datetime, user: str, value: float) -> Msg:
    return Msg(STEPS, t, {"ts": t.isoformat(), "user": user, "value": value})


def estimate(minute: datetime, user: str, activity="EAT", status="ok", confidence=0.8, warnings=()) -> Msg:
    return Msg(ACTIVITY, minute, {"ts": minute.isoformat(), "minute": minute.isoformat(), "user": user,
                                  "activity": activity if status == "ok" else "UNKNOWN", "model_activity": activity,
                                  "confidence": confidence, "group": "FOOD", "top3": {activity: confidence},
                                  "status": status, "warnings": list(warnings), "model_version": "test"})


def truth(t: datetime, user: str, activity="EAT") -> Msg:
    return Msg(TRUE_ACTIVITY, t, {"ts": t.isoformat(), "user": user, "activity": activity})


def run(state, msgs):
    """Apply messages in order; returns the final state and every state's outputs."""
    outs = []
    for m in msgs:
        state = transition(state, m)
        outs.append(state.outputs)
    return state, outs


def keep_alive(start: float, end: float, every: float = 1.0, users=("user1", "user2"), room="kitchen",
               ambient=True):
    """A home that keeps reporting: BLE for each resident and (optionally) a kitchen motion event,
    plus a clock, every `every` minutes from `start` to `end` (minutes after T0)."""
    msgs, m = [], start
    while m <= end:
        t = at(m)
        if ambient:
            msgs.append(sensor(t, "m6", "movement", 1.0, "motion"))
        msgs += [ble(t, u, room) for u in users]
        msgs.append(clock(t))
        m += every
    return msgs
