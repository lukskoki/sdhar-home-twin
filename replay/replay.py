"""python -m replay: plays the recorded SDHAR-HOME days onto MQTT in simulated time.

Every recorded event is published when the simulated clock passes its timestamp, so the rest of
the system sees the home "live". The clock runs REPLAY_SPEED times faster than real time and is
published (retained) twice a second, always after the events up to that time. The dataset's own
labels go out on a separate topic as the true activity, for validation only. The topics and
payloads are in docs/mqtt.md.

Environment
  MQTT_HOST, MQTT_PORT, MQTT_USERNAME, MQTT_PASSWORD, MQTT_PREFIX   the broker (see common.bus)
  REPLAY_SPEED     simulated seconds per real second (default 60: one hour a minute)
  REPLAY_DAYS      dataset days to play (default 48-62, the days the model never saw in training)
  REPLAY_LOOP      1 (default) = start again after the last day
  REPLAY_PAUSED    1 = start paused (default 0)
  REPLAY_TRUTH     1 (default) = also publish the true activity
  REPLAY_FETCH     1 (default) = if the data is missing, download those days of the dataset and the
                   day before (whose labels run past midnight), about 15 MB a day, and prepare them
                   once (common.data); DTE_DATA_DIR is where the data lives

Control while it runs, as JSON on PREFIX/replay/control:
  {"action": "seek", "day": 53}   {"action": "seek", "ts": "2022-06-14T07:30:00Z"}
  {"action": "speed", "value": 300}   {"action": "pause"}   {"action": "resume"}
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
import urllib.request

import numpy as np
import pandas as pd

from common import data
from common.bus import Broker, Connection, Topics, event_message
from common.schema import EVENTS_FILE, LABELS_FILE, RAW_DIR, iso, sensor_rooms, utc_ns

log = logging.getLogger("replay")
CLOCK_EVERY = 0.5          # real seconds between clock messages
DATASET = ("https://raw.githubusercontent.com/raugom13/"
           "SDHAR-HOME-A-Sensor-Dataset-for-Human-Activity-Recognition-at-Home/main/DAY_{day}.zip")
DAY_NS = 86_400 * 10**9


def parse_days(spec: str) -> tuple[int, int]:
    a, _, b = spec.strip().partition("-")
    first, last = int(a), int(b or a)
    if not 1 <= first <= last <= 62:
        raise ValueError(f"REPLAY_DAYS must be days 1-62, like 48-62 (got {spec!r})")
    return first, last


# -- data ----------------------------------------------------------------------------------------
def _days_in(path) -> set[int]:
    return set(pd.read_parquet(path, columns=["day"])["day"].unique().tolist()) if path.exists() else set()


def ensure_data(days: tuple[int, int], fetch: bool = True) -> None:
    """Make sure the clean tables hold every replay day and the day before it (a label that starts
    in the evening runs past midnight, so that day says what the residents do when the replay
    starts): download the missing day zips from the dataset's GitHub and run python -m common.data."""
    want = set(range(max(1, days[0] - 1), days[1] + 1))
    missing = want - _days_in(EVENTS_FILE)
    if not missing and LABELS_FILE.exists():
        return
    if not fetch:
        raise SystemExit(f"{EVENTS_FILE} lacks days {sorted(missing)}; prepare the data (python -m common.data) "
                         "or set REPLAY_FETCH=1")
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    for day in sorted(want):
        z = RAW_DIR / f"DAY_{day}.zip"
        if z.exists():
            continue
        log.info("downloading day %d of the dataset", day)
        part = z.with_suffix(".part")
        with urllib.request.urlopen(DATASET.format(day=day), timeout=120) as r, open(part, "wb") as f:
            shutil.copyfileobj(r, f)
        part.rename(z)
    log.info("preparing the clean tables from %s", RAW_DIR)
    if data.main() != 0:                  # reads every DAY_*.zip in RAW_DIR
        raise SystemExit("could not prepare the data")


def load(days: tuple[int, int]) -> tuple[pd.DataFrame, pd.DataFrame]:
    ev = pd.read_parquet(EVENTS_FILE)
    ev["ts"] = utc_ns(ev["ts"])
    ev = ev[ev["day"].between(*days)].sort_values("ts", kind="stable").reset_index(drop=True)
    lb = pd.read_parquet(LABELS_FILE)
    lb["start"], lb["end"] = utc_ns(lb["start"]), utc_ns(lb["end"])
    return ev, lb


def truth_changes(labels: pd.DataFrame) -> pd.DataFrame:
    """When each resident's labelled activity changes: (t, user, activity), activity None where a
    labelled interval ends and the next one starts later (a gap in the labelling)."""
    rows = []
    for user, g in labels.sort_values("start").groupby("user"):
        starts, ends, acts = g["start"].to_numpy(), g["end"].to_numpy(), g["activity"].to_numpy()
        for i in range(len(g)):
            rows.append((starts[i], user, acts[i]))
            if i + 1 == len(g) or starts[i + 1] > ends[i]:
                rows.append((ends[i], user, None))
    out = pd.DataFrame(rows, columns=["t", "user", "activity"])
    out["t"] = utc_ns(out["t"])
    out["activity"] = out["activity"].astype(object).where(out["activity"].notna(), None)
    return out.sort_values("t", kind="stable").reset_index(drop=True)


# -- the replay ----------------------------------------------------------------------------------
class Replayer:
    def __init__(self, events: pd.DataFrame, labels: pd.DataFrame, conn, topics: Topics, speed: float,
                 days: tuple[int, int], loop: bool = True, paused: bool = False, truth: bool = True):
        rooms = sensor_rooms()
        self.conn, self.topics, self.loop = conn, topics, loop
        self.first_day, self.last_day = days
        self.ts = events["ts"].astype("int64").to_numpy()
        self.day = events["day"].to_numpy()
        self.sid = events["sensor_id"].astype(str).to_numpy()
        self.kind = events["sensor_type"].astype(str).to_numpy()
        self.value = events["value"].to_numpy(float)
        self.state = events["state"].astype(object).where(events["state"].notna(), None).to_numpy()
        room = events["room"].astype(object).where(events["room"].notna(), None).to_numpy()
        self.room = np.array([r if r is not None else rooms.get(s) for r, s in zip(room, self.sid)], dtype=object)
        # each dataset day file is cut at UTC midnight
        self.day_start = {int(d): int(pd.Timestamp(t).floor("D").value)
                          for d, t in events.groupby("day")["ts"].min().items()}
        self.start_ns = self.day_start[min(self.day_start)]
        self.end_ns = self.day_start[max(self.day_start)] + DAY_NS
        tc = truth_changes(labels) if truth else pd.DataFrame(columns=["t", "user", "activity"])
        self.truth_t = tc["t"].astype("int64").to_numpy() if len(tc) else np.zeros(0, np.int64)
        self.truth_user = tc["user"].to_numpy()
        self.truth_act = tc["activity"].to_numpy()
        self.truth = truth
        self.lock = threading.Lock()
        self.speed = max(1.0, float(speed))
        self.paused = paused
        self.sim_ns = self.start_ns
        self.seek(self.start_ns)

    # -- control -----------------------------------------------------------------------------
    def seek(self, sim_ns: int) -> None:
        """Jump to a moment (clamped to the replay days). The clock goes out first, then the events
        from there on, so a listener knows to forget the old position."""
        with self.lock:
            self.sim_ns = int(min(max(sim_ns, self.start_ns), self.end_ns - 1))
            self.i = int(np.searchsorted(self.ts, self.sim_ns, side="left"))
            self.k = int(np.searchsorted(self.truth_t, self.sim_ns, side="right"))
            self.anchor_wall, self.anchor_sim = time.monotonic(), self.sim_ns
            log.info("seek to %s (day %s)", iso(pd.Timestamp(self.sim_ns, tz="UTC")), self.current_day())
            self.publish_clock()
            if self.truth:                     # what each resident is doing at the new position
                for user in sorted(set(self.truth_user)):
                    j = np.flatnonzero((self.truth_user[:self.k] == user))
                    if len(j):
                        self.publish_truth(int(j[-1]))

    def seek_day(self, day: int) -> None:
        day = min(max(int(day), min(self.day_start)), max(self.day_start))
        self.seek(self.day_start[day])

    def set_speed(self, speed: float) -> None:
        with self.lock:
            self.anchor_wall, self.anchor_sim = time.monotonic(), self.sim_ns
            self.speed = max(1.0, float(speed))
            self.publish_clock()

    def set_paused(self, paused: bool) -> None:
        with self.lock:
            self.paused = paused
            self.anchor_wall, self.anchor_sim = time.monotonic(), self.sim_ns
            self.publish_clock()

    def on_control(self, client, userdata, msg) -> None:
        try:
            cmd = json.loads(msg.payload)
            action = cmd.get("action")
            log.info("control: %s", cmd)
            if action == "seek" and "day" in cmd:
                self.seek_day(int(cmd["day"]))
            elif action == "seek" and "ts" in cmd:
                t = pd.Timestamp(cmd["ts"])
                self.seek(int((t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")).value))
            elif action == "speed" and "value" in cmd:
                self.set_speed(float(cmd["value"]))
            elif action in ("pause", "resume"):
                self.set_paused(action == "pause")
            else:
                log.warning("unknown control message: %s", cmd)
        except (ValueError, TypeError, AttributeError, KeyError) as exc:
            log.warning("bad control message %r: %s", msg.payload[:200], exc)

    # -- publishing --------------------------------------------------------------------------
    def current_day(self) -> int:
        return int((self.sim_ns - self.day_start[min(self.day_start)]) // DAY_NS) + min(self.day_start)

    def publish_clock(self) -> None:
        self.conn.publish(self.topics.clock, {
            "sim_ts": iso(pd.Timestamp(self.sim_ns, tz="UTC")), "speed": self.speed, "day": self.current_day(),
            "paused": self.paused, "days": [self.first_day, self.last_day]}, retain=True)

    def publish_event(self, i: int) -> None:
        topic, payload = event_message(self.topics, pd.Timestamp(int(self.ts[i]), tz="UTC"), self.sid[i],
                                       self.kind[i], self.room[i], float(self.value[i]), self.state[i])
        self.conn.publish(topic, payload)

    def publish_truth(self, j: int) -> None:
        user = str(self.truth_user[j])
        act = self.truth_act[j]
        self.conn.publish(self.topics.true_activity(user), {
            "ts": iso(pd.Timestamp(int(self.truth_t[j]), tz="UTC")), "user": user,
            "activity": None if pd.isna(act) else str(act)}, retain=True)

    def advance_to(self, sim_ns: int) -> bool:
        """Publish every event and label change up to sim_ns. True once the last day is over."""
        self.sim_ns = min(sim_ns, self.end_ns)
        while self.i < len(self.ts) and self.ts[self.i] <= self.sim_ns:
            self.publish_event(self.i)
            self.i += 1
        while self.truth and self.k < len(self.truth_t) and self.truth_t[self.k] <= self.sim_ns:
            self.publish_truth(self.k)
            self.k += 1
        return self.sim_ns >= self.end_ns

    def run(self) -> None:
        last_clock = 0.0
        while True:
            now = time.monotonic()
            finished = False
            with self.lock:
                if not self.conn.connected.is_set():        # wait for the broker, without losing events
                    self.anchor_wall, self.anchor_sim = now, self.sim_ns
                elif not self.paused:
                    finished = self.advance_to(int(self.anchor_sim + (now - self.anchor_wall) * self.speed * 1e9))
                if now - last_clock >= CLOCK_EVERY and self.conn.connected.is_set():
                    self.publish_clock()
                    last_clock = now
            if finished:
                if self.loop:
                    log.info("day %s is over, starting again from day %s", self.last_day, self.first_day)
                    self.seek(self.start_ns)
                else:
                    log.info("day %s is over, pausing", self.last_day)
                    self.set_paused(True)
            time.sleep(0.02)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    broker = Broker.from_env()
    if not broker.host:
        raise SystemExit("set MQTT_HOST to the broker")
    days = parse_days(os.environ.get("REPLAY_DAYS", "48-62"))
    ensure_data(days, fetch=os.environ.get("REPLAY_FETCH", "1") == "1")
    events, labels = load(days)
    log.info("%s events of days %s-%s, speed %sx", f"{len(events):,}", *days, os.environ.get("REPLAY_SPEED", "60"))
    holder: dict = {}
    conn = Connection(broker, "replay", subscribe=[broker.topics.control],
                      on_message=lambda c, u, m: holder["r"].on_control(c, u, m) if "r" in holder else None)
    conn.start()
    while not conn.connected.wait(5):
        log.info("waiting for the broker at %s:%s", broker.host, broker.port)
    holder["r"] = Replayer(events, labels, conn, broker.topics, float(os.environ.get("REPLAY_SPEED", "60")), days,
                           loop=os.environ.get("REPLAY_LOOP", "1") == "1",
                           paused=os.environ.get("REPLAY_PAUSED", "0") == "1",
                           truth=os.environ.get("REPLAY_TRUTH", "1") == "1")
    holder["r"].run()


if __name__ == "__main__":
    main()
