"""Alerts: pure rules on the state, for a person to act on (no actuation). Ported from the old shadow
(dte-sdhar-shadow shadow/alerts.py) and extended with the data alerts.

Routine alerts. Every monitored routine (a learned usual window, backend/config/baselines.json) has
one occurrence per day:

1. open      when simulated time passes the window start (not for a window that began before the run);
2. watch     the span = window start -> deadline (window end + grace): count the minutes the model shows
             the activity with status ok (count_estimate), note the rooms the resident is observed in and
             every relevant sensor that is stale at some moment;
3. judge     once the model's estimates have reached the deadline (or after estimate_wait_s without them):
             - seen:       at least seen_min minutes (EAT 5, TAKE MEDS 1);
             - suppressed: one unobserved stretch of the span (house gap, ambient outage, likely out,
                           BLE lost, location unknown, or minutes with no estimate from the model at all)
                           lasts at least seen_min minutes: it could have happened unseen, so the twin
                           says nothing;
             - raised:     otherwise an alert (EAT: "meal not confirmed") or a notice (TAKE MEDS: "dose not
                           confirmed", never "missed dose"), low confidence if a shorter unobserved
                           stretch, a "not detected, last seen inside" stretch, minutes the model was
                           unsure about, or a stale relevant sensor in a room the resident was observed in
                           touched the span;

The principle: unobserved suppresses, uncertain raises with low confidence. Unobserved means the twin
had no data to judge from (a gap, the resident out of range, no estimate at all), so it cannot tell
whether the activity happened and says nothing. Uncertain means the data was there and the model
looked but could not decide (status not ok); the missing confirmation is then information about a
home the twin could see, so the alert is raised, marked low confidence with the reason. It is the
twin's usual split between unknown and estimated (docs/backend.md, "Alerts").
4. seen later: a raised one stays watched until the midpoint between its deadline and the next window
             start of the same resident and activity (monitored or not); if the model shows the activity
             for enough minutes by then, the alert is resolved ("seen later"). Otherwise it stays
             active for the carer until the same routine's next window opens (status expired, kept in
             the history): the horizon decides what still counts as this meal, not how long a person
             has to see the alert.

The occurrence is judged when the estimates have caught up, not one clock tick after the deadline as in
the old shadow: at 3600x one clock message moves time 30 minutes, before the model has sent those
minutes, and judging early would raise alerts for meals the model was about to report.

Data alerts follow the gaps of fidelity.py: no data from the home (house gap), ambient sensors silent
(ambient outage), a stale sensor, and a resident not detected for long (BLE lost, not during a house
gap, which explains it). Each is resolved when its gap ends. A seek or loop closes every alert.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from backend.twin.routines import LOCAL, Routine, local_hhmm
from backend.twin.state import (AMBIENT_OUTAGE, BLE_LOST, ESTIMATED, HOUSE_GAP, INDOOR_ROOMS, LAST_SEEN_INSIDE,
                                NOT_DETECTED_GAP, OBSERVED, ONE_MIN, SENSOR_STALE, Alert, Gap, Occurrence,
                                floor_minute)

OPEN, SEEN, SUPPRESSED, RAISED = "open", "seen", "suppressed", "raised"
NORMAL, LOW = "normal", "low"
LEVEL = {"EAT": "alert", "TAKE MEDS": "notice"}
RECENT_GAPS_KEEP = timedelta(days=2)

# kinds of unobserved stretches (the reasons of a suppressed occurrence)
U_HOUSE_GAP = "house gap"
U_AMBIENT = "ambient outage"
U_LIKELY_OUT = "not detected (likely out)"
U_BLE_LOST = "BLE lost"
U_LOCATION = "location unknown"
U_MODEL = "no estimate from the model"
SHORT_STRETCH = "short unobserved stretch"
INSIDE = "not detected, last seen inside"


# ---- the occurrence life cycle ----

def update(tx) -> None:
    """At every time step: open new occurrences, watch the open ones, judge the due ones."""
    open_new(tx)
    watch(tx)
    judge_due(tx)
    expire(tx)


def open_new(tx) -> None:
    h = tx.h
    for r in h.limits.routines:
        if not r.monitored:
            continue
        start = r.latest_start(h.now)
        if h.run_start is None or start < h.run_start:
            continue                    # the window began before the run: no data for its beginning
        last = h.last_opened.get(r.id)
        if last is not None and start <= last:
            continue
        end = start + timedelta(minutes=r.width_min)
        deadline = end + timedelta(seconds=h.limits.grace_s)
        nxt = min(o.next_start_after(start) for o in h.limits.routines
                  if o.user == r.user and o.activity == r.activity)
        watch_until = max(deadline, deadline + (nxt - deadline) / 2)
        for old_id, old in list(h.alerts.items()):   # yesterday's alert of this routine gives way
            if old_id.startswith(r.id + "@"):
                resolve_alert(tx, old_id, start, f"not seen later; the next window opened at {local_hhmm(start)}",
                              status="expired")
        h.occurrences = h.occurrences + (Occurrence(
            routine_id=r.id, user=r.user, activity=r.activity, level=LEVEL.get(r.activity, "alert"),
            seen_min=r.seen_min_minutes, start=start, end=end, deadline=deadline, watch_until=watch_until),)
        h.last_opened = {**h.last_opened, r.id: start}


def routine(h, routine_id: str) -> Routine:
    return next(r for r in h.limits.routines if r.id == routine_id)


def watch(tx) -> None:
    h = tx.h
    changed = False
    out = []
    for o in h.occurrences:
        if o.status == OPEN and o.start <= h.now <= o.deadline:
            loc = h.residents[o.user].location
            rooms = o.visited_rooms
            if loc.provenance == OBSERVED and loc.value in INDOOR_ROOMS and loc.value not in rooms:
                rooms = rooms + (loc.value,)
            stale = o.stale_sensors + tuple(s for s in routine(h, o.routine_id).relevant_sensors
                                            if h.sensors[s].stale is not None and s not in o.stale_sensors)
            if rooms != o.visited_rooms or stale != o.stale_sensors:
                o = replace(o, visited_rooms=rooms, stale_sensors=stale)
                changed = True
        out.append(o)
    if changed:
        h.occurrences = tuple(out)


def judge_due(tx) -> None:
    h = tx.h
    if not any(o.status == OPEN and h.now >= o.deadline for o in h.occurrences):
        return
    out = []
    for o in h.occurrences:
        if o.status == OPEN and h.now >= o.deadline:
            horizon = h.horizon.get(o.user)
            caught_up = horizon is not None and horizon >= floor_minute(o.deadline)
            if caught_up or (h.now - o.deadline).total_seconds() >= h.limits.estimate_wait_s:
                o = judge(tx, o)
        out.append(o)
    h.occurrences = tuple(out)


def expire(tx) -> None:
    """Forget judged occurrences (a raised one after its seen-later horizon). Its alert stays active
    for the carer until the same routine opens its next window (open_new)."""
    h = tx.h
    keep = tuple(o for o in h.occurrences if o.status == OPEN or (o.status == RAISED and h.now < o.watch_until))
    if len(keep) != len(h.occurrences):
        h.occurrences = keep


def judge(tx, o: Occurrence) -> Occurrence:
    h = tx.h
    if o.seen >= o.seen_min:
        o = replace(o, status=SEEN, evaluated_at=h.now)
        tx.occurrences.append(o)
        return o
    stretches, inside = unobserved_stretches(h, o)
    long = [kinds for start, end, kinds in stretches if (end - start).total_seconds() >= o.seen_min * 60]
    if long:
        o = replace(o, status=SUPPRESSED, evaluated_at=h.now, reasons=tuple(sorted({k for ks in long for k in ks})))
        tx.occurrences.append(o)
        return o
    reasons = []
    if stretches:
        reasons.append(SHORT_STRETCH)
    if inside:
        reasons.append(INSIDE)
    # a stale sensor counts only in a room the resident was observed in during the span (old shadow, M6):
    # a stale bedroom sensor says nothing about a meal eaten in the kitchen
    unsure = len(o.est_minutes - o.ok_minutes)
    if unsure:
        reasons.append(f"model unsure for {unsure} min")
    counted = sorted(s for s in o.stale_sensors if h.sensors[s].room in o.visited_rooms)
    if counted:
        reasons.append("stale: " + ", ".join(counted))
    o = replace(o, status=RAISED, evaluated_at=h.now, reasons=tuple(reasons), confidence=LOW if reasons else NORMAL)
    tx.occurrences.append(o)
    raise_alert(tx, routine_alert(h, o))
    return o


def count_estimate(tx, user: str, est) -> None:
    """One estimate of the model (also a late one): counts for the occurrences whose span holds its minute."""
    h = tx.h
    if not h.occurrences:
        return
    ok = est.provenance == ESTIMATED
    out, changed = [], False
    for o in h.occurrences:
        m = est.minute
        if o.user != user or m <= o.start or m in o.ok_minutes:
            out.append(o)
            continue
        if not ok:                                  # an unsure minute: observed, not classified
            if o.status == OPEN and m <= o.deadline and m not in o.est_minutes:
                o = replace(o, est_minutes=o.est_minutes | {m})
                changed = True
            out.append(o)
            continue
        hit = est.activity == o.activity
        if o.status == OPEN and m <= o.deadline:
            o = replace(o, ok_minutes=o.ok_minutes | {m}, est_minutes=o.est_minutes | {m}, seen=o.seen + hit)
            changed = True
        elif o.status == RAISED and m <= o.watch_until and hit:
            o = replace(o, ok_minutes=o.ok_minutes | {m}, later=o.later + 1)
            if o.seen_later_at is None and o.seen + o.later >= o.seen_min:
                o = replace(o, seen_later_at=m)
                tx.occurrences.append(o)
                resolve_alert(tx, occurrence_id(o), m, f"seen later at {local_hhmm(m)}")
            changed = True
        out.append(o)
    if changed:
        h.occurrences = tuple(out)


# ---- unobserved stretches ----

def unobserved_stretches(h, o: Occurrence) -> tuple[list, bool]:
    """The merged stretches of the span in which the twin could not observe the resident, as
    (start, end, kinds), and whether a "not detected, last seen inside" interval touched the span."""
    r = h.residents[o.user]
    gaps = list(h.recent_gaps) + [g for g in (h.house_gap, h.ambient_outage, r.not_detected) if g is not None]
    intervals, inside = [], False
    for g in gaps:
        end = g.end or h.now
        if g.kind == HOUSE_GAP:
            kind = U_HOUSE_GAP
        elif g.kind == AMBIENT_OUTAGE:
            kind = U_AMBIENT
        elif g.kind == NOT_DETECTED_GAP and g.user == o.user:
            if g.reading == LAST_SEEN_INSIDE:
                inside = inside or overlaps(g.start, end, o)
                continue
            kind = U_BLE_LOST if g.reading == BLE_LOST else U_LIKELY_OUT
        else:
            continue
        intervals.append((g.start, end, kind))
    if h.run_start is not None:                       # before the resident's first BLE row of the run
        intervals.append((h.run_start, r.first_ble_ts or h.now, U_LOCATION))
    m = floor_minute(o.start) + ONE_MIN               # minutes of the span with no estimate at all
    while m <= o.deadline:
        if m not in o.est_minutes:
            intervals.append((m - ONE_MIN, m, U_MODEL))
        m += ONE_MIN
    clipped = [(max(s, o.start), min(e, o.deadline), k) for s, e, k in intervals if overlaps(s, e, o)]
    return merge(clipped), inside


def overlaps(start: datetime, end: datetime, o: Occurrence) -> bool:
    return start < o.deadline and end > o.start


def merge(intervals: list) -> list:
    """Overlapping or touching intervals -> one stretch with the set of their kinds."""
    merged: list = []
    for start, end, kind in sorted(intervals, key=lambda x: x[0]):
        if merged and start <= merged[-1][1]:
            s, e, kinds = merged[-1]
            merged[-1] = (s, max(e, end), kinds | {kind})
        else:
            merged.append((start, end, {kind}))
    return merged


# ---- alerts ----

def occurrence_id(o: Occurrence) -> str:
    return f"{o.routine_id}@{o.start.astimezone(LOCAL).date()}"


def routine_alert(h, o: Occurrence) -> Alert:
    window = f"{local_hhmm(o.start)}-{local_hhmm(o.end)}"
    if o.activity == "TAKE MEDS":
        kind, title = "medication_not_confirmed", "Medication dose not confirmed"
        text = (f"{o.user}: the model saw no dose in the usual window {window} (checked until "
                f"{local_hhmm(o.deadline)}). Not a missed dose: the model does not see every dose.")
    else:
        kind, title = "meal_not_confirmed", "Meal not confirmed"
        text = (f"{o.user}: the model showed eating for {o.seen} of the {o.seen_min} minutes needed in the "
                f"usual window {window} (checked until {local_hhmm(o.deadline)}).")
    return Alert(id=occurrence_id(o), kind=kind, level=o.level, severity="warning", title=title, text=text,
                 raised_at=h.now, run_id=h.run_id, confidence=o.confidence, reasons=o.reasons, user=o.user,
                 activity=o.activity, since=o.start, deadline=o.deadline)


def gap_alert_id(g: Gap) -> str:
    kind = "not_detected_long" if g.kind == NOT_DETECTED_GAP else g.kind
    who = g.user or g.sensor or "home"
    return f"{kind}:{who}@{g.start.strftime('%Y-%m-%dT%H:%M:%SZ')}"


def gap_alert(h, g: Gap) -> Alert | None:
    since = local_hhmm(g.start)
    base = dict(id=gap_alert_id(g), level="alert", raised_at=h.now, run_id=h.run_id, since=g.start,
                user=g.user, sensor=g.sensor)
    if g.kind == HOUSE_GAP:
        return Alert(kind=HOUSE_GAP, severity="critical", title="No data from the home",
                     text=f"Nothing from any sensor, BLE tag or wristband since {since}. Every other alert "
                          f"is held back while it lasts.", **base)
    if g.kind == AMBIENT_OUTAGE:
        return Alert(kind=AMBIENT_OUTAGE, severity="serious", title="Ambient sensors silent",
                     text=f"No ambient sensor has reported since {since}, while BLE or a wristband still do. "
                          f"Single sensors are not flagged while it lasts.", **base)
    if g.kind == SENSOR_STALE:
        s = h.sensors[g.sensor]
        return Alert(kind=SENSOR_STALE, severity="warning", title=f"Sensor {s.id} silent",
                     text=f"{s.id} ({s.object}, {s.room.replace('_', ' ')}) has not reported since {since}, "
                          f"longer than its limit of {s.stale_limit_s / 3600:.1f} h (from its training silences).",
                     **base)
    if g.kind == NOT_DETECTED_GAP and g.reading == BLE_LOST:
        if h.house_gap is not None:
            return None                 # the house gap explains the silence
        cap = h.limits.sleep_cap_s.get(g.user, 0) / 3600
        return Alert(kind="not_detected_long", severity="serious", title=f"{g.user} not detected for long",
                     text=f"{g.user}: no BLE fix since {since}, last seen in the {(g.last_room or '?').replace('_', ' ')}, "
                          f"longer than their longest sleep in training ({cap:.1f} h). Check the person or the tag.",
                     **base)
    return None


def raise_alert(tx, a: Alert) -> None:
    h = tx.h
    if a.id in h.alerts:
        return
    h.alerts = {**h.alerts, a.id: a}
    tx.alerts.append(a)


def resolve_alert(tx, alert_id: str, at: datetime, resolution: str, status: str = "resolved") -> None:
    h = tx.h
    a = h.alerts.get(alert_id)
    if a is None:
        return
    h.alerts = {k: v for k, v in h.alerts.items() if k != alert_id}
    tx.alerts.append(replace(a, status=status, resolved_at=at, resolution=resolution))


def close_all(tx, old_alerts: dict, at: datetime) -> None:
    """A seek or loop: the alerts of the old position no longer apply."""
    for a in old_alerts.values():
        tx.alerts.append(replace(a, status="closed", resolved_at=at, resolution="the replay jumped (seek or loop)"))


def finish(tx) -> None:
    """After a message: data alerts from the gaps it opened or ended; remember ended gaps."""
    h = tx.h
    for g in tx.opened:
        a = gap_alert(h, g)
        if a is not None:
            raise_alert(tx, a)
    for g in tx.ended:
        if g.kind == SENSOR_STALE and g.reading and g.reading.startswith("superseded"):
            why = f"explained by the {g.reading.split()[-1].replace('_', ' ')}"
        elif g.kind == SENSOR_STALE:
            why = f"reported again at {local_hhmm(g.end)}"
        elif g.kind == NOT_DETECTED_GAP:
            why = f"BLE fix again at {local_hhmm(g.end)}"
        else:
            why = f"data again at {local_hhmm(g.end)}"
        resolve_alert(tx, gap_alert_id(g), g.end, why)
    if tx.ended:
        h.recent_gaps = h.recent_gaps + tuple(g for g in tx.ended if g.kind in (HOUSE_GAP, AMBIENT_OUTAGE, NOT_DETECTED_GAP))
    if h.recent_gaps and h.now is not None and h.recent_gaps[0].end < h.now - RECENT_GAPS_KEEP:
        h.recent_gaps = tuple(g for g in h.recent_gaps if g.end >= h.now - RECENT_GAPS_KEEP)
