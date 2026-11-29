# ml: activity recognition for the SDHAR-HOME twin

This package estimates, every minute, what each of the two residents is doing (one of 19 activities,
or UNKNOWN when the estimate cannot be trusted). It is the machine learning part of the twin and runs
as a Docker service that talks MQTT (how to use it: [docs/ml.md](../docs/ml.md); every topic:
[docs/mqtt.md](../docs/mqtt.md)). The replay that feeds it is in [replay/](../replay), and what the two
share, the dataset preparation, the sensors and the MQTT topics, is in [common/](../common).

Everything is causal: the estimate for a minute only uses events up to that minute, so the twin can
run it during a replay exactly as it would run in a real home.

## Setup and the full pipeline

From the repository root:

```bash
python -m pip install -r ml/requirements.txt       # add ml/requirements-gru.txt for the GRU comparison
./common/download_data.sh                          # SDHAR-HOME, 62 day zips, ~900 MB, into data/raw
python -m common.data                              # -> data/clean/events.parquet, labels.parquet (~1 min)
python -m ml.compare                               # all experiments -> ml/reports, ml/figures (3 min on an M5 Pro)
python -m ml.train                                 # the twin's model -> ml/model (under a minute)
python -m pytest ml/tests replay/tests             # tests (data and model tests skip if those are missing;
                                                   # the HTTP test needs ml/service/requirements.txt and httpx)
```

`python -m ml.compare --quick` runs every experiment on a quarter of the training minutes with faster
settings, only to check that everything works. Set `DTE_DATA_DIR` to keep the data outside the repo.

On macOS, LightGBM needs the OpenMP runtime once per machine: `brew install libomp` (without it,
`import lightgbm` fails with `Library not loaded: @rpath/libomp.dylib`). The twin needs it too,
because `ml.predict` runs the LightGBM model. PyTorch brings its own copy of that runtime, and a
process that loads both LightGBM and PyTorch hangs or crashes, whichever comes first. `ml.compare`
therefore trains the GRU in a process of its own (`python -m ml.gru`) that never loads LightGBM.
Keep the two apart in your own scripts too; the twin needs only LightGBM.

## Running it as a service (Docker)

From the repository root:

```bash
docker compose up -d --build                # the broker, the replay and the model service
docker compose exec broker mosquitto_sub -v -t 'home/residents/+/activity'
docker compose run --rm smoke               # one day at 3600x: estimates on the broker = model offline
```

`python -m ml.service` turns the replay's events into one estimate per resident and minute on
`home/residents/{user}/activity` and serves HTTP on port 8010 (`/docs`). Its image is `ml/Dockerfile`
(packages in `ml/service/requirements.txt`), built from the repository root because it also needs
`common/`. How to use it: [docs/ml.md](../docs/ml.md).

## Using it in the twin (Python)

```python
from ml.predict import ActivityModel, OnlinePredictor

model = ActivityModel.load()                 # ml/model/model.txt + meta.json
live = OnlinePredictor(model)

# for every replayed event (same columns as data/clean/events.parquet):
live.add_event(ts, sensor_id, sensor_type, room, value, state)

# once per simulated minute:
for est in live.step(now):
    print(est["user"], est["activity"], est["confidence"], est["status"], est["warnings"])

live.reset()                                 # when the replay jumps to another day
```

`live.step_minutes(minutes)` does several minutes at once, with the same estimates (a fast replay
passes several minutes between two clock messages). `model.predict_frame(events, minutes)` gives
the same estimates for many minutes at once (a table).
Each estimate has:

| field | meaning |
| --- | --- |
| `activity` | what the twin shows: one of the 19 activities, or `UNKNOWN` |
| `model_activity` | the model's best guess, also when `activity` is `UNKNOWN` |
| `confidence` | probability of `model_activity` |
| `group` | a coarser group (FOOD, HYGIENE, LEISURE, ...), more reliable than the exact activity |
| `top3` | the three most likely activities |
| `status` | `ok`, `low confidence` (shown as UNKNOWN) or `no data` (nothing arrived for 30 min) |
| `warnings` | data the twin should not trust: a silent wristband or BLE tag, a sensor silent far longer than ever in training, inputs outside the training range |

The event format and the details are in the docstring of [`predict.py`](predict.py).

## How the data is split

| days | dates (2022) | used for |
| --- | --- | --- |
| 1-40 | 23 Apr - 1 Jun | training |
| 41-47 | 2 Jun - 8 Jun | every choice: model, features, smoothing, UNKNOWN threshold, early stopping |
| 48-62 | 9 Jun - 23 Jun | test, computed once; these are the days the twin replays |

Splitting by day matters: a random split of minutes puts almost identical neighbouring minutes in
train and test and overestimates the scores (measured in experiment `leakage`).

## What is compared

| experiment | question | lecture |
| --- | --- | --- |
| `features` | absolute temperature/humidity, or only their 15-minute changes (seasonal drift)? | 6 |
| `models` | hour-of-day baseline, logistic regression, random forest, LightGBM, GRU, and the dataset authors' predictions | 4 |
| `representations` | time snapshot vs sliding windows vs time series (GRU) | 3 |
| `sources` | which data sources matter: time, BLE room, ambient sensors, wristband | 3 |
| `weights` | class weights for rare activities (TAKE MEDS is 87 minutes in 62 days) | 4 |
| `smoothing` | HMM forward filter (causal, the discrete Kalman filter) vs Viterbi (offline) | 3 |
| `per_resident` | one model for both residents or one each (fairness) | 6 |
| `leakage` | random split of minutes vs split by day | 3 |
| `retraining` | static model vs retrained every week (what-if, offline) | 5 |
| `validation` | UNKNOWN for low confidence, an activity never seen in training, out-of-range inputs, cross-model disagreement, silent sensors, coarser groups, feature importance | 5, 6 |
| `degraded` | a sensor fails during the test days: how much accuracy drops and whether the twin warns | 6 |
| `masked_room` | estimate the BLE room from the other sensors and compare (masked sensor) | 6 |
| `drift` | accuracy per day (error-based drift) and PSI per day (P(X) drift) | 6 |

Results: [`reports/comparison.md`](reports/comparison.md) (tables) and [`figures/`](figures) (charts),
both made by `python -m ml.compare`. In the full run LightGBM was chosen on the validation days and
scores 87.0% accuracy and 0.579 macro-F1 on the test days (the dataset authors' own predictions:
72.5% and 0.248). The twin's model in [`model/`](model) is that LightGBM, made by `python -m ml.train`.

## Files

| file | what |
| --- | --- |
| `schema.py` | the days of each split, the 19 activities, where the model and the reports go |
| `features.py` | the features, one row per resident per minute (same code offline and live) |
| `buffer.py` | the rolling event buffer the live predictor builds features from |
| `dataset.py` | feature table, labels, split, class weights |
| `models.py`, `gru.py` | the compared models |
| `hmm.py` | transition matrix, forward filter, Viterbi |
| `validation.py` | UNKNOWN threshold, range check, staleness, silent sensors, PSI |
| `metrics.py` | accuracy, macro-F1, F1 of EAT and TAKE MEDS, accuracy within 10 minutes |
| `compare.py`, `report.py` | the experiments, tables and figures |
| `train.py`, `predict.py` | the twin's model and how the twin calls it |
| `service/` | the model service (`core.py`, `mqtt.py`, `api.py`) and the end-to-end check (`smoke.py`) |
| `Dockerfile` | the model service's image, built from the repository root |

Shared with the replay, in [common/](../common): `data.py` (raw zips -> one clean event table and
activity intervals), `sensors.yaml` (the 33 ambient sensors: type, room, object; the dataset has no
map, so it was inferred from BLE), `schema.py` (data paths, residents, rooms, time format) and `bus.py`
(the MQTT topics and messages).
