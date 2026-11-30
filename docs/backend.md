# Backend and dashboard

The backend is the twin's representation model. It reads everything on `home/#`, keeps the
twin's state with a pure `transition(state, message)`, stores the history in SQLite, and serves the
dashboard and a REST/WebSocket API on port 8020. It is the `backend` service of
[docker-compose.yml](../docker-compose.yml): the code is in [backend/](../backend), the dashboard
in [frontend/](../frontend).

Status: slices S1-S2 of 5 are done: the state, data quality, the "now" tiles, alerts and the
`home/twin/...` MQTT contract. Coming next: S3 daily care metrics and prefill, S4 trends, S5 validation.

## Start and look

```bash
docker compose up -d --build
open http://localhost:8020          # the dashboard (times in Europe/Madrid)
curl localhost:8020/api/state       # the same state as JSON; API docs at http://localhost:8020/docs
```

| Request | Answer |
| --- | --- |
| `GET /api/state` | residents (BLE room with provenance, "not detected" and its reading, the model's estimate, the wristband), data quality (open causes, stale sensors, every sensor) |
| `GET /api/status` | messages read, bad messages, labels seen, broker connection, the database |
| `GET /api/limits` | every limit the rules use, and where it comes from |
| `GET /api/alerts` | the active alerts and the recently resolved ones; `?status=resolved` (or `active`, `expired`, `closed`) for the stored history |
| `WS /ws` | pushes the state whenever it changes (at most twice a real second) |

## What the twin knows

Every value has a **provenance**: *observed* (from a message), *estimated* (inferred: the activity
model's estimate, or "away" read from a BLE silence that began in the hallway) or *unknown* (the
twin can't vouch for it; the last observed value is kept for display only).

| Part | What | Rule |
| --- | --- | --- |
| resident room | the BLE room, `away` included (observed: "away · BLE") | a BLE row sets it |
| not detected | no BLE row for 1000 s (learned on days 1-40) | the hall rule: after the hallway or `away` → *likely out* (location `likely_out`, estimated: "likely out · last seen hallway"; never "away"); else *last seen inside* (unknown), which becomes *BLE lost* after the resident's longest training sleep |
| activity | the model's estimate per minute, stored as estimated (status ok) or unknown | never observed; a retained estimate from before the run, or one older than the current one, does not replace it |
| sensors | last value (door, motion and vibration as their state text), last seen | stale when silent for its limit |
| house gap | nothing from any source for 30 min (the model's "no data") | estimates become unknown, sensor values unknown |
| ambient outage | no ambient sensor for 30 min while BLE or a wristband still report | sensor values unknown |
| runs | a new run at the first clock, and when the clock goes back or jumps more than 6 h (a seek or the loop) | everything unknown again |

**Root cause, not symptoms.** While a house gap or an ambient outage is open, no sensor is flagged
stale. The outage is the one cause, and the dashboard shows it once instead of 33 silent
sensors. Afterwards a sensor's silence counts from the end of the outage.

**Labels stay apart.** `true_activity` goes to the `truth` table for the validation view and
nowhere else. `transition()` raises if it gets one, and a test checks that the state is the same
with or without the labels.

Every limit, and how the backend's conditions compare with the model's, is in
[mqtt.md](mqtt.md#mlmodelmetajson-as-an-interface).

## Alerts

Alerts are for a person to act on; the twin never acts itself. Each one has a confidence (normal or
low, with reasons) and holds itself back when the twin could not observe. The full list of kinds and
the MQTT payload are in [mqtt.md](mqtt.md#the-twins-topics).

**Meals and medication.** `python -m backend.baselines` learns the usual windows from the labels of days
1-40, with the old shadow's rules (D1). The rules: start times on a 60-minute circular histogram in local
time; clusters split at empty bins; the first start per day; support = days with an occurrence /
evaluable days; window = P10-P90. A routine is monitored only with at least 50 % support.

It must also be **monitorable**: on at least 50 % of its training days with an occurrence, the labelled
activity lasted long enough to meet the seen rule below (5 EAT minutes, 1 TAKE MEDS minute, counted on
the minute grid as the evaluation counts them). An activity that is usually shorter than the seen
rule can never be confirmed, so watching it would only ever suppress or raise. This rule was decided
on days 1-40 only; `baselines.json` records each routine's `monitorable_share` and `monitored_reason`.
Five routines are monitored:

| Routine | Window (Madrid) | Support | Monitorable share |
|---|---|---|---|
| user1 lunch | 14:56-15:27 | 72 % | 100 % (median 34 min) |
| user1 dinner | 21:26-22:42 | 82 % | 100 % (median 35.5 min) |
| user2 breakfast | 08:08-11:53 | 80 % | 90 % (median 12 min) |
| user2 dinner | 21:28-22:35 | 64 % | 100 % (median 41 min) |
| user2 evening medication | 22:51-01:42 | 77 % | 87 % (median 1 min) |

user1's breakfast (05:56-05:59, 64 % support) is not monitored: *too short to confirm*, only 24 % of
its occurrences last 5 labelled minutes (median 3 min, IQR 3-4). No other routine changed with this
rule.

user1 takes medication at irregular times (no cluster reaches 50 %), so the twin does not watch it.

For each day's window (start → window end + 60 min) the twin counts the minutes the model *shows*
the activity with status ok (`activity`, never `model_activity` under UNKNOWN). It needs 5 for a meal
and 1 for a dose. The outcomes:

- **Seen:** at least that many minutes.
- **Suppressed:** some stretch the twin could not observe lasted that long. That means a house gap, an
  ambient outage, the resident likely out, BLE lost, the location unknown, or no estimate from the
  model at all.
- **Raised:** otherwise. The confidence is low if a shorter unobserved stretch, minutes the model was
  unsure about, "last seen inside", or a stale sensor in a room the resident was in touched the window.

A raised alert resolves if the activity is seen later, up to the midpoint to the next window of the
same kind. Otherwise it stays active until the next day's window opens, then expires.

**Unobserved suppresses; uncertain raises with low confidence.** This is the principle behind the
outcomes above. It is the same split the twin makes everywhere between *unknown* and *estimated*:

- **Unobserved** means the twin had no data to judge from: a house gap, an ambient outage, the
  resident out of range (likely out, BLE lost, location unknown), or no estimate from the model at
  all. It cannot tell whether the meal or dose happened, so it stays silent.
- **Uncertain** means the data was there and the model looked, but could not decide (status not ok).
  The missing confirmation is then real information about a home the twin could see. So the alert is
  raised, marked low confidence, with the reason ("model unsure for N min").

The old shadow had no "model unsure" status, so this case is new. A window is also judged when the
model's estimates have caught up with its deadline, not one clock tick after it. At 3600× one clock
message moves 30 minutes, before the model has sent those minutes. Without estimates for 2 h after
the deadline, the missing minutes count as unobserved.

## Evaluating the alert rules

Alert-rule decisions are made on the **validation days 41-47 only**. The baselines come from days
1-40; days 48-62 are the model's test days and what the replay shows.

```bash
make eval-validation   # python -m backend.evaluate on days 41-47; as often as needed
make eval-test         # days 48-62: once per frozen rule version
```

Each needs the cleaned dataset of its days, kept apart from `data/` (the ml tests take `data/clean/` to
be all 62 days). For the validation days: put `DAY_41.zip` ... `DAY_47.zip` in
`data/validation/raw/SDHAR-HOME/`, then run `DTE_DATA_DIR=data/validation python -m common.data`. The
test days work the same way (`TEST_DATA=...`). The model must be importable (LightGBM).

The evaluation runs the same code as the live twin. The recorded events go through the replay's
message format with a clock every 30 simulated seconds. The model's estimates come from `ml.predict`
on the same events, which is what the live service computes. Everything goes through `parse()` and
`transition()`. Each judged window is then compared with the labels over its span:

- **False alert:** raised, but the labels show the activity happened (at least the seen rule's
  minutes).
- **Correct alert:** raised, and the labels show it did not happen.
- **Miss at home:** the labels show it did not happen while the resident was home the whole span,
  but the twin confirmed it or suppressed it.

The rules are **frozen** in `backend/config/frozen_rules.json`, as a hash of the rule code, the
settings, the baselines and the model's limits (`backend/rules.py`). `backend/tests/test_rules.py`
fails when a rule changes without being re-validated and re-frozen. `make eval-test` refuses unfrozen
rules, and refuses a rule version it has already scored (`backend/reports/test_runs.json`, in git).

Days 41-47, rules `afde6e4ed388`
([report](../backend/reports/alerts_validation_afde6e4ed388.md)): 34 windows.

| | windows | confirmed (not in the labels) | suppressed (likely out) | raised low | false alerts | correct alerts | misses at home |
|---|---|---|---|---|---|---|---|
| all five routines | 34 | 25 (4) | 7 | 2 | 0 | 2 | 1 |

There were no false alerts. Both raised windows were right: user2 took no dose on 2 June and ate no
breakfast on 3 June. The one miss at home is user2's dose on 5 June, which the model "confirmed"
although the labels have none. The previous version, `07f01d08498f`
([report](../backend/reports/alerts_validation_07f01d08498f.md)), also watched user1's breakfast: 7
more windows, 6 of them suppressed as likely out and 1 confirmed. That routine is 3-4 labelled minutes
right before leaving the house, which led to the monitorability rule above. The other routines'
results are identical in both versions.

**Data alerts.** These are no data from the home, ambient sensors silent, a stale sensor, and a resident
not detected for longer than their longest training sleep. Each resolves when its gap ends. A stale
sensor's alert is "explained by" a house gap or ambient outage that starts later.

## History (SQLite, volume `twin-data`)

| Table | Rows |
| --- | --- |
| `runs` | one per run: simulated start, wall-clock start, last simulated time |
| `ledger` | one per resident and simulated minute: what the twin saw at the end of the minute (room, provenance, detection, house gap, ambient outage, wristband alive, steps, heart rate) and the model's estimate for that minute |
| `health` | every gap: house gap, ambient outage, not detected, stale sensor (start, detected, end) |
| `alerts` | every alert with its status (active, resolved, expired, closed) and resolution |
| `occurrences` | every judged routine window: seen, suppressed or raised, with its reasons |
| `truth` | the dataset's labels, for validation only |

The ledger is what the daily care metrics (S3) will be computed from.

## Learned limits

`python -m backend.baselines` writes [backend/config/baselines.json](../backend/config/baselines.json)
from days 1-40 only. It needs the cleaned dataset (`python -m common.data` on the dataset's zips; days
1-40 are enough). With only those days, keep them out of `data/`, because the ml tests take any
`data/clean/` to be all 62 days: for example `DTE_DATA_DIR=data/train-only python -m common.data`,
then `DTE_DATA_DIR=data/train-only python -m backend.baselines`. It learns only what the model does not judge: the "not detected" limit (the
valley of the BLE gap histogram, 1000 s) and each resident's longest labelled sleep. Both
reproduce the old shadow's values exactly.

## Reused from the old shadow

The rules are ported from `dte-sdhar-shadow` (`shadow/state.py`, `transition.py`, `fidelity.py`).
What changed because the contract changed:

- Residents are `user1`/`user2` and rooms are English (`hallway`, `living_room`); `away` is an observed BLE location (the old shadow read the raw `not_home` as "not detected").
- Contact `0` means open here (`1.0` in the old repository), so the twin keeps the state text (`"open"`) and no rule reads the number.
- There are no replay start/end messages and no fast-forward flag. Runs come from the retained clock (twice a real second) and the seek rule.
- The model has 19 activities, a status and warnings (instead of 6 classes and a score). Its warnings are shown verbatim, never parsed.
- No battery or link-quality rules: the bus does not carry them.
- The limits come from ml/model/meta.json and baselines.json, not from the old settings.yaml.
- Copy-on-write instead of a deep copy per message: about 47,000 messages per second.

## Tests

```bash
python -m pytest backend/tests        # transition, limits, messages, service/API; one recorded day if the dataset is there (DTE_DATA_DIR)
```
