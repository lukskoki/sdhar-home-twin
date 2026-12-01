"""Validation (B10): how the twin's estimates and care metrics compare with the dataset's labels.

EVALUATION ONLY. The labels (true_activity on the bus, the store's `truth` table) are something a
real home would not have. This module is the only reader of `truth`; nothing it computes flows
back into the twin's state, its alerts or its stored metrics.

Per stored day (the run the daily table keeps for it):

  accuracy    over the Madrid day's labelled minutes that have an estimate:
                shown_right  the activity the dashboard shows equals the label (UNKNOWN counts as wrong)
                sure_right   the same, over the minutes the model was sure about (status ok)
                top_right    the model's best guess equals the label, also under UNKNOWN: the ML
                             smoke check's number (ml/service/smoke.py)
                unknown      the share shown as UNKNOWN (low confidence or no data)
              and how many labelled minutes have no estimate at all (not recorded, or not yet).
  metrics     each care metric the labels can check, the twin's value next to the labels' value:
                from the model    sleep, meals, doses, the model's OUT HOME minutes (metrics.py run on
                                  the ledger, and again with the labels in place of the estimates)
                from BLE          time out of home (BLE away + the hall rule's likely out) against the
                                  labelled OUT HOME minutes; night bathroom visits (BLE, debounced, in
                                  the model's sleep span) against the labelled BATHROOM ACTIVITY
                                  episodes in the labelled sleep span
              Steps and heart rate have no label to check them against.
  location    BLE alone against the labels, minute by minute over the recorded, labelled minutes of
              the day: precision and recall of BLE "away", of the hall rule's "likely out", and of
              either (the twin's time out), against OUT HOME; and night bathroom visits from BLE
              inside the *labelled* sleep span against the labelled episodes, so a wrong sleep span
              from the model does not count against BLE.
  confusion   label x shown activity (with UNKNOWN), counted over all stored days.

backend/evaluate.py runs the location part on the ledger of its offline run, so the alert-rule
reports carry it too (labels read from the dataset there, the same functions).

A minute's label is the newest label change at or before the minute's start, as in the ML smoke
check, so the two numbers can be compared.
"""
from __future__ import annotations

import json
import threading
from bisect import bisect_right
from contextlib import closing
from datetime import date, datetime

from backend.store import connect, daily_rows, parse_ts
from backend.twin import metrics as M
from backend.twin.limits import META_FILE
from backend.twin.views import iso

UNKNOWN = "UNKNOWN"
NOTE = "Evaluation only: uses the dataset's labels, which a real home would not have."
OUT, BATHROOM = "OUT HOME", "BATHROOM ACTIVITY"

# (key, title, unit, source of the twin's value, twin's value, labels' value), each read from
# (the twin's day metrics, the day metrics computed with the labels, location() of the day).
# Time out and OUT HOME are counted over the day's labelled, recorded minutes only (location), so a
# gap in the labels (user1 has a 36-hour one after a night out) is not counted as "at home".
COMPARED = [
    ("sleep", "Sleep (night)", "h", "activity model",
     lambda m, t, loc: m["sleep"]["value"], lambda m, t, loc: t["sleep"]["value"]),
    ("night_bathroom_visits", "Night bathroom visits", "visits", "BLE (debounced) in the model's sleep span",
     lambda m, t, loc: m["night_bathroom_visits"]["value"],
     lambda m, t, loc: loc["night_bathroom"]["from_labels"] if loc["night_bathroom"] else None),
    ("meals", "Meals", "meals", "activity model",
     lambda m, t, loc: m["meals"]["value"], lambda m, t, loc: t["meals"]["value"]),
    ("medication", "Medication", "doses", "activity model",
     lambda m, t, loc: m["medication"]["value"], lambda m, t, loc: t["medication"]["value"]),
    ("time_out_of_home", "Time out of home", "min", "BLE away + hall rule, labelled minutes only",
     lambda m, t, loc: loc["time_out"]["from_twin"], lambda m, t, loc: loc["time_out"]["from_labels"]),
    ("out_home", "OUT HOME (activity model)", "min", "activity model, labelled minutes only",
     lambda m, t, loc: loc["time_out"]["model_out_home"], lambda m, t, loc: loc["time_out"]["from_labels"]),
]


def classes() -> list[str]:
    """The model's activities in its own order (ml/model/meta.json), then UNKNOWN."""
    return list(json.loads(META_FILE.read_text())["classes"]) + [UNKNOWN]


# ---- pure ----

class Labels:
    """One resident's label changes, sorted: (ts, activity or None for 'not labelled')."""

    def __init__(self, changes: list[tuple[datetime, str | None]]):
        changes = sorted(changes, key=lambda c: c[0])
        self.ts = [t for t, _ in changes]
        self.act = [a for _, a in changes]

    def at(self, minute: datetime) -> str | None:
        i = bisect_right(self.ts, minute)
        return self.act[i - 1] if i else None


def score(rows: list[dict], labels: Labels) -> dict:
    """Accuracy of the ledger's estimates against the labels, over rows (minute, activity,
    model_activity, status)."""
    n = shown = sure = sure_right = top = unknown = missing = 0
    for r in rows:
        label = labels.at(r["minute"])
        if label is None:
            continue
        if r.get("status") is None:
            missing += 1
            continue
        n += 1
        shown += r.get("activity") == label
        top += r.get("model_activity") == label
        if r["status"] == "ok":
            sure += 1
            sure_right += r.get("activity") == label
        else:
            unknown += 1

    def pct(a, b):
        return round(a / b, 4) if b else None

    return {"labelled_minutes": n + missing, "estimated_minutes": n, "no_estimate_minutes": missing,
            "shown_right": pct(shown, n), "sure_right": pct(sure_right, sure), "top_right": pct(top, n),
            "unknown": pct(unknown, n), "sure_minutes": sure}


def truth_ledger(rows: list[dict], labels: Labels) -> list[dict]:
    """The same ledger with the labels in place of the model's estimates."""
    out = []
    for r in rows:
        label = labels.at(r["minute"])
        out.append({**r, "activity": label, "model_activity": label, "status": "ok" if label else "not labelled"})
    return out


def compare(twin: dict, truth: dict, loc: dict) -> list[dict]:
    """Each checkable care metric: the twin's value (from its source) and the labels' value."""
    out = []
    for key, title, unit, source, mine, theirs in COMPARED:
        a, b = mine(twin, truth, loc), theirs(twin, truth, loc)
        out.append({"metric": key, "title": title, "unit": unit, "source": source, "from_labels": b, "from_twin": a,
                    "difference": None if a is None or b is None else round(a - b, 2)})
    return out


# ---- location (BLE) against the labels ----

def counts_pr(c: dict) -> dict:
    """tp/fp/fn/tn -> with precision and recall (None when undefined, never 0)."""
    tp, fp, fn = c.get("tp", 0), c.get("fp", 0), c.get("fn", 0)
    return {**{k: c.get(k, 0) for k in ("tp", "fp", "fn", "tn")},
            "precision": round(tp / (tp + fp), 4) if tp + fp else None,
            "recall": round(tp / (tp + fn), 4) if tp + fn else None}


PREDICTORS = {"away": ("out_observed",), "likely_out": ("out_estimated",), "either": ("out_observed", "out_estimated")}


def labelled_episodes(lab: Labels, span: tuple, activity: str = BATHROOM) -> list[datetime]:
    """Starts of labelled episodes of `activity` inside span, minute by minute; one already going on
    at the span's start does not count (as for the BLE visits, metrics.bathroom_visits)."""
    out, inside = [], False
    for m in M.minutes(*span):
        here = lab.at(m) == activity
        if here and not inside and m > span[0]:
            out.append(m)
        inside = here
    return out


def location(by: dict, d0: datetime, d1: datetime, truth: dict, lab: Labels) -> dict:
    """BLE against the labels for one resident's day. by: the ledger rows by minute (the night before
    included); truth: the day's metrics computed with the labels (for the labelled sleep span)."""
    c = {k: {} for k in PREDICTORS}
    labelled_out = unobserved_out = labelled = model_out = 0
    for m in M.minutes(d0, d1):
        label = lab.at(m)
        if label is None or m not in by:
            continue                                   # only recorded, labelled minutes
        labelled += 1
        model_out += M.ml_activity(by[m]) == OUT
        out, where = label == OUT, M.whereabouts(by[m])
        for k, kinds in PREDICTORS.items():
            said = where in kinds
            key = "tp" if said and out else "fp" if said else "fn" if out else "tn"
            c[k][key] = c[k].get(key, 0) + 1
        if out:
            labelled_out += 1
            unobserved_out += where == "unobserved"
    s = truth["sleep"]
    span = None if not s.get("onset_ts") else (parse_ts(normal_ts(s["onset_ts"])), parse_ts(normal_ts(s["wake_ts"])))
    bathroom = None
    if span is not None:
        ble = M.bathroom_visits(by, span)
        bathroom = {"from_ble": ble["value"], "from_labels": len(labelled_episodes(lab, span)),
                    "unobserved_share": ble["unobserved_share"], "span": [iso(span[0]), iso(span[1])]}
    e = c["either"]
    return {"out_minutes": {k: counts_pr(v) for k, v in c.items()}, "labelled_out_minutes": labelled_out,
            "unobserved_out_minutes": unobserved_out, "night_bathroom": bathroom,
            "time_out": {"labelled_minutes": labelled, "from_labels": labelled_out,
                         "from_twin": e.get("tp", 0) + e.get("fp", 0),
                         "observed_min": sum(c["away"].get(k, 0) for k in ("tp", "fp")),
                         "estimated_min": sum(c["likely_out"].get(k, 0) for k in ("tp", "fp")),
                         "model_out_home": model_out}}


def location_day(user: str, d: date, rows: list[dict], lab: Labels, rules: M.MetricRules) -> dict:
    """location() and the time-out comparison for one resident's local day from any ledger (the
    offline evaluation's included): rows cover rows_span(d)."""
    lo, hi = M.rows_span(d, rules)
    d0, d1 = M.day_span(d)
    by = {r["minute"]: r for r in rows if lo <= r["minute"] < hi}
    truth = M.daily(user, d, truth_ledger(list(by.values()), lab), [], rules, out_unobserved=False)["metrics"]
    day = M.minutes(d0, d1)
    return {"user": user, "date": d.isoformat(), "coverage": M.share(sum(m in by for m in day), len(day)),
            **location(by, d0, d1, truth, lab)}


def sum_location(days: list[dict]) -> dict:
    """Location results summed over days: minute counts, and nights where BLE and labels agree."""
    total = {k: {} for k in PREDICTORS}
    for d in days:
        for k in PREDICTORS:
            for x in ("tp", "fp", "fn", "tn"):
                total[k][x] = total[k].get(x, 0) + d["out_minutes"][k][x]
    nights = [d["night_bathroom"] for d in days if d.get("night_bathroom")]
    out_days = [d["time_out"] for d in days if d.get("time_out") and d["time_out"]["from_labels"] is not None
                and d["time_out"]["from_twin"] is not None]
    return {"days": len(days), "out_minutes": {k: counts_pr(v) for k, v in total.items()},
            "labelled_out_minutes": sum(d["labelled_out_minutes"] for d in days),
            "unobserved_out_minutes": sum(d["unobserved_out_minutes"] for d in days),
            "night_bathroom": {"nights": len(nights), "same": sum(n["from_ble"] == n["from_labels"] for n in nights),
                               "from_ble": sum(n["from_ble"] or 0 for n in nights),
                               "from_labels": sum(n["from_labels"] for n in nights)},
            "time_out": {"days": len(out_days),
                         "within_15_min": sum(abs(t["from_twin"] - t["from_labels"]) <= 15 for t in out_days),
                         "mean_difference_min": round(sum(t["from_twin"] - t["from_labels"] for t in out_days)
                                                      / len(out_days), 1) if out_days else None}}


def confusion(rows: list[dict], labels: Labels, counts: dict | None = None) -> dict:
    """{label: {shown: minutes}} over labelled minutes with an estimate."""
    counts = {} if counts is None else counts
    for r in rows:
        label = labels.at(r["minute"])
        if label is None or r.get("status") is None:
            continue
        shown = r.get("activity") or UNKNOWN
        counts.setdefault(label, {}).setdefault(shown, 0)
        counts[label][shown] += 1
    return counts


def normal_ts(s: str) -> str:
    """'2022-06-10T00:00:00Z' or '...00:00Z' -> the store's form '2022-06-10T00:00:00.000000Z'."""
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


# ---- reading the store (read-only; the API calls these) ----

def labels(path, user: str) -> Labels:
    with closing(connect(path, readonly=True)) as conn:
        rows = conn.execute("SELECT ts, activity FROM truth WHERE user = ? ORDER BY ts", (user,)).fetchall()
    return Labels([(parse_ts(r["ts"]), r["activity"]) for r in rows])


def ledger(path, run_id: int, user: str, start: datetime, end: datetime) -> list[dict]:
    with closing(connect(path, readonly=True)) as conn:
        rows = conn.execute("SELECT * FROM ledger WHERE run_id = ? AND user = ? AND minute >= ? AND minute < ? "
                            "ORDER BY minute", (run_id, user, iso(start), iso(end))).fetchall()
    return [{**dict(r), "minute": parse_ts(r["minute"])} for r in rows]


_cache: dict = {}
_lock = threading.Lock()


def day(path, row: dict, lab: Labels, rules: M.MetricRules, routines=()) -> dict:
    """One stored day: accuracy over its Madrid day, the compared metrics, and its ledger rows of the
    day (for the confusion matrix). Cached per stored version of the day."""
    key = (str(path), row["user"], row["date"], row["run_id"], row.get("computed_at"), len(lab.ts))
    with _lock:
        if key in _cache:
            return _cache[key]
    d = date.fromisoformat(row["date"])
    lo, hi = M.rows_span(d, rules)
    d0, d1 = M.day_span(d)
    rows = ledger(path, row["run_id"], row["user"], lo, hi)
    in_day = [r for r in rows if d0 <= r["minute"] < d1]
    truth = M.daily(row["user"], d, truth_ledger(rows, lab), [], rules, routines=routines, out_unobserved=False)["metrics"]
    twin = M.daily(row["user"], d, rows, [], rules, routines=routines)["metrics"]
    loc = location({r["minute"]: r for r in rows}, d0, d1, truth, lab)
    out = {"user": row["user"], "date": row["date"], "run_id": row["run_id"], "coverage": row["coverage"],
           "accuracy": score(in_day, lab), "metrics": compare(twin, truth, loc), "location": loc,
           "_rows": in_day}
    with _lock:
        if len(_cache) > 256:
            _cache.clear()
        _cache[key] = out
    return out


def report(path, rules: M.MetricRules, routines=(), user: str | None = None) -> dict:
    """Every stored day's validation and the confusion matrix over them (per resident and both)."""
    stored = daily_rows(path, user)
    labs = {u: labels(path, u) for u in sorted({r["user"] for r in stored})}
    days, conf = [], {"all": {}}
    for row in stored:
        v = day(path, row, labs[row["user"]], rules, routines)
        days.append({k: x for k, x in v.items() if k != "_rows"})
        confusion(v["_rows"], labs[row["user"]], conf.setdefault(row["user"], {}))
        confusion(v["_rows"], labs[row["user"]], conf["all"])
    users = sorted({d["user"] for d in days})
    loc = {u: sum_location([d["location"] for d in days if d["user"] == u]) for u in users}
    loc["all"] = sum_location([d["location"] for d in days])
    return {"note": NOTE, "classes": classes(), "days": days, "confusion": conf, "location": loc}


def span(path, run_id: int, user: str, start: datetime, end: datetime) -> dict:
    """Accuracy over any UTC span of one run (the end-to-end check compares it with the ML smoke)."""
    return {"note": NOTE, "user": user, "run_id": run_id, "start": iso(start), "end": iso(end),
            **score(ledger(path, run_id, user, start, end), labels(path, user))}
