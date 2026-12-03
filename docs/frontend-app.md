# The care portal

A second front end for the twin, at **http://localhost:8020/app/**: one calm care view for the person
who looks after the residents. It shows one resident at a time, their activity today and their
alerts, and nothing else, so it never overloads. There is no sign-in and there are no accounts. The
first dashboard at `/` stays as it was. The backend serves both (`frontend/` is mounted as static
files), so there is nothing to build: plain HTML, CSS and JavaScript modules, no framework.

## Open it

```bash
docker compose up -d --build        # or start the backend as in backend.md
```

Then open http://localhost:8020/app/ in a browser. It opens on Resident 1 straight away (`/app/` and
`#/` both go to `#/residents/user1`). The portal always uses its dark theme.

## The page

A top bar with the name on the left and the home clock on the right ("22:20 Sat 18 Jun · 60× speed";
"paused" while the replay is paused, and "no data for 34 s" when nothing arrives), then one centred
column (at most 1100 px):

1. **The Resident 1 / Resident 2 switch.**
2. **Today so far**: the resident's activity minute by minute, one colour per activity group, paler
   where the twin is unsure, and a dashed line at now. Drag across it to zoom into a stretch, down to
   10 minutes, then scroll sideways (or Shift and the wheel) or drag the whole-day strip under it to
   move along the day; Whole day, a double-click or Escape goes back. On the keyboard: the arrows, + and
   − to zoom. **List** shows the same day as a table of activities of 5 minutes or more.
3. **Alerts**: that resident's alerts, the open ones first, each with when and how it ended. A row
   opens the alert's page. With none, one line says so.

At 1280×720 the Alerts heading is on screen without scrolling.

## Pages that are not in the view

The alerts, home and validation pages are in no menu, but they still work by their address, for the
team and for questions after a demo:

| Page | Address | What it shows |
| --- | --- | --- |
| Alerts | `#/alerts`, `#/alerts/<id>` | The list of all alerts (open, watched now, earlier) and the chosen alert: what happened in words, what to check (only while it is open), its window with what the twin saw, how it ended, and the resident or room now. A row in the resident's Alerts panel opens it |
| Home and sensors | `#/home` | The wristbands and every sensor by room: last report, value, and the limit after which it counts as silent |
| Validation | `#/validation` | **Evaluation only**: accuracy per day against the dataset's labels, the care numbers from labels and from the twin, what the twin confuses, and time out of the home. Days with under 12 hours of labels are left out and named |

"Home Twin" in the top bar always leads back to the resident view.

The resident, the chart or list view and the zoomed stretch of today's chart (`?zoom=0800-1200`, kept
when switching resident) are in the address, so a link or a reload opens the same view.

## Data

Pages never call the network themselves; `js/data.js` does, and every page has a loading, an empty
and an error state. The resident view uses:

- `GET /api/state` and `WS /ws` for the live state. The socket's `metrics_changes` and
  `alerts_changes` counters make the page fetch the alert history and the day again, at most
  every 10 s; a jump of the replay (another run or day) fetches at once.
- `GET /api/alerts/history` for the earlier alerts.
- `GET /api/day?detail=1` for today's chart (both residents in one answer; the chart draws only the
  activity). Day loads are numbered, so an older answer that arrives late never replaces a newer one.
- `GET /api/status` every 10 s for the feed watchdog: when no message has arrived for a while (replay
  or broker down), the clock in the top bar says "no data for 34 s".

The hidden pages also read `GET /api/metrics`, `GET /api/limits` and `GET /api/validation`.

Times are in the home's time zone (Europe/Madrid), from the twin's clock, never the computer's.

## Code

| Path | What |
| --- | --- |
| `css/tokens.css` | Colours, type, spacing, radii and motion for light and dark |
| `css/base.css`, `css/ui.css`, `css/motion.css`, `css/app.css` | Base styles, shared components, keyframes and the app's layout, in cascade layers (`css/index.css`) |
| `js/main.js` | The top bar and its clock, the router, the live connection |
| `js/data.js` | Every request, the cache, the live socket |
| `js/words.js`, `js/model.js` | The carer's words for what the backend sends (names, rooms, sensors, alerts), and the list of alerts |
| `js/charts.js`, `js/inbox.js` | The SVG charts and the alert list |
| `js/pages/` | One file per page: `residents.js` is the care view |

It follows the team's UX/UI rules: one accent colour, the chart colour only for numbers drawn,
status colours always with a word or an icon, motion under 300 ms and none with reduced motion,
everything reachable by keyboard. The calm view was checked in Chrome at 1280×720 and 1920×1080 with
no console errors and live updates over `/ws`.

**Removed** (one calm care view: activity and alerts, no login): the sign-in page, the demo accounts
and their menu (with its demo scenarios "data arriving" and "nothing connected"), the sidebar, the
theme switch, and on the resident page the status sentence, the four numbers (sleep, meals, out of
the home, steps), the last 12 days, the routines the twin watches, the alert list beside the page
and the room, heart rate and steps lanes of today's chart.
