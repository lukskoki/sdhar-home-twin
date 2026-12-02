"""The monitorability rule of backend.baselines (decided on days 1-40): a routine whose labelled
activity is usually shorter than the seen rule is not monitored."""
import pandas as pd

from backend.baselines import monitorability, occurrence_minutes

BIN = 60
CLUSTER = (5, 1)          # 05:00-06:00 local


def labels(spans):
    """EAT labels at local 05:56 on consecutive days, each lasting the given seconds."""
    rows = []
    for day, seconds in enumerate(spans):
        start = pd.Timestamp(f"2023-05-{day + 1:02d} 05:56:20", tz="Europe/Madrid").tz_convert("UTC")
        rows.append({"user": "user1", "activity": "EAT", "start": start, "end": start + pd.Timedelta(seconds=seconds)})
    return pd.DataFrame(rows)


def test_minutes_are_counted_on_the_minute_grid_per_cycle():
    # 3 min 40 s from 05:56:20 covers 05:57, 05:58, 05:59 -> 3 grid minutes
    m = occurrence_minutes(labels([220, 600]), CLUSTER, BIN)
    assert list(m) == [3, 10]


def test_two_labels_of_one_morning_join():
    lb = labels([120])
    second = lb.iloc[0].copy()
    # 05:56:20-05:58:20 (05:57, 05:58), then from 05:58:50 for 4 min (05:59-06:02): one meal, 6 minutes
    second["start"], second["end"] = second["end"] + pd.Timedelta(seconds=30), second["end"] + pd.Timedelta(seconds=270)
    m = occurrence_minutes(pd.concat([lb, second.to_frame().T]).astype({"start": lb["start"].dtype,
                                                                       "end": lb["end"].dtype}), CLUSTER, BIN)
    assert list(m) == [2 + 4]


def test_a_routine_usually_too_short_is_not_monitorable():
    share, ok, why = monitorability(occurrence_minutes(labels([200, 220, 230, 400, 210]), CLUSTER, BIN), 5, "EAT", 0.5)
    assert share == 0.2 and not ok
    assert why.startswith("too short to confirm") and "median 3 min" in why


def test_a_routine_mostly_long_enough_is_monitorable():
    share, ok, why = monitorability(occurrence_minutes(labels([1800, 2400, 200]), CLUSTER, BIN), 5, "EAT", 0.5)
    assert round(share, 3) == 0.667 and ok
    assert why.startswith("long enough to confirm")


def test_the_shipped_baselines_record_monitorability():
    import json
    from backend.twin.limits import BASELINES_FILE
    for r in json.loads(BASELINES_FILE.read_text())["routines"]:
        assert 0 <= r["monitorable_share"] <= 1 and r["monitored_reason"]
        assert r["monitored"] == r["monitored_reason"].startswith("monitored:")
