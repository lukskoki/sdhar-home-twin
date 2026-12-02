"""One recorded day through transition(): fast enough for a 3600x replay (a day in 24 s), and the
rules give sensible results on real data. Skips without the cleaned dataset (python -m common.data)."""
from __future__ import annotations

import time
from datetime import timedelta

import pytest

from common.bus import Topics, event_message
from common.schema import EVENTS_FILE
from backend.twin.messages import parse
from backend.twin.transition import transition

DAY = 10


@pytest.fixture(scope="module")
def day_messages():
    if not EVENTS_FILE.exists():
        pytest.skip("run python -m common.data first")
    import pandas as pd
    ev = pd.read_parquet(EVENTS_FILE, filters=[("day", "==", DAY)])
    if ev.empty:                                 # e.g. only the replay's days 48-62 are on this machine
        pytest.skip(f"day {DAY} is not in {EVENTS_FILE}")
    topics, msgs = Topics(), []
    start = ev["ts"].min().floor("D")
    next_clock = start
    for row in ev.itertuples(index=False):
        while next_clock <= row.ts:            # a clock every 30 simulated s, as the replay at 60x
            msgs.append(parse(topics.clock, {"sim_ts": next_clock.isoformat().replace("+00:00", "Z"), "speed": 60}))
            next_clock += pd.Timedelta(seconds=30)
        topic, payload = event_message(topics, row.ts, row.sensor_id, row.sensor_type, row.room, row.value, row.state)
        msgs.append(parse(topic, payload, topics))
    return msgs


def test_a_day_runs_well_under_real_time_at_3600x(empty, day_messages):
    state, t0 = empty, time.perf_counter()
    for m in day_messages:
        state = transition(state, m)
    took = time.perf_counter() - t0
    rate = len(day_messages) / took
    print(f"\n{len(day_messages):,} messages in {took:.1f} s: {rate:,.0f} per s")
    assert took < 24, "a day at 3600x is 24 s of real time"
    assert state.run_id == 1
    assert state.now - state.run_start > timedelta(hours=23)
