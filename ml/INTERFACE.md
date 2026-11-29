# Replay and activity model: how to plug them in

Two services, built from one Docker image (`ml/Dockerfile`):

- **replay** plays the recorded SDHAR-HOME days onto MQTT in simulated time: every sensor, BLE
  and wristband event at its moment, a clock, and the dataset's labels as the true activity.
- **ml** listens to the replay and publishes, for every simulated minute, an activity estimate
  for each resident, with a confidence, a status and warnings when the data can't be trusted. It
  also has a small HTTP API.

They only talk MQTT (plus HTTP for ml), so they work with any broker.

```
recorded days -> replay --MQTT--> broker --MQTT--> ml --MQTT--> broker --> backend / frontend
                 events, clock,                    one estimate per
                 true activity                     resident and minute
```

## Plug them in

The team repo's `docker-compose.yml` already has both. To add them to another compose file, copy
the `ml/` folder next to it and add this (`broker` is whatever the broker service is called):

```yaml
services:
  replay:
    build: ./ml
    command: python -m ml.service.replay
    environment:
      MQTT_HOST: broker
      REPLAY_SPEED: "60"          # simulated seconds per real second
    volumes:
      - replay-data:/data         # the replay days are downloaded here on the first start
    depends_on: [broker]
  ml:
    build: ./ml
    command: python -m ml.service
    environment:
      MQTT_HOST: broker
    ports: ["8010:8010"]          # HTTP: http://localhost:8010/docs
    depends_on: [broker]
volumes:
  replay-data:
```

To try them before the team broker exists, `ml/docker-compose.yml` runs both with Mosquitto as a
stand-in: `docker compose -f ml/docker-compose.yml up --build`.

On its first start the replay downloads the replay days of the dataset from its GitHub, plus the
day before for the labels that run past midnight (16 days, about 245 MB), and prepares them into
the volume: 20 s on a MacBook. Later starts are instant. The image is about 1 GB on disk.

| Variable | Service | Default | Meaning |
|---|---|---|---|
| `MQTT_HOST` | both | (none) | the broker; ml without it serves HTTP only |
| `MQTT_PORT` | both | `1883` | |
| `MQTT_USERNAME`, `MQTT_PASSWORD` | both | (none) | if the broker asks for them |
| `MQTT_PREFIX` | both | `home` | first part of every topic |
| `REPLAY_SPEED` | replay | `60` | simulated seconds per real second (60 = an hour a minute) |
| `REPLAY_DAYS` | replay | `48-62` | dataset days to play; the model never saw them in training |
| `REPLAY_LOOP` | replay | `1` | start again after the last day |
| `REPLAY_PAUSED` | replay | `0` | `1` = start paused |
| `REPLAY_TRUTH` | replay | `1` | also publish the true activity |
| `MQTT_RETAIN` | ml | `1` | the broker keeps each resident's newest estimate |
| `ML_PORT` | ml | `8010` | HTTP port |

## Topics

All payloads are JSON objects. Every `ts` is UTC, ISO 8601 with microseconds and a `Z`, such as
`"2022-06-14T07:30:05.123456Z"` (the home is in Spain: show times in Europe/Madrid). Missing
values are `null`.

| Topic | Published by | Retained | Payload |
|---|---|---|---|
| `home/replay/clock` | replay, twice a second | yes | `{"sim_ts": "...Z", "speed": 60.0, "day": 53, "paused": false, "days": [48, 62]}` |
| `home/replay/control` | anyone, to the replay | no | see [Controlling the replay](#controlling-the-replay) |
| `home/sensors/{sensor_type}/{sensor_id}` | replay | no | `{"ts": "...Z", "sensor_id": "c6", "sensor_type": "contact", "room": "kitchen", "value": 0.0, "state": "open"}` |
| `home/residents/{user}/location` | replay | no | `{"ts": "...Z", "user": "user1", "room": "kitchen", "distance": 1.44}` |
| `home/residents/{user}/bpm` | replay | no | `{"ts": "...Z", "user": "user1", "value": 71.0}` |
| `home/residents/{user}/steps` | replay | no | `{"ts": "...Z", "user": "user1", "value": 5210.0}` (count since the band's reset) |
| `home/residents/{user}/true_activity` | replay | yes | `{"ts": "...Z", "user": "user2", "activity": "EAT"}`, when the labelled activity changes (`null` = not labelled) |
| `home/residents/{user}/activity` | ml, every simulated minute | yes | the estimate, see [below](#the-estimate) |

Residents: `user1`, `user2`. Rooms: `bathroom`, `bedroom`, `hallway`, `kitchen`, `living_room`,
`study`, and `away` for a BLE location (not home).

Ambient sensors (ids from the dataset; rooms and objects are in `ml/sensors.yaml`):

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
  it, and ml never reads it.
- The model was trained on days 1-40 and tuned on days 41-47. On the replay days 48-62 it is right
  in 87% of the labelled minutes (macro-F1 0.58; the dataset authors' own model: 72.5%). 5% of
  them fall below the confidence threshold and come out `UNKNOWN`, and 90% of the rest are right.
  `no data` comes from gaps in the recording itself. See `ml/reports/run_report.md`.

## Controlling the replay

Publish JSON to `home/replay/control`:

| Payload | Effect |
|---|---|
| `{"action": "seek", "day": 53}` | jump to midnight (UTC) of day 53 |
| `{"action": "seek", "ts": "2022-06-14T07:30:00Z"}` | jump to a moment |
| `{"action": "speed", "value": 300}` | simulated seconds per real second |
| `{"action": "pause"}`, `{"action": "resume"}` | stop and go on; the clock keeps coming, with `"paused": true` |

## The model's HTTP side

`http://localhost:8010/docs` has all of it, interactive.

| Request | Answer |
|---|---|
| `GET /health` | up or not, the clock, counts, the broker connection |
| `GET /model` | model version, training days, activities, the UNKNOWN threshold, validation scores |
| `GET /activity`, `GET /activity/{user}` | the newest estimates |
| `POST /events`, `POST /clock`, `POST /reset` | feed it without a broker: events as in the topics, then `{"now": "...Z"}` returns the estimates of the minutes passed |
| `POST /predict` | estimates for given events and minutes, without touching the live state |

## Check that it works

```
docker compose -f ml/docker-compose.yml up -d --build
docker compose -f ml/docker-compose.yml exec mosquitto mosquitto_sub -v -t 'home/residents/+/activity'
curl localhost:8010/activity
docker compose -f ml/docker-compose.yml run --rm smoke
```

The last one plays one day at 3600x and checks that every estimate on the broker equals what the
model gives offline on the same events (then puts the replay back where it was).
