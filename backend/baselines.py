"""python -m backend.baselines: the limits the twin learns from the training days, into
backend/config/baselines.json. It reads days 1-40 only: the model was tuned on 41-47 and the
replay plays 48-62, so nothing the twin is shown on has shaped them.

Needs the cleaned dataset (data/clean/events.parquet, labels.parquet, made by
`python -m common.data`; days 1-40 are enough). Only conditions the activity model does not judge
are learned here; the others come from ml/model/meta.json (backend/twin/limits.py).

  not_detected_s   a resident is "not detected" after this long without a BLE row. The rule of the
                   old shadow (dte-sdhar-shadow, data report section 4a): the valley of the BLE gap
                   histogram, both residents pooled, 2 log bins per decade. Normal reporting is every
                   few seconds; the second cluster is the resident being out.
  sleep_cap_s      per resident, the longest labelled SLEEP episode (consecutive SLEEP labels joined):
                   "not detected, last seen inside" for longer than that reads as "BLE lost".
                   Intervals cut at common.data.MAX_LABEL_HOURS (gaps in the labelling) are left out.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from common.data import MAX_LABEL_HOURS
from common.schema import EVENTS_FILE, LABELS_FILE, USERS, utc_ns
from backend.twin.limits import BASELINES_FILE

TRAIN_DAYS = (1, 40)


def log_histogram(gaps: np.ndarray, bins_per_decade: int, min_s: float = 1e-5,
                  max_s: float = 1e5) -> tuple[np.ndarray, np.ndarray]:
    """Counts of gaps in log-spaced bins (gaps below min_s go into the first bin)."""
    decades = int(round(np.log10(max_s / min_s)))
    edges = min_s * 10.0 ** (np.arange(decades * bins_per_decade + 1) / bins_per_decade)
    counts, _ = np.histogram(np.clip(gaps, min_s, max_s), bins=edges)
    return counts, edges


def find_gap_break(gaps: np.ndarray, bins_per_decade: int = 2) -> float:
    """Where the main cluster of gaps ends: from the highest bin walk right while the counts do not
    rise; the lowest bin on that walk is the valley, and the break is its lower edge (ported from
    dte-sdhar-shadow preprocess/clean.py)."""
    counts, edges = log_histogram(gaps, bins_per_decade)
    i = int(np.argmax(counts))
    valley = i
    while i + 1 < len(counts) and counts[i + 1] <= counts[i]:
        i += 1
        if counts[i] < counts[valley]:
            valley = i
    if i + 1 == len(counts):
        raise ValueError("the counts never rise again after the main cluster: no second cluster")
    return float(edges[valley])


def not_detected_s(events: pd.DataFrame) -> float:
    ble = events[events["sensor_type"].astype(str) == "presence"]
    gaps = [np.diff(np.sort(ble.loc[ble["sensor_id"].astype(str) == u, "ts"].to_numpy()))
            .astype("timedelta64[ns]").astype(np.int64) / 1e9 for u in USERS]
    return find_gap_break(np.concatenate(gaps))


def longest_sleep_s(labels: pd.DataFrame, user: str) -> float:
    sleep = labels[(labels["user"] == user) & (labels["activity"] == "SLEEP")].sort_values("start")
    # an interval cut at MAX_LABEL_HOURS by common.data is a gap in the labelling, not a night's sleep
    sleep = sleep[(sleep["end"] - sleep["start"]) < pd.Timedelta(hours=MAX_LABEL_HOURS)]
    longest, run_start, run_end = 0.0, None, None
    for start, end in zip(sleep["start"], sleep["end"]):
        if run_end is not None and start == run_end:
            run_end = end
        else:
            run_start, run_end = start, end
        longest = max(longest, (run_end - run_start).total_seconds())
    return longest


def training_only(df: pd.DataFrame) -> pd.DataFrame:
    return df[(df["day"] >= TRAIN_DAYS[0]) & (df["day"] <= TRAIN_DAYS[1])]


def learn(events: pd.DataFrame, labels: pd.DataFrame) -> dict:
    events, labels = training_only(events), training_only(labels)
    days = sorted(set(events["day"].unique()))
    if days[0] != TRAIN_DAYS[0] or days[-1] != TRAIN_DAYS[1]:
        raise ValueError(f"expected events of days {TRAIN_DAYS[0]}-{TRAIN_DAYS[1]}, found {days[0]}-{days[-1]}")
    return {
        "learned_on_days": list(TRAIN_DAYS),
        "made_by": "python -m backend.baselines",
        "not_detected_s": round(not_detected_s(events), 1),
        "not_detected_rule": "valley of the BLE gap histogram (2 log bins per decade, residents pooled)",
        "sleep_cap_s": {u: round(longest_sleep_s(labels, u), 1) for u in USERS},
        "sleep_cap_rule": "longest labelled SLEEP episode (consecutive SLEEP labels joined; "
                          f"intervals cut at {MAX_LABEL_HOURS} h, gaps in the labelling, left out)",
    }


def main(out: Path = BASELINES_FILE) -> int:
    if not EVENTS_FILE.exists() or not LABELS_FILE.exists():
        print(f"Missing {EVENTS_FILE} or {LABELS_FILE}: run common/download_data.sh and python -m common.data",
              file=sys.stderr)
        return 1
    events = pd.read_parquet(EVENTS_FILE, columns=["ts", "day", "sensor_id", "sensor_type"])
    events["ts"] = utc_ns(events["ts"])
    labels = pd.read_parquet(LABELS_FILE)
    data = learn(events, labels)
    out.write_text(json.dumps(data, indent=2) + "\n")
    print(json.dumps(data, indent=2))
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
