# Activity model

The activity model turns the replayed events into what the twin shows: for every simulated minute,
what each resident is doing, how sure the model is, and whether the data can be trusted. It reads
the replay's events and clock from MQTT and publishes one estimate per resident and minute. It also
has a small HTTP API.

It is the `ml` service of [docker-compose.yml](../docker-compose.yml), with its own image
([ml/Dockerfile](../ml/Dockerfile)). The code is in [ml/service/](../ml/service) and the trained model
in [ml/model/](../ml/model).

## Start and check

```bash
docker compose up -d --build
docker compose logs ml        # model 20261128-17da61e: lightgbm, 154 features, UNKNOWN below confidence 0.444, ...
curl localhost:8010/health    # the clock, counts, and whether it is connected to the broker
```

## Read the estimates over MQTT

`home/residents/{user}/activity`, for `user1` and `user2`, is retained and gets a new message for
every simulated minute: at the default speed, one per second for each resident. A real one, from
day 61:

```json
{"ts": "2022-06-22T13:36:00.000000Z", "minute": "2022-06-22T13:36:00.000000Z", "user": "user1",
 "activity": "EAT", "model_activity": "EAT", "confidence": 0.7789, "group": "FOOD",
 "top3": {"EAT": 0.7789, "OTHER": 0.0922, "MAKE SIMPLE FOOD": 0.0604},
 "probs": {"EAT": 0.7789, "OTHER": 0.0922, "MAKE SIMPLE FOOD": 0.0604},
 "status": "ok", "warnings": ["sensor v1 silent for 98 h (in training at most 9.0 h while the home reported)"],
 "model_version": "20261128-17da61e"}
```

| Field | Meaning |
| --- | --- |
| `minute` (= `ts`) | the minute the estimate is for; it uses only events up to that time |
| `activity` | what to show: one of the 19 activities, or `UNKNOWN` when `status` is not `ok` |
| `model_activity` | the model's best guess, also when `activity` is `UNKNOWN` |
| `confidence` | the probability of `model_activity`, from 0 to 1 |
| `group` | a coarser group: `FOOD`, `HYGIENE`, `HOUSEWORK`, `LEISURE`, `MEDICATION`, `SLEEP`, `OUT HOME`, `WORK`, `OTHER` |
| `top3` | the three most likely activities (`probs` is the same) |
| `status` | `ok`; `low confidence` (below 0.444, shown as `UNKNOWN`); `no data` (nothing arrived for 30 min, `UNKNOWN`) |
| `warnings` | sentences for the user about data that cannot be trusted |
| `model_version` | which trained model made it |

The activities are BATHROOM ACTIVITY, CHORES, COOK, DISHWASHING, DRESS, EAT, LAUNDRY, MAKE SIMPLE
FOOD, MEDITATE, OUT HOME, PET, READ, RELAX, SHOWER, SLEEP, TAKE MEDS, WATCH TV, WORK and OTHER.

A subscriber in Python (paho-mqtt 2):

```python
import json
import paho.mqtt.client as mqtt

def on_message(client, userdata, msg):
    e = json.loads(msg.payload)
    print(e["minute"], e["user"], e["activity"], e["confidence"], e["warnings"])

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.on_message = on_message
client.username_pw_set("viewer", "viewer")     # read only (docs/broker.md)
client.connect("localhost", 1883)              # "broker" from inside docker compose
client.subscribe("home/residents/+/activity")
client.loop_forever()
```

And in Node.js (the `mqtt` package):

```js
import mqtt from "mqtt";

const client = mqtt.connect("mqtt://localhost:1883",    // mqtt://broker:1883 inside docker compose
  { username: "viewer", password: "viewer" });           // read only (docs/broker.md)
client.on("connect", () => client.subscribe("home/residents/+/activity"));
client.on("message", (topic, payload) => {
  const e = JSON.parse(payload.toString());
  console.log(e.minute, e.user, e.activity, e.confidence, e.warnings);
});
```

A browser cannot speak plain MQTT. It connects over WebSockets instead, to `ws://localhost:9001`
with the same login ([broker.md](broker.md#connect)).

## Read them over HTTP

| Request | Answer |
| --- | --- |
| `GET /activity` | the newest estimate of each resident, and the clock |
| `GET /activity/{user}` | the newest estimate of one resident (404 until there is one) |
| `GET /health` | up or not, the clock, counts, the broker connection |
| `GET /model` | the model's version, training days, activities, UNKNOWN threshold and validation scores |
| `POST /predict` | estimates for given events and minutes, without touching the live state |
| `POST /events`, `POST /clock`, `POST /reset` | feed it without a broker (below) |

http://localhost:8010/docs lists all of them with their fields, to try in the browser.

## Show it in the frontend

- Show `activity`. When it is `UNKNOWN`, say that the twin is not sure, and show `model_activity`
  with its `confidence` as a guess.
- `group` is coarser and more often right than the exact activity (88.7% of the replay days'
  labelled minutes, against 87.0%), so it suits an overview.
- Show the `warnings` as they are: they are written for the user.
- Compare with the replay's `true_activity` only in a validation view.
- Times are UTC; show them in Europe/Madrid.
- For 240 simulated minutes after the start and after every seek, the estimates carry a
  `short history` warning, because some inputs look back that far.

## How good it is

The model is LightGBM on 154 inputs per resident and minute: the time of day, both residents' BLE
rooms, every ambient sensor over the last 1, 5 and 15 minutes, and the wristband. It uses only
events up to the minute it estimates, as it would in a real home.

| Days | Used for |
| --- | --- |
| 1-40 | training |
| 41-47 | every choice: the model, the inputs, the UNKNOWN threshold |
| 48-62 | the test, scored once; these are the days the replay plays |

On the replay days it is right in 87.0% of the labelled minutes (macro-F1 0.579), against 72.5%
(macro-F1 0.248) for the dataset authors' own model. 5.2% of the minutes come out `UNKNOWN`, and
89.7% of the rest are right. How it was chosen against four other models, and every experiment:
[ml/README.md](../ml/README.md) and [ml/reports/comparison.md](../ml/reports/comparison.md).

## Check it

`docker compose run --rm smoke` asks the replay to play day 49 at 3600x, collects the 2880
estimates from the broker and compares each with the model run offline on the same events. It takes
about 30 s and ends like this:

```text
same as the model offline: 2880 of 2880 (largest confidence difference 0.0e+00)
against the true activity on the bus: 92.4% of 2880 labelled minutes right, 8.8% shown as UNKNOWN
```

Afterwards the replay goes back to the day and speed it had. The unit tests run with
`python -m pytest ml/tests replay/tests`; the Python setup is in [ml/README.md](../ml/README.md).

## Use it without a broker

Without `MQTT_HOST`, the service only answers over HTTP. Give it events in the format of the
topics, then move the clock; the answer holds the estimates of the minutes the clock passed:

```bash
curl -X POST localhost:8010/events -H 'Content-Type: application/json' \
  -d '[{"ts": "2022-06-14T07:30:05Z", "sensor_id": "c6", "sensor_type": "contact", "room": "kitchen", "value": 0, "state": "open"}]'
curl -X POST localhost:8010/clock -H 'Content-Type: application/json' -d '{"now": "2022-06-14T07:31:00Z"}'
```

BLE and wristband events take the resident as `sensor_id` and `presence`, `bpm` or `steps` as
`sensor_type`.

## Configure

| Variable | Default | Meaning |
| --- | --- | --- |
| `MQTT_HOST`, `MQTT_PORT` | `broker`, `1883` | the broker; without `MQTT_HOST` it only answers over HTTP |
| `MQTT_USERNAME`, `MQTT_PASSWORD` | (none; `ml` in docker compose) | the login on the broker ([broker.md](broker.md)) |
| `MQTT_PREFIX` | `home` | the first part of every topic |
| `MQTT_RETAIN` | `1` | the broker keeps each resident's newest estimate for late subscribers |
| `ML_PORT` | `8010` | the HTTP port |
| `ML_MODEL_DIR` | `ml/model` | the model to serve |

## Retrain it

The served model in `ml/model/` was made by `python -m ml.train` on days 1-40. To make it again,
follow the Python setup in [ml/README.md](../ml/README.md) (download the 62 days, `python -m common.data`,
`python -m ml.train`), then `docker compose up -d --build` puts it in the image.

## When something is off

| You see | Check |
| --- | --- |
| no estimates | is the replay running and not paused? In `curl localhost:8010/health`, `events_received` should grow and `mqtt.connected` be `true` (if not, `docker compose logs broker` says whether the login was refused) |
| `short history` in the warnings | normal for 240 simulated minutes after the start or a seek |
| `no data` | nothing arrived for 30 minutes: a gap in the recording |
| `sensor v1 silent for ...` | that sensor stopped reporting in the recording (the bed sensor v1, from day 58) |
