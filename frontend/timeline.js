// The "Today" timeline: per resident one band of the selected local day (GET /api/day), drawn from
// the model's per-minute estimates. Loaded before app.js, whose helpers (esc, clockTime, time,
// minutesText, SEV, selectDay) it calls at render time.
//
//   activity lane  one colour per activity group; faded = the model unsure (its best guess);
//                  grey hatched = no estimate (not recorded, a house gap, the model's "no data")
//   out of home    solid slate = BLE away (observed), striped lighter slate = the hall rule's likely out (estimated),
//                  hatched = location unobserved, empty = at home
//   markers        the day's alerts at the time they were raised; click for the details. An alert
//                  raised after midnight (a late-evening dose) sits at the right edge, marked +1 d
//   now            a line at the simulated time on the live day; nothing is drawn after it
//
// Colours (style.css): seven hues and two neutrals (out home slate, other grey), validated on all
// pairs for normal and colour-blind vision, since any two groups can be neighbours; medication is
// the strongest mark. The out-of-home lane is one hue: solid observed, striped lighter estimated.
// Identity never rests on colour alone: the legend, and the hover readout names every minute.
"use strict";

const GROUPS = [["SLEEP", "sleep"], ["FOOD", "food"], ["HYGIENE", "hygiene"], ["HOUSEWORK", "housework"],
  ["MEDICATION", "medication"], ["LEISURE", "leisure"], ["WORK", "work"], ["OUT HOME", "out home"], ["OTHER", "other"]];
const groupClass = (g) => `g-${String(g || "OTHER").toLowerCase().replace(/\s+/g, "-")}`;
const fmtHour = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Madrid", hour: "2-digit", hourCycle: "h23" });
const fmtLocalDate = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Madrid", year: "numeric", month: "2-digit", day: "2-digit" });
// listeners are set up while this file loads, before app.js defines $
const byId = (id) => document.getElementById(id);
const localDate = (iso) => fmtLocalDate.format(new Date(iso));

const tl = { body: null, date: null, want: null, lastFetch: 0, inflight: false, selected: null, active: [] };

const actName = (a) => String(a || "").toLowerCase();
const pct = (min, n) => `${(Math.max(0, Math.min(min, n)) / n) * 100}%`;

function loadDay(date, force) {
  if (!date) return;
  tl.want = date;
  if (!force && tl.date === date && Date.now() - tl.lastFetch < 4000) return;
  if (tl.inflight) return;
  tl.inflight = true;
  tl.lastFetch = Date.now();
  fetch(`/api/day?date=${encodeURIComponent(date)}`).then((r) => r.json()).then((b) => {
    tl.inflight = false;
    if (b.date !== tl.want) { loadDay(tl.want, true); return; }   // the day changed while loading
    tl.body = b; tl.date = b.date;
    renderTimeline();
  }).catch(() => { tl.inflight = false; });
}

// the live day: refetch now and then while the replay plays, move the "now" line every push
function timelineTick(s) {
  const b = tl.body;
  if (!b || !b.live || !s.now || localDate(s.now) !== b.date) return;
  b.now = s.now;
  const n = dayMinutes(b), at = (Date.parse(s.now) - Date.parse(b.start)) / 60000;
  document.querySelectorAll(".tl-now").forEach((el) => { el.style.left = pct(at, n); });
  const lab = document.querySelector(".tl-now-label");
  if (lab) { lab.style.left = pct(at, n); lab.textContent = `now ${clockTime(s.now)}`; }
  document.querySelectorAll(".tl-axis .tick").forEach((t) => { t.hidden = nearNow(Number(t.dataset.min), at); });
  loadDay(b.date);
}

const dayMinutes = (b) => Math.round((Date.parse(b.end) - Date.parse(b.start)) / 60000);
const offset = (b, iso) => (Date.parse(iso) - Date.parse(b.start)) / 60000;
const clockAt = (b, min) => clockTime(new Date(Date.parse(b.start) + min * 60000).toISOString());

// a tick the "now" label would cover is hidden while the label is near it
const nearNow = (k, nowAt) => nowAt != null && Math.abs(k - nowAt) < 80;

function axis(b, n) {
  const ticks = [];
  const nowAt = b.live && b.now ? offset(b, b.now) : null;
  for (let k = 0; k <= n; k += 60) {
    const h = Number(fmtHour.format(new Date(Date.parse(b.start) + k * 60000)));
    if (h % 3) continue;
    const label = k === n ? "24:00" : `${String(h).padStart(2, "0")}:00`;
    ticks.push(`<span class="tick${k === 0 ? " first" : k === n ? " last" : ""}" data-min="${k}"${nearNow(k, nowAt) ? " hidden" : ""}
      style="left:${pct(k, n)}">${label}</span>`);
  }
  const now = b.live && b.now ? `<span class="tl-now-label" style="left:${pct(offset(b, b.now), n)}">now ${clockTime(b.now)}</span>` : "";
  return `<div class="tl-row tl-axis-row"><div class="tl-label"><span class="lane-name">Madrid time</span></div>
    <div class="tl-axis">${ticks.join("")}${now}</div></div>`;
}

function gridLines(b, n) {
  const out = [];
  for (let k = 60; k < n; k += 60) {
    const h = Number(fmtHour.format(new Date(Date.parse(b.start) + k * 60000)));
    out.push(`<i class="tl-hr${h % 3 ? "" : " major"}" style="left:${pct(k, n)}"></i>`);
  }
  return out.join("");
}

function marker(b, n, a) {
  const at = offset(b, a.raised_at);
  const late = at >= n;
  const [icon] = SEV[a.severity] || ["•"];
  const label = `${a.user ? `${a.user}: ` : ""}${a.label || a.title}, raised ${late ? `${clockTime(a.raised_at)} the next day` : clockTime(a.raised_at)}${
    a.confidence === "low" ? ", low confidence" : ""}`;
  return `<button type="button" class="tl-marker ${esc(a.severity)}${late ? " late" : ""}${a.id === tl.selected ? " on" : ""}"
    style="left:${pct(late ? n : at, n)}" data-alert="${esc(a.id)}" aria-label="${esc(label)}" title="${esc(label)}">
    <span aria-hidden="true">${icon}</span>${late ? `<span class="late-tag" aria-hidden="true">+1 d</span>` : ""}</button>`;
}

function windowBox(b, n, a) {
  if (!a || !a.since || a.id !== tl.selected) return "";
  const from = offset(b, a.since), to = a.deadline ? offset(b, a.deadline) : from + 1;
  if (to <= 0 || from >= n) return "";
  return `<i class="tl-window" style="left:${pct(from, n)};width:${pct(Math.min(to, n) - Math.max(from, 0), n)}"></i>`;
}

function laneLabel(r) {
  const s = r.summary;
  return `${r.user}, activity: the model sure for ${minutesText(s.sure)}, unsure for ${minutesText(s.unsure)}, no estimate for ${
    minutesText(s.no_estimate)}.`;
}
function outLabel(r) {
  const s = r.summary;
  return `${r.user}, out of home: ${minutesText(s.out_observed)} BLE away, ${minutesText(s.out_estimated)} likely out, location unobserved for ${
    minutesText(s.location_unobserved)}.`;
}

function residentRow(b, n, r, alerts) {
  const act = r.activity.map((g) => `<i class="seg ${g.kind}${g.kind === "none" ? "" : " " + groupClass(g.group)}"
    style="left:${pct(g.from, n)};width:${pct(g.to - g.from, n)}"></i>`).join("");
  const loc = r.location.filter((g) => g.kind !== "in").map((g) => `<i class="seg ${g.kind}"
    style="left:${pct(g.from, n)};width:${pct(g.to - g.from, n)}"></i>`).join("");
  const sel = alerts.find((a) => a.id === tl.selected);
  const now = b.live && b.now ? `<i class="tl-now" style="left:${pct(offset(b, b.now), n)}"></i>` : "";
  // on the live day the current run may have started today (a seek, a restart): say so on the empty part
  const started = r.source === "live" && b.run_start && localDate(b.run_start) === b.date ? offset(b, b.run_start) : null;
  const runNote = started != null ? `this recording started at ${clockTime(b.run_start)}` : r.run_id ? `run ${r.run_id}` : "nothing recorded";
  const startNote = started != null && started / n > 0.28
    ? `<span class="tl-unrec" style="width:${pct(started, n)}"><span>not recorded: this run started at ${clockTime(b.run_start)}</span></span>` : "";
  return `<div class="tl-row tl-res">
    <div class="tl-label"><strong title="${esc(runNote)}">${esc(r.user)}</strong><span class="lane-name">activity</span><span class="lane-name">out of home</span></div>
    <div class="tl-track" data-user="${esc(r.user)}">${gridLines(b, n)}
      <div class="tl-markers">${alerts.map((a) => marker(b, n, a)).join("")}</div>
      <div class="tl-lane act" role="img" aria-label="${esc(laneLabel(r))}">${act}${startNote}${windowBox(b, n, sel)}</div>
      <div class="tl-lane loc" role="img" aria-label="${esc(outLabel(r))}">${loc}</div>
      ${now}<i class="tl-cursor" hidden></i>
    </div></div>`;
}

function homeRow(b, n, alerts) {
  return `<div class="tl-row tl-home"><div class="tl-label"><strong>the home</strong></div>
    <div class="tl-track home">${gridLines(b, n)}<div class="tl-markers">${alerts.map((a) => marker(b, n, a)).join("")}</div></div></div>`;
}

function renderTimeline() {
  const b = tl.body;
  if (!b) return;
  const n = dayMinutes(b);
  if (!b.residents.length) {
    $("timeline").innerHTML = `<p class="small muted">Nothing recorded for this day.</p>`;
    return;
  }
  const home = b.alerts.filter((a) => !a.user);
  $("timeline").innerHTML = axis(b, n) + (home.length ? homeRow(b, n, home) : "") +
    b.residents.map((r) => residentRow(b, n, r, b.alerts.filter((a) => a.user === r.user))).join("");
  renderLegend();
  renderAlertDetail();
}

function renderLegend() {
  if ($("tl-legend").childElementCount) return;
  $("tl-legend").innerHTML = `<span class="lg-group">${GROUPS.map(([g, name]) =>
    `<span class="key"><i class="sw ${groupClass(g)}"></i>${esc(name)}</span>`).join("")}</span>
    <span class="lg-group"><span class="key"><i class="sw g-sleep low"></i>faded: model unsure</span>
    <span class="key"><i class="sw none"></i>no data</span></span>
    <span class="lg-group"><span class="lg-h">out of home</span><span class="key"><i class="sw out_observed"></i>BLE away</span>
    <span class="key"><i class="sw out_estimated"></i>likely out (hall rule)</span></span>
    <span class="lg-group"><span class="key"><i class="sw-marker" aria-hidden="true">▲</i>alert, at the time it was raised</span>
    <span class="key"><i class="sw-now"></i>now</span></span>`;
}

// ---- hover: what the twin knew at that minute ----

function segAt(segs, m) {
  return segs.find((g) => g.from <= m && m < g.to);
}

function activityText(g, b) {
  if (!g) return "not yet";
  const span = `${clockAt(b, g.from)}–${clockAt(b, g.to)}`;
  const conf = g.confidence != null ? ` ${Math.round(g.confidence * 100)}%` : "";
  if (g.kind === "ok") return `<strong>${esc(actName(g.activity))}</strong> <span class="muted">(${esc(actName(g.group))}) · model sure${conf} · ${span}</span>`;
  if (g.kind === "low") return `unsure · best guess <strong>${esc(actName(g.activity))}</strong> <span class="muted">·${conf} · ${span}</span>`;
  return `<strong>no data</strong> <span class="muted">· ${esc(g.why)} · ${span}</span>`;
}

const LOC_TEXT = { out_observed: "out of home · BLE away (observed)", out_estimated: "likely out · hall rule (estimated)",
  in: "at home (BLE)" };
function locationText(g, b) {
  if (!g) return "";
  const span = `${clockAt(b, g.from)}–${clockAt(b, g.to)}`;
  return `${esc(LOC_TEXT[g.kind] || `location unobserved · ${g.why}`)} <span class="muted">· ${span}</span>`;
}

function onHover(e) {
  const track = e.target.closest(".tl-track[data-user]");
  const tip = $("tl-tip");
  document.querySelectorAll(".tl-cursor").forEach((c) => { c.hidden = true; });
  if (!track || !tl.body || e.target.closest(".tl-marker")) { tip.hidden = true; return; }
  const b = tl.body, n = dayMinutes(b);
  const r = b.residents.find((x) => x.user === track.dataset.user);
  const box = track.getBoundingClientRect();
  const m = Math.floor(((e.clientX - box.left) / box.width) * n);
  if (!r || m < 0 || m >= n) { tip.hidden = true; return; }
  const cur = track.querySelector(".tl-cursor");
  cur.hidden = false;
  cur.style.left = pct(m, n);
  const future = m >= r.shown_minutes;
  tip.innerHTML = `<div class="tip-h">${esc(r.user)} · ${clockAt(b, m)}</div>${future ? `<div class="muted">not yet</div>`
    : `<div>${activityText(segAt(r.activity, m), b)}</div><div>${locationText(segAt(r.location, m), b)}</div>`}`;
  tip.hidden = false;
  const x = Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
  tip.style.left = `${x}px`;
  tip.style.top = `${e.clientY + 16}px`;
}
byId("timeline").addEventListener("mousemove", onHover);
byId("timeline").addEventListener("mouseleave", () => {
  byId("tl-tip").hidden = true;
  document.querySelectorAll(".tl-cursor").forEach((c) => { c.hidden = true; });
});

// ---- the details of one alert (a marker or an active chip) ----

function findAlert(id) {
  return (tl.body && tl.body.alerts.find((a) => a.id === id)) || tl.active.find((a) => a.id === id) || null;
}

function showAlert(id) {
  tl.selected = tl.selected === id ? null : id;
  renderTimeline();
  if (tl.selected) $("alert-detail").scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function renderAlertDetail() {
  const box = $("alert-detail");
  const a = tl.selected && findAlert(tl.selected);
  if (!a) { box.hidden = true; box.innerHTML = ""; return; }
  const [icon, word] = SEV[a.severity] || ["•", a.severity];
  const live = tl.active.find((x) => x.id === a.id);
  const outcome = a.outcome || (a.status === "active" ? "still open" : a.status);
  const day = localDate(a.since || a.raised_at);
  const onShown = tl.body && tl.body.date === day;
  const rows = [
    ["Raised", time(a.raised_at)],
    a.since ? [a.activity ? "Window" : "Since", `${time(a.since)}${a.deadline ? ` · checked until ${clockTime(a.deadline)}` : ""}`] : null,
    ["Confidence", `${a.confidence}${a.reasons && a.reasons.length ? ` · ${a.reasons.join("; ")}` : ""}`],
    ["Outcome", live ? "still open" : outcome],
  ].filter(Boolean);
  box.innerHTML = `<div class="ad-head"><span class="sev ${esc(a.severity)}"><i class="icon" aria-hidden="true">${icon}</i>${
    esc(a.level === "notice" ? "notice" : word)}</span>
    <strong>${esc(a.user ? `${a.user} · ` : "")}${esc(a.label || a.title)}</strong>
    ${onShown ? "" : `<button type="button" class="link" data-goto="${esc(day)}">show on the timeline</button>`}
    <button type="button" class="close" aria-label="Close the details">×</button></div>
    <p>${esc(a.text)}</p>
    <dl>${rows.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`;
  box.hidden = false;
}

byId("timeline").addEventListener("click", (e) => {
  const m = e.target.closest(".tl-marker");
  if (m) showAlert(m.dataset.alert);
});
byId("alert-detail").addEventListener("click", (e) => {
  if (e.target.closest(".close")) { tl.selected = null; renderTimeline(); return; }
  const go = e.target.closest("[data-goto]");
  if (go) selectDay(go.dataset.goto, true);
});
