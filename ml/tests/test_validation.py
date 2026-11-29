import numpy as np
import pandas as pd

from ml.validation import (
    STALE_ALL_MIN, ConfidenceGate, RangeCheck, SilenceCheck, psi, sensor_ages_many, staleness, warning_kind,
)


def test_gate_threshold_where_correct_becomes_likely():
    rng = np.random.default_rng(0)
    conf = rng.random(5000)
    correct = rng.random(5000) < conf                         # P(correct) = confidence
    gate = ConfidenceGate().fit(conf, correct)
    assert 0.4 < gate.tau < 0.6
    assert gate.unknown(np.array([0.1, 0.9])).tolist() == [True, False]


def test_range_check_flags_outside_training():
    X = pd.DataFrame({"a": np.arange(1000.0)})
    rc = RangeCheck(["a"]).fit(X)
    assert rc.flags(pd.DataFrame({"a": [-50.0, 500.0, 5000.0, np.nan]}))["a"].tolist() == [True, False, True, False]
    assert RangeCheck.from_dict(rc.to_dict()).flags(pd.DataFrame({"a": [5000.0]}))["a"].item()


def ages(any_=1.0, ambient=1.0, ble=1.0, band=1.0):
    return {"any": any_, "ambient": ambient, "ble_user1": ble, "band_user1": band}


def test_staleness():
    assert staleness(ages(any_=STALE_ALL_MIN), ["user1"])[0]
    stale, w = staleness(ages(ble=12, band=1), ["user1"])
    assert not stale and [warning_kind(x) for x in w] == ["no BLE fix"]
    assert staleness(ages(band=45, ble=0.5), ["user1"])[1][0].startswith("user1: wristband silent")


def test_silence_check_ignores_whole_home_outages():
    t0 = pd.Timestamp("2022-05-01", tz="UTC")
    p_ts = [t0 + pd.Timedelta(minutes=5 * i) for i in range(12 * 48)]          # plug reports every 5 min
    p_ts = [t for t in p_ts if not (t0 + pd.Timedelta(hours=20) < t < t0 + pd.Timedelta(hours=26))]  # outage
    m_ts = [t0 + pd.Timedelta(hours=h) for h in (0, 1, 2, 19, 27, 28)]       # motion; 17 h gap, 8 h over the outage
    ev = pd.DataFrame({"ts": p_ts + m_ts, "sensor_id": ["p1"] * len(p_ts) + ["m6"] * len(m_ts),
                       "sensor_type": ["power"] * len(p_ts) + ["movement"] * len(m_ts)})
    sc = SilenceCheck().fit(ev)
    assert abs(sc.longest_min["m6"] - 17 * 60) < 1            # the 8 h silence over the outage does not count
    assert [warning_kind(w) for w in sc.warnings({"m6": 30 * 60, "p1": 1})] == ["sensor m6 silent"]
    assert sc.warnings({"m6": 60, "p1": 1}) == []
    a = sensor_ages_many(ev, pd.DatetimeIndex([t0 + pd.Timedelta(hours=3)]), ["m6"])
    assert abs(a["m6"].item() - 60) < 1e-6


def test_psi_zero_for_same_distribution_and_large_for_shift():
    rng = np.random.default_rng(1)
    e = rng.normal(size=5000)
    assert psi(e, rng.normal(size=5000)) < 0.02
    assert psi(e, rng.normal(3, 1, size=5000)) > 1
