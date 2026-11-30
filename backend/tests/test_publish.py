"""The home/twin MQTT contract (docs/mqtt.md) and the alert history in SQLite."""
from __future__ import annotations

import json
import pickle
from dataclasses import replace

import pytest

from backend.publish import Publisher, TwinTopics, messages
from backend.service import TwinService
from backend.store import Store, recent_alerts
from backend.tests.helpers import at, ble, clock, run
from backend.tests.test_alerts import EAT, MEDS, day, minute_msgs
from backend.twin.state import initial_state
from backend.twin.transition import transition


@pytest.fixture
def home(limits):
    return initial_state(replace(limits, routines=(EAT, MEDS)))


class FakeConn:
    def __init__(self):
        self.sent = []

    def publish(self, topic, payload, retain=False):
        json.dumps(payload, allow_nan=False)          # every payload must be plain JSON
        self.sent.append((topic, payload, retain))


def test_transition_with_routines_never_changes_the_old_state(home):
    state = transition(home, clock(at(0)))
    msgs = [m for i in range(1, 130) for m in minute_msgs(i, status="low confidence" if 20 <= i < 22 else "ok")]
    for m in msgs:
        before = pickle.dumps(state)
        new = transition(state, m)
        assert pickle.dumps(state) == before, f"{m.kind} changed the old state"
        state = new


def test_a_new_run_publishes_every_retained_topic(home):
    s = transition(home, clock(at(0)))
    got = {(t, r) for t, _, r in messages(s, TwinTopics(), minute_due=False)}
    assert got == {("home/twin/residents/user1/state", True), ("home/twin/residents/user2/state", True),
                   ("home/twin/health", True), ("home/twin/alerts/active", True)}


def test_resident_state_carries_provenance_and_the_wording(home):
    s, _ = run(home, [clock(at(0)), ble(at(1), "user1", "away"), clock(at(2))])
    out = {t: p for t, p, _ in messages(s, TwinTopics(), minute_due=True)}
    u1 = out["home/twin/residents/user1/state"]
    assert u1["ts"] == "2022-06-10T08:02:00.000000Z" and u1["run_id"] == 1
    assert u1["location"]["provenance"] == "observed" and u1["location_label"] == "away · BLE"


def test_alerts_go_out_as_events_and_as_the_retained_active_list(home):
    raised_state = None
    state = transition(home, clock(at(0)))
    for m in [m for i in range(1, 131) for m in minute_msgs(i)]:
        state = transition(state, m)
        if any(a.kind == "meal_not_confirmed" for a in state.outputs.alerts):
            raised_state = state
            break
    out = messages(raised_state, TwinTopics(), minute_due=False)
    events = [p for t, p, r in out if t == "home/twin/alerts"]
    assert events[0]["event"] == "raised" and events[0]["kind"] == "meal_not_confirmed" and not \
        [r for t, p, r in out if t == "home/twin/alerts" and r]
    active = [p for t, p, r in out if t == "home/twin/alerts/active"][0]
    assert any(a["kind"] == "meal_not_confirmed" for a in active["alerts"])


def test_per_minute_topics_are_throttled_in_real_time(home):
    conn, now = FakeConn(), [0.0]
    pub = Publisher(conn, per_s=2.0, clock=lambda: now[0])
    s = transition(home, clock(at(0)))
    for m in range(1, 31):                           # 30 simulated minutes in one real instant
        s = transition(s, clock(at(m)))
        pub.after(s)
    assert sum(t == "home/twin/residents/user1/state" for t, _, _ in conn.sent) == 1
    now[0] = 1.0
    s = transition(s, clock(at(31)))
    pub.after(s)
    assert sum(t == "home/twin/residents/user1/state" for t, _, _ in conn.sent) == 2


def test_alerts_are_stored_and_listed(tmp_path, limits):
    service = TwinService(replace(limits, routines=(EAT, MEDS)), Store(tmp_path / "twin.sqlite"))
    from backend.tests.test_service import iso
    service.handle("home/replay/clock", json.dumps({"sim_ts": iso(at(0)), "speed": 60}))
    for m in [m for i in range(1, 131) for m in minute_msgs(i)]:
        topic = {"clock": "home/replay/clock", "sensor": "home/sensors/movement/m6"}.get(m.kind) or \
            f"home/residents/{m.payload['user']}/{'location' if m.kind == 'location' else m.kind}"
        payload = dict(m.payload)
        if m.kind == "clock":
            payload["sim_ts"] = iso(m.ts)
        else:
            payload["ts"] = iso(m.ts)
            if m.kind == "activity":
                payload["minute"] = iso(m.ts)
        service.handle(topic, json.dumps(payload))
    service.store.commit()
    stored = recent_alerts(service.store.path, status="active")
    assert {a["kind"] for a in stored} >= {"meal_not_confirmed", "medication_not_confirmed"}
    import sqlite3
    occ = sqlite3.connect(service.store.path).execute("SELECT routine_id, status FROM occurrences").fetchall()
    assert ("user1-eat-1", "raised") in occ


def test_each_stored_day_is_one_retained_metrics_message():
    from backend.publish import TwinTopics, metrics_messages
    rows = [{"user": "user1", "date": "2022-06-10", "coverage": 1.0, "metrics": {}},
            {"user": "user2", "date": "2022-06-10", "coverage": 0.5, "metrics": {}}]
    out = metrics_messages(rows, TwinTopics("home"))
    assert [(t, r) for t, _, r in out] == [("home/twin/metrics/user1/2022-06-10", True),
                                           ("home/twin/metrics/user2/2022-06-10", True)]
