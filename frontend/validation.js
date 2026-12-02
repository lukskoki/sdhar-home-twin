// Validation (S5, F4). EVALUATION ONLY: it compares the twin with the dataset's labels, which a real
// home would not have (GET /api/validation, backend/validation.py). Nothing here feeds the other
// panels. Uses lineChart, CHROME, mode and the "well observed" rule from trends.js, and esc,
// dateLabel from app.js, at render time.
"use strict";

const valid = { body: null, signature: "", charts: [], timer: null, who: "all" };

const pctText = (v) => (v == null ? "–" : `${(v * 100).toFixed(1)}%`);

// accuracy charts: [key in accuracy, title, what it means]
const ACC = [
  ["shown_right", "Shown activity right", "the activity the dashboard shows equals the label; UNKNOWN counts as wrong"],
  ["sure_right", "Right when the model was sure", "only the minutes it showed an activity (status ok)"],
  ["unknown", "Shown as UNKNOWN", "low confidence or no data: the share of labelled minutes"],
];

// heatmap steps (dataviz sequential blue): light mode light -> dark, dark mode dark -> light, so
// "near zero" recedes toward the surface in both
const HEAT = {
  light: ["#cce3fd", "#9dc8f7", "#84b9f3", "#6aabf1", "#338ced", "#257de0", "#1b64be", "#0e3d7e"],
  dark: ["#0e3d7e", "#0f4a96", "#1757ac", "#1b64be", "#2370cd", "#338ced", "#519ced", "#84b9f3"],
};
const HEAT_BINS = [0.01, 0.05, 0.10, 0.20, 0.35, 0.50, 0.75];      // upper edges of steps 0..6
const heatStep = (s) => { let i = 0; while (i < HEAT_BINS.length && s >= HEAT_BINS[i]) i++; return i; };
const heatInk = (i) => (mode() === "light" ? (i >= 4 ? "#ffffff" : "#191919") : (i >= 6 ? "#0b0b0b" : "#ffffff"));

function weighted(days, key, weightKey) {
  let num = 0, den = 0;
  for (const d of days) {
    const a = d.accuracy, w = a[weightKey];
    if (a[key] == null || !w) continue;
    num += a[key] * w; den += w;
  }
  return den ? num / den : null;
}

function summaryLine(days, users) {
  const one = (ds) => `shown right ${pctText(weighted(ds, "shown_right", "estimated_minutes"))}, right when sure ${
    pctText(weighted(ds, "sure_right", "sure_minutes"))}, best guess right ${pctText(weighted(ds, "top_right", "estimated_minutes"))
    }, UNKNOWN ${pctText(weighted(ds, "unknown", "estimated_minutes"))}`;
  const minutes = days.reduce((n, d) => n + d.accuracy.estimated_minutes, 0);
  return `<p class="val-summary"><strong>All stored days</strong> (${minutes.toLocaleString("en-GB")} labelled minutes with an estimate): ${
    esc(one(days))}.</p><ul class="val-per-user">${users.map((u) =>
    `<li><strong>${esc(u)}</strong>: ${esc(one(days.filter((d) => d.user === u)))}</li>`).join("")}</ul>`;
}

function accuracyCharts(days, dates, users) {
  return ACC.map(([key, title, what]) => {
    const points = Object.fromEntries(users.map((u) => [u, dates.map((d) => {
      const row = days.find((r) => r.user === u && r.date === d);
      const a = row && row.accuracy;
      // the trends' convention: a day recorded for less than half is a gap (the 2-hour stub of 24 June)
      const mostly = row && row.coverage < 1 - MOSTLY_UNOBSERVED;
      return { y: a && a[key] != null && !mostly ? a[key] * 100 : null, hollow: !row || row.coverage < WELL_OBSERVED.coverage,
               row, a, mostly };
    })]));
    return { key, title, what, points };
  });
}

function accuracyTip(p, key) {
  if (p.mostly) return `day only ${Math.round(p.row.coverage * 100)}% recorded: not drawn`;
  if (!p.a || p.y == null) return "no labelled minute with an estimate";
  const base = key === "sure_right" ? p.a.sure_minutes : p.a.estimated_minutes;
  const parts = [`${p.y.toFixed(1)}% of ${base} min`];
  if (p.a.no_estimate_minutes) parts.push(`${p.a.no_estimate_minutes} labelled min without an estimate`);
  if (p.hollow) parts.push(`day ${Math.round(p.row.coverage * 100)}% recorded`);
  return parts.join(" · ");
}

// "the same": durations within 15 min (sleep in hours, OUT HOME in minutes), counts exactly
const sameWithin = (unit) => (unit === "h" ? 0.25 : unit === "min" ? 15 : 0);

function metricsTable(days, dates, users) {
  const titles = (days[0] && days[0].metrics) || [];
  const fmt = (v, unit) => (v == null ? "–" : unit === "h" ? hoursText(v) : `${Math.round(v * 10) / 10}`);
  const summary = titles.map((t) => {
    const cells = users.map((u) => {
      const both = days.filter((d) => d.user === u).map((d) => d.metrics.find((m) => m.metric === t.metric))
        .filter((m) => m && m.difference != null);
      if (!both.length) return `<td class="none">not computable from both</td>`;
      const same = both.filter((m) => Math.abs(m.difference) <= sameWithin(t.unit)).length;
      const mean = both.reduce((s, m) => s + m.difference, 0) / both.length;
      const meanAbs = both.reduce((s, m) => s + Math.abs(m.difference), 0) / both.length;
      // hours as minutes, minutes whole, counts to one decimal
      const show = (v) => (t.unit === "h" ? `${Math.round(v * 60)} min` : t.unit === "min" ? `${Math.round(v)} min`
        : `${Math.round(v * 10) / 10}`);
      return `<td>${same} of ${both.length} days the same${t.unit === "h" || t.unit === "min" ? " (± 15 min)" : ""}<span class="sub">mean difference ${
        mean >= 0 ? "+" : "−"}${show(Math.abs(mean))} (twin − labels), mean size ${show(meanAbs)}</span></td>`;
    }).join("");
    return `<tr><th scope="row">${esc(t.title)}<span class="sub">${esc(t.source)}</span></th>${cells}</tr>`;
  }).join("");
  const perDay = dates.map((d) => `<tr><th scope="row">${esc(dateLabel(d))}</th>${users.map((u) => {
    const row = days.find((r) => r.user === u && r.date === d);
    return titles.map((t) => {
      const m = row && row.metrics.find((x) => x.metric === t.metric);
      if (!m) return `<td class="none">–</td>`;
      const differ = m.difference != null && Math.abs(m.difference) > sameWithin(t.unit);
      return `<td${differ ? ' class="differ"' : ""}>${fmt(m.from_labels, t.unit)} → ${fmt(m.from_twin, t.unit)}</td>`;
    }).join("");
  }).join("")}</tr>`).join("");
  return `<table class="metrics val-metrics"><thead><tr><th scope="col">Metric</th>${users.map((u) =>
    `<th scope="col">${esc(u)}</th>`).join("")}</tr></thead><tbody>${summary}</tbody></table>
    <details class="val-details"><summary>Every day: from the labels → from the twin</summary><div class="scroll">
    <table class="trend-table"><thead><tr><th scope="col" rowspan="2">Day</th>${users.map((u) =>
      `<th scope="colgroup" colspan="${titles.length}">${esc(u)}</th>`).join("")}</tr><tr>${users.map(() =>
      titles.map((t) => `<th scope="col">${esc(t.title)}</th>`).join("")).join("")}</tr></thead><tbody>${perDay}</tbody></table>
    </div></details>`;
}

function locationTable(loc, users) {
  const who = [...users, "all"].filter((u) => loc[u]);
  if (!who.length) return `<p class="small muted">No location result.</p>`;
  const pr = (x) => `${pctText(x.precision)} / ${pctText(x.recall)}<span class="sub">${x.tp.toLocaleString("en-GB")} right, ${
    x.fp.toLocaleString("en-GB")} said out while in, ${x.fn.toLocaleString("en-GB")} missed</span>`;
  const rows = [
    ["BLE “away”", "observed: BLE reports the resident away", (s) => pr(s.out_minutes.away)],
    ["Hall rule “likely out”", "estimated: BLE silent after the hallway", (s) => pr(s.out_minutes.likely_out)],
    ["Either: the twin's time out", "what the daily panel counts", (s) => pr(s.out_minutes.either)],
    ["Labelled OUT HOME minutes BLE could not place", "", (s) => `${s.unobserved_out_minutes.toLocaleString("en-GB")} of ${
      s.labelled_out_minutes.toLocaleString("en-GB")}`],
    ["Night bathroom visits in the labelled sleep", "BLE (debounced) against labelled bathroom episodes",
      (s) => `${s.night_bathroom.same} of ${s.night_bathroom.nights} nights the same<span class="sub">BLE ${
        s.night_bathroom.from_ble} visits, labels ${s.night_bathroom.from_labels}</span>`],
  ];
  return `<p class="hint">Minute by minute over the recorded, labelled minutes; the label OUT HOME is the truth.
      Precision: of the minutes BLE said “out”, the share the labels agree with. Recall: of the labelled OUT HOME
      minutes, the share BLE said “out”.</p>
    <table class="metrics val-metrics"><thead><tr><th scope="col">Reading</th>${who.map((u) =>
      `<th scope="col">${u === "all" ? "both" : esc(u)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(([t, s, f]) => `<tr><th scope="row">${esc(t)}${s ? `<span class="sub">${esc(s)}</span>` : ""}</th>${
      who.map((u) => `<td>${f(loc[u])}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}

function confusionTable(counts, classes) {
  const labels = classes.filter((c) => counts[c]);
  const shown = classes.filter((c) => c === "UNKNOWN" || labels.some((l) => counts[l][c]));
  const steps = HEAT[mode()];
  const head = `<tr><th scope="col" class="corner">label ↓ · shown →</th>${shown.map((c) =>
    `<th scope="col" class="v"><span>${esc(c.toLowerCase())}</span></th>`).join("")}<th scope="col">minutes</th></tr>`;
  const body = labels.map((l) => {
    const row = counts[l], total = Object.values(row).reduce((a, b) => a + b, 0);
    return `<tr><th scope="row">${esc(l.toLowerCase())}</th>${shown.map((c) => {
      const n = row[c] || 0, s = n / total;
      if (!n) return `<td class="${c === l ? "diag" : ""}"></td>`;
      const i = heatStep(s);
      return `<td class="${c === l ? "diag" : ""}" style="background:${steps[i]};color:${heatInk(i)}"
        title="labelled ${esc(l)}, shown ${esc(c)}: ${n} min (${(s * 100).toFixed(1)}% of the label's minutes)">${s >= 0.01 ? Math.round(s * 100) : "·"}</td>`;
    }).join("")}<td class="n">${total.toLocaleString("en-GB")}</td></tr>`;
  }).join("");
  const legend = `<p class="heat-legend"><span>share of the label's minutes:</span>${steps.map((c, i) =>
    `<span class="step" style="background:${c};color:${heatInk(i)}">${i === 0 ? "<1" : Math.round(HEAT_BINS[i - 1] * 100)}${i === steps.length - 1 ? "+" : ""}</span>`).join("")}<span>%</span></p>`;
  return `${legend}<div class="scroll"><table class="confusion"><thead>${head}</thead><tbody>${body}</tbody></table></div>`;
}

function renderValidation(force) {
  const b = valid.body;
  const box = $("validation");
  if (!b || typeof Chart === "undefined") return;
  valid.charts.forEach((c) => c.destroy());
  valid.charts = [];
  const days = b.days.filter((d) => d.accuracy.labelled_minutes > 0);
  const top = weighted(days, "top_right", "estimated_minutes");
  $("val-sum").textContent = top == null ? "no labelled day yet · evaluation only"
    : `${pctText(top).replace("%", " %")} best guess right · evaluation only`;
  if (!days.length) {
    box.innerHTML = `<p class="small muted">No stored day with labels yet. The labels arrive with the replay (true_activity); <code>docker compose run --rm prefill</code> records all days.</p>`;
    return;
  }
  const dates = [...new Set(days.map((d) => d.date))].sort();
  const users = [...new Set(days.map((d) => d.user))].sort();
  const charts = accuracyCharts(days, dates, users);
  const whoOptions = [["all", "both residents"], ...users.map((u) => [u, u])];
  box.innerHTML = `${summaryLine(days, users)}
    <h3 class="val-h">Accuracy per day</h3>
    <div class="trend-grid">${charts.map((c) => `<figure class="trend">
      <figcaption><span class="t">${esc(c.title)}</span><span class="u">% of labelled minutes</span></figcaption>
      <p class="what">${esc(c.what)}</p>
      <div class="canvas-wrap"><canvas id="val-${c.key}" role="img"></canvas></div></figure>`).join("")}</div>
    <h3 class="val-h">Care metrics: the twin against the labels</h3>
    <p class="hint">Each metric the labels can check, with the twin's source under its name. The model's metrics are
      computed again with the labels in place of its estimates (the same metrics.py). Time out of home and OUT HOME are
      counted over the day's labelled minutes only. Night bathroom visits from the labels are the labelled bathroom
      episodes inside the labelled sleep. Steps and heart rate have no label to check them against.</p>
    ${metricsTable(days, dates, users)}
    <h3 class="val-h">Location (BLE) against the labels</h3>
    ${locationTable(b.location || {}, users)}
    <h3 class="val-h">Confusion: labelled activity by shown activity</h3>
    <div class="who"><label for="val-who">Residents</label> <select id="val-who">${whoOptions.map(([v, t]) =>
      `<option value="${v}"${v === valid.who ? " selected" : ""}>${esc(t)}</option>`).join("")}</select></div>
    <div id="val-confusion">${confusionTable(b.confusion[valid.who] || {}, b.classes)}</div>`;
  const labels = dates.map(dateLabel);
  for (const c of charts) {
    const canvas = $(`val-${c.key}`);
    canvas.setAttribute("aria-label", `${c.title} per day, ${users.map((u) => {
      const ys = c.points[u].filter((p) => p.y != null).map((p) => p.y);
      return ys.length ? `${u} from ${Math.min(...ys).toFixed(0)}% to ${Math.max(...ys).toFixed(0)}%` : `${u} none`;
    }).join("; ")}. The table under "Every day" and the summary above give the numbers.`);
    valid.charts.push(lineChart(canvas, labels, users, c.points,
      { zero: true, min: 0, max: 100, tick: (v) => `${v}%`, tip: (p) => accuracyTip(p, c.key) }));
  }
  $("val-who").addEventListener("change", (e) => {
    valid.who = e.target.value;
    $("val-confusion").innerHTML = confusionTable(b.confusion[valid.who] || {}, b.classes);
  });
}

function loadValidation(days) {
  const signature = JSON.stringify((days || []).map((d) => [d.user, d.date, d.run_id, d.computed_at]));
  if (signature === valid.signature) return;
  clearTimeout(valid.timer);
  valid.timer = setTimeout(() => {           // the heaviest request: at most every 3 s while a prefill runs
    valid.timer = null;
    fetch("/api/validation").then((r) => r.json()).then((b) => {
      valid.signature = signature; valid.body = b; renderValidation();
    }).catch(() => {});
  }, valid.body ? 3000 : 0);
}
