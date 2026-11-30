"""The transition system: new_state = transition(old_state, msg).

transition() is a pure function. It never modifies the old state and reads nothing outside its two
arguments (no wall clock, no files, no MQTT), so every rule is testable with a few synthetic
messages. It copies only what a message changes (copy-on-write); the old shadow deep-copied the
whole state per message, which made it lag behind a fast replay.

Every message except an estimate first moves simulated time to its ts. On the way, every whole
minute it passes is closed: the time rules run at that minute (fidelity.py) and one LedgerRow per
resident records what the twin saw then. Then the message is applied:

- clock:          the first one starts run 1; one that goes back, or jumps more than 6 h ahead
                  (the model service's rule, ml/service/core.py), is a seek or the loop back to
                  the first day: a new run starts, with everything unknown again.
- sensor:         its value (contact/movement/vibration as their state text, so "open" never
                  depends on 0 or 1), last seen; ends a stale interval, an ambient outage, a house gap.
- location:       the resident's BLE room, "away" included (observed); ends "not detected".
- bpm, steps:     the wristband; steps are a count since the band's own reset.
- activity:       the model's estimate, stored as estimated (status ok) or unknown, never observed.
                  It does NOT move time: it is about a minute the clock has already passed.
                  Ignored if it is from before this run (a retained one), or older than the one kept.
- true_activity:  refused. Labels never feed the twin's state: they go to the validation store.

Ported from dte-sdhar-shadow shadow/transition.py; the differences are in docs/backend.md.
"""
from __future__ import annotations

import copy
from dataclasses import replace
from datetime import datetime

from backend.twin import alerts, fidelity
from backend.twin.messages import ACTIVITY, BPM, CLOCK, LOCATION, SENSOR, STEPS, TRUE_ACTIVITY, Msg
from backend.twin.state import (AWAY, ESTIMATED, INDOOR_ROOMS, OBSERVED, ONE_MIN, UNKNOWN, Band, Estimate,
                                Home, LedgerRow, Outputs, Value, floor_minute, initial_state)

STATE_TEXT_TYPES = ("contact", "movement", "vibration")
STEPS_PLACE_S = 120.0     # a step-count rise is placed in a minute only if the previous reading is this recent


class Tx:
    """One transition: a shallow copy of the old state whose sensors and residents are copied on
    their first change (tx.sensor(id), tx.resident(user)), and the outputs it collects."""

    def __init__(self, old: Home, new_run: bool = False):
        h = copy.copy(old)
        h.sensors = dict(old.sensors)
        h.residents = dict(old.residents)
        self.h = h
        self.new_run = new_run
        self._own: set = set()
        self.closed: list = []
        self.opened: list = []
        self.ended: list = []
        self.estimates: list = []
        self.alerts: list = []
        self.occurrences: list = []

    def sensor(self, sensor_id: str):
        key = ("s", sensor_id)
        if key not in self._own:
            self.h.sensors[sensor_id] = copy.copy(self.h.sensors[sensor_id])
            self._own.add(key)
        return self.h.sensors[sensor_id]

    def resident(self, user: str):
        key = ("r", user)
        if key not in self._own:
            self.h.residents[user] = copy.copy(self.h.residents[user])
            self._own.add(key)
        return self.h.residents[user]

    def done(self) -> Home:
        if self.h.now is not None:
            alerts.finish(self)
        self.h.outputs = Outputs(self.new_run, tuple(self.closed), tuple(self.opened), tuple(self.ended),
                                 tuple(self.estimates), tuple(self.alerts), tuple(self.occurrences))
        return self.h


def transition(state: Home, msg: Msg) -> Home:
    """Apply one message to a copy of the state and return the copy. The old state is never changed."""
    if msg.kind == TRUE_ACTIVITY:
        raise ValueError("the twin never takes the true activity: it goes to the validation store only")
    if msg.kind == CLOCK and is_new_run(state, msg.ts):
        tx = Tx(initial_state(state.limits, run_id=state.run_id + 1, run_start=msg.ts), new_run=True)
        alerts.close_all(tx, state.alerts, msg.ts)
    elif state.now is None:
        return Tx(state).done()          # nothing before the first clock message: no run yet
    else:
        tx = Tx(state)
    if msg.kind == ACTIVITY:
        apply_activity(tx, msg)
        return tx.done()
    advance_to(tx, msg.ts)
    if msg.kind == CLOCK:
        p = msg.payload
        tx.h.clock = {"speed": p.get("speed"), "paused": p.get("paused"), "day": p.get("day"), "days": p.get("days")}
    elif msg.kind == SENSOR:
        apply_sensor(tx, msg)
    elif msg.kind == LOCATION:
        apply_location(tx, msg)
    elif msg.kind in (BPM, STEPS):
        apply_band(tx, msg)
    else:
        raise ValueError(f"the twin does not take {msg.kind!r} messages")
    return tx.done()


def is_new_run(state: Home, t: datetime) -> bool:
    """The first clock, or one that goes back or jumps ahead by more than the seek limit."""
    if state.now is None:
        return True
    return t < state.now or fidelity.seconds(t, state.now) > state.limits.seek_jump_s


# ---- time ----

def advance_to(tx: Tx, t: datetime) -> None:
    """Move time to t, closing every whole minute on the way (a message never moves time back)."""
    h = tx.h
    if t <= h.now:
        return
    m = floor_minute(h.now) + ONE_MIN
    while m <= t:
        fidelity.advance_time(tx, m)
        close_minute(tx, m)
        m += ONE_MIN
    fidelity.advance_time(tx, t)


def settle_room(tx: Tx, user: str, t: datetime) -> None:
    """The candidate room becomes the settled one once BLE has held it for room_debounce_s."""
    r = tx.h.residents[user]
    if r.candidate_room is not None and fidelity.seconds(t, r.candidate_since) >= tx.h.limits.room_debounce_s:
        w = tx.resident(user)
        w.settled_room, w.candidate_room, w.candidate_since = w.candidate_room, None, None


def close_minute(tx: Tx, minute: datetime) -> None:
    """One ledger row per resident: the state at the end of `minute`; the wristband's per-minute
    sums start again. The ledger is what the care metrics are computed from."""
    h = tx.h
    for user in h.residents:
        settle_room(tx, user, minute)
    for user, r in h.residents.items():
        band = r.band
        alive = band.last_ts is not None and fidelity.seconds(minute, band.last_ts) < h.limits.band_silent_s
        tx.closed.append(LedgerRow(
            run_id=h.run_id, minute=minute, user=user, room=r.location.value, room_provenance=r.location.provenance,
            detection=r.detection, reading=r.not_detected.reading if r.not_detected else None,
            house_gap=h.house_gap is not None, ambient_outage=h.ambient_outage is not None, band_alive=alive,
            steps=band.minute_steps if alive else None,
            bpm=band.minute_bpm_sum / band.minute_bpm_n if band.minute_bpm_n else None,
            steps_counter=band.minute_counter, settled_room=r.settled_room))
        if band.minute_steps or band.minute_bpm_n or band.minute_counter is not None:
            tx.resident(user).band = replace(band, minute_steps=0.0, minute_bpm_sum=0.0, minute_bpm_n=0,
                                             minute_counter=None)


def end_house_gap(tx: Tx, t: datetime) -> None:
    h = tx.h
    h.last_any_ts = t if h.last_any_ts is None else max(h.last_any_ts, t)
    if h.house_gap is not None:
        tx.ended.append(replace(h.house_gap, end=t))
        h.house_gap = None
        h.last_outage_end = t


# ---- messages ----

def apply_sensor(tx: Tx, msg: Msg) -> None:
    p, t, h = msg.payload, msg.ts, tx.h
    sid, etype = str(p["sensor_id"]), str(p["sensor_type"])
    if sid not in h.sensors:
        raise ValueError(f"unknown sensor {sid!r}")
    if etype not in h.sensors[sid].values:
        raise ValueError(f"sensor {sid} sends no {etype!r} events")
    end_house_gap(tx, t)
    h.last_ambient_ts = t if h.last_ambient_ts is None else max(h.last_ambient_ts, t)
    if h.ambient_outage is not None:
        tx.ended.append(replace(h.ambient_outage, end=t))
        h.ambient_outage = None
        h.last_outage_end = t
    s = tx.sensor(sid)
    value = p.get("state") if etype in STATE_TEXT_TYPES and p.get("state") is not None else p.get("value")
    s.values = {**s.values, etype: Value(value, OBSERVED, t)}
    if etype in s.last_known:
        s.last_known = {k: v for k, v in s.last_known.items() if k != etype}
    s.last_seen = t
    fidelity.end_stale(tx, sid, t)


def resident_of(tx: Tx, msg: Msg):
    user = str(msg.payload["user"])
    if user not in tx.h.residents:
        raise ValueError(f"unknown resident {user!r}")
    return user


def apply_location(tx: Tx, msg: Msg) -> None:
    user, t = resident_of(tx, msg), msg.ts
    end_house_gap(tx, t)
    r = tx.resident(user)
    if r.not_detected is not None:
        tx.ended.append(replace(r.not_detected, end=t))
        r.not_detected = None
    r.last_ble_ts = t
    if r.first_ble_ts is None:
        r.first_ble_ts = t
    room = msg.payload.get("room")
    if room in INDOOR_ROOMS or room == AWAY:
        r.location = Value(room, OBSERVED, t)
        r.last_known_room = r.location
        r.last_room = room
        settle_room(tx, user, t)            # the room held so far may already count, before it changes
        if room == r.settled_room:
            r.candidate_room = r.candidate_since = None
        elif room != r.candidate_room:
            r.candidate_room, r.candidate_since = room, t
    else:                                   # the tag was seen, but in no known room
        r.location = Value(None, UNKNOWN, t)


def apply_band(tx: Tx, msg: Msg) -> None:
    user, t = resident_of(tx, msg), msg.ts
    end_house_gap(tx, t)
    r = tx.resident(user)
    band = replace(r.band, last_ts=t)
    v = msg.payload.get("value")
    if v is not None:
        v = float(v)
        if msg.kind == BPM:
            band = replace(band, bpm=Value(v, OBSERVED, t), minute_bpm_sum=band.minute_bpm_sum + v,
                           minute_bpm_n=band.minute_bpm_n + 1)
        else:
            # The count is the band's daily total; readings come only while the resident moves. A rise
            # is placed in this minute only if the previous reading is at most STEPS_PLACE_S old: after a
            # longer silence (out of home, the band off) the steps happened at some unknown time. The
            # day's total comes from the count itself (metrics.py), not from these placed steps.
            prev, prev_ts = band.steps_counter, band.steps_ts
            placed = (v - prev if prev is not None and v >= prev and prev_ts is not None
                      and fidelity.seconds(t, prev_ts) <= STEPS_PLACE_S else 0.0)
            band = replace(band, steps_counter=v, steps_ts=t, minute_steps=band.minute_steps + placed,
                           minute_counter=v)
    r.band = band


def apply_activity(tx: Tx, msg: Msg) -> None:
    h, minute = tx.h, msg.ts
    user = resident_of(tx, msg)
    if minute < floor_minute(h.run_start) or fidelity.seconds(minute, h.now) > h.limits.seek_jump_s:
        return                              # from before this run (a retained one), or from nowhere near it
    p = msg.payload
    ok = p.get("status") == "ok"
    top3 = tuple((str(k), float(v)) for k, v in (p.get("top3") or p.get("probs") or {}).items())
    est = Estimate(minute=minute, activity=p.get("activity"), model_activity=p.get("model_activity"),
                   confidence=None if p.get("confidence") is None else float(p["confidence"]),
                   group=p.get("group"), top3=top3, status=p.get("status"),
                   warnings=tuple(str(w) for w in p.get("warnings") or ()), model_version=p.get("model_version"),
                   provenance=ESTIMATED if ok else UNKNOWN, reason=None if ok else p.get("status"))
    tx.estimates.append((user, est))
    h.horizon = {**h.horizon, user: max(minute, h.horizon.get(user, minute))}
    alerts.count_estimate(tx, user, est)          # also a late one: it is about a minute of some span
    alerts.judge_due(tx)                          # the estimates may have caught up with a deadline
    r = h.residents[user]
    if r.estimate.minute is not None and minute < r.estimate.minute:
        return                              # late: kept in the ledger, not as the current estimate
    w = tx.resident(user)
    if w.estimate.provenance == ESTIMATED:
        w.last_known_estimate = w.estimate
    w.estimate = est
