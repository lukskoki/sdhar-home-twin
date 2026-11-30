"""The transition rules on synthetic messages (no broker, no data, no model)."""
from __future__ import annotations

import pickle

import pytest

from backend.tests.helpers import (at, ble, bpm, clock, estimate, keep_alive, run, sensor, steps, truth)
from backend.twin.state import (AMBIENT_OUTAGE, AWAY, BLE_LOST, DETECTED, ESTIMATED, HOUSE_GAP, LAST_SEEN_INSIDE,
                                LIKELY_OUT, NEVER_SEEN, NOT_DETECTED, OBSERVED, SENSOR_STALE, UNKNOWN)
from backend.twin.transition import transition


def started(empty):
    return transition(empty, clock(at(0)))


# ---- purity and runs ----

def test_transition_never_changes_the_old_state(empty):
    msgs = keep_alive(0, 40) + [estimate(at(40), "user1"), bpm(at(40.5), "user1", 70), steps(at(40.6), "user1", 10)]
    state = started(empty)
    for m in msgs + [clock(at(200))]:            # 200: a house gap, not detected, stale sensors
        before = pickle.dumps(state)
        new = transition(state, m)
        assert pickle.dumps(state) == before, f"{m.kind} changed the old state"
        state = new


def test_nothing_happens_before_the_first_clock(empty):
    s = transition(empty, ble(at(0), "user1", "kitchen"))
    assert s.run_id == 0 and s.now is None
    assert s.residents["user1"].location.provenance == UNKNOWN


def test_first_clock_starts_run_one(empty):
    s = started(empty)
    assert s.run_id == 1 and s.run_start == at(0) and s.outputs.new_run


@pytest.mark.parametrize("jump_min, new_run", [(-1, True), (6 * 60 + 1, True), (6 * 60 - 1, False), (30, False)])
def test_seek_or_loop_starts_a_new_run(empty, jump_min, new_run):
    s, _ = run(started(empty), [ble(at(1), "user1", "kitchen"), clock(at(10))])
    s2 = transition(s, clock(at(10 + jump_min)))
    assert (s2.run_id == 2) is new_run
    if new_run:
        assert s2.residents["user1"].location.provenance == UNKNOWN
        assert s2.run_start == at(10 + jump_min)


# ---- residents ----

def test_away_is_an_observed_location(empty):
    s = transition(started(empty), ble(at(1), "user1", AWAY))
    loc = s.residents["user1"].location
    assert (loc.value, loc.provenance) == (AWAY, OBSERVED)
    assert s.residents["user1"].detection == DETECTED


def test_never_seen_until_the_first_ble_row(empty):
    s = transition(started(empty), clock(at(60)))
    assert s.residents["user1"].detection == NEVER_SEEN
    assert s.residents["user1"].not_detected is None


def test_not_detected_after_the_hallway_reads_likely_out(empty, limits):
    s, _ = run(started(empty), [ble(at(1), "user1", "hallway")])
    lim_min = limits.not_detected_s / 60
    s = transition(s, clock(at(1 + lim_min - 0.5)))
    assert s.residents["user1"].not_detected is None
    s = transition(s, clock(at(1 + lim_min + 0.5)))
    r = s.residents["user1"]
    assert r.detection == NOT_DETECTED and r.not_detected.reading == LIKELY_OUT
    assert (r.location.value, r.location.provenance) == (LIKELY_OUT, ESTIMATED)   # never "away"



def test_not_detected_inside_turns_into_ble_lost(empty, limits):
    s, _ = run(started(empty), [ble(at(1), "user1", "bedroom"), clock(at(30))])
    r = s.residents["user1"]
    assert r.not_detected.reading == LAST_SEEN_INSIDE
    assert r.location.provenance == UNKNOWN and r.last_known_room.value == "bedroom"
    cap_min = limits.sleep_cap_s["user1"] / 60
    s = transition(s, clock(at(1 + cap_min + 1)))
    assert s.residents["user1"].not_detected.reading == BLE_LOST


def test_a_ble_row_ends_not_detected(empty):
    s, _ = run(started(empty), [ble(at(1), "user1", "hallway"), clock(at(30))])
    s = transition(s, ble(at(31), "user1", "kitchen"))
    assert s.residents["user1"].detection == DETECTED
    ended = [g for g in s.outputs.ended if g.kind == "not_detected"]
    assert len(ended) == 1 and ended[0].end == at(31)


# ---- the model's estimate ----

def test_estimate_is_stored_as_estimated_never_observed(empty):
    s = transition(started(empty), estimate(at(0), "user1", "EAT"))
    e = s.residents["user1"].estimate
    assert e.provenance == ESTIMATED and e.activity == "EAT" and e.confidence == 0.8


def test_low_confidence_estimate_is_unknown_with_the_models_reason(empty):
    s = transition(started(empty), estimate(at(0), "user1", "EAT", status="low confidence"))
    e = s.residents["user1"].estimate
    assert e.provenance == UNKNOWN and e.activity == "UNKNOWN" and e.model_activity == "EAT"
    assert e.reason == "low confidence"


def test_retained_estimate_from_before_the_run_is_ignored(empty):
    s = transition(started(empty), estimate(at(-30), "user1"))
    assert s.residents["user1"].estimate.minute is None and s.outputs.estimates == ()


def test_late_estimate_goes_to_the_ledger_not_the_state(empty):
    s, _ = run(started(empty), [clock(at(5)), estimate(at(4), "user1", "EAT")])
    s = transition(s, estimate(at(3), "user1", "COOK"))
    assert s.residents["user1"].estimate.activity == "EAT"
    assert [(u, e.activity) for u, e in s.outputs.estimates] == [("user1", "COOK")]


def test_estimate_does_not_move_time(empty):
    s = transition(started(empty), estimate(at(0), "user1"))
    assert s.now == at(0)


def test_true_activity_is_refused(empty):
    with pytest.raises(ValueError, match="validation"):
        transition(started(empty), truth(at(1), "user1"))


def test_ml_warnings_are_kept_verbatim(empty):
    w = "sensor v1 silent for 98 h (in training at most 9.0 h while the home reported)"
    s = transition(started(empty), estimate(at(0), "user1", warnings=[w]))
    assert s.residents["user1"].estimate.warnings == (w,)


# ---- sensors and gaps ----

def test_contact_is_read_from_its_state_text(empty):
    """contact value 0 = open on this bus (1.0 = open in the old shadow): the twin keeps the text."""
    s = transition(started(empty), sensor(at(1), "c6", "contact", 0.0, "open"))
    assert s.sensors["c6"].values["contact"].value == "open"


def test_unknown_sensor_is_an_error(empty):
    with pytest.raises(ValueError):
        transition(started(empty), sensor(at(1), "x9", "contact", 0.0, "open"))


def test_sensor_turns_stale_at_its_limit(empty, limits):
    lim_min = limits.stale_s["p1"] / 60
    msgs = [sensor(at(0.5), "p1", "power", 50.0)] + keep_alive(1, lim_min + 2, every=1)
    s, outs = run(started(empty), msgs)
    assert s.sensors["p1"].stale is not None
    opened = [g for o in outs for g in o.opened if g.kind == SENSOR_STALE and g.sensor == "p1"]
    assert len(opened) == 1
    assert opened[0].detected_at - opened[0].start >= __import__("datetime").timedelta(seconds=limits.stale_s["p1"])
    assert s.sensors["p1"].values["power"].provenance == UNKNOWN
    assert s.sensors["p1"].last_known["power"].value == 50.0


def test_house_gap_at_the_models_no_data_limit(empty, limits):
    s, _ = run(started(empty), [sensor(at(1), "m6", "movement", 1.0, "motion"), ble(at(1), "user1", "kitchen")])
    lim_min = limits.house_gap_s / 60
    s = transition(s, clock(at(1 + lim_min - 0.5)))
    assert s.house_gap is None
    s = transition(s, clock(at(1 + lim_min)))
    assert s.house_gap is not None and s.house_gap.start == at(1)
    assert s.residents["user1"].estimate.reason == "house gap"
    s = transition(s, bpm(at(1 + lim_min + 1), "user2", 70))       # any source ends it
    assert s.house_gap is None and [g.kind for g in s.outputs.ended] == [HOUSE_GAP]


def test_no_sensor_turns_stale_during_a_house_gap(empty):
    s = transition(started(empty), sensor(at(0.5), "p1", "power", 50.0))
    s, _ = run(s, [clock(at(h * 60)) for h in range(5, 25, 5)])     # a day of silence, in steps < 6 h (no seek)
    assert s.run_id == 1 and s.house_gap is not None
    assert s.stale_sensors() == []


def test_ambient_silent_while_ble_reports_is_one_ambient_outage_and_no_stale_sensor(empty, limits):
    """The root cause, not 33 stale sensors: ambient silent for longer than every stale limit, BLE active."""
    longest = max(limits.stale_s.values()) / 60
    msgs = [sensor(at(0.5), "p1", "power", 50.0)] + keep_alive(1, longest + 30, every=5, ambient=False)
    s, outs = run(started(empty), msgs)
    opened = [g for o in outs for g in o.opened]
    assert [g.kind for g in opened] == [AMBIENT_OUTAGE]
    assert s.ambient_outage is not None and s.house_gap is None
    assert s.stale_sensors() == []
    assert s.sensors["p1"].values["power"].provenance == UNKNOWN    # forgotten, not stale


def test_ambient_outage_ends_at_the_next_ambient_event_and_silences_count_from_there(empty, limits):
    msgs = keep_alive(1, 60, every=5, ambient=False)
    s, _ = run(started(empty), msgs)
    assert s.ambient_outage is not None
    s = transition(s, sensor(at(61), "m6", "movement", 1.0, "motion"))
    assert s.ambient_outage is None and s.last_outage_end == at(61)
    # p1 never reported: its silence counts from the outage end, not from the run start
    lim_min = limits.stale_s["p1"] / 60
    s, _ = run(s, keep_alive(62, 61 + lim_min - 1, every=1))
    assert s.sensors["p1"].stale is None
    s, _ = run(s, keep_alive(61 + lim_min + 1, 61 + lim_min + 1))
    assert s.sensors["p1"].stale is not None


def test_house_gap_closes_an_open_ambient_outage(empty):
    s, _ = run(started(empty), keep_alive(1, 45, every=5, ambient=False))
    assert s.ambient_outage is not None
    s = transition(s, clock(at(45 + 31)))                           # now BLE stops too
    assert s.house_gap is not None and s.ambient_outage is None
    assert AMBIENT_OUTAGE in [g.kind for g in s.outputs.ended]


def test_stale_flags_are_cleared_when_an_outage_opens(empty, limits):
    lim_min = limits.stale_s["p1"] / 60
    s, _ = run(started(empty), [sensor(at(0.5), "p1", "power", 5.0)] + keep_alive(1, lim_min + 2, every=1))
    assert s.sensors["p1"].stale is not None
    s, _ = run(s, keep_alive(lim_min + 3, lim_min + 40, every=5, ambient=False))
    assert s.ambient_outage is not None and s.stale_sensors() == []


# ---- wristband and the minute ledger ----

def test_steps_are_placed_only_after_a_recent_reading(empty):
    # 100 -> 130 within a minute: 30 placed; the reset to 20 places nothing; the newest count is kept
    s, _ = run(started(empty), [steps(at(0.1), "user1", 100), steps(at(0.2), "user1", 130),
                                steps(at(0.3), "user1", 20), clock(at(1))])
    row = [r for r in s.outputs.closed_minutes if r.user == "user1"][0]
    assert row.steps == 30 and row.steps_counter == 20


def test_a_rise_after_a_long_silence_is_not_placed_in_a_minute(empty):
    s, outs = run(started(empty), [steps(at(0.1), "user1", 100), bpm(at(9.5), "user1", 70),
                                   steps(at(10.1), "user1", 900), clock(at(11))])
    row = [r for r in s.outputs.closed_minutes if r.user == "user1"][-1]
    assert row.steps == 0 and row.steps_counter == 900


def test_every_minute_closes_one_ledger_row_per_resident(empty):
    s, outs = run(started(empty), [ble(at(0.5), "user1", "kitchen"), bpm(at(0.6), "user1", 60),
                                   bpm(at(0.7), "user1", 80), clock(at(3.2))])
    rows = [r for o in outs for r in o.closed_minutes]
    assert [r.minute for r in rows if r.user == "user1"] == [at(1), at(2), at(3)]
    first = [r for r in rows if r.user == "user1"][0]
    assert first.room == "kitchen" and first.room_provenance == OBSERVED and first.bpm == 70 and first.band_alive
    assert [r for r in rows if r.user == "user2"][0].detection == NEVER_SEEN


def test_a_silent_band_gives_no_steps_not_zero(empty, limits):
    lim_min = limits.band_silent_s / 60
    s, outs = run(started(empty), [bpm(at(0.5), "user1", 60), clock(at(lim_min + 2))])
    last = [r for o in outs for r in o.closed_minutes if r.user == "user1"][-1]
    assert not last.band_alive and last.steps is None
