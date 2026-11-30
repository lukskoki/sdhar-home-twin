// The dashboard: one WebSocket to the backend (/ws), which pushes the twin's state whenever it
// changes. Times arrive in UTC and are shown in Europe/Madrid. No build step, no dependencies.
"use strict";

const TZ = "Europe/Madrid";
const fmtTime = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, weekday: "short", day: "numeric", month: "short",
  hour: "2-digit", minute: "2-digit" });
const fmtClock = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, hour: "2-digit", minute: "2-digit" });
const $ = (id) => document.getElementById(id);

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
const time = (iso) => (iso ? fmtTime.format(new Date(iso)) : "–");
const clockTime = (iso) => (iso ? fmtClock.format(new Date(iso)) : "–");

function duration(s) {
  if (s == null) return "–";
  if (s < 60) return `${Math.round(s)} s`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60), r = m % 60;
  if (h < 48) return r ? `${h} h ${r} min` : `${h} h`;
  return `${Math.round(h / 24)} days`;
}
const room = (r) => (r == null ? "–" : String(r).replace("_", " "));
const prov = (p) => `<span class="prov ${esc(p)}">${esc(p)}</span>`;
const status = (level, text) => `<span class="status ${level}">${esc(text)}</span>`;

function estimateBlock(e, last) {
  if (!e || !e.minute) return `<div class="label">Activity (model)</div><div class="value unsure">no estimate yet</div>`;
  if (e.provenance === "estimated") {
    const pct = Math.round((e.confidence ?? 0) * 100);
    return `<div class="label">Activity (model) ${prov("estimated")}</div>
      <div class="value">${esc(e.activity)}</div>
      <div class="conf"><span class="meter" aria-hidden="true"><span style="width:${pct}%"></span></span>confidence ${pct}%</div>`;
  }
  const why = e.reason === "house gap" ? "no data from the home" : e.reason;
  const guess = e.model_activity
    ? `guess: ${esc(e.model_activity)} (${Math.round((e.confidence ?? 0) * 100)}%)`
    : last ? `last estimate: ${esc(last.activity)} at ${clockTime(last.minute)}` : "";
  return `<div class="label">Activity (model) ${prov("unknown")}</div>
    <div class="value unsure">not sure</div>
    <div class="small">${esc(why)}${guess ? ` · ${guess}` : ""}</div>`;
}

function locationBlock(r) {
  // the backend words it: "away · BLE" (observed) and "likely out · last seen hallway" (estimated) never mix
  const loc = r.location;
  const [main, ...rest] = r.location_label.split(" · ");
  const observed = loc.provenance === "observed";
  return `<div class="label">Room ${prov(loc.provenance)}</div>
    <div class="value${observed ? "" : " unsure"}">${esc(main)}${rest.length
      ? ` <span class="small muted">· ${esc(rest.join(" · "))}</span>` : ""}</div>
    ${observed ? "" : `<div class="small">${esc(r.observability.why)}</div>`}`;
}

function residentTile(r) {
  const e = r.estimate;
  const warnings = (e && e.warnings) || [];
  const band = r.band.alive
    ? `heart rate ${r.band.bpm.value != null ? Math.round(r.band.bpm.value) + " bpm" : "–"}`
    : `wristband silent`;
  return `<article class="tile">
    <h3><span>${esc(r.user)}</span><span class="small">last observed ${duration(r.since_last_observation_s)} ago</span></h3>
    <div class="row"><div>${estimateBlock(e, r.last_known_estimate)}</div><div>${locationBlock(r)}</div></div>
    <div class="small">${esc(band)} · estimate for ${clockTime(e && e.minute)}${e && e.group ? ` · group ${esc(e.group)}` : ""}</div>
    ${warnings.length ? `<ul class="warnings" aria-label="The model says">${warnings.map((w) =>
      `<li><span class="who">The model says:</span> ${esc(w)}</li>`).join("")}</ul>` : ""}
  </article>`;
}

function renderHealth(h, residents) {
  $("causes").innerHTML = h.causes.length
    ? h.causes.map((c) => `<div class="cause ${esc(c.kind)}">
        ${status(c.kind === "house_gap" ? "critical" : "serious", c.kind === "house_gap" ? "House gap" : "Ambient outage")}
        since ${time(c.start)}
        <p>${esc(c.text)}. While it lasts no sensor is flagged stale: this one cause explains every silence.</p></div>`).join("")
    : `<p class="ok-line">${status("good", "Data arriving")} from the home${h.stale_sensors.length
        ? `, but ${h.stale_sensors.length} sensor${h.stale_sensors.length > 1 ? "s are" : " is"} stale: ${esc(h.stale_sensors.join(", "))}`
        : ", no sensor stale"}.</p>`;

  $("observability").innerHTML = residents.map((r) => {
    const o = r.observability;
    return `<span><strong>${esc(r.user)}</strong> ${prov(o.state)} ${esc(o.why)}</span>`;
  }).join("");

  $("sensors-summary").textContent = `Sensors (${h.sensors.length}, ${h.stale_sensors.length} stale)`;
  $("sensors").innerHTML = h.sensors.map((s) => {
    const entries = Object.entries(s.values);
    const known = entries.filter(([, v]) => v.provenance !== "unknown");
    const shown = known.length
      ? known.map(([t, v]) => `${esc(fmtValue(t, v.value))}`).join(" · ")
      : Object.entries(s.last_known).map(([t, v]) => `<span class="muted">${esc(fmtValue(t, v.value))} (last known)</span>`).join(" · ") || "–";
    const st = s.stale ? status("warning", "stale")
      : h.causes.length ? `<span class="muted">silenced by the outage</span>`
      : s.last_seen ? status("good", "ok") : `<span class="muted">not heard yet</span>`;
    return `<tr class="${s.stale ? "stale" : ""}"><td>${esc(room(s.room))}</td><td>${esc(s.id)}</td><td>${esc(s.object)}</td>
      <td>${shown}</td><td class="num">${duration(s.silent_s)}</td><td class="num">${duration(s.stale_limit_s)}</td><td>${st}</td></tr>`;
  }).join("");
}

function fmtValue(type, v) {
  if (v == null) return "–";
  if (typeof v === "string") return v;
  const unit = { power: " W", temperature: " °C", humidity: " %", illuminance: " lx" }[type] || "";
  return `${Math.round(v * 10) / 10}${unit}`;
}

const SEV = { critical: ["✕", "critical"], serious: ["!", "serious"], warning: ["▲", "check"] };

function alertCard(a) {
  const [icon, word] = SEV[a.severity] || ["•", a.severity];
  const conf = a.confidence === "low"
    ? `<span class="conf-badge low" title="${esc(a.reasons.join("; "))}">low confidence</span>`
    : `<span class="conf-badge">normal confidence</span>`;
  return `<article class="alert ${esc(a.severity)}${a.level === "notice" ? " notice" : ""}">
    <span class="sev ${esc(a.severity)}"><i class="icon" aria-hidden="true">${icon}</i>${esc(a.level === "notice" ? "notice" : word)}</span>
    <span class="title">${esc(a.title)}</span>
    <span class="when">raised ${time(a.raised_at)}</span>
    <div class="text">${esc(a.text)}</div>
    <div class="meta">${conf}${a.reasons.length ? ` · ${esc(a.reasons.join("; "))}` : ""}</div>
  </article>`;
}

function renderAlerts(s, recent) {
  $("alerts").innerHTML = s.alerts.length ? s.alerts.map(alertCard).join("")
    : `<p class="ok-line">${status("good", "No active alerts")}</p>`;
  const open = (s.watching || []).filter((o) => o.status === "open");
  $("watching").textContent = open.length
    ? "Watching: " + open.map((o) => `${o.user} ${o.activity.toLowerCase()} ${clockTime(o.start)}–${clockTime(o.end)} (${o.seen}/${o.seen_min} min seen, until ${clockTime(o.deadline)})`).join(" · ")
    : "";
  recent = recent || [];
  $("recent-summary").textContent = `Recently resolved (${recent.length})`;
  $("recent").innerHTML = recent.map((a) => `<li><strong>${esc(a.title)}</strong> · ${esc(a.resolution || a.status)}
    · ${time(a.resolved_at)}</li>`).join("");
}

function render(s, recent) {
  $("sim-time").textContent = s.now ? time(s.now) : "waiting for the replay";
  const c = s.clock || {};
  $("replay").textContent = s.run_id
    ? `day ${c.day ?? "?"} · ${c.speed ?? "?"}× · run ${s.run_id}${c.paused ? " · paused" : ""}`
    : "–";
  renderAlerts(s, recent);
  $("residents").innerHTML = s.residents.map(residentTile).join("");
  renderHealth(s.health, s.residents);
}

function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => { $("conn").innerHTML = `<span class="dot"></span>live`; };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "state") render(msg.state, msg.recent_alerts);
  };
  ws.onclose = () => {
    $("conn").innerHTML = `<span class="dot off"></span>reconnecting`;
    setTimeout(connect, 2000);
  };
}

fetch("/api/state").then((r) => r.json()).then((s) => render(s, [])).catch(() => {});
connect();
