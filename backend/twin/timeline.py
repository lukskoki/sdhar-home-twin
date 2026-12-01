"""One resident's local day minute by minute, for the dashboard's timeline (GET /api/day).

Pure: from the ledger rows of one run to run-length segments of two lanes. It reads each minute the
way the care metrics do (metrics.whereabouts, the model's status), so the picture and the numbers of
the same day agree:

  activity  the model's estimate. ok: it was sure (its activity and the activity's group);
            low: it was unsure (its best guess, drawn lighter); none: no estimate for the minute
            (not recorded, a house gap, the model's "no data", or the estimate not in yet)
  location  out_observed (BLE away), out_estimated (the hall rule's likely out), in (BLE places
            them in a room), unobserved (not recorded, a house gap, location unknown)

A segment is [from, to) in minutes after the day's local midnight, so a 23- or 25-hour day keeps
its length. Minutes at or after `until` (now, on the live day) are left out: they have not happened.
"""
from __future__ import annotations

from datetime import datetime

from backend.twin.metrics import ONE_MIN, minutes, whereabouts

NONE_WHY = {"missing": "not recorded", "house_gap": "no data from the home",
            "no_data": "no data: the model's inputs are silent", "pending": "estimate not in yet"}


def activity_key(row: dict | None) -> tuple:
    """(kind, activity, group, why) of one minute."""
    if row is None:
        return ("none", None, None, NONE_WHY["missing"])
    if row.get("house_gap"):
        return ("none", None, None, NONE_WHY["house_gap"])
    status = row.get("status")
    if status == "ok":
        a = row.get("activity")
        return ("ok", a, row.get("grp") or a, None)
    if status == "low confidence":
        a = row.get("model_activity")
        return ("low", a, row.get("grp") or a, None)
    if status == "no data":
        return ("none", None, None, NONE_WHY["no_data"])
    return ("none", None, None, NONE_WHY["pending"])


def location_key(row: dict | None) -> tuple:
    """(kind, why) of one minute; why only for an unobserved one."""
    where = whereabouts(row)
    if where != "unobserved":
        return (where, None)
    if row is None:
        return (where, NONE_WHY["missing"])
    if row.get("house_gap"):
        return (where, NONE_WHY["house_gap"])
    return (where, "location unknown (no BLE fix)")


def _segments(keys: list[tuple], extra=None) -> list[dict]:
    out, start = [], 0
    for i in range(1, len(keys) + 1):
        if i == len(keys) or keys[i] != keys[start]:
            out.append((start, i))
            start = i
    return [{"from": a, "to": b, **extra(a, b)} for a, b in out]


def day(rows: list[dict], start: datetime, end: datetime, until: datetime | None = None) -> dict:
    """The two lanes of [start, end) (a local day in UTC). rows: ledger rows of one run and resident,
    minute as a datetime; rows outside the span are ignored."""
    by_min = {r["minute"]: r for r in rows if start <= r["minute"] < end}
    mins = minutes(start, end)
    shown = [m for m in mins if until is None or m + ONE_MIN <= until]
    act = [activity_key(by_min.get(m)) for m in shown]
    loc = [location_key(by_min.get(m)) for m in shown]

    def act_extra(a, b):
        kind, activity, group, why = act[a]
        conf = [by_min[m]["confidence"] for m in shown[a:b] if m in by_min and by_min[m].get("confidence") is not None]
        out = {"kind": kind}
        if kind == "none":
            out["why"] = why
        else:
            out.update(activity=activity, group=group,
                       confidence=round(sum(conf) / len(conf), 3) if conf else None)
        return out

    def loc_extra(a, b):
        kind, why = loc[a]
        return {"kind": kind, **({"why": why} if why else {})}

    count = lambda keys, k: sum(x[0] == k for x in keys)
    return {
        "minutes": len(mins), "shown_minutes": len(shown),
        "activity": _segments(act, act_extra), "location": _segments(loc, loc_extra),
        "summary": {"sure": count(act, "ok"), "unsure": count(act, "low"), "no_estimate": count(act, "none"),
                    "out_observed": count(loc, "out_observed"), "out_estimated": count(loc, "out_estimated"),
                    "location_unobserved": count(loc, "unobserved")},
    }
