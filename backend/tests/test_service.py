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
    page = client.get("/")
    assert "<title>Home Twin</title>" in page.text and 'src="js/main.js"' in page.text   # the care portal, at /
    moved = client.get("/app/", follow_redirects=False)
    assert moved.status_code == 301 and moved.headers["location"] == "/"
    assert client.get("/app/js/main.js", follow_redirects=False).headers["location"] == "/js/main.js"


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
    assert day["metrics_version"] == service.metrics_version == body["metrics_version"]   # stored with the row
    assert day["coverage"] == round(3 / 1440, 3)
    meals = day["metrics"]["meals"]
    assert meals["value"] == 0 and meals["headline"] == "no meal seen" and "at least" not in meals["note"]
    assert "part of the day was unobserved" in meals["note"]
    assert [r["date"] for r in body["live"]] == ["2022-06-10"]
    assert service.metrics_changes >= 1
    # every recorded minute is in the model's short history: the run started 3 minutes ago
    assert day["short_history_minutes"] == 3 and day["short_history"]["lookback_min"] == 240


def test_metrics_from_to_select_the_local_dates(service):
    for d in ("2022-06-10", "2022-06-11", "2022-06-12"):
        for user in ("user1", "user2"):
            service.store.put_daily({"user": user, "date": d, "coverage": 1.0, "metrics": {}}, 1, at(0))
    service.store.commit()
    client = TestClient(create_app(service))

    def dates(**params):
        r = client.get("/api/metrics", params=params)
        assert r.status_code == 200, r.text
        return [(x["date"], x["user"]) for x in r.json()["days"]]

    assert len(dates()) == 6
    assert dates(**{"from": "2022-06-11", "to": "2022-06-11"}) == [("2022-06-11", "user1"), ("2022-06-11", "user2")]
    assert [d for d, _ in dates(**{"from": "2022-06-11"})] == ["2022-06-11"] * 2 + ["2022-06-12"] * 2
    assert dates(to="2022-06-10", user="user2") == [("2022-06-10", "user2")]
    assert dates(start="2022-06-12") == dates(**{"from": "2022-06-12"})            # the older names still work
    for bad in ({"from": "12.06.2022"}, {"to": "2022-6-1x"}, {"from": "2022-06-12", "to": "2022-06-10"},
                {"from": "2022-06-10", "start": "2022-06-11"}):
        assert client.get("/api/metrics", params=bad).status_code == 400, bad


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


def test_a_day_is_recomputed_until_its_after_midnight_window_is_judged(limits):
    # user2's medication window: 22:51 local + 171 min, then the grace and the estimates' wait
    from dataclasses import replace
    from datetime import date, datetime, timedelta, timezone

    from backend.service import metrics_tail, refresh_dates
    from backend.twin.routines import Routine
    late = Routine(id="user2-take-meds-2", user="user2", activity="TAKE MEDS", window_start_min=1371.4,
                   width_min=170.9, seen_min_minutes=1, monitored=True, support=0.77)
    lim = replace(limits, routines=(late,), grace_s=3600, estimate_wait_s=7200)
    tail = metrics_tail(lim, timedelta(minutes=30))
    assert tail == timedelta(minutes=1371.4 + 170.9 - 1440 + 60 + 120 + 30)
    judged = datetime(2022, 6, 14, 1, 45, tzinfo=timezone.utc)      # 03:45 Madrid: the window of 13 June is judged
    assert refresh_dates(judged, tail) == [date(2022, 6, 13), date(2022, 6, 14)]
    no_routine = metrics_tail(replace(lim, routines=()), timedelta(minutes=30))
    assert refresh_dates(judged, no_routine) == [date(2022, 6, 14)]  # the old rule would have stopped at 00:30 UTC


def test_the_page_is_revalidated_so_a_rebuild_is_never_served_from_the_cache(service, tmp_path):
    (tmp_path / "app.js").write_text("// x")
    client = TestClient(create_app(service, frontend=tmp_path))
    assert client.get("/app.js").headers["cache-control"] == "no-cache"
    assert "no-cache" not in client.get("/api/status").headers.get("cache-control", "")


def test_feed_watchdog_notices_a_stopped_feed_on_real_time(tmp_path, limits):
    """The twin's rules run on simulated time, which freezes when nothing arrives; the watchdog
    reads real time, so a dead replay or broker is still noticed."""
    import backend.service as svc
    now = [100.0]
    service = TwinService(limits, Store(tmp_path / "w.sqlite"), wall=lambda: now[0])
    assert service.check_feed() is False                     # nothing yet: not stalled
    feed(service, minutes=1, labels=False)
    now[0] += svc.FEED_STALL_S - 1
    assert service.check_feed() is False
    now[0] += 2
    assert service.check_feed() is True
    st = service.status()["feed"]
    assert st["stalled"] is True and st["last_message_s_ago"] == svc.FEED_STALL_S + 1
    feed(service, minutes=1, labels=False)                   # messages again: recovered
    assert service.check_feed() is False
