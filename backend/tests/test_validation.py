"""Validation (backend/validation.py): evaluation only, the one reader of the labels."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend import validation as V
from backend.tests.test_metrics import D, RULES, a_night, put, utc, whole_record
from backend.twin.state import ESTIMATED, LIKELY_OUT, OBSERVED
from backend.twin import metrics as M

MIN = timedelta(minutes=1)


def labels_from(spans):
    """[(start, end, activity)] -> label changes, None between spans."""
    changes = []
    for start, end, act in spans:
        changes += [(start, act), (end, None)]
    return V.Labels(changes)


def est(minute, activity="EAT", status="ok", model=None):
    return {"minute": minute, "activity": activity if status == "ok" else "UNKNOWN",
            "model_activity": model or activity, "status": status}


# ---- labels ----

def test_a_minutes_label_is_the_newest_change_at_or_before_it():
    t = utc(8)
    lab = labels_from([(t, t + 3 * MIN, "EAT")])
    assert [lab.at(t - MIN), lab.at(t), lab.at(t + 2 * MIN), lab.at(t + 3 * MIN)] == [None, "EAT", "EAT", None]


# ---- accuracy ----

def test_score_counts_unknown_as_wrong_and_separates_sure_minutes_and_the_top_guess():
    t = utc(8)
    lab = labels_from([(t, t + 10 * MIN, "EAT")])
    rows = [est(t), est(t + MIN), est(t + 2 * MIN, "COOK"),                  # 2 right, 1 wrong, all sure
            est(t + 3 * MIN, status="low confidence", model="EAT"),          # UNKNOWN; its best guess right
            {"minute": t + 4 * MIN, "activity": None, "model_activity": None, "status": None},   # no estimate
            est(t + 20 * MIN, "SLEEP")]                                       # not labelled: left out
    s = V.score(rows, lab)
    assert s["labelled_minutes"] == 5 and s["estimated_minutes"] == 4 and s["no_estimate_minutes"] == 1
    assert s["shown_right"] == 0.5 and s["sure_right"] == round(2 / 3, 4) and s["top_right"] == 0.75
    assert s["unknown"] == 0.25 and s["sure_minutes"] == 3


def test_nothing_labelled_gives_no_accuracy_not_zero():
    s = V.score([est(utc(8))], V.Labels([]))
    assert s["shown_right"] is None and s["labelled_minutes"] == 0


def test_the_confusion_matrix_counts_label_by_shown_activity():
    t = utc(8)
    lab = labels_from([(t, t + 4 * MIN, "EAT")])
    rows = [est(t), est(t + MIN, "COOK"), est(t + 2 * MIN, status="low confidence"), est(t + 3 * MIN)]
    assert V.confusion(rows, lab) == {"EAT": {"EAT": 2, "COOK": 1, "UNKNOWN": 1}}


# ---- metrics from labels vs from the model ----

def test_the_same_metrics_run_on_a_ledger_with_the_labels_in_place():
    rows = whole_record()                                                    # WATCH TV all day, sure
    a_night(rows)                                                            # the model: asleep 23:00-06:30
    put(rows, utc(10), utc(10, 30), activity="EAT")                          # the model: one meal
    ledger = list(rows.values())
    lo, hi = M.rows_span(D, RULES)
    lab = labels_from([(lo, utc(21, 30, day=9), "WATCH TV"), (utc(21, 30, day=9), utc(4, 30), "SLEEP"),
                       (utc(4, 30), utc(10), "WATCH TV"), (utc(10), utc(10, 20), "EAT"),
                       (utc(10, 20), utc(12), "WATCH TV"), (utc(12), utc(12, 15), "EAT"),
                       (utc(12, 15), hi, "WATCH TV")])
    truth = M.daily("user1", D, V.truth_ledger(ledger, lab), [], RULES)["metrics"]
    model = M.daily("user1", D, ledger, [], RULES)["metrics"]
    loc = V.location({r["minute"]: r for r in ledger}, *M.day_span(D), truth, lab)
    got = {c["metric"]: c for c in V.compare(model, truth, loc)}
    assert got["meals"]["from_labels"] == 2 and got["meals"]["from_twin"] == 1 and got["meals"]["difference"] == -1
    assert got["sleep"]["from_labels"] == 7.0 and got["sleep"]["from_twin"] == 7.5 and got["sleep"]["difference"] == 0.5
    assert got["night_bathroom_visits"]["from_labels"] == 0                     # the labelled episodes, not BLE
    assert got["time_out_of_home"]["source"].startswith("BLE away + hall rule")
    assert set(got) == {"sleep", "night_bathroom_visits", "meals", "medication", "time_out_of_home", "out_home"}


def test_minutes_without_a_label_are_not_turned_into_activities():
    t = utc(8)
    rows = V.truth_ledger([est(t), est(t + MIN)], labels_from([(t, t + MIN, "EAT")]))
    assert [(r["activity"], r["status"]) for r in rows] == [("EAT", "ok"), (None, "not labelled")]


# ---- the boundary: nothing else reads the labels ----

def test_only_validation_reads_the_truth_table():
    root = Path(__file__).resolve().parents[1]
    readers = sorted(str(p.relative_to(root)) for p in root.rglob("*.py")
                     if "tests" not in p.parts and "FROM truth" in p.read_text())
    assert readers == ["validation.py"]


def test_spans_parse_short_and_store_forms():
    assert V.normal_ts("2022-06-10T00:00Z") == "2022-06-10T00:00:00.000000Z"
    assert V.normal_ts("2022-06-10T00:00:00.000000Z") == "2022-06-10T00:00:00.000000Z"


# ---- through the service and the API ----

def test_the_api_reports_per_day_and_over_a_span(tmp_path, limits):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from backend.api import create_app
    from backend.service import TwinService
    from backend.store import Store, daily_rows
    from backend.tests.test_service import feed

    service = TwinService(limits, Store(tmp_path / "twin.sqlite"))
    feed(service)                                         # the model says COOK, the labels EAT, 3 minutes
    service.refresh_metrics(service.state)
    service.store.commit()
    before = daily_rows(service.store.path)
    client = TestClient(create_app(service))
    body = client.get("/api/validation").json()
    assert body["note"].startswith("Evaluation only")
    day = [d for d in body["days"] if d["user"] == "user1"][0]
    assert day["accuracy"]["estimated_minutes"] == 3 and day["accuracy"]["shown_right"] == 0.0
    assert body["confusion"]["user1"] == {"EAT": {"COOK": 3}} == body["confusion"]["all"]
    assert body["classes"][-1] == "UNKNOWN" and "EAT" in body["classes"]
    span = client.get("/api/validation/span", params={"run_id": service.state.run_id, "user": "user1",
                                                      "start": "2022-06-10T08:00Z", "end": "2022-06-10T09:00Z"}).json()
    assert span["estimated_minutes"] == 3 and span["top_right"] == 0.0
    assert client.get("/api/validation/span", params={"run_id": 1, "user": "user1", "start": "x", "end": "y"}).status_code == 400
    assert daily_rows(service.store.path) == before        # validation stores nothing


# ---- location (BLE) against the labels ----

def test_out_of_home_precision_and_recall_per_ble_reading():
    rows = whole_record()                                                    # at home, BLE in the living room
    put(rows, utc(8), utc(9), room="away", prov=OBSERVED)                    # BLE away 60 min
    put(rows, utc(9), utc(11), room=LIKELY_OUT, prov=ESTIMATED)              # the hall rule: likely out 120 min
    put(rows, utc(11), utc(11, 30), room=None, prov="unknown")              # nobody can say: 30 min
    lo, hi = M.rows_span(D, RULES)
    # the labels: out 08:30-11:30 (180 min); at home otherwise
    lab = labels_from([(lo, utc(8, 30), "WATCH TV"), (utc(8, 30), utc(11, 30), "OUT HOME"), (utc(11, 30), hi, "WATCH TV")])
    loc = V.location_day("user1", D, list(rows.values()), lab, RULES)
    away, likely, either = (loc["out_minutes"][k] for k in ("away", "likely_out", "either"))
    assert (away["tp"], away["fp"], away["fn"]) == (30, 30, 150) and away["precision"] == 0.5 and away["recall"] == round(30 / 180, 4)
    assert (likely["tp"], likely["fp"], likely["fn"]) == (120, 0, 60) and likely["precision"] == 1.0
    assert (either["tp"], either["fp"], either["fn"]) == (150, 30, 30)
    assert loc["labelled_out_minutes"] == 180 and loc["unobserved_out_minutes"] == 30
    assert loc["time_out"]["from_twin"] == 180 and loc["time_out"]["from_labels"] == 180   # same total, different minutes
    assert loc["time_out"]["observed_min"] == 60 and loc["time_out"]["estimated_min"] == 120


def test_time_out_is_compared_over_labelled_minutes_only():
    rows = whole_record()
    put(rows, utc(8), utc(20), room=LIKELY_OUT, prov=ESTIMATED)              # the twin: likely out 12 h
    lo, hi = M.rows_span(D, RULES)
    lab = labels_from([(lo, utc(8), "WATCH TV"), (utc(8), utc(10), "OUT HOME")])   # labels stop at 10:00 UTC
    t = V.location_day("user1", D, list(rows.values()), lab, RULES)["time_out"]
    assert (t["from_twin"], t["from_labels"]) == (120, 120)                 # not 720 against 120
    assert t["labelled_minutes"] == (utc(10) - M.day_span(D)[0]) // MIN


def test_unrecorded_or_unlabelled_minutes_are_not_counted():
    rows = {m: r for m, r in whole_record().items() if m < utc(12)}         # recorded until 12:00 UTC only
    lo, hi = M.rows_span(D, RULES)
    lab = labels_from([(lo, utc(10), "WATCH TV"), (utc(14), hi, "OUT HOME")])   # 10:00-14:00 not labelled
    either = V.location_day("user1", D, list(rows.values()), lab, RULES)["out_minutes"]["either"]
    assert either["tp"] + either["fp"] + either["fn"] + either["tn"] == (utc(10) - M.day_span(D)[0]) // MIN
    assert either["precision"] is None and either["recall"] is None                # never 0 for "undefined"


def test_night_bathroom_from_ble_inside_the_labelled_sleep_span():
    rows = whole_record()
    a_night(rows)                                                            # the model: asleep 23:00-06:30
    put(rows, utc(1), utc(1, 3), activity="SLEEP", room="bathroom")          # BLE: bathroom 03:00-03:03 local
    put(rows, utc(3), utc(3, 2), activity="SLEEP", room="bathroom")          # and 05:00-05:02
    lo, hi = M.rows_span(D, RULES)
    # the labels: asleep 23:30-06:00 local, one labelled bathroom episode at 03:00 local; the 05:00 one unlabelled
    lab = labels_from([(lo, utc(21, 30, day=9), "WATCH TV"), (utc(21, 30, day=9), utc(1), "SLEEP"),
                       (utc(1), utc(1, 4), "BATHROOM ACTIVITY"), (utc(1, 4), utc(4), "SLEEP"), (utc(4), hi, "WATCH TV")])
    nb = V.location_day("user1", D, list(rows.values()), lab, RULES)["night_bathroom"]
    assert nb["from_labels"] == 1 and nb["from_ble"] == 2
    assert nb["span"] == [V.iso(utc(21, 30, day=9)), V.iso(utc(4))]


def test_a_night_without_a_labelled_sleep_span_has_no_bathroom_check():
    rows = whole_record()
    lo, hi = M.rows_span(D, RULES)
    assert V.location_day("user1", D, list(rows.values()), labels_from([(lo, hi, "WATCH TV")]), RULES)["night_bathroom"] is None


def test_summing_days_adds_minutes_and_counts_agreeing_nights():
    one = {"out_minutes": {k: {"tp": 10, "fp": 0, "fn": 10, "tn": 100} for k in V.PREDICTORS},
           "labelled_out_minutes": 20, "unobserved_out_minutes": 5,
           "night_bathroom": {"from_ble": 1, "from_labels": 1}, "time_out": {"from_twin": 100, "from_labels": 110}}
    two = {**one, "night_bathroom": {"from_ble": 2, "from_labels": 1}, "time_out": {"from_twin": 100, "from_labels": 160}}
    s = V.sum_location([one, two])
    assert s["out_minutes"]["away"]["tp"] == 20 and s["out_minutes"]["away"]["recall"] == 0.5
    assert s["night_bathroom"] == {"nights": 2, "same": 1, "from_ble": 3, "from_labels": 2}
    assert s["time_out"] == {"days": 2, "within_15_min": 1, "mean_difference_min": -35.0}
