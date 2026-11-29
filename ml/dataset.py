"""Load the per-minute feature table, attach the activity labels, split by day."""
from __future__ import annotations

import time

import numpy as np
import pandas as pd

from common.schema import EVENTS_FILE, FIRST_DAY, LABELS_FILE, USERS, sensor_rooms, utc_ns
from ml.features import build_features, feature_columns
from ml.schema import ACTIVITIES, FEATURES_CACHE, TEST_DAYS, TRAIN_DAYS, VAL_DAYS

FIRST = pd.Timestamp(FIRST_DAY, tz="UTC")
SPLITS = {"train": TRAIN_DAYS, "val": VAL_DAYS, "test": TEST_DAYS}
CLASS_INDEX = {a: i for i, a in enumerate(ACTIVITIES)}


def load_events() -> pd.DataFrame:
    ev = pd.read_parquet(EVENTS_FILE)
    ev["ts"] = utc_ns(ev["ts"])
    return ev


def day_of(minute: pd.Series) -> pd.Series:
    """Dataset day (1-62) of a minute stamp; a minute stamp m covers (m - 1 min, m]."""
    return ((minute - pd.Timedelta(seconds=1)).dt.floor("D") - FIRST).dt.days + 1


def features_for(ev: pd.DataFrame) -> pd.DataFrame:
    """Feature rows for every user and every minute the events cover, sorted by user and minute."""
    minutes = pd.date_range(ev["ts"].min().ceil("min"), ev["ts"].max().floor("min"), freq="1min")
    feat = build_features(ev, minutes, sensor_rooms())
    feat["day"] = day_of(feat["minute"])
    return feat.sort_values(["user", "minute"], kind="stable").reset_index(drop=True)


def load_features() -> pd.DataFrame:
    """All 62 days, cached in data/clean/features.parquet (rebuilt when events.parquet is newer)."""
    if FEATURES_CACHE.exists() and FEATURES_CACHE.stat().st_mtime > EVENTS_FILE.stat().st_mtime:
        feat = pd.read_parquet(FEATURES_CACHE)
    else:
        t0 = time.time()
        feat = features_for(load_events())
        feat.to_parquet(FEATURES_CACHE, index=False)
        print(f"built {len(feat):,} feature rows x {len(feature_columns(feat))} features in {time.time() - t0:.0f}s")
    feat["minute"] = utc_ns(feat["minute"])
    return feat.sort_values(["user", "minute"], kind="stable").reset_index(drop=True)


def attach_labels(feat: pd.DataFrame, labels: pd.DataFrame, col: str = "activity") -> pd.DataFrame:
    """Label of each (user, minute) row from the activity intervals; None where nobody labelled."""
    out = []
    for user in USERS:
        f = feat[feat["user"] == user].sort_values("minute")
        f = f.assign(minute=utc_ns(f["minute"]))
        lab = labels[labels["user"] == user].sort_values("start")[["start", "end", "activity"]]
        lab = lab.assign(start=utc_ns(lab["start"]), end=utc_ns(lab["end"]))
        m = pd.merge_asof(f, lab.rename(columns={"start": "minute", "activity": col}),
                          on="minute", direction="backward")
        m.loc[~(m["minute"] < m["end"]), col] = None
        out.append(m.drop(columns="end"))
    return pd.concat(out, ignore_index=True)


def labelled(feat: pd.DataFrame, labels: pd.DataFrame | None = None) -> pd.DataFrame:
    """Labelled rows only, with `pos` (row number in `feat`) and `y` (class index)."""
    labels = pd.read_parquet(LABELS_FILE) if labels is None else labels
    f = feat[["user", "minute"]].assign(pos=np.arange(len(feat)))
    lab = attach_labels(f, labels)
    lab = lab[lab["activity"].isin(ACTIVITIES)]
    data = feat.iloc[lab["pos"].to_numpy()].reset_index(drop=True)
    data["pos"] = lab["pos"].to_numpy()
    data["activity"] = lab["activity"].to_numpy()
    data["y"] = data["activity"].map(CLASS_INDEX).astype(int)
    return data


def split_mask(frame: pd.DataFrame, split: str) -> np.ndarray:
    return frame["day"].isin(SPLITS[split]).to_numpy()


def class_weights(y: np.ndarray, cap: float = 30.0) -> np.ndarray:
    """Rare activities count more: square root of inverse frequency, capped (one weight per class)."""
    freq = np.bincount(y, minlength=len(ACTIVITIES)).astype(float)
    return np.minimum(np.sqrt(freq.max() / np.maximum(freq, 1)), cap)
