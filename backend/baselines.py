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
  routines         the usual windows of EAT and TAKE MEDS per resident, for the alerts. The rules
                   of the old shadow (dte-sdhar-shadow routines/learn.py), in Europe/Madrid local time:
                   start times of the labelled intervals on a circular histogram of 60-min bins;
                   runs of non-empty bins are clusters; an occurrence is the first start per
                   cluster cycle (per day); support = occurrences / evaluable days (days with a
                   BLE row of the resident); window = P10-P90 of the occurrences; monitored only
                   with support >= 50 %. Relevant rooms: the smallest set of BLE rooms covering
                   >= 90 % of the activity's labelled minutes; their sensors are the relevant
                   sensors (a stale one lowers an alert's confidence).
                   Monitorability (decided on days 1-40, 30 Nov 2026): a routine is also monitored
                   only if, on >= 50 % of its occurrences, the labelled activity lasted long enough to
                   meet the seen rule (>= 5 EAT / >= 1 TAKE MEDS labelled minutes). An activity that is
                   usually shorter than the seen rule can never be confirmed, so watching it would only
                   ever suppress or raise. Labelled minutes are counted on the minute grid as the
                   evaluation counts them (minute m counts if a label of the activity covers instant m),
                   over the activity's labels starting in that occurrence's cluster cycle.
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
from common.schema import EVENTS_FILE, LABELS_FILE, TIMEZONE, USERS, sensor_rooms, utc_ns
from backend.twin.limits import BASELINES_FILE, settings as load_settings

TRAIN_DAYS = (1, 40)
MINUTES_PER_DAY = 1440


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


# ---- routines (ported from dte-sdhar-shadow routines/learn.py, now in local time) ----

def local_minute(ts: pd.Series) -> np.ndarray:
    """Minute of the local (Europe/Madrid) day, with fractions."""
    local = ts.dt.tz_convert(TIMEZONE)
    return ((local - local.dt.normalize()).dt.total_seconds() / 60).to_numpy()


def circular_clusters(minutes: np.ndarray, bin_min: int) -> list[tuple[int, int]]:
    """Runs of non-empty bins on the circular histogram, as (first bin, number of bins). A run across
    midnight (22:00-02:00) is one cluster."""
    n_bins = MINUTES_PER_DAY // bin_min
    counts = np.bincount((np.asarray(minutes) // bin_min).astype(int) % n_bins, minlength=n_bins)
    if counts.sum() == 0:
        return []
    if (counts > 0).all():
        return [(0, n_bins)]
    first_empty = int(np.argmin(counts > 0))
    clusters, run_start, length = [], None, 0
    for step in range(1, n_bins + 1):
        b = (first_empty + step) % n_bins
        if counts[b] > 0:
            if run_start is None:
                run_start, length = b, 0
            length += 1
        elif run_start is not None:
            clusters.append((run_start, length))
            run_start = None
    return sorted(clusters)


def in_cluster(minutes: np.ndarray, cluster: tuple[int, int], bin_min: int) -> np.ndarray:
    first, length = cluster
    return (np.asarray(minutes) - first * bin_min) % MINUTES_PER_DAY < length * bin_min


def occurrence_starts(starts: pd.Series, cluster: tuple[int, int], bin_min: int) -> pd.Series:
    """The first start per cluster cycle (per day). A cycle begins at the cluster's first bin, so 23:30
    and 00:30 of one night belong to the same cycle of a 22:00-02:00 cluster."""
    mine = starts[in_cluster(local_minute(starts), cluster, bin_min)]
    local = mine.dt.tz_convert(TIMEZONE)
    cycle = (local - pd.Timedelta(minutes=cluster[0] * bin_min)).dt.normalize()
    return mine.groupby(cycle.to_numpy()).min()


def occurrence_minutes(mine: pd.DataFrame, cluster: tuple[int, int], bin_min: int) -> pd.Series:
    """Labelled minutes per cluster cycle: the minute-grid minutes covered by the activity's labels that
    start in the cluster, joined per cycle (the same count as backend.evaluate.label_minutes)."""
    mine = mine[in_cluster(local_minute(mine["start"]), cluster, bin_min)]
    cycle = (mine["start"].dt.tz_convert(TIMEZONE) - pd.Timedelta(minutes=cluster[0] * bin_min)).dt.normalize()
    out = {}
    for c, group in mine.groupby(cycle.to_numpy()):
        grid = set()
        for a, b in zip(group["start"], group["end"]):
            grid.update(pd.date_range(a.ceil("min"), b, freq="1min", inclusive="left"))
        out[c] = len(grid)
    return pd.Series(out, dtype=int)


def monitorability(minutes: pd.Series, seen_min: int, activity: str, share_min: float) -> tuple[float, bool, str]:
    """The share of occurrences whose labelled activity meets the seen rule, and the reason in words."""
    share = float((minutes >= seen_min).mean()) if len(minutes) else 0.0
    lo, hi = (int(np.floor(minutes.quantile(q))) for q in (0.25, 0.75)) if len(minutes) else (0, 0)
    med = float(minutes.median()) if len(minutes) else 0.0
    ok = share >= share_min
    spread = f"median {med:g} min, IQR {lo}-{hi}"
    reason = (f"long enough to confirm: {share:.0%} of occurrences last >= {seen_min} labelled {activity} min ({spread})"
              if ok else
              f"too short to confirm: only {share:.0%} of occurrences last >= {seen_min} labelled {activity} min ({spread})")
    return share, ok, reason


def circular_percentiles(minutes: np.ndarray, arc_start_min: float, percentiles: list[float]) -> list[float]:
    offsets = (np.asarray(minutes) - arc_start_min) % MINUTES_PER_DAY
    return [float((arc_start_min + np.percentile(offsets, q)) % MINUTES_PER_DAY) for q in percentiles]


def evaluable_days(presence: pd.DataFrame, user: str) -> int:
    """Training days with at least one BLE row of the resident (a day without any is a gap day)."""
    return int(presence.loc[presence["sensor_id"].astype(str) == user, "day"].nunique())


def labelled_rooms(labels: pd.DataFrame, presence: pd.DataFrame, user: str, activity: str) -> pd.Series:
    """The BLE room at every labelled minute of the activity (a BLE row at most 60 s old), counted."""
    mine = labels[(labels["user"] == user) & (labels["activity"] == activity)]
    minutes = [pd.date_range(a.ceil("min"), b, freq="1min", inclusive="left") for a, b in zip(mine["start"], mine["end"])]
    if not minutes or not sum(len(m) for m in minutes):
        return pd.Series(dtype=int)
    grid = pd.DataFrame({"ts": utc_ns(pd.DatetimeIndex(np.concatenate([m.to_numpy() for m in minutes])))}).sort_values("ts")
    ble = presence[presence["sensor_id"].astype(str) == user][["ts", "room"]].sort_values("ts")
    joined = pd.merge_asof(grid, ble, on="ts", direction="backward", tolerance=pd.Timedelta(seconds=60))
    rooms = joined["room"].astype("string")
    return rooms[rooms.notna() & (rooms != "unknown")].value_counts()


def relevant(counts: pd.Series, coverage: float) -> list[dict]:
    """The smallest set of rooms (most minutes first) covering >= coverage of the labelled minutes."""
    out, total, acc = [], counts.sum(), 0
    for room, n in counts.items():
        out.append({"room": str(room), "share": round(float(n / total), 3)})
        acc += n
        if acc / total >= coverage:
            break
    return out


def slug(activity: str) -> str:
    return activity.lower().replace(" ", "-")


def learn_routines(labels: pd.DataFrame, presence: pd.DataFrame, rules: dict) -> list[dict]:
    bin_min = int(rules["bin_min"])
    rooms_of = sensor_rooms()
    out = []
    for user in USERS:
        n_days = evaluable_days(presence, user)
        for activity in rules["activities"]:
            mine = labels[(labels["user"] == user) & (labels["activity"] == activity)]
            starts = mine["start"].sort_values().reset_index(drop=True)
            rooms = relevant(labelled_rooms(labels, presence, user, activity), float(rules["relevant_room_coverage"]))
            room_set = {r["room"] for r in rooms}
            sensors = sorted(s for s, r in rooms_of.items() if r in room_set)
            for number, cluster in enumerate(circular_clusters(local_minute(starts), bin_min), start=1):
                occ = occurrence_starts(starts, cluster, bin_min)
                lo, hi = circular_percentiles(local_minute(occ), cluster[0] * bin_min, rules["percentiles"])
                support = len(occ) / n_days
                seen_min = int(rules["seen_min_minutes"][activity])
                share, long_enough, why = monitorability(occurrence_minutes(mine, cluster, bin_min), seen_min,
                                                         activity, float(rules["min_monitorable_share"]))
                frequent = support >= float(rules["min_support"])
                reason = (f"monitored: support {support:.0%} >= {float(rules['min_support']):.0%}; {why}" if frequent and long_enough
                          else f"not monitored: support {support:.0%} < {float(rules['min_support']):.0%}" if not frequent
                          else f"not monitored: {why}")
                out.append({
                    "id": f"{user}-{slug(activity)}-{number}", "user": user, "activity": activity,
                    "cluster_start_min": cluster[0] * bin_min,
                    "cluster_end_min": ((cluster[0] + cluster[1]) * bin_min) % MINUTES_PER_DAY,
                    "starts": int(in_cluster(local_minute(starts), cluster, bin_min).sum()),
                    "occurrences": len(occ), "evaluable_days": n_days, "support": round(support, 3),
                    "monitorable_share": round(share, 3),
                    "monitored": bool(frequent and long_enough), "monitored_reason": reason,
                    "window_start_min": round(lo, 1), "window_end_min": round(hi, 1),
                    "width_min": round((hi - lo) % MINUTES_PER_DAY, 1),
                    "seen_min_minutes": seen_min,
                    "relevant_rooms": rooms, "relevant_sensors": sensors,
                    "evidence": f"{len(occ)} of {n_days} training days have a labelled {activity} start in "
                                f"{cluster[0] * bin_min // 60:02d}:00-{((cluster[0] + cluster[1]) * bin_min // 60) % 24:02d}:00 local; "
                                f"window = P{rules['percentiles'][0]}-P{rules['percentiles'][1]} of the first start per day"})
    return out


def training_only(df: pd.DataFrame) -> pd.DataFrame:
    return df[(df["day"] >= TRAIN_DAYS[0]) & (df["day"] <= TRAIN_DAYS[1])]


def learn(events: pd.DataFrame, labels: pd.DataFrame, rules: dict | None = None) -> dict:
    rules = rules or load_settings()["routines"]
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
        "routine_rules": {**rules, "timezone": TIMEZONE},
        "routines": learn_routines(labels, events[events["sensor_type"].astype(str) == "presence"], rules),
    }


def main(out: Path = BASELINES_FILE) -> int:
    if not EVENTS_FILE.exists() or not LABELS_FILE.exists():
        print(f"Missing {EVENTS_FILE} or {LABELS_FILE}: run common/download_data.sh and python -m common.data",
              file=sys.stderr)
        return 1
    events = pd.read_parquet(EVENTS_FILE, columns=["ts", "day", "sensor_id", "sensor_type", "room"])
    events["ts"] = utc_ns(events["ts"])
    labels = pd.read_parquet(LABELS_FILE)
    data = learn(events, labels)
    out.write_text(json.dumps(data, indent=2) + "\n")
    for r in data["routines"]:
        w0, w1 = r["window_start_min"], r["window_end_min"]
        print(f"{r['id']:<22} support {r['support']:.2f} ({r['occurrences']}/{r['evaluable_days']}) "
              f"monitorable {r['monitorable_share']:.2f}{'  MONITORED' if r['monitored'] else '           '} window "
              f"{int(w0)//60:02d}:{int(w0)%60:02d}-{int(w1)//60:02d}:{int(w1)%60:02d} local\n    {r['monitored_reason']}")
    print(f"not detected {data['not_detected_s']} s, sleep caps {data['sleep_cap_s']}")
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
