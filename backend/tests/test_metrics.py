"""The daily care metrics (backend/twin/metrics.py), the debounced room (transition) and the daily store's
coverage guard (D6). Synthetic ledger rows: no dataset, no model."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from backend.store import Store, daily_rows
from backend.tests.helpers import at, ble, clock, run
from backend.twin import metrics as M
from backend.twin.state import ESTIMATED, LIKELY_OUT, OBSERVED

D = date(2022, 6, 10)                       # local day: 2022-06-09 22:00 UTC to 2022-06-10 22:00 UTC (CEST)
DAY0 = datetime(2022, 6, 9, 22, 0, tzinfo=timezone.utc)
RULES = M.MetricRules()
MIN = timedelta(minutes=1)


def utc(h, m=0, day=10):
    return datetime(2022, 6, day, h, m, tzinfo=timezone.utc)


def row(minute, activity="WATCH TV", status="ok", room="living_room", prov=OBSERVED, settled=None, band=True,
        bpm=70.0, house_gap=False, reading=None, counter=None):
    return {"minute": minute, "user": "user1", "room": room, "room_provenance": prov, "reading": reading,
            "detection": "detected", "house_gap": int(house_gap), "ambient_outage": 0, "band_alive": int(band),
            "bpm": bpm if band else None, "steps_counter": counter,
            "settled_room": settled if settled is not None else room,
            "activity": activity if status == "ok" else "UNKNOWN", "model_activity": activity, "status": status}


def span(start, end, **kw):
    out, m = [], start
    while m < end:
        out.append(row(m, **kw))
        m += MIN
    return out


def whole_record(**kw):
    """The night and day of D, every minute recorded with the given defaults."""
    lo, hi = M.rows_span(D, RULES)
    return {r["minute"]: r for r in span(lo, hi, **kw)}


def put(rows, start, end, **kw):
    for r in span(start, end, **kw):
        rows[r["minute"]] = r


def compute(rows, occurrences=()):
    return M.daily("user1", D, list(rows.values()), list(occurrences), RULES)


def a_night(rows):
    """Asleep 23:00-06:30 local (21:00-04:30 UTC), awake before and after."""
    put(rows, utc(21, day=9), utc(4, 30), activity="SLEEP", room="bedroom")


# ---- no data is never 0 ----

def test_no_rows_gives_none_and_full_unobserved_share():
    out = M.daily("user1", D, [], [], RULES)
    assert out["coverage"] == 0.0
    for name, m in out["metrics"].items():
        assert m["value"] is None, name
        assert m["unobserved_share"] == 1.0, name


def test_unsure_estimates_count_as_unobserved_not_as_zero_meals():
    rows = whole_record(status="low confidence")
    out = compute(rows)["metrics"]["meals"]
    assert out["value"] is None and out["unobserved_share"] == 1.0


def test_a_partly_unobserved_day_gives_at_least():
    rows = whole_record()
    put(rows, utc(10), utc(10, 30), activity="EAT")
    put(rows, utc(14), utc(16), status="no data")
    out = compute(rows)["metrics"]["meals"]
    # compute() passes no routines, so the note also says the meal is not monitored
    assert out["value"] == 1 and out["headline"] == "1 meal" and "at least" in out["note"]
    assert out["unobserved_share"] == round(120 / 1440, 3)


# ---- meals and medication happen at home: out of home is unobserved for them ----

@pytest.mark.parametrize("where", [dict(room="away", prov=OBSERVED), dict(room=LIKELY_OUT, prov=ESTIMATED)],
                         ids=["ble_away", "likely_out"])
def test_a_day_fully_out_of_home_leaves_meals_and_doses_not_computable(where):
    # 12 June: user1 out all 1,440 minutes; the model, sure, says OUT HOME all day
    rows = whole_record(activity="OUT HOME", **where)
    out = compute(rows)["metrics"]
    for key in ("meals", "medication"):
        m = out[key]
        assert m["value"] is None and m["headline"] is None, key       # never a solid 0
        assert m["unobserved_share"] == 1.0, key
        assert m["note"] == "not computable: out of home all day", key
        assert m["out_of_home_min"] == 1440, key
    assert out["time_out_of_home"]["value"] == 1440                    # time out still counts it


def test_a_meal_minute_out_of_home_is_not_counted_and_the_note_says_why():
    rows = whole_record()
    put(rows, utc(10), utc(10, 30), activity="EAT")                     # at home: counted
    put(rows, utc(13), utc(13, 30), activity="EAT", room="away")       # BLE says away: not seen
    put(rows, utc(13, 30), utc(17), activity="OUT HOME", room="away")
    m = compute(rows)["metrics"]["meals"]
    assert m["value"] == 1 and m["times"] == ["12:00"]
    assert m["out_of_home_min"] == 240 and m["unobserved_share"] == round(240 / 1440, 3)
    assert "at least: part of the day was out of home or unobserved" in m["note"]


def test_an_outing_separates_two_meals():
    """Lunch, a few minutes getting ready, 4 h out of home, dinner: two meals, not one."""
    rows = whole_record(activity="RELAX")
    put(rows, utc(11), utc(11, 20), activity="EAT")
    put(rows, utc(11, 20), utc(11, 26), activity="DRESS")
    put(rows, utc(11, 26), utc(15, 30), activity="OUT HOME", room="away")
    put(rows, utc(15, 30), utc(15, 35), activity="RELAX")
    put(rows, utc(15, 35), utc(16), activity="EAT")
    m = compute(rows)["metrics"]["meals"]
    assert m["value"] == 2 and m["times"] == ["13:00", "17:35"] and m["minutes"] == [20, 25]


def test_the_labels_side_counts_meals_out_of_home():
    rows = whole_record(activity="OUT HOME", room="away")
    put(rows, utc(13), utc(13, 30), activity="EAT", room="away")
    out = M.daily("user1", D, list(rows.values()), [], RULES, out_unobserved=False)["metrics"]
    assert out["meals"]["value"] == 1 and out["meals"]["out_of_home_min"] == 0


def test_a_share_above_zero_never_rounds_to_zero():
    assert M.share(0, 1440) == 0.0
    assert M.share(1, 5000) == 0.001
    assert M.share(1, 1440) == 0.001


def test_a_sure_sleep_onset_at_midnight_is_kept_and_unsure_minutes_before_it_do_not_count():
    # 14 June, user1: reading until 23:53, the model unsure (best guess SLEEP) 23:55-23:59, sure SLEEP
    # from 00:00. The night window starts at 20:00 the evening before, so minutes before midnight are
    # read (an onset at 23:56 is found as such); the onset is 00:00 because that is when the model
    # was first sure, not because the day starts there
    rows = whole_record(room="bedroom")
    put(rows, utc(21, day=9), utc(21, 55, day=9), activity="READ")
    put(rows, utc(21, 55, day=9), utc(22, day=9), activity="SLEEP", status="low confidence")
    put(rows, utc(22, day=9), utc(3, 41), activity="SLEEP")
    m = compute(rows)["metrics"]["sleep"]
    assert (m["onset"], m["wake"]) == ("00:00", "05:41")
    put(rows, utc(21, 56, day=9), utc(22, day=9), activity="SLEEP")      # had it been sure from 23:56
    assert compute(rows)["metrics"]["sleep"]["onset"] == "23:56"


# ---- the local day ----

def test_the_day_is_the_madrid_calendar_day():
    rows = {}
    put(rows, DAY0 - timedelta(hours=1), DAY0 - timedelta(minutes=30), activity="EAT")   # 23:00 local of June 9
    put(rows, DAY0 + timedelta(minutes=30), DAY0 + timedelta(hours=1), activity="EAT")   # 00:30 local of June 10
    out = compute(rows)
    assert out["metrics"]["meals"]["value"] == 1
    assert out["metrics"]["meals"]["times"] == ["00:30"]
    assert out["day_minutes"] == 1440 and out["recorded_minutes"] == 30


def test_coverage_is_the_recorded_share_of_the_day():
    rows = {}
    put(rows, DAY0, DAY0 + timedelta(hours=6))
    assert compute(rows)["coverage"] == 0.25


# ---- sleep and night bathroom visits ----

def test_sleep_onset_wake_and_duration():
    rows = whole_record()
    a_night(rows)
    out = compute(rows)["metrics"]["sleep"]
    assert (out["onset"], out["wake"]) == ("23:00", "06:30")
    assert out["value"] == 7.5 and out["unobserved_share"] == 0.0 and out["provenance"] == ESTIMATED


def test_unsure_minutes_do_not_split_the_night_but_count_as_unobserved():
    rows = whole_record()
    a_night(rows)
    put(rows, utc(1), utc(2), activity="SLEEP", status="low confidence", room="bedroom")
    out = compute(rows)["metrics"]["sleep"]
    assert (out["onset"], out["wake"]) == ("23:00", "06:30")
    assert out["value"] == 6.5 and out["unobserved_share"] == round(60 / 450, 3)
    assert out["note"].startswith("at least")


def test_a_night_without_an_observed_onset_is_not_computable():
    rows = whole_record(status="low confidence")
    put(rows, utc(23, day=9), utc(4, 30), activity="SLEEP", room="bedroom")   # unsure until the sleep begins
    out = compute(rows)
    assert out["metrics"]["sleep"]["value"] is None
    assert "onset not observed" in out["metrics"]["sleep"]["note"]
    assert out["metrics"]["night_bathroom_visits"]["value"] is None
    assert "not computable" in out["metrics"]["night_bathroom_visits"]["note"]


def test_a_recording_that_starts_asleep_is_not_computable():
    rows = {}
    put(rows, DAY0, utc(4, 30), activity="SLEEP", room="bedroom")      # the run starts at midnight, asleep
    put(rows, utc(4, 30), utc(12))
    out = compute(rows)["metrics"]["sleep"]
    assert out["value"] is None and "onset not observed" in out["note"]


def test_no_sleep_at_all_is_not_computable_not_zero():
    out = compute(whole_record())["metrics"]["sleep"]
    assert out["value"] is None and out["note"].startswith("not computable")


def test_night_bathroom_visits_use_the_settled_room_inside_the_sleep_span():
    rows = whole_record()
    a_night(rows)
    put(rows, utc(1), utc(1, 4), activity="SLEEP", room="bathroom")          # 4 min: one visit
    put(rows, utc(3), utc(3, 2), activity="SLEEP", room="bathroom")          # 2 min: another
    put(rows, utc(6), utc(6, 5), room="bathroom")                            # after wake-up: not a night visit
    out = compute(rows)["metrics"]["night_bathroom_visits"]
    assert out["value"] == 2 and out["times"] == ["03:00", "05:00"] and out["provenance"] == OBSERVED


def test_a_night_with_ble_unknown_gives_no_visit_seen_not_at_least_zero():
    rows = whole_record()
    a_night(rows)
    put(rows, utc(1), utc(2), activity="SLEEP", room=None, prov="unknown")
    out = compute(rows)["metrics"]["night_bathroom_visits"]
    assert out["value"] == 0 and out["unobserved_share"] == round(60 / 450, 3) and out["headline"] == "no visit seen"
    assert out["note"] == "BLE could not place them for part of the night"


def test_a_visit_in_a_partly_unplaced_night_is_at_least_one():
    rows = whole_record()
    a_night(rows)
    put(rows, utc(1), utc(2), activity="SLEEP", room=None, prov="unknown")
    put(rows, utc(3), utc(3, 3), activity="SLEEP", room="bathroom")
    out = compute(rows)["metrics"]["night_bathroom_visits"]
    assert out["headline"] == "1 visit" and out["note"].startswith("at least")


# ---- time out of home ----

def test_time_out_splits_ble_away_and_the_hall_rule():
    rows = whole_record()
    put(rows, utc(8), utc(9), room="away")                                   # BLE: away
    put(rows, utc(9), utc(9, 30), room=LIKELY_OUT, prov=ESTIMATED, reading="likely_out")
    put(rows, utc(9, 30), utc(10), room=None, prov="unknown", reading="last_seen_inside")
    put(rows, utc(8), utc(9, 30), activity="OUT HOME", room="away")
    put(rows, utc(9), utc(9, 30), activity="OUT HOME", room=LIKELY_OUT, prov=ESTIMATED, reading="likely_out")
    out = compute(rows)["metrics"]["time_out_of_home"]
    assert out["value"] == 90 and (out["observed_min"], out["estimated_min"]) == (60, 30)
    assert out["provenance"] == "mixed" and out["unobserved_share"] == round(30 / 1440, 3)
    assert out["cross_check"]["value"] == 90


def test_a_house_gap_is_unobserved_even_if_the_room_was_away():
    rows = whole_record()
    put(rows, utc(8), utc(9), room="away", house_gap=True)
    out = compute(rows)["metrics"]["time_out_of_home"]
    assert out["value"] == 0 and out["unobserved_share"] == round(60 / 1440, 3)


# ---- wristband ----

def test_steps_are_the_bands_daily_count():
    rows = whole_record(bpm=60.0)
    put(rows, utc(7), utc(7, 10), bpm=90.0)
    rows[utc(7, 9)]["steps_counter"] = 1000.0
    rows[utc(15)]["steps_counter"] = 4000.0
    m = compute(rows)["metrics"]
    assert m["steps"]["value"] == 4000 and m["steps"]["as_of"] == "17:00"
    assert m["heart_rate"]["min"] == 60.0 and m["heart_rate"]["max"] == 90.0


def test_steps_unobserved_is_the_time_after_the_last_reading_not_band_silence():
    # 14 June: the band silent most of the day (95 % for heart rate), but its counter read 7,925 at
    # 23:25: the count is complete until then, so only the 34 minutes after it are unobserved
    rows = whole_record(band=False)
    put(rows, utc(6), utc(7), bpm=80.0)                                   # an hour of heart rate
    rows[utc(6, 30)]["steps_counter"] = 1200.0
    rows[utc(21, 25)]["steps_counter"] = 7925.0                           # 23:25 Madrid
    m = compute(rows)["metrics"]
    assert m["steps"]["value"] == 7925 and m["steps"]["as_of"] == "23:25"
    assert m["steps"]["unobserved_share"] == round(34 / 1440, 3)
    assert m["heart_rate"]["unobserved_share"] == round(1380 / 1440, 3)   # heart rate: band silence, as before


def test_a_day_whose_last_step_reading_is_at_noon_is_half_unobserved():
    rows = whole_record()
    rows[utc(10)]["steps_counter"] = 3000.0                               # 12:00 Madrid, nothing after
    m = compute(rows)["metrics"]["steps"]
    assert m["value"] == 3000 and m["unobserved_share"] == round(719 / 1440, 3)


def test_there_is_no_active_minutes_metric():
    # dropped in the S3 review: the band reports too sparsely for steps per minute (docs/backend.md)
    m = compute(whole_record(counter=None))["metrics"]
    assert "active_minutes" not in m and not hasattr(RULES, "active_steps_per_min")


def test_a_reset_during_the_day_adds_the_stretches():
    rows = whole_record()
    rows[utc(8)]["steps_counter"] = 2000.0
    rows[utc(9)]["steps_counter"] = 50.0                                   # the band reset
    rows[utc(12)]["steps_counter"] = 700.0
    assert compute(rows)["metrics"]["steps"]["value"] == 2700


def test_a_day_without_step_readings_is_not_zero_steps():
    rows = whole_record()                                                 # the band alive (heart rate) only
    m = compute(rows)["metrics"]
    assert m["steps"]["value"] is None and "no step count" in m["steps"]["note"]
    assert m["steps"]["unobserved_share"] == 1.0
    assert m["heart_rate"]["value"] == 70.0


def test_only_the_midnight_reset_is_not_zero_steps():
    rows = whole_record()
    rows[DAY0]["steps_counter"] = 0.0                                     # the band's reset at 00:00 local
    assert compute(rows)["metrics"]["steps"]["value"] is None


def test_a_silent_band_at_home_is_unobserved_but_out_of_home_is_left_out():
    rows = whole_record()
    put(rows, utc(8), utc(9), band=False)                                  # at home, band silent
    put(rows, utc(12), utc(14), band=False, room="away")                   # out, band silent
    hr = compute(rows)["metrics"]["heart_rate"]
    assert hr["unobserved_share"] == round(60 / (1440 - 120), 3)
    assert "120 min out of home" in hr["note"]


# ---- medication routine outcomes ----

def test_medication_shows_the_routine_outcome():
    rows = whole_record()
    put(rows, utc(21), utc(21, 1), activity="TAKE MEDS")
    occ = [{"routine_id": "user1-take-meds-2", "activity": "TAKE MEDS", "status": "raised", "confidence": "low",
            "reasons": ["model unsure for 3 min"], "seen_later_at": None}]
    m = compute(rows, occ)["metrics"]["medication"]
    assert m["value"] == 1 and m["routines"][0]["status"] == "not confirmed"


# ---- the debounced room (transition) ----

def test_a_30_second_flicker_into_the_bathroom_is_not_a_visit(empty):
    msgs = [clock(at(0)), ble(at(0), "user1", "bedroom"), clock(at(2)),
            ble(at(2, 10), "user1", "bathroom"), ble(at(2, 40), "user1", "bedroom"), clock(at(6))]
    _, outs = run(empty, msgs)
    settled = [r.settled_room for o in outs for r in o.closed_minutes if r.user == "user1"]
    assert "bathroom" not in settled and settled[-1] == "bedroom"


def test_a_70_second_visit_counts_even_inside_one_minute_boundary(empty):
    msgs = [clock(at(0)), ble(at(0), "user1", "bedroom"), clock(at(2)),
            ble(at(2, 5), "user1", "bathroom"), ble(at(3, 15), "user1", "bedroom"), clock(at(6))]
    _, outs = run(empty, msgs)
    rows = [(r.minute, r.settled_room) for o in outs for r in o.closed_minutes if r.user == "user1"]
    assert ("bathroom" in [s for _, s in rows])
    assert rows[-1][1] == "bedroom"


def test_leaving_needs_a_minute_elsewhere(empty):
    msgs = [clock(at(0)), ble(at(0), "user1", "bathroom"), clock(at(2)),     # settled in the bathroom
            ble(at(2, 10), "user1", "hallway"), ble(at(2, 30), "user1", "bathroom"), clock(at(5))]
    _, outs = run(empty, msgs)
    settled = [r.settled_room for o in outs for r in o.closed_minutes if r.user == "user1"]
    assert settled[-1] == "bathroom" and "hallway" not in settled


# ---- the daily store: coverage guard (D6) ----

def test_a_lower_coverage_never_replaces_a_stored_day(tmp_path):
    store = Store(tmp_path / "t.sqlite")
    full = {"user": "user1", "date": "2022-06-10", "coverage": 1.0, "metrics": {"meals": {"value": 3}}}
    part = {"user": "user1", "date": "2022-06-10", "coverage": 0.4, "metrics": {"meals": {"value": 1}}}
    now = datetime(2022, 6, 11, tzinfo=timezone.utc)
    assert store.put_daily(full, 1, now)
    assert not store.put_daily(part, 2, now)
    store.commit()
    (got,) = daily_rows(store.path, "user1")
    assert got["run_id"] == 1 and got["metrics"]["meals"]["value"] == 3
    again = {**full, "metrics": {"meals": {"value": 2}}}
    assert store.put_daily(again, 3, now)                                  # equal coverage replaces
    store.commit()
    assert daily_rows(store.path, "user1")[0]["run_id"] == 3



def test_a_row_of_an_older_metrics_version_is_always_replaced(tmp_path):
    # 24 June: a complete-looking old row (computed with the old steps rule) must not survive a
    # recording with less coverage once the metric definitions changed
    store = Store(tmp_path / "t.sqlite")
    now = datetime(2022, 6, 25, tzinfo=timezone.utc)
    old = {"user": "user1", "date": "2022-06-24", "coverage": 0.084, "metrics": {"steps": {"unobserved_share": 0.916}}}
    new = {"user": "user1", "date": "2022-06-24", "coverage": 0.05, "metrics": {"steps": {"unobserved_share": 1.0}}}
    assert store.put_daily(old, 29, now, "aaaaaaaaaaaa")
    assert store.put_daily(new, 67, now, "bbbbbbbbbbbb")                   # lower coverage, newer definitions
    store.commit()
    (got,) = daily_rows(store.path, "user1")
    assert (got["run_id"], got["metrics_version"]) == (67, "bbbbbbbbbbbb")
    # within one version the coverage guard holds again
    assert not store.put_daily({**new, "coverage": 0.01}, 68, now, "bbbbbbbbbbbb")
    # a row from before the column existed (no version) is replaced too
    store.conn.execute("UPDATE daily SET metrics_version = NULL, coverage = 1.0")
    assert store.put_daily({**new, "coverage": 0.01}, 69, now, "bbbbbbbbbbbb")


def test_the_definitions_version_follows_the_code_settings_and_routines():
    v = M.definitions_version(RULES, (), 14400.0)
    assert v == M.definitions_version(M.MetricRules(), (), 14400.0) and len(v) == 12
    assert M.definitions_version(M.MetricRules(meal_min_minutes=RULES.meal_min_minutes + 1), (), 14400.0) != v
    assert M.definitions_version(RULES, (), 7200.0) != v

def test_old_databases_get_the_new_ledger_column(tmp_path):
    import sqlite3
    path = tmp_path / "old.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE ledger (run_id INTEGER NOT NULL, user TEXT NOT NULL, minute TEXT NOT NULL, room TEXT, "
               "room_provenance TEXT, detection TEXT, reading TEXT, house_gap INTEGER, ambient_outage INTEGER, "
               "band_alive INTEGER, steps REAL, bpm REAL, activity TEXT, model_activity TEXT, confidence REAL, "
               "grp TEXT, status TEXT, warnings TEXT, PRIMARY KEY (run_id, user, minute))")
    db.commit()
    db.close()
    Store(path)
    cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(ledger)")}
    assert "settled_room" in cols


def test_settings_reach_the_rules():
    r = M.MetricRules.from_settings({"metrics": {"sleep_min_run_min": 45, "sleep_edge_lookback_min": 20}})
    assert r.sleep_min_run_min == 45 and r.sleep_edge_lookback_min == 20 and r.night_start_hour == 20


def test_the_shipped_settings_hold_the_sleep_edge_rule_with_its_reason():
    from backend.twin.limits import SETTINGS_FILE, settings
    assert M.MetricRules.from_settings(settings()).sleep_edge_lookback_min == 30
    text = SETTINGS_FILE.read_text()
    reason = text[:text.index("sleep_edge_lookback_min:")].rsplit("\n\n", 1)[-1]
    assert "not computable" in reason and "Why" in reason


# ---- short history: the model's first lookback minutes after the run started ----

def test_short_history_counts_the_days_minutes_in_the_models_lookback():
    rows = whole_record()
    start = utc(0)                                                        # 02:00 local, as the replay's first day
    rows = {m: r for m, r in rows.items() if m >= start}
    out = M.daily("user1", D, list(rows.values()), [], RULES, run_start=start, lookback=timedelta(minutes=240))
    assert out["short_history_minutes"] == 240
    assert out["short_history"]["until_local"] == "06:00" and out["short_history"]["lookback_min"] == 240


def test_short_history_counts_only_recorded_minutes_and_the_night_separately():
    rows = whole_record()
    start = utc(20, day=9)                                                # 22:00 local the evening before
    out = M.daily("user1", D, list(rows.values()), [], RULES, run_start=start, lookback=timedelta(minutes=240))
    assert out["short_history"]["read_minutes"] == 240                    # 22:00-02:00 local, all read
    assert out["short_history_minutes"] == 120                            # 00:00-02:00 belong to the day
    del rows[utc(22, 30, day=9)]
    out = M.daily("user1", D, list(rows.values()), [], RULES, run_start=start, lookback=timedelta(minutes=240))
    assert out["short_history_minutes"] == 119


def test_a_run_that_started_days_before_has_no_short_history_minutes():
    out = M.daily("user1", D, list(whole_record().values()), [], RULES, run_start=utc(0, day=7),
                  lookback=timedelta(minutes=240))
    assert out["short_history_minutes"] == 0


def test_without_a_run_start_short_history_is_unknown_not_zero():
    out = compute(whole_record())
    assert out["short_history_minutes"] is None and out["short_history"] is None


def test_only_this_runs_routine_windows_reach_the_day(tmp_path):
    store = Store(tmp_path / "t.sqlite")
    q = ("INSERT INTO occurrences (routine_id, start, run_id, user, activity, status, reasons) "
         "VALUES (?, ?, ?, 'user1', 'EAT', 'seen', '[]')")
    store.conn.execute(q, ("user1-eat-1", "2022-06-10T03:56:00.000000Z", 1))      # an older run's routine
    store.conn.execute(q, ("user1-eat-4", "2022-06-10T12:56:00.000000Z", 2))
    got = store.occurrences(2, "user1", DAY0, DAY0 + timedelta(days=1))
    assert [o["routine_id"] for o in got] == ["user1-eat-4"]


# ---- what the daily panel shows for counts and usual windows (the texts come from here) ----

from backend.twin import alerts as A                                       # noqa: E402
from backend.twin.routines import Routine                                 # noqa: E402


def routine(activity="TAKE MEDS", monitored=False, support=0.2, user="user1", rid="r"):
    return Routine(id=rid, user=user, activity=activity, window_start_min=480, width_min=60, seen_min_minutes=1,
                   monitored=monitored, support=support)


def partly_unobserved_day():
    rows = whole_record()                                                 # WATCH TV all day: no meal, dose or visit
    put(rows, utc(10), utc(12), status="low")                             # two unsure hours
    return rows


def test_no_dose_without_a_monitored_routine_says_so_and_never_at_least_zero():
    out = M.daily("user1", D, list(partly_unobserved_day().values()), [], RULES,
                  routines=[routine(support=0.2), routine(support=0.13, rid="r2")])
    meds = out["metrics"]["medication"]
    assert meds["value"] == 0 and meds["headline"] == "no dose seen"
    assert meds["note"] == "not monitored (irregular routine) · part of the day was unobserved"
    assert "at least" not in meds["note"]
    assert meds["monitoring"] == {"monitored": False, "reason": "irregular routine", "routines": []}


def test_an_unmonitored_routine_with_a_regular_time_is_too_short_to_confirm():
    mon = M.monitoring([routine(activity="EAT", support=0.7)], "user1", "EAT", RULES)
    assert mon["reason"] == "too short to confirm"
    assert M.monitoring([], "user1", "EAT", RULES)["reason"] == "no routine learned"
    assert M.monitoring([routine(activity="EAT", support=0.9, user="user2")], "user1", "EAT", RULES)["reason"] \
        == "no routine learned"


def test_a_monitored_routine_adds_no_not_monitored_note():
    out = M.daily("user1", D, list(partly_unobserved_day().values()), [], RULES,
                  routines=[routine(monitored=True, support=0.8, rid="user1-take-meds-2")])
    meds = out["metrics"]["medication"]
    assert meds["headline"] == "no dose seen" and meds["note"] == "part of the day was unobserved"
    assert meds["monitoring"]["monitored"] and meds["monitoring"]["routines"] == ["user1-take-meds-2"]


def test_a_dose_on_a_partly_unobserved_day_is_at_least_one():
    rows = partly_unobserved_day()
    put(rows, utc(7), utc(7, 2), activity="TAKE MEDS")
    meds = M.daily("user1", D, list(rows.values()), [], RULES, routines=[routine()])["metrics"]["medication"]
    assert meds["headline"] == "1 dose" and meds["note"].startswith("not monitored (irregular routine) · at least")


def test_no_count_ever_reads_at_least_zero():
    rows = partly_unobserved_day()
    a_night(rows)
    put(rows, utc(0), utc(0, 30), activity="SLEEP", room="bedroom", prov=LIKELY_OUT)   # BLE unsure in the night
    m = M.daily("user1", D, list(rows.values()), [], RULES)["metrics"]
    for key, noun in (("meals", "meal"), ("medication", "dose"), ("night_bathroom_visits", "visit")):
        assert m[key]["value"] == 0 and m[key]["headline"] == f"no {noun} seen", key
        assert m[key]["unobserved_share"] > 0 and "at least" not in (m[key]["note"] or ""), key


def test_the_shipped_routines_give_user1_no_monitored_medication():
    from backend.twin.limits import load, settings
    lim, rules = load(), M.MetricRules.from_settings(settings())
    assert rules.routine_min_support == 0.5
    assert M.monitoring(lim.routines, "user1", "TAKE MEDS", rules)["reason"] == "irregular routine"
    assert M.monitoring(lim.routines, "user2", "TAKE MEDS", rules)["monitored"]
    assert M.monitoring(lim.routines, "user1", "EAT", rules)["monitored"]


@pytest.mark.parametrize("reasons, text", [
    (["not detected (likely out)"], "not evaluable: out of home"),
    (["house gap"], "not evaluable: house gap"),
    (["ambient outage", "house gap"], "not evaluable: ambient sensors silent, house gap"),
    ([], "not evaluable: reason not recorded"),
])
def test_not_evaluable_always_gives_its_reason(reasons, text):
    occ = {"routine_id": "user2-eat-1", "activity": "EAT", "status": "suppressed", "reasons": reasons}
    (o,) = M.routine_outcomes([occ], "EAT")
    assert o["status"] == "not evaluable" and o["text"] == text


def test_every_unobserved_kind_the_alerts_record_has_plain_words():
    kinds = {v for k, v in vars(A).items() if k.startswith("U_")}
    assert kinds == set(M.NOT_EVALUABLE_WHY)


def test_confirmed_and_not_confirmed_texts_are_the_status():
    occ = [{"routine_id": "x", "activity": "EAT", "status": "seen", "reasons": []},
           {"routine_id": "y", "activity": "EAT", "status": "raised", "reasons": ["model unsure for 27 min"]}]
    assert [o["text"] for o in M.routine_outcomes(occ, "EAT")] == ["confirmed", "not confirmed"]
