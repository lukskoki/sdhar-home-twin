"""MQTT messages -> Msg(kind, ts, payload), the input of transition() (topics: docs/mqtt.md).

kinds: clock, sensor, location, bpm, steps (advance the twin's time), activity (the model's
estimate; does not advance time), true_activity (the dataset's label: validation only, the
transition refuses it). Anything else on home/# (the twin's own output, replay control) is None.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone

from common.bus import Topics

CLOCK, SENSOR, LOCATION, BPM, STEPS, ACTIVITY, TRUE_ACTIVITY = (
    "clock", "sensor", "location", "bpm", "steps", "activity", "true_activity")
RESIDENT_KINDS = {"location": LOCATION, "bpm": BPM, "steps": STEPS, "activity": ACTIVITY,
                  "true_activity": TRUE_ACTIVITY}


@dataclass(frozen=True)
class Msg:
    kind: str
    ts: datetime
    payload: dict


def parse_ts(text) -> datetime:
    """'2022-06-14T07:30:05.123456Z' -> an aware UTC datetime. Text without a zone counts as UTC."""
    if not isinstance(text, str):
        raise TypeError(f"not a time: {text!r}")
    t = datetime.fromisoformat(text)
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


def parse(topic: str, payload, topics: Topics = Topics()) -> Msg | None:
    """One MQTT message as a Msg, or None if the twin does not read that topic.
    Raises ValueError, KeyError or TypeError for a message on a twin topic it cannot read."""
    head = topics.prefix + "/"
    if not topic.startswith(head):
        return None
    parts = topic[len(head):].split("/")
    if parts[0] not in ("replay", "sensors", "residents"):
        return None
    p = payload if isinstance(payload, dict) else json.loads(payload)
    if not isinstance(p, dict):
        raise TypeError("the payload is not a JSON object")
    if parts == ["replay", "clock"]:
        return Msg(CLOCK, parse_ts(p["sim_ts"]), p)
    if len(parts) == 3 and parts[0] == "sensors":
        p = {**p, "sensor_type": p.get("sensor_type") or parts[1], "sensor_id": p.get("sensor_id") or parts[2]}
        return Msg(SENSOR, parse_ts(p["ts"]), p)
    if len(parts) == 3 and parts[0] == "residents" and parts[2] in RESIDENT_KINDS:
        kind = RESIDENT_KINDS[parts[2]]
        p = {**p, "user": p.get("user") or parts[1]}
        ts = (p.get("minute") or p["ts"]) if kind == ACTIVITY else p["ts"]
        return Msg(kind, parse_ts(ts), p)
    return None
