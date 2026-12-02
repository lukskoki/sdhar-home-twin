# The MQTT broker

Every service of the twin talks only through the broker: the replay publishes the home, the model
reads it and publishes its estimates, the backend reads both and publishes the twin. The broker is
Mosquitto 2.1 with its own folder ([broker/](../broker)) and image (`dte-broker`).

Each service logs in as its own user, and [broker/acl](../broker/acl) says what each user may read
and write. The rights follow the "Published by" column of the [MQTT contract](mqtt.md): no service
can publish another's topics, nothing without a login gets in, and the activity model never sees
the dataset's labels (no `true_activity` reaches it, not even when it subscribes to `#`). The
model's inputs are what a real home would have, and the broker enforces it.

## Start and check

```bash
docker compose up -d --build
docker compose exec broker broker-check     # about 5 s
docker compose logs -f broker               # who connects, who is refused
```

`broker-check` logs in as every user and tries only things the broker must refuse, so it never
disturbs the running twin:

```text
broker localhost:1883
  ok    a client without a login is refused
  ok    a wrong password is refused
  ok    replay logs in
  ok    ml logs in
  ok    backend logs in
  ok    operator logs in
  ok    viewer logs in
  ok    ml gets no labels, not even on # (viewer got home/residents/user1/true_activity)
  ok    viewer may not steer the replay
  ok    ml may not steer the replay
  ok    ml may not publish labels
  ok    replay may not publish estimates
  ok    backend may not publish sensor events
  ok    operator may not publish the twin's topics
  info  no message dropped since the broker started
14 of 14 checks passed
```

## Users and rights

| User | Used by | May publish | May read |
| --- | --- | --- | --- |
| `replay` | the replay | `home/replay/clock`, `home/sensors/#`, `home/residents/+/location`, `.../bpm`, `.../steps`, `.../true_activity` | `home/replay/control` |
| `ml` | the activity model | `home/residents/+/activity` | `home/replay/clock`, `home/sensors/#`, `home/residents/+/location`, `.../bpm`, `.../steps` (no labels) |
| `backend` | the twin's backend | `home/twin/#` | `home/replay/clock`, `home/sensors/#`, `home/residents/#` (the labels for its validation view only) |
| `operator` | smoke, prefill, e2e, and you during a demo | `home/replay/control` | `home/#`, `$SYS/#` |
| `viewer` | dashboards, MQTT Explorer, other systems | nothing | `home/#`, `$SYS/#` |

When a right is missing, nothing fails loudly. A subscription is accepted, but delivers nothing from
the topics the user may not read. A message to a topic the user may not write is dropped: an MQTT 5
client that sends it with QoS 1 is told `Not authorized`, and the broker's log does not show it. So
if the messages of a new service never arrive, look at `broker/acl` first.

## Passwords

`docker-compose.yml` gives every user a password, and each service gets its own in `MQTT_USERNAME`
and `MQTT_PASSWORD` (the Python services read them in [common/bus.py](../common/bus.py)). The
defaults are the user names, which is fine on your own computer. To choose others, put them in a
file `.env` next to `docker-compose.yml` (it stays out of git, see [.env.example](../.env.example))
and run `docker compose up -d`:

```text
MQTT_PASSWORD_REPLAY=...
MQTT_PASSWORD_ML=...
MQTT_PASSWORD_BACKEND=...
MQTT_PASSWORD_OPERATOR=...
MQTT_PASSWORD_VIEWER=...
```

The broker writes its password file from these at every start ([broker/entrypoint.sh](../broker/entrypoint.sh)),
so no password is in the image or the repository.

## Connect

| From | Address | Log in as |
| --- | --- | --- |
| a service in docker compose | `broker:1883` | its own user |
| your computer: MQTT Explorer, `mosquitto_sub`, Python, Node | `localhost:1883` | `viewer` (password `viewer`) to watch; `operator` to also steer the replay |
| a browser | `ws://localhost:9001` (MQTT over WebSockets) | the same |
| the broker's own container | `docker compose exec broker mosquitto_sub ...` | by itself: `mosquitto_sub` as viewer, `mosquitto_pub` as operator |

```bash
docker compose exec broker mosquitto_sub -v -t 'home/residents/+/activity'
docker compose exec broker mosquitto_pub -t home/replay/control -m '{"action":"seek","day":53}'
mosquitto_sub -h localhost -u viewer -P viewer -v -t 'home/twin/#'      # Mosquitto's clients on your computer
```

In a browser, with [mqtt.js](https://github.com/mqttjs/MQTT.js):

```js
const client = mqtt.connect("ws://localhost:9001", { username: "viewer", password: "viewer" });
client.on("connect", () => client.subscribe("home/residents/+/activity"));
client.on("message", (topic, payload) => console.log(topic, JSON.parse(payload.toString())));
```

## Delivery

- **QoS 0.** The services publish and subscribe with QoS 0: the broker is on the same computer or
  network, the replay can always play a moment again, and at 3600x QoS 0 costs the least. A message
  is lost only when a connection drops, and every service reconnects and subscribes again by
  itself (common/bus.py), within a few seconds.
- **Retained.** The clock, the labels, the estimates and the twin's state, health, active alerts and
  daily metrics are retained: a new subscriber gets the newest of each at once ([mqtt.md](mqtt.md)
  says which topic is). The broker saves them in the volume `broker-data` every minute and when it
  stops, so they survive a restart of the broker. `docker compose down -v` deletes them.
- **Bursts.** At 3600x the replay sends about 750 events a second. A subscriber that falls behind
  gets up to 20,000 messages queued before the broker drops any (Mosquitto's default is 1,000).
  `broker-check` reports how many were dropped. In our run of the whole system (smoke, the prefill
  of all 15 days at 3600x, e2e) the broker took in 373,598 messages, sent out 691,290 and dropped
  none.

## Watch the broker

The broker reports on itself under `$SYS` (operator and viewer may read it):

```bash
docker compose exec broker mosquitto_sub -v -t '$SYS/broker/clients/connected' \
  -t '$SYS/broker/load/publish/received/1min' -t '$SYS/broker/publish/messages/dropped'
```

## Change it

| To | Do |
| --- | --- |
| change who may do what | edit `broker/acl`, then `docker compose up -d --build broker` and `docker compose exec broker broker-check` |
| add a service with its own user | a `user` block in `broker/acl`, `MQTT_PASSWORD_<USER>` for the broker in `docker-compose.yml`, and `MQTT_USERNAME`, `MQTT_PASSWORD` for the service |
| use another topic prefix (`MQTT_PREFIX`) | the ACL is written for `home`: change it there too |
| use another broker | set `MQTT_HOST`, `MQTT_PORT`, `MQTT_USERNAME` and `MQTT_PASSWORD` of each service, and give that broker the same users and rights |

| File | What |
| --- | --- |
| [broker/mosquitto.conf](../broker/mosquitto.conf) | listeners (1883 MQTT, 9001 WebSockets), logins, persistence, queue limit, log |
| [broker/acl](../broker/acl) | what each user may read and write |
| [broker/entrypoint.sh](../broker/entrypoint.sh) | writes the password file from the environment, then starts Mosquitto |
| [broker/check.sh](../broker/check.sh) | `broker-check` in the image |
| [broker/Dockerfile](../broker/Dockerfile) | the image, from `eclipse-mosquitto:2.1.4-alpine` (the version tested; 2.0 works too) |
