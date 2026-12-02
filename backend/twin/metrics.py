"""The daily care metrics: pure functions from ledger rows to one resident's day.

A day is a Europe/Madrid calendar day (D5). Its night, 20:00 the evening before to 10:00 (settings),
belongs to the morning's date. The rows come from the minute ledger (store.py), one per resident
and simulated minute of one run: what the twin saw at the end of the minute (BLE room, hall-rule
reading, house gap, wristband) and the model's estimate for that minute.

Every metric is {value | None, unit, source, provenance, unobserved_share, note, ...}:

  source            where the value comes from (the activity model, BLE, the wristband)
  provenance        observed (from a message), estimated (inferred), or mixed (both, with the parts)
  unobserved_share  the share of the metric's span the twin could not observe for that source,
                    unrecorded minutes included. Missing data is never counted as 0: a count over a
                    partly unobserved span is "at least", and a span with nothing observed is None.

Sources (D7): sleep, meals and doses from the model (status ok only, never `model_activity` under
UNKNOWN; meals and doses at home only: a minute out of home is unobserved for them); time out of home from BLE (away = observed, the hall rule's likely out = estimated), with
the model's OUT HOME as a cross-check; night bathroom visits from the debounced BLE room inside the
model's sleep span; steps and heart rate from the wristband. There is no "active minutes" metric:
the band sends a step count only now and then (median about 17 steps per reading), so steps per
minute would measure how often it reports, not how active the resident is (docs/backend.md).

Each day also records how many of the minutes its metrics read fall in the model's short history:
the first `lookback` minutes of the run, when some of the model's inputs (which look back that far)
are still incomplete. It comes from the twin's own run start and the model's lookback from
ml/model/meta.json, never from the model's warning sentences.

Nothing here reads the dataset's labels: validation (S5) runs these same functions on a ledger built
from labels.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from statistics import mean

from backend.twin import alerts
from backend.twin.routines import LOCAL
from backend.twin.state import AWAY, ESTIMATED, LIKELY_OUT, OBSERVED

ONE_MIN = timedelta(minutes=1)
UNOBSERVED_ML = "no sure estimate from the model (low confidence, no data, or not recorded)"


@dataclass(frozen=True)
class MetricRules:
    night_start_hour: int = 20
    night_end_hour: int = 10
    sleep_merge_gap_min: int = 10
    sleep_min_run_min: int = 30
    sleep_edge_lookback_min: int = 30
    meal_merge_gap_min: int = 15
    meal_min_minutes: int = 5
    meds_merge_gap_min: int = 5
    meds_min_minutes: int = 1
    routine_min_support: float = 0.5     # settings routines.min_support: why a routine is not monitored

    @classmethod
    def from_settings(cls, settings: dict) -> "MetricRules":
        m = dict(settings.get("metrics", {}) or {})
        if "min_support" in (settings.get("routines") or {}):
            m["routine_min_support"] = settings["routines"]["min_support"]
        return cls(**{k: type(getattr(cls, k))(m[k]) for k in cls.__dataclass_fields__ if k in m})


def definitions_version(rules: "MetricRules", routines=(), lookback_s: float | None = None) -> str:
    """The version of the metric definitions a daily row was computed with: a hash of this module's
    code and of everything else its rows depend on (the metric settings, the routines whose
    monitoring the meals and doses report, the model's lookback for the short history). The store
    always replaces a row of another version, whatever its coverage (store.put_daily)."""
    h = hashlib.sha256(Path(__file__).read_bytes())
    h.update(json.dumps({"rules": asdict(rules), "routines": [asdict(r) for r in routines],
                         "lookback_s": lookback_s}, sort_keys=True, default=str).encode())
    return h.hexdigest()[:12]


# ---- time ----

def local_midnight(d: date) -> datetime:
    return datetime.combine(d, time(0), tzinfo=LOCAL).astimezone(timezone.utc)


def minutes(start: datetime, end: datetime) -> list[datetime]:
    out, m = [], start
    while m < end:
        out.append(m)
        m += ONE_MIN
    return out


def day_span(d: date) -> tuple[datetime, datetime]:
    """The local calendar day, in UTC (23, 24 or 25 hours)."""
    return local_midnight(d), local_midnight(d + timedelta(days=1))


def night_span(d: date, rules: MetricRules) -> tuple[datetime, datetime]:
    """The night that belongs to date d: night_start_hour of d-1 to night_end_hour of d, local."""
    start = datetime.combine(d - timedelta(days=1), time(rules.night_start_hour), tzinfo=LOCAL)
    end = datetime.combine(d, time(rules.night_end_hour), tzinfo=LOCAL)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def rows_span(d: date, rules: MetricRules) -> tuple[datetime, datetime]:
    """Every minute the metrics of date d read: its night and its day."""
    return night_span(d, rules)[0], day_span(d)[1]


def hhmm(t: datetime | None) -> str | None:
    return None if t is None else t.astimezone(LOCAL).strftime("%H:%M")


def iso(t: datetime | None) -> str | None:
    return None if t is None else t.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- per-minute readings of a ledger row (a dict; None = minute not recorded) ----

def ml_activity(row: dict | None) -> str | None:
    """The activity the model shows for the minute, only if it is sure (status ok)."""
    if row is None or row.get("status") != "ok":
        return None
    return row.get("activity")


def whereabouts(row: dict | None) -> str:
    """out_observed (BLE says away), out_estimated (hall rule: likely out), in (BLE places them in a
    room), or unobserved (not recorded, house gap, unknown, last seen inside, BLE lost)."""
    if row is None or row.get("house_gap"):
        return "unobserved"
    room, prov = row.get("room"), row.get("room_provenance")
    if room == AWAY and prov == OBSERVED:
        return "out_observed"
    if room == LIKELY_OUT and prov == ESTIMATED:
        return "out_estimated"
    if room is not None and prov == OBSERVED:
        return "in"
    return "unobserved"


def share(n: int, total: int) -> float:
    """n / total to 3 decimals; a share above 0 never rounds to 0 (the dashboard shows it as "< 1 %")."""
    if not total:
        return 1.0
    return max(round(n / total, 3), 0.001) if n else 0.0


def metric(value, unit: str, source: str, provenance: str, unobserved: int, total: int, note: str | None = None,
           **extra) -> dict:
    s = share(unobserved, total)
    if value is not None and s >= 1.0:
        value, note = None, "not computable: nothing observed"
    return {"value": value, "unit": unit, "source": source, "provenance": provenance, "unobserved_share": s,
            "note": note, **extra}


def at_least(n_unobserved: int) -> str | None:
    return "at least: part of the day was unobserved" if n_unobserved else None


# ---- what a count says (the dashboard shows these texts as they are) ----

COUNT_WORDS = {"meals": ("meal", "meals"), "doses": ("dose", "doses"), "visits": ("visit", "visits")}


def count_headline(n: int | None, unit: str) -> str | None:
    """'2 meals', '1 dose', and for 0 'no dose seen': a count of 0 only says nothing was seen while
    the twin could observe, so it is never shown as a bare (or 'at least') 0."""
    if n is None:
        return None
    one, many = COUNT_WORDS[unit]
    return f"no {one} seen" if n == 0 else f"{n} {one if n == 1 else many}"


def count_note(n: int, n_unobserved: int) -> str | None:
    """'at least' only for a count above 0; 'at least 0' says nothing."""
    if not n_unobserved:
        return None
    return at_least(n_unobserved) if n else "part of the day was unobserved"


def monitoring(routines, user: str, activity: str, rules: MetricRules) -> dict:
    """Whether the alerts watch a usual window of this activity for this resident (routines learned
    on days 1-40, backend/config/baselines.json), and if not, why in a few words:
      irregular routine     no time of day with the activity on >= min_support of the training days
      too short to confirm  a regular time exists, but the activity is usually too short to confirm
      no routine learned    the activity never appeared in the labels of days 1-40"""
    mine = [r for r in routines if r.user == user and r.activity == activity]
    watched = [r.id for r in mine if r.monitored]
    if watched:
        return {"monitored": True, "reason": None, "routines": watched}
    if not mine:
        reason = "no routine learned"
    elif any(r.support >= rules.routine_min_support for r in mine):
        reason = "too short to confirm"
    else:
        reason = "irregular routine"
    return {"monitored": False, "reason": reason, "routines": []}


# ---- episodes ----

def runs(mins: list[datetime], hit, miss, merge_gap: int, min_len: int,
         breaks=None) -> list[tuple[datetime, datetime, int]]:
    """Runs of minutes where hit(m) holds, as (first minute, end, hit minutes). A run ends after more
    than merge_gap minutes where miss(m) holds, and at once at a minute where breaks(m) holds (out of
    home: a meal before an outing and one after it are two meals); other minutes neither hit nor miss
    (the model unsure, not recorded) never break a run. Runs with fewer than min_len hit minutes are
    dropped."""
    out, cur, gap = [], None, 0
    for m in mins:
        if breaks is not None and breaks(m):
            if cur is not None:
                out.append(tuple(cur))
                cur, gap = None, 0
        elif hit(m):
            if cur is None:
                cur = [m, m + ONE_MIN, 0]
            cur[1], cur[2], gap = m + ONE_MIN, cur[2] + 1, 0
        elif cur is not None and miss(m):
            gap += 1
            if gap > merge_gap:
                out.append(tuple(cur))
                cur, gap = None, 0
    if cur is not None:
        out.append(tuple(cur))
    return [r for r in out if r[2] >= min_len]


# ---- the metrics ----

def sleep(rows: dict, d: date, rules: MetricRules) -> tuple[dict, tuple | None]:
    n0, n1 = night_span(d, rules)
    night = minutes(n0, n1)
    act = {m: ml_activity(rows.get(m)) for m in night}
    rs = runs(night, lambda m: act[m] == "SLEEP", lambda m: act[m] not in (None, "SLEEP"),
              rules.sleep_merge_gap_min, rules.sleep_min_run_min)
    src = "activity model (SLEEP, status ok)"
    unobs_night = sum(a is None for a in act.values())
    if not rs:
        return metric(None, "h", src, ESTIMATED, unobs_night, len(night),
                      f"not computable: no sleep onset observed between {rules.night_start_hour:02d}:00 and "
                      f"{rules.night_end_hour:02d}:00", onset=None, wake=None), None
    onset, wake = rs[0][0], rs[-1][1]
    look = timedelta(minutes=rules.sleep_edge_lookback_min)

    def sure_between(a, b):
        return any(ml_activity(rows.get(m)) not in (None, "SLEEP") for m in minutes(max(a, n0), min(b, n1)))

    if not sure_between(onset - look, onset):
        why = ("the night starts at the beginning of the recording" if onset == n0 or rows.get(onset - ONE_MIN) is None
               else "the model was unsure before it")
        return metric(None, "h", src, ESTIMATED, unobs_night, len(night),
                      f"not computable: sleep onset not observed ({why})", onset=None, wake=None), None
    note = None
    if wake >= n1:
        note = f"still asleep at {rules.night_end_hour:02d}:00: counted until then"
    elif not sure_between(wake, wake + look):
        return metric(None, "h", src, ESTIMATED, unobs_night, len(night),
                      "not computable: final wake-up not observed (the model was unsure after it)",
                      onset=hhmm(onset), wake=None), None
    span = minutes(onset, wake)
    slept = sum(act[m] == "SLEEP" for m in span)
    unobs = sum(act[m] is None for m in span)
    if unobs and note is None:
        note = "at least: part of the night was unobserved"
    return metric(round(slept / 60, 2), "h", src, ESTIMATED, unobs, len(span), note,
                  onset=hhmm(onset), wake=hhmm(wake), onset_ts=iso(onset), wake_ts=iso(wake)), (onset, wake)


OUT = ("out_observed", "out_estimated")


def episodes(rows: dict, day: list[datetime], activity: str, merge_gap: int, min_len: int, unit: str,
             src: str, out_unobserved: bool = True) -> dict:
    """A count of the model's episodes of `activity` over the day. Meals and medication happen at
    home: the home's sensors cannot see them while the resident is out, so with out_unobserved a
    minute out of home (BLE away or the hall rule's likely out) is unobserved, as the alerts treat
    it ("not evaluable: out of home"). A day spent out is then not computable, never 0. The labels'
    side of the validation counts every minute (out_unobserved=False): the labels see everywhere."""
    out_min = sum(whereabouts(rows.get(m)) in OUT for m in day) if out_unobserved else 0
    act = {m: None if out_unobserved and whereabouts(rows.get(m)) in OUT else ml_activity(rows.get(m))
           for m in day}
    away = {m for m in day if whereabouts(rows.get(m)) in OUT} if out_unobserved else set()
    rs = runs(day, lambda m: act[m] == activity, lambda m: act[m] not in (None, activity), merge_gap, min_len,
              breaks=lambda m: m in away)
    unobs = sum(a is None for a in act.values())
    note = count_note(len(rs), unobs)
    if note and out_min:
        note = note.replace("was unobserved", "was out of home or unobserved")
    out = metric(len(rs), unit, src, ESTIMATED, unobs, len(day), note,
                 times=[hhmm(a) for a, _, _ in rs], minutes=[n for _, _, n in rs], out_of_home_min=out_min)
    if out["value"] is None and out_min:
        out["note"] = ("not computable: out of home all day" if out_min == len(day)
                       else "not computable: out of home or unobserved all day")
    out["headline"] = count_headline(out["value"], unit)
    return out


def bathroom_visits(rows: dict, span: tuple | None) -> dict:
    src = "BLE (debounced room) in the model's sleep span"
    if span is None:
        return {**metric(None, "visits", src, OBSERVED, 1, 1, "not computable: no observed sleep onset and wake-up"),
                "headline": None}
    mins = minutes(*span)
    visits, inside, unobs = [], False, 0
    for m in mins:
        row = rows.get(m)
        if whereabouts(row) == "unobserved":
            unobs += 1
        here = row is not None and row.get("settled_room") == "bathroom" and not row.get("house_gap")
        if here and not inside and m > span[0]:     # a visit already going on at onset is not a night visit
            visits.append(m)
        inside = here
    note = None
    if unobs:
        note = ("at least: BLE could not place them for part of the night" if visits
                else "BLE could not place them for part of the night")
    out = metric(len(visits), "visits", src, OBSERVED, unobs, len(mins), note, times=[hhmm(v) for v in visits])
    out["headline"] = count_headline(out["value"], "visits")
    return out


def time_out(rows: dict, day: list[datetime]) -> dict:
    where = [whereabouts(rows.get(m)) for m in day]
    obs, est = where.count("out_observed"), where.count("out_estimated")
    unobs = where.count("unobserved")
    model_out = sum(ml_activity(rows.get(m)) == "OUT HOME" for m in day)
    prov = OBSERVED if not est else ESTIMATED if not obs else "mixed"
    return metric(obs + est, "min", "BLE (away) + hall rule (likely out)", prov, unobs, len(day),
                  at_least(unobs), observed_min=obs, estimated_min=est,
                  cross_check={"source": "activity model (OUT HOME, status ok)", "value": model_out, "unit": "min"})


def daily_steps(rows: dict, day: list[datetime]) -> tuple[float | None, datetime | None]:
    """The band's own count for the day: it resets at local midnight, so the day's steps are its highest
    reading, summed over the stretches between resets (a drop mid-day). None without any reading above
    0: the band sends a 0 when it resets at midnight, which says nothing about the day."""
    total, top, last = 0.0, None, None
    for m in day:
        c = (rows.get(m) or {}).get("steps_counter")
        if c is None:
            continue
        if top is not None and c < top:          # the band reset: close the stretch
            total += top
            top = None
        top = c if top is None else max(top, c)
        last = m
    return (None, None) if top is None or total + top == 0 else (total + top, last)


def wristband(rows: dict, day: list[datetime]) -> dict:
    """Steps and heart rate.
    Heart rate: unobserved = the band silent while the resident is not known to be out; minutes out
    of home without band data are left out of the span (noted).
    Steps: the band's own daily counter, complete up to its last reading of the day, however rarely
    it reports. Unobserved = the time after that reading until the day's end (steps then are not in
    the count); a day without a reading above 0 is not computable."""
    alive, unobs, out_silent = [], 0, 0
    for m in day:
        row = rows.get(m)
        if row is not None and row.get("band_alive"):
            alive.append(row)
        elif whereabouts(row) in ("out_observed", "out_estimated"):
            out_silent += 1
        else:
            unobs += 1
    total = len(day) - out_silent
    src = "wristband"
    note_out = f"{out_silent} min out of home without wristband data are not counted" if out_silent else None
    steps, last = daily_steps(rows, day)
    bpm = [r["bpm"] for r in alive if r.get("bpm") is not None]
    if steps is None:
        steps_m = metric(None, "steps", "wristband (its daily count)", OBSERVED, len(day), len(day),
                         "not computable: no step count from the wristband this day (at most its midnight reset)")
    else:
        after = sum(m > last for m in day)       # the minutes after the last reading's minute
        steps_m = metric(round(steps), "steps", "wristband (its daily count)", OBSERVED, after, len(day),
                         f"the band's count at {hhmm(last)}, its last reading of the day", as_of=hhmm(last))
    return {
        "steps": steps_m,
        "heart_rate": metric(round(mean(bpm), 1) if bpm else None, "bpm", src, OBSERVED, unobs, total,
                             note_out if bpm else "no heart-rate reading",
                             min=round(min(bpm), 1) if bpm else None, max=round(max(bpm), 1) if bpm else None),
    }


# why a window was not evaluable: the kinds of unobserved stretch alerts.py records, in plain words
NOT_EVALUABLE_WHY = {
    alerts.U_LIKELY_OUT: "out of home", alerts.U_HOUSE_GAP: "house gap",
    alerts.U_AMBIENT: "ambient sensors silent", alerts.U_BLE_LOST: "resident not located (BLE lost)",
    alerts.U_LOCATION: "location unknown", alerts.U_MODEL: "no estimate from the model",
}


def outcome_text(status: str, reasons) -> str:
    """'confirmed', 'not confirmed', or 'not evaluable: <why>': the reason is always given."""
    if status != "not evaluable":
        return status
    why = [NOT_EVALUABLE_WHY.get(r, r) for r in reasons or []]
    return "not evaluable: " + (", ".join(dict.fromkeys(why)) if why else "reason not recorded")


def routine_outcomes(occurrences: list[dict], activity: str) -> list[dict]:
    """The alerts' judgement of the day's monitored windows of an activity (alerts.py): seen,
    suppressed (unobserved) or raised. `text` is what the dashboard shows."""
    out = []
    for o in occurrences:
        if o.get("activity") != activity:
            continue
        status = {"seen": "confirmed", "raised": "not confirmed", "suppressed": "not evaluable"}.get(o["status"], o["status"])
        if o.get("seen_later_at"):
            status = "confirmed later"
        out.append({"routine_id": o["routine_id"], "status": status, "confidence": o.get("confidence"),
                    "reasons": o.get("reasons") or [], "text": outcome_text(status, o.get("reasons"))})
    return out


def short_history(rows: dict, d: date, rules: MetricRules, run_start: datetime | None,
                  lookback: timedelta | None) -> dict | None:
    """How many recorded minutes of the day, and of all the minutes its metrics read (its night from
    the evening before included), fall in the model's short history: [run start, run start + lookback)."""
    if run_start is None or lookback is None:
        return None
    end = run_start + lookback
    d0, d1 = day_span(d)
    in_span = [m for m in rows if run_start <= m < end]
    return {"minutes": sum(d0 <= m < d1 for m in in_span), "read_minutes": len(in_span),
            "lookback_min": round(lookback.total_seconds() / 60), "run_start": iso(run_start),
            "until": iso(end), "until_local": hhmm(end)}


def with_monitoring(m: dict, mon: dict) -> dict:
    """An episode count with whether its usual window is watched; an unwatched one says why."""
    m = {**m, "monitoring": mon}
    if not mon["monitored"] and m["value"] is not None:
        m["note"] = " · ".join(filter(None, [f"not monitored ({mon['reason']})", m["note"]]))
    return m


def daily(user: str, d: date, ledger: list[dict], occurrences: list[dict] = (), rules: MetricRules = MetricRules(),
          run_start: datetime | None = None, lookback: timedelta | None = None, routines=(),
          out_unobserved: bool = True) -> dict:
    """One resident's metrics for local date d, from ledger rows of one run covering rows_span(d)
    (rows outside it are ignored). Each row: minute (datetime, UTC), the ledger's columns. With the
    run's start and the model's lookback, the row also says how many minutes fell in the model's
    short history (short_history_minutes; None without them). out_unobserved=False only for a
    ledger whose activities are the labels (validation): see episodes()."""
    lo, hi = rows_span(d, rules)
    rows = {r["minute"]: r for r in ledger if r.get("user", user) == user and lo <= r["minute"] < hi}
    d0, d1 = day_span(d)
    day = minutes(d0, d1)
    recorded = sum(m in rows for m in day)
    sleep_m, sleep_span = sleep(rows, d, rules)
    meals = episodes(rows, day, "EAT", rules.meal_merge_gap_min, rules.meal_min_minutes, "meals",
                     "activity model (EAT, status ok), at home", out_unobserved)
    meals["routines"] = routine_outcomes(list(occurrences), "EAT")
    meals = with_monitoring(meals, monitoring(routines, user, "EAT", rules))
    meds = episodes(rows, day, "TAKE MEDS", rules.meds_merge_gap_min, rules.meds_min_minutes, "doses",
                    "activity model (TAKE MEDS, status ok), at home", out_unobserved)
    meds["routines"] = routine_outcomes(list(occurrences), "TAKE MEDS")
    meds = with_monitoring(meds, monitoring(routines, user, "TAKE MEDS", rules))
    short = short_history(rows, d, rules, run_start, lookback)
    return {
        "user": user, "date": d.isoformat(), "coverage": share(recorded, len(day)),
        "day_minutes": len(day), "recorded_minutes": recorded,
        "short_history_minutes": None if short is None else short["minutes"], "short_history": short,
        "metrics": {"sleep": sleep_m, "night_bathroom_visits": bathroom_visits(rows, sleep_span),
                    "meals": meals, "medication": meds, "time_out_of_home": time_out(rows, day),
                    **wristband(rows, day)},
    }
