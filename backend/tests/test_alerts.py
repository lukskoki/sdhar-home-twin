"""Routine and data alerts on synthetic messages. T0 = 08:00 UTC = 10:00 in Madrid (CEST).

The test routine: user1 EAT, window 10:05-10:35 local (at(5)-at(35)), deadline + 60 min = at(95),
seen with 5 minutes of EAT (status ok)."""
from __future__ import annotations

from dataclasses import replace

import pytest

from backend.tests.helpers import at, ble, clock, estimate, run, sensor
from backend.twin.routines import Routine
from backend.twin.state import initial_state
from backend.twin.transition import transition

EAT = Routine(id="user1-eat-1", user="user1", activity="EAT", window_start_min=10 * 60 + 5, width_min=30,
              seen_min_minutes=5, monitored=True, support=0.8, relevant_rooms=("kitchen", "living_room"),
              relevant_sensors=("m6", "c6"))
MEDS = Routine(id="user1-take-meds-1", user="user1", activity="TAKE MEDS", window_start_min=10 * 60 + 5,
               width_min=30, seen_min_minutes=1, monitored=True, support=0.7, relevant_rooms=("bathroom",),
               relevant_sensors=("c2",))


@pytest.fixture
def home(limits):
    return initial_state(replace(limits, routines=(EAT, MEDS)))


def minute_msgs(m: int, room="kitchen", activity="OTHER", status="ok", est=True, ambient=True):
    """One minute of a home that reports: an ambient event, BLE, the clock, the model's estimate."""
    out = []
    if ambient:
        out.append(sensor(at(m, 1), "m6", "movement", 1.0, "motion"))
    if room is not None:
        out.append(ble(at(m, 2), "user1", room))
    out += [ble(at(m, 3), "user2", "bedroom"), clock(at(m, 30))]
    if est:
        out.append(estimate(at(m), "user1", activity, status=status))
    return out


def day(home, until=130, activity_at=lambda m: "OTHER", status_at=lambda m: "ok", room_at=lambda m: "kitchen"):
    msgs = [clock(at(0))]
    for m in range(1, until + 1):
        msgs += minute_msgs(m, room=room_at(m), activity=activity_at(m), status=status_at(m))
    return run(home, msgs)


def judged(outs):
    return [o for out in outs for o in out.occurrences]


def raised(outs, status="active"):
    return [a for out in outs for a in out.alerts if a.status == status]


def test_enough_eat_minutes_is_seen_and_raises_nothing(home):
    s, outs = day(home, activity_at=lambda m: "EAT" if 10 <= m < 15 else "OTHER")
    eat = [o for o in judged(outs) if o.activity == "EAT"]
    assert [o.status for o in eat] == ["seen"]
    assert not [a for a in raised(outs) if a.kind == "meal_not_confirmed"]


def test_no_meal_raises_a_normal_alert(home):
    s, outs = day(home)
    eat = [o for o in judged(outs) if o.activity == "EAT"]
    assert [(o.status, o.confidence) for o in eat] == [("raised", "normal")]
    a = [a for a in raised(outs) if a.kind == "meal_not_confirmed"]
    assert len(a) == 1 and a[0].user == "user1" and "10:05-10:35" in a[0].text
    assert a[0].id in s.alerts


def test_four_eat_minutes_are_not_enough(home):
    s, outs = day(home, activity_at=lambda m: "EAT" if 10 <= m < 14 else "OTHER")
    assert [o.status for o in judged(outs) if o.activity == "EAT"] == ["raised"]


def test_a_short_gap_without_estimates_lowers_confidence(home):
    msgs = [clock(at(0))]
    for m in range(1, 131):
        msgs += minute_msgs(m, est=not (20 <= m < 23))
    s, outs = run(home, msgs)
    o = [o for o in judged(outs) if o.activity == "EAT"][0]
    assert (o.status, o.confidence) == ("raised", "low")
    assert "short unobserved stretch" in o.reasons


def test_unsure_minutes_lower_confidence_but_never_suppress(home):
    s, outs = day(home, status_at=lambda m: "low confidence" if 20 <= m < 30 else "ok")
    o = [o for o in judged(outs) if o.activity == "EAT"][0]
    assert (o.status, o.confidence) == ("raised", "low") and "model unsure for 10 min" in o.reasons
    meds = [o for o in judged(outs) if o.activity == "TAKE MEDS"][0]
    assert meds.status == "raised"                      # one minute would be enough to suppress a dose


def test_minutes_without_any_estimate_suppress(home):
    msgs = [clock(at(0))]
    for m in range(1, 131):
        msgs += minute_msgs(m, est=not (20 <= m < 30))   # the model sent nothing for 10 minutes
    s, outs = run(home, msgs)
    o = [o for o in judged(outs) if o.activity == "EAT"][0]
    assert o.status == "suppressed" and o.reasons == ("no estimate from the model",)


def test_likely_out_during_the_window_suppresses(home):
    # BLE goes silent after the hallway at minute 10 and returns at minute 60
    s, outs = day(home, room_at=lambda m: "hallway" if m == 10 else (None if 10 < m < 60 else "kitchen"))
    o = [o for o in judged(outs) if o.activity == "EAT"][0]
    assert o.status == "suppressed" and "not detected (likely out)" in o.reasons


def test_a_stale_relevant_sensor_in_a_visited_room_lowers_confidence(home, limits):
    # c6 (kitchen) stale for the whole span; the resident is observed in the kitchen
    s, _ = run(home, [clock(at(0))])
    s = replace(s, sensors={**s.sensors, "c6": replace(s.sensors["c6"], stale_limit_s=60.0)})
    s, outs = day(s, until=130)
    o = [o for o in judged(outs) if o.activity == "EAT"][0]
    assert (o.status, o.confidence) == ("raised", "low") and "stale: c6" in o.reasons


def test_judged_only_when_the_estimates_reach_the_deadline(home):
    msgs = [clock(at(0))]
    for m in range(1, 131):
        msgs += minute_msgs(m, est=m <= 60)          # the model lags: no estimates after minute 60
    s, outs = run(home, msgs)
    assert not judged(outs)                           # time passed the deadline (95), estimates did not
    late = [estimate(at(m), "user1", "EAT" if 70 <= m < 76 else "OTHER") for m in range(61, 100)]
    s, outs = run(s, late)
    assert [o.status for o in judged(outs) if o.activity == "EAT"] == ["seen"]


def test_without_any_estimate_it_is_suppressed_after_the_wait(home, limits):
    msgs = [clock(at(0))]
    wait_min = int(limits.estimate_wait_s / 60)
    for m in range(1, 95 + wait_min + 2):
        msgs += minute_msgs(m, est=False)
    s, outs = run(home, msgs)
    o = [o for o in judged(outs) if o.activity == "EAT"][0]
    assert o.status == "suppressed" and o.reasons == ("no estimate from the model",)


def test_seen_later_resolves_the_alert(home):
    s, outs = day(home, until=200, activity_at=lambda m: "EAT" if 150 <= m < 155 else "OTHER")
    a = [a for out in outs for a in out.alerts if a.kind == "meal_not_confirmed"]
    assert [x.status for x in a] == ["active", "resolved"]
    assert a[1].resolution.startswith("seen later at")
    assert not [k for k in s.alerts if k.startswith("user1-eat-1")]


def test_an_alert_not_seen_later_stays_active_until_the_next_window(home):
    s, outs = day(home, until=23 * 60)                  # past the seen-later horizon, before the next window
    assert "user1-eat-1@2022-06-10" in s.alerts
    s, outs = run(s, [m for i in range(23 * 60 + 1, 24 * 60 + 10) for m in minute_msgs(i)])
    a = [a for out in outs for a in out.alerts if a.id == "user1-eat-1@2022-06-10"]
    assert [x.status for x in a] == ["expired"] and "next window opened" in a[0].resolution


def test_a_window_that_began_before_the_run_opens_nothing(home):
    s, outs = run(home, [clock(at(10))] + [m for i in range(11, 130) for m in minute_msgs(i)])
    assert not judged(outs)


def test_medication_is_a_notice_never_a_missed_dose(home):
    s, outs = day(home)
    a = [a for a in raised(outs) if a.kind == "medication_not_confirmed"][0]
    assert a.level == "notice" and "missed dose" not in a.title.lower()
    assert "Not a missed dose" in a.text


# ---- data alerts ----

def test_house_gap_raises_and_resolves(home, limits):
    s, outs = run(home, [clock(at(0)), ble(at(1), "user1", "kitchen"), clock(at(40)), ble(at(41), "user1", "kitchen")])
    a = [a for out in outs for a in out.alerts if a.kind == "house_gap"]
    assert [x.status for x in a] == ["active", "resolved"] and a[0].severity == "critical"


def test_stale_sensor_alert_is_explained_by_a_later_house_gap(home, limits):
    lim_min = limits.stale_s["p1"] / 60
    msgs = [clock(at(0)), sensor(at(0.5), "p1", "power", 50.0)]
    for m in range(1, int(lim_min) + 3):
        msgs += [sensor(at(m), "m6", "movement", 1.0, "motion"), clock(at(m, 30))]
    s, outs = run(home, msgs)
    assert any(a.kind == "sensor_stale" and a.sensor == "p1" for a in raised(outs))
    s, outs = run(s, [clock(at(lim_min + 40))])      # everything silent: a house gap
    res = [a for out in outs for a in out.alerts if a.kind == "sensor_stale" and a.status == "resolved"]
    assert res and res[0].resolution == "explained by the house gap"


def test_ble_lost_alert_but_not_during_a_house_gap(home, limits):
    cap_min = limits.sleep_cap_s["user1"] / 60
    msgs = [clock(at(0)), ble(at(1), "user1", "bedroom")]
    m = 2
    while m < cap_min + 5:                             # the home reports, user1's tag stays silent
        msgs += [sensor(at(m), "m6", "movement", 1.0, "motion"), clock(at(m, 30))]
        m += 10
    s, outs = run(home, msgs)
    a = [a for a in raised(outs) if a.kind == "not_detected_long"]
    assert len(a) == 1 and a[0].user == "user1" and "bedroom" in a[0].text
    s, outs = run(s, [ble(at(m), "user1", "bedroom")])
    assert [a.status for a in outs[0].alerts] == ["resolved"]

    s, outs = run(home, [clock(at(0)), ble(at(1), "user1", "bedroom")] +
                  [clock(at(x)) for x in range(60, int(cap_min) + 120, 60)])   # all silent, steps < 6 h
    assert s.house_gap is not None and not [a for a in raised(outs) if a.kind == "not_detected_long"]


def test_a_seek_closes_every_alert(home):
    s, outs = day(home)
    assert s.alerts
    s2 = transition(s, clock(at(-60)))
    assert s2.alerts == {} and {a.status for a in s2.outputs.alerts} == {"closed"}
    assert len(s2.outputs.alerts) == len(s.alerts)
