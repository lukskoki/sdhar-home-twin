// A resident (design C) beside the alerts inbox (design B): what they do now, today so far, the last
// 12 days against their usual, the routines the twin watches and their alerts. A toggle switches resident.
//
// Live updates: the inbox and the "now" line follow every push. The numbers, the days and the alerts are
// fetched again when the twin says a stored day or an alert changed (at most every 10 s), and at once when
// the replay jumps (a new run or another date). Every fetch is numbered, so an older answer that arrives
// late never replaces a newer one, and the toggle never waits for the network: both residents come in the
// same answers.

import { $$, esc, href, replaceParams, patch, localMinute, longDay, dateShort, dateLabel, minutes, hours, num, pct, ago, secondsBetween, clock, sentence } from "../core.js";
import { icon } from "../icons.js";
import { getState, getHistory, getLimits, getMetrics, getDay } from "../data.js";
import { inboxItems, liveDate, residentDays, usual, routineHistory, routineToday } from "../model.js";
import { renderInbox } from "../inbox.js";
import { dayChart, barsChart, legendHtml, episodes, MIN_SPAN, clockTo } from "../charts.js";
import { RESIDENTS, residentName, activityName, place, routineName, routineWindow, outcomeText } from "../words.js";

const pick = (r) => (RESIDENTS.includes(r.parts[1]) ? r.parts[1] : "user1");
const q = (d, sel) => d.root.querySelector(sel);

/** the zoomed stretch of today's chart, from the address (?zoom=0800-1200), or null for the whole day */
function zoomOf(d) {
  const m = /^(\d{2})(\d{2})-(\d{2})(\d{2})$/.exec(d.params.get("zoom") || "");
  if (!m) return null;
  const a = +m[1] * 60 + +m[2], b = +m[3] * 60 + +m[4];
  return a >= 0 && b <= 1440 && b - a >= MIN_SPAN ? [a, b] : null;
}
function setZoom(d, z) {
  const v = z ? `${clockTo(z[0]).replace(":", "")}-${clockTo(z[1]).replace(":", "")}` : null;
  replaceParams({ zoom: v });
  if (v) d.params.set("zoom", v); else d.params.delete("zoom");
  drawToday(d);
}

export async function render(root, { route, banner }) {
  const d = { root, banner, user: pick(route), params: route.params, daySeq: 0, dayAt: 0, refreshedAt: Date.now() };
  root.innerHTML = `
  <div class="care care--profile">
    <aside class="inbox" id="inbox" aria-label="Alerts">${skeletonInbox()}</aside>
    <div class="care-main"><div class="content" id="profile"></div></div>
  </div>`;
  drawFrame(d);

  const [st, hi, li, me] = await Promise.allSettled([getState(), getHistory(), getLimits(), getMetrics()]);
  if (st.status === "rejected") { failAll(d, st.reason); return {}; }
  d.state = st.value;
  d.history = hi.status === "fulfilled" ? hi.value : null;
  d.limits = li.status === "fulfilled" ? li.value : null;
  d.metrics = me.status === "fulfilled" ? me.value : null;
  d.metricsError = me.status === "rejected" ? me.reason : null;
  d.today = liveDate(d.state);
  drawAll(d);
  loadDay(d);

  return {
    navigate(r) {
      d.params = r.params;
      const user = pick(r);
      if (user === d.user) { drawInbox(d); drawToday(d); drawHistory(d); return; }
      const inToggle = d.root.querySelector(".who-toggle")?.contains(document.activeElement);
      d.user = user;
      drawFrame(d);
      drawAll(d);
      drawToday(d);
      if (inToggle) q(d, `[data-who="${user}"]`)?.focus();
    },
    update(state, push) {
      const prev = d.state;
      d.state = state;
      drawNow(d);
      drawInbox(d);
      const jumped = prev.run_id !== state.run_id || liveDate(state) !== d.today;
      const counts = push ? [push.metrics_changes, push.alerts_changes] : null;
      const changed = counts && d.counts && (counts[0] !== d.counts[0] || counts[1] !== d.counts[1]);
      if (counts) d.counts = counts;
      const running = !state.clock?.paused;
      if (jumped) refresh(d, { day: true, now: true });
      else if (changed || (!push && running && Date.now() - d.refreshedAt > 30000)) refresh(d, { day: running });
      else if (running && Date.now() - d.dayAt > 60000) loadDay(d, true);
    },
    destroy() { d.dead = true; clearTimeout(d.timer); },
  };
}

/** fetch the alerts and the days again, at most every 10 s unless `now` (a jump) */
async function refresh(d, { day = false, now = false } = {}) {
  d.wantDay = d.wantDay || day;
  if (d.refreshing) { d.again = true; return; }
  const wait = now ? 0 : 10000 - (Date.now() - d.refreshedAt);
  if (wait > 0) {
    if (!d.timer) d.timer = setTimeout(() => { d.timer = null; refresh(d, { now: true }); }, wait);
    return;
  }
  clearTimeout(d.timer); d.timer = null;
  d.refreshing = true;
  const withDay = d.wantDay;
  d.wantDay = false;
  try {
    const [hi, me] = await Promise.allSettled([getHistory({ fresh: true }), getMetrics({ fresh: true })]);
    if (d.dead) return;
    if (hi.status === "fulfilled") d.history = hi.value;
    if (me.status === "fulfilled") { d.metrics = me.value; d.metricsError = null; }
    const day = liveDate(d.state);
    if (day !== d.today && d.params.get("zoom")) { replaceParams({ zoom: null }); d.params.delete("zoom"); }
    d.today = day;
    d.refreshedAt = Date.now();
    drawAll(d);
    if (withDay) await loadDay(d, true);
  } finally {
    d.refreshing = false;
    if (d.again && !d.dead) { d.again = false; refresh(d); }
  }
}

/** the live day of both residents; a newer request always wins over an older one */
async function loadDay(d, fresh = false) {
  const seq = ++d.daySeq;
  const date = d.today;
  try {
    const day = await getDay(date, { fresh });
    if (seq !== d.daySeq || d.dead) return;
    d.dayAll = day; d.dayDate = date; d.dayError = null;
  } catch (e) {
    if (seq !== d.daySeq || d.dead) return;
    d.dayError = e;
  }
  d.dayAt = Date.now();
  drawToday(d);
}

// ---------------------------------------------------------------- the page's frame for one resident
function drawFrame(d) {
  document.title = `${residentName(d.user)} · Home Twin`;
  q(d, "#profile").innerHTML = `
    ${d.banner}
    <header class="page-head">
      <div class="page-head-text">
        <h1 class="page-title" tabindex="-1">${esc(residentName(d.user))}</h1>
        <p class="page-sub" id="now-line"><span class="skeleton skeleton--line"></span></p>
      </div>
      <div class="page-actions">
        <div class="seg who-toggle" role="radiogroup" aria-label="Resident">${RESIDENTS.map((u) =>
          `<button type="button" role="radio" aria-checked="${u === d.user}" data-who="${u}">${esc(residentName(u))}</button>`).join("")}</div>
      </div>
    </header>
    <div id="narrow-alerts" class="only-narrow"></div>
    <div class="kpis" id="kpis">${'<div class="skeleton skeleton--kpi"></div>'.repeat(4)}</div>
    <section class="panel" id="today" aria-labelledby="today-title"><div class="panel-head"><h2 class="panel-title" id="today-title">Today so far</h2></div><div class="skeleton skeleton--chart"></div></section>
    <section class="panel" id="history" aria-labelledby="history-title"><div class="panel-head"><h2 class="panel-title" id="history-title">Last 12 days</h2></div><div class="skeleton skeleton--panel"></div></section>
    <div class="grid-2">
      <section class="panel" id="routines" aria-labelledby="routines-title"><div class="panel-head"><h2 class="panel-title" id="routines-title">Routines the twin watches</h2></div><div class="skeleton skeleton--block"></div></section>
      <section class="panel" id="their-alerts" aria-labelledby="their-alerts-title"><div class="panel-head"><h2 class="panel-title" id="their-alerts-title">Alerts for ${esc(residentName(d.user))}</h2></div><div class="skeleton skeleton--block"></div></section>
    </div>`;
  $$("[data-who]", d.root).forEach((b) => {
    b.onclick = () => {
      if (b.dataset.who === d.user) return;
      location.replace(href(["residents", b.dataset.who], Object.fromEntries(d.params)));
    };
    b.onkeydown = (e) => {   // a radio group: the arrows move the choice
      if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
      e.preventDefault();
      const i = RESIDENTS.indexOf(b.dataset.who), n = RESIDENTS.length;
      const next = RESIDENTS[(i + (e.key === "ArrowLeft" || e.key === "ArrowUp" ? n - 1 : 1)) % n];
      q(d, `[data-who="${next}"]`).click();
    };
  });
}

function drawAll(d) {
  drawInbox(d);
  drawNow(d);
  drawKpis(d);
  drawHistory(d);
  drawRoutines(d);
  drawTheirAlerts(d);
}

// ---------------------------------------------------------------- parts
function drawInbox(d) {
  const items = inboxItems(d.state, d.history, d.limits);
  d.items = items;
  const el = q(d, "#inbox");
  renderInbox(el, items, { filter: d.params.get("show") || "all", onFilter: (f) => { d.params.set("show", f); drawInbox(d); } });
  if (!d.history && !el.querySelector(".history-missing")) el.insertAdjacentHTML("beforeend", `<div class="inbox-empty history-missing"><div class="notice">${icon("info")}<div class="notice-body">Earlier alerts did not load. They come back when the service answers again.</div></div></div>`);
  const now = items.filter((i) => i.group === "now");
  patch(q(d, "#narrow-alerts"), now.length ? `<div class="notice notice--warn">${icon("triangle-alert")}<div class="notice-body"><strong>${now.length === 1 ? "1 alert needs a look" : `${now.length} alerts need a look`}:</strong> ${esc(now.map((i) => i.title).join(", "))}.</div><a class="btn btn--small" href="#/alerts">Open alerts</a></div>` : "");
}

function resident(d) { return (d.state.residents || []).find((r) => r.user === d.user); }

/** where, after what they do: " in the bedroom", ", room not known"; nothing when the activity already says out */
function placePhrase(p, activity) {
  if (p.text === "Out of the home" || p.text === "Probably out") return activity === "OUT HOME" ? "" : `, ${p.text.toLowerCase()}`;
  if (p.text === "Not placed") return ", room not known";
  return ` in the ${p.text.toLowerCase()}`;
}

/** what they do now, where, how sure, and the wristband: one line under the name */
function drawNow(d) {
  const el = q(d, "#now-line");
  if (!el) return;
  const r = resident(d);
  if (!r || !d.state.now) { patch(el, `The twin has had no data from the home yet. <span class="muted">This fills in as soon as the replay sends the first readings.</span>`); return; }
  if (d.state.arriving) { patch(el, "The twin is reading its first 2 hours of sensor data before it estimates activities."); return; }
  const p = place(r.location);
  const e = r.estimate?.activity ? r.estimate : null;
  let what;
  if (!e) what = "No estimate yet";
  else if (e.activity === "UNKNOWN" || e.status !== "ok") what = `Not sure what they are doing${e.top3?.[0] ? ` (best guess: ${activityName(e.top3[0][0]).toLowerCase()})` : ""}`;
  else what = activityName(e.activity);
  const sure = e && e.activity !== "UNKNOWN" && e.status === "ok" && e.confidence != null ? `, the twin is ${pct(e.confidence)} sure` : "";
  const band = r.band;
  const hr = band?.alive && band.bpm?.value != null ? `heart rate ${Math.round(band.bpm.value)} bpm`
    : band?.last_ts ? `wristband silent, last reading ${ago(secondsBetween(band.last_ts, d.state.now))}` : "no wristband reading yet";
  const room = p.text === "Not placed" ? "No room signal" : `Room ${p.how}`;
  patch(el, `${esc(what)}${esc(placePhrase(p, e?.activity))}${esc(sure)}. <span class="muted">${esc(room)}, ${esc(hr)}.</span>`);
}

function kpi(label, value, note, jump, { unit = "", text = false } = {}) {
  return `<button class="kpi kpi-btn" type="button" data-jump="${jump}" data-key="k-${jump}">
    <span class="kpi-label">${esc(label)}</span>
    <span class="kpi-value${text ? " kpi-value--text" : ""}">${esc(value)}${unit ? `<span class="unit">${esc(unit)}</span>` : ""}</span>
    <span class="kpi-note">${note}</span></button>`;
}

/** one row of today's numbers, each against the usual of the last 12 days */
function drawKpis(d) {
  const el = q(d, "#kpis");
  if (!el) return;
  if (d.metricsError) { patch(el, errorPanel("Today's numbers did not load", d.metricsError)); bindRetry(el, () => refresh(d, { now: true })); return; }
  const { past, live } = residentDays(d.metrics, d.user, d.today);
  const last12 = past.slice(-12);
  if (!d.state.now || (!d.state.arriving && !live)) {
    patch(el, `<div class="kpi kpi--wide"><span class="kpi-label">Today's numbers</span><span class="kpi-value kpi-value--text">${d.state.now ? "Not ready yet" : "No data yet"}</span>
      <span class="kpi-note">They appear once the twin has read 2 hours of the home's data.</span></div>`);
    return;
  }
  if (d.state.arriving) {
    const done = d.state.arriving.done ?? 0;
    patch(el, `<div class="kpi kpi--wide"><span class="kpi-label">Today's numbers</span><span class="kpi-value kpi-value--text">Arriving</span>
      <div class="meter" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(done * 100)}" aria-label="Sensor data read"><div class="meter-track"><div class="meter-fill" style="width:${Math.round(done * 100)}%"></div></div><span class="meter-text">${Math.round(done * 100)}% of the first 2 hours read, about ${Math.round((1 - done) * 120)} min left</span></div></div>`);
    return;
  }
  const m = live.metrics;
  const s = m.sleep, uS = usual(last12, "sleep");
  const sleep = s.value != null
    ? kpi("Sleep last night", hours(s.value), `${esc(s.onset)} to ${esc(s.wake)}${uS != null ? ` · usual ${esc(hours(uS))}` : ""}`, "sleep")
    : kpi("Sleep last night", "Not computable", esc(sentence(String(s.note || "").replace(/^not computable: /, ""))), "sleep", { text: true });
  const meals = m.meals;
  const open = (d.limits?.routines || []).filter((x) => x.user === d.user && x.monitored && x.activity === "EAT")
    .map((x) => [x, routineToday(x, live, d.state)]).find(([, t]) => t.status === "watching" || t.status === "seen");
  const openWords = open ? `${routineName("EAT", open[0].window_start_min).toLowerCase()} ${open[1].status === "seen" ? "seen in its window" : "window open now"}` : "";
  const mealNote = [meals.times?.length ? meals.times.join(", ") : "none seen yet", openWords].filter(Boolean).join(" · ");
  const out = m.time_out_of_home, uO = usual(last12, "time_out_of_home");
  const steps = m.steps, uSt = usual(last12, "steps");
  const changed = patch(el, [
    sleep,
    kpi("Meals today", String(meals.value ?? 0), esc(mealNote), "meals"),
    kpi("Out of the home today", minutes(out.value) || "0 min", uO != null ? `usual ${esc(minutes(uO))}` : esc(out.note || ""), "out"),
    steps.value != null ? kpi("Steps today", num(steps.value), `as of ${esc(steps.as_of)}${uSt != null ? ` · usual ${esc(num(uSt))}` : ""}`, "steps")
      : kpi("Steps today", "No count", "the wristband sent no count yet", "steps", { text: true }),
  ].join(""));
  if (changed) $$("[data-jump]", el).forEach((b) => { b.onclick = () => jump(d, b.dataset.jump); });
}

function jump(d, id) {
  const t = q(d, `#m-${id}`) || q(d, "#history");   // the table view has no chart per number
  if (!t) return;
  t.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center" });
  t.setAttribute("tabindex", "-1");
  t.focus({ preventScroll: true });
}

function drawToday(d) {
  const el = q(d, "#today");
  if (!el) return;
  if (q(d, "#day-chart")?.__busy?.()) { d.todayPending = true; return; }   // never redraw under a drag
  d.todayPending = false;
  const view = d.params.get("today") === "list" ? "list" : "chart";
  const res = d.dayDate === d.today ? (d.dayAll?.residents || []).find((x) => x.user === d.user) : null;
  const nowMin = d.state.now ? localMinute(d.state.now) : null;
  const zoom = d.state.now ? zoomOf(d) : null;
  const span = zoom ? `${clock(zoom[0])} to ${clockTo(zoom[1])}` : `00:00 to ${clock(nowMin)}`;
  const head = `<div class="panel-head"><h2 class="panel-title" id="today-title">Today so far</h2>
    ${d.state.now ? `<span class="panel-aside">${span} · ${esc(longDay(d.state.now))}</span>` : ""}
    ${zoom ? `<button type="button" class="btn btn--ghost btn--small zoom-reset" data-whole-day data-key="t-whole">${icon("zoom-out")}Whole day</button>` : ""}
    <div class="seg view-switch" role="radiogroup" aria-label="Show today as">
      <button type="button" role="radio" aria-checked="${view === "chart"}" data-today="chart" data-key="t-chart">Chart</button>
      <button type="button" role="radio" aria-checked="${view === "list"}" data-today="list" data-key="t-list">List</button></div></div>`;
  let body;
  if (!d.state.now) body = `<div class="empty"><div class="empty-title">No data from the home yet</div><p>Today's chart fills in as soon as the replay sends the first readings.</p></div>`;
  else if (d.dayError) body = errorPanel("Today's timeline did not load", d.dayError);
  else if (d.dayDate !== d.today) body = `<div class="skeleton skeleton--chart"></div>`;
  else if (!res || !(res.activity || []).length) body = `<div class="empty"><div class="empty-title">Nothing estimated today yet</div><p>The timeline fills in once the twin has read 2 hours of sensor data from the home.</p></div>`;
  else if (view === "list") {
    const rows = episodes(res, 5).filter((e) => !zoom || (e.to > zoom[0] && e.from < zoom[1]));
    body = rows.length ? `<div class="table-wrap"><table class="table"><thead><tr><th scope="col">From</th><th scope="col">To</th><th scope="col">Activity</th><th scope="col" class="num">For</th></tr></thead><tbody>${rows.map((e) =>
      `<tr><td class="tabular">${clock(e.from)}</td><td class="tabular">${clock(e.to)}</td><td>${esc(activityName(e.activity))}${e.low ? ' <span class="badge">unsure</span>' : ""}</td><td class="num">${esc(minutes(e.to - e.from))}</td></tr>`).join("")}</tbody></table></div>`
      : `<div class="empty"><div class="empty-title">No activity of 5 minutes or more from ${span}</div><p>Choose Whole day to see all of today.</p></div>`;
    body += `<p class="note">Activities of 5 minutes or more${zoom ? ` that overlap ${span}` : ""}. Shorter ones show in the chart.</p>`;
  } else {
    body = `${legendHtml()}<div class="chart day-chart" id="day-chart" data-v="${d.user}-${d.dayAt}" data-key="day-chart" tabindex="0" role="group" aria-label="Today, minute by minute" aria-describedby="day-chart-help"></div>
      <p class="note" id="day-chart-help">Room from the wristband's Bluetooth, heart rate and steps from the wristband. The dashed line is now. ${zoom
        ? "Point at the chart to read a minute and drag across it to zoom in further. To move along the day, scroll sideways (Shift and the wheel on a mouse) or drag the box in the Whole day strip. On the keyboard: the arrows and Page Up or Down to move, + and − to zoom, Escape for the whole day."
        : "Point at the chart to read a minute, and drag across it to zoom in. On the keyboard: the arrows, + and − to zoom, Escape for the whole day."}</p>`;
  }
  if (!patch(el, head + body)) return;
  if (d.dayError) bindRetry(el, () => loadDay(d, true));
  const chart = q(d, "#day-chart");
  if (res && view === "chart" && chart) {
    dayChart(chart, res, {
      nowMin: d.dayAll?.live ? nowMin : null,
      zoom,
      onZoom: (z) => setZoom(d, z),
      onIdle: () => { if (d.todayPending) drawToday(d); },
      onView: ([a, b]) => {   // the head follows the chart while it moves along the day
        const aside = q(d, "#today .panel-aside");
        if (aside) aside.textContent = `${clock(a)} to ${clockTo(b)} · ${longDay(d.state.now)}`;
      },
    });
  }
  $$("[data-today]", el).forEach((b) => {
    b.onclick = () => { replaceParams({ today: b.dataset.today === "chart" ? null : b.dataset.today }); d.params.set("today", b.dataset.today); drawToday(d); };
  });
  const whole = q(d, "[data-whole-day]");
  if (whole) whole.onclick = () => { setZoom(d, null); (q(d, "#day-chart") || q(d, '[data-today][aria-checked="true"]'))?.focus({ preventScroll: true }); };
}

const METRICS = [
  ["sleep", "Sleep", (m) => m.sleep?.value, hours],
  ["out", "Out of the home", (m) => m.time_out_of_home?.value, minutes],
  ["steps", "Steps", (m) => m.steps?.value, (v) => num(v)],
  ["meals", "Meals seen", (m) => m.meals?.value, (v) => `${v} meal${v === 1 ? "" : "s"}`],
  ["heart", "Heart rate, day average", (m) => m.heart_rate?.value, (v) => `${Math.round(v)} bpm`],
  ["bathroom", "Night bathroom visits", (m) => m.night_bathroom_visits?.value, (v) => `${v} visit${v === 1 ? "" : "s"}`],
];
const NOTE = { sleep: "sleep", out: "time_out_of_home", steps: "steps", heart: "heart_rate", meals: "meals", bathroom: "night_bathroom_visits" };

function drawHistory(d) {
  const el = q(d, "#history");
  if (!el) return;
  if (d.metricsError) {
    if (patch(el, `<div class="panel-head"><h2 class="panel-title" id="history-title">Last 12 days</h2></div>` + errorPanel("The last 12 days did not load", d.metricsError))) bindRetry(el, () => refresh(d, { now: true }));
    return;
  }
  const { past } = residentDays(d.metrics, d.user, d.today);
  const days = past.slice(-12);
  const view = d.params.get("days") === "table" ? "table" : "charts";
  const head = `<div class="panel-head"><h2 class="panel-title" id="history-title">Last ${days.length || 12} days</h2>
    <span class="panel-aside">${days.length ? `${esc(dateShort(days[0].date))} to ${esc(dateShort(days[days.length - 1].date))} · the dashed line is their usual` : ""}</span>
    <div class="seg view-switch" role="radiogroup" aria-label="Show the days as">
      <button type="button" role="radio" aria-checked="${view === "charts"}" data-days="charts" data-key="d-charts">Charts</button>
      <button type="button" role="radio" aria-checked="${view === "table"}" data-days="table" data-key="d-table">Table</button></div></div>`;
  const series = METRICS.map(([, , get]) => days.map((x) => get(x.metrics) ?? "-").join(","));
  let body;
  if (!days.length) {
    body = `<div class="empty"><div class="empty-title">No full day stored yet</div><p>Each day appears here the morning after, once the twin has seen the whole day.</p></div>`;
  } else if (view === "table") {
    body = `<div class="table-wrap"><table class="table"><thead><tr><th scope="col">Day</th>${METRICS.map(([, n]) => `<th scope="col" class="num">${esc(n)}</th>`).join("")}</tr></thead><tbody>${days.map((x) =>
      `<tr><th scope="row" class="strong">${esc(dateLabel(x.date))}</th>${METRICS.map(([, , get, f]) => { const v = get(x.metrics); return `<td class="num">${v == null ? '<span class="muted">not computable</span>' : esc(f(v))}</td>`; }).join("")}</tr>`).join("")}
      <tr><th scope="row" class="strong">Usual</th>${METRICS.map(([k, , , f]) => { const u = usual(days, NOTE[k]); return `<td class="num">${u == null ? "" : esc(f(u))}</td>`; }).join("")}</tr></tbody></table></div>
      <p class="note">Usual is the middle value of the days the twin saw well (90% of the day or more).</p>`;
  } else {
    body = `<div class="multiples">${METRICS.map(([k, n, , f], i) => {
      const u = usual(days, NOTE[k]);
      return `<div id="m-${k}"><div class="chart-head"><span class="strong">${esc(n)}</span><span class="note">${u != null ? `usual ${esc(f(u))}` : "no usual yet"}</span></div><div class="chart" data-metric="${k}" data-v="${esc(series[i])}"></div></div>`;
    }).join("")}</div>
    <p class="note">Yesterday is the last bar, in grey. A flat mark on the baseline is a day the twin could not compute; point at it to see why.</p>`;
  }
  if (!patch(el, head + body)) return;
  if (days.length && view === "charts") {
    for (const [k, , get, f] of METRICS) {
      const pts = days.map((x) => ({ date: x.date, label: dateShort(x.date), long: dateLabel(x.date), value: get(x.metrics) ?? null, note: sentence(String(x.metrics?.[NOTE[k]]?.note || "Not computable")) }));
      barsChart(el.querySelector(`[data-metric="${k}"]`), pts, { usual: usual(days, NOTE[k]), fmt: f, key: `${d.user}-${k}` });
    }
  }
  $$("[data-days]", el).forEach((b) => {
    b.onclick = () => { replaceParams({ days: b.dataset.days === "charts" ? null : b.dataset.days }); d.params.set("days", b.dataset.days); drawHistory(d); };
  });
}

const SQ = {
  confirmed: ["sq--ok", "check", "seen"], "not confirmed": ["sq--warn", "triangle-alert", "not seen"],
  "not evaluable": ["", "door-open", "out of the home"], seen: ["sq--ok", "check", "seen today"],
  watching: ["sq--open", "eye", "being watched now"], later: ["", "clock", "later today"],
};
function square(date, status) {
  const [cls, ic, words] = SQ[status] || ["", null, "no result"];
  const label = `${dateLabel(date)}: ${words}`;
  return `<span class="sq ${cls}" title="${esc(label)}" role="img" aria-label="${esc(label)}">${ic ? icon(ic) : "–"}</span>`;
}

function drawRoutines(d) {
  const el = q(d, "#routines");
  if (!el) return;
  const head = `<div class="panel-head"><h2 class="panel-title" id="routines-title">Routines the twin watches</h2></div>`;
  if (!d.limits) { patch(el, head + `<p class="muted">The routines did not load. Reload the browser tab to try again.</p>`); return; }
  const mine = d.limits.routines.filter((x) => x.user === d.user);
  const watched = mine.filter((x) => x.monitored).sort((a, b) => a.window_start_min - b.window_start_min);
  const { past, live } = residentDays(d.metrics, d.user, d.today);
  const days = past.slice(-12);
  const grace = (d.limits.grace_s || 3600) / 60;
  const body = watched.map((x) => {
    const name = routineName(x.activity, x.window_start_min);
    const hist = routineHistory(days, x.id);
    const t = routineToday(x, live, d.state);
    const evald = hist.filter((h) => h.status === "confirmed" || h.status === "not confirmed");
    const miss = hist.filter((h) => h.status === "not confirmed").length;
    const out = hist.filter((h) => h.status === "not evaluable").length;
    const nextDay = x.window_start_min + x.width_min > 1440 ? ". The window ends after midnight and counts on the day it starts" : "";
    const todayWords = !d.state.now ? "no data yet"
      : { seen: "seen", watching: "being watched now", later: `the window opens at ${clock(x.window_start_min)}`, confirmed: "seen", "not confirmed": "not seen" }[t.status] || "";
    return `<div class="routine">
      <div class="routine-head"><span class="strong">${esc(name)}</span><span class="note">${esc(routineWindow(x))} · alert at ${esc(clock(x.window_start_min + x.width_min + grace))} if not seen</span></div>
      <div class="day-squares">${hist.map((h) => square(h.date, h.status)).join("")}${square(d.today, t.status === "confirmed" ? "seen" : t.status)}</div>
      <p class="small">${evald.length ? `Not seen on ${miss} of ${evald.length} days` : "No day to compare yet"}${out ? `, out of the home on ${out}` : ""}. Today: ${esc(todayWords || "no result yet")}.</p>
      <p class="note">${esc(sentence(x.evidence.split(";")[0]))}${esc(nextDay)}.</p>
    </div>`;
  }).join("");
  const rest = [...new Set(mine.filter((x) => !x.monitored).map((x) => routineName(x.activity, x.window_start_min).toLowerCase()))];
  patch(el, head + (body || `<div class="empty"><div class="empty-title">No routine is watched for ${esc(residentName(d.user))}</div><p>A routine is watched when it happened in the same window on most training days.</p></div>`)
    + (rest.length ? `<p class="note">Not watched, too irregular in the training days: ${esc(rest.join(", "))}.</p>` : "")
    + `<div class="legend"><span class="legend-item">${icon("check")}seen</span><span class="legend-item">${icon("triangle-alert")}not seen</span><span class="legend-item">${icon("door-open")}out of the home</span><span class="legend-item">${icon("eye")}watched now</span></div>`);
}

function drawTheirAlerts(d) {
  const el = q(d, "#their-alerts");
  if (!el) return;
  const mine = (d.items || []).filter((i) => i.user === d.user && i.alert);
  const head = `<div class="panel-head"><h2 class="panel-title" id="their-alerts-title">Alerts for ${esc(residentName(d.user))}</h2><a class="panel-aside" href="#/alerts">All alerts</a></div>`;
  patch(el, head + (mine.length ? `<ul class="rows" role="list">${mine.slice(0, 8).map((i) => `<li><a class="row-link" href="${href(["alerts", i.id])}" data-key="a-${esc(i.id)}">
      <span class="status-icon status-icon--${i.tone}">${icon(i.icon)}</span>
      <span class="row-main"><span class="row-title">${esc(i.title)}</span><span class="row-sub">${esc(i.when === "now" ? "Now" : i.when)} · ${esc(outcomeText(i.alert))}</span></span>
      ${icon("chevron-right")}</a></li>`).join("")}</ul>${mine.length > 8 ? `<p class="note">${mine.length - 8} more in the alerts.</p>` : ""}`
    : `<div class="empty"><div class="empty-title">No alerts for ${esc(residentName(d.user))}</div><p>None of their watched routines was missed in the stored days.</p></div>`));
}

// ---------------------------------------------------------------- states
function skeletonInbox() {
  return `<div class="inbox-head"><h2 class="panel-title">Alerts</h2><div class="skeleton skeleton--chips"></div></div><div class="inbox-empty stack-sm">${'<div class="skeleton skeleton--row"></div>'.repeat(5)}</div>`;
}
function errorPanel(title, err) {
  return `<div class="state-error panel"><div class="empty-title">${esc(title)}</div><p class="muted">${esc(err?.plain || "The twin's service did not answer.")}</p><button class="btn btn--small" type="button" data-retry>${icon("refresh-cw")}Try again</button></div>`;
}
function bindRetry(el, fn) { const b = el.querySelector("[data-retry]"); if (b) b.onclick = fn; }
function failAll(d, err) {
  q(d, "#inbox").innerHTML = `<div class="inbox-head"><h2 class="panel-title">Alerts</h2></div><div class="inbox-empty"><div class="empty"><div class="empty-title">Alerts did not load</div><p>${esc(err?.plain || "")}</p></div></div>`;
  q(d, "#now-line").textContent = "Not connected to the twin.";
  q(d, "#kpis").outerHTML = `<div class="panel state-error"><div class="empty-title">The home is not connected</div>
    <p class="muted">${esc(err?.plain || "The twin's service does not answer.")}</p>
    <p class="small">Once it answers, this page shows what the resident does now, their day so far, the last 12 days and their alerts.</p>
    <button class="btn" type="button" data-reload>${icon("refresh-cw")}Try again</button></div>`;
  for (const sel of ["#today", "#history", ".grid-2"]) q(d, sel)?.remove();
}
