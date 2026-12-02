// SVG charts drawn at the width they are shown at: one resident's day (activity, room, heart rate, steps),
// a row of daily bars with the usual value, and a routine's window. Thin marks, 2 px lines, a hairline grid,
// tooltips on hover, and every chart has a list or table beside it for keyboards and screen readers.

import { clock, esc, num, showTip, hideTip, onWidth } from "./core.js";
import { activityName, groupClass, roomName, ROOMS, GROUPS } from "./words.js";

const grown = new Set();   // charts grow once per session (rules 9.1)
const growOnce = (key) => { if (grown.has(key)) return ""; grown.add(key); return " chart-grow"; };

/** draw `fn(width)` into el now and whenever its width changes */
export function mount(el, fn) {
  const stop = onWidth(el, (w) => { el.innerHTML = fn(w); });
  el.__stop?.();
  el.__stop = stop;
}

// ---------------------------------------------------------------- one resident's day
const LANE = { act: 24, rooms: 7 * 14, hr: 64, steps: 34 };
const DAY_L = 100;   // the label column: lane names on the left, heart rate ticks right-aligned beside the plot
const GAP = 16;

function hourlySteps(steps) {
  const out = new Array(24).fill(0);
  let prev = 0;
  for (const [i, c] of steps || []) {
    const d = c >= prev ? c - prev : c;
    out[Math.min(23, Math.floor(i / 60))] += d;
    prev = c;
  }
  return out;
}

/** the activity, room, heart rate and step count of one local day (minutes 0 to 1440) */
export function dayChart(el, res, { nowMin = null } = {}) {
  const shown = res.shown_minutes ?? res.minutes ?? 1440;
  const perHour = hourlySteps(res.steps);
  const bpmVals = (res.bpm || []).filter((v) => v != null);
  const lo = bpmVals.length ? Math.min(40, Math.floor(Math.min(...bpmVals) / 10) * 10) : 40;
  const hi = bpmVals.length ? Math.max(100, Math.ceil(Math.max(...bpmVals) / 10) * 10) : 100;
  const stepMax = Math.max(100, ...perHour);
  const at = (arr, m) => arr.find((s) => s.from <= m && m < s.to);

  mount(el, (W) => {
    const L = DAY_L, R = 6, PW = W - L - R;
    const x = (m) => L + (m / 1440) * PW;
    let y = 0;
    const out = [];
    const tops = {};
    const label = (text, top, h) => out.push(`<text class="lane-label" x="0" y="${top + h / 2 + 4}">${esc(text)}</text>`);

    // activity
    tops.act = y;
    label("Activity", y, LANE.act);
    out.push(`<rect class="lane-bg" x="${L}" y="${y}" width="${x(shown) - L}" height="${LANE.act}" rx="3"/>`);
    for (const s of res.activity || []) {
      out.push(`<rect class="${groupClass(s.group)}${s.kind === "low" ? " g-unsure" : ""}" x="${x(s.from)}" y="${y}" width="${Math.max(0.6, x(s.to) - x(s.from))}" height="${LANE.act}"/>`);
    }
    y += LANE.act + GAP;

    // rooms: one row per room, a 3 px line where they were
    tops.rooms = y;
    const rowH = LANE.rooms / ROOMS.length;
    const rowY = Object.fromEntries(ROOMS.map(([k], i) => [k, y + i * rowH + rowH / 2]));
    ROOMS.forEach(([k, n]) => {
      out.push(`<text x="0" y="${rowY[k] + 4}">${esc(n)}</text>`);
      out.push(`<line class="grid-line" x1="${L}" x2="${L + PW}" y1="${rowY[k]}" y2="${rowY[k]}" opacity="0.6"/>`);
    });
    let prev = null;
    const path = [];
    for (const s of res.rooms || []) {
      if (s.room == null || rowY[s.room] == null) { prev = null; continue; }
      const yy = rowY[s.room];
      if (prev && prev.to === s.from) path.push(`L${x(s.from).toFixed(1)},${yy}`);
      else path.push(`M${x(s.from).toFixed(1)},${yy}`);
      path.push(`L${x(s.to).toFixed(1)},${yy}`);
      prev = s;
    }
    out.push(`<path class="series" d="${path.join("")}" stroke-width="2"/>`);
    y += LANE.rooms + GAP;

    // heart rate
    tops.hr = y;
    label("Heart rate", y, LANE.hr);
    const yHr = (v) => y + LANE.hr - ((v - lo) / (hi - lo)) * LANE.hr;
    for (const t of [lo, (lo + hi) / 2, hi]) {
      out.push(`<line class="grid-line" x1="${L}" x2="${L + PW}" y1="${yHr(t)}" y2="${yHr(t)}"/>`);
      out.push(`<text x="${L - 6}" y="${yHr(t) + 4}" text-anchor="end">${Math.round(t)}</text>`);
    }
    const hp = [];
    let pen = false;
    (res.bpm || []).forEach((v, i) => {
      if (v == null) { pen = false; return; }
      hp.push(`${pen ? "L" : "M"}${x(i + 0.5).toFixed(1)},${yHr(v).toFixed(1)}`);
      pen = true;
    });
    out.push(`<path class="series" d="${hp.join("")}" stroke-width="1.5"/>`);
    y += LANE.hr + GAP;

    // steps per hour
    tops.steps = y;
    label("Steps", y, LANE.steps);
    const hw = PW / 24;
    perHour.forEach((v, h) => {
      if (!v) return;
      const bh = Math.max(2, (v / stepMax) * LANE.steps);
      out.push(`<rect class="bar${growOnce(`steps-${res.user}-${h}`)}" x="${(x(h * 60) + 1).toFixed(1)}" y="${(y + LANE.steps - bh).toFixed(1)}" width="${Math.max(1, hw - 2).toFixed(1)}" height="${bh.toFixed(1)}" rx="2"/>`);
    });
    out.push(`<line class="axis-line" x1="${L}" x2="${L + PW}" y1="${y + LANE.steps}" y2="${y + LANE.steps}"/>`);
    y += LANE.steps + 6;

    // time axis
    const every = PW < 230 ? 12 : PW < 300 ? 6 : PW < 560 ? 4 : 3;   // "00:00" is about 34 px wide; ticks never touch
    for (let h = 0; h <= 24; h += every) {
      const xx = x(h * 60);
      out.push(`<text x="${xx}" y="${y + 12}" text-anchor="${h === 0 ? "start" : h === 24 ? "end" : "middle"}">${String(h).padStart(2, "0")}:00</text>`);
    }
    const H = y + 18;
    if (nowMin != null) {
      out.push(`<line class="now-line" x1="${x(nowMin)}" x2="${x(nowMin)}" y1="-4" y2="${y}"/>`);
    }
    out.push(`<line class="cross" x1="0" x2="0" y1="0" y2="${y}" visibility="hidden"/>`);
    out.push(`<rect class="hit" x="${L}" y="0" width="${PW}" height="${y}"/>`);
    return `<svg viewBox="0 -6 ${W} ${H + 6}" width="${W}" height="${H + 6}" role="img" aria-label="${esc(summary(res))}">${out.join("")}</svg>`;
  });

  // hover: a crosshair and the minute in words
  el.onpointermove = (e) => {
    const svg = el.querySelector("svg");
    if (!svg) return;
    const r = svg.getBoundingClientRect();
    const L = DAY_L, PW = r.width - L - 6;
    const px = e.clientX - r.left;
    if (px < L || px > L + PW) { hideTip(); svg.querySelector(".cross").setAttribute("visibility", "hidden"); return; }
    const m = Math.min(1439, Math.max(0, Math.floor(((px - L) / PW) * 1440)));
    const cross = svg.querySelector(".cross");
    cross.setAttribute("x1", px); cross.setAttribute("x2", px); cross.setAttribute("visibility", m < shown ? "visible" : "hidden");
    if (m >= shown) { hideTip(); return; }
    const a = at(res.activity || [], m), rm = at(res.rooms || [], m), hr = res.bpm?.[m];
    const rows = [
      ["Activity", a ? `${activityName(a.activity)}${a.kind === "low" ? " (unsure)" : ""}` : "No estimate"],
      ["Room", rm?.room ? roomName(rm.room) : "Not placed"],
      ["Heart rate", hr != null ? `${Math.round(hr)} bpm` : "No reading"],
      ["Steps that hour", num(perHour[Math.floor(m / 60)])],
    ];
    showTip(`<strong>${clock(m)}</strong>${rows.map(([k, v]) => `<div class="tip-row"><span>${k}</span><span>${esc(v)}</span></div>`).join("")}`, e.clientX, e.clientY);
  };
  el.onpointerleave = () => { hideTip(); el.querySelector(".cross")?.setAttribute("visibility", "hidden"); };
}

function summary(res) {
  const long = (res.activity || []).filter((s) => s.to - s.from >= 30).slice(0, 8);
  return long.length ? `Day so far: ${long.map((s) => `${activityName(s.activity).toLowerCase()} ${clock(s.from)} to ${clock(s.to)}`).join(", ")}.` : "No activity estimated yet.";
}

/** the day's activities of at least `min` minutes, as rows for the list view */
export function episodes(res, min = 5) {
  const out = [];
  for (const s of res.activity || []) {
    const last = out[out.length - 1];
    if (last && last.activity === s.activity && last.to === s.from) { last.to = s.to; last.low = last.low && s.kind === "low"; continue; }
    out.push({ from: s.from, to: s.to, activity: s.activity, group: s.group, low: s.kind === "low" });
  }
  return out.filter((e) => e.to - e.from >= min);
}

export function legendHtml(withUnsure = true) {
  return `<div class="legend" aria-label="Activity colours">${GROUPS.map(([, n, c]) => `<span class="legend-item"><span class="swatch ${c}"></span>${esc(n)}</span>`).join("")}${withUnsure ? `<span class="legend-item"><span class="swatch g-other swatch--unsure"></span>Paler: the twin is unsure</span>` : ""}</div>`;
}

// ---------------------------------------------------------------- daily bars with the usual value
/** points: [{date, label, value, note}], the last one is drawn as the current period */
export function barsChart(el, points, { usual = null, fmt = (v) => String(v), key = "" } = {}) {
  const vals = points.map((p) => p.value).filter((v) => v != null);
  const max = Math.max(usual ?? 0, ...vals, 1) * 1.12;
  mount(el, (W) => {
    const H = 92, top = 4, n = points.length, bw = W / n;
    const yv = (v) => top + H - (v / max) * H;
    const out = [];
    points.forEach((p, i) => {
      const x0 = i * bw + 1, w = Math.max(2, bw - 2);
      if (p.value == null) {
        out.push(`<rect class="bar--muted" x="${x0.toFixed(1)}" y="${top + H - 3}" width="${w.toFixed(1)}" height="3" rx="1.5"/>`);
      } else {
        const h = Math.max(2, top + H - yv(p.value));
        out.push(`<path class="bar${i === n - 1 ? " bar--current" : ""}${growOnce(`${key}-${p.date}`)}" d="${roundedTop(x0, top + H - h, w, h, Math.min(4, w / 2))}"/>`);
      }
      out.push(`<rect class="hit" data-i="${i}" x="${(i * bw).toFixed(1)}" y="0" width="${bw.toFixed(1)}" height="${H + top}"/>`);
    });
    if (usual != null) out.push(`<line class="usual" x1="0" x2="${W}" y1="${yv(usual).toFixed(1)}" y2="${yv(usual).toFixed(1)}"/>`);
    out.push(`<line class="axis-line" x1="0" x2="${W}" y1="${top + H}" y2="${top + H}"/>`);
    out.push(`<text x="0" y="${top + H + 15}">${esc(points[0]?.label || "")}</text><text x="${W}" y="${top + H + 15}" text-anchor="end">${esc(points[n - 1]?.label || "")}</text>`);
    return `<svg viewBox="0 0 ${W} ${top + H + 20}" width="${W}" height="${top + H + 20}" aria-hidden="true">${out.join("")}</svg>`;
  });
  el.onpointermove = (e) => {
    const i = e.target?.dataset?.i;
    if (i == null) { hideTip(); return; }
    const p = points[i];
    showTip(`<strong>${esc(p.long || p.label)}</strong><div>${p.value == null ? esc(p.note || "Not computable") : esc(fmt(p.value))}</div>${usual != null ? `<div class="muted">Usual ${esc(fmt(usual))}</div>` : ""}`, e.clientX, e.clientY);
  };
  el.onpointerleave = hideTip;
}
function roundedTop(x, y, w, h, r) {
  r = Math.min(r, h);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

// ---------------------------------------------------------------- a routine's window
/** span: {from, to} in minutes on one axis (may pass 24:00); window [a, b]; marks: [{at, label, cls}];
    segments: activity segments on the same axis */
export function windowChart(el, { from, to, band = null, bandLabel = "Usual window", marks = [], segments = [] }) {
  mount(el, (W) => {
    const L = 0, PW = W;
    const x = (m) => L + ((m - from) / (to - from)) * PW;
    const out = [];
    let y = 18;
    if (band) {
      out.push(`<rect class="series-area" x="${x(band[0])}" y="${y}" width="${Math.max(2, x(band[1]) - x(band[0]))}" height="18" rx="3"/>`);
      out.push(`<line class="band-line" x1="${x(band[0])}" x2="${x(band[1])}" y1="${y}" y2="${y}"/>`);
      out.push(`<text x="${Math.min(x(band[0]) + 6, W - 90)}" y="${y + 13}" class="lane-label">${esc(bandLabel)}</text>`);
    }
    y += 26;
    out.push(`<rect class="lane-bg" x="${L}" y="${y}" width="${PW}" height="22" rx="3"/>`);
    for (const s of segments) {
      const a = Math.max(from, s.from), b = Math.min(to, s.to);
      if (b <= a) continue;
      out.push(`<rect class="${groupClass(s.group)}${s.kind === "low" ? " g-unsure" : ""}" x="${x(a)}" y="${y}" width="${Math.max(0.8, x(b) - x(a))}" height="22"><title>${esc(`${clock(s.from)} ${activityName(s.activity)}`)}</title></rect>`);
    }
    y += 22;
    for (const mk of marks) {
      if (mk.at < from || mk.at > to) continue;
      out.push(`<line class="${mk.cls || "now-line"}" x1="${x(mk.at)}" x2="${x(mk.at)}" y1="4" y2="${y + 2}"/>`);
      out.push(`<text x="${x(mk.at)}" y="10" text-anchor="${x(mk.at) > W - 80 ? "end" : x(mk.at) < 80 ? "start" : "middle"}">${esc(mk.label)}</text>`);
    }
    const span = to - from, step = span > 600 ? 180 : span > 300 ? 120 : 60;
    for (let m = Math.ceil(from / step) * step; m <= to; m += step) {
      out.push(`<text x="${x(m)}" y="${y + 16}" text-anchor="${x(m) < 20 ? "start" : x(m) > W - 20 ? "end" : "middle"}">${clock(m)}</text>`);
    }
    return `<svg viewBox="0 0 ${W} ${y + 22}" width="${W}" height="${y + 22}" aria-hidden="true">${out.join("")}</svg>`;
  });
}

