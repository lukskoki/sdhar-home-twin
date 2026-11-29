"""python -m ml.service.smoke: checks a running replay and model service end to end, over MQTT.

It asks the replay to play part of one day fast, collects the model service's estimates from the
broker, and compares them with the model run offline (ml.predict) on the same events: the service
must give the same answer for every minute. It also scores the estimates against the true activity
the replay publishes, the way a backend would. Then the replay goes back to the day and speed it had.

    python -m ml.service.smoke [--day 49] [--hours 24] [--speed 3600]

Needs the broker settings (MQTT_HOST, ...), the replay and the model service running on that
broker, and the replay's data (DTE_DATA_DIR). Exit code 0 when every estimate matches.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time

import pandas as pd

from common.bus import Broker, Connection
from common.schema import EVENTS_FILE, FIRST_DAY, utc_ns
from ml.predict import ActivityModel
from ml.schema import MODEL_DIR, UNKNOWN

SHORT = "short history"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--day", type=int, default=49, help="dataset day to play (default 49)")
    ap.add_argument("--hours", type=float, default=24, help="how much of it, from midnight UTC (default: all)")
    ap.add_argument("--speed", type=float, default=3600, help="replay speed for the check (default 3600)")
    ap.add_argument("--timeout", type=float, default=180, help="seconds to wait for the estimates")
    args = ap.parse_args(argv)

    broker = Broker.from_env()
    topics = broker.topics
    lock = threading.Lock()
    clock: dict = {}
    got: dict = {}
    truth: list = []
    done = threading.Event()
    frozen = threading.Event()             # set once the estimates are collected
    t0 = pd.Timestamp(FIRST_DAY, tz="UTC") + pd.Timedelta(days=args.day - 1)
    t_end = (t0 + pd.Timedelta(hours=min(args.hours, 24)) - pd.Timedelta(minutes=1)).floor("min")
    want = None

    def on_message(client, userdata, msg):
        p = json.loads(msg.payload)
        with lock:
            if frozen.is_set():
                return
            if msg.topic == topics.clock:
                clock.setdefault("first", p)
                clock["last"] = p
            elif msg.retain:                       # old news from before the check
                return
            elif msg.topic.endswith("/true_activity"):
                truth.append((pd.Timestamp(p["ts"]), p["user"], p["activity"]))
            elif msg.topic.endswith("/activity"):
                m = pd.Timestamp(p["minute"])
                if not t0 <= m < t0 + pd.Timedelta(days=1):
                    got.clear()                    # from before the seek to this day
                elif m <= t_end:
                    got[(p["user"], m)] = p
                    if want is not None and len(got) >= want:
                        frozen.set()               # keep exactly these, whatever comes next
                        done.set()

    conn = Connection(broker, "smoke", subscribe=[topics.clock, topics.activity("+"), topics.true_activity("+")],
                      on_message=on_message).start()
    if not conn.connected.wait(15):
        print(f"no broker at {broker.host}:{broker.port}")
        return 2
    deadline = time.time() + 10
    while "first" not in clock and time.time() < deadline:
        time.sleep(0.1)
    if "first" not in clock:
        print(f"no clock on {topics.clock}: is the replay running?")
        return 2
    old = clock["first"]
    first_day, last_day = old.get("days", [args.day, args.day])
    if not first_day <= args.day <= last_day:
        print(f"the replay plays days {first_day}-{last_day}; pick --day in that range")
        return 2

    model = ActivityModel.load(MODEL_DIR)
    ev = pd.read_parquet(EVENTS_FILE)
    ev["ts"] = utc_ns(ev["ts"])
    ev = ev[(ev["ts"] >= t0) & (ev["ts"] <= t_end)].sort_values("ts", kind="stable").reset_index(drop=True)
    minutes = pd.date_range(t0, t_end, freq="1min")
    want = 2 * len(minutes)
    print(f"replay was at {old['sim_ts']} (day {old.get('day')}, {old.get('speed')}x); "
          f"playing day {args.day} 00:00-{t_end:%H:%M} UTC at {args.speed:.0f}x")

    other = args.day + 1 if args.day < last_day else args.day - 1
    ctl = topics.control
    conn.publish(ctl, {"action": "speed", "value": args.speed})
    conn.publish(ctl, {"action": "seek", "day": other})     # two seeks: the service forgets everything
    time.sleep(1)
    conn.publish(ctl, {"action": "seek", "day": args.day})
    conn.publish(ctl, {"action": "resume"})
    started = time.time()
    finished = done.wait(args.timeout)
    took = time.time() - started
    with lock:
        live = dict(got)
        changes = list(truth)
        frozen.set()

    # put the replay back where it was
    conn.publish(ctl, {"action": "speed", "value": old.get("speed", 60)})
    conn.publish(ctl, {"action": "seek", "day": old.get("day", first_day)})
    if old.get("paused"):
        conn.publish(ctl, {"action": "pause"})
    time.sleep(0.5)
    conn.stop()

    if not finished:
        print(f"only {len(live)} of {want} estimates arrived in {args.timeout:.0f} s: "
              "is the model service running on this broker?")
        return 1

    ref = model.predict_frame(ev, minutes)
    bad, max_diff, versions = [], 0.0, set()
    for r in ref.itertuples(index=False):
        e = live[(r.user, pd.Timestamp(r.minute))]
        versions.add(e["model_version"])
        diff = abs(e["confidence"] - r.confidence)
        max_diff = max(max_diff, diff)
        same = (e["activity"] == r.activity and e["model_activity"] == r.model_activity and e["status"] == r.status
                and diff <= 1e-4 and [w for w in e["warnings"] if not w.startswith(SHORT)] == list(r.warnings))
        if not same:
            bad.append((r.user, r.minute, e["activity"], r.activity, e["confidence"], r.confidence))
    print(f"{len(ref)} estimates in {took:.1f} s from the service, model {', '.join(sorted(versions))}")
    print(f"same as the model offline: {len(ref) - len(bad)} of {len(ref)} (largest confidence difference {max_diff:.1e})")
    for b in bad[:5]:
        print("  differs:", b)

    tr = pd.DataFrame(changes, columns=["ts", "user", "truth"]).sort_values("ts", kind="stable")
    est = pd.DataFrame([{"user": u, "minute": m, "activity": e["activity"], "model_activity": e["model_activity"]}
                        for (u, m), e in live.items()]).sort_values("minute", kind="stable")
    if len(tr):
        tr["ts"] = utc_ns(tr["ts"])
        est["minute"] = utc_ns(est["minute"])
        both = pd.merge_asof(est, tr.rename(columns={"ts": "minute"}), on="minute", by="user", direction="backward")
        both = both[both["truth"].notna()]
        if len(both):
            unknown = (both["activity"] == UNKNOWN).mean()
            acc = (both["model_activity"] == both["truth"]).mean()
            print(f"against the true activity on the bus: {acc:.1%} of {len(both)} labelled minutes right, "
                  f"{unknown:.1%} shown as UNKNOWN")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
