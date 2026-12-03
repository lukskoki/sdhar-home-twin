// Sensor data: the health of every sensor now (reporting, silent past its limit, or not reported yet), the
// history of the sensors that went silent more than once in the stored days (one row of days each), and
// a table of all sensors. A silence is a "Sensor silent" alert of the twin (kind sensor_stale): longer
// than that sensor's own limit, a margin above its longest silence in the training days.

import { esc, href, patch, ago, hours, dateLabel, dateShort, day, time } from "../core.js";
import { icon } from "../icons.js";
import { getState, getHistory, getMetrics } from "../data.js";
import { liveDate } from "../model.js";
import { roomName, sensorName, sensorType, sensorValue, sensorUnsure, SENSOR_ICON } from "../words.js";
import { alertsUpToNow, rangeDays, dayHeader, firstStored } from "./history.js";

export const MANY = 2;   // silent this often in the stored days: the sensor gets its own history row

export async function render(root, { banner }) {
  document.title = "Sensor data · Home Twin";
  const d = { root, banner, at: 0 };
  root.innerHTML = `<div class="content content--calm">${banner}
    <header class="calm-head"><h1 class="page-title" tabindex="-1">Sensor data</h1></header>
    <section class="panel"><div class="skeleton skeleton--chart"></div></section></div>`;
  const [st, hi, me] = await Promise.allSettled([getState(), getHistory(), getMetrics()]);
  if (st.status === "rejected") {
    root.innerHTML = `<div class="content content--calm"><header class="calm-head"><h1 class="page-title" tabindex="-1">Sensor data</h1></header>
      <div class="panel state-error"><div class="empty-title">The home is not connected</div><p class="muted">${esc(st.reason?.plain || "")}</p>
      <button class="btn" type="button" data-reload>${icon("refresh-cw")}Try again</button></div></div>`;
    return {};
  }
  d.state = st.value;
  d.history = hi.status === "fulfilled" ? hi.value : null;
  d.first = me.status === "fulfilled" ? firstStored(me.value) : null;
  draw(d);
  return {
    update(state, push) {
      const jumped = liveDate(state) !== liveDate(d.state) || state.run_id !== d.state.run_id;
      d.state = state;
      const changed = push && d.changes != null && push.alerts_changes !== d.changes;
      if (push) d.changes = push.alerts_changes;
      if (jumped || changed) refetch(d, jumped);
      draw(d);
    },
    destroy() { d.dead = true; clearTimeout(d.timer); },
  };
}

async function refetch(d, now) {
  const wait = now ? 0 : 10000 - (Date.now() - d.at);
  if (wait > 0) { if (!d.timer) d.timer = setTimeout(() => { d.timer = null; refetch(d, true); }, wait); return; }
  d.at = Date.now();
  try { d.history = await getHistory({ fresh: true }); } catch { /* keep the last history */ }
  if (!d.dead) draw(d);
}

function draw(d) {
  const s = d.state;
  const sensors = s.health?.sensors || [];
  const box = d.root.firstElementChild;
  if (!box.querySelector("#sx-health")) {
    box.innerHTML = `${d.banner}<header class="calm-head"><h1 class="page-title" tabindex="-1">Sensor data</h1></header>
      <div id="sx-health"></div><div id="sx-often"></div><div id="sx-all"></div>`;
  }
  const part = (id) => box.querySelector(`#${id}`);
  if (!s.now || !sensors.some((x) => x.last_seen)) {
    patch(part("sx-health"), `<section class="panel"><p class="calm-empty">No sensor has reported yet: this fills in once the replay sends the home's first readings.</p></section>`);
    patch(part("sx-often"), ""); patch(part("sx-all"), "");
    return;
  }
  const today = liveDate(s);
  const faults = alertsUpToNow(s, d.history).filter((a) => a.kind === "sensor" && a.alert.sensor);
  const bySensor = new Map();
  for (const f of faults) bySensor.set(f.alert.sensor, [...(bySensor.get(f.alert.sensor) || []), f]);
  const silent = sensors.filter((x) => x.stale);
  const quiet = sensors.filter((x) => !x.last_seen);
  const causes = s.health?.causes || [];

  // ---- health now
  const tiles = [
    ["Reporting", sensors.length - silent.length - quiet.length, "ok", "circle-check"],
    ["Silent past their limit", silent.length, silent.length ? "warn" : "neutral", "wifi-off"],
    ["Not reported yet", quiet.length, "neutral", "clock"],
  ].map(([n, v, tone, ic]) => `<div class="sx-tile sx-tile--${tone}"><span class="status-icon status-icon--${tone}">${icon(ic)}</span><span><span class="sx-num">${v}</span><span class="sx-label">${esc(n)}</span></span></div>`).join("");
  const now = [
    ...causes.map((c) => `<li class="sx-alert">${icon("triangle-alert")}<span><strong>${esc(c.text)}</strong>, since ${esc(day(c.start))}, ${esc(time(c.start))}. While it lasts no single sensor is flagged: the outage explains every silence.</span></li>`),
    ...silent.map((x) => `<li class="sx-alert">${icon("wifi-off")}<span><strong>${esc(sensorName(x))}</strong> in the ${esc(roomName(x.room).toLowerCase())}: silent since ${esc(day(x.stale.start))}, ${esc(time(x.stale.start))} (its limit is ${esc(hours(x.stale_limit_s / 3600))}).</span></li>`),
  ].join("");
  const health = `<section class="panel" aria-labelledby="sx-now-title">
    <div class="panel-head"><h2 class="panel-title" id="sx-now-title">Health now</h2><span class="panel-aside">${sensors.length} sensors in the home</span></div>
    <div class="sx-tiles">${tiles}</div>
    ${now ? `<ul class="sx-alerts" role="list">${now}</ul>` : `<p class="calm-empty">Every sensor that has reported did so within its usual silence.</p>`}
  </section>`;

  // ---- sensors silent more than once: one row of days each, over the stored days
  const often = [...bySensor.entries()].filter(([, l]) => l.length >= MANY).sort((a, b) => b[1].length - a[1].length);
  const once = [...bySensor.entries()].filter(([, l]) => l.length < MANY);
  const byId = Object.fromEntries(sensors.map((x) => [x.id, x]));
  let repeat;
  if (often.length) {
    const days = rangeDays("all", today, faults, d.first);
    const cols = `grid-template-columns: 190px repeat(${days.length}, minmax(0, 1fr)) 44px`;
    const dayHead = days.map((x) => dayHeader(x, today)).join("");
    const rows = often.map(([id, list]) => {
      const sn = byId[id] ? `${sensorName(byId[id])} · ${roomName(byId[id].room)}` : id;
      const cells = days.map((x) => {
        const here = list.filter((f) => f.date === x);
        return `<div class="hx-cell${x === today ? " hx-cell--today" : ""}" role="cell">${here.map((f) => `<a class="hx-mark hx-mark--sensor${f.group === "now" ? " hx-mark--open" : ""}" href="${href(["alerts", f.id])}" aria-label="${esc(`${sn}: ${f.sub}, ${dateLabel(f.date)}`)}" title="${esc(`${f.sub} · ${dateLabel(f.date)}`)}">${icon("wifi-off")}</a>`).join("")}</div>`;
      }).join("");
      return `<div class="hx-row" role="row" style="${cols}"><div class="hx-name" role="rowheader">${esc(sn)}</div>${cells}<div class="hx-count" role="cell">${list.length}</div></div>`;
    }).join("");
    repeat = `<div class="hx-grid" role="table" aria-label="Silences per sensor and day">
      <div class="hx-row hx-row--head" role="row" style="${cols}"><div role="columnheader"><span class="visually-hidden">Sensor</span></div>${dayHead}<div class="hx-count" role="columnheader">Total</div></div>${rows}</div>
      <p class="note">${dateShort(days[0])} to ${dateShort(today)}. A mark opens the alert; a ringed one is still open.</p>`;
  } else {
    repeat = `<p class="calm-empty">No sensor went silent more than once in the stored days.${once.length ? ` Silent once: ${once.map(([id, l]) => `${esc(byId[id] ? sensorName(byId[id]) : id)} (${esc(dateShort(l[0].date))})`).join(", ")}.` : ""}</p>`;
  }
  const history = `<section class="panel" aria-labelledby="sx-often-title">
    <div class="panel-head"><h2 class="panel-title" id="sx-often-title">Sensors that failed repeatedly</h2><span class="panel-aside">silent past their limit ${MANY} times or more</span></div>
    ${repeat}
  </section>`;

  // ---- every sensor: problems first, then the most faults, then by room
  const rank = (x) => (x.stale ? 0 : !x.last_seen ? 2 : 1);
  const all = [...sensors].sort((a, b) => rank(a) - rank(b) || (bySensor.get(b.id)?.length || 0) - (bySensor.get(a.id)?.length || 0)
    || roomName(a.room).localeCompare(roomName(b.room)) || sensorName(a).localeCompare(sensorName(b)));
  const table = `<section class="panel" aria-labelledby="sx-all-title">
    <div class="panel-head"><h2 class="panel-title" id="sx-all-title">All sensors</h2></div>
    <div class="table-wrap"><table class="table"><thead><tr><th scope="col">Sensor</th><th scope="col">Room</th><th scope="col">Last value</th>
      <th scope="col" class="num">Last report</th><th scope="col" class="num">Silent after</th><th scope="col" class="num">Times silent</th><th scope="col">Status</th></tr></thead>
    <tbody>${all.map((x) => {
      const n = bySensor.get(x.id)?.length || 0;
      const status = x.stale ? `<span class="badge badge--warn">${icon("wifi-off")}silent</span>` : x.last_seen ? `<span class="badge badge--ok">${icon("check")}reporting</span>` : `<span class="badge">no report yet</span>`;
      return `<tr><th scope="row"><span class="sx-sensor">${icon(SENSOR_ICON[x.type] || "activity")}<span><span class="strong">${esc(sensorName(x))}</span><span class="note">${esc(sensorType(x.type))}${sensorUnsure(x) ? " · object not certain" : ""}</span></span></span></th>
        <td>${esc(roomName(x.room))}</td><td>${esc(sensorValue(x) || "–")}</td>
        <td class="num">${x.last_seen ? esc(ago(x.silent_s)) : "–"}</td><td class="num">${x.stale_limit_s ? esc(hours(x.stale_limit_s / 3600)) : "–"}</td>
        <td class="num">${n ? `<strong>${n}</strong>` : "0"}</td><td>${status}</td></tr>`;
    }).join("")}</tbody></table></div>
    <p class="note">A sensor counts as silent after its own limit: a margin above its longest silence in the training days. Doors and drawers can rest for a day or more without anything being wrong.</p>
  </section>`;

  patch(part("sx-health"), health);
  patch(part("sx-often"), history);
  patch(part("sx-all"), table);
}
