"""The model service's MQTT side: the replayed events and the replay clock in, estimates out.

The topics and payloads are in ml/INTERFACE.md (and ml.service.bus). Messages are read in a
worker thread, in the order they arrive, so the network loop never waits for the model.
"""
from __future__ import annotations

import json
import logging
import queue
import threading

from ml.service.bus import Broker, Connection, Topics, activity_message
from ml.service.core import ActivityService

log = logging.getLogger("ml.service")


def handle(service: ActivityService, topic: str, payload, topics: Topics = Topics()) -> str:
    """Give one MQTT message to the service. Returns 'clock', 'event' or 'ignored'.
    Raises ValueError, KeyError or TypeError for a message it cannot read."""
    p = payload if isinstance(payload, dict) else json.loads(payload)
    if not isinstance(p, dict):
        raise TypeError("the payload is not a JSON object")
    head = topics.prefix + "/"
    if not topic.startswith(head):
        return "ignored"
    parts = topic[len(head):].split("/")
    if parts == ["replay", "clock"]:
        service.clock(p["sim_ts"] if "sim_ts" in p else p["ts"])
        return "clock"
    if len(parts) == 3 and parts[0] == "sensors":
        service.add_event(p["ts"], p.get("sensor_id") or parts[2], p.get("sensor_type") or parts[1],
                          p.get("room"), p.get("value"), p.get("state"))
        return "event"
    if len(parts) == 3 and parts[0] == "residents":
        user, kind = parts[1], parts[2]
        if kind == "location":
            service.add_event(p["ts"], user, "presence", p.get("room"), p.get("distance"), p.get("room"))
            return "event"
        if kind in ("bpm", "steps"):
            service.add_event(p["ts"], user, kind, None, p.get("value"), None)
            return "event"
    return "ignored"


class ModelBridge:
    """Connects an ActivityService to the broker: subscribes to the replay's topics and publishes
    every estimate to PREFIX/residents/{user}/activity (retained, so a late subscriber gets the
    current one at once)."""

    def __init__(self, service: ActivityService, broker: Broker, retain: bool = True):
        self.service, self.broker, self.retain = service, broker, retain
        self.topics = broker.topics
        self.queue: queue.Queue = queue.Queue()
        self.received = self.bad = self.published = 0
        self.conn = Connection(broker, "ml", subscribe=self.topics.model_inputs(),
                               on_message=lambda c, u, msg: self.queue.put((msg.topic, msg.payload)))
        service.on_estimates = self.publish

    def start(self) -> "ModelBridge":
        threading.Thread(target=self._work, name="ml-mqtt", daemon=True).start()
        self.conn.start()
        return self

    def _work(self) -> None:
        while True:
            topic, payload = self.queue.get()
            try:
                handle(self.service, topic, payload, self.topics)
                self.received += 1
            except (ValueError, KeyError, TypeError) as exc:
                self.bad += 1
                if self.bad <= 20 or self.bad % 1000 == 0:
                    log.warning("could not read a message on %s (%s: %s); %d so far", topic,
                                type(exc).__name__, exc, self.bad)
            except Exception:
                log.exception("failed on a message on %s", topic)
            finally:
                self.queue.task_done()

    def publish(self, estimates: list[dict]) -> None:
        for e in estimates:
            self.conn.publish(self.topics.activity(e["user"]), activity_message(e), retain=self.retain)
            self.published += 1

    def status(self) -> dict:
        return {"broker": f"{self.broker.host}:{self.broker.port}", "connected": self.conn.connected.is_set(),
                "prefix": self.topics.prefix, "messages_read": self.received, "bad_messages": self.bad,
                "waiting": self.queue.qsize(), "estimates_published": self.published}
