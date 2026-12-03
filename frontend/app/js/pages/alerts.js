// The alerts inbox (design B): the list on the left, the chosen alert in the middle with what the twin
// saw in its window, and the resident's context beside it.
//
// Picking another alert moves only the middle (the list keeps its scroll). Live pushes redraw the list,
// and the middle only when the chosen item itself changed. Earlier alerts are fetched again when the twin
// says alerts or stored days changed (a stored day decides which run's alerts count).

import { esc, href, patch, localDate, localMinute, dateLabel, shortDay, time, day, minutes, hours, pct, ago, secondsBetween, clock, sentence, addDays } from "../core.js";
import { icon } from "../icons.js";
import { getState, getHistory, getLimits, getMetrics, getDay } from "../data.js";
import { inboxItems, liveDate, residentDays, routineHistory, endedAt } from "../model.js";
import { renderInbox } from "../inbox.js";
import { windowChart, legendHtml } from "../charts.js";
import { residentName, activityName, place, alertText, reasonText, sensorAlertText, outcomeLong, roomName, sensorName, sensorType, sensorUnsure } from "../words.js";

const WIDE = "(min-width: 1101px)";
const q = (d, sel) => d.root.querySelector(sel);

export async function render(root, { route, banner }) {
  const d = { root, banner, params: route.params, id: route.parts[1] || null, seq: 0, refreshedAt: Date.now() };
  root.innerHTML = `
  <div class="care ${layout(d)}">
    <aside class="inbox" id="inbox" aria-label="Alerts"><div class="inbox-head"><h2 class="panel-title">Alerts</h2><div class="skeleton skeleton--chips"></div></div></aside>
    <div class="care-main"><div class="content" id="detail">${banner}<div class="skeleton skeleton--title"></div><div class="skeleton skeleton--room"></div></div></div>
  </div>`;
  document.title = "Alerts · Home Twin";
  const [st, hi, li, me] = await Promise.allSettled([getState(), getHistory(), getLimits(), getMetrics()]);
  if (st.status === "rejected") {
    q(d, "#inbox").innerHTML = `<div class="inbox-head"><h2 class="panel-title">Alerts</h2></div><div class="inbox-empty"><div class="empty"><div class="empty-title">Alerts did not load</div><p>${esc(st.reason?.plain || "")}</p></div></div>`;
    q(d, "#detail").innerHTML = `${banner}<div class="panel state-error"><div class="empty-title">The home is not connected</div><p class="muted">${esc(st.reason?.plain || "")}</p><p class="small">Once it answers, alerts show here with what the twin saw and what the resident does now.</p><button class="btn" type="button" data-reload>${icon("refresh-cw")}Try again</button></div>`;
    q(d, ".care").className = "care care--detail";
    return {};
  }
  Object.assign(d, { state: st.value, history: hi.value || null, limits: li.value || null, metrics: me.value || null });
  d.items = inboxItems(d.state, d.history, d.limits);
  drawList(d);
  drawDetail(d);
  const mq = matchMedia(WIDE);
  const onWide = () => { q(d, ".care").className = `care ${layout(d)}`; drawList(d); drawDetail(d); };
  mq.addEventListener("change", onWide);

  return {
    navigate(r) {
      d.params = r.params;
      const id = r.parts[1] || null;
      if (id === d.id) { drawList(d); return; }
      d.id = id;
      q(d, ".care").className = `care ${layout(d)}`;
      drawList(d);
      drawDetail(d);
      scrollTo(0, 0);
      if (!q(d, "#inbox").contains(document.activeElement) || !matchMedia(WIDE).matches) q(d, ".page-title")?.focus({ preventScroll: true });
    },
    update(state, push) {
      const prev = d.state;
      d.state = state;
      d.items = inboxItems(d.state, d.history, d.limits);
      drawList(d);
      const it = current(d);
      if (signature(it) !== d.shown) drawDetail(d);
      else if (it && q(d, "#context")) drawContext(d, it);   // the resident now, kept live
      const counts = push ? [push.metrics_changes, push.alerts_changes] : null;
      const changed = counts && d.counts && (counts[0] !== d.counts[0] || counts[1] !== d.counts[1]);
      if (counts) d.counts = counts;
      if (changed || prev.run_id !== state.run_id || liveDate(prev) !== liveDate(state)) refresh(d);
    },
    destroy() { d.dead = true; clearTimeout(d.timer); mq.removeEventListener("change", onWide); },
  };
}

const layout = (d) => (d.id || matchMedia(WIDE).matches ? "care--detail" : "care--list");

/** earlier alerts and the days again, at most every 10 s */
function refresh(d) {
  if (d.timer || d.dead) return;
  const wait = Math.max(0, 10000 - (Date.now() - d.refreshedAt));
  d.timer = setTimeout(async () => {
    d.refreshedAt = Date.now();
    const [hi, me] = await Promise.allSettled([getHistory({ fresh: true }), getMetrics({ fresh: true })]);
    d.timer = null;
    if (d.dead) return;
    if (hi.status === "fulfilled") d.history = hi.value;
    if (me.status === "fulfilled") d.metrics = me.value;
    d.items = inboxItems(d.state, d.history, d.limits);
    drawList(d);
    if (signature(current(d)) !== d.shown) drawDetail(d);
  }, wait);
}

function current(d) {
  if (d.id) return d.items.find((i) => i.id === d.id) || null;
  return matchMedia(WIDE).matches ? d.items[0] || null : null;
}
/** what the middle shows of an item: when this changes, the middle is drawn again */
const signature = (it) => (it ? JSON.stringify([it.id, it.group, it.tone, it.title, it.sub, it.alert?.status, it.watch?.seen]) : "none");

function drawList(d) {
  renderInbox(q(d, "#inbox"), d.items, { filter: d.params.get("show") || "all", selected: current(d)?.id, onFilter: (f) => { d.params.set("show", f); drawList(d); } });
}

function drawDetail(d) {
  const el = q(d, "#detail");
  const it = current(d);
  d.shown = signature(it);
  const seq = ++d.seq;
  if (!it) {
    el.innerHTML = d.id
      ? `${d.banner}<a class="back-link" href="${href(["alerts"], { show: d.params.get("show") })}">${icon("arrow-left")}All alerts</a><header class="page-head"><div class="page-head-text"><h1 class="page-title" tabindex="-1">This alert is not in the list any more</h1><p class="page-sub">It may belong to a day the replay has not reached yet, or to an earlier run of the replay. Pick one from the list.</p></div></header>`
      : `${d.banner}<header class="page-head"><div class="page-head-text"><h1 class="page-title" tabindex="-1">No alerts yet</h1><p class="page-sub">Alerts appear when a meal or a dose is not seen in its usual window, or when a sensor stops reporting.</p></div></header>`;
    document.title = "Alerts · Home Twin";
    return;
  }
  document.title = `${it.title} · Home Twin`;
  const a = it.alert, w = it.watch;
  const user = it.user;
  const badge = it.group === "now" ? `<span class="badge badge--warn">${icon("triangle-alert")}needs a look</span>`
    : it.group === "watching" ? (it.tone === "ok" ? `<span class="badge badge--ok">${icon("check")}seen</span>` : `<span class="badge badge--accent">${icon("eye")}being watched</span>`)
      : `<span class="badge">ended</span>`;   // how it ended is told below, in words
  const when = w ? `window opened ${time(w.start)}` : a.kind === "sensor_stale" ? `silent since ${day(a.since)}, ${time(a.since)}` : `raised ${day(a.raised_at)}, ${time(a.raised_at)}`;
  const action = user ? `<a class="btn btn--primary" href="${href(["residents", user])}">${icon("user-round")}See ${esc(residentName(user))}'s day</a>`
    : `<a class="btn btn--primary" href="#/home">${icon("house")}See the ${esc((it.who || "home").toLowerCase())} sensors</a>`;
  const lead = w ? watchText(it) : a.kind === "sensor_stale" ? sensorAlertText(a, it.sensor, d.limits?.stale_s?.[a.sensor]) : alertText(a);
  const todo = it.group === "now" ? checks(it) : [];
  el.innerHTML = `${d.banner}
    <a class="back-link only-narrow" href="${href(["alerts"], { show: d.params.get("show") })}">${icon("arrow-left")}All alerts</a>
    <header class="page-head">
      <div class="page-head-text">
        <h1 class="page-title" tabindex="-1">${esc(it.title)}</h1>
        <p class="page-sub cluster">${badge}<span>${esc(it.who)} · ${esc(when)}</span></p>
      </div>
      <div class="page-actions">${action}</div>
    </header>
    <div class="split">
      <div class="stack">
        <section class="panel" aria-labelledby="what-title"><div class="panel-head"><h2 class="panel-title" id="what-title">What happened</h2></div>
          <p class="lead">${esc(lead)}</p>
          <dl class="facts-grid">${facts(it, d).map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
          ${a?.reasons?.length ? `<div><div class="caption">What the twin noticed</div><ul class="reasons mt-6">${a.reasons.map((r) => `<li>${esc(reasonText(r))}</li>`).join("")}</ul></div>` : ""}
        </section>
        ${todo.length ? `<section class="panel" aria-labelledby="todo-title"><div class="panel-head"><h2 class="panel-title" id="todo-title">What to check</h2></div><ul class="reasons">${todo.map((t) => `<li>${esc(t)}</li>`).join("")}</ul></section>` : ""}
        <section class="panel" id="window-panel" aria-labelledby="window-title"></section>
        ${a && it.group === "earlier" ? `<section class="panel" aria-labelledby="outcome-title"><div class="panel-head"><h2 class="panel-title" id="outcome-title">How it ended</h2></div><p>${esc(outcomeLong(a))}</p>${endedAt(a) ? `<p class="note">${esc(day(endedAt(a)))}, ${esc(time(endedAt(a)))}</p>` : ""}</section>` : ""}
      </div>
      <aside class="panel" aria-labelledby="ctx-title" id="context"></aside>
    </div>`;
  drawContext(d, it);
  drawWindow(d, it, seq);
}

function watchText(it) {
  const w = it.watch;
  const name = it.name.toLowerCase();
  if (w.seen >= w.seen_min) return `The usual ${name} window is open, and the twin has seen ${activityName(w.activity).toLowerCase()} for ${w.seen} minutes, more than the ${w.seen_min} it needs. No alert will come for this ${name}.`;
  return `The usual ${name} window is open. So far the twin has seen ${activityName(w.activity).toLowerCase()} for ${w.seen} of the ${w.seen_min} minutes it needs. If nothing more is seen by ${clock(localMinute(w.deadline))}, this becomes an alert.`;
}

/** what a carer can do about an alert that needs a look, and how sure the twin is */
function checks(it) {
  if (it.kind === "sensor") {
    const s = it.sensor;
    return [
      `Check that the ${s ? sensorName(s).toLowerCase() : ""} sensor is still in place and that its battery is charged.`,
      "Until it reports again, the twin estimates without it. The alert closes by itself on its first new report.",
    ];
  }
  const who = residentName(it.user);
  const unsure = "For part of the window the twin could not tell what they were doing, so it is less sure.";
  if (it.kind === "medication") return [`Ask ${who} whether they took this dose.`, it.alert?.confidence === "low" ? unsure : "The twin saw the home clearly during the window and saw no dose."];
  if (it.kind === "meal") return [`Ask ${who} whether they ate, or look in on them.`, it.alert?.confidence === "low" ? unsure : "The twin saw the home clearly during the window and saw no meal."];
  return [];
}

function facts(it, d) {
  const a = it.alert, w = it.watch;
  if (w) {
    const total = secondsBetween(w.start, w.end), gone = Math.min(1, Math.max(0, secondsBetween(w.start, d.state.now) / total));
    return [["Usual window", `${time(w.start)}–${time(w.end)}`], [`${activityName(w.activity)} seen`, `${w.seen} of ${w.seen_min} min needed`],
      ["Window gone", pct(gone)], ["Alert at", `${time(w.deadline)} if not seen`]];
  }
  if (a.kind === "sensor_stale") {
    const lim = d.limits?.stale_s?.[a.sensor];
    return [["Last report", `${shortDay(a.since)}, ${time(a.since)}`], ["Limit", lim ? hours(lim / 3600) : "not known"],
      ["Silent for", silentFor(a, d)], ["Raised", `${shortDay(a.raised_at)}, ${time(a.raised_at)}`]];
  }
  const r = routineOf(a, d);
  const end = r ? new Date(new Date(a.since).getTime() + r.width_min * 60000).toISOString() : null;
  return [["Usual window", end ? `${time(a.since)}–${time(end)}` : time(a.since)], ["Checked until", time(a.deadline)],
    ["Confidence", sentence(a.confidence || "normal")], ["Raised", `${shortDay(a.raised_at)}, ${time(a.raised_at)}`]];
}

function silentFor(a, d) {
  const end = endedAt(a) || (a.status === "active" ? d.state.now : null);
  return end ? hours(secondsBetween(a.since, end) / 3600) : "until the replay jumped";
}

function routineOf(a, d) {
  const rid = String(a.id || "").split("@")[0];
  return (d.limits?.routines || []).find((x) => x.id === rid) || null;
}

async function drawWindow(d, it, seq) {
  const el = q(d, "#window-panel");
  const a = it.alert, w = it.watch;
  if (a && a.kind === "sensor_stale") { el.remove(); return; }
  const start = w ? w.start : a.since;
  const r = w ? it.routine : routineOf(a, d);
  const deadline = w ? w.deadline : a.deadline;
  const base = localDate(start);
  const s0 = localMinute(start);
  const width = r ? r.width_min : (new Date(deadline) - new Date(start)) / 60000;
  const dl = s0 + (new Date(deadline) - new Date(start)) / 60000;
  const from = Math.floor((s0 - 60) / 30) * 30, to = Math.ceil((dl + 30) / 30) * 30;
  const head = `<div class="panel-head"><h2 class="panel-title" id="window-title">The window, and what the twin saw</h2><span class="panel-aside">${esc(dateLabel(base))}${to > 1440 ? ` to ${esc(dateLabel(addDays(base, 1)))}` : ""}</span></div>`;
  el.innerHTML = `${head}<div class="skeleton skeleton--strip"></div>`;
  const live = liveDate(d.state);
  const dates = [base, ...(to > 1440 ? [addDays(base, 1)] : [])].filter((x) => x <= live);
  const segs = [];
  try {
    for (const [i, date] of dates.entries()) {
      const dayData = await getDay(date);
      const res = (dayData.residents || []).find((x) => x.user === it.user);
      for (const s of res?.activity || []) segs.push({ ...s, from: s.from + i * 1440, to: s.to + i * 1440 });
    }
  } catch (e) {
    if (seq !== d.seq || d.dead) return;
    el.innerHTML = `${head}<div class="state-error"><div class="empty-title">The timeline did not load</div><p class="muted">${esc(e.plain || "")}</p></div>`;
    return;
  }
  if (seq !== d.seq || d.dead) return;   // another alert was picked meanwhile
  const nowAbs = (new Date(`${live}T12:00:00Z`) - new Date(`${base}T12:00:00Z`)) / 86400000 * 1440 + localMinute(d.state.now);
  const marks = [{ at: dl, label: `checked until ${clock(dl)}`, cls: "usual" }];
  if (nowAbs >= from && nowAbs <= to) marks.push({ at: nowAbs, label: `now ${clock(nowAbs)}`, cls: "now-line" });
  el.innerHTML = `${head}<div class="chart"></div>${legendHtml()}
    <p class="note">The band is the usual window learned from the training days. Below it, the twin's activity minute by minute.</p>`;
  windowChart(el.querySelector(".chart"), { from, to, band: [s0, s0 + width], marks, segments: segs });
}

function drawContext(d, it) {
  const el = q(d, "#context");
  if (it.kind === "sensor" && it.sensor) {
    const s = it.sensor;
    const same = (d.state.health?.sensors || []).filter((x) => x.room === s.room);
    const ok = same.filter((x) => !x.stale).length;
    const here = (d.state.residents || []).filter((r) => r.location?.value === s.room).map((r) => residentName(r.user));
    patch(el, `<div class="panel-head"><h2 class="panel-title" id="ctx-title">The ${esc(roomName(s.room).toLowerCase())} now</h2></div>
      <ul class="ctx-list" role="list">
        <li><span class="ctx-k">Sensor</span><span class="ctx-v">${esc(sensorName(s))}, ${esc(sensorType(s.type).toLowerCase())}</span>${sensorUnsure(s) ? `<span class="note">The dataset is not sure which object it sits on</span>` : ""}</li>
        <li><span class="ctx-k">Sensors reporting in the room</span><span class="ctx-v">${ok} of ${same.length}</span></li>
        <li><span class="ctx-k">Who is there</span><span class="ctx-v">${here.length ? esc(here.join(" and ")) : "Nobody"}</span></li>
        ${same.filter((x) => x.id !== s.id).slice(0, 4).map((x) => `<li><span class="ctx-k">${esc(sensorName(x))}</span><span class="ctx-v">${x.stale ? "silent" : x.last_seen ? `reported ${esc(ago(x.silent_s))}` : "no report yet"}</span></li>`).join("")}
      </ul><a class="btn btn--small" href="#/home">${icon("house")}All sensors</a>`);
    return;
  }
  const r = (d.state.residents || []).find((x) => x.user === it.user);
  if (!r) { patch(el, `<p class="muted">No resident is linked to this alert.</p>`); return; }
  const e = r.estimate, p = place(r.location);
  const { past } = residentDays(d.metrics, it.user, liveDate(d.state));
  const y = past[past.length - 1];
  const rid = it.watch ? it.watch.routine_id : String(it.alert?.id || "").split("@")[0];
  const hist = routineHistory(past.slice(-12), rid).filter((h) => h.status);
  const seen = hist.filter((h) => h.status === "confirmed").length, miss = hist.filter((h) => h.status === "not confirmed").length;
  const band = r.band;
  const routineLabel = it.name || (it.alert?.label ? sentence(String(it.alert.label).replace(/ not confirmed$/, "")) : "This routine");
  patch(el, `<div class="panel-head"><h2 class="panel-title" id="ctx-title">${esc(residentName(it.user))} now</h2></div>
    <ul class="ctx-list" role="list">
      <li><span class="ctx-k">Doing</span><span class="ctx-v">${e ? `${esc(activityName(e.activity))}${e.confidence != null && e.activity !== "UNKNOWN" ? `, ${pct(e.confidence)} sure` : ""}` : "No estimate yet"}</span></li>
      <li><span class="ctx-k">Where</span><span class="ctx-v">${esc(p.text)}</span><span class="note">${esc(sentence(p.how))}</span></li>
      <li><span class="ctx-k">Wristband</span><span class="ctx-v">${band?.alive && band.bpm?.value != null ? `${Math.round(band.bpm.value)} bpm, live` : "No signal now"}</span></li>
      ${y ? `<li><span class="ctx-k">Yesterday, ${esc(dateLabel(y.date))}</span><span class="ctx-v">${esc(yesterday(y))}</span></li>` : ""}
      ${hist.length ? `<li><span class="ctx-k">${esc(routineLabel)}, last ${hist.length} days</span><span class="ctx-v">Seen on ${seen}, not seen on ${miss}${hist.length - seen - miss ? `, out on ${hist.length - seen - miss}` : ""}</span></li>` : ""}
    </ul>
    <a class="btn btn--small" href="${href(["residents", it.user])}">${icon("user-round")}Open ${esc(residentName(it.user))}</a>`);
}

function yesterday(dayRow) {
  const m = dayRow.metrics || {};
  const bits = [];
  if (m.sleep?.value != null) bits.push(`${hours(m.sleep.value)} sleep`);
  if (m.meals?.value != null) bits.push(`${m.meals.value} meal${m.meals.value === 1 ? "" : "s"}`);
  if (m.medication?.value != null) bits.push(`${m.medication.value} dose${m.medication.value === 1 ? "" : "s"} seen`);
  if (m.time_out_of_home?.value != null) bits.push(`${minutes(m.time_out_of_home.value)} out`);
  // each part stays on one line ("3 h 28 min out"); the line breaks only between parts
  return bits.map((b) => b.replace(/ /g, "\u00a0")).join(" · ") || "Not computable";
}
