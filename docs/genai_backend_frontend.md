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
