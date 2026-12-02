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
from datetime import timedelta

from common.bus import Broker, Connection, Topics
from backend.publish import Publisher
from backend.store import Store
from backend.twin import metrics, views
from backend.twin.limits import Limits
from backend.twin.messages import CLOCK, TRUE_ACTIVITY, parse
from backend.twin.routines import LOCAL
from backend.twin.state import Home, initial_state
from backend.twin.transition import transition

log = logging.getLogger("backend")

# The replay sends its clock twice a real second, paused or not (docs/mqtt.md). The twin's own rules
# run on simulated time, which only moves when a message arrives, so they cannot notice that the
# feed itself has stopped (replay or broker down): simulated time just freezes. The watchdog does
# that on real time: no message for FEED_STALL_S real seconds = the feed is stalled.
FEED_STALL_S = 10.0


def metrics_tail(limits: Limits, refresh_every: timedelta) -> timedelta:
    """How long after a local day ends its stored metrics can still change: its last estimates
    (alerts.estimate_wait_s), and the judgement of a routine window that starts that day and ends
    after midnight (user2's medication: 22:51 + 171 min + the grace), plus one refresh interval."""
    past_midnight = max([0.0] + [r.window_start_min + r.width_min - 1440 for r in limits.routines])
    return (timedelta(minutes=past_midnight) + timedelta(seconds=limits.grace_s + limits.estimate_wait_s)
            + refresh_every)


def refresh_dates(now, tail: timedelta) -> list:
    """The local dates a refresh recomputes: today and every day that ended less than `tail` ago."""
    d, last, out = (now - tail).astimezone(LOCAL).date(), now.astimezone(LOCAL).date(), []
    while d <= last:
        out.append(d)
        d += timedelta(days=1)
    return out


class TwinService:
    def __init__(self, limits: Limits, store: Store, broker: Broker | None = None, settings: dict | None = None,
                 wall=time.monotonic):
        self.limits, self.store, self.broker = limits, store, broker
        self.wall = wall                      # real time, for the feed watchdog only (never the twin's rules)
        self.last_feed = None                 # wall time of the last message read
        self.feed_stalled = False
        settings = settings or {}
        self.rules = metrics.MetricRules.from_settings(settings)
        self.refresh_every = timedelta(minutes=float(settings.get("metrics", {}).get("refresh_every_min", 30)))
        self.last_refresh = None              # simulated time of the last metrics refresh
        self.day_tail = metrics_tail(limits, self.refresh_every)   # how long after midnight a day still changes
        # the metric definitions' version: a stored day of another version is always replaced
        self.metrics_version = metrics.definitions_version(self.rules, limits.routines, limits.model_lookback_s)
        self.live: dict = {}                  # (user, date) -> the metrics of this run so far (unguarded)
        self.metrics_changes = 0              # +1 whenever a stored day changes: the dashboard refetches
        self.alerts_changes = 0               # +1 whenever an alert is raised, resolved or closed
        self.topics = broker.topics if broker is not None else Topics()
        self.state: Home = initial_state(limits, run_id=store.last_run_id())
        # the alerts the last process left active belong to runs whose state is gone
        closed = store.close_alerts_of_earlier_runs(store.last_run_id() + 1)
        store.commit()
        if closed:
            log.info("closed %d alert(s) left active by earlier runs (run ended)", closed)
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
        threading.Thread(target=self._watch_feed, name="backend-feed-watchdog", daemon=True).start()
        if self.conn is not None:
            self.conn.start()
        return self

    def handle(self, topic: str, payload) -> str:
        """One MQTT message. Returns what it was: a message kind, 'ignored' or 'truth'."""
        self.feed_seen()
        msg = parse(topic, payload, self.topics)
        if msg is None:
            self.ignored += 1
            return "ignored"
        if msg.kind == TRUE_ACTIVITY:          # validation only: never the state
            self.store.add_truth(str(msg.payload["user"]), msg.ts, msg.payload.get("activity"))
            self.truth += 1
            return "truth"
        old = self.state
        new = transition(old, msg)
        self.store.write(new)
        if new.outputs.new_run and self.store.close_alerts_of_earlier_runs(new.run_id):
            self.alerts_changes += 1
        if new.outputs.alerts:
            self.alerts_changes += 1
        if new.outputs.new_run and old.now is not None:
            self.refresh_metrics(old)          # the old run's last minutes, before its days go stale
            self.live = {}
            self.last_refresh = None
        self.state = new
        self.version += 1
        for a in new.outputs.alerts:
            if a.status != "active":
                self.recent.appendleft(views.alert(a))
        if self.publisher is not None and self.conn.connected.is_set():
            self.publisher.after(new)
        if new.outputs.new_run:
            log.info("run %d starts at %s (day %s)", new.run_id, new.run_start, new.clock.get("day"))
        if msg.kind == CLOCK and (self.last_refresh is None or new.now - self.last_refresh >= self.refresh_every):
            self.refresh_metrics(new)
        if msg.kind == CLOCK or self.store.pending > 5000:
            self.store.commit(new)
        return msg.kind

    def refresh_metrics(self, h: Home) -> list[dict]:
        """Recompute the days this run is recording: today, and yesterday while its last estimates or a
        routine window that ends after midnight can still change it (metrics_tail). Each goes to the
        store's coverage guard (D6). Returns the rows that were stored."""
        self.last_refresh = h.now
        dates = refresh_dates(h.now, self.day_tail)
        stored = []
        for d in dates:
            lo, hi = metrics.rows_span(d, self.rules)
            if hi <= h.run_start:
                continue
            d0, d1 = metrics.day_span(d)
            for user in h.residents:
                row = metrics.daily(user, d, self.store.ledger(h.run_id, user, lo, hi),
                                    self.store.occurrences(h.run_id, user, d0, d1), self.rules,
                                    run_start=h.run_start, lookback=timedelta(seconds=self.limits.model_lookback_s),
                                    routines=self.limits.routines)
                row["run_id"] = h.run_id
                self.live[(user, row["date"])] = row
                if self.store.put_daily(row, h.run_id, h.now, self.metrics_version):
                    stored.append(row)
        if stored:
            self.metrics_changes += 1
            if self.publisher is not None and self.conn.connected.is_set():
                self.publisher.metrics(stored)
        return stored

    def feed_seen(self) -> None:
        self.last_feed = self.wall()
        if self.feed_stalled:
            self.feed_stalled = False
            log.info("feed back: messages arrive again")

    def check_feed(self) -> bool:
        """True while the feed is stalled: no message for FEED_STALL_S real seconds since the first one."""
        if self.last_feed is None:
            return False
        age = self.wall() - self.last_feed
        if age >= FEED_STALL_S and not self.feed_stalled:
            self.feed_stalled = True
            log.warning("feed stalled: no message for %.0f s (replay or broker down?); the twin's time is frozen at %s",
                        age, self.state.now)
        return self.feed_stalled

    def _watch_feed(self) -> None:
        while True:
            time.sleep(1.0)
            self.check_feed()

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
                "feed": {"stalled": self.check_feed(),
                         "last_message_s_ago": None if self.last_feed is None else round(self.wall() - self.last_feed, 1),
                         "stall_after_s": FEED_STALL_S},
                "db": str(self.store.path), "uptime_s": round(time.time() - self.started)}
