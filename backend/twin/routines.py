"""The usual windows of meals and medication, learned from days 1-40 by `python -m backend.baselines`
(backend/config/baselines.json). Static: the transition only reads them."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from common.schema import TIMEZONE

LOCAL = ZoneInfo(TIMEZONE)


@dataclass(frozen=True)
class Routine:
    id: str
    user: str
    activity: str
    window_start_min: float          # local minute of the day
    width_min: float
    seen_min_minutes: int
    monitored: bool
    support: float
    relevant_rooms: tuple = ()
    relevant_sensors: tuple = ()
    evidence: str = ""

    def start_on(self, local_day: datetime) -> datetime:
        """The window start on a local day (UTC)."""
        midnight = datetime(local_day.year, local_day.month, local_day.day, tzinfo=LOCAL)
        return (midnight + timedelta(minutes=self.window_start_min)).astimezone(timezone.utc)

    def latest_start(self, now: datetime) -> datetime:
        """The newest window start at or before `now`."""
        local = now.astimezone(LOCAL)
        start = self.start_on(local)
        return start if start <= now else self.start_on(local - timedelta(days=1))

    def next_start_after(self, t: datetime) -> datetime:
        local = t.astimezone(LOCAL)
        for d in range(0, 3):
            s = self.start_on(local + timedelta(days=d))
            if s > t:
                return s
        raise AssertionError("unreachable")


def from_dicts(rows: list[dict]) -> tuple[Routine, ...]:
    return tuple(Routine(id=r["id"], user=r["user"], activity=r["activity"],
                         window_start_min=float(r["window_start_min"]), width_min=float(r["width_min"]),
                         seen_min_minutes=int(r["seen_min_minutes"]), monitored=bool(r["monitored"]),
                         support=float(r["support"]), relevant_rooms=tuple(x["room"] for x in r["relevant_rooms"]),
                         relevant_sensors=tuple(r["relevant_sensors"]), evidence=r.get("evidence", ""))
                 for r in rows)


def local_hhmm(t: datetime) -> str:
    return t.astimezone(LOCAL).strftime("%H:%M")
