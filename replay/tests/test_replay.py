"""The replay on its own: the days it plays, the true activity's gaps, and what a seek publishes.
The whole chain replay -> model service is tested in ml/tests/test_service.py."""
import json
import threading

import pandas as pd
import pytest

from common.bus import Topics, dumps
from common.schema import EVENTS_FILE, LABELS_FILE, USERS
from replay.replay import Replayer, load, parse_days, truth_changes


class FakeConn:
    """Stands in for the broker connection: keeps what was published, as JSON goes over the wire."""

    def __init__(self):
        self.sent = []
        self.connected = threading.Event()
        self.connected.set()

    def publish(self, topic, payload, retain=False):
        self.sent.append((topic, json.loads(dumps(payload)), retain))


@pytest.fixture(scope="module")
def days_50_51():
    if not (EVENTS_FILE.exists() and LABELS_FILE.exists()):
        pytest.skip("run python -m common.data first, or start the replay once")
    return load((50, 51))


def test_parse_days():
    assert parse_days("48-62") == (48, 62)
    assert parse_days(" 53 ") == (53, 53)
    for bad in ("0-5", "50-63", "62-48", "x"):
        with pytest.raises(ValueError):
            parse_days(bad)


def test_truth_changes_mark_gaps():
    lb = pd.DataFrame({"user": ["user1"] * 3,
                       "start": pd.to_datetime(["2022-06-10 07:00", "2022-06-10 07:30", "2022-06-10 09:00"], utc=True),
                       "end": pd.to_datetime(["2022-06-10 07:30", "2022-06-10 08:00", "2022-06-10 10:00"], utc=True),
                       "activity": ["EAT", "READ", "SLEEP"]})
    tc = truth_changes(lb)
    assert tc["activity"].tolist() == ["EAT", "READ", None, "SLEEP", None]
    assert tc["t"].dt.strftime("%H:%M").tolist() == ["07:00", "07:30", "08:00", "09:00", "10:00"]


def test_seek_publishes_the_clock_first(days_50_51):
    events, labels = days_50_51
    conn = FakeConn()
    r = Replayer(events, labels, conn, Topics("dte"), speed=60, days=(50, 51))
    conn.sent.clear()
    r.seek_day(51)
    topic, payload, retain = conn.sent[0]
    assert topic == "dte/replay/clock" and retain and payload["day"] == 51 and payload["sim_ts"].endswith("T00:00:00.000000Z")
    # then what each resident is doing at that moment (a label from the evening before), retained
    truth = {t: p for t, p, _ in conn.sent[1:]}
    assert set(truth) == {f"dte/residents/{u}/true_activity" for u in USERS}
    assert all(p["activity"] and pd.Timestamp(p["ts"]) < pd.Timestamp(payload["sim_ts"]) for p in truth.values())
    assert all(ret for _, _, ret in conn.sent)


def test_events_go_out_in_order_before_the_clock(days_50_51):
    events, labels = days_50_51
    conn = FakeConn()
    r = Replayer(events, labels, conn, Topics("home"), speed=60, days=(50, 51))
    t0 = pd.Timestamp("2022-06-11 07:00", tz="UTC")
    r.seek(t0.value)
    conn.sent.clear()
    r.advance_to((t0 + pd.Timedelta(minutes=30)).value)
    r.publish_clock()
    times = [pd.Timestamp(p["ts"]) for t, p, _ in conn.sent
             if "/sensors/" in t or t.endswith(("/location", "/bpm", "/steps"))]
    want = events[(events["ts"] >= t0) & (events["ts"] <= t0 + pd.Timedelta(minutes=30))]
    assert len(times) == len(want) > 0 and times == sorted(times)
    topic, clock, _ = conn.sent[-1]
    assert topic == "home/replay/clock" and all(t <= pd.Timestamp(clock["sim_ts"]) for t in times)
