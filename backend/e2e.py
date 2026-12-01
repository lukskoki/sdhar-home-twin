"""python -m backend.e2e: the whole stack end to end, as a user and another system see it.

    docker compose run --rm e2e          (or: python -m backend.e2e [--day 49])

It asks the replay to play one day (49 by default) at 3600x from its start, as the ML smoke check
does, and then checks the backend:

  1  /api/state       a new run, both residents, the clock past the day
  2  /api/metrics     this run's Madrid day of that date for both residents, >= 90 % recorded, every
                      care metric present (`live`: the coverage guard may keep a prefill's fuller day)
  3  /api/alerts      answers, with the active and the recent alerts
  4  MQTT             home/twin/residents/{user}/state for this run, retained
  5  /api/validation/span   the model's best guess against the labels over the UTC day equals the ML
                      smoke check's 92.4 % (docs/ml.md) within 3 points: the backend's ledger holds
                      the same estimates the model service published
  6  /api/validation  answers, marked evaluation only

Then the replay goes back to the day, speed and pause it had. Exit code 0 when every check passes.
Needs the broker (MQTT_HOST, ...) and the replay, model and backend services; BACKEND_URL (default
http://localhost:8020; http://backend:8020 in Docker).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import timedelta

from backend.prefill import day_start, parse_ts
from backend.publish import TwinTopics
from backend.twin.routines import LOCAL
from common.bus import Broker, Connection

SMOKE_TOP_RIGHT = 0.924        # docs/ml.md: the smoke check's "92.4% of 2880 labelled minutes right" (day 49)
TOLERANCE = 0.03
METRICS = {"sleep", "night_bathroom_visits", "meals", "medication", "time_out_of_home", "steps", "heart_rate"}


def get(url: str, path: str, **params) -> dict:
    q = f"?{urllib.parse.urlencode(params)}" if params else ""
    with urllib.request.urlopen(f"{url}{path}{q}", timeout=60) as r:
        return json.loads(r.read())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--day", type=int, default=49, help="replay day to play (default 49, as the ML smoke check)")
    ap.add_argument("--speed", type=float, default=3600)
    ap.add_argument("--timeout", type=float, default=300, help="seconds to wait for the day to play")
    ap.add_argument("--settle", type=float, default=10, help="seconds for the model and backend to catch up")
    args = ap.parse_args(argv)
    url = os.environ.get("BACKEND_URL", "http://localhost:8020")

    broker = Broker.from_env()
    topics, twin = broker.topics, TwinTopics(broker.topics.prefix)
    lock = threading.Lock()
    clocks: list = []
    retained: dict = {}

    def on_message(client, userdata, msg):
        with lock:
            clocks.append(json.loads(msg.payload))

    conn = Connection(broker, "e2e", subscribe=[topics.clock], on_message=on_message).start()
    if not conn.connected.wait(15):
        print(f"FAIL no broker at {broker.host}:{broker.port}")
        return 2
    deadline = time.time() + 10
    while not clocks and time.time() < deadline:
        time.sleep(0.1)
    if not clocks:
        print(f"FAIL no clock on {topics.clock}: is the replay running?")
        return 2
    old = clocks[0]
    t0 = day_start(args.day)
    until = t0 + timedelta(hours=26)       # the Madrid day ends at 22:00 UTC; its last estimates, the refresh
    local_date = (t0 + timedelta(hours=12)).astimezone(LOCAL).date().isoformat()
    print(f"replay was at {old['sim_ts']} (day {old.get('day')}, {old.get('speed')}x); playing day {args.day} "
          f"({local_date} in Madrid) at {args.speed:.0f}x")

    ctl = topics.control
    conn.publish(ctl, {"action": "speed", "value": args.speed})
    conn.publish(ctl, {"action": "seek", "day": args.day})
    conn.publish(ctl, {"action": "resume"})
    started, seen_start, reached = time.time(), False, False
    while time.time() - started < args.timeout and not reached:
        time.sleep(0.5)
        with lock:
            batch, clocks[:] = list(clocks), []
        for c in batch:
            t = parse_ts(c["sim_ts"])
            seen_start = seen_start or t < t0 + timedelta(hours=1)
            reached = reached or (seen_start and t >= until)
    conn.publish(ctl, {"action": "pause"})
    time.sleep(args.settle)

    results: list[tuple[bool, str]] = []

    def check(ok: bool, what: str) -> None:
        results.append((bool(ok), what))
        print(f"{'PASS' if ok else 'FAIL'} {what}")

    check(reached, f"the replay played day {args.day} ({time.time() - started:.0f} s)")
    try:
        state = get(url, "/api/state")
        run = state.get("run_id")
        check(run and parse_ts(state["now"]) >= until - timedelta(minutes=5)
              and {r["user"] for r in state["residents"]} == {"user1", "user2"},
              f"/api/state: run {run}, clock {state.get('now')}, both residents")
        m = get(url, "/api/metrics", **{"from": local_date, "to": local_date})
        live = {r["user"]: r for r in m["live"] if r["date"] == local_date and r["run_id"] == run}
        check(set(live) == {"user1", "user2"} and all(r["coverage"] >= 0.9 and METRICS <= set(r["metrics"])
                                                      for r in live.values()),
              f"/api/metrics: {local_date} of run {run} for "
              + ", ".join(f"{u} {r['coverage']:.0%} recorded" for u, r in sorted(live.items())))
        a = get(url, "/api/alerts")
        check("active" in a and "recent" in a, f"/api/alerts: {len(a['active'])} active, {len(a['recent'])} recent")
        # a new subscriber gets the residents' state at once: the broker retained it
        def on_state(client, userdata, msg):
            if msg.retain:
                with lock:
                    retained[msg.topic] = json.loads(msg.payload)

        late = Connection(broker, "e2e-late", subscribe=[twin.resident("+")], on_message=on_state).start()
        time.sleep(3)
        late.stop()
        with lock:
            got = {t for t, p in retained.items() if p.get("run_id") == run}
        check(all(twin.resident(u) in got for u in ("user1", "user2")),
              f"MQTT {twin.resident('+')}: retained, run {run}, for " + ", ".join(sorted(t.split('/')[-2] for t in got)))
        span = [get(url, "/api/validation/span", run_id=run, user=u, start=t0.isoformat(),
                    end=(t0 + timedelta(days=1)).isoformat()) for u in ("user1", "user2")]
        n = sum(s["estimated_minutes"] for s in span)
        top = sum((s["top_right"] or 0) * s["estimated_minutes"] for s in span) / n if n else 0.0
        check(n >= 2800 and abs(top - SMOKE_TOP_RIGHT) <= TOLERANCE,
              f"/api/validation/span: best guess right {top:.1%} of {n} labelled minutes "
              f"(ML smoke check: {SMOKE_TOP_RIGHT:.1%} of 2880, tolerance {TOLERANCE:.0%})")
        v = get(url, "/api/validation")
        check(v["note"].startswith("Evaluation only") and v["days"], f"/api/validation: {len(v['days'])} stored days")
    except (OSError, KeyError, ValueError) as exc:
        check(False, f"{url} answered wrongly: {exc!r}")
    finally:
        conn.publish(ctl, {"action": "speed", "value": old.get("speed", 60)})
        conn.publish(ctl, {"action": "seek", "day": old.get("day") or args.day})
        conn.publish(ctl, {"action": "pause" if old.get("paused") else "resume"})
        time.sleep(2)
        conn.stop()
    failed = [w for ok, w in results if not ok]
    print(f"{len(results) - len(failed)} of {len(results)} checks passed; replay back at day {old.get('day')}, "
          f"{old.get('speed')}x")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
