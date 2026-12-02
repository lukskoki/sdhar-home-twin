// Trends (S4, F3): one small chart per care metric over the stored days, both residents in each.
// Uses the same stored days as the "Daily care" panel (GET /api/metrics); Chart.js is vendored in
// vendor/ (MIT, see vendor/README.md). Loaded before app.js, whose helpers (esc, dateLabel,
// minutesText) it calls at render time.
//
// Reading rules, the same as the daily panel's:
//   - a filled point is a well-observed day: the run recorded >= 90 % of it and < 10 % of the
//     metric's span was unobserved; a hollow point (and a dashed line into it) is a partly observed
//     day, whose value may be "at least";
//   - a gap is a day the twin could not compute (never drawn as 0), or one whose metric was more
//     than half unobserved: a count from a 2-hour stub of a day would read as a drop to 0. The
//     table still lists it as "mostly unobserved";
//   - for meals and medication, which the home can only see at home, a gap because the resident was
//     out of home for more than half the day says so: "mostly out of home (meals outside are not
//     observed)", distinct from "not computable" and "mostly unobserved";
//   - medication has no line for a resident whose dose routine is not monitored (user1's is
//     irregular): "no dose seen" there is not a missed dose, so a 0 would mislead. The chart says
//     "not monitored" for that resident instead, and the table lists the counts;
//   - each chart has its own unit and axis (no shared or dual axes).
"use strict";

const WELL_OBSERVED = { coverage: 0.9, unobserved: 0.1 };
const MOSTLY_UNOBSERVED = 0.5;       // a metric more unobserved than this is not drawn
const MONITORED_ONLY = new Set(["medication"]);   // drawn only for residents whose routine is watched
// metrics the home only sees at home (backend: out_of_home_min), and what goes unseen outside
const AT_HOME_ONLY = { meals: "meals", medication: "doses" };
// the alerts each chart lists for a day (the day's alerts of that resident: row.alerts)
const ALERT_KINDS = { meals: "meal_not_confirmed", medication: "medication_not_confirmed" };
const dayAlerts = (p) => (p.row && p.key in ALERT_KINDS ? (p.row.alerts || []).filter((a) => a.kind === ALERT_KINDS[p.key]) : []);
const outOfHomeText = (key) => `mostly out of home (${AT_HOME_ONLY[key]} outside are not observed)`;

// [metric key, title, unit label, value -> plotted number, plotted number -> text, y axis starts at 0]
const TREND_METRICS = [
  ["sleep", "Sleep (night)", "hours", (m) => m.value, hoursText, true],
  ["night_bathroom_visits", "Night bathroom visits", "visits", (m) => m.value, (v) => `${v}`, true],
  ["meals", "Meals", "meals", (m) => m.value, (v) => `${v}`, true],
  ["medication", "Medication", "doses", (m) => m.value, (v) => `${v} ${v === 1 ? "dose" : "doses"}`, true],
  ["time_out_of_home", "Time out of home", "hours", (m) => m.value / 60, hoursText, true],
  ["steps", "Steps", "steps per day", (m) => m.value, (v) => Math.round(v).toLocaleString("en-GB"), true],
  ["heart_rate", "Heart rate (day mean)", "bpm", (m) => m.value, (v) => `${Math.round(v)} bpm`, false],
];

// Colour follows the resident, never the rank: user1 = categorical slot 1, user2 = slot 2, in both
// modes (validated with the dataviz validator: light and dark pass; orange on white is below 3:1,
// so every chart has direct labels and a table view).
const SERIES = {
  light: { user1: "#257de0", user2: "#f47230" },
  dark: { user1: "#338ced", user2: "#e76624" },
};
const CHROME = {
  light: { surface: "#ffffff", ink: "#191919", ink2: "#666666", grid: "#e7e7e7", axis: "#c2c2c2" },
  dark: { surface: "#191919", ink: "#efefef", ink2: "#9c9c9c", grid: "#303030", axis: "#474747" },
};
const darkQuery = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
const mode = () => (darkQuery && darkQuery.matches ? "dark" : "light");

const trends = { charts: [], days: [], signature: "" };

function hoursText(v) {
  if (v == null) return "–";
  const h = Math.floor(v), m = Math.round((v - h) * 60);
  return m === 60 ? `${h + 1} h 00` : `${h} h ${String(m).padStart(2, "0")}`;
}

function wellObserved(row, m) {
  return row.coverage >= WELL_OBSERVED.coverage && (m.unobserved_share ?? 1) < WELL_OBSERVED.unobserved;
}

// One point per stored date: {y, hollow, row, m}; y null = not computable or not recorded.
function seriesPoints(days, dates, user, key, value) {
  return dates.map((d) => {
    const row = days.find((r) => r.user === user && r.date === d);
    const m = row && row.metrics[key];
    if (!m) return { y: null, hollow: false, row: null, m: null, key };
    if (MONITORED_ONLY.has(key) && m.monitoring && !m.monitoring.monitored) {
      return { y: null, hollow: false, row, m, key, unmonitored: m.monitoring.reason, v: m.value == null ? null : value(m) };
    }
    const mostly = m.value != null && (m.unobserved_share ?? 1) > MOSTLY_UNOBSERVED;
    // a gap whose cause is time out of home: out of home for more than half of the day
    const outGap = key in AT_HOME_ONLY && (m.value == null || mostly) &&
      (m.out_of_home_min ?? 0) / (row.day_minutes || 1440) > MOSTLY_UNOBSERVED;
    return { y: m.value == null || mostly ? null : value(m), hollow: !wellObserved(row, m), row, m, mostly, key,
             outGap: outGap ? outOfHomeText(key) : null, v: m.value == null ? null : value(m) };
  });
}

// Direct labels at each line's last point, in text ink (never the series colour), nudged apart
// when the two ends are close.
const endLabels = {
  id: "endLabels",
  afterDatasetsDraw(chart) {
    const { ctx, chartArea } = chart;
    const c = CHROME[mode()];
    const ends = [];
    chart.data.datasets.forEach((ds, i) => {
      const meta = chart.getDatasetMeta(i);
      if (meta.hidden) return;
      for (let j = ds.data.length - 1; j >= 0; j--) {
        if (ds.data[j] != null) { ends.push({ y: meta.data[j].y, x: meta.data[j].x, text: ds.label }); break; }
      }
    });
    ends.sort((a, b) => a.y - b.y);
    for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 13) ends[i].y = ends[i - 1].y + 13;
    ctx.save();
    ctx.font = "12px system-ui, -apple-system, 'Segoe UI', sans-serif";
    ctx.fillStyle = c.ink2;
    ctx.textBaseline = "middle";
    for (const e of ends) ctx.fillText(e.text, Math.min(e.x + 8, chartArea.right + 6), e.y);
    ctx.restore();
  },
};

// A hairline at the hovered date (the tooltip lists both residents for it).
const crosshair = {
  id: "crosshair",
  afterDraw(chart) {
    const active = chart.tooltip && chart.tooltip.getActiveElements();
    if (!active || !active.length) return;
    const { ctx, chartArea } = chart;
    ctx.save();
    ctx.strokeStyle = CHROME[mode()].axis;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(active[0].element.x, chartArea.top);
    ctx.lineTo(active[0].element.x, chartArea.bottom);
    ctx.stroke();
    ctx.restore();
  },
};

// The resident's routine is not monitored: why, in the backend's words ("irregular routine").
const notMonitored = (p) => `not monitored (${p.unmonitored}): not drawn`;

function tooltipLine(p, fmt) {
  const line = baseTooltipLine(p, fmt), alerts = alertsLine(dayAlerts(p));
  return alerts ? `${line} · ${alerts}` : line;
}

function baseTooltipLine(p, fmt) {
  if (!p.m) return "not recorded";
  if (p.unmonitored) return notMonitored(p);
  const pct = shareText(p.m.unobserved_share ?? 1);
  if (p.outGap) return `${p.v != null ? `${fmt(p.v)} · ` : ""}${p.outGap}: not drawn`;
  if (p.y == null) return p.mostly ? `mostly unobserved (${pct}): not drawn` : p.m.note || "not computable";
  const parts = [fmt(p.y), `${pct} unobserved`];
  if (p.row.coverage < 1) parts.push(`day ${Math.round(p.row.coverage * 100)}% recorded`);
  if (p.m.note) parts.push(p.m.note);
  return parts.join(" · ");
}

function trendTable(dates, users, points, fmt) {
  const cell = (p) => {
    const html = baseCell(p), alerts = alertsLine(dayAlerts(p));
    return alerts ? html.replace(/<\/td>$/, ` <span class="sub alert-sub">${esc(alerts)}</span></td>`) : html;
  };
  const baseCell = (p) => {
    if (!p.m) return `<td class="none">not recorded</td>`;
    const pct = shareText(p.m.unobserved_share ?? 1);
    if (p.unmonitored) return `<td class="none">${esc(p.m.headline ?? p.m.note ?? "not computable")} <span class="sub">${
      esc(notMonitored(p))}</span></td>`;
    if (p.outGap) return `<td class="none">${p.v != null ? `${esc(fmt(p.v))} ` : ""}<span class="sub">${esc(p.outGap)}, not drawn (${
      pct} unobserved)</span></td>`;
    if (p.mostly) return `<td class="none">${esc(fmt(p.v))} <span class="sub">mostly unobserved (${pct}), not drawn${
      p.m.note ? `; ${esc(p.m.note)}` : ""}</span></td>`;
    if (p.y == null) return `<td class="none">${esc(p.m.note || "not computable")}</td>`;
    return `<td>${esc(fmt(p.y))}${p.hollow ? ` <span class="sub">${pct} unobserved${p.row.coverage < WELL_OBSERVED.coverage
      ? `, day ${Math.round(p.row.coverage * 100)}% recorded` : ""}</span>` : ""}</td>`;
  };
  return `<table class="trend-table"><thead><tr><th scope="col">Day</th>${users.map((u) => `<th scope="col">${esc(u)}</th>`).join("")}</tr></thead>
    <tbody>${dates.map((d, i) => `<tr><th scope="row">${esc(dateLabel(d))}</th>${users.map((u) => cell(points[u][i])).join("")}</tr>`).join("")}</tbody></table>`;
}

// The residents a chart leaves out because their routine is not monitored, and why.
function unmonitored(users, points) {
  return users.map((u) => [u, points[u].find((p) => p.unmonitored)]).filter(([u, p]) => p &&
    points[u].every((q) => q.y == null)).map(([u, p]) => [u, p.unmonitored]);
}

function summary(title, users, points, fmt) {
  const off = new Map(unmonitored(users, points));
  return `${title}: ` + users.map((u) => {
    if (off.has(u)) return `${u} not monitored (${off.get(u)}), not drawn`;
    const ys = points[u].filter((p) => p.y != null);
    const out = points[u].filter((p) => p.outGap);
    const outText = out.length ? `, ${out.length} more days ${out[0].outGap}` : "";
    return (ys.length ? `${u} from ${fmt(Math.min(...ys.map((p) => p.y)))} to ${fmt(Math.max(...ys.map((p) => p.y)))} over ${ys.length} days`
      : `${u} not computable on any day`) + outText;
  }).join("; ") + ". The table below lists every day.";
}

// A line per resident over dates, the panel's way: fixed colours, filled/hollow points, dashed into a
// hollow one, gaps for null, end labels, a hairline hover listing both residents. points[user] =
// [{y, hollow, ...}]; opts: zero (y from 0), tick (y tick text), tip (point -> hover text), min, max.
function lineChart(canvas, labels, users, points, opts) {
  const c = CHROME[mode()], col = SERIES[mode()];
  const datasets = users.map((u) => {
    const color = col[u] || c.ink2, pts = points[u];
    return {
      label: u, data: pts.map((p) => p.y), points: pts,
      borderColor: color, borderWidth: 2, tension: 0,
      pointRadius: 4, pointHoverRadius: 6, pointHitRadius: 12, pointBorderWidth: 2,
      pointBorderColor: color,
      pointBackgroundColor: pts.map((p) => (p.hollow ? c.surface : color)),
      segment: { borderDash: (ctx) => (pts[ctx.p0DataIndex].hollow || pts[ctx.p1DataIndex].hollow ? [4, 4] : undefined) },
      spanGaps: false,
    };
  });
  return new Chart(canvas, {
    type: "line",
    data: { labels, datasets },
    plugins: [endLabels, crosshair],
    options: {
      animation: false, responsive: true, maintainAspectRatio: false,
      layout: { padding: { right: 44, top: 6 } },
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false },          // one legend for the whole panel, plus direct labels
        tooltip: {
          backgroundColor: c.surface, titleColor: c.ink, bodyColor: c.ink, borderColor: c.axis, borderWidth: 1,
          padding: 8, boxPadding: 4, usePointStyle: true,
          callbacks: {
            label: (item) => `${item.dataset.label}: ${opts.tip(item.dataset.points[item.dataIndex])}`,
            labelPointStyle: () => ({ pointStyle: "circle", rotation: 0 }),
          },
        },
      },
      scales: {
        x: { grid: { display: false }, border: { color: c.axis },
             ticks: { color: c.ink2, maxRotation: 0, autoSkip: true, autoSkipPadding: 12, font: { size: 11 } } },
        y: { beginAtZero: !!opts.zero, min: opts.min, max: opts.max, grid: { color: c.grid }, border: { display: false },
             ticks: { color: c.ink2, font: { size: 11 }, maxTicksLimit: 5, callback: opts.tick } },
      },
    },
  });
}

function renderTrends(days) {
  if (typeof Chart === "undefined") return;
  const box = $("trends");
  const dates = [...new Set(days.map((d) => d.date))].sort();
  const users = [...new Set(days.map((d) => d.user))].sort();
  const signature = `${mode()}|${JSON.stringify(days.map((d) => [d.user, d.date, d.run_id, d.computed_at]))}`;
  if (signature === trends.signature) return;      // nothing new: keep the charts (and any open table)
  trends.signature = signature;
  trends.days = days;
  trends.charts.forEach((c) => c.destroy());
  trends.charts = [];
  if (dates.length < 2) {
    box.innerHTML = `<p class="small muted">${dates.length ? "One day stored so far: trends need at least two." :
      "No day recorded yet."} <code>docker compose run --rm prefill</code> records all of the replay's days.</p>`;
    return;
  }
  const open = new Set([...box.querySelectorAll("details[open]")].map((d) => d.dataset.key));
  box.innerHTML = TREND_METRICS.map(([key, title, unit]) => `<figure class="trend">
      <figcaption><span class="t">${esc(title)}</span><span class="u">${esc(unit)}</span></figcaption>
      <p class="trend-note" id="trend-note-${key}" hidden></p>
      <div class="canvas-wrap"><canvas id="trend-${key}" role="img"></canvas></div>
      <details data-key="${key}"${open.has(key) ? " open" : ""}><summary>Table</summary><div id="trend-table-${key}"></div></details>
    </figure>`).join("");
  const labels = dates.map(dateLabel);
  for (const [key, title, unit, value, fmt, zero] of TREND_METRICS) {
    const points = Object.fromEntries(users.map((u) => [u, seriesPoints(days, dates, u, key, value)]));
    $(`trend-table-${key}`).innerHTML = trendTable(dates, users, points, fmt);
    const canvas = $(`trend-${key}`);
    canvas.setAttribute("aria-label", summary(title, users, points, fmt));
    const off = unmonitored(users, points), note = $(`trend-note-${key}`);
    const offUsers = new Set(off.map(([u]) => u));
    const outDays = users.filter((u) => !offUsers.has(u)).map((u) => [u, points[u].filter((p) => p.outGap).length])
      .filter(([, n]) => n);
    const sw = (u) => `<span class="swatch s${esc(u.replace("user", ""))}"></span>`;
    note.innerHTML = [
      ...off.map(([u, why]) => `${sw(u)}<span>${esc(u)}: not monitored (${esc(why)}), no line</span>`),
      ...outDays.map(([u, n]) => `${sw(u)}<span>${esc(u)}: ${n} ${n === 1 ? "day" : "days"} ${esc(outOfHomeText(key))}, not drawn</span>`),
    ].map((x) => `<span class="item">${x}</span>`).join("");
    note.hidden = !note.innerHTML;
    const tick = (v) => (unit === "hours" ? `${v} h` : Number(v).toLocaleString("en-GB"));
    const chart = lineChart(canvas, labels, users, points, { zero, tick, tip: (p) => tooltipLine(p, fmt) });
    trends.charts.push(chart);
  }
}

if (darkQuery && darkQuery.addEventListener) {
  darkQuery.addEventListener("change", () => {
    trends.signature = ""; renderTrends(trends.days);
    if (typeof renderValidation === "function") renderValidation(true);
  });
}
