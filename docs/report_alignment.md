# Report alignment: where the report and the system differ

**Status: proposals for the team to discuss. None of these rows is decided.**

The report (Google Doc) makes claims the system has to deliver. While planning the backend and the
frontend we compared the two. Each row below is a statement in the report that the system either
contradicts or goes beyond, what the system actually does, and a suggested rewording. Please
comment, accept or reject per row; the report's owners decide.

| # | Report says | What the system does | Suggested correction |
|---|---|---|---|
| 1 | "train on 4 weeks, replay on 4 weeks" | Trained on days 1-40 (23 Apr-1 Jun, about 6 weeks), tuned on 41-47 (1 week), replays 48-62 (15 days) | "Trained on 40 days, tuned on 7, replayed on the 15 unseen days 48-62." |
| 2 | "we do not account for sensor drift" | The model drops absolute temperature and humidity because of seasonal drift (74 % of test minutes were outside the training range; macro-F1 0.559 → 0.579), keeps their 15-minute changes, warns about inputs outside the training range and measures drift per day (PSI) | "We do not correct drift, but we avoid features that drift with the season and flag inputs outside the training range." |
| 3 | "no ... outliers" | The model warns about out-of-range inputs; `common/data.py` drops wristband bpm outside 25-230 and repeated rows | "Outliers are only flagged or filtered with simple rules (range check, bpm plausibility), not modelled." Clock skew is still not handled, so that part stays. |
| 4 | "limited time span (no seasonal change)" | There *is* a change of season between training (April-May) and replay (June), and it mattered (row 2) | "Two months only: no full-year seasonality, but the spring-to-summer shift between training and replay is visible and was mitigated." |
| 5 | "missing values are handled in the ML" | The backend also detects house gaps, ambient outages, stale sensors and residents it cannot see, and reports an unobserved share for every metric | "Missing data is handled in two places: the model marks its estimates (UNKNOWN, warnings), and the twin tracks what it could not observe and never counts it as zero." |
| 6 | "digital twin" | Data flows from the home to the model automatically; alerts go to a human, and nothing flows back to the home automatically | By Kritzinger et al. (2018) this is a **digital shadow**. "A digital shadow with a human in the loop; 'twin' is the project name." |
| 7 | "the representation model looks at the classifications en masse and gives us details" | The care metrics come from the model's classifications *and* from observed BLE and wristband data (time out of home, night bathroom visits, steps, heart rate) | "Aggregates the model's classifications and the observed BLE and wristband data into daily care metrics." |
| 8 | "sensors → message broker" | Recorded sensor events are replayed onto the broker | "A replay publishes the recorded sensor events as if live; in a real home a gateway would take its place." |
| 9 | Sensor health (if the report mentions battery or link quality) | The data contract carries neither: the cleaned events have no battery or link-quality fields | Limit sensor health to silences and gaps, and add battery and link quality to the limitations. |
| 10 | Purpose (a): decide when a person needs a different care level (dementia, palliative care) | Metrics and trends only. There is no care-level classifier, and the two residents are not a care population | "Provides the metrics a carer would use; the decision stays with the carer. Not validated on a care population." |
| 11 | Purpose (b): identify when home care is no longer suitable or needed | Not delivered: 15 days, no decline in the data | Move to future work, or "trends could support this with longer data". |
| 12 | Purpose (c): show the impact of a measure in the home | Planned only as an extra (an intervention marker comparing metrics before and after a date). There is no real intervention in the data | If it ships: "shown as a mechanism on an arbitrary date". Otherwise: future work. |
| 13 | Purpose (d): help a carer prepare before a visit | Delivered: alerts, the last days' metrics, data quality | Keep; it could be the demo's storyline. |
| 14 | "programmatic visualization for eventual systems-of-systems design" | A documented machine-readable interface (MQTT `home/twin/...` topics and REST), not a visualization | "A machine-readable interface (MQTT contract) for other systems; the dashboard is the individualized view." |
| 15 | Limitation "universality of sensor layouts" | The dataset has no sensor map: the room of every sensor in `common/sensors.yaml` was inferred from BLE | Add: "the dataset has no sensor map; the rooms were inferred from the data". |
| 16 | Limitations (wearable data) | The wristband sends a step count only now and then while the resident moves (median about 17 steps per reading), so steps per minute are not known. The twin reports the daily step count and heart rate, and no "active minutes" | Add to limitations: "the wristband's step data only supports a daily count; activity intensity per minute (active minutes) cannot be derived from it". |
| 17 | (Visualization; the report does not describe how missing data is drawn) | The trend charts draw a filled point only for a well-observed day (>= 90 % recorded, < 10 % of the metric unobserved), a hollow point for a partly observed one, and a gap where the metric was not computable or more than 50 % unobserved. These thresholds are display conventions chosen by eye, not derived from data; the stored values and the tables are unaffected | If the report shows the trends, say: "partly observed days are drawn hollow and mostly unobserved ones (> 50 %) are left out of the chart; these thresholds are display conventions, not derived from data". |
| 18 | Any accuracy figure (87 %, 84.9 %, 89.7 %, 92.4 %) | Four figures are in circulation; they measure different things on different minutes (table below) | Quote one with its definition, e.g. "the model's best guess is right in 87 % of the labelled minutes of the 15 replay days; counting its 'not sure' (UNKNOWN, 5 %) as wrong, the dashboard shows the right activity in 85 %". Do not quote the 92.4 % of day 49 as the model's accuracy. |
| 19 | (If the report claims night bathroom visits are validated, or that BLE tracks leaving home) | The labels never record a bathroom trip inside labelled sleep, so night bathroom visits cannot be validated with them. BLE "away" covers only ~4 % of labelled OUT HOME minutes; time out of home comes from the hall rule (BLE silent after the hallway): 92 % precision, 93 % recall on the replay days | Add to limitations: "night bathroom visits could not be validated (the labels contain none); time out of home is inferred from BLE silence after the hallway, not observed directly". |
| 20 | Systems of systems (the twin as part of a larger care system) | `GET /api/sos` and `/api/sos/view` describe how the twin would exchange data with a GP, a pharmacy or pill dispenser, a home-care agency, an alarm centre, a family app and a municipality. No partner system is connected: the partners, their interfaces and replies are proposals; only the twin's own topics and routes exist, and the example messages are built from its real outputs | Describe it as a proposed use case, not a working integration: "We propose how the twin would take part as one constituent system (docs/backend.md, System of systems); no partner system was connected or tested." |

## Accuracy figures: which is which

| Figure | Where it appears | What counts as right | Minutes counted | Recording | Comes from |
|---|---|---|---|---|---|
| **87.0 %** ("87 %") | README, docs/mqtt.md, ml/README.md | the model's best guess (its top class, no UNKNOWN threshold) equals the label | 41,091 labelled minutes, UTC days 48-62 (9-23 June), both residents | offline: `ml.compare` runs the model on the recorded events, no replay | ml/reports/run_report.md §4, ml/reports/comparison.md |
| **86.9 %** "best guess right" | validation panel | the same: `model_activity` equals the label, also under UNKNOWN | 41,093 labelled minutes with an estimate in the stored days (Madrid 9-24 June = UTC 9 June 00:00 to 24 June 00:00, the replay's span) | live: the prefill run, replay → MQTT → model service → backend ledger | `GET /api/validation` (backend/validation.py) |
| **84.9 %** "shown activity right" | validation panel | what the dashboard shows equals the label; UNKNOWN counts as wrong | the same 41,093 minutes | the same | the same |
| **89.7 %** "right when the model was sure" | validation panel | the same, only over minutes with status ok | 38,932 of the 41,093 (94.7 %); the other 5.3 % were UNKNOWN | the same | the same |
| **92.4 %** | `docker compose run --rm e2e`, the ML smoke check (docs/ml.md) | the model's best guess equals the label | 2,880 minutes: UTC day 49 (10 June), both residents | live: a fresh run, seeked to day 49 (its first 240 min have a short history) | backend/e2e.py over `GET /api/validation/span`; ml/service/smoke.py |

How they fit together:
- **87.0 % and 86.9 % are the same measurement** made two ways: offline on the recorded events, and
  live through the whole chain. The live service gives the same estimates as the model run offline
  (the smoke check compares all 2,880 minutes of day 49). The 2 minutes' difference in the count
  comes from how a label is attached to a minute at the edge of a labelled interval; it was not
  investigated further.
- **84.9 % is lower because UNKNOWN counts as wrong.** The model withholds 5.3 % of the minutes as
  UNKNOWN (confidence below 0.444); on the 94.7 % it does show, it is right 89.7 % of the time
  (docs/mqtt.md's "90 % of the rest"). Which figure to quote depends on the question: what a carer
  sees (84.9 %), how good the shown activities are (89.7 %), or how good the model is (86.9-87.0 %).
- **92.4 % is one day, not the 15.** The best guess per Madrid day ranges from 69.3 % (19 June) to
  97.3 % (11 June); day 49 is an easy one. The same day inside the prefill run, with history from the
  day before, scores 92.6 %; the e2e check starts afresh at day 49, so its first 4 hours have a short
  history. The e2e check uses 92.4 % only to show that the backend's ledger holds exactly what the
  model service published.
- The model's tuning days 41-47 give 90.6 % (ml/reports/run_report.md §5): not a replay figure.
