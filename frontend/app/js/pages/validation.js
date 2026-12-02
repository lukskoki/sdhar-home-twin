// Validation (evaluation only): the twin against the dataset's labels on the stored days. Right per day,
// the share shown as "Not sure", the care numbers against the labels, what it confuses, and the
// out-of-home detection. Data: GET /api/validation.

import { $, $$, esc, pct, dateLabel, dateShort, replaceParams, sentence } from "../core.js";
import { icon } from "../icons.js";
import { getValidation } from "../data.js";
import { barsChart } from "../charts.js";
import { RESIDENTS, residentName, GROUPS } from "../words.js";

const GROUP_OF = {
  SLEEP: "SLEEP", COOK: "FOOD", "MAKE SIMPLE FOOD": "FOOD", EAT: "FOOD", DISHWASHING: "FOOD",
  "BATHROOM ACTIVITY": "HYGIENE", SHOWER: "HYGIENE", DRESS: "HYGIENE", CHORES: "HOUSEWORK", LAUNDRY: "HOUSEWORK", PET: "HOUSEWORK",
  "TAKE MEDS": "MEDICATION", "WATCH TV": "LEISURE", READ: "LEISURE", RELAX: "LEISURE", MEDITATE: "LEISURE",
  WORK: "WORK", "OUT HOME": "OUT HOME", OTHER: "OTHER", UNKNOWN: "UNKNOWN",
};

const MIN_LABELLED = 720;

export async function render(main, { route, banner }) {
  document.title = "Validation · Home Twin";
  main.innerHTML = `<div class="content">${banner}<div class="skeleton skeleton--title"></div><div class="kpis">${'<div class="skeleton skeleton--kpi"></div>'.repeat(4)}</div><div class="skeleton skeleton--chart"></div></div>`;
  let v;
  try { v = await getValidation(); } catch (e) {
    main.innerHTML = `<div class="content">${banner}<header class="page-head"><div class="page-head-text"><h1 class="page-title" tabindex="-1">Validation</h1><p class="page-sub">Evaluation only: the twin against the dataset's labels.</p></div></header>
      <div class="panel state-error"><div class="empty-title">The validation did not load</div><p class="muted">${esc(e.plain || "")}</p><button class="btn" type="button" data-reload>${icon("refresh-cw")}Try again</button></div></div>`;
    return {};
  }
  const d = { v, params: route.params };
  draw(main, d, banner);
  return { params(p) { d.params = p; draw(main, d, banner); } };
}

function weighted(days, key, weight = "labelled_minutes") {
  let num = 0, den = 0;
  for (const x of days) {
    const a = x.accuracy || {};
    const w = weight === "sure_minutes" ? a.sure_minutes : a.labelled_minutes;
    if (a[key] == null || !w) continue;
    num += a[key] * w; den += w;
  }
  return den ? num / den : null;
}

function draw(main, d, banner) {
  const { v } = d;
  // a day with under 12 hours of labels (the replay's last, partial day) would show as a full bar
  const labelled = (v.days || []).filter((x) => x.accuracy?.labelled_minutes);
  const days = labelled.filter((x) => x.accuracy.labelled_minutes >= MIN_LABELLED);
  const partial = [...new Set(labelled.filter((x) => x.accuracy.labelled_minutes < MIN_LABELLED).map((x) => x.date))].sort();
  if (!days.length) {
    main.innerHTML = `<div class="content">${banner}<header class="page-head"><div class="page-head-text"><h1 class="page-title" tabindex="-1">Validation</h1><p class="page-sub">Evaluation only: the twin against the dataset's labels.</p></div></header>
      <div class="empty"><div class="empty-title">No stored day to check yet</div><p>Validation needs at least one full day replayed and stored. It then compares the twin with the dataset's labels, minute by minute.</p></div></div>`;
    return;
  }
  const right = weighted(days, "shown_right"), sure = weighted(days, "sure_right", "sure_minutes"), unknown = weighted(days, "unknown");
  const sureShare = days.reduce((s, x) => s + (x.accuracy.sure_minutes || 0), 0) / days.reduce((s, x) => s + x.accuracy.labelled_minutes, 0);
  const dates = [...new Set(days.map((x) => x.date))].sort();
  const loc = v.location || {};
  const either = RESIDENTS.map((u) => loc[u]?.out_minutes?.either).filter(Boolean);
  const recall = either.length ? either.reduce((s, e) => s + e.tp, 0) / either.reduce((s, e) => s + e.tp + e.fn, 0) : null;
  const precision = either.length ? either.reduce((s, e) => s + e.tp, 0) / either.reduce((s, e) => s + e.tp + e.fp, 0) : null;
  const who = d.params.get("who") || "all";
  const view = d.params.get("days") === "table" ? "table" : "charts";

  main.innerHTML = `<div class="content">${banner}
    <header class="page-head"><div class="page-head-text">
      <h1 class="page-title" tabindex="-1">The twin shows the right activity on ${pct(right)} of minutes</h1>
      <p class="page-sub">Evaluation only: compared with the dataset's labels, which a real home would not have. Stored days ${esc(dateShort(dates[0]))} to ${esc(dateShort(dates[dates.length - 1]))}, both residents${partial.length ? `. Left out, with under 12 hours of labels: ${esc(partial.map((x) => dateShort(x)).join(", "))}` : ""}.</p>
    </div></header>
    <div class="kpis">
      ${kpi("Right, as shown", pct(right), "a minute shown as Not sure counts as wrong", "v-days")}
      ${kpi("Right when sure", pct(sure), `on the ${pct(sureShare)} of minutes it is sure`, "v-days")}
      ${kpi("Shown as Not sure", pct(unknown), "instead of a guess below the threshold", "v-confusion")}
      ${recall != null ? kpi("Time out of the home found", pct(recall), `${pct(precision)} of the minutes it calls out are out`, "v-location") : ""}
    </div>
    <section class="panel" id="v-days" aria-labelledby="v-days-title">
      <div class="panel-head"><h2 class="panel-title" id="v-days-title">Right per day</h2><span class="panel-aside">share of labelled minutes where the shown activity matches the label</span>
        <div class="seg view-switch" role="radiogroup" aria-label="Show the days as">
          <button type="button" role="radio" aria-checked="${view === "charts"}" data-days="charts">Charts</button>
          <button type="button" role="radio" aria-checked="${view === "table"}" data-days="table">Table</button></div></div>
      ${view === "charts" ? `<div class="multiples">${RESIDENTS.map((u) => `<div><div class="chart-head"><span class="strong">${esc(residentName(u))}</span><span class="note">all days ${pct(weighted(days.filter((x) => x.user === u), "shown_right"))}</span></div><div class="chart" data-acc="${u}"></div></div>`).join("")}</div>
        <p class="note">The dashed line is the average over all days. The last bar, in grey, is the latest day.</p>`
      : dayTable(days)}
    </section>
    <section class="panel" id="v-metrics" aria-labelledby="v-metrics-title">
      <div class="panel-head"><h2 class="panel-title" id="v-metrics-title">Care numbers against the labels</h2><span class="panel-aside">the same number worked out from the labels and from the twin, per day</span></div>
      ${metricsTable(days)}
    </section>
    <div class="grid-2">
      <section class="panel" id="v-confusion" aria-labelledby="v-confusion-title">
        <div class="panel-head"><h2 class="panel-title" id="v-confusion-title">What the twin confuses</h2>
          <div class="seg view-switch" role="radiogroup" aria-label="Resident">${[["all", "Both"], ...RESIDENTS.map((u) => [u, residentName(u)])].map(([k, n]) =>
            `<button type="button" role="radio" aria-checked="${k === who}" data-who="${k}">${esc(n)}</button>`).join("")}</div></div>
        ${confusion(v.confusion?.[who] || {})}
        <p class="note">Each row is a labelled activity group; the cells say where its minutes were shown. The diagonal is right. A stronger colour means more.</p>
      </section>
      <section class="panel" id="v-location" aria-labelledby="v-location-title">
        <div class="panel-head"><h2 class="panel-title" id="v-location-title">Out of the home</h2></div>
        ${locationTable(loc)}
      </section>
    </div>
  </div>`;

  if (view === "charts") {
    for (const u of RESIDENTS) {
      const mine = days.filter((x) => x.user === u).sort((a, b) => a.date.localeCompare(b.date));
      barsChart(main.querySelector(`[data-acc="${u}"]`), mine.map((x) => ({ date: x.date, label: dateShort(x.date), long: dateLabel(x.date), value: x.accuracy.shown_right })),
        { usual: weighted(days, "shown_right"), fmt: (x) => pct(x), key: `acc-${u}` });
    }
  }
  $$("[data-days]", main).forEach((b) => { b.onclick = () => { replaceParams({ days: b.dataset.days === "charts" ? null : b.dataset.days }); d.params.set("days", b.dataset.days); draw(main, d, banner); main.querySelector(`[data-days="${b.dataset.days}"]`)?.focus(); }; });
  $$("[data-who]", main).forEach((b) => { b.onclick = () => { replaceParams({ who: b.dataset.who === "all" ? null : b.dataset.who }); d.params.set("who", b.dataset.who); draw(main, d, banner); main.querySelector(`[data-who="${b.dataset.who}"]`)?.focus(); }; });
  $$("[data-jump]", main).forEach((b) => { b.onclick = () => { const t = document.getElementById(b.dataset.jump); t?.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); }; });
}

const kpi = (label, value, note, jump) => `<button class="kpi kpi-btn" type="button" data-jump="${jump}"><span class="kpi-label">${esc(label)}</span><span class="kpi-value">${esc(value)}</span><span class="kpi-note">${esc(note)}</span></button>`;

function dayTable(days) {
  const rows = [...days].sort((a, b) => a.date.localeCompare(b.date) || a.user.localeCompare(b.user));
  return `<div class="table-wrap"><table class="table"><thead><tr><th scope="col">Day</th><th scope="col">Resident</th><th scope="col" class="num">Right, as shown</th><th scope="col" class="num">Right when sure</th><th scope="col" class="num">Not sure</th><th scope="col" class="num">Labelled minutes</th></tr></thead>
    <tbody>${rows.map((x) => `<tr><td>${esc(dateLabel(x.date))}</td><td>${esc(residentName(x.user))}</td><td class="num">${pct(x.accuracy.shown_right)}</td><td class="num">${x.accuracy.sure_right != null ? pct(x.accuracy.sure_right) : ""}</td><td class="num">${pct(x.accuracy.unknown)}</td><td class="num">${x.accuracy.labelled_minutes}</td></tr>`).join("")}</tbody></table></div>`;
}

function metricsTable(days) {
  const by = new Map();
  for (const x of days) for (const m of x.metrics || []) {
    if (!by.has(m.metric)) by.set(m.metric, { title: m.title, unit: m.unit, n: 0, same: 0, diff: 0 });
    const e = by.get(m.metric);
    if (m.from_labels == null || m.from_twin == null) continue;
    e.n += 1; e.diff += Math.abs(m.from_twin - m.from_labels);
    const tol = m.unit === "min" ? 15 : m.unit === "h" ? 0.25 : 0;
    if (Math.abs(m.from_twin - m.from_labels) <= tol) e.same += 1;
  }
  const fmt = (x, unit) => unit === "h" ? `${x.toFixed(1)} h` : unit === "min" ? `${Math.round(x)} min` : `${x.toFixed(1)} ${unit}`;
  const title = (t) => sentence(t.replace("OUT HOME (activity model)", "Out of the home, from the activity model").toLowerCase());
  return `<div class="table-wrap"><table class="table"><thead><tr><th scope="col">Number</th><th scope="col" class="num">Days compared</th><th scope="col" class="num">Days that agree</th><th scope="col" class="num">Mean difference</th></tr></thead>
    <tbody>${[...by.values()].map((e) => `<tr><td class="strong">${esc(title(e.title))}</td><td class="num">${e.n}</td><td class="num">${e.n ? `${e.same} of ${e.n}` : "none"}</td><td class="num">${e.n ? esc(fmt(e.diff / e.n, e.unit)) : ""}</td></tr>`).join("")}</tbody></table></div>
    <p class="note">Agree means the same count, or within 15 minutes or a quarter of an hour for times. A day counts only when both sides could work the number out.</p>`;
}

function confusion(conf) {
  const order = [...GROUPS.map(([k]) => k), "UNKNOWN"];
  const name = (g) => (g === "UNKNOWN" ? "Not sure" : GROUPS.find(([k]) => k === g)?.[1] || g);
  const m = {};
  for (const [truth, row] of Object.entries(conf)) {
    const t = GROUP_OF[truth] || "OTHER";
    if (t === "UNKNOWN") continue;
    m[t] = m[t] || {};
    for (const [shown, n] of Object.entries(row)) { const s = GROUP_OF[shown] || "OTHER"; m[t][s] = (m[t][s] || 0) + n; }
  }
  const rows = order.filter((g) => g !== "UNKNOWN" && m[g]);
  if (!rows.length) return `<div class="empty"><div class="empty-title">Nothing to compare yet</div><p>The matrix fills in once a day is stored with labels.</p></div>`;
  return `<div class="table-wrap"><table class="heat"><thead><tr><th scope="col"><span class="visually-hidden">Labelled</span></th>${order.map((g) => `<th scope="col">${esc(name(g))}</th>`).join("")}</tr></thead><tbody>${rows.map((t) => {
    const total = Object.values(m[t]).reduce((a, b) => a + b, 0);
    return `<tr><th scope="row">${esc(name(t))}</th>${order.map((s) => {
      const share = total ? (m[t][s] || 0) / total : 0;
      const p = Math.round(share * 100);
      return `<td class="${p > 55 ? "hot" : ""}" style="background: color-mix(in srgb, var(--chart) ${Math.round(share * 100)}%, var(--surface-2))" title="${esc(`${name(t)} shown as ${name(s).toLowerCase()}: ${p}%`)}">${p ? p : ""}</td>`;
    }).join("")}</tr>`;
  }).join("")}</tbody></table></div>`;
}

function locationTable(loc) {
  const rows = RESIDENTS.filter((u) => loc[u]).map((u) => {
    const o = loc[u].out_minutes || {};
    const cell = (x) => (x ? `${pct(x.recall)} found · ${pct(x.precision)} right` : "");
    return `<tr><th scope="row" class="strong">${esc(residentName(u))}</th><td class="num">${cell(o.away)}</td><td class="num">${cell(o.likely_out)}</td><td class="num">${cell(o.either)}</td></tr>`;
  }).join("");
  if (!rows) return `<div class="empty"><div class="empty-title">Nothing to compare yet</div></div>`;
  return `<div class="table-wrap"><table class="table"><thead><tr><th scope="col">Resident</th><th scope="col" class="num">Bluetooth away</th><th scope="col" class="num">Street door rule</th><th scope="col" class="num">Either</th></tr></thead><tbody>${rows}</tbody></table></div>
    <p class="note">Found: share of the labelled minutes out of the home that the twin also calls out. Right: share of the minutes it calls out that are out. The wristband's Bluetooth rarely loses them, so the street door rule does most of the work.</p>`;
}
