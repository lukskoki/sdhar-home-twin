"""More of one resident's local day minute by minute (GET /api/day?detail=1), for the dashboard
concepts in frontend/concepts/: where in the home they were, their heart rate and their step count.

Pure, like timeline.day, and read the same way (metrics.whereabouts), so a room lane and the
timeline's out-of-home lane of the same day agree:

  rooms  segments [from, to) in minutes after local midnight: a room of the home (BLE's settled
         room, the one the night bathroom visits use), "out" (BLE away or the hall rule's likely
         out), or null (unobserved: not recorded, a house gap, location unknown)
  bpm    one value per minute: the wristband's mean for the minute, null when it sent nothing
  steps  [minute, count] where the band's daily counter changed (it reports only while they move)

Minutes at or after `until` (now, on the live day) are left out, as in timeline.day.
"""
from __future__ import annotations

from datetime import datetime

from backend.twin.metrics import ONE_MIN, minutes, whereabouts

NOT_A_ROOM = {"away", "likely_out", None}


def place(row: dict | None) -> str | None:
    """A room of the home, "out", or None (unobserved)."""
    where = whereabouts(row)
    if where in ("out_observed", "out_estimated"):
        return "out"
    if where != "in":
        return None
    settled = row.get("settled_room")
    return settled if settled not in NOT_A_ROOM else row.get("room")


def day_detail(rows: list[dict], start: datetime, end: datetime, until: datetime | None = None) -> dict:
    """rooms, bpm and steps of [start, end) (a local day in UTC). rows: ledger rows of one run and
    resident, minute as a datetime; rows outside the span are ignored."""
    by_min = {r["minute"]: r for r in rows if start <= r["minute"] < end}
    shown = [m for m in minutes(start, end) if until is None or m + ONE_MIN <= until]
    places = [place(by_min.get(m)) for m in shown]
    rooms, a = [], 0
    for i in range(1, len(places) + 1):
        if i == len(places) or places[i] != places[a]:
            rooms.append({"from": a, "to": i, "room": places[a]})
            a = i
    bpm = []
    for m in shown:
        r = by_min.get(m)
        v = r.get("bpm") if r is not None and r.get("band_alive") else None
        bpm.append(round(v, 1) if v is not None else None)
    steps, last = [], None
    for i, m in enumerate(shown):
        r = by_min.get(m)
        c = r.get("steps_counter") if r is not None else None
        if c is not None and c != last:
            steps.append([i, int(c)])
            last = c
    return {"rooms": rooms, "bpm": bpm, "steps": steps}
