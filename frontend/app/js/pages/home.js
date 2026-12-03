// The home and its sensors: each room with who is there now and what its sensors last reported, the
// silent ones first, and the residents' wristbands.

import { esc, ago, day, time, hours, secondsBetween, patch } from "../core.js";
import { icon } from "../icons.js";
import { getState, getLimits } from "../data.js";
import { ROOMS, roomName, residentName, residentInitials, sensorName, sensorType, sensorValue, sensorUnsure, SENSOR_ICON, place } from "../words.js";

export async function render(root, { banner }) {
  document.title = "Home and sensors · Home Twin";
  root.innerHTML = `<div class="content">${banner}<div class="skeleton skeleton--title"></div><div class="rooms">${'<div class="skeleton skeleton--room"></div>'.repeat(6)}</div></div>`;
  const [st, li] = await Promise.allSettled([getState(), getLimits()]);
  if (st.status === "rejected") {
    root.innerHTML = `<div class="content">${banner}<header class="page-head"><div class="page-head-text"><h1 class="page-title" tabindex="-1">Home and sensors</h1><p class="page-sub">Not connected to the twin.</p></div></header>
      <div class="panel state-error"><div class="empty-title">The home is not connected</div><p class="muted">${esc(st.reason?.plain || "")}</p>
      <p class="small">Once it answers, this page shows each room, who is there, and what its sensors last reported.</p>
      <button class="btn" type="button" data-reload>${icon("refresh-cw")}Try again</button></div></div>`;
    return {};
  }
  const limits = li.status === "fulfilled" ? li.value : null;
  const draw = (state) => { patch(root, page(state, limits, banner)); };
  draw(st.value);
  return { update: draw };
}

function page(state, limits, banner) {
  const sensors = state.health?.sensors || [];
  const silent = sensors.filter((s) => s.stale);
  const reported = sensors.filter((s) => s.last_seen);
  let head, sub;
  if (!state.now || !reported.length) {
    head = "No sensor has reported yet";
    sub = "The twin fills this page in as soon as the replay sends the home's first readings.";
  } else if (silent.length) {
    head = `${sensors.length - silent.length} of ${sensors.length} sensors report`;
    sub = silent.map((s) => `The ${sensorName(s).toLowerCase()} sensor in the ${roomName(s.room).toLowerCase()} has been silent since ${day(s.stale.start)}, ${time(s.stale.start)}.`).join(" ");
  } else if (reported.length < sensors.length) {
    head = `${reported.length} of ${sensors.length} sensors have reported`;
    sub = "The others have sent nothing since the replay started. A door or drawer nobody has used yet stays quiet, and that is normal.";
  } else {
    head = `All ${sensors.length} sensors report`;
    sub = "Every sensor reported within its usual silence.";
  }
  const rooms = ROOMS.filter(([k]) => k !== "out").map(([k, n]) => {
    const list = sensors.filter((s) => s.room === k).sort((a, b) => (b.stale ? 1 : 0) - (a.stale ? 1 : 0) || a.silent_s - b.silent_s);
    const here = (state.residents || []).filter((r) => r.location?.value === k);
    return `<section class="panel" aria-labelledby="room-${k}">
      <div class="panel-head"><h2 class="panel-title" id="room-${k}">${esc(n)}</h2>
        <span class="who-here">${here.length ? here.map((r) => `<span class="avatar avatar--small" title="${esc(residentName(r.user))} is here" aria-label="${esc(residentName(r.user))} is here">${esc(residentInitials(r.user))}</span>`).join("") : '<span class="note">Nobody here</span>'}</span></div>
      <ul class="rows" role="list">${list.map((s) => sensorRow(s, limits)).join("")}</ul>
    </section>`;
  }).join("");
  const bands = (state.residents || []).map((r) => {
    const b = r.band || {};
    const p = place(r.location);
    return `<li><span class="avatar">${esc(residentInitials(r.user))}</span><span class="row-main"><span class="row-title">${esc(residentName(r.user))}</span>
      <span class="row-sub">${b.last_ts ? `Last reading ${esc(ago(secondsBetween(b.last_ts, state.now)))}` : "No reading yet"} · ${esc(p.text)}, ${esc(p.how)}</span></span>
      ${b.alive && b.bpm?.value != null ? `<span class="sensor-value">${Math.round(b.bpm.value)} bpm</span>` : `<span class="badge badge--warn">${icon("wifi-off")}no signal</span>`}</li>`;
  }).join("");
  return `<div class="content">${banner}
    <header class="page-head"><div class="page-head-text"><h1 class="page-title" tabindex="-1">${esc(head)}</h1><p class="page-sub">${esc(sub)}</p></div></header>
    <section class="panel" aria-labelledby="bands-title"><div class="panel-head"><h2 class="panel-title" id="bands-title">Wristbands</h2><span class="panel-aside">Heart rate, steps and the Bluetooth that places each resident in a room</span></div>
      <ul class="rows" role="list">${bands}</ul></section>
    <div class="rooms">${rooms}</div>
    <p class="note">A sensor counts as silent after its own limit: a margin above its longest silence in the training days. Doors and drawers can rest for a day or more without anything being wrong.</p>
  </div>`;
}

function sensorRow(s, limits) {
  const lim = limits?.stale_s?.[s.id];
  const right = s.stale
    ? `<span class="badge badge--warn">${icon("wifi-off")}silent</span>`
    : `<span class="note">${s.last_seen ? esc(ago(s.silent_s)) : "no report yet"}</span>`;
  const sub = [sensorType(s.type), sensorValue(s), sensorUnsure(s) ? "object not certain" : "", s.stale && lim ? `limit ${hours(lim / 3600)}` : ""].filter(Boolean).join(" · ");
  return `<li><span class="status-icon${s.stale ? " status-icon--warn" : ""}">${icon(SENSOR_ICON[s.type] || "activity")}</span>
    <span class="row-main"><span class="row-title">${esc(sensorName(s))}</span><span class="row-sub">${esc(sub)}</span></span>${right}</li>`;
}
