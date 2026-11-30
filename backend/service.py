"""The twin as a service: MQTT in, transition(), the store, and the newest state for the API.

Messages are read by one worker thread in the order they arrive, so the network loop never waits.
The state is immutable once made (transition() never changes an old state), so the API reads
`service.state` without a lock: it always sees one whole state.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque

from common.bus import Broker, Connection, Topics
from backend.publish import Publisher
from backend.store import Store
from backend.twin import views
from backend.twin.limits import Limits
from backend.twin.messages import CLOCK, TRUE_ACTIVITY, parse
from backend.twin.state import Home, initial_state
from backend.twin.transition import transition

log = logging.getLogger("backend")


class TwinService:
    def __init__(self, limits: Limits, store: Store, broker: Broker | None = None):
        self.limits, self.store, self.broker = limits, store, broker
        self.topics = broker.topics if broker is not None else Topics()
        self.state: Home = initial_state(limits, run_id=store.last_run_id())
        self.version = 0                    # +1 per applied message: the WebSocket pushes on change
        self.started = time.time()
        self.received = self.bad = self.ignored = self.truth = 0
        self.queue: queue.Queue = queue.Queue()
        self.recent: deque = deque(maxlen=20)   # alerts resolved or closed lately, newest first (dashboard)
        self.conn: Connection | None = None
        self.publisher: Publisher | None = None
        if broker is not None:
            t = self.topics
            # the replay's and the model's topics only: not home/twin/#, the backend's own output
            self.conn = Connection(broker, "backend", subscribe=[t.clock, f"{t.prefix}/sensors/#", f"{t.prefix}/residents/#"],
                                   on_message=lambda c, u, msg: self.queue.put((msg.topic, msg.payload)))
            self.publisher = Publisher(self.conn, broker.prefix)

    def start(self) -> "TwinService":
        threading.Thread(target=self._work, name="backend-worker", daemon=True).start()
        if self.conn is not None:
            self.conn.start()
        return self

    def handle(self, topic: str, payload) -> str:
        """One MQTT message. Returns what it was: a message kind, 'ignored' or 'truth'."""
        msg = parse(topic, payload, self.topics)
        if msg is None:
            self.ignored += 1
            return "ignored"
        if msg.kind == TRUE_ACTIVITY:          # validation only: never the state
            self.store.add_truth(str(msg.payload["user"]), msg.ts, msg.payload.get("activity"))
            self.truth += 1
            return "truth"
        new = transition(self.state, msg)
        self.store.write(new)
        self.state = new
        self.version += 1
        for a in new.outputs.alerts:
            if a.status != "active":
                self.recent.appendleft(views.alert(a))
        if self.publisher is not None and self.conn.connected.is_set():
            self.publisher.after(new)
        if new.outputs.new_run:
            log.info("run %d starts at %s (day %s)", new.run_id, new.run_start, new.clock.get("day"))
        if msg.kind == CLOCK or self.store.pending > 5000:
            self.store.commit(new)
        return msg.kind

    def _work(self) -> None:
        while True:
            topic, payload = self.queue.get()
            try:
                self.handle(topic, payload)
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

    def status(self) -> dict:
        s = self.state
        return {"run_id": s.run_id, "sim_now": None if s.now is None else s.now.isoformat(),
                "messages_read": self.received, "bad_messages": self.bad, "ignored": self.ignored,
                "truth_messages": self.truth, "waiting": self.queue.qsize(),
                "published": None if self.publisher is None else self.publisher.sent,
                "mqtt": None if self.conn is None else {"broker": f"{self.broker.host}:{self.broker.port}",
                                                        "connected": self.conn.connected.is_set()},
                "db": str(self.store.path), "uptime_s": round(time.time() - self.started)}
