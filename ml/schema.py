"""The ML side's names: the train / validation / test split, the activities, and where the model,
the reports and the feature cache go.

The names the replay shares (the data directory, residents, rooms, sensors, the time format) are
in common.schema.
"""
from __future__ import annotations

from pathlib import Path

from common.schema import CLEAN_DIR

ML_DIR = Path(__file__).resolve().parent
FEATURES_CACHE = CLEAN_DIR / "features.parquet"
MODEL_DIR = ML_DIR / "model"
REPORT_DIR = ML_DIR / "reports"
FIG_DIR = ML_DIR / "figures"

# Chronological split by dataset day (DAY_1 = 2022-04-23; the day files are cut at UTC midnight).
# Models learn from the train days, are chosen on the validation days and are tested once on
# the test days, which are also the days a replay plays: the model never sees them in training.
TRAIN_DAYS = range(1, 41)
VAL_DAYS = range(41, 48)
TEST_DAYS = range(48, 63)

# The 18 activity classes of the authors' prepare_data.py, plus MEDITATE, which appears in a few labels.
ACTIVITIES = [
    "BATHROOM ACTIVITY", "CHORES", "COOK", "DISHWASHING", "DRESS", "EAT",
    "LAUNDRY", "MAKE SIMPLE FOOD", "MEDITATE", "OUT HOME", "PET", "READ",
    "RELAX", "SHOWER", "SLEEP", "TAKE MEDS", "WATCH TV", "WORK", "OTHER",
]
UNKNOWN = "UNKNOWN"   # what the model says when it is not confident enough (see validation.py)
