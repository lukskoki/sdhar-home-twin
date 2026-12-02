"""The day timeline (backend/twin/timeline.py, GET /api/day): one resident's local day minute by
minute, read the way the care metrics read it."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from backend.service import TwinService
from backend.store import LEDGER_EST, LEDGER_OBS, Store
from backend.tests.test_alert_history import put_alert, put_day
from backend.tests.test_metrics import MIN, row, span, utc
from backend.twin import metrics as M
from backend.twin import timeline
from backend.twin.state import ESTIMATED, LIKELY_OUT, OBSERVED

D = date(2022, 6, 10)
D0, D1 = M.day_span(D)                     # 2022-06-09 22:00 UTC to 2022-06-10 22:00 UTC


def kinds(segs):
    return [(s["from"], s["to"], s["kind"]) for s in segs]


def test_sure_unsure_and_missing_minutes_are_their_own_segments():
    rows = span(D0, D0 + 60 * MIN, activity="SLEEP")                       # 00:00-01:00 sure
    rows += span(D0 + 60 * MIN, D0 + 90 * MIN, activity="EAT", status="low confidence")
    rows += span(D0 + 120 * MIN, D0 + 130 * MIN, activity="EAT", status="no data")
    t = timeline.day(rows, D0, D1)
    assert t["minutes"] == 1440 == t["shown_minutes"]
    assert kinds(t["activity"]) == [(0, 60, "ok"), (60, 90, "low"), (90, 120, "none"), (120, 130, "none"),
                                    (130, 1440, "none")]
    ok, low, gap, nodata, rest = t["activity"]
    assert (ok["activity"], ok["group"]) == ("SLEEP", "SLEEP")
    assert low["activity"] == "EAT"                                          # the model's best guess
    assert gap["why"] == "not recorded" and nodata["why"].startswith("no data")
    assert t["summary"] == {"sure": 60, "unsure": 30, "no_estimate": 1350, "out_observed": 0, "out_estimated": 0,
                            "location_unobserved": 1340}


def test_a_house_gap_is_no_data_in_both_lanes():
    t = timeline.day(span(D0, D0 + 10 * MIN, house_gap=True), D0, D1)
    assert t["activity"][0] == {"from": 0, "to": 10, "kind": "none", "why": "no data from the home"}
    assert t["location"][0] == {"from": 0, "to": 10, "kind": "unobserved", "why": "no data from the home"}


def test_location_lane_follows_the_metrics_whereabouts():
    rows = span(D0, D0 + 10 * MIN, room="away", prov=OBSERVED)
    rows += span(D0 + 10 * MIN, D0 + 25 * MIN, room=LIKELY_OUT, prov=ESTIMATED)
    rows += span(D0 + 25 * MIN, D0 + 30 * MIN, room="kitchen")
    rows += span(D0 + 30 * MIN, D0 + 40 * MIN, room="kitchen", prov="unknown")
    t = timeline.day(rows, D0, D1)
    assert kinds(t["location"])[:4] == [(0, 10, "out_observed"), (10, 25, "out_estimated"), (25, 30, "in"),
                                        (30, 40, "unobserved")]
    # the same minutes as the daily metric counts
    out = M.time_out({r["minute"]: r for r in rows}, M.minutes(D0, D1))
    assert (out["observed_min"], out["estimated_min"]) == (t["summary"]["out_observed"], t["summary"]["out_estimated"])


def test_minutes_after_now_are_left_out_on_the_live_day():
    t = timeline.day(span(D0, D0 + 100 * MIN), D0, D1, until=D0 + 90 * MIN + 30 * MIN / 60)
    assert t["shown_minutes"] == 90 and t["activity"][-1]["to"] == 90


def test_a_25_hour_day_keeps_its_length():
    d0, d1 = M.day_span(date(2022, 10, 30))                                  # summer time ends
    assert timeline.day([], d0, d1)["minutes"] == 1500


# ---- GET /api/day ----

pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from backend.api import create_app  # noqa: E402


def ledger(store, run_id, rows):
    iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    store.conn.executemany(LEDGER_OBS, [(run_id, "user2", iso(r["minute"]), r["room"], r["room_provenance"],
                                         r["detection"], r["reading"], r["house_gap"], 0, r["band_alive"], r["bpm"],
                                         r["settled_room"], None) for r in rows])
    store.conn.executemany(LEDGER_EST, [(run_id, "user2", iso(r["minute"]), r["activity"], r["model_activity"], 0.8,
                                         None, r["status"], "[]") for r in rows])


def test_api_day_serves_the_stored_run_and_the_days_alerts(tmp_path, limits):
    store = Store(tmp_path / "twin.sqlite")
    ledger(store, 3, span(utc(4), utc(5), activity="EAT"))                  # 06:00-07:00 local, run 3
    ledger(store, 4, span(utc(4), utc(6), activity="SLEEP"))                # a later run, not the stored one
    put_day(store, "user2", "2022-06-10", 3)
    put_alert(store, "breakfast", 3, since="2022-06-10T04:08:36.000000Z")
    put_alert(store, "other-run", 4, since="2022-06-10T04:08:36.000000Z")
    put_alert(store, "next-day", 3, since="2022-06-11T04:08:36.000000Z")
    store.commit()
    client = TestClient(create_app(TwinService(limits, store)))
    body = client.get("/api/day", params={"date": "2022-06-10"}).json()
    assert (body["date"], body["live"], body["now"]) == ("2022-06-10", False, None)
    assert body["start"] == "2022-06-09T22:00:00.000000Z"
    u2 = next(r for r in body["residents"] if r["user"] == "user2")
    assert (u2["run_id"], u2["source"]) == (3, "stored")
    assert kinds(u2["activity"]) == [(0, 360, "none"), (360, 420, "ok"), (420, 1440, "none")]
    assert u2["activity"][1]["activity"] == "EAT" and u2["activity"][1]["confidence"] == 0.8
    assert [a["id"] for a in body["alerts"]] == ["breakfast"]
    assert body["alerts"][0]["label"] == "breakfast not confirmed"
    assert client.get("/api/day", params={"date": "10 June"}).status_code == 400


def test_api_day_without_a_stored_row_uses_the_newest_run_that_recorded_it(tmp_path, limits):
    store = Store(tmp_path / "twin.sqlite")
    ledger(store, 2, span(utc(4), utc(5)))
    ledger(store, 5, span(utc(6), utc(7)))
    store.commit()
    body = TestClient(create_app(TwinService(limits, store))).get("/api/day", params={"date": "2022-06-10"}).json()
    u2 = next(r for r in body["residents"] if r["user"] == "user2")
    assert (u2["run_id"], u2["source"]) == (5, "recorded")
    assert u2["summary"]["sure"] == 60


def test_api_day_defaults_to_the_live_day_up_to_now(tmp_path, limits):
    import json
    store = Store(tmp_path / "twin.sqlite")
    service = TwinService(limits, store)
    now = datetime(2022, 6, 10, 10, 30, tzinfo=timezone.utc)                # 12:30 local
    service.handle("home/replay/clock", json.dumps({"sim_ts": now.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                                                    "speed": 60, "day": 49}))
    body = TestClient(create_app(service)).get("/api/day").json()
    assert body["date"] == "2022-06-10" and body["live"] is True and body["now"].startswith("2022-06-10T10:30")
    assert all(r["source"] == "live" and r["shown_minutes"] == 12 * 60 + 30 for r in body["residents"])
