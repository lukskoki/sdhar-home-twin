"""The twin's history in SQLite (WAL, so the API reads while the service writes).

  runs     one row per run (the first clock, every seek and loop)
  ledger   one row per resident and simulated minute: what the twin saw (from the transition) and
           the model's estimate for that minute (added when it arrives, which is a little later)
  health   every gap: house gap, ambient outage, a resident not detected, a stale sensor
  alerts   every alert, raised, resolved, expired or closed (a replayed day replaces its alerts by id).
           An alert still active from an earlier run is closed ("closed: run ended") on startup and
           at every new run: that run's state is gone, so nothing would ever resolve it
  occurrences  every judged routine window: seen, suppressed or raised
  daily    one row per resident and local date: the care metrics (metrics.py) with the run they come
           from and the share of the day that run recorded (coverage). A recomputed day replaces the
           stored one only if its coverage is at least as high (D6), so a seek into the middle of a day
           never overwrites the complete day a prefill recorded. The guard holds only within one
           metrics version (metrics.definitions_version): a row computed with other metric
           definitions is always replaced, so a changed rule never survives in an old complete day.
  truth    the dataset's labels (true_activity), for the validation view only. Nothing that feeds
           the state or the care metrics reads this table.

Only the service's worker thread writes; it commits once per clock message. Readers open their own
connection (connect()).
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from backend.twin.state import Home
from backend.twin import views
from backend.twin.views import RUN_ENDED, iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_id INTEGER PRIMARY KEY, sim_start TEXT NOT NULL, wall_start TEXT NOT NULL, sim_last TEXT);
CREATE TABLE IF NOT EXISTS ledger (
  run_id INTEGER NOT NULL, user TEXT NOT NULL, minute TEXT NOT NULL,
  room TEXT, room_provenance TEXT, detection TEXT, reading TEXT,
  house_gap INTEGER, ambient_outage INTEGER, band_alive INTEGER, bpm REAL,
  activity TEXT, model_activity TEXT, confidence REAL, grp TEXT, status TEXT, warnings TEXT,
  PRIMARY KEY (run_id, user, minute));
CREATE INDEX IF NOT EXISTS ledger_minute ON ledger (user, minute);
CREATE TABLE IF NOT EXISTS health (
  run_id INTEGER NOT NULL, kind TEXT NOT NULL, user TEXT NOT NULL DEFAULT '', sensor TEXT NOT NULL DEFAULT '',
  start TEXT NOT NULL, detected_at TEXT, end_ts TEXT, reading TEXT, last_room TEXT,
  PRIMARY KEY (run_id, kind, user, sensor, start));
CREATE TABLE IF NOT EXISTS alerts (
  id TEXT NOT NULL, run_id INTEGER NOT NULL, kind TEXT, level TEXT, severity TEXT, title TEXT, text TEXT,
  confidence TEXT, reasons TEXT, user TEXT, sensor TEXT, activity TEXT, since TEXT, deadline TEXT,
  raised_at TEXT, status TEXT, resolved_at TEXT, resolution TEXT, PRIMARY KEY (id, run_id));
CREATE TABLE IF NOT EXISTS occurrences (
  routine_id TEXT NOT NULL, start TEXT NOT NULL, run_id INTEGER, user TEXT, activity TEXT, level TEXT,
  deadline TEXT, status TEXT, seen INTEGER, seen_min INTEGER, confidence TEXT, reasons TEXT,
  evaluated_at TEXT, seen_later_at TEXT, PRIMARY KEY (run_id, routine_id, start));
CREATE TABLE IF NOT EXISTS daily (
  user TEXT NOT NULL, date TEXT NOT NULL, run_id INTEGER NOT NULL, coverage REAL NOT NULL, computed_at TEXT,
  metrics TEXT NOT NULL, metrics_version TEXT, PRIMARY KEY (user, date));
CREATE TABLE IF NOT EXISTS truth (
  user TEXT NOT NULL, ts TEXT NOT NULL, activity TEXT, PRIMARY KEY (user, ts));
"""

OBS_COLS = ["room", "room_provenance", "detection", "reading", "house_gap", "ambient_outage", "band_alive",
            "bpm", "settled_room", "steps_counter"]
# columns added after a database could already exist (the volume twin-data keeps it): added on open
MIGRATIONS = {"ledger": {"settled_room": "TEXT", "steps_counter": "REAL"}, "daily": {"metrics_version": "TEXT"}}
EST_COLS = ["activity", "model_activity", "confidence", "grp", "status", "warnings"]


def connect(path: Path | str, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    else:
        conn = sqlite3.connect(path, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
    conn.row_factory = sqlite3.Row
    return conn


def _upsert(table: str, key: list[str], cols: list[str]) -> str:
    allc = key + cols
    return (f"INSERT INTO {table} ({', '.join(allc)}) VALUES ({', '.join('?' * len(allc))}) "
            f"ON CONFLICT ({', '.join(key)}) DO UPDATE SET " + ", ".join(f"{c}=excluded.{c}" for c in cols))


LEDGER_OBS = _upsert("ledger", ["run_id", "user", "minute"], OBS_COLS)
LEDGER_EST = _upsert("ledger", ["run_id", "user", "minute"], EST_COLS)
ALERT_COLS = ["kind", "level", "severity", "title", "text", "confidence", "reasons", "user", "sensor",
              "activity", "since", "deadline", "raised_at", "status", "resolved_at", "resolution"]
# an alert's id is the same in every run (routine@date, gap kind:start): the run is part of the key,
# so a later run (a seek back) adds its own row and never takes over an earlier run's alert
ALERTS = _upsert("alerts", ["id", "run_id"], ALERT_COLS)
OCC_COLS = ["user", "activity", "level", "deadline", "status", "seen", "seen_min", "confidence", "reasons",
            "evaluated_at", "seen_later_at"]
OCCURRENCES = _upsert("occurrences", ["run_id", "routine_id", "start"], OCC_COLS)
# tables whose primary key gained run_id: an older database is rebuilt on open (rows kept)
REKEYED = {"alerts": ["id", "run_id"], "occurrences": ["run_id", "routine_id", "start"]}
# the coverage guard (D6) holds only between rows of the same metrics version: a row computed with
# other metric definitions (an older backend) is always replaced
DAILY = ("INSERT INTO daily (user, date, run_id, coverage, computed_at, metrics, metrics_version) "
         "VALUES (?, ?, ?, ?, ?, ?, ?) "
         "ON CONFLICT (user, date) DO UPDATE SET run_id=excluded.run_id, coverage=excluded.coverage, "
         "computed_at=excluded.computed_at, metrics=excluded.metrics, metrics_version=excluded.metrics_version "
         "WHERE excluded.coverage >= daily.coverage OR daily.metrics_version IS NOT excluded.metrics_version")
HEALTH = _upsert("health", ["run_id", "kind", "user", "sensor", "start"], ["detected_at", "end_ts", "reading", "last_room"])


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = connect(self.path)
        self.rekey()
        self.conn.executescript(SCHEMA)
        for table, cols in MIGRATIONS.items():
            have = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            for col, kind in cols.items():
                if col not in have:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
        self.conn.commit()
        self.lock = threading.Lock()
        self.pending = 0

    def last_run_id(self) -> int:
        return self.conn.execute("SELECT COALESCE(MAX(run_id), 0) FROM runs").fetchone()[0]

    def write(self, h: Home) -> None:
        """Everything the newest transition produced (h.outputs)."""
        o, run = h.outputs, h.run_id
        c = self.conn
        if o.new_run:
            c.execute("INSERT OR REPLACE INTO runs (run_id, sim_start, wall_start) VALUES (?, ?, ?)",
                      (run, iso(h.run_start), iso(datetime.now(timezone.utc))))
        if o.closed_minutes:
            c.executemany(LEDGER_OBS, [(r.run_id, r.user, iso(r.minute), r.room, r.room_provenance, r.detection,
                                        r.reading, int(r.house_gap), int(r.ambient_outage), int(r.band_alive),
                                        r.bpm, r.settled_room, r.steps_counter) for r in o.closed_minutes])
        if o.estimates:
            c.executemany(LEDGER_EST, [(run, u, iso(e.minute), e.activity, e.model_activity, e.confidence, e.group,
                                        e.status, json.dumps(list(e.warnings))) for u, e in o.estimates])
        gaps = list(o.opened) + list(o.ended)
        if gaps:
            c.executemany(HEALTH, [(run, g.kind, g.user or "", g.sensor or "", iso(g.start), iso(g.detected_at),
                                    iso(g.end), g.reading, g.last_room) for g in gaps])
        if o.alerts:
            c.executemany(ALERTS, [(a.id, a.run_id, a.kind, a.level, a.severity, a.title, a.text, a.confidence,
                                    json.dumps(list(a.reasons)), a.user, a.sensor, a.activity, iso(a.since),
                                    iso(a.deadline), iso(a.raised_at), a.status, iso(a.resolved_at), a.resolution)
                                   for a in o.alerts])
        if o.occurrences:
            c.executemany(OCCURRENCES, [(run, x.routine_id, iso(x.start), x.user, x.activity, x.level, iso(x.deadline),
                                         x.status, x.seen, x.seen_min, x.confidence, json.dumps(list(x.reasons)),
                                         iso(x.evaluated_at), iso(x.seen_later_at)) for x in o.occurrences])
        self.pending += len(o.closed_minutes) + len(o.estimates) + len(gaps) + len(o.alerts) + int(o.new_run)

    def close_alerts_of_earlier_runs(self, run_id: int) -> int:
        """Close every alert still active from a run before run_id ("closed: run ended"), at the last
        minute that run recorded. Its state is gone (the backend restarted, or a new run began), so
        nothing would resolve it, and /api/alerts?status=active would keep returning it. Returns how
        many were closed."""
        cur = self.conn.execute(
            "UPDATE alerts SET status = 'closed', resolution = ?, resolved_at = COALESCE("
            "(SELECT MAX(minute) FROM ledger WHERE ledger.run_id = alerts.run_id), raised_at) "
            "WHERE status = 'active' AND run_id < ?", (RUN_ENDED, run_id))
        self.pending += cur.rowcount
        return cur.rowcount

    def rekey(self) -> None:
        """Rebuild a table of an older database whose primary key lacks run_id, keeping its rows."""
        for table, key in REKEYED.items():
            info = self.conn.execute(f"PRAGMA table_info({table})").fetchall()
            if not info:
                continue
            pk = [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]
            if pk == key:
                continue
            cols = [r[1] for r in info]
            self.conn.execute(f"ALTER TABLE {table} RENAME TO {table}_old")
            self.conn.executescript(SCHEMA)
            self.conn.execute(f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) SELECT {', '.join(cols)} FROM {table}_old "
                              "WHERE run_id IS NOT NULL")
            self.conn.execute(f"DROP TABLE {table}_old")
        self.conn.commit()

    def ledger(self, run_id: int, user: str, start: datetime, end: datetime) -> list[dict]:
        """The ledger rows of one run and resident with start <= minute < end, minute as a datetime."""
        rows = self.conn.execute("SELECT * FROM ledger WHERE run_id = ? AND user = ? AND minute >= ? AND minute < ? "
                                 "ORDER BY minute", (run_id, user, iso(start), iso(end))).fetchall()
        return [{**dict(r), "minute": parse_ts(r["minute"])} for r in rows]

    def occurrences(self, run_id: int, user: str, start: datetime, end: datetime) -> list[dict]:
        """The routine windows of one run and resident judged so far, starting in [start, end)."""
        rows = self.conn.execute("SELECT * FROM occurrences WHERE run_id = ? AND user = ? AND start >= ? AND start < ? "
                                 "ORDER BY start", (run_id, user, iso(start), iso(end))).fetchall()
        return [{**dict(r), "reasons": json.loads(r["reasons"] or "[]")} for r in rows]

    def put_daily(self, row: dict, run_id: int, computed_at: datetime, version: str | None = None) -> bool:
        """Store a day's metrics unless the stored row has a higher coverage and the same metrics
        version; a row of another version is always replaced. True if stored."""
        cur = self.conn.execute(DAILY, (row["user"], row["date"], run_id, row["coverage"], iso(computed_at),
                                        json.dumps(row), version))
        self.pending += 1
        return cur.rowcount > 0

    def add_truth(self, user: str, ts: datetime, activity: str | None) -> None:
        """A true_activity message: validation only."""
        self.conn.execute("INSERT OR REPLACE INTO truth (user, ts, activity) VALUES (?, ?, ?)",
                          (user, iso(ts), activity))
        self.pending += 1

    def commit(self, h: Home | None = None) -> None:
        if h is not None and h.run_id:
            self.conn.execute("UPDATE runs SET sim_last = ? WHERE run_id = ?", (iso(h.now), h.run_id))
        self.conn.commit()
        self.pending = 0

    def close(self) -> None:
        self.conn.commit()
        self.conn.close()


def parse_ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def daily_rows(path: Path | str, user: str | None = None, start: str | None = None, end: str | None = None) -> list[dict]:
    """Stored days (dates as YYYY-MM-DD, inclusive), oldest first, each with run_id and coverage."""
    q, args = "SELECT * FROM daily WHERE 1=1", []
    for cond, v in (("user = ?", user), ("date >= ?", start), ("date <= ?", end)):
        if v is not None:
            q += f" AND {cond}"
            args.append(v)
    with closing(connect(path, readonly=True)) as conn:
        rows = conn.execute(q + " ORDER BY date, user", args).fetchall()
    return [{**json.loads(r["metrics"]), "run_id": r["run_id"], "computed_at": r["computed_at"],
             "metrics_version": r["metrics_version"]} for r in rows]


def recent_alerts(path: Path | str, limit: int = 20, status: str | None = None) -> list[dict]:
    """The newest alerts in the history (by when they were raised or resolved), for the dashboard."""
    with closing(connect(path, readonly=True)) as conn:
        q = "SELECT * FROM alerts" + (" WHERE status = ?" if status else "") + \
            " ORDER BY COALESCE(resolved_at, raised_at) DESC LIMIT ?"
        rows = conn.execute(q, ((status,) if status else ()) + (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["reasons"] = json.loads(d["reasons"] or "[]")
        out.append(d)
    return out


def alert_history(path: Path | str, user: str | None = None, start: str | None = None,
                  end: str | None = None) -> list[dict]:
    """Every alert of the stored days, newest first, with its local `date`, a `label` ("breakfast not
    confirmed") and its `outcome` (views.alert_outcome). An alert belongs to the local date its window
    or gap started, and to a stored day only if that day's metrics come from the alert's run: the
    alerts of an earlier or later recording of the same day are left out, as the daily panel leaves
    out its metrics. A data alert (no resident) belongs to a date stored for either resident from its
    run; with ?user= only that resident's alerts are returned. Dates are inclusive YYYY-MM-DD."""
    with closing(connect(path, readonly=True)) as conn:
        stored = {(r["user"], r["date"]): r["run_id"] for r in conn.execute("SELECT user, date, run_id FROM daily")}
        rows = conn.execute("SELECT * FROM alerts").fetchall()
    out = []
    for r in rows:
        a = _alert_entry(r)
        d = a["date"]
        if (start and d < start) or (end and d > end) or (user and a["user"] != user):
            continue
        owners = [a["user"]] if a["user"] else sorted({u for u, dd in stored if dd == d})
        if not any(stored.get((u, d)) == a["run_id"] for u in owners):
            continue
        out.append(a)
    out.sort(key=lambda a: a["since"] or a["raised_at"], reverse=True)
    return out


def _alert_entry(r: sqlite3.Row) -> dict:
    """A stored alert with its local `date` (of its window or gap start), `label` and `outcome`."""
    a = dict(r)
    a["reasons"] = json.loads(a["reasons"] or "[]")
    a["date"] = views.local_dt(a["since"] or a["raised_at"]).date().isoformat()
    return {**a, "label": views.alert_label(a), "outcome": views.alert_outcome(a)}


def day_alerts(path: Path | str, run_ids, date: str) -> list[dict]:
    """The alerts of these runs that belong to local date `date` (as in alert_history), oldest
    raised first: the markers of one day's timeline."""
    run_ids = [r for r in run_ids if r]
    if not run_ids:
        return []
    with closing(connect(path, readonly=True)) as conn:
        rows = conn.execute(f"SELECT * FROM alerts WHERE run_id IN ({', '.join('?' * len(run_ids))})",
                            run_ids).fetchall()
    out = [a for a in map(_alert_entry, rows) if a["date"] == date]
    return sorted(out, key=lambda a: a["raised_at"] or "")


def ledger_rows(path: Path | str, run_id: int, user: str, start: datetime, end: datetime) -> list[dict]:
    """Store.ledger on a read-only connection of its own (for the API's threads)."""
    with closing(connect(path, readonly=True)) as conn:
        rows = conn.execute("SELECT * FROM ledger WHERE run_id = ? AND user = ? AND minute >= ? AND minute < ? "
                            "ORDER BY minute", (run_id, user, iso(start), iso(end))).fetchall()
    return [{**dict(r), "minute": parse_ts(r["minute"])} for r in rows]


def latest_run_with(path: Path | str, user: str, start: datetime, end: datetime) -> int | None:
    """The newest run that recorded a minute of this resident in [start, end), or None."""
    with closing(connect(path, readonly=True)) as conn:
        return conn.execute("SELECT MAX(run_id) FROM ledger WHERE user = ? AND minute >= ? AND minute < ?",
                            (user, iso(start), iso(end))).fetchone()[0]
