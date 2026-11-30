"""Fidelity: how far the twin can trust its own data. The time-based rules, applied by
transition.py whenever simulated time moves on (at every minute boundary and every message).

Ported from the old shadow (dte-sdhar-shadow shadow/fidelity.py), with the limits now read from
ml/model/meta.json where the activity model judges the same condition (backend/twin/limits.py):

- house gap:       nothing from any source (ambient, BLE, wristband) for house_gap_s, the model's
                   "no data" limit. Old shadow: ambient sensors only, 18.6 min.
- ambient outage:  no ambient event for ambient_outage_s while BLE or a wristband still report
                   (the model's "no ambient sensor event" warning). It is closed when a house gap
                   opens, so the two never overlap: one cause at a time.
- not detected:    no BLE row of a resident for not_detected_s (learned on days 1-40); the hall
                   rule reads it as likely out (last BLE room hallway or away) or last seen inside,
                   which turns into BLE lost after the resident's longest training sleep.
- stale sensor:    one sensor silent for longer than its limit (the model's "silent" limit).

Root-cause suppression: while a house gap or an ambient outage is open, no sensor turns stale,
and the stale flags already set are cleared (that sensor's silence has a cause that explains it);
afterwards a sensor's silence counts from the end of the outage. This is where the twin knowingly
differs from the model, which keeps warning about single sensors during an ambient outage
(docs/mqtt.md, limits table).
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from backend.twin import alerts

from backend.twin.state import (AMBIENT_OUTAGE, AWAY, BLE_LOST, ESTIMATED, HOUSE_GAP, LAST_SEEN_INSIDE,
                                 LIKELY_OUT, NOT_DETECTED_GAP, SENSOR_STALE, UNKNOWN, Estimate, Gap, Value)


def seconds(later: datetime, earlier: datetime) -> float:
    return (later - earlier).total_seconds()


def forget(tx, sensor_id: str) -> None:
    """Every observed value of the sensor becomes unknown; the old one stays in last_known."""
    s = tx.sensor(sensor_id)
    kept = {t: v for t, v in s.values.items() if v.ts is not None}
    if kept:
        s.last_known = {**s.last_known, **kept}
        s.values = {t: Value() for t in s.values}


def end_stale(tx, sensor_id: str, at: datetime, why: str | None = None) -> None:
    """why: "superseded by house_gap" when an outage takes over as the cause (for the alert's resolution)."""
    s = tx.sensor(sensor_id)
    if s.stale is not None:
        tx.ended.append(replace(s.stale, end=at, reading=why))
        s.stale = None


def estimate_unknown(tx, user: str, now: datetime, reason: str) -> None:
    """The resident's activity becomes unknown from now on (a later estimate that has already
    arrived is kept: the model applied its own rule to that minute)."""
    r = tx.resident(user)
    if r.estimate.minute is not None and r.estimate.minute > now:
        return
    if r.estimate.provenance == ESTIMATED:
        r.last_known_estimate = r.estimate
    r.estimate = Estimate(minute=now, model_version=r.estimate.model_version, provenance=UNKNOWN, reason=reason)


def check_house_gap(tx) -> None:
    h = tx.h
    ref = h.last_any_ts or h.run_start
    if h.house_gap is not None or ref is None or seconds(h.now, ref) < h.limits.house_gap_s:
        return
    h.house_gap = Gap(HOUSE_GAP, start=ref, detected_at=h.now)
    tx.opened.append(h.house_gap)
    if h.ambient_outage is not None:          # one cause at a time: the house gap takes over
        tx.ended.append(replace(h.ambient_outage, end=max(ref, h.ambient_outage.start)))
        h.ambient_outage = None
    for sid in list(h.sensors):
        end_stale(tx, sid, h.now, f"superseded by {HOUSE_GAP}")
        forget(tx, sid)
    for user in list(h.residents):
        estimate_unknown(tx, user, h.now, "house gap")


def check_ambient_outage(tx) -> None:
    h = tx.h
    if h.house_gap is not None or h.ambient_outage is not None:
        return
    ref = h.last_ambient_ts or h.run_start
    if ref is None or seconds(h.now, ref) < h.limits.ambient_outage_s:
        return
    # the same age as the model's warning; the interval starts no earlier than the last house gap's end
    start = max(ref, h.last_outage_end) if h.last_outage_end is not None else ref
    h.ambient_outage = Gap(AMBIENT_OUTAGE, start=start, detected_at=h.now)
    tx.opened.append(h.ambient_outage)
    for sid in list(h.sensors):
        end_stale(tx, sid, h.now, f"superseded by {AMBIENT_OUTAGE}")
        forget(tx, sid)


def read_not_detected(last_room: str | None, exit_room: str) -> str:
    """The hall rule: after the hallway (the way out), after "away", or with no room seen yet, the
    resident is likely out."""
    return LIKELY_OUT if last_room in (None, exit_room, AWAY) else LAST_SEEN_INSIDE


def check_not_detected(tx) -> None:
    h = tx.h
    for user, r in h.residents.items():
        if r.not_detected is not None:
            gap = r.not_detected
            if gap.reading == LAST_SEEN_INSIDE and seconds(h.now, gap.start) > h.limits.sleep_cap_s.get(user, float("inf")):
                w = tx.resident(user)
                w.not_detected = replace(gap, reading=BLE_LOST)
                tx.opened.append(w.not_detected)   # a new reading of the same interval, for the store
            continue
        if r.last_ble_ts is None or seconds(h.now, r.last_ble_ts) < h.limits.not_detected_s:
            continue
        w = tx.resident(user)
        reading = read_not_detected(r.last_room, h.limits.exit_room)
        w.not_detected = Gap(NOT_DETECTED_GAP, start=r.last_ble_ts, detected_at=h.now, user=user,
                             reading=reading, last_room=r.last_room)
        tx.opened.append(w.not_detected)
        # the hall rule's inference is its own value, never "away": away is what BLE itself reports
        w.location = Value(LIKELY_OUT, ESTIMATED, h.now) if reading == LIKELY_OUT else Value(None, UNKNOWN, h.now)


def stale_reference(h, s) -> datetime | None:
    """Where a sensor's silence starts: its last event, the run start or the end of the latest
    house gap or ambient outage, whichever is latest."""
    cands = [t for t in (s.last_seen, h.run_start, h.last_outage_end) if t is not None]
    return max(cands) if cands else None


def check_stale(tx) -> None:
    h = tx.h
    if h.house_gap is not None or h.ambient_outage is not None:
        return                                # root-cause suppression
    for sid, s in h.sensors.items():
        if s.stale is not None:
            continue
        ref = stale_reference(h, s)
        if ref is not None and seconds(h.now, ref) >= s.stale_limit_s:
            w = tx.sensor(sid)
            w.stale = Gap(SENSOR_STALE, start=ref, detected_at=h.now, sensor=sid)
            tx.opened.append(w.stale)
            forget(tx, sid)


def advance_time(tx, now: datetime) -> None:
    """Move simulated time to `now` and apply every time-based rule."""
    tx.h.now = now
    check_house_gap(tx)
    check_ambient_outage(tx)
    check_not_detected(tx)
    check_stale(tx)
    alerts.update(tx)
