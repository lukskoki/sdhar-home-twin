"""The state as plain JSON for the dashboard, the REST API and (S2) the home/twin MQTT topics.

Times are UTC ISO 8601 with a Z, as on the bus; the dashboard shows them in Europe/Madrid.
Every value keeps its provenance. The data-quality part names one cause per home-wide outage
instead of listing the sensors it silenced.
"""
from __future__ import annotations

from datetime import datetime

from common.schema import TIMEZONE
from backend.twin.state import (AMBIENT_OUTAGE, AWAY, BLE_LOST, DETECTED, ESTIMATED, HOUSE_GAP, LAST_SEEN_INSIDE,
                                LIKELY_OUT, NEVER_SEEN, OBSERVED, UNKNOWN, Alert, Estimate, Gap, Home, Occurrence,
                                Resident, Value)

SEVERITY_ORDER = {"critical": 0, "serious": 1, "warning": 2}


def iso(t: datetime | None) -> str | None:
    return None if t is None else t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def value(v: Value) -> dict:
    return {"value": v.value, "provenance": v.provenance, "ts": iso(v.ts)}


def gap(g: Gap | None) -> dict | None:
    if g is None:
        return None
    return {"kind": g.kind, "start": iso(g.start), "detected_at": iso(g.detected_at), "end": iso(g.end),
            "user": g.user, "sensor": g.sensor, "reading": g.reading, "last_room": g.last_room}


def estimate(e: Estimate | None) -> dict | None:
    if e is None:
        return None
    return {"minute": iso(e.minute), "activity": e.activity, "model_activity": e.model_activity,
            "confidence": e.confidence, "group": e.group, "top3": [list(x) for x in e.top3], "status": e.status,
            "warnings": list(e.warnings), "model_version": e.model_version, "provenance": e.provenance,
            "reason": e.reason}


def seconds_since(now: datetime | None, t: datetime | None) -> float | None:
    return None if now is None or t is None else round((now - t).total_seconds(), 1)


def likely_out_words(last_room: str | None) -> tuple[str, str]:
    """The two reasons the hall rule says "likely out", each in its own words (label, why):
    BLE itself reported "away" and then went silent, or the last room was the hallway (the way out).
    Without any room seen before the silence, there is nothing to say which."""
    if last_room == AWAY:
        return "BLE last said away", "no BLE fix since BLE reported them away: likely still out"
    if last_room is None:
        return "no room seen", "no BLE fix, and no room seen before: counted as likely out"
    return (f"last seen {room_name(last_room)}",
            f"no BLE fix since the {room_name(last_room)}: the hall rule estimates they went out")


def observability(h: Home, r: Resident) -> dict:
    """Can the twin see this resident now? observed (BLE places them), estimated (the hall rule says
    likely out), unknown (never seen, last seen inside, BLE lost, or nothing from the home)."""
    if h.house_gap is not None:
        return {"state": UNKNOWN, "why": "no data from the home"}
    d = r.detection
    if d == NEVER_SEEN:
        return {"state": UNKNOWN, "why": "no BLE fix since the replay started or jumped"}
    if d == DETECTED:
        return {"state": OBSERVED if r.location.provenance == OBSERVED else UNKNOWN,
                "why": "BLE places them" if r.location.provenance == OBSERVED else "BLE tag seen in no known room"}
    reading = r.not_detected.reading
    if reading == LIKELY_OUT:
        return {"state": ESTIMATED, "why": likely_out_words(r.not_detected.last_room)[1]}
    if reading == LAST_SEEN_INSIDE:
        return {"state": UNKNOWN, "why": f"not detected, last seen in the {r.not_detected.last_room}"}
    if reading == BLE_LOST:
        return {"state": UNKNOWN, "why": "BLE lost: not detected inside for longer than their longest sleep"}
    return {"state": UNKNOWN, "why": reading}


def room_name(room: str | None) -> str:
    return "?" if room is None else room.replace("_", " ")


def location_label(r: Resident) -> str:
    """The room as the dashboard and the MQTT contract word it. BLE's own "away" and the hall rule's
    inference never share a word: "away · BLE" is observed; "likely out · last seen hallway" (the hall
    rule) and "likely out · BLE last said away" (silent after away) are estimated."""
    loc = r.location
    if loc.provenance == OBSERVED:
        return f"{room_name(loc.value)} · BLE"
    if loc.value == LIKELY_OUT:
        last = r.not_detected.last_room if r.not_detected else None
        return f"likely out · {likely_out_words(last)[0]}"
    if r.detection == NEVER_SEEN:
        return "unknown · no BLE fix yet"
    if r.last_known_room.value is not None:
        return f"unknown · last seen {room_name(r.last_known_room.value)}"
    return "unknown"


def resident(h: Home, r: Resident) -> dict:
    band_alive = r.band.last_ts is not None and h.now is not None and \
        (h.now - r.band.last_ts).total_seconds() < h.limits.band_silent_s
    last_obs = r.last_observed_ts()
    return {
        "user": r.user,
        "location": value(r.location),
        "location_label": location_label(r),
        "last_known_room": value(r.last_known_room),
        "detection": r.detection,
        "not_detected": gap(r.not_detected),
        "last_observed": iso(last_obs),
        "since_last_observation_s": seconds_since(h.now, last_obs),
        "estimate": estimate(r.estimate),
        "last_known_estimate": estimate(r.last_known_estimate),
        "band": {"bpm": value(r.band.bpm), "last_ts": iso(r.band.last_ts), "alive": band_alive},
        "observability": observability(h, r),
    }


CAUSE_TEXT = {HOUSE_GAP: "no data from the home (no sensor, BLE or wristband)",
              AMBIENT_OUTAGE: "no ambient sensor reports, while BLE or a wristband still do"}


def health(h: Home) -> dict:
    causes = []
    for g in (h.house_gap, h.ambient_outage):
        if g is not None:
            causes.append({**gap(g), "text": CAUSE_TEXT[g.kind], "silenced_sensors": len(h.sensors)})
    sensors = []
    for s in sorted(h.sensors.values(), key=lambda s: (s.room, s.id)):
        sensors.append({"id": s.id, "type": s.type, "room": s.room, "object": s.object,
                        "values": {t: value(v) for t, v in s.values.items()},
                        "last_known": {t: value(v) for t, v in s.last_known.items()},
                        "last_seen": iso(s.last_seen), "silent_s": seconds_since(h.now, s.last_seen),
                        "stale_limit_s": s.stale_limit_s, "stale": gap(s.stale)})
    stale = [s["id"] for s in sensors if s["stale"] is not None]
    return {"causes": causes, "stale_sensors": stale, "sensors": sensors,
            "suppressed": bool(causes),
            "note": "while a cause is open no sensor is flagged stale: the cause explains every silence"
            if causes else None}


def alert(a: Alert) -> dict:
    return {"id": a.id, "kind": a.kind, "level": a.level, "severity": a.severity, "title": a.title, "text": a.text,
            "confidence": a.confidence, "reasons": list(a.reasons), "user": a.user, "sensor": a.sensor,
            "activity": a.activity, "since": iso(a.since), "deadline": iso(a.deadline), "raised_at": iso(a.raised_at),
            "status": a.status, "resolved_at": iso(a.resolved_at), "resolution": a.resolution, "run_id": a.run_id}


def active_alerts(h: Home) -> list[dict]:
    return [alert(a) for a in sorted(h.alerts.values(),
                                     key=lambda a: (SEVERITY_ORDER.get(a.severity, 9), -a.raised_at.timestamp()))]


def occurrence(o: Occurrence) -> dict:
    return {"routine_id": o.routine_id, "user": o.user, "activity": o.activity, "level": o.level,
            "start": iso(o.start), "end": iso(o.end), "deadline": iso(o.deadline), "status": o.status,
            "seen": o.seen, "seen_min": o.seen_min, "confidence": o.confidence, "reasons": list(o.reasons),
            "evaluated_at": iso(o.evaluated_at), "seen_later_at": iso(o.seen_later_at)}


def state(h: Home) -> dict:
    return {
        "run_id": h.run_id, "run_start": iso(h.run_start), "now": iso(h.now), "clock": h.clock,
        "tz": TIMEZONE, "model_version": h.limits.model_version,
        "residents": [resident(h, r) for r in h.residents.values()],
        "health": health(h),
        "alerts": active_alerts(h),
        "watching": [occurrence(o) for o in h.occurrences],
    }
