"""The twin's history in SQLite (WAL, so the API reads while the service writes).

  runs     one row per run (the first clock, every seek and loop)
  ledger   one row per resident and simulated minute: what the twin saw (from the transition) and
           the model's estimate for that minute (added when it arrives, which is a little later)
  health   every gap: house gap, ambient outage, a resident not detected, a stale sensor
  truth    the dataset's labels (true_activity), for the validation view only. Nothing that feeds
           the state or the care metrics reads this table.

Only the service's worker thread writes; it commits once per clock message. Readers open their own
connection (connect()).
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from backend.twin.state import Home
from backend.twin.views import iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_id INTEGER PRIMARY KEY, sim_start TEXT NOT NULL, wall_start TEXT NOT NULL, sim_last TEXT);
CREATE TABLE IF NOT EXISTS ledger (
  run_id INTEGER NOT NULL, user TEXT NOT NULL, minute TEXT NOT NULL,
  room TEXT, room_provenance TEXT, detection TEXT, reading TEXT,
  house_gap INTEGER, ambient_outage INTEGER, band_alive INTEGER, steps REAL, bpm REAL,
  activity TEXT, model_activity TEXT, confidence REAL, grp TEXT, status TEXT, warnings TEXT,
  PRIMARY KEY (run_id, user, minute));
CREATE INDEX IF NOT EXISTS ledger_minute ON ledger (user, minute);
CREATE TABLE IF NOT EXISTS health (
  run_id INTEGER NOT NULL, kind TEXT NOT NULL, user TEXT NOT NULL DEFAULT '', sensor TEXT NOT NULL DEFAULT '',
  start TEXT NOT NULL, detected_at TEXT, end_ts TEXT, reading TEXT, last_room TEXT,
  PRIMARY KEY (run_id, kind, user, sensor, start));
CREATE TABLE IF NOT EXISTS truth (
  user TEXT NOT NULL, ts TEXT NOT NULL, activity TEXT, PRIMARY KEY (user, ts));
"""

OBS_COLS = ["room", "room_provenance", "detection", "reading", "house_gap", "ambient_outage", "band_alive",
            "steps", "bpm"]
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
HEALTH = _upsert("health", ["run_id", "kind", "user", "sensor", "start"], ["detected_at", "end_ts", "reading", "last_room"])


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = connect(self.path)
        self.conn.executescript(SCHEMA)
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
                                        r.steps, r.bpm) for r in o.closed_minutes])
        if o.estimates:
            c.executemany(LEDGER_EST, [(run, u, iso(e.minute), e.activity, e.model_activity, e.confidence, e.group,
                                        e.status, json.dumps(list(e.warnings))) for u, e in o.estimates])
        gaps = list(o.opened) + list(o.ended)
        if gaps:
            c.executemany(HEALTH, [(run, g.kind, g.user or "", g.sensor or "", iso(g.start), iso(g.detected_at),
                                    iso(g.end), g.reading, g.last_room) for g in gaps])
        self.pending += len(o.closed_minutes) + len(o.estimates) + len(gaps) + int(o.new_run)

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
