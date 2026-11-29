"""Checks that let the twin say when its activity estimate should not be trusted (lecture 6,
"Reporting invalid conditions"), and drift measures.

  ConfidenceGate  low confidence -> UNKNOWN instead of a wrong known activity
  RangeCheck      an input outside the range seen in training (extrapolation)
  staleness       data stopped arriving (obsolete state), or one source went silent
  SilenceCheck    one ambient sensor silent far longer than it ever was in training (dead battery,
                  lost radio link) while the rest of the home keeps reporting
  psi             how far a feature's distribution on a day is from training, P(X) drift

Warnings are short sentences for the twin's user; `warning_kind` groups them for counting.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression

# Measured on the training days (ml.compare writes the numbers): between two events of any sensor
# the 99.9th percentile gap is 3.5 min, and a gap over 30 min happened only 5 times in 40 days.
STALE_ALL_MIN = 30        # no event from any sensor for this long: the whole state is obsolete
STALE_AMBIENT_MIN = 30    # no ambient event for this long while other sources still report
BLE_SILENT_MIN = 10       # a resident's BLE has no fix while their wristband still reports
BAND_SILENT_MIN = 30      # a resident's wristband is silent while BLE places them in a room
BAND_ALIVE_MIN = 5
BLE_ALIVE_MIN = 2
SILENCE_MARGIN = 1.5      # a sensor is "silent" after 1.5x its longest silence in training
PERSONAL = ("presence", "bpm", "steps")


class ConfidenceGate:
    """UNKNOWN when the top probability is below tau. tau is where predictions on the validation
    days start being right more often than wrong (isotonic fit of correct ~ confidence)."""

    def fit(self, confidence: np.ndarray, correct: np.ndarray) -> "ConfidenceGate":
        iso = IsotonicRegression(out_of_bounds="clip", increasing=True).fit(confidence, correct.astype(float))
        grid = np.linspace(0, 1, 1001)
        ok = grid[iso.predict(grid) >= 0.5]
        self.tau = float(ok.min()) if len(ok) else 0.0
        self.curve = pd.DataFrame({"confidence": grid[::50], "p_correct": iso.predict(grid[::50]).round(3)})
        return self

    def unknown(self, confidence: np.ndarray) -> np.ndarray:
        return confidence < self.tau


def gate_report(confidence: np.ndarray, correct: np.ndarray, flagged: np.ndarray) -> dict:
    return {
        "flagged_share": round(float(flagged.mean()), 4),
        "accuracy_all": round(float(correct.mean()), 4),
        "accuracy_not_flagged": round(float(correct[~flagged].mean()), 4) if (~flagged).any() else None,
        "accuracy_flagged": round(float(correct[flagged].mean()), 4) if flagged.any() else None,
        "errors_caught": round(float(flagged[~correct].mean()), 4) if (~correct).any() else None,
    }


class RangeCheck:
    """Flags inputs outside the 0.1-99.9 percentile range of the training days."""

    def __init__(self, cols: list[str], q: float = 0.001):
        self.cols, self.q = cols, q

    def fit(self, X: pd.DataFrame) -> "RangeCheck":
        self.lo = X[self.cols].quantile(self.q)
        self.hi = X[self.cols].quantile(1 - self.q)
        return self

    def flags(self, X: pd.DataFrame) -> pd.DataFrame:
        v = X[self.cols]
        return (v.lt(self.lo) | v.gt(self.hi)) & v.notna()

    def to_dict(self) -> dict:
        return {c: [float(self.lo[c]), float(self.hi[c])] for c in self.cols}

    @classmethod
    def from_dict(cls, d: dict) -> "RangeCheck":
        rc = cls(list(d))
        rc.lo = pd.Series({c: v[0] for c, v in d.items()})
        rc.hi = pd.Series({c: v[1] for c, v in d.items()})
        return rc


def source_ages(events: pd.DataFrame, now: pd.Timestamp, users: list[str]) -> dict[str, float]:
    """Minutes since the last event of each source, at time `now` (events up to now)."""
    ev = events[events["ts"] <= now]
    t, sid = ev["sensor_type"].astype(str), ev["sensor_id"].astype(str)

    def age(mask) -> float:
        ts = ev.loc[mask, "ts"]
        return float((now - ts.max()) / pd.Timedelta(minutes=1)) if len(ts) else float("inf")

    out = {"any": age(np.ones(len(ev), bool)),
           "ambient": age(~t.isin(["presence", "bpm", "steps"]).to_numpy())}
    for u in users:
        out[f"ble_{u}"] = age(((t == "presence") & (sid == u)).to_numpy())
        out[f"band_{u}"] = age(((t.isin(["bpm", "steps"])) & (sid == u)).to_numpy())
    return out


def staleness(ages: dict[str, float], users: list[str]) -> tuple[bool, list[str]]:
    """(whole state obsolete?, warnings about single sources), from source_ages."""
    warnings = []
    stale = ages["any"] >= STALE_ALL_MIN
    if not stale and ages["ambient"] >= STALE_AMBIENT_MIN:
        warnings.append(f"no ambient sensor event for {ages['ambient']:.0f} min")
    for u in users:
        if ages[f"ble_{u}"] >= BLE_SILENT_MIN and ages[f"band_{u}"] < BAND_ALIVE_MIN:
            warnings.append(f"{u}: no BLE fix for {ages[f'ble_{u}']:.0f} min while the wristband reports")
        if ages[f"band_{u}"] >= BAND_SILENT_MIN and ages[f"ble_{u}"] < BLE_ALIVE_MIN:
            warnings.append(f"{u}: wristband silent for {ages[f'band_{u}']:.0f} min while BLE sees them")
    return bool(stale), warnings


def psi(expected: np.ndarray, actual: np.ndarray, bins: int = 10) -> float:
    """Population stability index of `actual` against `expected` (training) values.
    Bins are training quantiles; values with few distinct levels (counts, flags) use each level."""
    e, a = expected[~np.isnan(expected)], actual[~np.isnan(actual)]
    if len(e) == 0 or len(a) == 0:
        return float("nan")
    levels = np.unique(e)
    if len(levels) <= bins:
        edges = np.r_[-np.inf, (levels[1:] + levels[:-1]) / 2, np.inf]
    else:
        edges = np.unique(np.r_[-np.inf, np.quantile(e, np.linspace(0, 1, bins + 1)[1:-1]), np.inf])
    pe = np.histogram(e, edges)[0] / len(e)
    pa = np.histogram(a, edges)[0] / len(a)
    pe, pa = np.maximum(pe, 1e-4), np.maximum(pa, 1e-4)
    return float(np.sum((pa - pe) * np.log(pa / pe)))


def source_ages_many(events: pd.DataFrame, minutes: pd.DatetimeIndex, users: list[str]) -> pd.DataFrame:
    """source_ages for many minutes at once (offline evaluation)."""
    t, sid = events["sensor_type"].astype(str), events["sensor_id"].astype(str)
    masks = {"any": np.ones(len(events), bool), "ambient": ~t.isin(["presence", "bpm", "steps"]).to_numpy()}
    for u in users:
        masks[f"ble_{u}"] = ((t == "presence") & (sid == u)).to_numpy()
        masks[f"band_{u}"] = (t.isin(["bpm", "steps"]) & (sid == u)).to_numpy()
    now = _ns(minutes)
    out = {}
    for k, m in masks.items():
        ts = _ts_ns(events.loc[m, "ts"])
        if len(ts) == 0:                               # this source never reported
            out[k] = np.full(len(now), np.inf)
            continue
        i = np.searchsorted(ts, now, side="right") - 1
        out[k] = np.where(i >= 0, (now - ts[np.maximum(i, 0)]) / 60e9, np.inf)
    return pd.DataFrame(out, index=minutes)


class PSIReference:
    """Training distributions of many features, to score a day's P(X) drift quickly."""

    def __init__(self, bins: int = 10):
        self.bins = bins

    def fit(self, X: pd.DataFrame) -> "PSIReference":
        self.ref = {}
        for c in X.columns:
            e = X[c].to_numpy(float)
            e = e[~np.isnan(e)]
            if len(e) == 0:
                continue
            levels = np.unique(e)
            if len(levels) <= self.bins:
                edges = np.r_[-np.inf, (levels[1:] + levels[:-1]) / 2, np.inf]
            else:
                edges = np.unique(np.r_[-np.inf, np.quantile(e, np.linspace(0, 1, self.bins + 1)[1:-1]), np.inf])
            self.ref[c] = (edges, np.maximum(np.histogram(e, edges)[0] / len(e), 1e-4))
        return self

    def score(self, X: pd.DataFrame) -> pd.Series:
        out = {}
        for c, (edges, pe) in self.ref.items():
            a = X[c].to_numpy(float)
            a = a[~np.isnan(a)]
            if len(a) == 0:
                out[c] = np.nan
                continue
            pa = np.maximum(np.histogram(a, edges)[0] / len(a), 1e-4)
            out[c] = float(np.sum((pa - pe) * np.log(pa / pe)))
        return pd.Series(out)


def _ns(t) -> np.ndarray:
    """Timestamps (tz-aware or naive UTC) as int64 nanoseconds."""
    t = pd.DatetimeIndex(t)
    if t.tz is not None:
        t = t.tz_convert("UTC").tz_localize(None)
    return t.as_unit("ns").asi8


def _ts_ns(ts: pd.Series) -> np.ndarray:
    return np.sort(_ns(ts))


class SilenceCheck:
    """Per ambient sensor: the longest silence seen on the training days, not counting silences that
    contain a whole-home outage (no event from any ambient sensor for STALE_ALL_MIN). A sensor that is
    silent for SILENCE_MARGIN times longer than that while the home reports is probably broken."""

    def fit(self, events: pd.DataFrame) -> "SilenceCheck":
        amb = events[~events["sensor_type"].astype(str).isin(PERSONAL)]
        allt = _ts_ns(amb["ts"])
        gap = np.diff(allt)
        big = gap >= STALE_ALL_MIN * 60e9
        out_start, out_end = allt[:-1][big], allt[1:][big]
        self.longest_min = {}
        for sid, ts in amb.groupby(amb["sensor_id"].astype(str), observed=True)["ts"]:
            t = _ts_ns(ts)
            if len(t) < 2:
                continue
            a, b = t[:-1], t[1:]
            j = np.searchsorted(out_start, a, side="left")          # first outage starting after a
            inside = (j < len(out_start)) & (out_end[np.minimum(j, len(out_end) - 1)] <= b)
            live = (b - a)[~inside] if (~inside).any() else (b - a)
            self.longest_min[sid] = float(live.max() / 60e9)
        return self

    @property
    def limit_min(self) -> dict[str, float]:
        return {s: max(60.0, SILENCE_MARGIN * v) for s, v in self.longest_min.items()}

    def warnings(self, ages: dict[str, float]) -> list[str]:
        """ages: minutes since each sensor's last event."""
        out = []
        for sid, lim in self.limit_min.items():
            age = ages.get(sid, float("inf"))
            if age >= lim and np.isfinite(age):
                out.append(f"sensor {sid} silent for {age / 60:.0f} h "
                           f"(in training at most {self.longest_min[sid] / 60:.1f} h while the home reported)")
        return out

    def to_dict(self) -> dict:
        return {"margin": SILENCE_MARGIN, "longest_silence_min": {k: round(v, 1) for k, v in self.longest_min.items()}}

    @classmethod
    def from_dict(cls, d: dict) -> "SilenceCheck":
        sc = cls()
        sc.longest_min = dict(d["longest_silence_min"])
        return sc


def sensor_ages_many(events: pd.DataFrame, minutes: pd.DatetimeIndex, sensor_ids: list[str]) -> pd.DataFrame:
    """Minutes since each ambient sensor's last event, at many minutes (offline evaluation)."""
    now = _ns(minutes)
    sid = events["sensor_id"].astype(str)
    out = {}
    for s in sensor_ids:
        t = _ts_ns(events.loc[(sid == s).to_numpy(), "ts"])
        i = np.searchsorted(t, now, side="right") - 1
        out[s] = np.where(i >= 0, (now - t[np.maximum(i, 0)]) / 60e9, np.inf) if len(t) else np.full(len(now), np.inf)
    return pd.DataFrame(out, index=minutes)


def warning_kind(msg: str) -> str:
    """'user1: wristband silent for 45 min ...' -> 'wristband silent'; 'sensor m6 silent for 13 h' -> 'sensor m6 silent'."""
    return msg.split(": ")[-1].split(" for ")[0].strip()
