# GenAI log: backend and frontend

What Claude (Claude Code, model Claude Opus 5.5) did for the backend and the frontend, what Alex
decided, and what was checked. One section per session, newest last.

## Session 1: 30 Nov 2026, plan and slice S1

### What Claude did
- Read README.md, docs/mqtt.md, docs/replay.md, docs/ml.md, ml/README.md, ml/reports/run_report.md and
  common/, and the old repository's shadow (state.py, transition.py, fidelity.py, alerts.py,
  routines/, config/settings.yaml).
- Wrote a plan with every open decision as a question with options and a recommendation, a
  file-by-file reuse table for the old shadow, and the report-alignment list
  (docs/report_alignment.md).
- Found on its own: the bus carries no battery or link quality (so those health rules cannot be
  ported); the model's silence limit has a 60-minute floor that is in code, not in meta.json; the
  old "longest sleep" of user1 (14 h) was a labelling gap cut at `MAX_LABEL_HOURS`, not a night.
- Implemented S1: backend/twin (limits, messages, state, fidelity, transition, views), the store,
  the service, the API with the WebSocket, backend.baselines (not-detected limit, sleep caps), the
  Docker service, the first dashboard (now tiles, data quality) and 53 tests.

### What Alex decided
| # | Decision |
|---|---|
| D1 | Meal and medication windows learned from labels of days 1-40 with the old shadow's rules (60-min bins, ≥ 50 % support, P10-P90 of the first start per day, grace 60 min, seen ≥ 5 EAT / ≥ 1 TAKE MEDS minutes counting only the shown `activity` with status ok, seen-later up to the midpoint to the next cluster). |
| D2 | One set of limits: whatever the model also judges is read from ml/model/meta.json at startup, never copied; meta.json is a documented interface with a test. |
| D3 | Battery and link quality dropped and stated as a limitation. |
| D4 | Own static dashboard (no Grafana), built panel by panel, Chart.js vendored with its licence. |
| D5 | Daytime metrics per Madrid calendar day; nights 20:00-10:00 belong to the morning's date; night bathroom visits only between sleep onset and final wake-up; no onset → "not computable". |
| D6 | Daily rows keyed by (resident, local date) with run_id and coverage; replaced only by a run with at least as much coverage; a prefill command plays 48-62 once. |
| D7 | Time out of home and night bathroom visits from BLE (debounced 1 min), the model's OUT HOME only as a cross-check; every metric shows its source and provenance. |
| D8 | Intervention marker is an extra. |
| D9 | An ambient outage (ambient silent while BLE or a wristband report) suppresses per-sensor stale like a house gap, and both show as one cause. |
| D10 | Vertical slices S1-S5, each committed, pushed and working; draft PR after S1. |
| D11 | Report alignment goes to docs/report_alignment.md as proposals, none decided. |

### Where Claude deviated from a decision, and why
- **D9, the ambient-outage limit.** The decision said the model does not judge this condition, so
  the backend should learn its own limit on days 1-40. The model does judge it:
  `ml/validation.py` warns "no ambient sensor event for N min" when the ambient sensors are silent
  for `stale.ambient_min` (30 min) while other sources still report, which is exactly the
  condition. Following D2 ("applied to every condition both services judge"), the backend reads
  `stale.ambient_min` from meta.json instead of learning its own. **Alex to confirm or revert.**

### What was checked
| Check | By | Result |
|---|---|---|
| `python -m backend.baselines` on days 1-40 reproduces the old shadow's values | Claude | not detected 1000 s (old: 1000 s); sleep cap user1 41,552.7 s (old: 41,552.7 s) |
| Unit tests `python -m pytest backend/tests` (with the days 1-40 data) and the ml and replay suites | Claude | 53 passed; all suites together 68 passed, 15 skipped |
| Speed of transition() on a recorded day | Claude | ~47,000 messages/s (a 3600× replay needs ~800/s) |
| docker compose with replay, ml and backend; state at 600× | Claude | user1 "away (estimated)" by the hall rule while the model says OUT HOME 0.99; user2 observed in the bedroom, model says SLEEP |
| The dashboard renders, WebSocket pushes live | Claude | found and fixed: plain uvicorn had no WebSocket library |
| The plan, the decisions, the deviation above | Alex | to do |

## Session 1, continued: 30 Nov 2026, slice S2

### What Alex decided
- The ambient-outage limit from meta.json (D2) is accepted as logged.
- BLE "away" and the hall rule's inference must never both read "away": "away · BLE" (observed) vs
  "likely out · last seen hallway" (estimated), with a test for each case.
- Remove the scratch compose override (it was in Claude's scratchpad, never in the repository or a
  commit; checked with `git log --all --name-only`). Alex stopped the old broker, so the stack runs
  from the plain docker-compose.yml again.

### What Claude did
- The hall rule's inference got its own location value (`likely_out`), and the state carries a
  `location_label` that the tiles and the MQTT topics use. Four tests cover the wording cases.
- S2: the routine windows in `backend.baselines` (ported clustering, local time), the alert engine
  (`backend/twin/alerts.py`, ported occurrence life cycle plus data alerts), the alert and occurrence
  tables, the `home/twin/...` MQTT contract (`backend/publish.py`, docs/mqtt.md), `GET /api/alerts`,
  and the alerts panel. 24 new tests.

### Choices Claude made in S2 (for Alex to review)
| Choice | Why |
|---|---|
| A window is judged when the model's estimates have reached its deadline, not one clock tick after it (wait at most `estimate_wait_s` = 2 h) | At 3600× one clock message moves time 30 minutes before the model has sent those minutes; judging on time alone would raise alerts for meals the model was about to report |
| Minutes the model is unsure about lower the confidence, never suppress; minutes with no estimate at all count as unobserved | Justified by principle (see the S2 review below): unobserved suppresses, uncertain raises with low confidence. *Correction:* first justified here by a look at days 48-52, the model's test days, which should not have been used for a rule decision |
| A raised routine alert stays active until the same routine's next window opens, then expires (kept in the history) | First built to expire at the seen-later horizon: the breakfast alert of 11 June then lived 50 simulated minutes, too short for a carer to see |
| An ambient outage also counts as unobserved time for a window | The kitchen and dining sensors that show a meal are silent, so the model is blind |
| A not-detected-long alert is not raised during a house gap | The house gap explains the BLE silence (root cause) |
| The publisher sends the per-minute topics at most twice a real second | At 3600x, sending every simulated minute would flood the broker |

### What was checked
| Check | By | Result |
|---|---|---|
| `python -m pytest backend/tests` | Claude | 80 passed (1 skipped without the dataset) |
| Days 48-52 at 3600×: every judged window against the labels | Claude | 12 seen, 17 suppressed (resident out per the labels, or user1's day without BLE), 2 raised: user1 slept through breakfast on 11 June (correct alert); user2's notice on 13 June is a **false alert**, because the labels show the dose was taken and the model missed it. *Correction:* Claude first reported both as matching the labels |
| `mosquitto_sub -t 'home/twin/#'` | Claude | resident state, health and the active alerts arrive, retained |
| Dashboard with the breakfast alert of 11 June | Claude | renders; live over the WebSocket |
| The ML service's warning "wristband silent for inf min" after a seek | Claude | shown verbatim as designed; the "inf" is the ML service's text, reported to its owner, not changed here |
| The S2 choices above | Alex | to do |

## Session 1, continued: 30 Nov 2026, review of S2 and the validation of the alert rules

### What Alex decided
- S2 choices 1 (judge when the estimates have caught up) and 3 (an alert stays active until the next
  window opens) are accepted.
- Choice 2 keeps its rule, but is justified by principle, not by a replay result: **unobserved (no
  data) suppresses; uncertain (data, model unsure) raises with low confidence.**
- The 13 June medication notice is a **false alert**: the labels say the dose was taken. Claude had
  called it a match; the framing is corrected here, in docs/backend.md and in the PR.
- Days 48-62 are the model's test days. From now on alert-rule decisions are made on days 41-47
  only, with an offline evaluation; the rules are frozen after it, and 48-62 is evaluated once per
  rule version, guarded.

### Days 48-52 were already looked at
Before this rule, Claude played days 48-52 (test days) at 3600× and compared every judged window with
the labels. That look shaped choice 2: an earlier version, where unsure minutes counted as unobserved,
suppressed a medication window there. So days 48-52 are no longer untouched for choice 2. The rule is
kept anyway, because:
- it now follows from a principle the twin already applies to every value (unknown vs estimated),
  not from that result;
- the alternative ("unsure is unobserved") contradicts that principle. With a 1-minute seen rule, a
  single unsure minute would make a medication window impossible to judge, whatever the days;
- on the validation days 41-47 (below) the rule raised 2 windows, both low confidence and both
  correct, with no false alert.
When the test days are scored (`make eval-test`), that report has to say that days 48-52 were looked
at during S2. The 13 June false alert is part of those days.

### What Claude did
- Corrected the framing in docs/backend.md (principle, false alert) and replaced the 48-52 numbers
  there with the validation results.
- `backend/evaluate.py`: the alert rules offline on recorded days. The recorded events go through the
  replay's message format; the model's estimates come from `ml.predict` on the same events; both
  run through `parse()` and `transition()`. Each window is then scored against the labels: confirmed,
  suppressed by reason, raised normal/low, false alerts, correct alerts, misses at home.
- Prepared days 41-47 as their own dataset (`DTE_DATA_DIR=data/validation`, not in git) and ran it.
- `backend/rules.py`: the rule version, a hash of the rule code, settings, baselines and the model's
  limits. It was frozen in `backend/config/frozen_rules.json` as `07f01d08498f`, and a test fails when
  the rules change. The first frozen version, `bfbf47f6ab5b`, was replaced before commit: the only
  change was alerts.py's docstring (now the principle), and the results were identical.
- `make eval-test` (`python -m backend.evaluate --final`) for days 48-62. It refuses unfrozen rules
  and a version it has already scored (`backend/reports/test_runs.json`). It has not been run.

### What was checked
| Check | By | Result |
|---|---|---|
| Days 41-47, rules `07f01d08498f` ([report](../backend/reports/alerts_validation_07f01d08498f.md)) | Claude | 41 windows: 26 confirmed (4 not in the labels), 13 suppressed (all "likely out"), 2 raised (low), **0 false alerts**, 2 correct alerts, 1 miss at home (user2's dose on 5 June "confirmed" by the model without a labelled dose) |
| Observation for Alex, not acted on | Claude | user1's breakfast (window 05:56-05:59) is 3-4 labelled minutes right before leaving: 6 of its 7 windows are suppressed as likely out, and the 5-minute rule could not confirm it even when the labels show it. A rule change would be decided on 41-47 and re-frozen |
| `python -m pytest backend/tests` | Claude | 87 passed, 1 skipped (the guard, the freeze and the scoring definitions have tests) |
| The validation results and the open observation | Alex | reviewed; decided a general monitorability rule (next section) |

## Session 1, continued: 30 Nov 2026, monitorability rule

### What Alex decided
- user1's breakfast gets **none** of the three one-off fixes (leave it, lower its minimum, drop it).
  Instead a **general monitorability rule** in the baselines, decided on training days 1-40 only: a
  routine is monitored only if, on at least 50 % of its training days with an occurrence, the
  labelled activity lasted long enough to meet the seen rule (>= 5 EAT minutes / >= 1 TAKE MEDS
  minute).
- Reason: a routine whose activity is usually shorter than the seen rule can never be confirmed, so
  watching it can only suppress or raise. That is a property of the routine, learned from the training
  labels, not a tuning of one routine against the validation days.
- Each routine's monitorability share and reason are recorded in baselines.json and the report; the
  rules are re-validated on 41-47 and frozen as a new version.

### What Claude did
- `backend/baselines.py`: `occurrence_minutes` (labelled minutes per occurrence on the minute grid,
  the same count as the evaluation's "happened"; the activity's labels starting in the cluster cycle,
  joined) and `monitorability`; `min_monitorable_share: 0.5` in settings.yaml. baselines.json gains
  `monitorable_share` and `monitored_reason` per routine.
- `backend/evaluate.py`: the report lists every routine with its monitorability share and reason.
- Tests: `backend/tests/test_baselines.py` (grid counting, joined labels, too short vs long enough, the
  shipped baselines carry the fields).
- Re-ran `make baselines` (days 1-40) and `make eval-validation` (days 41-47); froze `afde6e4ed388`.
  `frozen_rules.json` keeps the previous version and why it was superseded.

### What was checked
| Check | By | Result |
|---|---|---|
| `make baselines` on days 1-40 | Claude | only user1-eat-1 changes: monitored → not monitored, "too short to confirm: only 24 % of occurrences last >= 5 labelled EAT min (median 3 min, IQR 3-4)". Every other field of baselines.json is unchanged. The other monitored routines' shares: user1 lunch 100 %, user1 dinner 100 %, user2 breakfast 90 %, user2 dinner 100 %, user2 medication 87 %. No unmonitored routine would have become monitored (all fail on support) |
| Days 41-47, rules `afde6e4ed388` ([report](../backend/reports/alerts_validation_afde6e4ed388.md)) | Claude | 34 windows: 25 confirmed (4 not in the labels), 7 suppressed (all "likely out"), 2 raised (low), **0 false alerts**, 2 correct alerts, 1 miss at home. Identical to `07f01d08498f` minus user1's breakfast (7 windows: 1 confirmed, 6 suppressed) |
| `python -m pytest backend/tests` | Claude | 92 passed, 1 skipped |
| The new rule and its results | Alex | to do |

## Session 1, continued: 30 Nov 2026, slice S3 (daily care metrics, prefill, metrics panel)

### What Alex decided (earlier, applied here)
D5 (Madrid calendar day; the night 20:00-10:00 belongs to the morning's date; "not computable", never
0), D6 (daily rows by resident and local date with run and coverage; replaced only by a coverage at
least as high; a prefill command), D7 (sources per metric; time out of home from BLE away plus the
hall rule, the model's OUT HOME only as a cross-check; bathroom visits from BLE with a 1-minute
debounce; source and provenance shown everywhere).

### What Claude did
- The debounced room in the transition: a BLE room becomes the "settled" one after 60 s without a
  break, and is left after 60 s elsewhere; checked when the room changes and at every minute mark, so
  a 70-second visit between two minute marks still counts. The ledger records it (`settled_room`);
  existing databases get the column on start.
- `backend/twin/metrics.py`: pure functions from ledger rows to a resident's day: sleep (onset,
  final wake-up, hours), night bathroom visits, meals, medication (with the alerts' judgement of the
  usual window), time out of home (observed and estimated parts, the model's OUT HOME as a cross-check),
  steps, active minutes and heart rate. Each has source, provenance, unobserved share and a note.
- The `daily` table with the coverage guard (an SQL upsert that only replaces when the new coverage
  is at least the old). The service recomputes today and yesterday every 30 simulated minutes, and
  the old run's days once more when a run ends.
- `GET /api/metrics`, `metrics_version` on the WebSocket, `home/twin/metrics/{user}/{date}` (retained).
- `backend/prefill.py` and `docker compose run --rm prefill`: plays the replay's days once at 3600×,
  then puts the replay back.
- The "Daily care" panel: a day picker, one table per resident, each value with its source, a
  provenance badge, an unobserved-share bar, and its note ("at least", "not computable: ...").
- Tests: `backend/tests/test_metrics.py` (no data is never 0, the Madrid day across 22:00 UTC, sleep
  onset and wake-up, unsure minutes, a night without an observed onset, a recording that starts asleep,
  bathroom visits only inside the sleep span, the 30-second flicker, the 70-second visit, leaving
  needs a minute elsewhere, time out split, house gap, the wristband out of home, the coverage guard,
  the migration), and service/API/publish tests (the days with and without labels are identical).

### Choices Claude made in S3 (for Alex to review)
1. **Sleep onset and wake-up must be seen.** The model must have given a sure estimate within 30
   minutes before onset (and after wake-up); otherwise the night is "not computable". Without this, a
   recording that starts at midnight while the resident sleeps would report onset 00:00.
2. **Minutes the model is unsure about never break a sleep run or a meal**, but they count as
   unobserved. The same principle as the alerts: uncertain is not "awake".
3. **A sleep run needs 30 SLEEP minutes**, so an evening doze from 20:00 counts as onset only if it
   lasts 30 min. The night is the first to the last such run.
4. **Out of home without wristband data** is left out of the wristband's span instead of counting as
   unobserved: the band may only report at home. The note says how many minutes.
5. **Active minute = at least 60 steps placed in the minute** (a slow walk). No data behind it; in
   settings. With this band it is a weak metric: readings come about once a minute with a median of
   about 17 steps, so most days have 0-8 active minutes. Keep, change the threshold, or drop it?
6. **Steps from the band's daily count** (found while checking the prefill, see below).
7. **Not done from the plan:** the count of minutes with the model's "short history" warning (it
   would parse the model's sentences, which the twin never does), and the medicine drawer (c2) as
   supporting evidence for doses.

### What was checked
| Check | By | Result |
|---|---|---|
| `python -m pytest backend/tests` | Claude | 124 passed, 1 skipped |
| `docker compose run --rm prefill` (days 48-62 at 3600×) | Claude | 377 s; 32 resident-days stored, 15 dates at >= 90 % coverage (9-23 June). The first date has 92 %: the replay starts at midnight UTC, 02:00 in Madrid. Replay back at day 53, 60×, as before |
| The first prefill's numbers, by hand | Claude | **Found a bug: "0 steps" on days without step data.** user1 had heart rate all day on 15 June but no step reading, and showed 0 steps. The raw data showed why: the counter is a daily count that resets at local midnight and only sends while the resident moves, and a jump after days of silence (user1, 14 June: 7,925 after 4.7 days) was booked as one minute's steps. Fixed: steps = the band's daily count; a difference is placed in a minute only after a reading at most 2 min old; a day without a reading above 0 is "not computable" |
| Steps against the raw counter | Claude | after the fix, the stored steps equal the counter's daily maximum (pandas on the replay's events, Madrid dates) for all 30 complete resident-days; 0 mismatches |
| **Found a second bug:** routine outcomes of older runs | Claude | the meal row listed windows of earlier runs, including user1's breakfast from before it was unmonitored. Fixed: only the run's own windows (test added) |
| The panel rendered from the stored days | Claude | the browser extension was not connected, so app.js ran under macOS's JavaScript engine with a stub page and the real /api/metrics. The tables, notes ("at least", "not computable: ..."), provenance badges, the unobserved bars and the day picker render. Not checked: the layout in a real browser |
| Choices 1-7 | Alex | reviewed: see "S3 review" below |
| The panel in a browser | Alex | to do |

## Session 1, continued: 30 Nov 2026, S3 review

### What Alex decided
1. **Active minutes dropped.** The band reports sparsely (median about 17 steps per reading), so a
   per-minute threshold measures how often it reports, not activity. The daily step count stays. The
   reason goes into docs/backend.md and the report-alignment/limitations list.
2. **Sleep onset and wake-up must be confirmed within 30 min: accepted.** The 30 min must be in the
   config with its reason.
3. **Short history: computed, not parsed.** From the twin's own run start and the model's lookback,
   read from `ml/model/meta.json` if the key exists; otherwise 240 min, documented in the meta.json
   interface section, and the ML owner is asked to add the key. Each daily row stores how many
   minutes fell in that span.

### What Claude did
- Removed the active-minutes metric, its setting and its panel row, and with it the per-minute
  placement of steps in the transition and the ledger's `steps` column, which only existed for it
  (an existing database keeps the old column unused). The ledger keeps each minute's step count.
- docs/backend.md: the reason under "No active minutes"; docs/report_alignment.md: row 16 (a
  limitation for the report, a proposal like the other rows).
- settings.yaml: the reason for `sleep_edge_lookback_min: 30` written out (what goes wrong without
  it, why 30); a test checks the shipped value and that the reason is there.
- `limits.model_lookback_s`: meta.json `lookback_min` if present, else 240 min, with its source in
  `/api/limits`. meta.json has no such key today, so the fallback is in use. A test checks the
  fallback equals `ml.features.LOOKBACK_MIN`, and another that the key wins when present.
- Daily rows: `short_history_minutes` (recorded minutes of the day in [run start, run start +
  lookback)) and `short_history` (the same over all minutes the day's metrics read, the night
  before included, plus the span). The panel shows them next to the run number.
- docs/mqtt.md: `lookback_min` in the meta.json interface table, marked "requested, not there yet",
  with the request to the ML owner.

### For Alex to do
- Ask the ML owner to add `"lookback_min": LOOKBACK_MIN` to `ml/model/meta.json` (ml/train or
  wherever meta.json is written). Nothing in the backend changes when they do.

### What was checked
| Check | By | Result |
|---|---|---|
| `python -m pytest backend/tests` | Claude | 132 passed, 1 skipped (the active-minutes and step-placement tests replaced; short history, lookback and settings tests added) |
| The alert rules' version | Claude | unchanged (`afde6e4ed388`): none of these files is in its hash |
| `docker compose run --rm prefill` again, on the rebuilt backend | Claude | 377 s, 15 dates at >= 90 % (9-23 June). The first day has `short_history_minutes` 240 (02:00-06:00 Madrid, the run's first 240 min), every later day 0; no day has `active_minutes`; `/api/limits` gives the 240 min fallback with its source |


## Session 1, continued: 30 Nov 2026, slice S4 (trends)

### What Alex decided (earlier, applied here)
- D4: an own static page, Chart.js vendored with its license, no build step; F3 = one line per
  metric over the replay days, low-coverage days drawn hollow, a note that 15 days only show the
  principle.

### What Claude did
- Downloaded Chart.js 4.6.2 from the npm registry, checked the tarball's sha512 against the
  registry's, and copied `dist/chart.umd.min.js` (212 KB, unchanged) and its MIT license to
  `frontend/vendor/`, with a README naming source and checksum.
- `frontend/trends.js`: one small chart per metric (sleep, night bathroom visits, meals, medication,
  time out of home in hours, steps, heart rate as the day's mean), both residents per chart, from
  the stored days the daily panel already loads (no new API).
- Followed the dataviz method: one axis per chart (different units never share one), a fixed colour
  per resident (palette slots 1 and 2, validated in light and dark), 2 px lines, 8 px points, a
  direct label at each line's end in text ink, one legend for the panel, a hover listing both
  residents with a hairline at the date, and a table per chart as the text alternative. Dark mode
  uses its own steps and redraws when the system theme changes.

### Choices Claude made in S4 (for Alex to review)
1. **"Hollow" covers the metric's unobserved share too, not only the day's coverage.** A point is
   filled only if the run recorded >= 90 % of the day *and* < 10 % of the metric's span was
   unobserved. Otherwise a meal count of "at least 2" on a day with 30 % unobserved time would look
   as solid as a complete one. The line into a hollow point is dashed.
2. **Both residents in one chart per metric** (7 charts), rather than a resident picker. The colours
   follow the resident everywhere; a carer comparing a resident with themselves reads one line.
3. **Time out of home in hours, heart rate as the day's mean** (min and max stay in the daily panel
   and the table), and the heart-rate axis does not start at 0; the count and duration axes do.
4. **Days not computable are gaps**, and the hover skips a resident whose day is a gap (Chart.js
   does); the table lists the reason for every day.
5. **A value more than half unobserved is a gap in the chart** (the table keeps it, marked "mostly
   unobserved"). Found in the screenshot: the replay's last two hours, 24 June 00:00-02:00 Madrid
   (8 % of the day), drew hollow points at 0 meals, 0 doses and 0 h out of home, which still read as a
   drop. The 50 % threshold has no data behind it; it is in `trends.js` (`MOSTLY_UNOBSERVED`).

### What was checked
| Check | By | Result |
|---|---|---|
| Chart.js tarball against the npm registry's sha512 | Claude | equal; `chart.umd.min.js` 212 KB, unchanged |
| Series colours with the dataviz validator (light on #ffffff, dark on #191919) | Claude | all checks pass in both modes; orange on white is 2.88:1 (warn), covered by direct labels and the tables |
| The page in Chrome (headless, against the running stack after the prefill), dark, light and 760 px wide | Claude | the 7 charts render with lines, filled and hollow points, gaps, end labels and the panel legend; the tables and each chart's text description (`aria-label`) checked in the DOM. **Found an S3 bug:** the daily tables overflowed their tiles, cutting off the "Unobserved" column (the earlier check without a browser could not see layout). Fixed with fixed column widths; checked at 1320 and 760 px |
| Hover tooltips and the crosshair | Claude | not checked: a headless screenshot cannot hover |
| `python -m pytest backend/tests` | Claude | 132 passed, 1 skipped (S4 changes no Python) |
| The panel by eye, hover, and choices 1-5 | Alex | to do |

## Session 1, continued: 30 Nov 2026, S4 review and Daily care fixes

### What Alex decided
- S4 choices 1-3 accepted (hollow also for a metric's unobserved share, both residents per chart,
  the 50 % gap cut-off). The 50 % is to be documented as a display convention, not derived from data,
  in docs/backend.md and docs/report_alignment.md.
- Three Daily care fixes from Alex's browser check:
  1. Medication for a resident without a monitored routine: "no dose seen · not monitored
     (irregular routine)" instead of "0 doses · at least ..."; "at least 0" is never shown.
  2. "usual window: not evaluable" always shows its reason ("not evaluable: out of home").
  3. "run N" only as a tooltip, not on the card.

### What Claude did
- docs/backend.md (Trends) and report_alignment.md row 17: the 50 % cut-off (and the 90 %/10 %
  "well observed" thresholds) as display conventions chosen by eye; they change only what the chart
  draws.
- metrics.py: count metrics carry a `headline` ("2 meals", "no dose seen"); "at least" only above 0.
  Meals and medication carry `monitoring` (monitored, or why not: irregular routine / too short to
  confirm / no routine learned, from the learned routines' `monitored` and `support` and
  `routines.min_support`). Usual-window outcomes carry `text`, with "not evaluable: <why>" from
  the alerts' unobserved-stretch kinds. The texts are made in Python so pytest can check them; the
  panel shows them as they are. `routines.py` and `alerts.py` are unchanged, so the alert rules'
  version stays `afde6e4ed388`.
- The card: the run number moved into the tooltip of "whole day recorded"; the note about an
  older, more complete recording no longer names runs.
- **Found an S3 bug while checking fix 2:** user2's medication rows never showed a usual-window
  outcome, although the routine is monitored. Its window opens at 22:51 Madrid and lasts 171 min, so
  it is judged after midnight plus grace, after the day's last recompute (which stopped 2.5 h after
  the day ended). The service now recomputes a day until its latest after-midnight window can have
  been judged (`metrics_tail`: here 5 h 12 min after midnight). Test added.
- From the browser check: the chips wrapped into tall bold pills (now plain text with small
  corners); "not computable" stood twice when the value already said so (the note now gives only
  the why); and **the browser served a stale style.css and validation.js after a rebuild** (its
  heuristic cache), so the backend now sends `Cache-Control: no-cache` for the page's files: the
  browser revalidates each one (a cheap 304 via the ETag). Test added. `#day=YYYY-MM-DD` in the
  address opens Daily care on that day (needed to screenshot a given day; useful in a demo).

### What was checked
| Check | By | Result |
|---|---|---|
| The three fixes in Chrome (headless, light and dark, after a prefill on the fixed backend), on 11 June (`#day=2022-06-11`) | Claude | user1 medication "no dose seen · not monitored (irregular routine) · part of the day was unobserved"; every "not evaluable" chip says "out of home"; no run number on the cards (in the tooltip of "whole day recorded"). user2's medication rows now show their window outcome on every day but 23 June (that window would end after the replay's last minute) |
| `python -m pytest backend/tests` | Claude | 145 passed, 1 skipped (plus the tail and no-cache tests: 147). New: no dose without a monitored routine (and never "at least 0" for any count), too short / no routine learned, a monitored routine adds no note, "at least 1 dose", the shipped routines (user1 medication: irregular routine; user2: monitored), "not evaluable" with its reason for each kind and with none recorded, every alert kind has words. Three older tests that expected "at least" on a zero were changed |


## Session 1, continued: 30 Nov 2026, slice S5 (validation panel, end-to-end check)

### What Alex decided (earlier, applied here)
- B10/F4 from the plan: accuracy per day (UNKNOWN as wrong, and on the sure minutes), the confusion
  matrix as an HTML heatmap, care metrics from labels vs from the model with the same metrics.py; the
  panel marked "Evaluation only — uses dataset labels a real home would not have".
- The e2e check: `docker compose run --rm e2e` (profile `check`), day 49 at 3600x, the API, MQTT, and
  the accuracy against the ML smoke check's 92.4 % (± 3 points), then the replay put back.

### What Claude did
- `backend/validation.py`, the only reader of the `truth` table (a test fails if another module
  reads it): a minute's label is the newest change at or before it (as in the smoke check); accuracy
  as shown, when sure, the best guess (the smoke check's number) and the UNKNOWN share; the metrics
  run twice on the same ledger, once with the labels in place of the estimates; the confusion
  matrix per resident. Cached per stored version of a day. `GET /api/validation`, and
  `GET /api/validation/span` for any UTC span of one run (the e2e check uses it).
- `frontend/validation.js`: a dashed, separately marked section with the banner; a summary; three
  accuracy charts (the trends' `lineChart`, pulled out of trends.js for reuse); the metrics table
  (days that agree, mean and typical difference, every day in a table); the confusion matrix with a
  sequential blue ramp (light to dark in light mode, the reverse in dark mode, so near-zero recedes
  into the surface), vertical column headers, the diagonal outlined, a resident picker.
- `backend/e2e.py` and the compose service `e2e`: 7 checks, including that a *new* subscriber gets
  the residents' state retained.

### Choices Claude made in S5 (for Alex to review)
1. **Validation per stored day** (the run the daily table keeps), over the Madrid day, so it lines up
   with Daily care and the trends.
2. **Only activity-based metrics are compared** (sleep, night bathroom visits, meals, doses, OUT HOME
   minutes): BLE and wristband metrics are identical by construction. "The same" is exact for counts
   and within 15 min for the two durations (sleep, OUT HOME); a display convention like the 50 %.
3. **The 24 June stub (8 % recorded) is a gap in the accuracy charts too**, with the trends' 50 %
   convention; it still counts in the summary, weighted by its minutes.
4. **The e2e check compares the best guess with the smoke check's 92.4 %**, because that is the number
   the smoke check reports; the panel also shows the stricter "shown right" (UNKNOWN counts as wrong).

### What the validation shows (days 48-62, the stored days)
- 41,093 labelled minutes with an estimate: shown right 84.9 %, right when the model was sure 89.7 %,
  best guess right 86.9 % (docs/mqtt.md says 87 % for the replay days), UNKNOWN 5.3 %. user1 88.3 % /
  user2 81.5 % shown right.
- Care metrics from labels vs model: sleep agrees within 15 min on 10 of 12 (user1) and 8 of 11
  (user2) nights, mean size of the difference 9-10 min; medication on 15 and 12 of 16 days; meals on 12 and 10
  of 16. Two weak spots worth a line in the report: **OUT HOME minutes** (the model's, a cross-check
  only) agree within 15 min on 13 of 16 days for user1 but only 8 of 16 for user2, and a few days are
  far off (about 100 min a day on average); and **user2's night bathroom visits** agree on only 3 of
  11 nights (the model's sleep span differs, so the visits counted inside it differ; +0.9 visits a
  night).
- The confusion matrix: OUT HOME 94 %, SLEEP 93 %, WORK 96 %, WATCH TV 89 %, BATHROOM 79 % of their
  minutes right; rare activities (MEDITATE 4 min, LAUNDRY 42, DRESS 67) mostly UNKNOWN or OTHER.

### What was checked
| Check | By | Result |
|---|---|---|
| `python -m pytest backend/tests replay/tests ml/tests` | Claude | 172 passed, 15 skipped (the skipped ones need the dataset or the model's libraries); 9 new validation tests |
| `docker compose run --rm e2e` | Claude | 7 of 7 checks passed in about 40 s: run, both residents, 10 June 92 % recorded for both, alerts, the retained MQTT state of the run, **best guess 92.4 % of 2880 labelled minutes: exactly the smoke check's number**, /api/validation; the replay back at day 56, 60x |
| The panel in Chrome (headless, light and dark, fresh profile) | Claude | banner, summary, three charts, the metrics table and the confusion matrix render; found and fixed: the 24 June stub drawn as a drop to 0 %, column headers broken mid-word, differences in hours with two decimals |
| /api/validation's speed | Claude | 0.9 s for 32 stored days the first time, then cached |
| The panel by eye, hover, and choices 1-4 | Alex | to do |

## Session 1, continued: 30 Nov 2026, S5 review

### What Alex decided
1. Validate the location-based metrics against the labels too, in the panel and the evaluation:
   time out of home (BLE away + hall rule) against labelled OUT HOME minutes per day; minute-level
   precision/recall of "likely out" and of BLE "away" against OUT HOME; night bathroom visits (BLE,
   debounced) against labelled BATHROOM ACTIVITY episodes inside the labelled sleep span. Labels are
   read only in backend/validation.py.
2. A table reconciling the accuracy figures (README 87 %, panel 84.9 % and 89.7 %, e2e 92.4 %) in
   docs/backend.md and report_alignment.md.
3. Then `make eval-test` once on days 48-62 for the frozen rules afde6e4ed388, the report stating
   that days 48-52 were looked at before (choice 2). Keep the PR a draft.

### What Claude did
- backend/validation.py: `location()` (precision/recall of away, likely out and either; time out and
  the model's OUT HOME over the day's labelled minutes; BLE visits and labelled bathroom episodes in
  the labelled sleep span), `location_day()` for any ledger, `sum_location()`. The comparison table
  now names each metric's source and compares time out of home too.
- **Corrected an S5 error:** the "night bathroom visits from the labels" row of S5 counted *BLE*
  visits inside the labelled sleep span, not labelled bathroom episodes. It now counts the labelled
  episodes.
- **Found a flaw in the first version of the time-out comparison** (on days 41-47): it compared the
  twin's whole-day time out with the labels' OUT HOME minutes, which only exist where labels exist.
  user1's labels have a 36-hour gap after a night out (4 June 09:34 to 5 June 21:45), so 4 June read
  "1,440 min out vs 575". Time out and the model's OUT HOME are now counted over the day's labelled,
  recorded minutes only, like the precision and recall (test added).
- backend/evaluate.py collects the minute ledger of its offline run and reports the same location
  scores per Madrid day (days recorded for >= 50 %), with labels from the dataset turned into label
  changes as the replay publishes them. The test report now carries the note that days 48-52 were
  looked at during S2 (LOOKED_AT) and an alert summary for the untouched days 53-62 alone. The rules
  version is unchanged (evaluate.py and validation.py are not in its hash).
- `make eval-validation` re-run (allowed as often as needed) to exercise the code before the
  one-time test run: the alert results are identical; the report gained the location section.
- The panel: a "Location (BLE) against the labels" table, the twin's source under each metric.
- The reconciliation table (docs/backend.md "Accuracy figures: which is which", report_alignment.md)
  and report-alignment rows 18 (quote accuracy with its definition) and 19 (night bathroom visits
  cannot be validated; time out is inferred from BLE silence).

### What the location check shows
| | days 41-47 (both) | days 48-62 (both) |
|---|---|---|
| BLE "away": precision / recall | 92.9 % / 4.9 % | 81.6 % / 4.2 % |
| hall rule "likely out": precision / recall | 100.0 % / 93.2 % | 92.8 % / 88.6 % |
| either (the twin's time out) | 99.6 % / 98.0 % | 92.3 % / 92.7 % |
| time out within 15 min of the labels | 12 of 14 days | 19 of 32 days |
| night bathroom visits, BLE / labels | 29 / 0 | 19 / 0 |
- Time out of home is almost entirely the hall rule's inference; BLE "away" is rare.
- The labels contain no bathroom trip inside labelled sleep, so night bathroom visits cannot be
  validated with them (proposed as a limitation, row 19).

### What was checked
| Check | By | Result |
|---|---|---|
| `python -m pytest backend/tests` | Claude | 162 passed, 1 skipped (new: per-reading precision/recall, unrecorded and unlabelled minutes left out, labelled-minutes-only time out, bathroom in the labelled sleep, no labelled sleep, summing days) |
| `make eval-validation` | Claude | alert results identical to the frozen report (34 windows, 0 false alerts); location section as above |
| The panel in Chrome (headless, light) | Claude | the location table and the sources render |
| `make eval-test` (days 48-62, rules afde6e4ed388, once) | Claude | ran once; recorded in backend/reports/test_runs.json. The test days were not prepared locally, so the replay's own cleaned days (its volume, made by the same common.data) were copied to data/clean/ (git-ignored). The report opens with the note that days 48-52 were looked at during S2 and gives days 53-62 separately. 74 windows: 44 confirmed (3 not in the labels), 21 suppressed (likely out), 9 raised (all low confidence): 7 correct alerts, 2 false alerts (user2's evening dose on 13 and 22 June, both a 1-minute labelled dose the model was unsure about), 1 miss at home (user2's breakfast on 9 June confirmed without a labelled meal). Days 53-62 alone: 49 windows, 8 raised, 7 correct, 1 false, 0 misses. Location offline equals the live panel (92.3 % / 92.7 % for the twin's time out) |
| The test results | Alex | to review |


## Session 1, continued: 1 Dec 2026, dashboard walkthrough fixes

### What Alex found (browser walkthrough)
1. Meals on 12 June showed "0, 0 % unobserved" as a solid trend point although user1 was out of home
   all 1,440 minutes (user2 similar). Meals and medication cannot be observed outside the home.
2. "likely out · last seen away" was explained as "the hall rule estimates they went out", but BLE
   had reported away and then gone silent.
3. Unobserved shares between 0 and 1 % read "0 %" next to "part of the day was unobserved".
4. The medication trend drew 0 for a resident without a monitored routine.
5. `/api/metrics` ignored `from`/`to`.

### What Claude did
- `metrics.episodes()`: for meals and medication a minute out of home (BLE away or likely out) is
  unobserved, as the alerts already say "not evaluable: out of home". A day spent out is "not
  computable: out of home all day"; a partly out day says "out of home or unobserved";
  `out_of_home_min` per metric. The validation's labels side counts every minute
  (`out_unobserved=False`). Tests: a day fully out (BLE away and likely out) is not computable for
  both, a meal while away is not counted, the labels side still counts it.
- `views.likely_out_words()`: "likely out · last seen hallway" (the hall rule estimates they went out)
  and "likely out · BLE last said away" (no BLE fix since BLE reported them away: likely still out),
  each with its own explanation; view tests updated.
- `metrics.share()` never rounds a share above 0 to 0; the dashboard shows "< 1%" and "> 99%"
  (`shareText` in app.js, used by the daily panel and the trends).
- Trends: no medication line for a resident whose dose routine is not monitored; a dashed swatch
  above the chart says "user1: not monitored (irregular routine), no line"; the table keeps the counts.
- `/api/metrics?from=&to=` (inclusive local dates; `start`/`end` still accepted); a malformed date,
  both names for one bound or from after to is a 400. Test added; the e2e check uses from/to.
- test_performance skips when its day is not in data/clean (only the replay's days 48-62 are there
  since the test-day evaluation).
- Rules version unchanged: metrics.py, views.py and api.py are not in its hash; no alert report re-run.

### What was checked
| Check | By | Result |
|---|---|---|
| `python -m pytest backend/tests` | Claude | 168 passed, 1 skipped |
| Prefill days 48-62 re-run (377 s, 32 resident-days) | Claude | 12 June: user1 meals and medication "not computable: out of home all day" (100 % unobserved); user2 "no meal seen", 97 % unobserved, a gap in the trend. `/api/metrics?from=2022-06-12&to=2022-06-12` returns that day only; `?from=x` is a 400 |
| Dashboard in headless Chrome (light) | Claude | 12 June and 11 June daily cards ("< 1%" with a sliver bar), the medication trend with "user1: not monitored (irregular routine), no line" |
| The "likely out · BLE last said away" tile in the browser | Claude | not seen live (both residents asleep at the replay's position); covered by the view tests |
| Consequence for the trends | Claude, for Alex | meals and medication now draw 8 of 16 days per resident: the days the resident was out most of the day (user1 4, user2 6) are more than 50 % unobserved and become gaps |

## Session 1, continued: 1 Dec 2026, gap reasons and review

### What Alex decided
- Keep the 50 % gap rule for meals and medication. A gap caused by time out of home must say so:
  "mostly out of home (meals outside are not observed)", distinct from "not computable" and
  "mostly unobserved", in the tooltip, the table and the chart note.
- Mark PR #1 ready for review with a 5-line summary; do not merge.

### What Claude did
- trends.js: a meals or medication gap whose resident was out of home for more than half the day
  (`out_of_home_min` > 50 % of the day) reads "mostly out of home (meals / doses outside are not
  observed)" in the tooltip and the table (with the unobserved share), and the note above the chart
  counts those days per resident ("user2: 6 days ..."); the chart's screen-reader summary too. The
  panel legend names the third kind of gap. One line per note entry (the first layout wrapped badly).

### What was checked
| Check | By | Result |
|---|---|---|
| Trend tables and notes (DOM of the running dashboard) | Claude | meals: user1 5 days, user2 6 days "mostly out of home"; user1's 9 June stays "mostly unobserved (56%)" (out of home less than half the day); medication: user1 "not monitored", user2 6 days mostly out of home |
| Layout (headless Chrome, light) | Claude | notes one per line with the resident's dashed swatch |
| Tooltip on hover | — | not hovered (headless); it uses the same reason as the table |

## Session 1, continued: 1 Dec 2026, alert history

### What Alex found
The prefill (run 59) stored exactly the 9 alerts of the offline evaluation, but the dashboard never
showed them: they expire when the next window opens (~24 s real time at 3600×), and "Recently
resolved" lists only the current run's alerts in memory, not expired ones. An alert of run 10 (user1's
breakfast, 11 June) was still active in the database.

### What Alex decided
1. An "Alert history" from the stored alerts table in the Alerts panel, newest first, filterable by
   resident; "No active alerts" stays for the live part.
2. The day's alerts in the daily card and in the trends tooltip.
3. Close every open alert of earlier runs on startup and at a new run ("closed: run ended"), tested.

### What Claude did
- store.py: `close_alerts_of_earlier_runs(run_id)` (at that run's last ledger minute) and
  `alert_history()` (alerts of the stored days only: same run as the day's metrics). service.py calls
  the first on startup and at every new run, and counts `alerts_version` (sent on the WebSocket).
- views.py: `alert_label()` ("breakfast not confirmed", named by the window's local start) and
  `alert_outcome()`.
- api.py: `GET /api/alerts/history?user=&from=&to=`; `/api/metrics` days carry their alerts.
- Dashboard: the "Alert history" table (day links to the card; `#history` opens it), the day's card
  ("2 alerts: breakfast not confirmed · low confidence; ..."), the meals and medication trend tooltips
  and tables. A jump closes an alert at the new position's clock, so the history shows no time for
  those (alerts.py is in the frozen rules hash and was not changed).
- Tests (backend/tests/test_alert_history.py): startup closes a run-10 alert at its run's last minute
  and `?status=active` is empty; a new run closes the earlier run's open alert, not the current run's;
  the history holds the stored days' alerts newest first in words, leaves out an older recording's
  alert, filters by resident and date; the stored day carries its resident's alerts; routine names.

### What was checked
| Check | By | Result |
|---|---|---|
| `python -m pytest backend/tests` | Claude | 172 passed, 1 skipped |
| Backend restart | Claude | log: "closed 1 alert(s) left active by earlier runs (run ended)"; `/api/alerts?status=active` empty |
| `/api/alerts/history` | Claude | the 9 routine alerts of run 59 (user2: breakfast 14, 15, 17 June; evening dose 13, 14, 15, 19, 20, 22 June; all low confidence, expired) and the stale v1 sensor of 18 June |
| Dashboard, headless Chrome, `#day=2022-06-14&history` | Claude | history open with 10 alerts, 14 June shows "breakfast not confirmed · low · model unsure for 27 min · expired: not seen later"; user2's card on 14 June: "2 alerts: breakfast not confirmed · low confidence; evening dose not confirmed · low confidence"; the meals and medication trend tables list the alert |
| The resident filter and the trend tooltip on hover | — | not clicked or hovered (headless); the filter is a client-side filter of the same rows, the tooltip uses the same text as the table |

## Session 1, continued: 1 Dec 2026, steps share and a midnight onset

### What Alex decided
- Browser check by Alex: alert history (10 alerts), resident filter (user2 → 9 rows) and the trend
  tooltips work. The jump closing time: keep the display fix, do not change the frozen rules; list it
  as a known issue in docs/backend.md.
- Steps: "unobserved" is the time after the band's last reading of the day (its counter is complete
  until then); a day without readings is not computable. Heart rate keeps band silence.
- Check whether user1's sleep onset at exactly 00:00 on 14 June is real or a day-boundary artefact.

### What Claude did
- metrics.wristband(): steps' unobserved share = minutes after the last reading's minute, over the day;
  none → not computable, 100 %. Tests: the 14 June case (band silent 95 % of the day, reading 7,925 at
  23:25 → 34 min unobserved, heart rate still 95 %), a last reading at noon (719 min), no reading.
- The 14 June onset, checked against the ledger, the labels and BLE: **real, not an artefact.** user1
  read in bed until 23:53 (BLE bedroom from 23:55), the model was unsure 23:55-23:59 (best guess
  SLEEP, not counted) and sure of SLEEP from 00:00; the labels say SLEEP from 00:05. The night window
  starts at 20:00, and other nights' onsets before midnight are found (23:56 on 10 June, 22:59 on 21
  June). The model's time features (hour as sin/cos) are continuous at midnight. Both residents'
  "01:00" on 18 June is real too (labels 00:58). Test added for an onset where the model first became
  sure. Documented in docs/backend.md.
- Known issue in docs/backend.md: an alert closed by a jump is stored with the new position's clock
  time (alerts.close_all, frozen); the history shows no time for it.

### What was checked
| Check | By | Result |
|---|---|---|
| `python -m pytest backend/tests` | Claude | 175 passed, 1 skipped |
| Prefill re-run (run 67, 32 resident-days) | Claude | 14 June user1: steps 7,925 at 23:25, 2 % unobserved (was 95 %); heart rate 95 % unchanged; user2 5,915, 2 %; 12 June user1 not computable, 100 %; alert history still 10 alerts |
| 14 June cards in the dashboard (DOM, headless Chrome) | Claude | "Steps 7,925 … 2%", "Heart rate 53 bpm … 95%", "Sleep 5 h 41 min 00:00 → 05:41" |
| 24 June (the replay's 2-hour stub) | Claude | still the row of run 29, computed before this change (the coverage guard keeps it): its steps read 92 % unobserved instead of 100 %; not drawn either way |

## Session 1, continued: 1 Dec 2026, metrics version per stored day

### What Alex decided
The 24 June stub kept the old steps rule because the coverage guard only compares coverage. Store a
metrics version (a hash of the metric definitions and settings) per daily row; a row of an older
version is always replaced, whatever its coverage.

### What Claude did
- `metrics.definitions_version(rules, routines, lookback_s)`: a 12-character hash of metrics.py, the
  metric settings (MetricRules), the routines (their monitoring is in the meals and doses rows) and the
  model's lookback (short history). The service computes it at startup.
- store.py: column `daily.metrics_version` (added to an existing database on startup); the upsert
  replaces a row when the coverage is at least as high *or* the stored version differs (or is missing).
  `daily_rows` and `GET /api/metrics` return each row's version and the backend's current one.
- The service's change counters, which the WebSocket uses to trigger refetches, are renamed
  `metrics_changes` / `alerts_changes` so they are not confused with the new version.
- Tests: an old-version row with more coverage is replaced, the guard holds again within one version,
  a row without a version is replaced; the hash changes with a setting and with the lookback; the
  service stores its version with each row.

### What was checked
| Check | By | Result |
|---|---|---|
| `python -m pytest backend/tests` | Claude | 177 passed, 1 skipped |
| Prefill re-run (32 resident-days) | Claude | every stored row has metrics_version 7a809863d4ab (32 of 32 in the database, none missing); 24 June now from the new run (coverage 8.3 %), steps not computable, 100 % unobserved |

## Session 2: 3 Dec 2026, PR feat/portal-simple (the care portal as one calm view)

### What Alex asked for
The care portal at /app/ (written by lukskoki) as one simple dashboard: no login, no sidebar, a top
bar with the name and the replay clock, the resident switch, then only "Today so far" (activity lane
only) and that resident's alerts. The alerts, home and validation pages stay, reachable by address.

### What Claude generated
- `frontend/app/js/main.js` rewritten as a top bar (brand, one-line home clock) and a router without
  accounts; `/app/` and `#/` open `#/residents/user1`; the theme is fixed to dark (no switch).
- Deleted `js/auth.js` and `js/pages/signin.js`; removed the demo scenarios (only reachable from the
  account menu) from `js/data.js`.
- `js/pages/residents.js`: only the switch, Today so far and Alerts; removed the status sentence,
  the four numbers, the last days, the routines, the alert list beside the page and their fetches
  (`/api/metrics`, `/api/limits`); a one-line empty state for no alerts.
- `js/charts.js`: the day chart draws only the activity lane, 150 px tall; the room, heart rate and
  steps lanes and their tooltip rows are gone.
- `css/app.css`: top bar and the calm column (max 1100 px); sidebar, sign-in and removed panel
  styles deleted; the alerts page's list sits under the sticky top bar.
- `docs/frontend-app.md`: no accounts, what the page shows, the hidden routes.

### What Alex must review
- The pages still take a `banner` argument, which main.js now passes empty: it only carried the
  demo-scenario notice. Removing it would touch alerts.js, home.js and validation.js.
- The dark theme is now fixed (there is no switch any more); the light tokens stay in tokens.css.
- `core.js` keeps `openMenu` and `openDialog` (shared helpers, now unused) and ui.css their styles.
- The resident view's alerts count only alerts of that resident: a sensor alert (no resident) shows
  only on `#/alerts`.
- Review by lukskoki (author of the portal) on the PR.

### What was checked
| Check | By | Result |
|---|---|---|
| `/app/` and `#/sign-in` land on Resident 1, no sign-in, no sidebar or user card | Claude | yes (headless Chrome, the branch's files copied into the running backend) |
| Switch, zoom by drag, Whole day, List view, alert row opens `#/alerts/<id>`, "Home Twin" goes back | Claude | all work; no console errors |
| Live updates over `/ws` | Claude | frames arrive, the top-bar clock moves |
| `#/alerts`, `#/validation`, `#/home` by address | Claude | all render under the top bar |
| Alerts heading at 1280×720 without scrolling; 1920×1080 | Claude | heading ends at 547 px of 720; 1920 centred, no overflow |
| `python -m pytest backend/tests` | Claude | 191 passed, 3 skipped (no backend change) |

**Reviewed by:**

### Follow-up in the same PR: side tabs, alert history, sensor data
Alex asked for the history of all alerts to stay in the dashboard, shown visually, in side tabs:
Live data, History (alerts per resident with a time range toggle) and Sensor data (sensor health, and
history for a sensor that was faulty many times).

What Claude generated:
- `js/main.js`: side tabs (Live data with the open-alert count, History, Sensor data); an alert
  lights History, the home page Sensor data.
- `js/pages/history.js`: alerts by resident (and the home's sensors) and day as marks, colour and icon
  by kind, ringed while open, tooltip, count per row; 7 / 14 days / All (`?range=`); the list below.
- `js/pages/sensors.js`: health now (counts, each silent sensor or open outage), sensors silent at
  least twice in the stored days as a row of days, and a table of all sensors with how often each was
  silent; each section redraws on its own, so the live "last report" never redraws the rest.
- `css/app.css`: side tabs, the day grid and its marks, the sensor tiles.
- docs/frontend-app.md: the three views.

What Alex must review:
- "Faulty many times" is 2 or more silences in the stored days (`MANY` in sensors.js). In the stored
  data no sensor was silent twice (bed sensor v1 once, 18 June), so the repeat row was checked only
  with two injected test silences in the browser, never in the data.
- The marks' colours: meal = the Meals colour, dose = the Medication colour, sensor = the Work violet
  (the slate first chosen failed the validator's chroma floor). They pass the dataviz validator on the
  dark surface (CVD worst ΔE 8.7, normal 18.1) and carry an icon.
- History merges the stored history and the alerts open now, up to the twin's clock; "All" starts at
  the first stored day.

What was checked:
| Check | By | Result |
|---|---|---|
| Tabs switch and light, range toggle (7, 14, All: 7, 14, 12 columns), tooltip, a mark opens its alert | Claude | yes, headless Chrome at 1280×720 and 1920×1080, no console errors |
| Live data at 1280×720 with the tabs | Claude | Alerts heading still ends at 547 px |
| Sensor data with a sensor silent 3 times (injected test data, the browser only) | Claude | one row, three marks, the open one ringed, table says 3 |

**Reviewed by:**

## Session 2: 3 Dec 2026, PR feat/sos-endpoint (system-of-systems descriptor)

### What Alex asked for
`GET /api/sos` (JSON) and `GET /api/sos/view` (HTML) describing how the twin would take part as one
constituent of a care system of systems: a proposed use case, not an integration, built from the
running twin's real outputs, never carrying the dataset's labels.

### What Claude generated
- `backend/sos.py`: `describe()`, a pure function of the state view, the rules version, the routes,
  the alerts and the stored days; stable top-level keys `status`, `system`, `principles`,
  `constituents`, `exchanges`, `emergent`, `open_issues`. The six partners, their consumes/provides,
  the principles, the emergent behaviours and the open issues are Claude's wording.
- `backend/sos_view.html` and `sos.view_html()`: one self-contained page (portal's dark colours,
  monospaced, highlighted, collapsible), the JSON embedded with `<`, `>` and `&` escaped.
- `backend/api.py`: both routes before the static mount at `/`; the rules version is computed once
  when the app starts.
- `backend/tests/test_sos.py` (5 tests), docs/backend.md (API rows and "System of systems"),
  docs/report_alignment.md row 20.

### What Alex must review
- The partners' consumes/provides, interfaces and the proposed `home/partners/...` topics: invented
  for the use case, not agreed with anyone; the topics are not in the broker's ACL.
- The emergent behaviours and the open issues (GDPR wording, liability) as the report will cite them.
- Field choices per exchange: an alert drops `label` (its carer name, which also kept the "no label
  anywhere" test simple) and the twin's bookkeeping; a day keeps value, unit, source, provenance,
  unobserved share and note for sleep, meals, doses, night bathroom visits and time out of the home.
- The example day is the newest stored day with >= 90 % coverage (not the replay's last stub).
- `model_version` comes from the estimates the twin holds; before the first estimate, from meta.json.

### What was checked
| Check | By | Result |
|---|---|---|
| `python -m pytest backend/tests` | Claude | 196 passed, 3 skipped (5 new) |
| The descriptor from a read-only copy of the running twin's database | Claude | latest alert "Medication dose not confirmed" of 22 June, day 23 June (coverage 1.0) with provenance per metric; the health exchange says the twin had no message yet (the copy has no live state) |
| `/api/sos/view` opened offline from a file in Chrome | Claude | renders, 84 collapsible nodes, no network request, no console error |

**Reviewed by:**
