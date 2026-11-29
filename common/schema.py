"""The names the replay and the model share: where the data lives, the residents, rooms and
sensors, and the time format of every message.

Data lives in data/ at the top of the repository (not in git). Set DTE_DATA_DIR to keep it
somewhere else; the Docker images use /data.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DTE_DATA_DIR", ROOT / "data"))
RAW_DIR = DATA_DIR / "raw" / "SDHAR-HOME"
CLEAN_DIR = DATA_DIR / "clean"
EVENTS_FILE = CLEAN_DIR / "events.parquet"
LABELS_FILE = CLEAN_DIR / "labels.parquet"
AUTHOR_PRED_FILE = CLEAN_DIR / "author_predictions.parquet"
SENSORS_FILE = Path(__file__).resolve().parent / "sensors.yaml"


def utc_ns(t):
    """Timestamps (a Series, an index or one value) as UTC with nanosecond precision.

    pandas 3 parses times as microseconds and parquet keeps whatever unit was written, while
    merge_asof refuses to join keys of different units, so every table is read through this."""
    t = pd.to_datetime(t, utc=True)
    return t.as_unit("ns") if isinstance(t, (pd.Timestamp, pd.DatetimeIndex)) else t.dt.as_unit("ns")


def iso(t) -> str:
    """UTC time as ISO 8601 text with microseconds and a Z, such as "2022-06-14T07:30:00.000000Z":
    the one format of every time the replay and the model service publish."""
    return pd.Timestamp(t).tz_convert("UTC").isoformat(timespec="microseconds").replace("+00:00", "Z")


# The dataset has 62 days; DAY_1 is 2022-04-23 and the day files are cut at UTC midnight.
FIRST_DAY = "2022-04-23"

USERS = ["user1", "user2"]

# Timestamps in the dataset are UTC; the home is in Spain. Time-of-day features use local time.
TIMEZONE = "Europe/Madrid"

# BLE beacon room names in the dataset (Spanish) -> names used here.
ROOM_NAMES = {
    "banho": "bathroom",
    "cocina": "kitchen",
    "dormitorio": "bedroom",
    "estudio": "study",
    "pasillo": "hallway",
    "salon1": "living_room",
    "not_home": "away",
}
ROOMS = [r for r in ROOM_NAMES.values() if r != "away"]

# Clean event table: one row per sensor event, sorted by ts. This is also the input format of
# ml.predict, so a digital twin can feed it the events it receives during a replay.
EVENT_COLUMNS = ["ts", "day", "sensor_id", "sensor_type", "room", "value", "state"]


@lru_cache(maxsize=1)
def sensors() -> dict[str, dict]:
    with open(SENSORS_FILE) as f:
        return yaml.safe_load(f)


def sensor_rooms() -> dict[str, str]:
    return {sid: s.get("room", "unknown") for sid, s in sensors().items()}
