"""Every limit the twin's rules use, and where each one comes from.

Limits that the activity model also judges are read from ml/model/meta.json at startup and never
copied here (docs/mqtt.md, "ml/model/meta.json as an interface"), so the dashboard cannot say
"healthy" while the model says "silent":

  sensor stale       silence.longest_silence_min[s] x silence.margin, at least SILENCE_FLOOR_MIN
  house gap          stale.all_min       (the model's "no data": nothing from any source)
  ambient outage     stale.ambient_min   (the model's "no ambient sensor event ... " warning)
  wristband silent   stale.band_silent_min
  short history      lookback_min        (the model's "short history" span after a run starts; not in
                                         meta.json yet: until it is, LOOKBACK_FALLBACK_MIN, see below)

Limits for conditions the model does not judge come from backend/config/baselines.json, learned
on training days 1-40 by `python -m backend.baselines`:

  resident not detected   no BLE row at all (the model's "no BLE fix" also needs the band alive)
  BLE lost                last seen inside for longer than the resident's longest training sleep

Backend-only settings without data behind them (the hall rule's exit room, ...) are in
backend/config/settings.yaml, each with its reason.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
META_FILE = ROOT / "ml" / "model" / "meta.json"
BASELINES_FILE = ROOT / "backend" / "config" / "baselines.json"
SETTINGS_FILE = ROOT / "backend" / "config" / "settings.yaml"

# The keys of meta.json the backend reads. tests/test_limits.py fails if one disappears.
META_KEYS = {"version": None,
             "silence": ["margin", "longest_silence_min"],
             "stale": ["all_min", "ambient_min", "band_silent_min"]}

# Code constants of the model service, not in meta.json. tests/test_limits.py checks that they
# still equal ml.validation.SilenceCheck and ml.service.core.MAX_JUMP.
SILENCE_FLOOR_MIN = 60.0      # SilenceCheck.limit_min = max(60, margin x longest)
SEEK_JUMP_S = 6 * 3600.0      # a clock jump ahead longer than this is a seek, not catching up
# How far the model's inputs look back (ml.features.LOOKBACK_MIN): its estimates carry the "short
# history" warning for this long after the replay starts or jumps. Read from meta.json `lookback_min`
# when the model writes that key (requested from the ML owner, docs/mqtt.md); until then this value,
# which tests/test_limits.py checks against ml.features.LOOKBACK_MIN.
LOOKBACK_KEY = "lookback_min"
LOOKBACK_FALLBACK_MIN = 240.0


class LimitsError(ValueError):
    """meta.json or baselines.json lacks something the backend needs."""


@dataclass(frozen=True)
class Limits:
    house_gap_s: float
    ambient_outage_s: float
    band_silent_s: float
    not_detected_s: float
    stale_s: dict[str, float]                    # per ambient sensor
    sleep_cap_s: dict[str, float]                # per resident: BLE lost after this
    exit_room: str = "hallway"
    seek_jump_s: float = SEEK_JUMP_S
    routines: tuple = ()                         # backend.twin.routines.Routine, learned on days 1-40
    grace_s: float = 3600.0                      # an occurrence's deadline = window end + grace
    estimate_wait_s: float = 7200.0              # judge an occurrence without estimates after this
    room_debounce_s: float = 60.0                # a BLE room counts as entered (or left) after this long
    model_lookback_s: float = 60.0 * LOOKBACK_FALLBACK_MIN   # the model's short history after a run starts
    model_version: str | None = None
    sources: dict[str, str] = field(default_factory=dict)   # limit -> where it comes from (API, docs)


def _need(d: dict, keys, where: str) -> None:
    missing = [k for k in keys if k not in d]
    if missing:
        raise LimitsError(f"{where} lacks {', '.join(missing)}; the backend needs it (see backend/twin/limits.py)")


def check_meta(meta: dict) -> None:
    _need(meta, META_KEYS, "ml/model/meta.json")
    for section, keys in META_KEYS.items():
        if keys:
            _need(meta[section], keys, f"ml/model/meta.json[{section!r}]")


def stale_limits_s(silence: dict) -> dict[str, float]:
    """Per sensor, the same limit as ml.validation.SilenceCheck.limit_min, in seconds."""
    margin = float(silence["margin"])
    return {s: 60.0 * max(SILENCE_FLOOR_MIN, margin * float(v)) for s, v in silence["longest_silence_min"].items()}


def from_dicts(meta: dict, baselines: dict, settings: dict | None = None) -> Limits:
    check_meta(meta)
    _need(baselines, ["learned_on_days", "not_detected_s", "sleep_cap_s"], "backend/config/baselines.json")
    settings = settings or {}
    stale = meta["stale"]
    from backend.twin.routines import from_dicts as routines_from_dicts
    alerts = settings.get("alerts", {})
    lookback = meta.get(LOOKBACK_KEY)
    return Limits(
        house_gap_s=60.0 * float(stale["all_min"]),
        ambient_outage_s=60.0 * float(stale["ambient_min"]),
        band_silent_s=60.0 * float(stale["band_silent_min"]),
        not_detected_s=float(baselines["not_detected_s"]),
        stale_s=stale_limits_s(meta["silence"]),
        sleep_cap_s={u: float(v) for u, v in baselines["sleep_cap_s"].items()},
        exit_room=settings.get("hall_rule", {}).get("exit_room", "hallway"),
        routines=routines_from_dicts(baselines.get("routines", [])),
        grace_s=float(alerts.get("grace_s", 3600)),
        estimate_wait_s=float(alerts.get("estimate_wait_s", 7200)),
        room_debounce_s=float(settings.get("metrics", {}).get("room_debounce_s", 60)),
        model_lookback_s=60.0 * float(lookback if lookback is not None else LOOKBACK_FALLBACK_MIN),
        model_version=meta.get("version"),
        sources={
            "house_gap_s": "ml/model/meta.json stale.all_min (the model's 'no data')",
            "ambient_outage_s": "ml/model/meta.json stale.ambient_min",
            "band_silent_s": "ml/model/meta.json stale.band_silent_min",
            "stale_s": f"ml/model/meta.json silence: max({SILENCE_FLOOR_MIN:.0f} min, margin x longest training silence)",
            "not_detected_s": f"backend/config/baselines.json, learned on days {baselines['learned_on_days']}",
            "sleep_cap_s": f"backend/config/baselines.json, learned on days {baselines['learned_on_days']}",
            "exit_room": "backend/config/settings.yaml",
            "routines": f"backend/config/baselines.json, learned on days {baselines['learned_on_days']}",
            "grace_s": "backend/config/settings.yaml", "estimate_wait_s": "backend/config/settings.yaml",
            "room_debounce_s": "backend/config/settings.yaml",
            "model_lookback_s": (f"ml/model/meta.json {LOOKBACK_KEY}" if lookback is not None else
                                 f"not in ml/model/meta.json yet: {LOOKBACK_FALLBACK_MIN:.0f} min, "
                                 "= ml.features.LOOKBACK_MIN (docs/mqtt.md)"),
        })


def load(meta_file: Path = META_FILE, baselines_file: Path = BASELINES_FILE,
         settings_file: Path = SETTINGS_FILE) -> Limits:
    meta = json.loads(Path(meta_file).read_text())
    baselines = json.loads(Path(baselines_file).read_text())
    settings = yaml.safe_load(Path(settings_file).read_text()) if Path(settings_file).exists() else {}
    return from_dicts(meta, baselines, settings)


def settings(settings_file: Path = SETTINGS_FILE) -> dict:
    return yaml.safe_load(Path(settings_file).read_text()) or {}
