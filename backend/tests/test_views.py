"""How the state is worded for the dashboard and the MQTT contract."""
from __future__ import annotations

from backend.tests.helpers import at, ble, clock, run
from backend.twin import views
from backend.twin.transition import transition


def user1(state) -> dict:
    return next(r for r in views.state(state)["residents"] if r["user"] == "user1")


def test_ble_away_is_observed_and_says_ble(empty):
    s, _ = run(empty, [clock(at(0)), ble(at(1), "user1", "away")])
    r = user1(s)
    assert r["location"]["value"] == "away" and r["location"]["provenance"] == "observed"
    assert r["location_label"] == "away · BLE"


def test_hall_rule_is_estimated_likely_out_never_away(empty):
    s, _ = run(empty, [clock(at(0)), ble(at(1), "user1", "hallway"), clock(at(30))])
    r = user1(s)
    assert r["location"]["value"] == "likely_out" and r["location"]["provenance"] == "estimated"
    assert r["location_label"] == "likely out · last seen hallway"
    assert "away" not in r["location_label"]
    assert r["observability"]["why"] == "no BLE fix since the hallway: the hall rule estimates they went out"


def test_after_ble_away_then_silence_it_is_still_only_likely_out(empty):
    s, _ = run(empty, [clock(at(0)), ble(at(1), "user1", "away"), clock(at(30))])
    r = user1(s)
    assert (r["location"]["value"], r["location"]["provenance"]) == ("likely_out", "estimated")
    assert r["location_label"] == "likely out · BLE last said away"
    # its own explanation: BLE reported away and then went silent, not "the hall rule estimates they went out"
    assert r["observability"]["why"] == "no BLE fix since BLE reported them away: likely still out"
    assert "hall rule" not in r["observability"]["why"]


def test_a_room_says_ble_and_unknown_says_why(empty):
    s, _ = run(empty, [clock(at(0)), ble(at(1), "user1", "living_room")])
    assert user1(s)["location_label"] == "living room · BLE"
    s = transition(s, clock(at(30)))                        # not detected, last seen inside
    assert user1(s)["location_label"] == "unknown · last seen living room"
    assert user1(transition(empty, clock(at(0))))["location_label"] == "unknown · no BLE fix yet"
