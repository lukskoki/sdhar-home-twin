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
  metrics     the same care metrics (metrics.py) computed twice on the same run's ledger: once with
              the model's estimates, once with the labels in their place (status ok where labelled).
              BLE and wristband metrics are identical by construction, so only those that read the
              activity are compared: sleep, night bathroom visits (inside the sleep span), meals,
              doses, and OUT HOME minutes (the time-out cross-check).
  confusion   label x shown activity (with UNKNOWN), counted over all stored days.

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
COMPARED = [  # (key in the result, title, unit, how to read it from a day's metrics)
    ("sleep", "Sleep (night)", "h", lambda m: m["sleep"]["value"]),
    ("night_bathroom_visits", "Night bathroom visits", "visits", lambda m: m["night_bathroom_visits"]["value"]),
    ("meals", "Meals", "meals", lambda m: m["meals"]["value"]),
    ("medication", "Medication", "doses", lambda m: m["medication"]["value"]),
    ("out_home", "OUT HOME (activity)", "min", lambda m: m["time_out_of_home"]["cross_check"]["value"]),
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


def compare(model: dict, truth: dict) -> list[dict]:
    """The activity-based care metrics from the model and from the labels, side by side."""
    out = []
    for key, title, unit, read in COMPARED:
        a, b = read(model), read(truth)
        out.append({"metric": key, "title": title, "unit": unit, "from_labels": b, "from_model": a,
                    "difference": None if a is None or b is None else round(a - b, 2)})
    return out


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
    truth = M.daily(row["user"], d, truth_ledger(rows, lab), [], rules, routines=routines)
    model = M.daily(row["user"], d, rows, [], rules, routines=routines)
    out = {"user": row["user"], "date": row["date"], "run_id": row["run_id"], "coverage": row["coverage"],
           "accuracy": score(in_day, lab), "metrics": compare(model["metrics"], truth["metrics"]),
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
    return {"note": NOTE, "classes": classes(), "days": days, "confusion": conf}


def span(path, run_id: int, user: str, start: datetime, end: datetime) -> dict:
    """Accuracy over any UTC span of one run (the end-to-end check compares it with the ML smoke)."""
    return {"note": NOTE, "user": user, "run_id": run_id, "start": iso(start), "end": iso(end),
            **score(ledger(path, run_id, user, start, end), labels(path, user))}
