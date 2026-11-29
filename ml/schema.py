"""Names, paths and the train / validation / test split shared by every ML module.

Data lives in ml/data (not in git). Set DTE_DATA_DIR to keep it somewhere else.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import pandas as pd
import yaml

ML_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DTE_DATA_DIR", ML_DIR / "data"))
RAW_DIR = DATA_DIR / "raw" / "SDHAR-HOME"
CLEAN_DIR = DATA_DIR / "clean"
EVENTS_FILE = CLEAN_DIR / "events.parquet"
LABELS_FILE = CLEAN_DIR / "labels.parquet"
AUTHOR_PRED_FILE = CLEAN_DIR / "author_predictions.parquet"
FEATURES_CACHE = CLEAN_DIR / "features.parquet"
SENSORS_FILE = ML_DIR / "sensors.yaml"
MODEL_DIR = ML_DIR / "model"
REPORT_DIR = ML_DIR / "reports"
FIG_DIR = ML_DIR / "figures"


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


# Chronological split by dataset day (DAY_1 = 2022-04-23; the day files are cut at UTC midnight).
# Models learn from the train days, are chosen on the validation days and are tested once on
# the test days, which are also the days a replay plays: the model never sees them in training.
FIRST_DAY = "2022-04-23"
TRAIN_DAYS = range(1, 41)
VAL_DAYS = range(41, 48)
TEST_DAYS = range(48, 63)

USERS = ["user1", "user2"]

# The 18 activity classes of the authors' prepare_data.py, plus MEDITATE, which appears in a few labels.
ACTIVITIES = [
    "BATHROOM ACTIVITY", "CHORES", "COOK", "DISHWASHING", "DRESS", "EAT",
    "LAUNDRY", "MAKE SIMPLE FOOD", "MEDITATE", "OUT HOME", "PET", "READ",
    "RELAX", "SHOWER", "SLEEP", "TAKE MEDS", "WATCH TV", "WORK", "OTHER",
]
UNKNOWN = "UNKNOWN"   # what the model says when it is not confident enough (see validation.py)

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
