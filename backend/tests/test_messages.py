from __future__ import annotations

import pytest

from backend.twin.messages import ACTIVITY, CLOCK, LOCATION, SENSOR, TRUE_ACTIVITY, parse


def test_topics_map_to_kinds():
    assert parse("home/replay/clock", b'{"sim_ts":"2022-06-14T07:30:05.123456Z","speed":60}').kind == CLOCK
    m = parse("home/sensors/contact/c6", '{"ts":"2022-06-14T07:30:05Z","value":0.0,"state":"open"}')
    assert (m.kind, m.payload["sensor_id"], m.payload["sensor_type"]) == (SENSOR, "c6", "contact")
    assert parse("home/residents/user1/location", '{"ts":"2022-06-14T07:30:05Z","room":"away"}').kind == LOCATION
    assert parse("home/residents/user2/true_activity", '{"ts":"2022-06-14T07:30:05Z","activity":null}').kind == TRUE_ACTIVITY


def test_estimate_time_is_its_minute():
    m = parse("home/residents/user1/activity", '{"ts":"2022-06-14T07:30:00Z","minute":"2022-06-14T07:31:00Z"}')
    assert m.kind == ACTIVITY and m.ts.minute == 31 and m.ts.tzinfo is not None


@pytest.mark.parametrize("topic", ["home/twin/state", "home/replay/control", "other/x"])
def test_other_topics_are_ignored(topic):
    assert parse(topic, "{}") is None


def test_bad_payload_raises():
    with pytest.raises((ValueError, KeyError, TypeError)):
        parse("home/replay/clock", "[1, 2]")
