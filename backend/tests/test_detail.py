"""GET /api/day?detail=1 (backend/twin/detail.py): the room, heart rate and step count of one
resident's local day, minute by minute, read the way the timeline and the care metrics read it."""
from __future__ import annotations

from datetime import date

from backend.tests.test_metrics import MIN, row, span
from backend.twin import detail
from backend.twin import metrics as M
from backend.twin import timeline
from backend.twin.state import ESTIMATED, LIKELY_OUT, OBSERVED

D0, D1 = M.day_span(date(2022, 6, 10))


def test_rooms_follow_the_settled_room_and_agree_with_the_out_of_home_lane():
    rows = span(D0, D0 + 30 * MIN, room="bedroom")
    rows += span(D0 + 30 * MIN, D0 + 32 * MIN, room="bathroom", settled="bedroom")      # a flicker: not settled
    rows += span(D0 + 32 * MIN, D0 + 40 * MIN, room="kitchen")
    rows += span(D0 + 40 * MIN, D0 + 50 * MIN, room="away", prov=OBSERVED)                # BLE away
    rows += span(D0 + 50 * MIN, D0 + 60 * MIN, room=LIKELY_OUT, prov=ESTIMATED)           # the hall rule
    rows += span(D0 + 60 * MIN, D0 + 70 * MIN, room="kitchen", house_gap=True)
    d = detail.day_detail(rows, D0, D1)
    assert [(s["from"], s["to"], s["room"]) for s in d["rooms"]] == [
        (0, 32, "bedroom"), (32, 40, "kitchen"), (40, 60, "out"), (60, 1440, None)]
    lane = timeline.day(rows, D0, D1)["location"]
    out = [(s["from"], s["to"]) for s in lane if s["kind"].startswith("out")]
    assert sum(b - a for a, b in out) == sum(s["to"] - s["from"] for s in d["rooms"] if s["room"] == "out")


def test_room_when_the_settled_room_is_still_away():
    # BLE places them again, but the debounced room has not caught up: the room BLE gives, not "away"
    assert detail.place(row(D0, room="hallway", settled="away")) == "hallway"


def test_heart_rate_per_minute_and_steps_only_where_the_counter_changes():
    rows = span(D0, D0 + 3 * MIN, bpm=61.26)
    rows += span(D0 + 3 * MIN, D0 + 5 * MIN, band=False)
    rows[1]["steps_counter"] = 120
    rows[2]["steps_counter"] = 120
    rows[4]["steps_counter"] = 180
    d = detail.day_detail(rows, D0, D1)
    assert d["bpm"][:6] == [61.3, 61.3, 61.3, None, None, None]
    assert len(d["bpm"]) == 1440
    assert d["steps"] == [[1, 120], [4, 180]]


def test_the_live_day_stops_at_now():
    rows = span(D0, D0 + 90 * MIN)
    d = detail.day_detail(rows, D0, D1, until=D0 + 60 * MIN)
    assert len(d["bpm"]) == 60 and d["rooms"][-1]["to"] == 60
