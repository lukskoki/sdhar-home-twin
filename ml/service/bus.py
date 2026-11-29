"""MQTT settings, topics and message formats shared by the replay and the model service.

This is the contract in ml/INTERFACE.md: change the two together, because the broker and the
backend are built on it.
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
import uuid
from dataclasses import dataclass

import pandas as pd

from ml.schema import iso  # noqa: F401  (the format of every `ts` on the bus)

log = logging.getLogger("ml.service")


@dataclass
class Topics:
    prefix: str = "home"

    def sensor(self, sensor_type: str, sensor_id: str) -> str:
        return f"{self.prefix}/sensors/{sensor_type}/{sensor_id}"

    def location(self, user: str) -> str:
        return f"{self.prefix}/residents/{user}/location"

    def wearable(self, user: str, kind: str) -> str:          # kind: bpm | steps
        return f"{self.prefix}/residents/{user}/{kind}"

    def activity(self, user: str) -> str:                    # the model's estimate
        return f"{self.prefix}/residents/{user}/activity"

    def true_activity(self, user: str) -> str:               # the dataset's label, for validation only
        return f"{self.prefix}/residents/{user}/true_activity"

    @property
    def clock(self) -> str:
        return f"{self.prefix}/replay/clock"

    @property
    def control(self) -> str:
        return f"{self.prefix}/replay/control"

    def model_inputs(self) -> list[str]:
        """What the model service subscribes to (not its own output, not the labels)."""
        return [self.clock, f"{self.prefix}/sensors/#", self.location("+"), self.wearable("+", "bpm"),
                self.wearable("+", "steps")]


def _clean(v):
    """JSON has no NaN: a missing number or text goes out as null."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return v


def event_message(topics: Topics, ts, sensor_id: str, sensor_type: str, room, value, state) -> tuple[str, dict]:
    """The topic and payload the replay publishes for one recorded event."""
    ts, room, value, state = iso(ts), _clean(room), _clean(value), _clean(state)
    value = None if value is None else float(value)
    if sensor_type == "presence":
        return topics.location(sensor_id), {"ts": ts, "user": sensor_id, "room": room, "distance": value}
    if sensor_type in ("bpm", "steps"):
        return topics.wearable(sensor_id, sensor_type), {"ts": ts, "user": sensor_id, "value": value}
    return topics.sensor(sensor_type, sensor_id), {"ts": ts, "sensor_id": sensor_id, "sensor_type": sensor_type,
                                                   "room": room, "value": value,
                                                   "state": None if state is None else str(state)}


def activity_message(e: dict) -> dict:
    """The payload the model service publishes for one estimate (see ml.predict for the fields)."""
    return {"ts": e["minute"], **e, "probs": e["top3"]}


def dumps(payload: dict) -> str:
    return json.dumps(payload, separators=(",", ":"), allow_nan=False)


@dataclass
class Broker:
    """Where the broker is, from the environment: MQTT_HOST, MQTT_PORT, MQTT_USERNAME,
    MQTT_PASSWORD and MQTT_PREFIX (the first part of every topic, default "home")."""
    host: str = ""
    port: int = 1883
    username: str | None = None
    password: str | None = None
    prefix: str = "home"

    @classmethod
    def from_env(cls) -> "Broker":
        return cls(host=os.environ.get("MQTT_HOST", "").strip(),
                   port=int(os.environ.get("MQTT_PORT", "1883")),
                   username=os.environ.get("MQTT_USERNAME") or None,
                   password=os.environ.get("MQTT_PASSWORD") or None,
                   prefix=os.environ.get("MQTT_PREFIX", "home").strip().strip("/") or "home")

    @property
    def topics(self) -> Topics:
        return Topics(self.prefix)


class Connection:
    """A paho-mqtt client that keeps trying until the broker is up, resubscribes after every
    reconnect, and runs its network loop in a thread of its own."""

    def __init__(self, broker: Broker, name: str, subscribe: list[str] = (), on_message=None):
        import paho.mqtt.client as mqtt          # only the services need paho, not the model
        self.broker, self.name, self.topics = broker, name, list(subscribe)
        self.connected = threading.Event()
        self.stopping = False
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{name}-{uuid.uuid4().hex[:6]}")
        if broker.username:
            self.client.username_pw_set(broker.username, broker.password)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        if on_message is not None:
            self.client.on_message = on_message
        self.client.reconnect_delay_set(1, 10)

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            log.warning("%s: the broker at %s:%s refused the connection (%s)", self.name, self.broker.host,
                        self.broker.port, reason_code)
            return
        if self.topics:
            client.subscribe([(t, 0) for t in self.topics])
        self.connected.set()
        log.info("%s: connected to %s:%s", self.name, self.broker.host, self.broker.port)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties) -> None:
        self.connected.clear()
        if not self.stopping:
            log.warning("%s: lost the broker (%s), reconnecting", self.name, reason_code)

    def start(self) -> "Connection":
        self.client.connect_async(self.broker.host, self.broker.port, keepalive=30)
        self.client.loop_start()
        return self

    def publish(self, topic: str, payload: dict, retain: bool = False) -> None:
        self.client.publish(topic, dumps(payload), qos=0, retain=retain)

    def stop(self) -> None:
        self.stopping = True
        self.client.disconnect()
        self.client.loop_stop()
