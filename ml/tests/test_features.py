"""Online features (small rolling buffer, as the twin builds them) must equal offline features
(whole dataset, as the model was trained)."""
import numpy as np
import pandas as pd
import pytest

from common.schema import sensor_rooms
from ml.buffer import EventBuffer
from ml.features import LOOKBACK_MIN, build_features, feature_columns, feature_groups


@pytest.mark.parametrize("when", ["2022-06-10 06:31", "2022-06-12 21:07", "2022-06-15 13:45"])
def test_online_equals_offline(events, when):
    rooms = sensor_rooms()
    m = pd.Timestamp(when, tz="UTC")
    day = events[(events["ts"] > m - pd.Timedelta(days=1)) & (events["ts"] <= m + pd.Timedelta(hours=1))]
    offline = build_features(day, pd.date_range(m - pd.Timedelta(hours=2), m, freq="1min"), rooms)
    offline = offline[offline["minute"] == m].reset_index(drop=True)

    buf = EventBuffer(keep_minutes=LOOKBACK_MIN + 5)
    for row in day[day["ts"] <= m].itertuples(index=False):
        buf.add(row.ts, str(row.sensor_id), str(row.sensor_type), row.room, row.value, row.state)
        buf.trim(row.ts)
    online = build_features(buf.frame(), pd.DatetimeIndex([m]), rooms)

    cols = feature_columns(offline)
    a, b = offline[cols].to_numpy(float), online[cols].to_numpy(float)
    bad = [c for c, x, y in zip(cols, a.T, b.T) if not np.allclose(x, y, equal_nan=True)]
    assert not bad, f"features differ: {bad}"


def test_every_feature_has_a_group(events):
    m = pd.Timestamp("2022-06-10 06:31", tz="UTC")
    f = build_features(events[events["ts"] <= m].tail(20_000), pd.DatetimeIndex([m]), sensor_rooms())
    groups = feature_groups(feature_columns(f))
    assert sum(len(v) for v in groups.values()) == len(feature_columns(f))
