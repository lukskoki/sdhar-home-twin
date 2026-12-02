"""python -m backend.prefill: fill the twin's history before a demo (B11, D6).

    docker compose run --rm prefill          (or: python -m backend.prefill [--speed 3600])

It asks the replay to play all its days (48-62) once, fast, while the model service and the backend
are running, so the backend stores every day's care metrics, alerts and data gaps. Then the replay
goes back to the day, speed and pause it had. At 3600x the 15 days take about 6 minutes.

The daily store's coverage guard keeps the complete days afterwards: a later seek into the middle of
a day records a partial day, which never replaces the complete one.

Needs the broker (MQTT_HOST, ...) and the replay, model and backend services on it. BACKEND_URL
(default http://localhost:8020; http://backend:8020 in Docker) is only used for the summary at the end.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from common.bus import Broker, Connection
from common.schema import FIRST_DAY


def parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def day_start(day: int) -> datetime:
    return datetime.fromisoformat(FIRST_DAY).replace(tzinfo=timezone.utc) + timedelta(days=day - 1)


def summary(url: str) -> str:
    try:
        with urllib.request.urlopen(f"{url}/api/metrics", timeout=10) as r:
            days = json.loads(r.read())["days"]
    except OSError as exc:
        return f"(no summary: {url} did not answer: {exc})"
    full = sorted({d["date"] for d in days if d["coverage"] >= 0.9})
    return (f"stored {len(days)} resident-days; {len(full)} dates with >= 90 % coverage"
            + (f" ({full[0]} to {full[-1]})" if full else ""))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--speed", type=float, default=3600, help="replay speed for the prefill (default 3600)")
    ap.add_argument("--timeout", type=float, default=1200, help="seconds to wait for the last day (default 1200)")
    ap.add_argument("--settle", type=float, default=15, help="seconds to let the model catch up at the end")
    args = ap.parse_args(argv)

    broker = Broker.from_env()
    topics = broker.topics
    lock = threading.Lock()
    clocks: list = []
    news = threading.Event()

    def on_message(client, userdata, msg):
        with lock:
            clocks.append(json.loads(msg.payload))
        news.set()

    conn = Connection(broker, "prefill", subscribe=[topics.clock], on_message=on_message).start()
    if not conn.connected.wait(15):
        print(f"no broker at {broker.host}:{broker.port}")
        return 2
    deadline = time.time() + 10
    while not clocks and time.time() < deadline:
        time.sleep(0.1)
    if not clocks:
        print(f"no clock on {topics.clock}: is the replay running?")
        return 2
    old = clocks[0]
    first_day, last_day = old.get("days", [48, 62])
    t_first, t_end = day_start(first_day), day_start(last_day + 1)
    print(f"replay was at {old['sim_ts']} (day {old.get('day')}, {old.get('speed')}x); "
          f"playing days {first_day}-{last_day} at {args.speed:.0f}x")

    ctl = topics.control
    # Pause, then seek. A clock from before the seek (the retained one too) can be anywhere, even in
    # the first day, so the seek has happened only once a paused clock stands at that day's midnight.
    conn.publish(ctl, {"action": "pause"})
    conn.publish(ctl, {"action": "seek", "day": first_day})
    started, at_start = time.time(), False
    while not at_start and time.time() - started < 30:
        news.wait(1.0)
        news.clear()
        with lock:
            batch, clocks[:] = list(clocks), []
        at_start = any(c.get("paused") and parse_ts(c["sim_ts"]) == t_first for c in batch)
    if at_start:
        conn.publish(ctl, {"action": "speed", "value": args.speed})
        conn.publish(ctl, {"action": "resume"})
    else:
        print(f"the replay did not seek to day {first_day} in 30 s")
    prev, done, last_print = t_first, False, 0.0
    while at_start and time.time() - started < args.timeout and not done:
        news.wait(1.0)
        news.clear()
        with lock:
            batch, clocks[:] = list(clocks), []
        for c in batch:
            t = parse_ts(c["sim_ts"])
            if t >= t_end - timedelta(minutes=1) or t < prev:
                done = True                                        # the last day ended (or the replay looped)
            prev = max(prev, t)
        if prev is not None and time.time() - last_print > 20:
            print(f"  at {prev:%Y-%m-%d %H:%M} UTC ({time.time() - started:.0f} s)")
            last_print = time.time()
    if done:
        conn.publish(ctl, {"action": "pause"})
        time.sleep(args.settle)                                    # the model's last estimates
    # put the replay back: the seek starts a new run, and the backend stores the old run's last days first
    conn.publish(ctl, {"action": "speed", "value": old.get("speed", 60)})
    conn.publish(ctl, {"action": "seek", "day": old.get("day") or first_day})
    conn.publish(ctl, {"action": "pause" if old.get("paused") else "resume"})
    time.sleep(2)
    conn.stop()
    if not done:
        print(f"the replay did not reach the end of day {last_day} in {args.timeout:.0f} s")
        return 1
    print(f"done in {time.time() - started:.0f} s; replay back at day {old.get('day')}, {old.get('speed')}x")
    print(summary(os.environ.get("BACKEND_URL", "http://localhost:8020")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
