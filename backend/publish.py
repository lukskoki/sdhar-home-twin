"""The twin's own MQTT topics, home/twin/... (the contract is in docs/mqtt.md): what other systems
read instead of the dashboard (the report's "programmatic visualization" for systems of systems).

  home/twin/residents/{user}/state   retained   every simulated minute (at most twice a real second)
  home/twin/health                   retained   every simulated minute, and at once when a gap opens or ends
  home/twin/alerts                   no         one message per alert raised, resolved or closed
  home/twin/alerts/active            retained   the active alerts, whenever they change
  home/twin/metrics/{user}/{date}    retained   a day's care metrics, whenever the stored day changes

Every payload has `ts` (the simulated time it describes, UTC) and `run_id`. messages() is pure;
Publisher sends what it returns.
"""
from __future__ import annotations

import time
from typing import Callable

from backend.twin import views
from backend.twin.state import Home


class TwinTopics:
    def __init__(self, prefix: str = "home"):
        self.base = f"{prefix}/twin"

    def resident(self, user: str) -> str:
        return f"{self.base}/residents/{user}/state"

    @property
    def health(self) -> str:
        return f"{self.base}/health"

    @property
    def alerts(self) -> str:
        return f"{self.base}/alerts"

    @property
    def active(self) -> str:
        return f"{self.base}/alerts/active"

    def metrics(self, user: str, date: str) -> str:
        return f"{self.base}/metrics/{user}/{date}"


def messages(h: Home, topics: TwinTopics, minute_due: bool) -> list[tuple[str, dict, bool]]:
    """(topic, payload, retain) for the newest transition. minute_due: publish the per-minute topics."""
    o = h.outputs
    head = {"ts": views.iso(h.now), "run_id": h.run_id}
    out = []
    if minute_due or o.new_run:
        for r in h.residents.values():
            out.append((topics.resident(r.user), {**head, **views.resident(h, r)}, True))
    if minute_due or o.new_run or o.opened or o.ended:
        hv = views.health(h)
        out.append((topics.health, {**head, "causes": hv["causes"], "stale_sensors": hv["stale_sensors"],
                                    "observability": {r.user: views.observability(h, r) for r in h.residents.values()},
                                    "sensors": hv["sensors"]}, True))
    for a in o.alerts:
        event = {"active": "raised"}.get(a.status, a.status)
        out.append((topics.alerts, {**head, "event": event, **views.alert(a)}, False))
    if o.alerts or o.new_run:
        out.append((topics.active, {**head, "alerts": views.active_alerts(h)}, True))
    return out


def metrics_messages(rows: list[dict], topics: TwinTopics) -> list[tuple[str, dict, bool]]:
    """One retained message per stored day (the row as the API returns it)."""
    return [(topics.metrics(r["user"], r["date"]), r, True) for r in rows]


class Publisher:
    """Sends messages() over a common.bus.Connection, throttling the per-minute topics to at most
    `per_s` a real second (at 3600x the clock passes 30 minutes in each of its messages)."""

    def __init__(self, conn, prefix: str = "home", per_s: float = 2.0, clock: Callable[[], float] = time.monotonic):
        self.conn, self.topics, self.min_gap, self.clock = conn, TwinTopics(prefix), 1.0 / per_s, clock
        self.last = float("-inf")
        self.sent = 0

    def after(self, h: Home) -> None:
        due = False
        if h.outputs.closed_minutes and self.clock() - self.last >= self.min_gap:
            due, self.last = True, self.clock()
        for topic, payload, retain in messages(h, self.topics, due):
            self.conn.publish(topic, payload, retain=retain)
            self.sent += 1

    def metrics(self, rows: list[dict]) -> None:
        for topic, payload, retain in metrics_messages(rows, self.topics):
            self.conn.publish(topic, payload, retain=retain)
            self.sent += 1
