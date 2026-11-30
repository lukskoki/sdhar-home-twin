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
