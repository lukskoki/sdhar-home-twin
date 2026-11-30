"""The service without a broker: MQTT payloads in, SQLite and the API out."""
from __future__ import annotations

import json
import sqlite3

import pytest

from backend.service import TwinService
from backend.store import Store
from backend.tests.helpers import at

pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from backend.api import create_app  # noqa: E402


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@pytest.fixture
def service(tmp_path, limits):
    return TwinService(limits, Store(tmp_path / "twin.sqlite"))


def feed(service, minutes=3, labels=True):
    service.handle("home/replay/clock", json.dumps({"sim_ts": iso(at(0)), "speed": 60, "day": 49, "paused": False}))
    for m in range(minutes):
        service.handle("home/residents/user1/location", json.dumps({"ts": iso(at(m, 10)), "room": "kitchen"}))
        service.handle("home/sensors/contact/c6", json.dumps({"ts": iso(at(m, 20)), "value": 0.0, "state": "open"}))
        service.handle("home/replay/clock", json.dumps({"sim_ts": iso(at(m + 1, 1)), "speed": 60, "day": 49}))
        service.handle("home/residents/user1/activity", json.dumps({
            "ts": iso(at(m + 1)), "minute": iso(at(m + 1)), "user": "user1", "activity": "COOK",
            "model_activity": "COOK", "confidence": 0.7, "group": "FOOD", "top3": {"COOK": 0.7},
            "status": "ok", "warnings": [], "model_version": "t"}))
        if labels:
            service.handle("home/residents/user1/true_activity", json.dumps({"ts": iso(at(m, 5)), "activity": "EAT"}))


def test_messages_reach_the_ledger_and_truth_stays_apart(service):
    feed(service)
    service.store.commit()                    # the service commits at every clock message; the last estimate came after
    db = sqlite3.connect(service.store.path)
    rows = db.execute("SELECT minute, room, activity FROM ledger WHERE user='user1' ORDER BY minute").fetchall()
    assert rows == [(iso(at(1)), "kitchen", "COOK"), (iso(at(2)), "kitchen", "COOK"), (iso(at(3)), "kitchen", "COOK")]
    assert db.execute("SELECT COUNT(*) FROM truth").fetchone()[0] == 3
    assert service.state.residents["user1"].estimate.activity == "COOK"   # not the label EAT


def test_state_without_labels_is_the_same(service, tmp_path, limits):
    feed(service)
    other = TwinService(limits, Store(tmp_path / "other.sqlite"))
    feed(other, labels=False)                 # the same stream without the labels
    assert (service.truth, other.truth) == (3, 0)
    from backend.twin import views
    a, b = views.state(service.state), views.state(other.state)
    assert a == b


def test_api_serves_state_status_and_limits(service):
    feed(service)
    client = TestClient(create_app(service))
    s = client.get("/api/state").json()
    assert s["run_id"] == 1 and s["tz"] == "Europe/Madrid"
    u1 = next(r for r in s["residents"] if r["user"] == "user1")
    assert u1["location"] == {"value": "kitchen", "provenance": "observed", "ts": iso(at(2, 10))}
    assert u1["estimate"]["provenance"] == "estimated"
    assert client.get("/api/status").json()["truth_messages"] == 3
    assert client.get("/api/limits").json()["house_gap_s"] == 1800.0
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "state"
    assert "SDHAR-HOME twin" in client.get("/").text


def test_a_bad_message_raises_for_the_worker_to_count(service):
    with pytest.raises((ValueError, KeyError, TypeError)):
        service.handle("home/replay/clock", "not json")


def test_metrics_are_stored_per_local_day_and_served(service):
    feed(service)
    service.refresh_metrics(service.state)
    service.store.commit()
    client = TestClient(create_app(service))
    body = client.get("/api/metrics", params={"user": "user1"}).json()
    (day,) = body["days"]
    assert day["date"] == "2022-06-10" and day["run_id"] == service.state.run_id
    assert day["coverage"] == round(3 / 1440, 3)
    assert day["metrics"]["meals"]["value"] == 0 and day["metrics"]["meals"]["note"].startswith("at least")
    assert [r["date"] for r in body["live"]] == ["2022-06-10"]
    assert service.metrics_version >= 1
    # every recorded minute is in the model's short history: the run started 3 minutes ago
    assert day["short_history_minutes"] == 3 and day["short_history"]["lookback_min"] == 240


def test_metrics_without_labels_are_the_same(service, tmp_path, limits):
    feed(service)
    other = TwinService(limits, Store(tmp_path / "other.sqlite"))
    feed(other, labels=False)
    a, b = service.refresh_metrics(service.state), other.refresh_metrics(other.state)
    assert a == b and a


def test_a_new_run_stores_the_old_runs_days_first(service):
    feed(service)
    service.handle("home/replay/clock", json.dumps({"sim_ts": iso(at(-60)), "speed": 60, "day": 49}))   # seek back
    assert service.state.run_id == 2
    service.store.commit()
    from backend.store import daily_rows
    assert [d["run_id"] for d in daily_rows(service.store.path, "user1")] == [1]
