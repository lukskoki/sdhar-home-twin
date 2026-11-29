"""The services: MQTT messages in the replay's format, the clock rules, the HTTP side, and the
whole chain replay -> messages -> model service giving the same estimates as the model offline."""
import json
import threading

import numpy as np
import pandas as pd
import pytest

from ml.predict import ActivityModel
from ml.schema import LABELS_FILE, USERS, iso, utc_ns
from ml.service.bus import Topics, activity_message, dumps, event_message
from ml.service.core import ActivityService, event_row
from ml.service.mqtt import handle
from ml.service.replay import Replayer, truth_changes

SHORT = "short history"


@pytest.fixture(scope="module")
def model(model_dir):
    return ActivityModel.load(model_dir)


@pytest.fixture(scope="module")
def labels():
    if not LABELS_FILE.exists():
        pytest.skip("run python -m ml.data first")
    lb = pd.read_parquet(LABELS_FILE)
    lb["start"], lb["end"] = utc_ns(lb["start"]), utc_ns(lb["end"])
    return lb


class FakeConn:
    """Stands in for the broker connection: keeps what was published, as JSON goes over the wire."""

    def __init__(self):
        self.sent = []
        self.connected = threading.Event()
        self.connected.set()

    def publish(self, topic, payload, retain=False):
        self.sent.append((topic, json.loads(dumps(payload)), retain))


def without_short(ws):
    return [w for w in ws if not w.startswith(SHORT)]


def assert_same(live: list[dict], ref: pd.DataFrame):
    got = {(e["user"], e["minute"]): e for e in live}
    assert len(ref) and set(got) == set(zip(ref["user"], ref["minute"]))
    for r in ref.to_dict("records"):
        e = got[(r["user"], r["minute"])]
        for k in ("activity", "model_activity", "status", "group"):
            assert e[k] == r[k], (k, r["user"], r["minute"])
        assert abs(e["confidence"] - r["confidence"]) < 1e-9
        assert without_short(e["warnings"]) == r["warnings"]


def test_event_messages_read_back_as_the_same_event():
    t = Topics("home")
    ts = pd.Timestamp("2022-06-10 07:00:01.123456", tz="UTC")
    for args in [("user1", "presence", "kitchen", 1.44, "kitchen"), ("user2", "bpm", None, 71.0, None),
                 ("c2", "contact", "bathroom", 0.0, "open"), ("p1", "power", "kitchen", float("nan"), None)]:
        topic, payload = event_message(t, ts, *args)
        svc = ActivityService.__new__(ActivityService)          # only the buffer is needed here
        rows = []
        svc.add_event = lambda *a: rows.append(event_row(*a))
        assert handle(svc, topic, dumps(payload), t) == "event"
        sid, kind, room, value, state = args
        assert rows[0][:3] == (ts, sid, kind)
        assert rows[0][3] == room or kind in ("bpm", "steps")
        assert rows[0][4] == (None if value != value else value)


def test_handle_ignores_what_is_not_for_it():
    svc = ActivityService.__new__(ActivityService)
    t = Topics("home")
    assert handle(svc, "other/sensors/contact/c1", "{}", t) == "ignored"
    assert handle(svc, "home/residents/user1/activity", json.dumps({"ts": "x"}), t) == "ignored"
    assert handle(svc, "home/residents/user1/true_activity", json.dumps({"ts": "x"}), t) == "ignored"
    with pytest.raises((ValueError, TypeError, KeyError)):
        handle(svc, "home/sensors/contact/c1", "not json", t)
    with pytest.raises((ValueError, TypeError, KeyError)):
        handle(svc, "home/sensors/contact/c1", "[1, 2]", t)


def test_truth_changes_mark_gaps():
    lb = pd.DataFrame({"user": ["user1"] * 3,
                       "start": pd.to_datetime(["2022-06-10 07:00", "2022-06-10 07:30", "2022-06-10 09:00"], utc=True),
                       "end": pd.to_datetime(["2022-06-10 07:30", "2022-06-10 08:00", "2022-06-10 10:00"], utc=True),
                       "activity": ["EAT", "READ", "SLEEP"]})
    tc = truth_changes(lb)
    assert tc["activity"].tolist() == ["EAT", "READ", None, "SLEEP", None]
    assert tc["t"].dt.strftime("%H:%M").tolist() == ["07:00", "07:30", "08:00", "09:00", "10:00"]


def test_replay_to_service_equals_the_model_offline(model, events, labels):
    """Replayer -> MQTT messages (as JSON) -> handle -> ActivityService, clock ticks of 2.5 min
    (300x at two clock messages a second), compared with predict_frame on the same events."""
    day = events[events["day"] == 49]
    conn = FakeConn()
    r = Replayer(day, labels, conn, Topics("home"), speed=300, days=(49, 49))
    t0 = pd.Timestamp("2022-06-10 07:00", tz="UTC")
    t_end = pd.Timestamp("2022-06-10 09:30", tz="UTC")
    r.seek(t0.value)                                  # 7 h after the start of the day: a seek
    sim = t0.value
    while sim < t_end.value:
        sim = min(sim + 150 * 10**9, t_end.value)
        r.advance_to(sim)
        r.publish_clock()

    live: list[dict] = []
    svc = ActivityService(model, on_estimates=live.extend)
    for topic, payload, retain in conn.sent:
        handle(svc, topic, payload, Topics("home"))
    assert svc.seeks == 1
    live = [e for e in live if pd.Timestamp(e["minute"]) >= t0]

    ev = day[(day["ts"] >= t0) & (day["ts"] <= t_end)]
    ref = model.predict_frame(ev, pd.date_range(t0, t_end, freq="1min"))
    assert_same(live, ref)
    assert any(SHORT in w for e in live for w in e["warnings"])      # the first 240 min say so
    assert {e["status"] for e in live} >= {"no data", "ok"}

    # every message is valid JSON with the documented fields, and the clock comes after the events
    clocks = [i for i, (t, _, _) in enumerate(conn.sent) if t == "home/replay/clock"]
    for i in clocks[1:]:
        now = pd.Timestamp(conn.sent[i][1]["sim_ts"])
        assert all(pd.Timestamp(p["ts"]) <= now for t, p, _ in conn.sent[:i] if "/sensors/" in t or "/location" in t)
    truth = [p for t, p, _ in conn.sent if t.endswith("/true_activity")]
    assert truth and {"ts", "user", "activity"} == set(truth[0])
    msg = activity_message(live[-1])
    assert msg["ts"] == msg["minute"] and msg["probs"] == msg["top3"] and json.loads(dumps(msg)) == msg


def test_seek_publishes_the_clock_first(events, labels):
    conn = FakeConn()
    r = Replayer(events[events["day"].between(50, 51)], labels, conn, Topics("dte"), speed=60, days=(50, 51))
    conn.sent.clear()
    r.seek_day(51)
    topic, payload, retain = conn.sent[0]
    assert topic == "dte/replay/clock" and retain and payload["day"] == 51 and payload["sim_ts"].endswith("T00:00:00.000000Z")
    # then what each resident is doing at that moment (a label from the evening before), retained
    truth = {t: p for t, p, _ in conn.sent[1:]}
    assert set(truth) == {f"dte/residents/{u}/true_activity" for u in USERS}
    assert all(p["activity"] and pd.Timestamp(p["ts"]) < pd.Timestamp(payload["sim_ts"]) for p in truth.values())
    assert all(ret for _, _, ret in conn.sent)


def test_clock_rules(model, events):
    """First clock: estimate its minute. Then every passed minute once. A jump back, or more than
    6 h ahead, starts afresh; the events of the new position that came just before stay."""
    svc = ActivityService(model)
    t = pd.Timestamp("2022-06-10 07:00", tz="UTC")
    for e in events[(events["ts"] > t - pd.Timedelta(minutes=30)) & (events["ts"] <= t)].itertuples():
        svc.add_event(e.ts, e.sensor_id, e.sensor_type, e.room, e.value, e.state)
    first = svc.clock(t + pd.Timedelta(seconds=20))
    assert [e["minute"] for e in first] == [iso(t)] * len(USERS)
    assert svc.clock(t + pd.Timedelta(seconds=50)) == []                  # same minute
    three = svc.clock(t + pd.Timedelta(minutes=3, seconds=5))
    assert len(three) == 3 * len(USERS) and three[-1]["minute"] == iso(t + pd.Timedelta(minutes=3))
    assert svc.latest["user1"]["minute"] == three[-1]["minute"]
    assert svc.seeks == 0 and svc.minutes_estimated == 4
    assert svc.clock(t + pd.Timedelta(hours=5)) and svc.seeks == 0        # 5 h ahead: catch up
    back = t - pd.Timedelta(days=1)
    svc.add_event(back + pd.Timedelta(seconds=30), "c1", "contact", None, 1.0, "closed")
    assert len(svc.clock(back + pd.Timedelta(seconds=40))) == len(USERS) and svc.seeks == 1
    assert [r[1] for r in svc.live.buffer.rows] == ["c1"]                 # only the new position's event
    svc.clock(back + pd.Timedelta(hours=7))
    assert svc.seeks == 2
    with pytest.raises(ValueError):
        svc.clock("not a time")


def test_http_side(model, events):
    pytest.importorskip("httpx")
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from ml.service.api import create_app
    svc = ActivityService(model)
    api = TestClient(create_app(svc))
    assert api.get("/health").json()["model_version"] == model.version
    assert api.get("/model").json()["unknown_below"] == model.tau
    assert api.get("/activity/user1").status_code == 404

    t = pd.Timestamp("2022-06-10 07:00", tz="UTC")
    ev = events[(events["ts"] > t - pd.Timedelta(hours=4)) & (events["ts"] <= t + pd.Timedelta(minutes=5))]
    body = [{"ts": e.ts.isoformat(), "sensor_id": str(e.sensor_id), "sensor_type": str(e.sensor_type),
             "room": None if pd.isna(e.room) else str(e.room), "value": float(e.value),
             "state": None if pd.isna(e.state) else str(e.state)} for e in ev.itertuples()]
    early = [b for b in body if pd.Timestamp(b["ts"]) <= t]
    assert api.post("/events", json=early).json() == {"added": len(early)}
    assert len(api.post("/clock", json={"now": t.isoformat()}).json()["estimates"]) == len(USERS)
    assert api.post("/events", json=[b for b in body if pd.Timestamp(b["ts"]) > t]).status_code == 200
    out = api.post("/clock", json={"now": (t + pd.Timedelta(minutes=5)).isoformat()}).json()["estimates"]
    assert len(out) == 5 * len(USERS)
    latest = api.get("/activity").json()
    assert latest["clock"] == iso(t + pd.Timedelta(minutes=5))
    assert {e["user"] for e in latest["residents"]} == set(USERS)

    minutes = pd.date_range(t, periods=6, freq="1min")
    pred = api.post("/predict", json={"events": body, "minutes": [m.isoformat() for m in minutes]})
    ref = model.predict_frame(ev, minutes)
    assert [e["activity"] for e in pred.json()["estimates"]] == ref["activity"].tolist()
    assert np.allclose([e["confidence"] for e in pred.json()["estimates"]], ref["confidence"])

    assert api.post("/events", json=[{**body[0], "ts": "yesterday-ish"}]).status_code == 422
    assert api.post("/clock", json={"now": "soon"}).status_code == 422
    assert api.post("/reset").json() == {"reset": True} and api.get("/activity").json()["residents"] == []
