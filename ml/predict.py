"""Activity estimates for the digital twin, from the model in ml/model/ (made by python -m ml.train).

Both ways of calling it are causal: the estimate for a minute only uses events up to that minute,
so the twin can run it during a replay exactly as it would run in a real home.

    from ml.predict import ActivityModel, OnlinePredictor

    model = ActivityModel.load()

    # 1) live, during a replay: give it every event, ask once per simulated minute
    live = OnlinePredictor(model)
    live.add_event(ts, sensor_id, sensor_type, room, value, state)   # for every replayed event
    estimates = live.step(now)                                       # list, one dict per resident
    estimates = live.step_minutes(minutes)   # the same for several minutes at once (a fast replay)
    live.reset()                                                     # when the replay jumps

    # 2) batch: many minutes at once (same numbers as calling step every minute from minutes[0])
    table = model.predict_frame(events, minutes)

Events use the columns of data/clean/events.parquet (python -m common.data):
    ts           UTC timestamp
    sensor_id    ambient sensor id (c1..c8, m1..m8, v1..v11, p1, p2, th1, th2, l1, l2),
                 or the resident (user1, user2) for BLE and wristband readings
    sensor_type  contact, movement, vibration, power, temperature, humidity, illuminance,
                 presence (BLE room), bpm, steps
    room         the BLE room for presence events, else the sensor's room (may be empty)
    value        the reading (door 0 = open, power in W, bpm, step counter, ...)
    state        the raw state text (optional)

One estimate (a dict, or a row of the batch table):
    user, minute
    activity        what the twin shows: one of the 19 activities, or UNKNOWN
    model_activity  the model's best guess, also when `activity` is UNKNOWN
    confidence      probability of model_activity (after the HMM filter if the model uses it)
    group           coarser group of model_activity (FOOD, HYGIENE, LEISURE, ...)
    top3            the three most likely activities with their probabilities
    status          "ok", "low confidence" (activity is UNKNOWN) or "no data" (nothing arrived
                    for 30 min, activity is UNKNOWN)
    warnings        sentences about data that cannot be trusted (a silent source or sensor,
                    inputs outside the training range)
    model_version
"""
from __future__ import annotations

import json
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from common.schema import USERS, iso, sensor_rooms
from ml import hmm
from ml.buffer import EventBuffer
from ml.features import LOOKBACK_MIN, build_features
from ml.metrics import COARSE
from ml.schema import ACTIVITIES, MODEL_DIR, UNKNOWN
from ml.validation import (
    PERSONAL, RangeCheck, SilenceCheck, sensor_ages_many, source_ages, source_ages_many, staleness,
)

ACT = np.array(ACTIVITIES, dtype=object)
ONE_MIN = pd.Timedelta(minutes=1)


class ActivityModel:
    """The trained classifier plus everything the twin needs around it (see ml.train)."""

    def __init__(self, meta: dict, proba):
        self.meta = meta
        self._proba = proba
        self.features: list[str] = meta["features"]
        self.version: str = meta["version"]
        self.tau: float = meta["unknown_below"]
        h = meta["hmm"]
        self.use_filter: bool = bool(h.get("use"))
        if self.use_filter:
            self.A, self.start = np.array(h["A"]), np.array(h["start"])
            self.prior = None if h.get("model_prior") is None else np.array(h["model_prior"])
            self.power = float(h["power"])
        self.range = RangeCheck.from_dict(meta["range_check"])
        self.silence = SilenceCheck.from_dict(meta["silence"])
        self.rooms = sensor_rooms()

    @classmethod
    def load(cls, directory: Path | str = MODEL_DIR) -> "ActivityModel":
        directory = Path(directory)
        meta = json.loads((directory / "meta.json").read_text())
        if meta["kind"] == "lightgbm":
            import lightgbm as lgb
            booster = lgb.Booster(model_file=str(directory / meta["model_file"]))
            proba = booster.predict
        else:
            with open(directory / meta["model_file"], "rb") as fh:
                proba = pickle.load(fh).predict_proba
        return cls(meta, proba)

    # -- pieces shared by the live and the batch path ---------------------------------------
    def proba(self, feat: pd.DataFrame) -> np.ndarray:
        return np.asarray(self._proba(feat[self.features]))

    def filter_step(self, prev: np.ndarray | None, p: np.ndarray) -> np.ndarray:
        if not self.use_filter:
            return p
        return hmm.step(prev, p, self.A, self.start, self.prior, self.power)

    def range_warnings(self, feat: pd.DataFrame) -> list[list[str]]:
        flags = self.range.flags(feat)
        return [[f"inputs outside the training range: {', '.join(c for c, f in zip(flags.columns, row) if f)}"]
                if row.any() else [] for row in flags.to_numpy()]

    def estimate(self, user: str, minute: pd.Timestamp, p: np.ndarray, stale: bool, warnings: list[str]) -> dict:
        best = int(p.argmax())
        conf = float(p[best])
        top = np.argsort(p)[::-1][:3]
        if stale:
            status, activity = "no data", UNKNOWN
        elif conf < self.tau:
            status, activity = "low confidence", UNKNOWN
        else:
            status, activity = "ok", ACTIVITIES[best]
        return {"user": user, "minute": iso(minute), "activity": activity,
                "model_activity": ACTIVITIES[best], "confidence": round(conf, 4),
                "group": COARSE.get(ACTIVITIES[best], ACTIVITIES[best]),
                "top3": {ACTIVITIES[j]: round(float(p[j]), 4) for j in top}, "status": status,
                "warnings": warnings, "model_version": self.version}

    # -- batch --------------------------------------------------------------------------------
    def predict_frame(self, events: pd.DataFrame, minutes) -> pd.DataFrame:
        """Estimates for every resident and minute. `events` must start at least LOOKBACK_MIN
        (240) minutes before minutes[0]; the HMM filter starts fresh at minutes[0]."""
        return pd.DataFrame(self.estimates(events, minutes, state={}))

    def estimates(self, events: pd.DataFrame, minutes, state: dict) -> list[dict]:
        """The work behind predict_frame and OnlinePredictor.step_minutes. `state` holds each
        resident's last filtered probabilities as {user: (minute, p)}: the filter goes on from them
        when that minute is the one before, and the call leaves the newest ones in `state`.
        The estimates come resident by resident, each in minute order."""
        minutes = pd.DatetimeIndex(minutes)
        feat = build_features(events, minutes, self.rooms)
        feat = feat.sort_values(["user", "minute"], kind="stable").reset_index(drop=True)
        P = self.proba(feat)
        ages = source_ages_many(events, minutes, USERS)
        sensors = [s for s in self.silence.limit_min]
        sages = sensor_ages_many(events, minutes, sensors)
        per_minute = {}
        for i, m in enumerate(minutes):
            stale, ws = staleness(ages.iloc[i].to_dict(), USERS)
            if not stale:
                ws = ws + self.silence.warnings(sages.iloc[i].to_dict())
            per_minute[pd.Timestamp(m).value] = (stale, ws)
        rng = self.range_warnings(feat)
        out = []
        for i, (user, minute) in enumerate(zip(feat["user"], feat["minute"])):
            stale, ws = per_minute[pd.Timestamp(minute).value]
            prev = state.get(user)
            prev_p = prev[1] if prev is not None and prev[0] == minute - ONE_MIN and not stale else None
            p = P[i] if stale else self.filter_step(prev_p, P[i])
            if stale:
                state.pop(user, None)
            else:
                state[user] = (minute, p)
            out.append(self.estimate(user, minute, p, stale, own_warnings(ws, user) + rng[i]))
        return out


def own_warnings(warnings: list[str], user: str) -> list[str]:
    """The warnings that concern this resident: about the home, or about them (not the other one)."""
    others = tuple(f"{u}:" for u in USERS if u != user)
    return [w for w in warnings if not w.startswith(others)]


class OnlinePredictor:
    """Keeps the recent events and the HMM state of each resident between minutes."""

    def __init__(self, model: ActivityModel):
        self.model = model
        self.buffer = EventBuffer(keep_minutes=LOOKBACK_MIN + 5)
        self.reset()

    def reset(self) -> None:
        """Forget everything (call it when the replay jumps)."""
        self.buffer.clear()
        self.state: dict[str, tuple[pd.Timestamp, np.ndarray]] = {}

    def add_event(self, ts, sensor_id: str, sensor_type: str, room=None, value=None, state=None) -> None:
        self.buffer.add(pd.Timestamp(ts), str(sensor_id), str(sensor_type), room, value, state)

    def step(self, now) -> list[dict]:
        """Estimates for the minute that ends at `now` (rounded down to the minute)."""
        minute = pd.Timestamp(now).floor("min")
        if minute.tzinfo is None:
            minute = minute.tz_localize("UTC")
        ev = self.buffer.frame()
        ev = ev[ev["ts"] <= minute]
        feat = build_features(ev, pd.DatetimeIndex([minute]), self.model.rooms)
        P = self.model.proba(feat)
        stale, ws = staleness(source_ages(ev, minute, USERS), USERS)
        if not stale:
            amb = ev[~ev["sensor_type"].astype(str).isin(PERSONAL)]
            last = amb.groupby(amb["sensor_id"].astype(str))["ts"].max()
            ws = ws + self.model.silence.warnings(((minute - last) / ONE_MIN).to_dict())
        rng = self.model.range_warnings(feat)
        out = []
        for i, user in enumerate(feat["user"]):
            prev = self.state.get(user)
            prev_p = prev[1] if prev is not None and prev[0] == minute - ONE_MIN and not stale else None
            p = P[i] if stale else self.model.filter_step(prev_p, P[i])
            if stale:
                self.state.pop(user, None)
            else:
                self.state[user] = (minute, p)
            out.append(self.model.estimate(user, minute, p, stale, own_warnings(ws, user) + rng[i]))
        self.buffer.trim(minute)
        return out

    def step_minutes(self, minutes) -> list[dict]:
        """The same estimates as calling step for each of `minutes` in turn, computed together,
        which is much faster when a fast replay moves several minutes between two clock messages.
        Give every event up to minutes[-1] first. The estimates come in minute order."""
        minutes = pd.DatetimeIndex(minutes).floor("min")
        if minutes.tz is None:
            minutes = minutes.tz_localize("UTC")
        if len(minutes) == 0:
            return []
        ev = self.buffer.frame()
        ev = ev[ev["ts"] <= minutes[-1]]
        out = self.model.estimates(ev, minutes, self.state)
        self.buffer.trim(minutes[-1])
        return sorted(out, key=lambda e: e["minute"])
