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
