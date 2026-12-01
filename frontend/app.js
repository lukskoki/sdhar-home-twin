// The dashboard: one WebSocket to the backend (/ws), which pushes the twin's state whenever it
// changes. Times arrive in UTC and are shown in Europe/Madrid. No build step; the only library is
// Chart.js for the trends (vendor/, used by trends.js).
//
// Visual first: the day's timeline and the active alerts on top (timeline.js); everything else in
// collapsed sections below, each with a one-line summary in its header. One day picker drives the
// timeline and the daily care panel.
"use strict";

const TZ = "Europe/Madrid";
const fmtTime = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, weekday: "short", day: "numeric", month: "short",
  hour: "2-digit", minute: "2-digit" });
const fmtClock = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, hour: "2-digit", minute: "2-digit" });
const $ = (id) => document.getElementById(id);

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
// A share as a percentage. Above 0 is never "0%" (it would contradict "part of the day was
// unobserved" next to it) and below 1 never "100%": they read "< 1%" and "> 99%".
function shareText(s) {
  if (s == null) return "–";
  if (s > 0 && s < 0.005) return "< 1%";
  if (s < 1 && s >= 0.995) return "> 99%";
  return `${Math.round(s * 100)}%`;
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

  $("dq-sum").innerHTML = h.causes.length
    ? h.causes.map((c) => status(c.kind === "house_gap" ? "critical" : "serious",
      `${c.kind === "house_gap" ? "house gap" : "ambient outage"} since ${clockTime(c.start)}`)).join(" ")
    : h.stale_sensors.length
      ? status("warning", `${h.stale_sensors.length} of ${h.sensors.length} sensors stale: ${h.stale_sensors.join(", ")}`)
      : status("good", `all ${h.sensors.length} sensors ok`);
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

// an active alert as a large chip next to the timeline; a click opens its details
function alertChip(a) {
  const [icon, word] = SEV[a.severity] || ["•", a.severity];
  return `<button type="button" class="chip-alert ${esc(a.severity)}${a.level === "notice" ? " notice" : ""}${
    a.id === tl.selected ? " on" : ""}" data-alert="${esc(a.id)}">
    <span class="sev ${esc(a.severity)}"><i class="icon" aria-hidden="true">${icon}</i><span class="vh">${esc(word)}</span></span>
    <span class="ca-main"><span class="ca-title">${esc(a.user ? `${a.user} · ` : "")}${esc(a.label || a.title)}</span>
    <span class="ca-sub">${a.level === "notice" ? "notice · " : ""}raised ${time(a.raised_at)}${
      a.confidence === "low" ? ` · <span class="conf-badge low">low confidence</span>` : ""}</span></span></button>`;
}

function renderAlerts(s, recent) {
  tl.active = s.alerts;
  $("alerts").innerHTML = s.alerts.length ? s.alerts.map(alertChip).join("")
    : `<p class="chip-ok">${status("good", "No active alerts")}</p>`;
  const open = (s.watching || []).filter((o) => o.status === "open");
  $("watching").innerHTML = open.length
    ? `<span class="muted">Watching</span><ul>${open.map((o) => `<li title="${o.seen} of ${o.seen_min} min seen so far">${
      esc(o.user)} · ${esc(o.activity.toLowerCase())} ${clockTime(o.start)}–${clockTime(o.end)}, until ${clockTime(o.deadline)}</li>`).join("")}</ul>`
    : "";
  recent = recent || [];
  $("recent-summary").textContent = `Recently resolved (${recent.length})`;
  $("recent").innerHTML = recent.length ? recent.map((a) => `<li><strong>${esc(a.label || a.title)}</strong> · ${esc(a.resolution || a.status)}
    · ${time(a.resolved_at)}</li>`).join("") : `<li class="muted">none since the backend started</li>`;
}
$("alerts").addEventListener("click", (e) => {
  const c = e.target.closest("[data-alert]");
  if (c) showAlert(c.dataset.alert);
});

// ---- the alert history (GET /api/alerts/history; refetched when the WebSocket says alerts changed) ----

const alertHistory = { alerts: [], version: null, timer: null };
const HOME = "home";                 // the filter value for alerts about the home (no resident)

// "breakfast not confirmed · low confidence": how one alert reads in a day's card or a tooltip
function alertLine(a) {
  return `${a.label} · ${a.confidence} confidence`;
}
function alertsLine(alerts) {
  return alerts.length ? `${alerts.length} ${alerts.length === 1 ? "alert" : "alerts"}: ${alerts.map(alertLine).join("; ")}` : "";
}

function renderHistory() {
  const sel = $("history-user"), want = sel.value;
  const users = [...new Set(alertHistory.alerts.map((a) => a.user || HOME))].sort();
  sel.innerHTML = `<option value="">all</option>` + users.map((u) => `<option value="${esc(u)}"${u === want ? " selected" : ""}>${
    esc(u === HOME ? "the home (data)" : u)}</option>`).join("");
  const shown = alertHistory.alerts.filter((a) => !sel.value || (a.user || HOME) === sel.value);
  const open = alertHistory.alerts.filter((a) => a.status === "active").length;
  $("history-sum").textContent = `${alertHistory.alerts.length} ${alertHistory.alerts.length === 1 ? "alert" : "alerts"} on the stored days${
    open ? ` · ${open} still open` : ""}`;
  if (!shown.length) {
    $("history").innerHTML = `<p class="small muted">${alertHistory.alerts.length ? "No alert for this resident." :
      "No alert on the stored days."}</p>`;
    return;
  }
  $("history").innerHTML = `<table class="history"><thead><tr><th scope="col">Day</th><th scope="col">Resident</th>
    <th scope="col">Alert</th><th scope="col">Confidence</th><th scope="col">Outcome</th></tr></thead><tbody>${
    shown.map((a) => `<tr class="${a.status === "active" ? "open" : ""}">
      <td><a href="#day=${esc(a.date)}" data-day="${esc(a.date)}">${esc(dateLabel(a.date))}</a><span class="sub">${a.activity ? "window from" : "since"} ${
        clockTime(a.since || a.raised_at)}</span></td>
      <td>${esc(a.user || "the home")}</td>
      <td title="${esc(a.text)}">${esc(a.label)}</td>
      <td><span class="conf-badge${a.confidence === "low" ? " low" : ""}">${esc(a.confidence)}</span>${
        a.reasons.length ? `<span class="sub">${esc(a.reasons.join("; "))}</span>` : ""}</td>
      <td>${a.status === "active" ? status("warning", a.outcome) : esc(a.outcome)}${a.resolved_at && a.status !== "active" && !a.outcome.startsWith("closed by a jump")
        ? `<span class="sub">${time(a.resolved_at)}</span>` : ""}</td></tr>`).join("")}</tbody></table>`;
}

function loadHistory() {
  fetch("/api/alerts/history").then((r) => r.json()).then((b) => { alertHistory.alerts = b.alerts; renderHistory(); }).catch(() => {});
}

// an alert was raised, resolved or closed: the history and the days' cards change
function alertsChanged(version) {
  if (version == null || version === alertHistory.version) return;
  const first = alertHistory.version === null;
  alertHistory.version = version;
  if (first) return;                 // the page loads both on its own at start
  clearTimeout(alertHistory.timer);
  alertHistory.timer = setTimeout(() => { loadHistory(); loadDaily(); }, 500);
}
// #history in the address opens the alert history (e.g. #day=2022-06-14&history for a visit's review)
if (/(^#|&)history\b/.test(location.hash)) $("history-box").open = true;
$("history-user").addEventListener("change", renderHistory);
$("history").addEventListener("click", (e) => {
  const day = e.target.closest("a[data-day]");
  if (!day) return;
  e.preventDefault();
  selectDay(day.dataset.day, true);
  $("today-h").scrollIntoView({ behavior: "smooth" });
});

// ---- daily care metrics (GET /api/metrics; refetched when the WebSocket says a stored day changed) ----

// #day=YYYY-MM-DD in the address opens Daily care on that day (a link for a demo or a review)
const hashDay = (location.hash.match(/day=(\d{4}-\d{2}-\d{2})/) || [])[1] || null;
// selected: the picked day; picked: the user chose it (else it follows the live day); liveDate: the
// local date of the simulated now
const daily = { days: [], live: [], selected: hashDay, picked: !!hashDay, liveDate: null, version: -1, timer: null };
const fmtDate = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" });
const dateLabel = (d) => fmtDate.format(new Date(`${d}T00:00:00Z`));
const METRICS = [
  ["sleep", "Sleep (night)"], ["night_bathroom_visits", "Night bathroom visits"], ["meals", "Meals"],
  ["medication", "Medication"], ["time_out_of_home", "Time out of home"], ["steps", "Steps"],
  ["heart_rate", "Heart rate"],
];

function minutesText(m) {
  if (m == null) return "–";
  const h = Math.floor(m / 60), r = Math.round(m % 60);
  return h ? (r ? `${h} h ${r} min` : `${h} h`) : `${r} min`;
}

function metricValue(key, m) {
  if (m.value == null) return { main: "not computable", sub: "" };
  const times = (m.times || []).join(", ");
  switch (key) {
    case "sleep": {
      const h = Math.floor(m.value), min = Math.round((m.value - h) * 60);
      return { main: `${h} h ${String(min).padStart(2, "0")} min`, sub: `${m.onset} → ${m.wake}` };
    }
    // counts: the backend's headline ("2 meals", "no dose seen"), never a bare or "at least" 0
    case "night_bathroom_visits":
    case "meals":
    case "medication": return { main: m.headline ?? String(m.value), sub: times };
    case "time_out_of_home": return { main: minutesText(m.value),
      sub: `${minutesText(m.observed_min)} BLE away · ${minutesText(m.estimated_min)} likely out · model OUT HOME ${minutesText(m.cross_check.value)}` };
    case "steps": return { main: m.value.toLocaleString("en-GB"), sub: "" };
    case "heart_rate": return { main: `${Math.round(m.value)} bpm`, sub: `min ${Math.round(m.min)} · max ${Math.round(m.max)}` };
    default: return { main: String(m.value), sub: "" };
  }
}

function provBadges(m) {
  return m.provenance === "mixed" ? `${prov("observed")} ${prov("estimated")}` : prov(m.provenance);
}

function routineChips(m) {
  return (m.routines || []).map((r) => `<span class="chip ${r.status === "not confirmed" ? "raised" : ""}"
    title="${esc(r.routine_id)}${r.reasons.length ? ": " + esc(r.reasons.join("; ")) : ""}">usual window: ${esc(r.text ?? r.status)}${
    r.confidence === "low" ? " (low confidence)" : ""}</span>`).join("");
}

function metricRow(key, label, m) {
  const v = metricValue(key, m);
  const share = m.unobserved_share ?? 1, pct = shareText(share);
  // the value already says "not computable": the note gives only the why
  const note = [m.value == null && m.note ? m.note.replace(/^not computable: /, "") : m.note, v.sub].filter(Boolean);
  return `<tr><th scope="row">${esc(label)}</th>
    <td class="v${m.value == null ? " none" : ""}">${esc(v.main)}${note.length
      ? `<span class="sub">${note.map(esc).join(" · ")}</span>` : ""}${routineChips(m)}</td>
    <td>${provBadges(m)}<span class="sub">${esc(m.source)}</span></td>
    <td><span class="unobs" title="${pct} of the span unobserved for this source"><span class="bar" aria-hidden="true"><span
      style="width:${share > 0 ? Math.max(share * 100, 2) : 0}%"></span></span>${pct}</span></td></tr>`;
}

function shortHistory(row) {
  const s = row.short_history;
  if (!s || !s.read_minutes) return "";
  const night = s.read_minutes - s.minutes;
  return `<span title="The model's inputs look back ${s.lookback_min} min; until then after a run starts its estimates are less sure. From the twin's run start, not from the model's warnings.">${
    s.minutes ? `${minutesText(s.minutes)} of the day` : ""}${s.minutes && night ? " and " : ""}${
    night ? `${minutesText(night)} of the night before` : ""} in the model's short history (run start + ${s.lookback_min} min, until ${s.until_local})</span>`;
}

function dailyCard(user, row, live) {
  if (!row) return `<article class="tile"><h3><span>${esc(user)}</span></h3><p class="small muted">Nothing recorded for this day.</p></article>`;
  const cov = row.coverage;
  const older = live && live.run_id !== row.run_id;
  const liveNote = older
    ? `the current recording has ${Math.round(live.coverage * 100)}% of this day so far; showing an earlier one that recorded more` : "";
  // run numbers are for debugging, not for the carer: tooltip only
  const runTip = `run ${row.run_id}${older ? ` (current run ${live.run_id})` : ""}`;
  const meta = [liveNote, shortHistory(row)].filter(Boolean).join(" · ");
  const alerts = [...(row.alerts || [])].reverse();          // in the day's order
  const alertNote = alerts.length ? `<p class="day-alerts" title="${esc(alerts.map((a) => `${a.label}: ${a.outcome}`).join("; "))}">${
    status("warning", alertsLine(alerts))}</p>` : "";
  return `<article class="tile">
    <h3><span>${esc(user)}</span><span class="small" title="${esc(runTip)}">${cov < 1 ? `recorded ${shareText(cov)} of the day` : "whole day recorded"}</span></h3>
    ${meta ? `<p class="day-meta">${meta}</p>` : ""}${alertNote}
    <table class="metrics"><colgroup><col class="k"><col class="v"><col class="s"><col class="u"></colgroup><thead><tr><th scope="col">Metric</th><th scope="col">Value</th><th scope="col">Source</th>
      <th scope="col">Unobserved</th></tr></thead>
    <tbody>${METRICS.map(([k, label]) => row.metrics[k] ? metricRow(k, label, row.metrics[k]) : "").join("")}</tbody></table>
  </article>`;
}

// the days to pick from: every stored day and the live one
function pickableDates() {
  const ds = new Set(daily.days.map((d) => d.date));
  if (daily.liveDate) ds.add(daily.liveDate);
  return [...ds].sort();
}

// pick a day for the timeline and the daily panel; picked = by the user (it stops following the live day)
function selectDay(d, picked) {
  if (picked !== undefined) daily.picked = picked && d !== daily.liveDate;
  const changed = d !== daily.selected;
  daily.selected = d;
  renderDaily();
  if (changed) { tl.selected = null; $("alert-detail").hidden = true; }
  loadDay(d, changed);
}

function renderPicker(dates) {
  $("day-select").innerHTML = dates.map((d) => {
    const rows = daily.days.filter((r) => r.date === d);
    const cov = rows.length ? Math.min(...rows.map((r) => r.coverage)) : null;
    const tag = d === daily.liveDate ? " (today)" : cov != null && cov < 0.9 ? ` (${Math.round(cov * 100)}%)` : "";
    return `<option value="${d}"${d === daily.selected ? " selected" : ""}>${dateLabel(d)}${tag}</option>`;
  }).join("");
  const i = dates.indexOf(daily.selected);
  $("day-prev").disabled = i <= 0;
  $("day-next").disabled = i >= dates.length - 1;
  const isLive = daily.selected && daily.selected === daily.liveDate;
  $("day-live").disabled = !daily.liveDate || isLive;
  $("today-word").textContent = isLive ? "Today" : "Day";
  $("today-date").textContent = daily.selected ? dateLabel(daily.selected) : "";
}

// "user1: 7 h 12 min sleep, 2 meals · user2: …": the daily panel's header line
function dailySummary(users) {
  const parts = users.map((u) => {
    const row = daily.days.find((r) => r.user === u && r.date === daily.selected);
    if (!row) return `${u}: nothing recorded`;
    const m = row.metrics;
    const sleep = m.sleep && m.sleep.value != null ? `${metricValue("sleep", m.sleep).main} sleep` : "sleep not computable";
    const meals = m.meals ? (m.meals.headline || "meals not computable") : null;
    const n = (row.alerts || []).length;
    return `${u}: ${[sleep, meals, n ? `${n} ${n === 1 ? "alert" : "alerts"}` : null].filter(Boolean).join(", ")}`;
  });
  return `${dateLabel(daily.selected)} · ${parts.join(" · ")}`;
}

function renderDaily() {
  const dates = pickableDates();
  if (!dates.length) {
    $("daily").innerHTML = `<p class="small muted">No day recorded yet. Days appear as the replay plays; <code>docker compose run --rm prefill</code> records all of them.</p>`;
    $("day-select").innerHTML = "";
    $("daily-sum").textContent = "no day recorded yet";
    return;
  }
  if (!daily.selected || !dates.includes(daily.selected)) {
    const full = daily.days.filter((r) => r.coverage >= 0.9).map((r) => r.date);
    daily.selected = daily.liveDate || (full.length ? full : dates).at(-1);
    loadDay(daily.selected, true);
  }
  renderPicker(dates);
  const users = [...new Set(daily.days.map((r) => r.user))].sort();
  $("daily").innerHTML = users.map((u) => dailyCard(u, daily.days.find((r) => r.user === u && r.date === daily.selected),
    daily.live.find((r) => r.user === u && r.date === daily.selected))).join("");
  $("daily-sum").textContent = dailySummary(users);
  const stored = [...new Set(daily.days.map((d) => d.date))].sort();
  $("trends-sum").textContent = stored.length
    ? `${stored.length} stored ${stored.length === 1 ? "day" : "days"}, ${dateLabel(stored[0])} – ${dateLabel(stored.at(-1))}`
    : "no day stored yet";
}

function loadDaily() {
  fetch("/api/metrics").then((r) => r.json()).then((b) => {
    daily.days = b.days; daily.live = b.live; renderDaily();
    if (typeof renderTrends === "function") renderTrends(daily.days);
    if (typeof loadValidation === "function") loadValidation(daily.days);
  }).catch(() => {});
}

function metricsChanged(version) {
  if (version === daily.version) return;
  daily.version = version;
  clearTimeout(daily.timer);
  daily.timer = setTimeout(loadDaily, 500);
}

function stepDay(delta) {
  const dates = pickableDates();
  const i = dates.indexOf(daily.selected) + delta;
  if (i >= 0 && i < dates.length) selectDay(dates[i], true);
}
$("day-prev").addEventListener("click", () => stepDay(-1));
$("day-next").addEventListener("click", () => stepDay(1));
$("day-select").addEventListener("change", (e) => selectDay(e.target.value, true));
$("day-live").addEventListener("click", () => selectDay(daily.liveDate, false));

// the live day moved on (or became known): follow it unless the user picked another day
function liveDateIs(d) {
  if (!d || d === daily.liveDate) return;
  daily.liveDate = d;
  if (!daily.picked) selectDay(d);
  else renderPicker(pickableDates());
}

// "user1 watch tv · living room; user2 likely out": the Now panel's header line
function nowSummary(residents) {
  return residents.map((r) => {
    const e = r.estimate;
    const act = e && e.provenance === "estimated" ? e.activity.toLowerCase() : "activity not sure";
    return `${r.user}: ${act} · ${r.location_label.split(" · ")[0]}`;
  }).join("   ");
}

function render(s, recent) {
  $("sim-time").textContent = s.now ? time(s.now) : "waiting for the replay";
  const c = s.clock || {};
  $("replay").textContent = s.run_id
    ? `day ${c.day ?? "?"} · ${c.speed ?? "?"}× · run ${s.run_id}${c.paused ? " · paused" : ""}`
    : "–";
  renderAlerts(s, recent);
  $("residents").innerHTML = s.residents.map(residentTile).join("");
  $("now-sum").textContent = s.residents.length ? nowSummary(s.residents) : "waiting for the replay";
  renderHealth(s.health, s.residents);
  if (s.now) liveDateIs(localDate(s.now));
  timelineTick(s);
}

function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => { $("conn").innerHTML = `<span class="dot"></span>live`; };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "state") {
      render(msg.state, msg.recent_alerts);
      metricsChanged(msg.metrics_changes);
      alertsChanged(msg.alerts_changes);
    }
  };
  ws.onclose = () => {
    $("conn").innerHTML = `<span class="dot off"></span>reconnecting`;
    setTimeout(connect, 2000);
  };
}

if (hashDay) loadDay(hashDay, true);
fetch("/api/state").then((r) => r.json()).then((s) => render(s, [])).catch(() => {});
loadDaily();
loadHistory();
connect();
