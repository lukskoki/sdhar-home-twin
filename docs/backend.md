# Backend and dashboard

The backend is the twin's representation model. It reads everything on `home/#`, keeps the
twin's state with a pure `transition(state, message)`, stores the history in SQLite, and serves the
care portal and a REST/WebSocket API on port 8020. It is the `backend` service of
[docker-compose.yml](../docker-compose.yml): the code is in [backend/](../backend), the care portal
in [frontend/app/](../frontend/app) ([frontend-app.md](frontend-app.md)).

Status: all five slices are done: the state, data quality, the "now" tiles, alerts, the
`home/twin/...` MQTT contract, the daily care metrics with their prefill, the trends, and the
validation panel with the end-to-end check. Extras not built: the intervention marker (B12/F5) and
the routine estimate during house gaps (B13).

## Start and look

```bash
docker compose up -d --build
open http://localhost:8020          # the care portal (times in Europe/Madrid); /app/ redirects here
curl localhost:8020/api/state       # the same state as JSON; API docs at http://localhost:8020/docs
docker compose run --rm prefill     # before a demo: play days 48-62 once at 3600x (~6 min) to fill the history
docker compose run --rm e2e         # check the whole stack through the backend (~1 min)
```

The prefill asks the replay to play all its days once, fast, then puts the replay back to the day,
speed and pause it had. The model service and the backend must be running. Afterwards the daily
panel and the trends have every day; a later seek into the middle of a day never overwrites a complete day (the
coverage guard below).

| Request | Answer |
| --- | --- |
| `GET /api/state` | residents (BLE room with provenance, "not detected" and its reading, the model's estimate, the wristband), data quality (open causes, stale sensors, every sensor) |
| `GET /api/status` | messages read, bad messages, labels seen, broker connection, the database |
| `GET /api/limits` | every limit the rules use, and where it comes from |
| `GET /api/alerts` | the active alerts and the recently resolved ones; `?status=resolved` (or `active`, `expired`, `closed`) for the stored history |
| `GET /api/alerts/history` | every alert of the stored days, newest first, with its local `date`, a `label` ("breakfast not confirmed") and its `outcome` (`?user=`, `?from=`, `?to=`); `GET /api/metrics` days carry their resident's alerts the same way |
| `GET /api/metrics` | the stored daily care metrics (`?user=`, `?from=`, `?to=` as inclusive local dates `YYYY-MM-DD`; the older `?start=`/`?end=` still work; a malformed date or `from` after `to` is a 400), and `live`: this run's days so far |
| `GET /api/day` | one local day minute by minute for the timeline (`?date=YYYY-MM-DD`, default the live day): per resident the model's estimate (sure / unsure / no estimate) and where they were (BLE away / likely out / at home / unobserved) as segments, and the alerts that belong to the day. The live day comes from the current run up to now; another day from the run its stored metrics come from (else the newest run that recorded it). `?detail=1` adds per resident the room they were in (segments), the heart rate per minute and the step count where it changed ([backend/twin/detail.py](../backend/twin/detail.py), used by the [care portal](frontend-app.md)). A malformed date is a 400 |
| `GET /api/validation` | **evaluation only**: per stored day the accuracy against the dataset's labels, the care metrics from labels vs from the model, and the confusion matrix (`?user=`) |
| `GET /api/validation/span` | **evaluation only**: the accuracy over any UTC span of one run (`?run_id=&user=&start=&end=`) |
| `GET /api/sos` | **proposed, not a working integration**: how the twin would take part as one constituent of a care system of systems (JSON, [System of systems](#system-of-systems)) |
| `GET /api/sos/view` | the same document as an HTML page: pretty-printed, collapsible, self-contained (works offline), with a link to the raw JSON |
| `WS /ws` | pushes the state whenever it changes (at most twice a real second), with `metrics_changes` (and `alerts_changes`) so the page refetches the days and the alert history when they change |

## The dashboard

**Not served any more.** Since 4 Dec 2026 the backend serves only the care portal, at
http://localhost:8020/ ([frontend-app.md](frontend-app.md)). This first dashboard's files stay in
`frontend/` (index.html, app.js, timeline.js, trends.js, validation.js); what follows describes them.

Visual first, text on demand. On top, **Today** (or the day picked): per resident one 24-hour
timeline in Madrid time (`GET /api/day`, [frontend/timeline.js](../frontend/timeline.js)):

- the **activity** lane colours each minute by the group of the model's estimate (sleep, food,
  hygiene, housework, medication, leisure, work, out home, other); a minute the model was unsure of
  shows its best guess, faded; a minute without an estimate (not recorded, house gap, the model's
  "no data") is grey hatched;
- the **out of home** lane, in one slate: BLE away solid, the hall rule's likely out lighter and striped, location unobserved
  hatched, at home empty. It reads the minutes as the daily metric does, so its minutes add up to
  "Time out of home";
- the day's **alerts** as markers at the time they were raised; a click shows the alert and outlines
  its window on the lane. An evening dose judged after midnight sits at the right edge, marked +1 d;
- a **now** line on the live day; nothing is drawn after it. When the current run started that day
  (a seek, a restart), the part before it says so;
- hovering names the minute: activity, the model's confidence, and where the resident was.

Next to it the **active alerts** as large chips (a click opens the same details), and the routine
windows being watched. One day picker drives the timeline and the daily care panel; "Today" follows
the live day until another day is picked.

Everything else is in collapsed sections below, in this order, each with a one-line summary in its
header: Now (the resident tiles), Daily care, Trends, Data quality, Alert history, Validation. The
explanations sit inside those sections or in tooltips. Activity colours: seven hues and two
neutrals (out home slate, other grey). Any two groups can be neighbours in a band, so the set is
checked on all pairs with the dataviz validator, in both modes, for normal and colour-blind vision
(no difference rests on red vs green). Medication, what carers look for, is the strongest mark. The
out-of-home lane uses the out-home slate only: BLE away solid, likely out lighter and striped.

## What the twin knows

Every value has a **provenance**: *observed* (from a message), *estimated* (inferred: the activity
model's estimate, or "away" read from a BLE silence that began in the hallway) or *unknown* (the
twin can't vouch for it; the last observed value is kept for display only).

| Part | What | Rule |
| --- | --- | --- |
| resident room | the BLE room, `away` included (observed: "away · BLE") | a BLE row sets it |
| not detected | no BLE row for 1000 s (learned on days 1-40) | the hall rule: after the hallway or `away` → *likely out* (location `likely_out`, estimated; never "away"). Each case has its own words: after the hallway "likely out · last seen hallway" (*the hall rule estimates they went out*), after BLE's own away "likely out · BLE last said away" (*no BLE fix since BLE reported them away: likely still out*); else *last seen inside* (unknown), which becomes *BLE lost* after the resident's longest training sleep |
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

### Alert history

A routine alert that is not confirmed later expires when the routine's next window opens: at 3600×
about 24 s of real time after it was raised, so the live "No active alerts" is almost always what a
carer sees after a prefill. For preparing a visit the dashboard keeps the history:

- **Alert history** (its own collapsed section, `#history` opens it): every alert of the stored days from
  the `alerts` table, newest first: the day (a link that opens that day on the timeline), the resident (or "the
  home" for a data alert), what was not confirmed, the confidence with its reasons, and the
  outcome: *still open*, *seen later at …*, *ended: …* (a gap's data came back), *expired: not seen
  later*, *closed by a jump (seek or loop)*, *closed: run ended*. Filterable by resident.
- **The day's card** in Daily care lists the alerts raised for that resident and day ("1 alert:
  breakfast not confirmed · low confidence"), and the meals and medication trend tooltips and tables
  give the day's alert of that metric.
- An alert belongs to the local date its window (or gap) started and to a stored day only when that
  day's metrics come from the alert's run, so an older, shorter recording of the same day adds
  nothing. Routines are named by their window's start in Madrid: breakfast before 11:00, lunch
  before 17:00, dinner after; a morning, afternoon or evening dose (wording only).
- **No alert stays active after its run.** On startup and at every new run the store closes every
  alert still active from an earlier run (`closed`, resolution "run ended", at that run's last
  recorded minute): its state is gone, so nothing would resolve it. Before this an alert of run 10
  (user1's breakfast of 11 June, from before the monitorability rule) was still active in the
  database and returned by `/api/alerts?status=active`.

**Known issue: the closing time of an alert closed by a jump.** A seek or loop closes the old
run's open alerts at the clock time of the *new* position (`alerts.close_all` takes the jump
message's time), so the stored `resolved_at` of such an alert can be days before it was raised (the
stale v1 sensor of 18 June reads "closed … Thu 9 Jun"). The history shows no time for these
("closed by a jump (seek or loop)"). The source is not changed because `alerts.py` belongs to the
frozen rules version `afde6e4ed388`; a fix (close at the old run's last time, as "closed: run
ended" does) would mean a new rules version.

After the prefill (run 59) the history holds the 9 routine alerts of the offline evaluation, all low
confidence and expired, plus the stale v1 sensor of 18 June.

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

**Days 48-62, the test days, rules `afde6e4ed388`, scored once**
([report](../backend/reports/alerts_test_afde6e4ed388.md), 30 Nov 2026). Days 48-52 had been looked at
during S2, before alert-rule decisions were restricted to days 41-47; the report says so and gives
days 53-62 separately.

| | windows | confirmed (not in the labels) | suppressed (likely out) | raised low | false alerts | correct alerts | misses at home |
|---|---|---|---|---|---|---|---|
| days 48-62 | 74 | 44 (3) | 21 | 9 | 2 | 7 | 1 |
| days 53-62 only (untouched) | 49 | 33 (2) | 8 | 8 | 1 | 7 | 0 |
| days 41-47, for comparison | 34 | 25 (4) | 7 | 2 | 0 | 2 | 1 |

- **9 alerts raised, all with low confidence, 7 right.** Correct: user2 skipped breakfast on 14, 15
  and 17 June and the evening dose on 14, 15, 19 and 20 June (on 19 June the labels have them out for
  231 of the window's minutes, which the twin did not see as out).
- **2 false alerts, both user2's evening medication** (13 and 22 June): the labels show a 1-minute dose
  the model did not show with confidence (unsure for 9 and 18 minutes). 13 June is the false alert
  already seen in S2; 22 June is in the untouched days. With a 1-minute seen rule, a dose the model is
  unsure about can only be caught as "low confidence", which is how both were raised.
- **1 miss at home:** user2's breakfast on 9 June was "confirmed" although the labels have no EAT in
  the window. Two more confirmations have no labelled meal while the labels have user2 out (19 and
  23 June, dinner).
- **No alert was raised with normal confidence**; 21 windows were suppressed because the twin judged
  the resident likely out, all of them from the hall rule.
- The location section of the report (BLE against the labels, offline) matches the live validation
  panel: the twin's time out 92.3 % precise, 92.7 % recall; BLE "away" alone 4.2 % recall.

**Data alerts.** These are no data from the home, ambient sensors silent, a stale sensor, and a resident
not detected for longer than their longest training sleep. Each resolves when its gap ends. A stale
sensor's alert is "explained by" a house gap or ambient outage that starts later.

## Daily care metrics

`backend/twin/metrics.py` computes one resident's day from the minute ledger with pure functions
(the same functions will run on a ledger built from the labels for the validation view, S5). The
service recomputes the days it is recording every 30 simulated minutes: today, and yesterday while
its last estimates may still arrive.

**The day** is the Madrid calendar day (D5). The night from 20:00 to 10:00 belongs to the morning's
date, so "Tuesday's sleep" is the night from Monday evening to Tuesday morning.

**Every metric** is `{value, unit, source, provenance, unobserved_share, note}`. The unobserved share
is the part of the metric's span the twin could not observe *for that source*, unrecorded minutes
included. Missing data is never counted as 0. A count over a partly unobserved span says "at least".
A span with nothing observed gives `null` ("not computable"). A share above 0 is stored as at least
0.001 and shown as "< 1%", never "0%" next to "part of the day was unobserved" (and a share
below 1 as "> 99%").

| Metric | Source (D7) | Provenance | Value | Unobserved minute = |
|---|---|---|---|---|
| Sleep (night) | the model, SLEEP with status ok | estimated | SLEEP minutes from onset to final wake-up, in hours | no sure estimate (low confidence, no data, not recorded) |
| Night bathroom visits | BLE, debounced room, inside the model's sleep span | observed | entries into the bathroom after onset and before wake-up | BLE can't place them (unknown, last seen inside, house gap), not recorded |
| Meals | the model, EAT, at home | estimated | episodes of at least 5 EAT minutes (merged across up to 15 min of something else), with times | no sure estimate, or out of home (BLE away or likely out) |
| Medication | the model, TAKE MEDS, at home | estimated | episodes of at least 1 minute (merged across 5 min), with times, plus the alerts' judgement of the usual window | no sure estimate, or out of home (BLE away or likely out) |
| Time out of home | BLE `away` + the hall rule's `likely out` | observed, estimated, or mixed (both parts given) | minutes out; the model's OUT HOME minutes alongside as a cross-check, never the source | house gap, unknown, last seen inside, BLE lost, not recorded |
| Steps | the wristband's own daily count | observed | its highest reading of the day (summed across a reset mid-day), with the time of the last reading | the time after the band's last reading of the day: the counter is complete up to that reading however rarely the band reports, so band silence before it loses no step. A day with no reading above 0 is "not computable" (100 % unobserved). Before this, steps used heart rate's band-silence rule: 14 June read "7,925" next to "95 % unobserved" although the count was complete at 23:25 |
| Heart rate | the wristband | observed | mean, min and max of the minute means | band silent while not known to be out. Minutes out of home without band data are left out of the span (noted) |

**Meals and medication are only observable at home.** The home's sensors and the model cannot see a
meal or a dose taken outside, so for these two a minute out of home (BLE `away` or the hall rule's
`likely out`) is unobserved, as the alerts already treat it ("not evaluable: out of home"). A day
spent out is "not computable: out of home all day", not 0 meals (user1, 12 June: out all 1,440
minutes, shown before this fix as a solid "0 meals, 0 % unobserved"). A partly out day says "part of
the day was out of home or unobserved"; `out_of_home_min` gives the minutes. The labels' side of the
validation counts every minute: the labels see everywhere.

**An onset at midnight is the model's, not the day boundary.** user1's sleep on 14 June reads
"00:00 → 05:41". The night is read from 20:00 the evening before (an onset at 23:56 on 10 June, or
22:59 on 21 June, is found as such), so midnight is no boundary for sleep. That night user1 read in
bed until 23:53, the model was unsure from 23:55 to 23:59 (best guess SLEEP, not counted) and sure of
SLEEP from 00:00; the labels say SLEEP from 00:05 and BLE has user1 in the bedroom from 23:55. The
onset is real and 5 minutes early. Likewise both residents' "01:00" on 18 June: the labels say 00:58.
A test keeps the case (an onset where the model first became sure, unsure minutes before it not
counted).

**Counts never read "0" or "at least 0".** Meals, doses and night bathroom visits carry a
`headline` the panel shows as it is: "2 meals", "1 dose", and for zero "no meal seen" / "no dose
seen" / "no visit seen", because a zero only says nothing was seen while the twin could observe.
"At least" is used only for a count above 0 with unobserved time; a zero with unobserved time says
"part of the day was unobserved".

**Monitored or not.** Meals and medication also say whether the alerts watch a usual window for
that resident (`monitoring`, from the routines learned on days 1-40). If not, the note says why in
a few words: *irregular routine* (no time of day with the activity on at least 50 % of the training
days), *too short to confirm* (a regular time exists, but the activity is usually too short for the
seen rule), or *no routine learned*. So user1's medication reads "no dose seen · not monitored
(irregular routine)": the twin has nothing to expect, only nothing seen.

**Usual windows always give their reason.** Each judged window is "confirmed", "not confirmed" or
"not evaluable: <why>", the why taken from the unobserved stretch the alerts recorded: out of home,
house gap, ambient sensors silent, resident not located (BLE lost), location unknown, no estimate
from the model. A test checks that every kind the alerts record has its words.

**Sleep onset and wake-up.** Runs of SLEEP minutes, broken only by more than 10 minutes the model
shows as something else; minutes it is unsure about never break a run. A run counts from 30 SLEEP
minutes on. Onset is the first such run's start, final wake-up the last one's end. Both must be seen:
the model must have given a sure estimate of something other than SLEEP within 30 minutes before
onset (and after wake-up; `metrics.sleep_edge_lookback_min` in settings.yaml, with its reason).
Otherwise the night is "not computable", never 0. That covers a recording that starts while the
resident is asleep, which would otherwise report onset at the moment the recording began (00:00
after a seek). Still asleep at 10:00 is counted until then and noted.

**Steps are the band's own daily count.** The counter resets at local midnight (a reading of 0 at
22:00 UTC in summer) and sends a reading only while the resident moves: about one a minute when
walking, none for hours when still or out of home. Steps walked away from home arrive as one jump at the
next reading. So the day's steps are the count itself, not a sum of differences. On days 48-62 the
stored steps equal the counter's daily maximum for all 30 complete resident-days. The ledger keeps
each minute's newest count (`steps_counter`), nothing per minute beyond it.

**No active minutes (dropped in the S3 review).** An "active minute" (at least N steps in one minute)
needs steps per minute. This band sends a count only now and then while the resident moves, with a
median of about 17 steps per reading, so a per-minute threshold measures how often the band reports,
not how active the resident is: with 60 steps per minute most days had 0-8 active minutes. The daily
step count stays. Listed as a limitation in [report_alignment.md](report_alignment.md) (row 16).

**Short history.** For the first minutes after a run starts (the first clock, a seek, the loop), some
of the model's inputs look back further than the run has been going, so its estimates are less sure
(the model says so in its `short history` warning). The twin does not parse that sentence: it takes
the span from its own run start and the model's lookback, `lookback_min` from `ml/model/meta.json`.
The model does not write that key yet; until it does, the backend uses 240 min, the value of
`ml.features.LOOKBACK_MIN` (a test checks they agree; see the meta.json section of
[mqtt.md](mqtt.md)). Each daily row records `short_history_minutes`, the recorded minutes of the day
in [run start, run start + lookback), and `short_history.read_minutes`, the same over everything the
day's metrics read (its night from 20:00 the evening before included). The panel shows both next to
the run. After a prefill this is the first replay day's 02:00-06:00 (240 min); a seek mid-day adds
the 4 h after the seek to that day.

**Bathroom visits are debounced in the transition.** A BLE room becomes the "settled" room only after
BLE has placed the resident there for 60 s without a break, and is left only after 60 s elsewhere. A
30-second flicker into the bathroom is not a visit, and a 70-second visit counts even if it falls
between two minute marks. The ledger records the settled room every minute.

**Storing a day (D6).** The `daily` table keeps one row per resident and local date, with the run it
comes from and its coverage, the share of the day's minutes that run recorded. A recomputed day
replaces the stored one only if its coverage is at least as high, **within one metrics version**.
Each row stores `metrics_version`, a hash of the metric definitions it was computed with
(`metrics.py`, the `metrics` settings, the routines' monitoring, the model's lookback:
`metrics.definitions_version`). A row of another version is always replaced, whatever its
coverage, so a changed rule never lives on in an old complete-looking day. Before this the 24 June
stub (2 hours, run 29) kept the old steps rule through a re-run, because the re-run's recording of
it was not longer. `GET /api/metrics` gives the backend's current `metrics_version` and each row's.
The service recomputes a day every 30 simulated minutes until nothing can change it any more: its
last estimates (2 h after the day ends), and the judgement of a usual window that starts that day
and ends after midnight. user2's medication window opens at 22:51 and lasts 171 min, so with the
1-hour grace and the 2-hour wait its day is recomputed until about 04:15 the next morning (before
this was fixed, that window's outcome never reached the stored day). When a run ends (a seek or the loop),
its days are recomputed one last time before the new run starts. The panel shows the stored day and
says when the current run has recorded less of it.

Each metric's rule is in `backend/config/settings.yaml` (`metrics:`), with its reason. These are not
alert rules, so they don't change the rules version.

## Trends

The "Trends" panel draws the stored days (the same `GET /api/metrics` rows as the daily panel), one
small chart per metric: sleep, night bathroom visits, meals, medication, time out of home, steps and
heart rate (the day's mean). Both residents share a chart, each with a fixed colour (user1 blue,
user2 orange), a direct label at the line's end and one legend for the panel. Each metric has its
own chart and unit, never a second axis.

| On the chart | Means |
|---|---|
| filled point | a well-observed day: the run recorded at least 90 % of it, and less than 10 % of the metric's span was unobserved |
| hollow point, dashed line into it | a partly observed day: the value may be "at least" (the tooltip and table give the unobserved share and the note) |
| no medication line for a resident, "not monitored" above the chart | that resident's dose routine is not monitored (user1: irregular routine). "No dose seen" is not a missed dose, so a 0 would mislead; the table still lists the counts |
| gap with "mostly out of home" (meals, medication) | the resident was out of home for more than half the day, so most of it was unobserved for a metric the home only sees at home: "mostly out of home (meals outside are not observed)" in the tooltip, the table and the note above the chart ("user2: 6 days mostly out of home ..."), distinct from "not computable" and "mostly unobserved". The same 50 % rule decides the gap |
| gap in the line | the twin could not compute the metric that day (no observed sleep onset, no step count, ...), or more than half of its span was unobserved: never drawn as 0. The table still lists such a value as "mostly unobserved". Without this rule the replay's last two hours (24 June, 8 % of the day) showed as a drop to 0 meals and 0 h out of home. The 50 % is a display convention, not derived from data (below) |

**The 50 % gap cut-off is a display convention, not derived from data.** Nothing in the data
says where a partly observed value stops being worth a point; 50 % ("more unobserved than
observed") is a readable round line, chosen after seeing the 2-hour stub of 24 June drawn as a drop
to 0. It only changes what the chart draws: the stored metric, the API, the daily panel and the
chart's table are the same either way. It lives in `frontend/trends.js` (`MOSTLY_UNOBSERVED`); the
90 % / 10 % "well observed" thresholds for filled points are display conventions in the same sense.

Hovering a date lists both residents with the value, the unobserved share and the note. Every chart
has a "Table" with all days, the text alternative to the chart. Fifteen replay days only show the
principle: a trend a carer can act on needs months, and the panel says so.

Chart.js 4.6.2 is vendored in `frontend/vendor/` with its MIT license and a README naming its source
and checksum (D4); there is still no build step. The two series colours are the dataviz reference
palette's slots 1 and 2, checked with its validator in light and dark mode: both pass; orange on
white is below 3:1 contrast, which the direct labels and the tables make up for.

## Validation (evaluation only)

The last panel compares the twin with the dataset's labels (`true_activity` on the bus), which a
real home would not have. It is marked as such on the page and in every API answer. The labels go
to the store's `truth` table; `backend/validation.py` is the only code that reads it (a test checks
this), and nothing it computes reaches the state, the alerts or the stored metrics.

| Part | What it shows |
|---|---|
| summary | over all stored days and per resident: shown activity right (UNKNOWN counts as wrong), right when the model was sure, the model's best guess right (also under UNKNOWN: the ML smoke check's number), the share shown as UNKNOWN |
| accuracy per day | the first three as charts, one line per resident; a hollow point is a day the run recorded less than 90 % of |
| care metrics, the twin vs the labels | every metric the labels can check, with the twin's source: sleep, meals and doses from the model (`metrics.py` run again with the labels in place of the estimates); time out of home (BLE away + hall rule) and the model's OUT HOME minutes against the labelled OUT HOME minutes, both **over the day's labelled minutes only** (user1's labels have a 36-hour gap after a night out, which must not count as "at home"); night bathroom visits (BLE in the model's sleep span) against the labelled BATHROOM ACTIVITY episodes in the labelled sleep. Per resident: on how many days the two agree (durations within 15 min, counts exactly: a display convention) and the mean difference; every day in a table. Steps and heart rate have no label |
| location (BLE) vs the labels | minute by minute over the recorded, labelled minutes: precision and recall of BLE "away", of the hall rule's "likely out" and of either (the twin's time out) against OUT HOME; labelled OUT HOME minutes BLE could not place; night bathroom visits from BLE inside the *labelled* sleep against the labelled episodes, so a wrong sleep span from the model does not count against BLE. The offline alert-rule evaluation (`make eval-validation`, `make eval-test`) reports the same, with the same functions |
| confusion | labelled activity (rows) by shown activity (columns, UNKNOWN last), as a share of the label's minutes; both residents or one |

A minute's label is the newest label change at or before the minute, as in the ML smoke check, so
the numbers are comparable.

**What the location check shows** (days 48-62, the stored days; days 41-47 in
backend/reports/alerts_validation_afde6e4ed388.md):

| | user1 | user2 | both | days 41-47, both |
|---|---|---|---|---|
| BLE "away": precision / recall | 80.3 % / 4.5 % | 83.3 % / 3.8 % | 81.6 % / 4.2 % | 92.9 % / 4.9 % |
| hall rule "likely out": precision / recall | 92.2 % / 94.6 % | 93.5 % / 82.3 % | 92.8 % / 88.6 % | 100.0 % / 93.2 % |
| either (the twin's time out): precision / recall | 91.6 % / 99.1 % | 93.0 % / 86.1 % | 92.3 % / 92.7 % | 99.6 % / 98.0 % |
| time out within 15 min of the labels | 11 of 16 days | 8 of 16 days | 19 of 32 | 12 of 14 |
| night bathroom visits: BLE / labels, in the labelled sleep | 9 / 0 | 10 / 0 | 19 / 0 | 29 / 0 |

- Almost all time out of home comes from the hall rule: BLE itself reports "away" for only about 4 %
  of the labelled OUT HOME minutes. The rule is precise (93-100 %). On the replay days the twin's
  time out says "out" for 1,280 minutes the labels have at home and misses 1,199 labelled out
  minutes (1,123 of them user2's), of 16,457.
- **The labels cannot check night bathroom visits.** They never record a bathroom trip inside
  labelled sleep: the only night-time BATHROOM ACTIVITY labels are user1's at 05:40, after the
  labelled sleep ends. Whether BLE's 19 visits are unlabelled real trips or BLE noise (the bathroom
  beacon seen from the bedroom) cannot be told from these labels.

### Accuracy figures: which is which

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

## System of systems

`GET /api/sos` describes how this twin would take part as **one constituent system** in a care system
of systems. It is a **proposed use case**: no partner system is connected, and the document says so
itself (`"status": "proposed - no partner system is connected"`, and `"status": "proposed"` per
partner). `GET /api/sos/view` shows the same document for people. The builder is
[backend/sos.py](../backend/sos.py), a pure function of the running twin's state, its rules version,
its alerts and stored days and its routes (tests: `backend/tests/test_sos.py`).

| Key (stable) | What it holds |
| --- | --- |
| `status` | `"proposed - no partner system is connected"` |
| `system` | id, name, kind `digital shadow` (alerts go to a person, nothing is actuated), `rules_version` (backend/rules.py, computed when the process starts) and `model_version` (on the estimates the twin holds now, else meta.json's), `as_of`, `run_id`, and the interfaces it already has: its MQTT topics under `home/twin/...` and its REST routes |
| `principles` | what every exchange keeps: provenance on every value (observed / estimated / unknown, never 0 for missing), a confidence for estimates, the dataset's labels never leave the twin, the person decides, each partner gets only the fields it needs (like the broker's per-service ACL), each partner keeps its own operation and owner |
| `constituents` | GP practice / EHR, pharmacy or smart pill dispenser, home-care agency planning, alarm centre, family app, municipality (aggregated, anonymised statistics only): each with its owner, what it would consume from the twin, what it could provide back, the interface (an existing topic or route; topics under `home/partners/...` are proposed and not in the broker's ACL) |
| `exchanges` | example messages built from the twin's real outputs now: the latest alert, the latest "dose not confirmed" alert (with the dispenser's proposed reply), the newest stored day the twin saw almost whole (>= 90 %), the health summary. Each copies only the fields that partner needs; where nothing exists yet (a fresh start) the payload is a `note` saying so, never an invented number |
| `emergent` | what only the combination achieves: a dose alert checked against the dispenser's log before a carer is sent; visits planned from routine alerts, and a visit explaining a missed meal; trends for the GP read together with the family's planned outings |
| `open_issues` | consent and GDPR, liability for an alert, versioning of the contract, fidelity of a partner's data |

The report must present this as a proposed use case, not a working integration
([report_alignment.md](report_alignment.md), row 20).

## End-to-end check

`docker compose run --rm e2e` (`backend/e2e.py`, profile `check`) plays day 49 at 3600x from its
start, as the ML smoke check does, then checks the whole chain through the backend: a new run and
both residents in `/api/state`; this run's Madrid day 10 June at >= 90 % with every metric in
`/api/metrics`; `/api/alerts`; the retained `home/twin/residents/{user}/state` of this run on MQTT;
the model's best guess against the labels over the UTC day from the backend's ledger, which must
equal the smoke check's 92.4 % within 3 points; and `/api/validation`. Afterwards the replay goes back
to the day, speed and pause it had. It takes about a minute; exit code 0 when all 7 checks pass.

## History (SQLite, volume `twin-data`)

| Table | Rows |
| --- | --- |
| `runs` | one per run: simulated start, wall-clock start, last simulated time |
| `ledger` | one per resident and simulated minute: what the twin saw at the end of the minute (room, provenance, detection, house gap, ambient outage, wristband alive, heart rate, the wristband's step count if one arrived, the debounced room) and the model's estimate for that minute |
| `health` | every gap: house gap, ambient outage, not detected, stale sensor (start, detected, end) |
| `alerts` | every alert with its status (active, resolved, expired, closed) and resolution; none stays active after its run ("closed: run ended") |
| `occurrences` | every judged routine window: seen, suppressed or raised, with its reasons |
| `daily` | one per resident and local date: the care metrics, the run they come from, its coverage (the guard above), the metrics version it was computed with and the minutes in the model's short history |
| `truth` | the dataset's labels, for validation only |

An existing database (the volume) gets new columns when the backend starts.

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
python -m pytest backend/tests        # transition, limits, messages, alerts, metrics, validation, service/API; one recorded day if the dataset is there (DTE_DATA_DIR)
docker compose run --rm e2e           # the running stack, end to end (above)
```
