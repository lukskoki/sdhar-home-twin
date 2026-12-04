# SDHAR-HOME digital twin

A digital twin of the SDHAR-HOME smart home: two residents, 33 ambient sensors, and a BLE room tag
and a wristband for each resident. Recorded days of the
[SDHAR-HOME dataset](https://github.com/raugom13/SDHAR-HOME-A-Sensor-Dataset-for-Human-Activity-Recognition-at-Home)
are replayed onto an MQTT broker as if they were happening now. An activity model estimates every
minute what each resident is doing, and the backend and frontend show it.

```text
replay ──MQTT──► broker ──MQTT──► ml ──MQTT──► broker ──MQTT──► backend ──► frontend
          events, clock,                 one estimate per
          true activity                  resident and minute
```

| Service | What it does | Code | Docs | Status |
| --- | --- | --- | --- | --- |
| `broker` | the MQTT broker; the services talk only through it, each with its own login and rights | [`broker/`](broker) | [docs/broker.md](docs/broker.md) | ready |
| `replay` | plays the recorded days onto MQTT in simulated time | [`replay/`](replay) | [docs/replay.md](docs/replay.md) | ready |
| `ml` | estimates each resident's activity every simulated minute | [`ml/`](ml) | [docs/ml.md](docs/ml.md) | ready |
| `backend` | the twin's state, data quality, history (SQLite) and the dashboard on port 8020 | [`backend/`](backend), [`frontend/`](frontend) | [docs/backend.md](docs/backend.md) | done (5 slices) |

## Quick start

You need Docker (Docker Desktop on macOS and Windows). From the repository root:

```bash
docker compose up -d --build
```

The first start builds the images (about a minute). The replay then downloads the replay days of
the dataset into the volume `replay-data` and prepares them (about 245 MB, 20 s). Later starts take
seconds.

| To | Do |
| --- | --- |
| see the twin's dashboard | open http://localhost:8020 |
| see what each resident is doing now | open http://localhost:8010/activity |
| try the model's HTTP API | open http://localhost:8010/docs |
| check the broker's logins and rights | `docker compose exec broker broker-check` (about 5 s, ends with `14 of 14 checks passed`) |
| watch the estimates arrive | `docker compose exec broker mosquitto_sub -v -t 'home/residents/+/activity'` |
| watch everything on the broker | `docker compose exec broker mosquitto_sub -v -t 'home/#'` |
| watch the twin's output (state, health, alerts) | `docker compose exec broker mosquitto_sub -v -t 'home/twin/#'` |
| jump to day 53 | `docker compose exec broker mosquitto_pub -t home/replay/control -m '{"action":"seek","day":53}'` |
| play faster | `docker compose exec broker mosquitto_pub -t home/replay/control -m '{"action":"speed","value":600}'` |
| watch the broker in MQTT Explorer | host `localhost`, port `1883`, username `viewer`, password `viewer` |
| check that the replay and the model work | `docker compose run --rm smoke` (about 30 s, ends with `2880 of 2880`) |
| check the whole stack through the twin | `docker compose run --rm e2e` (about 1 min, ends with `7 of 7 checks passed`) |
| stop | `docker compose down` (the data stays in the volumes) |

`mosquitto_sub` and `mosquitto_pub` in the broker's container log in by themselves, as `viewer`
(read only) and `operator` (may steer the replay). Every login and what it may do:
[docs/broker.md](docs/broker.md).

## Replay

`replay` plays days 48-62 of the dataset (9-23 June 2022) onto MQTT in simulated time, 60 times
faster than real time by default (an hour a minute). Every sensor, BLE and wristband event goes out
at its moment, the simulated clock twice a second, and the dataset's labels as the true activity,
for validation views only. After day 62 it starts again from day 48. It takes `seek`, `speed`,
`pause` and `resume` on `home/replay/control`.

These are the days the model never saw in training, so the twin is shown on new data. How to use
it: [docs/replay.md](docs/replay.md).

## Activity model

`ml` listens to the replay and publishes, for every simulated minute, an estimate for each resident
on `home/residents/{user}/activity`: one of 19 activities (or `UNKNOWN` when the model is not sure),
a confidence, a coarser group, the three most likely activities, a status, and warnings when the
data cannot be trusted, such as a silent sensor or a missing BLE fix. It also answers over HTTP.

The model is LightGBM, trained on days 1-40 and tuned on days 41-47. On the replay days it is right
in 87% of the labelled minutes (macro-F1 0.58), against 72.5% for the dataset authors' own model.
How to use it: [docs/ml.md](docs/ml.md). How it was built and compared with other models:
[ml/README.md](ml/README.md).

## MQTT topics

Every topic starts with `home` (`MQTT_PREFIX`), every payload is a JSON object, and every time is
UTC in ISO 8601 with a `Z`, such as `"2022-06-14T07:30:05.123456Z"`.

| Topic | From | Retained | What |
| --- | --- | --- | --- |
| `home/replay/clock` | replay | yes | the simulated time, speed, day, paused or not |
| `home/replay/control` | anyone | no | seek, speed, pause, resume |
| `home/sensors/{sensor_type}/{sensor_id}` | replay | no | one ambient sensor event |
| `home/residents/{user}/location` | replay | no | a resident's BLE room |
| `home/residents/{user}/bpm`, `home/residents/{user}/steps` | replay | no | wristband readings |
| `home/residents/{user}/true_activity` | replay | yes | the dataset's label, for validation only |
| `home/residents/{user}/activity` | ml | yes | the model's estimate |
| `home/twin/residents/{user}/state`, `home/twin/health` | backend | yes | what the twin knows about each resident, data quality |
| `home/twin/alerts`, `home/twin/alerts/active` | backend | no, yes | alert events, the active alerts |
| `home/twin/metrics/{user}/{date}` | backend | yes | a day's care metrics, each with source, provenance and unobserved share |

Residents are `user1` and `user2`. The payloads, the meaning of every field and the timing rules
are in [docs/mqtt.md](docs/mqtt.md). The broker enforces who publishes and reads each topic: every
service logs in as its own user, and the activity model gets no `true_activity`
([docs/broker.md](docs/broker.md)).

## Adding a service

Add it to `docker-compose.yml` and connect it to `broker:1883` with a login: `viewer` if it only
reads, or a user of its own in [`broker/acl`](broker/acl) with the topics it may read and write
(how: [docs/broker.md](docs/broker.md#change-it)). A service in Python can reuse
[`common/bus.py`](common/bus.py): the topics, the message formats and a client that logs in with
`MQTT_USERNAME` and `MQTT_PASSWORD` and reconnects by itself.

## Repository layout

Each service has its own folder and Docker image. What the replay and the model share is in
`common/`, so it exists once: the replay plays exactly the cleaned events the model was trained on.

```text
docker-compose.yml     every service of the system
docs/                  how to use the replay, the model, the backend and the broker (replay.md, ml.md,
                       backend.md, broker.md) and the MQTT contract (mqtt.md)
broker/                the MQTT broker: Mosquitto's config, what each service may read and write (acl),
                       broker-check, Dockerfile
replay/                the replay service: replay.py, Dockerfile, tests/
ml/                    the activity model: training pipeline, model service, Dockerfile
  service/             the model service (python -m ml.service) and the end-to-end smoke check
  model/               the trained model the service runs (4 MB)
  reports/, figures/   how the model was chosen: comparison tables and charts
  tests/               unit tests and the replay -> model chain
  README.md            the ML pipeline: data, features, experiments, training
backend/               the twin: state and rules (twin/), store, service, API, Dockerfile, tests/
frontend/app/          the care portal the backend serves at / (static HTML/JS, no build step);
                       frontend/ itself holds the first dashboard, no longer served
common/                shared by replay and ml: dataset preparation (data.py), sensors.yaml,
                       paths and names (schema.py), MQTT topics and messages (bus.py)
```

Offline tasks of the backend (baselines, evaluating the alert rules on the validation days): `Makefile`,
explained in [docs/backend.md](docs/backend.md#evaluating-the-alert-rules).

Tests: `python -m pytest ml/tests replay/tests backend/tests` (the Python setup is in [ml/README.md](ml/README.md);
the backend's in [docs/backend.md](docs/backend.md)).
