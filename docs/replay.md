# Replay

The replay makes the recorded SDHAR-HOME days look live. It publishes each recorded event on MQTT
when the simulated clock passes its time, together with the clock itself and the activity each
resident was labelled with. Everything downstream (the activity model, the backend, the frontend)
sees the home as if it were happening now, and none of it reads the dataset.

It is the `replay` service of [docker-compose.yml](../docker-compose.yml), with its own folder and
image: the code is [replay/replay.py](../replay/replay.py), the image [replay/Dockerfile](../replay/Dockerfile).
What it shares with the activity model, the dataset preparation and the MQTT topics, is in
[common/](../common).

## Start and watch

```bash
docker compose up -d --build
docker compose logs -f replay
```

On the first start it downloads the replay days from the dataset's GitHub and prepares them (about
245 MB, 20 s). It then logs `273,348 events of days 48-62, speed 60x` and plays from midnight (UTC)
of day 48. Later starts skip the download.

To see what it publishes:

```bash
docker compose exec broker mosquitto_sub -v -t 'home/#'                      # everything
docker compose exec broker mosquitto_sub -v -t 'home/replay/clock'           # the clock
docker compose exec broker mosquitto_sub -v -t 'home/residents/+/location'   # the BLE rooms
```

## What it publishes

| Topic | When | Retained | Payload |
| --- | --- | --- | --- |
| `home/replay/clock` | twice a second (real time) | yes | `{"sim_ts": "2022-06-14T07:30:05.123456Z", "speed": 60.0, "day": 53, "paused": false, "days": [48, 62]}` |
| `home/sensors/{sensor_type}/{sensor_id}` | at the event's time | no | `{"ts": "...", "sensor_id": "c6", "sensor_type": "contact", "room": "kitchen", "value": 0.0, "state": "open"}` |
| `home/residents/{user}/location` | at the event's time | no | `{"ts": "...", "user": "user1", "room": "kitchen", "distance": 1.44}` |
| `home/residents/{user}/bpm` | at the event's time | no | `{"ts": "...", "user": "user1", "value": 71.0}` |
| `home/residents/{user}/steps` | at the event's time | no | `{"ts": "...", "user": "user1", "value": 5210.0}` (count since the band's reset) |
| `home/residents/{user}/true_activity` | when the labelled activity changes, and at every seek | yes | `{"ts": "...", "user": "user2", "activity": "EAT"}` (`null` = not labelled) |

The sensor types, their values and their rooms are listed in
[docs/mqtt.md](mqtt.md#topics). Rooms are `bathroom`, `bedroom`, `hallway`, `kitchen`,
`living_room`, `study`, and `away` for a resident whose BLE tag is not home.

### Periodic or event-based, per sensor

Every sensor and every resident's band and BLE tag has its own topic, and every recorded reading is
one message. None of the streams has a fixed period: the devices report on events or on change. The
gaps between readings, measured on day 49 (median, 10th and 90th percentile, in seconds):

| Stream | Sensors | Kind | Median gap | p10-p90 |
| --- | --- | --- | --- | --- |
| `location` (BLE tag) | 1 per resident | quasi-periodic: a fix every few seconds while the tag is in range | 5 | 2-13 |
| `bpm` (wristband) | 1 per resident | quasi-periodic: about every 30 s while worn | 30 | 25-59 |
| `steps` (wristband) | 1 per resident | event: the band's count, sent now and then while the resident walks | 100 | 31-1245 |
| `movement` (PIR) | 8 | event: motion detected or cleared | 33 | 30-1685 |
| `contact` (door, drawer) | 8 | event: opened or closed | 3018 | 78-6364 |
| `vibration` | 11 | event: vibration detected | 2562 | 144-13520 |
| `power` (smart plug) | 2 | on change of the power drawn | 44 | 8-168 |
| `temperature`, `humidity` | 2 each | on change (beyond the device's threshold) | 1098, 371 | 128-3141, 0-2871 |
| `illuminance` | 2 | on change | 154 | 15-4617 |

The replay keeps each reading's own timestamp: a reading at dataset time T goes out at wall-clock
time t0 + (T - T0) / speed (`run()` in replay/replay.py, re-anchored at every seek, speed change or
pause), checked every 20 ms. Nothing is resampled or aggregated.

`true_activity` is the dataset's ground truth. Use it only in validation views, such as how often
the model is right, and never as the twin's state: a real home would not have it.

## Control it

Publish JSON to `home/replay/control`:

| Payload | Effect |
| --- | --- |
| `{"action": "seek", "day": 53}` | jump to midnight (UTC) of day 53 |
| `{"action": "seek", "ts": "2022-06-14T07:30:00Z"}` | jump to a moment |
| `{"action": "speed", "value": 300}` | simulated seconds per real second (1 = real time, 3600 = a day in 24 s) |
| `{"action": "pause"}`, `{"action": "resume"}` | stop and go on; the clock keeps coming, with `"paused": true` |

From the command line:

```bash
docker compose exec broker mosquitto_pub -t home/replay/control -m '{"action":"seek","day":53}'
```

From code, for example a pause button in the backend (Python, paho-mqtt):

```python
import json
import paho.mqtt.publish as publish

publish.single("home/replay/control", json.dumps({"action": "pause"}), hostname="broker",
               auth={"username": "operator", "password": "operator"})   # only operator may (docs/broker.md)
```

## Timing rules

What a subscriber can rely on:

- Every event is published when the simulated clock passes its `ts`, and the clock after the events
  up to its time. So when a clock message with `sim_ts` T arrives, every event up to T has been sent.
- The clock is retained, so a service that starts late knows the simulated time at once.
- A seek, and the loop back to the first day after the last, publishes the clock first, then each
  resident's true activity at the new moment, then the events from there on. The activity model
  then starts again from the new moment.
- While paused, no events go out; the clock keeps coming with `"paused": true`.
- All times are UTC. The home is in Spain, so show them in Europe/Madrid.

## Configure

Set these in the `environment` of `replay` in `docker-compose.yml`. `REPLAY_SPEED` and
`REPLAY_DAYS` can also be given when starting, such as `REPLAY_SPEED=300 docker compose up -d`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `REPLAY_SPEED` | `60` | simulated seconds per real second (60 = an hour a minute) |
| `REPLAY_DAYS` | `48-62` | the dataset days to play |
| `REPLAY_LOOP` | `1` | start again after the last day (`0` = pause there) |
| `REPLAY_PAUSED` | `0` | `1` = start paused |
| `REPLAY_TRUTH` | `1` | also publish the true activity |
| `REPLAY_FETCH` | `1` | download and prepare missing days on start |
| `MQTT_HOST`, `MQTT_PORT` | `broker`, `1883` | the broker |
| `MQTT_USERNAME`, `MQTT_PASSWORD` | (none; `replay` in docker compose) | the login on the broker ([broker.md](broker.md)) |
| `MQTT_PREFIX` | `home` | the first part of every topic |

Keep `REPLAY_DAYS` within 48-62 when showing how well the twin works. The model was trained on days
1-40 and tuned on days 41-47, so on those days it looks better than it would in a new home.

## Data

The days come from the dataset's GitHub, one zip of about 15 MB per day. The replay also fetches the
day before the first replay day, because a label that starts in the evening runs past midnight and
says what the residents are doing when the replay starts. It prepares them with the same code that
made the model's training data ([common/data.py](../common/data.py)), into two tables
(`events.parquet`, `labels.parquet`) in the volume `replay-data`, so later starts are instant.

The first start needs internet access to `raw.githubusercontent.com`. `docker compose down -v`
deletes the volume, and the next start downloads the data again.

## When something is off

| You see | Check |
| --- | --- |
| no messages at all | `docker compose logs replay`: is it still downloading, or waiting for the broker? |
| the clock moves, but no events | the replay is paused (`"paused": true` in the clock): send `{"action": "resume"}` |
| hours without events from one sensor | the recording has gaps there; the activity model warns about them |
