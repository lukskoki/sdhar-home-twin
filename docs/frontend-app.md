# The care portal

A second front end for the twin, at **http://localhost:8020/app/**, made for the person who signs in
to look after the residents: their alerts, what they do now, their day and their last 12 days. The
first dashboard at `/` stays as it was. The backend serves both (`frontend/` is mounted as static
files), so there is nothing to build: plain HTML, CSS and JavaScript modules, no framework.

## Open it

```bash
docker compose up -d --build        # or start the backend as in backend.md
```

Then open http://localhost:8020/app/ in a browser. Sign in with a demo account: **carer / carer** (a carer on the evening shift) or **engineer /
engineer** (the same pages, plus demo scenarios in the person menu: the app while data arrives, and
with nothing connected). The backend has no sign-in yet, so the accounts are checked in the browser
and the sign-in page says so.

## Pages

| Page | Address | What it shows |
| --- | --- | --- |
| Residents | `#/residents/user1` | The alerts on the left (open, watched now, earlier) and one resident's page beside them, with a Resident 1 / Resident 2 switch: what they do now and where, four numbers (sleep last night, meals today, time out of the home, steps), today minute by minute (activity, room, heart rate, steps; drag across it to zoom into a stretch, down to 10 minutes, then scroll sideways (or Shift and the wheel) or drag the whole-day strip under it to move along the day; Whole day or a double-click goes back), the last 12 days against their usual, the routines the twin watches and their alerts |
| Alerts | `#/alerts/<id>` | The same list, and the chosen alert: what happened in words, what to check (only while it is open), its window with what the twin saw, how it ended, and the resident or room now |
| Home and sensors | `#/home` | The wristbands and every sensor by room: last report, value, and the limit after which it counts as silent |
| Validation | `#/validation` | **Evaluation only**: accuracy per day against the dataset's labels, the care numbers from labels and from the twin, what the twin confuses, and time out of the home. Days with under 12 hours of labels are left out and named |

The resident, the filter of the list, the chart or table views and the zoomed stretch of today's chart
(`?zoom=0800-1200`, kept when switching resident) are in the address, so a link or a reload opens the
same view.

## Data

Pages never call the network themselves; `js/data.js` does, and every page has a loading, an empty
and an error state.

- `GET /api/state` and `WS /ws` for the live state. The socket's `metrics_changes` and
  `alerts_changes` counters make the pages fetch the days and the alert history again, at most
  every 10 s; a jump of the replay (another run or day) fetches at once.
- `GET /api/alerts/history`, `GET /api/metrics`, `GET /api/limits`, `GET /api/validation`.
- `GET /api/day?detail=1` for today's chart (both residents in one answer). Day loads are numbered,
  so an older answer that arrives late never replaces a newer one.
- `GET /api/status` every 10 s for the feed watchdog: when no message has arrived for a while (replay
  or broker down), the clock in the sidebar says "No data from the home for 34 s".

Times are in the home's time zone (Europe/Madrid), from the twin's clock, never the computer's.

## Code

| Path | What |
| --- | --- |
| `css/tokens.css` | Colours, type, spacing, radii and motion for light and dark |
| `css/base.css`, `css/ui.css`, `css/motion.css`, `css/app.css` | Base styles, shared components, keyframes and the app's layout, in cascade layers (`css/index.css`) |
| `js/main.js` | Sign-in, the sidebar, the router, the live connection |
| `js/data.js` | Every request, the cache, the live socket, the demo scenarios |
| `js/words.js`, `js/model.js` | The carer's words for what the backend sends (names, rooms, sensors, alerts), and the list of alerts |
| `js/charts.js`, `js/inbox.js` | The SVG charts and the alert list |
| `js/pages/` | One file per page |

It follows the team's UX/UI rules: one accent colour, the chart colour only for numbers drawn,
status colours always with a word or an icon, motion under 300 ms and none with reduced motion,
everything reachable by keyboard. It was checked in Chromium at 1440, 768 and 360 px wide, in light
and dark, with no console errors and nothing scrolling sideways on a phone.
