# MQTT contract

What the replay and the activity model publish, and what the other services can rely on. Both
services only talk MQTT (the model also HTTP), so they work with any broker. In code, the topics
and message formats are [common/bus.py](../common/bus.py): change the two together, because the
broker, the backend and the frontend are built on them.

The twin's own broker ([broker.md](broker.md)) enforces the "Published by" column below: every
service logs in as its own user and may publish only its own topics and read only what it needs.
A new topic needs a line in [broker/acl](../broker/acl) too.

```
recorded days -> replay --MQTT--> broker --MQTT--> ml --MQTT--> broker --> backend / frontend
                 events, clock,                    one estimate per
                 true activity                     resident and minute
```

How to run and use each service: [replay.md](replay.md) and [ml.md](ml.md).

## Topics

All payloads are JSON objects. Every `ts` is UTC, ISO 8601 with microseconds and a `Z`, such as
`"2022-06-14T07:30:05.123456Z"` (the home is in Spain: show times in Europe/Madrid). Missing
values are `null`.

| Topic | Published by | Retained | Payload |
|---|---|---|---|
| `home/replay/clock` | replay, twice a second | yes | `{"sim_ts": "...Z", "speed": 60.0, "day": 53, "paused": false, "days": [48, 62]}` |
| `home/replay/control` | the `operator` login (smoke, prefill, e2e, a demo), to the replay | no | see [Controlling the replay](#controlling-the-replay) |
| `home/sensors/{sensor_type}/{sensor_id}` | replay | no | `{"ts": "...Z", "sensor_id": "c6", "sensor_type": "contact", "room": "kitchen", "value": 0.0, "state": "open"}` |
| `home/residents/{user}/location` | replay | no | `{"ts": "...Z", "user": "user1", "room": "kitchen", "distance": 1.44}` |
| `home/residents/{user}/bpm` | replay | no | `{"ts": "...Z", "user": "user1", "value": 71.0}` |
| `home/residents/{user}/steps` | replay | no | `{"ts": "...Z", "user": "user1", "value": 5210.0}` (count since the band's reset) |
| `home/residents/{user}/true_activity` | replay | yes | `{"ts": "...Z", "user": "user2", "activity": "EAT"}`, when the labelled activity changes (`null` = not labelled) |
| `home/residents/{user}/activity` | ml, every simulated minute | yes | the estimate, see [below](#the-estimate) |
| `home/twin/residents/{user}/state` | backend, every simulated minute (at most twice a real second) | yes | what the twin knows about a resident, see [The twin's topics](#the-twins-topics) |
| `home/twin/health` | backend, every simulated minute and when a gap opens or ends | yes | data quality: open causes, stale sensors, observability, every sensor |
| `home/twin/alerts` | backend, per alert raised, resolved, expired or closed | no | one alert event |
| `home/twin/alerts/active` | backend, when the active alerts change | yes | `{"ts", "run_id", "alerts": [...]}` |

Residents: `user1`, `user2`. Rooms: `bathroom`, `bedroom`, `hallway`, `kitchen`, `living_room`,
`study`, and `away` for a BLE location (not home).

Ambient sensors (ids from the dataset; rooms and objects are in [common/sensors.yaml](../common/sensors.yaml)):

| Type | `value` and `state` | Sensors |
|---|---|---|
| `contact` | `0` = open, `1` = closed; `"open"` / `"closed"` | c1, c5, c6 (fridge), c7 kitchen; c2 medicine drawer (bathroom); c3, c4 wardrobe (bedroom); c8 hallway |
| `movement` | `1` / `0`; `"motion"` / `"clear"` | m1 bathroom, m2 study, m3 bedroom, m4, m5 living room, m6 kitchen, m7, m8 hallway |
| `vibration` | `1`; `"vibration"`, `"tilt"` or `"drop"` | v1, v9, v10, v11 bedroom; v2 kitchen; v3, v4, v6, v7, v8 living room; v5 study |
| `power` | watts | p1 living room (TV), p2 kitchen |
| `temperature`, `humidity` | °C, % | th1 bathroom, th2 kitchen |
| `illuminance` | lux | l1 bathroom, l2 bedroom |

### The estimate

`home/residents/{user}/activity`, also `GET /activity/{user}`:

```json
{"ts": "2022-06-22T13:36:00.000000Z", "minute": "2022-06-22T13:36:00.000000Z", "user": "user1",
 "activity": "EAT", "model_activity": "EAT", "confidence": 0.7789, "group": "FOOD",
 "top3": {"EAT": 0.7789, "OTHER": 0.0922, "MAKE SIMPLE FOOD": 0.0604},
 "probs": {"EAT": 0.7789, "OTHER": 0.0922, "MAKE SIMPLE FOOD": 0.0604},
 "status": "ok", "warnings": ["sensor v1 silent for 98 h (in training at most 9.0 h while the home reported)"],
 "model_version": "20261128-17da61e"}
```

(A real estimate from day 61: the bedroom vibration sensor v1 had stopped reporting days before.)

| Field | Meaning |
|---|---|
| `minute` (= `ts`) | the minute the estimate is for; it uses only events up to that time |
| `activity` | what to show: one of the 19 activities, or `UNKNOWN` when `status` is not `ok` |
| `model_activity` | the model's best guess, also when `activity` is `UNKNOWN` |
| `confidence` | probability of `model_activity` (0 to 1) |
| `group` | coarser group: `FOOD`, `HYGIENE`, `HOUSEWORK`, `LEISURE`, `MEDICATION`, `SLEEP`, `OUT HOME`, `WORK`, `OTHER` |
| `top3` | the three most likely activities (`probs` is the same, kept for older code) |
| `status` | `ok`; `low confidence` (below 0.444, where the model is wrong more often than right: `UNKNOWN`); `no data` (nothing arrived for 30 min: `UNKNOWN`) |
| `warnings` | sentences for the user about data that can't be trusted, for example `sensor v1 silent for 13 h (in training at most 9.0 h while the home reported)`, `user1: no BLE fix for 10 min while the wristband reports`, `user1: wristband silent for 126 min while BLE sees them`, `inputs outside the training range: powe_p2`, `short history: 35 min since the replay started or jumped (some inputs look back 240 min)` |
| `model_version` | which trained model made it |

Activities: BATHROOM ACTIVITY, CHORES, COOK, DISHWASHING, DRESS, EAT, LAUNDRY, MAKE SIMPLE FOOD,
MEDITATE, OUT HOME, PET, READ, RELAX, SHOWER, SLEEP, TAKE MEDS, WATCH TV, WORK, OTHER.

## Timing rules

- The replay publishes every event when the simulated clock passes its `ts`, and the clock after
  the events up to its time. So when `sim_ts` arrives, everything up to it has been sent.
- ml estimates each minute once, as soon as the clock has passed it, in order. At a high speed
  it does several minutes at once (it keeps up with 3600x, a day in 24 s).
- A seek (or the loop back to the first day) publishes the clock first, then the events of the
  new position. ml then forgets the old position and starts again; for the first 240 minutes its
  estimates carry the `short history` warning, because some inputs look back that far.
- `true_activity` is ground truth from the dataset, for validation views only: no real home has
  it, and ml never reads it. The broker does not let it: the `ml` login gets no `true_activity`,
  not even on `#`.
- The model was trained on days 1-40 and tuned on days 41-47. On the replay days 48-62 it is right
  in 87% of the labelled minutes (macro-F1 0.58; the dataset authors' own model: 72.5%). 5% of
  them fall below the confidence threshold and come out `UNKNOWN`, and 90% of the rest are right.
  `no data` comes from gaps in the recording itself. See [ml/reports/run_report.md](../ml/reports/run_report.md).

## The twin's topics

The backend's output for other systems (a care platform, another twin): the same content as the
dashboard, machine-readable. Every payload has `ts` (the simulated time it describes) and `run_id`
(a new run starts at every seek and at the loop back to the first day; anything of an older run is
stale). Every value with a source carries its `provenance`: `observed`, `estimated` or `unknown`.

`home/twin/residents/{user}/state`, retained:

```json
{"ts": "2022-06-11T06:14:00.851497Z", "run_id": 8, "user": "user1",
 "location": {"value": "bedroom", "provenance": "observed", "ts": "2022-06-11T06:13:57.476866Z"},
 "location_label": "bedroom · BLE", "last_known_room": {"value": "bedroom", "provenance": "observed", "ts": "..."},
 "detection": "detected", "not_detected": null, "last_observed": "...", "since_last_observation_s": 3.4,
 "estimate": {"minute": "...", "activity": "SLEEP", "model_activity": "SLEEP", "confidence": 0.99, "group": "SLEEP",
              "top3": [["SLEEP", 0.99], ...], "status": "ok", "warnings": [], "model_version": "...",
              "provenance": "estimated", "reason": null},
 "last_known_estimate": null, "band": {"bpm": {"value": 61.0, "provenance": "observed", "ts": "..."}, "last_ts": "...", "alive": true},
 "observability": {"state": "observed", "why": "BLE places them"}}
```

| Field | Meaning |
|---|---|
| `location.value` | a room or `away` (provenance `observed`: what BLE reports); `likely_out` (`estimated`: no BLE fix since the resident was last seen in the hallway or away, the hall rule); `null` (`unknown`) |
| `location_label` | the same in words: `"away · BLE"`, `"likely out · last seen hallway"` (the hall rule), `"likely out · BLE last said away"` (silent after BLE said away), `"unknown · last seen bedroom"`. BLE's own "away" and the hall rule's inference never share a word |
| `detection` | `detected`, `not_detected` (no BLE row for 1000 s) or `never_seen` (no BLE row since the run started) |
| `not_detected.reading` | `likely_out`, `last_seen_inside` or `ble_lost` (inside for longer than the resident's longest training sleep) |
| `estimate` | the model's newest estimate, `provenance` `estimated` when its status is ok, else `unknown` with the `reason`; never `observed` |
| `observability.state` | can the twin see the resident now: `observed`, `estimated` (likely out) or `unknown` |

`home/twin/alerts`, one message per event (`event`: `raised`, `resolved`, `expired`, `closed`):

```json
{"ts": "2022-06-11T14:29:24.026711Z", "run_id": 8, "event": "raised", "id": "user1-eat-4@2022-06-11",
 "kind": "meal_not_confirmed", "level": "alert", "severity": "warning", "title": "Meal not confirmed",
 "text": "user1: the model showed eating for 0 of the 5 minutes needed in the usual window 14:56-15:27 (checked until 16:27).",
 "confidence": "normal", "reasons": [], "user": "user1", "sensor": null, "activity": "EAT",
 "since": "2022-06-11T12:56:00.000000Z", "deadline": "2022-06-11T14:27:30.000000Z", "raised_at": "...",
 "status": "active", "resolved_at": null, "resolution": null, "label": "lunch not confirmed"}
```

`label` is the carer's short name for the alert: the routine named by its window's local start
("breakfast", "lunch", "dinner"; "morning", "afternoon", "evening dose") + "not confirmed", or the
title of a data alert.

| `kind` | When | `severity` |
|---|---|---|
| `meal_not_confirmed` | the model showed fewer than 5 EAT minutes in a learned meal window, and the twin could observe the resident | warning |
| `medication_not_confirmed` | `level` `notice`: no TAKE MEDS minute in the learned window. "Dose not confirmed", never "missed dose" | warning |
| `not_detected_long` | not detected, last seen inside, for longer than the resident's longest training sleep (not during a house gap) | serious |
| `sensor_stale` | one sensor silent for longer than its limit | warning |
| `ambient_outage` | no ambient sensor reports while BLE or a wristband still do | serious |
| `house_gap` | nothing from the home | critical |

`confidence` is `normal` or `low`, with `reasons` (a short unobserved stretch, the model unsure for some
minutes, the resident not detected but last seen inside, a stale sensor in a room they were in). There
is no score, so nothing can be read as a probability. An alert the twin could not have observed is never
raised. A routine alert resolves when the activity is seen later, and otherwise expires when the next
day's window opens. A data alert resolves when its gap ends. A seek or loop closes every alert.

`home/twin/metrics/{user}/{date}`, retained, whenever the stored day changes (`date` is the Madrid
calendar date; the night 20:00-10:00 belongs to the morning's date). The full table of metrics is in
[backend.md](backend.md#daily-care-metrics):

```json
{"user": "user2", "date": "2022-06-14", "coverage": 1.0, "day_minutes": 1440, "recorded_minutes": 1440, "run_id": 21,
 "short_history_minutes": 0, "short_history": {"minutes": 0, "read_minutes": 0, "lookback_min": 240, "run_start": "2022-06-09T00:00:00Z", "until": "2022-06-09T04:00:00Z", "until_local": "06:00"},
 "metrics": {
   "sleep": {"value": 9.87, "unit": "h", "source": "activity model (SLEEP, status ok)", "provenance": "estimated",
             "unobserved_share": 0.0, "note": "still asleep at 10:00: counted until then", "onset": "00:06", "wake": "10:00", "...": "..."},
   "meals": {"value": 1, "unit": "meals", "provenance": "estimated", "unobserved_share": 0.121,
             "note": "at least: part of the day was unobserved", "times": ["20:54"], "minutes": [62],
             "routines": [{"routine_id": "user2-eat-1", "status": "not confirmed", "confidence": "low", "reasons": ["model unsure for 27 min"]},
                          {"routine_id": "user2-eat-3", "status": "confirmed", "confidence": null, "reasons": []}], "...": "..."},
   "time_out_of_home": {"value": 210, "unit": "min", "provenance": "mixed", "unobserved_share": 0.0, "observed_min": 34, "estimated_min": 176,
                        "cross_check": {"source": "activity model (OUT HOME, status ok)", "value": 236, "unit": "min"}, "...": "..."},
   "...": "night_bathroom_visits, medication, steps, heart_rate"}}
```

`short_history_minutes` is how many recorded minutes of the day fell in the model's short history
(the run's first `lookback_min`, see the meta.json section below); on the prefill's first day it is
240 (02:00-06:00), afterwards 0. `short_history.read_minutes` counts the same over everything the
day's metrics read, its night from 20:00 the evening before included.

A day is replaced only by a recomputation that recorded at least as much of it (`coverage`), so a
seek into the middle of a day never overwrites a complete one. `value` is `null` when the twin could
not compute it (`note` says why). It is never 0 for missing data.

## ml/model/meta.json as an interface

The backend reads its limits from `ml/model/meta.json` at startup and copies none of them, so the
twin's data-quality view and the model's warnings use the same numbers. **If you change or retrain
the model, keep these keys.** `backend/tests/test_limits.py` fails if one disappears, and checks the
backend's stale limits against `ml.validation.SilenceCheck` and its seek rule against
`ml.service.core.MAX_JUMP`:

| Key | The backend uses it for |
|---|---|
| `version` | shown with every estimate |
| `silence.margin`, `silence.longest_silence_min` | a sensor's stale limit: max(60 min, margin × longest training silence), as `SilenceCheck.limit_min` |
| `stale.all_min` | the house gap |
| `stale.ambient_min` | the ambient outage |
| `stale.band_silent_min` | when a wristband counts as silent |
| `lookback_min` (**requested, not there yet**) | how far the model's inputs look back, so how long after a run starts its estimates have a short history. The backend counts those minutes per day from its own run start instead of parsing the `short history` warning. Until the model writes the key, the backend uses 240 (`ml.features.LOOKBACK_MIN`), and `test_limits.py` checks that the two agree. **Request to the ML owner:** add `"lookback_min": LOOKBACK_MIN` to meta.json when the model is next exported |

How the two services judge the data:

| Condition | ml (warning or status) | backend (state) | Same? |
|---|---|---|---|
| nothing from any source | `no data` after `stale.all_min` (30 min) | house gap after the same 30 min | yes |
| no ambient sensor, other sources report | warning "no ambient sensor event for N min" after `stale.ambient_min` | ambient outage after the same 30 min | yes; the backend also stops flagging single sensors during it (root cause) |
| one sensor silent | warning "sensor X silent ..." at its limit, counted from its last event since the replay started or jumped; also during an ambient outage | stale at the same limit, counted from the latest of its last event, the run start and the end of the last outage; never during an outage | same limit, different start and suppression |
| a resident's BLE silent | warning after `stale.ble_silent_min` (10 min) **only while the wristband reports** | "not detected" after 1000 s without a BLE row, whatever the wristband does (backend/config/baselines.json, days 1-40) | different condition, so different limit |
| a wristband silent | warning after `stale.band_silent_min` (30 min) while BLE sees the resident | wristband not alive after the same 30 min, whatever BLE does | same limit, different condition |
| seek | clock back, or more than 6 h ahead | the same: a new run | yes |

## Controlling the replay

Publish JSON to `home/replay/control`:

| Payload | Effect |
|---|---|
| `{"action": "seek", "day": 53}` | jump to midnight (UTC) of day 53 |
| `{"action": "seek", "ts": "2022-06-14T07:30:00Z"}` | jump to a moment |
| `{"action": "speed", "value": 300}` | simulated seconds per real second |
| `{"action": "pause"}`, `{"action": "resume"}` | stop and go on; the clock keeps coming, with `"paused": true` |
