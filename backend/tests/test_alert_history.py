"""The stored alert history: every alert of the stored days, in the carer's words, and no alert
left active by a run whose state is gone."""
from __future__ import annotations

import json
import sqlite3

import pytest

from backend.service import TwinService
from backend.store import ALERTS, Store, alert_history
from backend.tests.helpers import at
from backend.twin import views

pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from backend.api import create_app  # noqa: E402


def put_alert(store, id, run_id, kind="meal_not_confirmed", user="user2", activity="EAT",
              since="2022-06-14T06:08:36.000000Z", status="expired", resolution="not seen later; the next window opened at 08:08",
              confidence="low", reasons=("model unsure for 27 min",), title="Meal not confirmed"):
    store.conn.execute(ALERTS, (id, run_id, kind, "alert", "warning", title, "text", confidence, json.dumps(list(reasons)),
                                user, None, activity, since, None, since, status, None, resolution))


def put_day(store, user, date, run_id):
    store.put_daily({"user": user, "date": date, "coverage": 1.0, "metrics": {}}, run_id, at(0))


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def clock(service, t, day=49):
    service.handle("home/replay/clock", json.dumps({"sim_ts": iso(t), "speed": 60, "day": day}))


def status_of(store, id):
    with sqlite3.connect(store.path) as c:
        return c.execute("SELECT status, resolution, resolved_at FROM alerts WHERE id = ?", (id,)).fetchone()


# ---- 3: no alert stays active after its run ----

def test_on_startup_alerts_left_active_by_earlier_runs_are_closed(tmp_path, limits):
    store = Store(tmp_path / "twin.sqlite")
    store.conn.execute("INSERT INTO runs (run_id, sim_start, wall_start) VALUES (10, ?, ?)", (iso(at(0)), iso(at(0))))
    store.conn.execute("INSERT INTO ledger (run_id, user, minute) VALUES (10, 'user1', ?)", (iso(at(90)),))
    put_alert(store, "user1-eat-1@2022-06-11", 10, user="user1", since="2022-06-11T03:56:18.000000Z",
              status="active", resolution=None)
    store.commit()
    service = TwinService(limits, store)                     # a restart
    st, why, when = status_of(store, "user1-eat-1@2022-06-11")
    assert (st, why) == ("closed", views.RUN_ENDED) and when == iso(at(90))   # at the run's last minute
    assert views.alert_outcome({"status": st, "resolution": why}) == "closed: run ended"
    body = TestClient(create_app(service)).get("/api/alerts", params={"status": "active"}).json()
    assert body["alerts"] == []


def test_a_new_run_closes_the_earlier_runs_open_alerts(tmp_path, limits):
    store = Store(tmp_path / "twin.sqlite")
    service = TwinService(limits, store)
    clock(service, at(0))
    run1 = service.state.run_id
    put_alert(store, "stale-from-run-1", run1, status="active", resolution=None)
    clock(service, at(1))
    assert status_of(store, "stale-from-run-1")[0] == "active"            # same run: left alone
    before = service.alerts_changes
    clock(service, at(-600))                                               # a seek back: a new run
    assert service.state.run_id == run1 + 1
    assert status_of(store, "stale-from-run-1")[:2] == ("closed", views.RUN_ENDED)
    assert service.alerts_changes > before


# ---- 1 and 2: the history of the stored days ----

def test_the_history_holds_every_alert_of_the_stored_days_in_words(tmp_path, limits):
    store = Store(tmp_path / "twin.sqlite")
    put_day(store, "user2", "2022-06-14", 59)
    put_day(store, "user1", "2022-06-14", 59)
    put_day(store, "user1", "2022-06-11", 59)
    put_alert(store, "user2-eat-1@2022-06-14", 59)                                     # breakfast, expired
    put_alert(store, "user2-take-meds-2@2022-06-14", 59, kind="medication_not_confirmed", activity="TAKE MEDS",
              since="2022-06-14T20:51:24.000000Z", status="resolved", resolution="seen later at 23:30",
              title="Medication dose not confirmed")
    put_alert(store, "sensor_stale:v1@2022-06-14", 59, kind="sensor_stale", user=None, activity=None,
              since="2022-06-14T12:00:00.000000Z", status="closed", resolution="the replay jumped (seek or loop)",
              confidence="normal", reasons=(), title="Sensor v1 silent")
    # an older recording of 11 June: its day is not the stored one, so its alert is not history
    put_alert(store, "user1-eat-1@2022-06-11", 10, user="user1", since="2022-06-11T03:56:18.000000Z",
              status="active", resolution=None)
    store.commit()
    got = alert_history(store.path)
    assert [a["id"] for a in got] == ["user2-take-meds-2@2022-06-14", "sensor_stale:v1@2022-06-14",
                                      "user2-eat-1@2022-06-14"]                       # newest first
    meds, stale, eat = got
    assert (eat["date"], eat["label"], eat["outcome"]) == ("2022-06-14", "breakfast not confirmed", "expired: not seen later")
    assert eat["confidence"] == "low" and eat["reasons"] == ["model unsure for 27 min"]
    assert (meds["label"], meds["outcome"]) == ("evening dose not confirmed", "seen later at 23:30")
    assert (stale["label"], stale["outcome"]) == ("Sensor v1 silent", "closed by a jump (seek or loop)")
    assert [a["id"] for a in alert_history(store.path, user="user2")] == [meds["id"], eat["id"]]
    assert alert_history(store.path, start="2022-06-15") == []

    service = TwinService(limits, store)
    client = TestClient(create_app(service))
    body = client.get("/api/alerts/history", params={"user": "user2", "from": "2022-06-14", "to": "2022-06-14"}).json()
    assert [a["label"] for a in body["alerts"]] == ["evening dose not confirmed", "breakfast not confirmed"]
    assert client.get("/api/alerts/history", params={"from": "14.06."}).status_code == 400
    # the day's card: the stored day carries its resident's alerts (not the home's data alerts)
    days = {(d["user"], d["date"]): d for d in client.get("/api/metrics").json()["days"]}
    assert [a["label"] for a in days[("user2", "2022-06-14")]["alerts"]] == ["evening dose not confirmed",
                                                                             "breakfast not confirmed"]
    assert days[("user1", "2022-06-14")]["alerts"] == [] and days[("user1", "2022-06-11")]["alerts"] == []


def test_routine_names_follow_the_window_start():
    assert views.routine_name("EAT", "2022-06-14T06:08:36Z") == "breakfast"      # 08:08 Madrid
    assert views.routine_name("EAT", "2022-06-14T12:56:00Z") == "lunch"          # 14:56
    assert views.routine_name("EAT", "2022-06-14T19:26:00Z") == "dinner"         # 21:26
    assert views.routine_name("TAKE MEDS", "2022-06-14T20:51:00Z") == "evening dose"


def test_a_later_run_keeps_its_own_row_of_the_same_alert(tmp_path):
    """Alert ids repeat across runs (routine@date): a seek back must not move run 1's alert to run 2."""
    store = Store(tmp_path / "twin.sqlite")
    put_alert(store, "user2-eat-1@2022-06-14", 1)
    put_alert(store, "user2-eat-1@2022-06-14", 2, status="active", resolution=None)
    put_day(store, "user2", "2022-06-14", 1)
    store.commit()
    rows = store.conn.execute("SELECT run_id, status FROM alerts ORDER BY run_id").fetchall()
    assert [tuple(r) for r in rows] == [(1, "expired"), (2, "active")]
    assert [a["run_id"] for a in alert_history(store.path)] == [1]


def test_an_older_database_is_rekeyed_on_open(tmp_path):
    path = tmp_path / "old.sqlite"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE alerts (id TEXT PRIMARY KEY, run_id INTEGER, kind TEXT, level TEXT, severity TEXT, "
                 "title TEXT, text TEXT, confidence TEXT, reasons TEXT, user TEXT, sensor TEXT, activity TEXT, since TEXT, "
                 "deadline TEXT, raised_at TEXT, status TEXT, resolved_at TEXT, resolution TEXT)")
    conn.execute("INSERT INTO alerts (id, run_id, kind, status) VALUES ('a@1', 1, 'meal_not_confirmed', 'expired')")
    conn.execute("CREATE TABLE occurrences (routine_id TEXT NOT NULL, start TEXT NOT NULL, run_id INTEGER, user TEXT, "
                 "activity TEXT, level TEXT, deadline TEXT, status TEXT, seen INTEGER, seen_min INTEGER, confidence TEXT, "
                 "reasons TEXT, evaluated_at TEXT, seen_later_at TEXT, PRIMARY KEY (routine_id, start))")
    conn.commit()
    conn.close()
    store = Store(path)
    pk = [r[1] for r in sorted((r for r in store.conn.execute("PRAGMA table_info(alerts)") if r[5]), key=lambda r: r[5])]
    assert pk == ["id", "run_id"]
    assert store.conn.execute("SELECT id, run_id, status FROM alerts").fetchall()[0][:] == ("a@1", 1, "expired")
    put_alert(store, "a@1", 2, status="active")
    assert store.conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 2
