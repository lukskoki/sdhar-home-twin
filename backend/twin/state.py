"""The representation model: what the twin knows about the home, as plain dataclasses.

    Home ─┬─ sensors:   Sensor   (33 ambient sensors of common/sensors.yaml: last value, stale)
          ├─ residents: Resident (BLE room, "not detected", the model's estimate, the wristband)
          └─ house_gap, ambient_outage: the two home-wide causes of missing data

Every value carries a provenance (ported from the old shadow, dte-sdhar-shadow shadow/state.py):
- observed:  it came from a message (a sensor event, a BLE row, a wristband reading);
- estimated: inferred, not measured: the activity model's estimate, or "likely_out" read from a
             BLE silence that began in the hallway (the hall rule). "away" is only ever what BLE
             itself reports, so it is always observed;
- unknown:   no message yet in this run, or the twin can no longer vouch for it (gap, stale).
When a value becomes unknown its old value stays in `last_known`, for display only; no rule reads it.

Time: the state has no wall clock. `now` is the simulated time of the newest message. `run_id`
counts the runs: a new run starts with the first clock message and at every seek or loop.

Value, Gap, Estimate, Band and LedgerRow are immutable; Sensor, Resident and Home are copied
before transition() changes them (copy-on-write), so an old state is never modified.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from common.schema import ROOMS, USERS, sensors as sensor_table
from backend.twin.limits import Limits

OBSERVED = "observed"
ESTIMATED = "estimated"
UNKNOWN = "unknown"

AWAY = "away"                      # a BLE location: the tag reports not home (always observed)
INDOOR_ROOMS = tuple(ROOMS)

# a resident's BLE detection
NEVER_SEEN = "never_seen"          # no BLE row since the run started
DETECTED = "detected"
NOT_DETECTED = "not_detected"      # no BLE row for at least limits.not_detected_s

# how a "not detected" interval is read (the hall rule)
LIKELY_OUT = "likely_out"              # last BLE room was the hallway or away (or none was seen)
LAST_SEEN_INSIDE = "last_seen_inside"  # last seen in another room: maybe asleep with a silent band
BLE_LOST = "ble_lost"                  # last seen inside, silent for longer than the longest training sleep

# kinds of gaps (health intervals)
HOUSE_GAP = "house_gap"            # nothing from any source (the model's "no data")
AMBIENT_OUTAGE = "ambient_outage"  # no ambient sensor event while BLE or a wristband still report
SENSOR_STALE = "sensor_stale"      # one sensor silent longer than its limit
NOT_DETECTED_GAP = "not_detected"

ONE_MIN = timedelta(minutes=1)


@dataclass(frozen=True)
class Value:
    value: object = None
    provenance: str = UNKNOWN
    ts: datetime | None = None


@dataclass(frozen=True)
class Gap:
    """A data gap. end is None while it is open. detected_at = when the twin noticed it."""
    kind: str
    start: datetime
    detected_at: datetime
    end: datetime | None = None
    user: str | None = None
    sensor: str | None = None
    reading: str | None = None       # not_detected only: likely_out | last_seen_inside | ble_lost
    last_room: str | None = None     # not_detected only: the last BLE room before the silence


@dataclass(frozen=True)
class Estimate:
    """The activity model's estimate for one minute, as the twin keeps it: never observed.
    provenance is estimated when the model's status is ok, unknown otherwise (reason = why)."""
    minute: datetime | None = None
    activity: str | None = None          # what to show: one of the 19, or UNKNOWN
    model_activity: str | None = None    # the model's best guess, also under UNKNOWN
    confidence: float | None = None
    group: str | None = None
    top3: tuple = ()                     # ((activity, probability), ...)
    status: str | None = None            # ok | low confidence | no data
    warnings: tuple = ()                 # the model's own sentences, shown verbatim
    model_version: str | None = None
    provenance: str = UNKNOWN
    reason: str | None = None            # why unknown: the model's status, or "house gap"


@dataclass(frozen=True)
class Band:
    """A resident's wristband. minute_* collect the readings of the minute being recorded."""
    last_ts: datetime | None = None
    bpm: Value = Value()
    steps_counter: float | None = None   # the band's daily count (it resets at local midnight)
    steps_ts: datetime | None = None     # when that count arrived
    minute_steps: float = 0.0            # steps placed in this minute (see transition.apply_band)
    minute_counter: float | None = None  # the newest count that arrived in this minute
    minute_bpm_sum: float = 0.0
    minute_bpm_n: int = 0


@dataclass(frozen=True)
class LedgerRow:
    """One resident in one simulated minute, as the twin saw it at the end of that minute. The
    model's estimate for the minute is added by the store when it arrives (it comes later)."""
    run_id: int
    minute: datetime
    user: str
    room: str | None
    room_provenance: str
    detection: str
    reading: str | None
    house_gap: bool
    ambient_outage: bool
    band_alive: bool
    steps: float | None              # steps placed in this minute (None: band silent)
    bpm: float | None
    steps_counter: float | None = None   # the band's daily count, if a reading arrived in this minute
    settled_room: str | None = None  # the BLE room debounced (limits.room_debounce_s), for visit counts


@dataclass(frozen=True)
class Occurrence:
    """One day's window of a monitored routine (alerts.py). span = start -> deadline (window end +
    grace). status: open -> seen | suppressed | raised; a raised one stays watched until watch_until
    for "seen later"."""
    routine_id: str
    user: str
    activity: str
    level: str                      # alert (EAT) | notice (TAKE MEDS: "dose not confirmed", never "missed dose")
    seen_min: int
    start: datetime
    end: datetime
    deadline: datetime
    watch_until: datetime
    seen: int = 0                   # minutes the model showed the activity (status ok) in the span
    later: int = 0                  # ... after the deadline (raised ones only)
    ok_minutes: frozenset = frozenset()   # minutes of the span with an estimate of status ok
    est_minutes: frozenset = frozenset()  # minutes of the span with any estimate (ok or not)
    stale_sensors: tuple = ()       # relevant sensors stale at some moment of the span
    visited_rooms: tuple = ()       # rooms the resident was observed in (BLE) during the span
    status: str = "open"
    confidence: str | None = None   # normal | low
    reasons: tuple = ()
    evaluated_at: datetime | None = None
    seen_later_at: datetime | None = None


@dataclass(frozen=True)
class Alert:
    """Something for a person to look at. No actuation: the twin only tells."""
    id: str
    kind: str                       # meal_not_confirmed | medication_not_confirmed | not_detected_long |
                                    # sensor_stale | house_gap | ambient_outage
    level: str                      # alert | notice
    severity: str                   # critical | serious | warning (the dashboard's status colour)
    title: str
    text: str
    raised_at: datetime
    run_id: int
    confidence: str = "normal"      # normal | low
    reasons: tuple = ()
    user: str | None = None
    sensor: str | None = None
    activity: str | None = None
    since: datetime | None = None   # the gap's start, or the routine window's start
    deadline: datetime | None = None
    status: str = "active"          # active | resolved | expired (not seen later) | closed (seek or loop)
    resolved_at: datetime | None = None
    resolution: str | None = None


@dataclass(frozen=True)
class Outputs:
    """What the last message changed, for the store, the MQTT side and the dashboard."""
    new_run: bool = False
    closed_minutes: tuple = ()      # LedgerRow
    opened: tuple = ()              # Gap
    ended: tuple = ()               # Gap (with end)
    estimates: tuple = ()           # (user, Estimate) for every estimate of this run, also late ones
    alerts: tuple = ()              # Alert raised, resolved or closed now
    occurrences: tuple = ()         # Occurrence judged now, or seen later


@dataclass
class Sensor:
    id: str
    type: str                        # contact | movement | vibration | power | temphum | illuminance
    room: str
    object: str | None
    stale_limit_s: float
    values: dict = field(default_factory=dict)       # event type -> Value
    last_known: dict = field(default_factory=dict)   # event type -> Value (display only)
    last_seen: datetime | None = None
    stale: Gap | None = None                         # the open stale interval


@dataclass
class Resident:
    user: str
    location: Value = Value()               # a room or "away" (observed, BLE), "likely_out" (estimated, hall rule) or unknown
    last_known_room: Value = Value()        # the last observed BLE location (display only)
    last_ble_ts: datetime | None = None
    first_ble_ts: datetime | None = None
    last_room: str | None = None            # the last BLE location, for the hall rule
    not_detected: Gap | None = None
    estimate: Estimate = Estimate()
    last_known_estimate: Estimate | None = None
    band: Band = Band()
    # The BLE room debounced: a new room (or away) becomes the settled one only once BLE has placed the
    # resident there for limits.room_debounce_s without a break, so a 30-second flicker into the
    # bathroom is not a visit. Only observed BLE rooms take part; a silence changes nothing.
    settled_room: str | None = None
    candidate_room: str | None = None
    candidate_since: datetime | None = None

    @property
    def detection(self) -> str:
        if self.first_ble_ts is None:
            return NEVER_SEEN
        return NOT_DETECTED if self.not_detected is not None else DETECTED

    def last_observed_ts(self) -> datetime | None:
        """The newest message about this resident (BLE or wristband)."""
        ts = [t for t in (self.last_ble_ts, self.band.last_ts) if t is not None]
        return max(ts) if ts else None


@dataclass
class Home:
    limits: Limits
    sensors: dict = field(default_factory=dict)       # id -> Sensor
    residents: dict = field(default_factory=dict)     # user -> Resident
    run_id: int = 0
    run_start: datetime | None = None
    now: datetime | None = None
    clock: dict = field(default_factory=dict)         # speed, paused, day of the newest clock message
    last_any_ts: datetime | None = None
    last_ambient_ts: datetime | None = None
    house_gap: Gap | None = None
    ambient_outage: Gap | None = None
    last_outage_end: datetime | None = None           # end of the latest house gap or ambient outage
    occurrences: tuple = ()                           # open ones, and raised ones still watched
    last_opened: dict = field(default_factory=dict)   # routine id -> start of the last occurrence opened
    alerts: dict = field(default_factory=dict)        # id -> active Alert
    recent_gaps: tuple = ()                           # gaps ended in the last 2 days (unobserved stretches)
    horizon: dict = field(default_factory=dict)       # user -> newest minute with a model estimate
    outputs: Outputs = Outputs()

    def stale_sensors(self) -> list[Sensor]:
        return [s for s in self.sensors.values() if s.stale is not None]


def event_types(sensor_type: str) -> list[str]:
    """The sensor_type values a sensor sends on the bus (a temphum sensor sends two)."""
    return ["temperature", "humidity"] if sensor_type == "temphum" else [sensor_type]


def initial_state(limits: Limits, run_id: int = 0, run_start: datetime | None = None) -> Home:
    """Every sensor of common/sensors.yaml and both residents, everything unknown."""
    sensors = {}
    for sid, s in sensor_table().items():
        if sid not in limits.stale_s:
            raise ValueError(f"no stale limit for sensor {sid} in ml/model/meta.json")
        sensors[sid] = Sensor(id=sid, type=s["type"], room=s.get("room", "unknown"), object=s.get("object"),
                              stale_limit_s=limits.stale_s[sid],
                              values={t: Value() for t in event_types(s["type"])})
    residents = {u: Resident(u) for u in USERS}
    return Home(limits=limits, sensors=sensors, residents=residents, run_id=run_id,
                run_start=run_start, now=run_start)


def floor_minute(t: datetime) -> datetime:
    return t.replace(second=0, microsecond=0)
