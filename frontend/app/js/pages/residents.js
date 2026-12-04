// The care view: one resident at a time (a toggle switches), in one calm column: today so far (the
// activity, minute by minute) and their alerts. Nothing else, so the page never overloads.
//
// Live updates: the alerts follow every push. Earlier alerts are fetched again when the twin says an
// alert or a stored day changed (at most every 10 s), and at once when the replay jumps (a new run or
// another date). Every fetch is numbered, so an older answer that arrives late never replaces a newer one,
// and the toggle never waits for the network: both residents come in the same answers.

import { $$, esc, href, replaceParams, patch, localMinute, longDay, minutes, clock } from "../core.js";
import { icon } from "../icons.js";
import { getState, getHistory, getDay } from "../data.js";
import { inboxItems, liveDate } from "../model.js";
import { dayChart, legendHtml, episodes, MIN_SPAN, clockTo } from "../charts.js";
import { RESIDENTS, residentName, activityName, outcomeText } from "../words.js";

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
  root.innerHTML = `<div class="content content--calm" id="profile"></div>`;
  drawFrame(d);

  const [st, hi] = await Promise.allSettled([getState(), getHistory()]);
  if (st.status === "rejected") { failAll(d, st.reason); return {}; }
  d.state = st.value;
  d.history = hi.status === "fulfilled" ? hi.value : null;
  d.today = liveDate(d.state);
  drawAll(d);
  loadDay(d);

  return {
    navigate(r) {
      d.params = r.params;
      const user = pick(r);
      if (user === d.user) { drawAll(d); drawToday(d); return; }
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
      drawAll(d);
      const jumped = prev.run_id !== state.run_id || liveDate(state) !== d.today;
      const counts = push ? [push.metrics_changes, push.alerts_changes] : null;
      const changed = counts && d.counts && (counts[0] !== d.counts[0] || counts[1] !== d.counts[1]);
      if (counts) d.counts = counts;
      const running = !state.clock?.paused;
      if (jumped) refresh(d, { day: true, now: true });
      else if (changed || (!push && running && Date.now() - d.refreshedAt > 30000)) refresh(d, { day: running });
      else if (running && dayDue(d, state)) loadDay(d, true);
    },
    destroy() { d.dead = true; clearTimeout(d.timer); },
  };
}

/** fetch the earlier alerts and the day again, at most every 10 s unless `now` (a jump) */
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
    const [hi] = await Promise.allSettled([getHistory({ fresh: true })]);
    if (d.dead) return;
    if (hi.status === "fulfilled") d.history = hi.value;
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

// today's chart follows the twin's clock: fetched again every DAY_EVERY_SIM_MS of simulated time, but not
// more often than DAY_MIN_REAL_MS of real time (at 60x every 5 s, at 900x every 3 s), and at least every minute
const DAY_EVERY_SIM_MS = 5 * 60000;
const DAY_MIN_REAL_MS = 3000;
function dayDue(d, state) {
  const real = Date.now() - d.dayAt;
  if (d.dayLoading || real < DAY_MIN_REAL_MS) return false;
  return real > 60000 || new Date(state.now) - (d.daySim || 0) >= DAY_EVERY_SIM_MS;
}

/** the live day of both residents; a newer request always wins over an older one */
async function loadDay(d, fresh = false) {
  const seq = ++d.daySeq;
  const date = d.today;
  d.daySim = d.state?.now ? new Date(d.state.now) : 0;
  d.dayLoading = true;
  try {
    const day = await getDay(date, { fresh });
    if (seq !== d.daySeq || d.dead) return;
    d.dayAll = day; d.dayDate = date; d.dayError = null;
  } catch (e) {
    if (seq !== d.daySeq || d.dead) return;
    d.dayError = e;
  }
  d.dayAt = Date.now();
  if (seq === d.daySeq) d.dayLoading = false;
  drawToday(d);
}

// ---------------------------------------------------------------- the page's frame for one resident
function drawFrame(d) {
  document.title = `${residentName(d.user)} · Home Twin`;
  q(d, "#profile").innerHTML = `
    ${d.banner}
    <header class="calm-head">
      <h1 class="page-title visually-hidden" tabindex="-1">${esc(residentName(d.user))}</h1>
      <div class="seg who-toggle" role="radiogroup" aria-label="Resident">${RESIDENTS.map((u) =>
        `<button type="button" role="radio" aria-checked="${u === d.user}" data-who="${u}">${esc(residentName(u))}</button>`).join("")}</div>
    </header>
    <section class="panel" id="today" aria-labelledby="today-title"><div class="panel-head"><h2 class="panel-title" id="today-title">Today so far</h2></div><div class="skeleton skeleton--chart"></div></section>
    <section class="panel" id="their-alerts" aria-labelledby="their-alerts-title"><div class="panel-head"><h2 class="panel-title" id="their-alerts-title">Alerts</h2></div><div class="skeleton skeleton--block"></div></section>`;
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
  d.items = inboxItems(d.state, d.history, null);
  drawTheirAlerts(d);
}

// ---------------------------------------------------------------- parts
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
      <p class="note" id="day-chart-help">The dashed line is now. ${zoom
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

function drawTheirAlerts(d) {
  const el = q(d, "#their-alerts");
  if (!el) return;
  const mine = (d.items || []).filter((i) => i.user === d.user && i.alert);
  const head = `<div class="panel-head"><h2 class="panel-title" id="their-alerts-title">Alerts</h2></div>`;
  patch(el, head + (mine.length ? `<ul class="rows" role="list">${mine.slice(0, 8).map((i) => `<li><a class="row-link" href="${href(["alerts", i.id])}" data-key="a-${esc(i.id)}">
      <span class="status-icon status-icon--${i.tone}">${icon(i.icon)}</span>
      <span class="row-main"><span class="row-title">${esc(i.title)}</span><span class="row-sub">${esc(i.when === "now" ? "Now" : i.when)} · ${esc(outcomeText(i.alert))}</span></span>
      ${icon("chevron-right")}</a></li>`).join("")}</ul>${mine.length > 8 ? `<p class="note">${mine.length - 8} more in the alerts.</p>` : ""}`
    : `<p class="calm-empty">No alerts for ${esc(residentName(d.user))}. Nothing needs a look.</p>`));
}

// ---------------------------------------------------------------- states
function errorPanel(title, err) {
  return `<div class="state-error panel"><div class="empty-title">${esc(title)}</div><p class="muted">${esc(err?.plain || "The twin's service did not answer.")}</p><button class="btn btn--small" type="button" data-retry>${icon("refresh-cw")}Try again</button></div>`;
}
function bindRetry(el, fn) { const b = el.querySelector("[data-retry]"); if (b) b.onclick = fn; }
function failAll(d, err) {
  q(d, "#today").outerHTML = `<div class="panel state-error"><div class="empty-title">The home is not connected</div>
    <p class="muted">${esc(err?.plain || "The twin's service does not answer.")}</p>
    <p class="small">Once it answers, this page shows the resident's day so far and their alerts.</p>
    <button class="btn" type="button" data-reload>${icon("refresh-cw")}Try again</button></div>`;
  q(d, "#their-alerts")?.remove();
}
