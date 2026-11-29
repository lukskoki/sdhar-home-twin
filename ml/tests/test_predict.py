"""The twin's two ways of calling the model give the same estimates, in the documented shape."""
import numpy as np
import pandas as pd
import pytest

from common.schema import USERS
from ml.predict import ActivityModel, OnlinePredictor
from ml.schema import ACTIVITIES, UNKNOWN

KEYS = {"user", "minute", "activity", "model_activity", "confidence", "group", "top3", "status", "warnings",
        "model_version"}


@pytest.fixture(scope="module")
def model(model_dir):
    return ActivityModel.load(model_dir)


@pytest.mark.parametrize("start", ["2022-06-10 06:20", "2022-06-19 05:00"])   # the second: v1 has stopped
def test_live_equals_batch(model, events, start):
    t0 = pd.Timestamp(start, tz="UTC")
    minutes = pd.date_range(t0, periods=12, freq="1min")
    ev = events[(events["ts"] > t0 - pd.Timedelta(days=2)) & (events["ts"] <= minutes[-1])]
    batch = model.predict_frame(ev, minutes)

    live = OnlinePredictor(model)
    rows = iter(ev.itertuples(index=False))
    pending = next(rows)
    got = []
    for m in minutes:
        while pending is not None and pending.ts <= m:
            live.add_event(pending.ts, pending.sensor_id, pending.sensor_type, pending.room, pending.value,
                           pending.state)
            pending = next(rows, None)
        got += live.step(m)
    online = pd.DataFrame(got).sort_values(["user", "minute"], kind="stable").reset_index(drop=True)

    assert len(online) == len(batch) == len(USERS) * len(minutes)
    for col in ("user", "minute", "activity", "model_activity", "status"):
        assert online[col].tolist() == batch[col].tolist(), col
    assert np.allclose(online["confidence"], batch["confidence"], atol=1e-4)
    assert online["warnings"].tolist() == batch["warnings"].tolist()


def test_estimate_shape(model, events):
    m = pd.Timestamp("2022-06-10 06:31", tz="UTC")
    ev = events[(events["ts"] > m - pd.Timedelta(hours=6)) & (events["ts"] <= m)]
    out = model.predict_frame(ev, pd.DatetimeIndex([m]))
    assert set(out.columns) == KEYS and len(out) == len(USERS)
    for r in out.itertuples():
        assert r.activity in ACTIVITIES or r.activity == UNKNOWN
        assert r.model_activity in ACTIVITIES and 0 <= r.confidence <= 1
        assert r.status in ("ok", "low confidence", "no data") and isinstance(r.warnings, list)
        assert (r.activity == UNKNOWN) == (r.status != "ok")


def test_no_events_means_no_data(model):
    live = OnlinePredictor(model)
    out = live.step(pd.Timestamp("2022-06-10 06:31", tz="UTC"))
    assert {o["status"] for o in out} == {"no data"} and {o["activity"] for o in out} == {UNKNOWN}


def _feed_until(live, rows, pending, until):
    while pending is not None and pending.ts <= until:
        live.add_event(pending.ts, pending.sensor_id, pending.sensor_type, pending.room, pending.value, pending.state)
        pending = next(rows, None)
    return pending


@pytest.mark.parametrize("with_filter", [False, True])
def test_step_minutes_equals_step(model, events, with_filter):
    """Several minutes at once (a fast replay) give exactly what one step per minute gives."""
    m = model
    if with_filter:                     # the shipped model has the filter off; check the state hand-over too
        import copy
        m = copy.copy(model)
        k = len(ACTIVITIES)
        m.use_filter, m.prior, m.power = True, None, 1.0
        m.A = np.full((k, k), 0.1 / (k - 1)) + np.eye(k) * (0.9 - 0.1 / (k - 1))
        m.start = np.full(k, 1 / k)
    t0 = pd.Timestamp("2022-06-10 07:00", tz="UTC")
    minutes = pd.date_range(t0, periods=16, freq="1min")
    ev = events[(events["ts"] > t0 - pd.Timedelta(hours=5)) & (events["ts"] <= minutes[-1])]

    one = OnlinePredictor(m)
    rows = iter(ev.itertuples(index=False))
    pending = next(rows)
    a = []
    for t in minutes:
        pending = _feed_until(one, rows, pending, t)
        a += one.step(t)

    many = OnlinePredictor(m)
    rows = iter(ev.itertuples(index=False))
    pending = next(rows)
    b = []
    for chunk in (minutes[:1], minutes[1:6], minutes[6:7], minutes[7:]):
        pending = _feed_until(many, rows, pending, chunk[-1])
        b += many.step_minutes(chunk)

    assert [(e["user"], e["minute"]) for e in a] == [(e["user"], e["minute"]) for e in b]
    for x, y in zip(a, b):
        assert {k: v for k, v in x.items() if k != "confidence" and k != "top3"} == \
               {k: v for k, v in y.items() if k != "confidence" and k != "top3"}
        assert abs(x["confidence"] - y["confidence"]) < 1e-9
