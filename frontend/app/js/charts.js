// SVG charts drawn at the width they are shown at: one resident's day (activity, room, heart rate, steps),
// a row of daily bars with the usual value, and a routine's window. Thin marks, 2 px lines, a hairline grid,
// tooltips on hover, and every chart has a list or table beside it for keyboards and screen readers.

import { clock, esc, num, minutes, showTip, hideTip, onWidth } from "./core.js";
import { activityName, groupClass, roomName, ROOMS, GROUPS } from "./words.js";

const grown = new Set();   // charts grow once per session (rules 9.1)
const growOnce = (key) => { if (grown.has(key)) return ""; grown.add(key); return " chart-grow"; };

/** draw `fn(width)` into el now and whenever its width changes, then call `after` */
export function mount(el, fn, after = null) {
  const stop = onWidth(el, (w) => { el.innerHTML = fn(w); after?.(); });
  el.__stop?.();
  el.__stop = stop;
}

// ---------------------------------------------------------------- one resident's day
const LANE = { act: 24, rooms: 7 * 14, hr: 64, steps: 34 };
const DAY_L = 100;   // the label column: lane names on the left, heart rate ticks right-aligned beside the plot
const DAY_R = 6;
const GAP = 16;
const STRIP = 14;   // the whole-day strip under a zoomed chart; its hit area reaches 7 px past it on both sides
export const MIN_SPAN = 10;   // the narrowest stretch of the day the chart zooms to, in minutes
/** a time of day for a range's end: 1440 is "24:00", not "00:00" */
export const clockTo = (m) => (Math.round(m) >= 1440 ? "24:00" : clock(m));
const TICKS = [1, 2, 5, 10, 15, 30, 60, 180, 240, 360, 720];   // minutes between time labels, finest first
const kbd = { m: null, live: false };   // the keyboard's minute, and whether the keyboard was used last, kept across
                                       // redraws (there is one day chart at a time)
addEventListener("pointerdown", () => { kbd.live = false; }, true);
const fine = { at: null, v: null };   // after a move: the exact view (between whole minutes) of the stretch in the address

/** steps in bins of `size` minutes, from the band's daily counter ([minute, count] where it changed) */
function stepBins(steps, size) {
  const out = new Array(Math.ceil(1440 / size)).fill(0);
  let prev = 0;
  for (const [i, c] of steps || []) {
    out[Math.min(out.length - 1, Math.floor(i / size))] += c >= prev ? c - prev : c;
    prev = c;
  }
  return out;
}
/** bars per hour for the whole day, finer as the chart zooms in */
const binFor = (span) => (span > 720 ? 60 : span > 240 ? 15 : span > 60 ? 5 : 1);

/** the activity, room, heart rate and step count of one local day (minutes 0 to 1440), from `zoom[0]` to
 *  `zoom[1]` when zoomed. Drag across it (or use + and − on the focused chart) to zoom into a stretch. Zoomed,
 *  it moves along the day with a sideways scroll, a drag on the whole-day strip under it, or the arrows and
 *  Page Up/Down. `onZoom([from, to])` or `onZoom(null)` (the whole day) asks the page to redraw it, and
 *  `onView([from, to])` follows the view while it moves. `el.__busy()` is true while a drag or a move is under
 *  way, and `onIdle()` follows one that left the address as it was. */
export function dayChart(el, res, { nowMin = null, zoom = null, onZoom = () => {}, onIdle = () => {}, onView = () => {} } = {}) {
  const shown = res.shown_minutes ?? res.minutes ?? 1440;
  if (!zoom) fine.at = null;
  let [v0, v1] = zoom && fine.at?.[0] === zoom[0] && fine.at[1] === zoom[1] ? fine.v : zoom || [0, 1440];
  const span = v1 - v0;
  const zoomed = span < 1440;
  const bin = binFor(span);
  const bins = stepBins(res.steps, bin);
  const bpmVals = (res.bpm || []).filter((v) => v != null);
  const lo = bpmVals.length ? Math.min(40, Math.floor(Math.min(...bpmVals) / 10) * 10) : 40;
  const hi = bpmVals.length ? Math.max(100, Math.ceil(Math.max(...bpmVals) / 10) * 10) : 100;
  const stepMax = Math.max((100 * bin) / 60, 5, ...bins);   // the day's tallest bar, so moving along never rescales them
  const at = (arr, m) => arr.find((s) => s.from <= m && m < s.to);
  const clipId = `day-clip-${String(res.user).replace(/[^\w-]/g, "")}`;

  const draw = (W) => {
    const L = DAY_L, PW = W - L - DAY_R;
    const x = (m) => L + ((m - v0) / span) * PW;
    const b0 = Math.max(0, Math.floor(v0 / bin)), b1 = Math.min(bins.length, Math.ceil(v1 / bin));   // the bins in view
    let y = 0;
    const out = [];    // labels, grid and axes
    const plot = [];   // the data, clipped to the plot when zoomed
    const label = (text, top, h) => out.push(`<text class="lane-label" x="0" y="${top + h / 2 + 4}">${esc(text)}</text>`);

    // activity
    label("Activity", y, LANE.act);
    plot.push(`<rect class="lane-bg" x="${x(0)}" y="${y}" width="${Math.max(0, x(shown) - x(0))}" height="${LANE.act}" rx="3"/>`);
    for (const s of res.activity || []) {
      if (s.to <= v0 || s.from >= v1) continue;
      plot.push(`<rect class="${groupClass(s.group)}${s.kind === "low" ? " g-unsure" : ""}" x="${x(s.from)}" y="${y}" width="${Math.max(0.6, x(s.to) - x(s.from))}" height="${LANE.act}"/>`);
    }
    y += LANE.act + GAP;

    // rooms: one row per room, a 2 px line where they were
    const rowH = LANE.rooms / ROOMS.length;
    const rowY = Object.fromEntries(ROOMS.map(([k], i) => [k, y + i * rowH + rowH / 2]));
    ROOMS.forEach(([k, n]) => {
      out.push(`<text x="0" y="${rowY[k] + 4}">${esc(n)}</text>`);
      out.push(`<line class="grid-line" x1="${L}" x2="${L + PW}" y1="${rowY[k]}" y2="${rowY[k]}" opacity="0.6"/>`);
    });
    let prev = null;
    const path = [];
    for (const s of res.rooms || []) {
      if (s.room == null || rowY[s.room] == null || s.to < v0 || s.from > v1) { prev = null; continue; }
      const yy = rowY[s.room];
      if (prev && prev.to === s.from) path.push(`L${x(s.from).toFixed(1)},${yy}`);
      else path.push(`M${x(s.from).toFixed(1)},${yy}`);
      path.push(`L${x(s.to).toFixed(1)},${yy}`);
      prev = s;
    }
    plot.push(`<path class="series" d="${path.join("")}" stroke-width="2"/>`);
    y += LANE.rooms + GAP;

    // heart rate: the minutes in view, and one on each side so the line runs to the edges
    label("Heart rate", y, LANE.hr);
    const yHr = (v) => y + LANE.hr - ((v - lo) / (hi - lo)) * LANE.hr;
    for (const t of [lo, (lo + hi) / 2, hi]) {
      out.push(`<line class="grid-line" x1="${L}" x2="${L + PW}" y1="${yHr(t)}" y2="${yHr(t)}"/>`);
      out.push(`<text x="${L - 6}" y="${yHr(t) + 4}" text-anchor="end">${Math.round(t)}</text>`);
    }
    const bpm = res.bpm || [];
    const hp = [];
    let pen = false;
    for (let i = Math.max(0, Math.floor(v0) - 1); i < Math.min(bpm.length, Math.ceil(v1) + 1); i++) {
      const v = bpm[i];
      if (v == null) { pen = false; continue; }
      hp.push(`${pen ? "L" : "M"}${x(i + 0.5).toFixed(1)},${yHr(v).toFixed(1)}`);
      pen = true;
    }
    plot.push(`<path class="series" d="${hp.join("")}" stroke-width="1.5"/>`);
    y += LANE.hr + GAP;

    // steps per hour, or per 15, 5 or 1 minutes when zoomed in
    label("Steps", y, LANE.steps);
    for (let b = b0; b < b1; b++) {
      const v = bins[b];
      if (!v) continue;
      const bh = Math.max(2, (v / stepMax) * LANE.steps);
      const bx = x(b * bin) + 1, bw = Math.max(1, x((b + 1) * bin) - x(b * bin) - 2);
      plot.push(`<rect class="bar${zoomed ? "" : growOnce(`steps-${res.user}-${b}`)}" x="${bx.toFixed(1)}" y="${(y + LANE.steps - bh).toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="2"/>`);
    }
    out.push(`<line class="axis-line" x1="${L}" x2="${L + PW}" y1="${y + LANE.steps}" y2="${y + LANE.steps}"/>`);
    y += LANE.steps + 6;

    // time axis: the finest step whose labels stay 60 px apart ("00:00" is about 34 px wide)
    const every = TICKS.find((s) => (s / span) * PW >= 60) ?? 720;
    for (let m = Math.ceil(v0 / every) * every; m <= v1; m += every) {
      const xx = x(m);
      const anchor = xx - L < 18 ? "start" : L + PW - xx < 18 ? "end" : "middle";
      out.push(`<text x="${xx.toFixed(1)}" y="${y + 12}" text-anchor="${anchor}">${clockTo(m)}</text>`);
    }
    let H = y + 18;
    if (nowMin != null && nowMin >= v0 && nowMin <= v1) {
      out.push(`<line class="now-line" x1="${x(nowMin)}" x2="${x(nowMin)}" y1="-4" y2="${y}"/>`);
    }
    out.push(`<rect class="zoom-sel" x="0" y="0" width="0" height="${y}" visibility="hidden"/>`);
    out.push(`<line class="cross" x1="0" x2="0" y1="0" y2="${y}" visibility="hidden"/>`);
    out.push(`<rect class="hit" x="${L}" y="0" width="${PW}" height="${y}"/>`);

    // zoomed: the whole day in a strip, with a box on the stretch in view (at least 8 px wide, 24 px to grab).
    // The rest of the strip is not dimmed: paler colours mean an unsure estimate in this chart.
    if (zoomed) {
      const sy = H + 8;
      const ox = (m) => L + (m / 1440) * PW;
      label("Whole day", sy, STRIP);
      const ww = Math.max(8, ox(v1) - ox(v0));
      const wx = Math.max(L, Math.min(L + PW - ww, (ox(v0) + ox(v1) - ww) / 2));
      const gw = Math.max(24, ww), gx = Math.max(L, Math.min(L + PW - gw, wx + (ww - gw) / 2));
      const ov = [`<rect class="lane-bg" x="${L}" y="${sy}" width="${PW}" height="${STRIP}" rx="3"/>`];
      for (const s of res.activity || []) {
        ov.push(`<rect class="${groupClass(s.group)}" x="${ox(s.from).toFixed(1)}" y="${sy}" width="${Math.max(0.5, ox(s.to) - ox(s.from)).toFixed(1)}" height="${STRIP}"/>`);
      }
      const win = `x="${wx.toFixed(1)}" y="${sy - 2}" width="${ww.toFixed(1)}" height="${STRIP + 4}" rx="3"`;
      ov.push(`<rect class="ov-halo" ${win}/>`, `<rect class="ov-window" ${win}/>`,
        `<rect class="ov-hit" x="${L}" y="${sy - 7}" width="${PW}" height="${STRIP + 14}"/>`,
        `<rect class="ov-grip" x="${gx.toFixed(1)}" y="${sy - 7}" width="${gw.toFixed(1)}" height="${STRIP + 14}"/>`);
      out.push(`<g class="ov">${ov.join("")}</g>`);
      H = sy + STRIP + 8;
    }
    return `<svg viewBox="0 -6 ${W} ${H + 6}" width="${W}" height="${H + 6}" role="img" aria-label="${esc(summary(res))}">`
      + `<defs><clipPath id="${clipId}"><rect x="${L}" y="-6" width="${PW}" height="${H + 6}"/></clipPath></defs>`
      + `<g clip-path="url(#${clipId})">${plot.join("")}</g>${out.join("")}</svg>`;
  };

  let width = 0;
  mount(el, (W) => { width = W; return draw(W); }, () => { if (document.activeElement === el && kbd.live) keyCursor(); });

  // ---- where things are: the plot's box on screen, the minute at an x and the x of a minute
  const box = () => {
    const svg = el.querySelector("svg");
    if (!svg) return null;
    const r = svg.getBoundingClientRect();
    return { svg, r, L: DAY_L, PW: r.width - DAY_L - DAY_R };
  };
  const minuteAt = (b, px) => v0 + ((Math.min(b.L + b.PW, Math.max(b.L, px)) - b.L) / b.PW) * span;
  const xAt = (b, m) => b.L + ((m - v0) / span) * b.PW;
  const showCross = (b, px, on) => {
    const c = b.svg.querySelector(".cross");
    c.setAttribute("x1", px); c.setAttribute("x2", px); c.setAttribute("visibility", on ? "visible" : "hidden");
  };

  /** the minute in words, in the tooltip at (cx, cy) */
  const readout = (m, cx, cy) => {
    const a = at(res.activity || [], m), rm = at(res.rooms || [], m), hr = res.bpm?.[m];
    const bi = Math.floor(m / bin);
    const stepsLabel = bin === 60 ? "Steps that hour" : bin === 1 ? "Steps that minute" : `Steps ${clock(bi * bin)} to ${clockTo((bi + 1) * bin)}`;
    const rows = [
      ["Activity", a ? `${activityName(a.activity)}${a.kind === "low" ? " (unsure)" : ""}` : "No estimate"],
      ["Room", rm?.room ? roomName(rm.room) : "Not placed"],
      ["Heart rate", hr != null ? `${Math.round(hr)} bpm` : "No reading"],
      [stepsLabel, num(bins[bi] || 0)],
    ];
    showTip(`<strong>${clock(m)}</strong>${rows.map(([k, v]) => `<div class="tip-row"><span>${esc(k)}</span><span>${esc(v)}</span></div>`).join("")}`, cx, cy);
  };
  /** the crosshair and readout at an x on the plot, as a pointer points there */
  const pointAt = (b, px, cx, cy) => {
    const m = Math.min(1439, Math.max(0, Math.floor(minuteAt(b, px))));
    const inside = px >= b.L && px <= b.L + b.PW && m < shown;
    showCross(b, px, inside);
    if (inside) readout(m, cx, cy); else hideTip();
  };

  // ---- zooming: a stretch from two minutes, on 5 minutes from the whole day (a pixel is over a minute
  // there), on the minute when zoomed, at least MIN_SPAN long, inside the day
  const snap = span > 360 ? 5 : 1;
  const stretch = (ma, mb) => {
    let m0 = Math.round(Math.min(ma, mb) / snap) * snap, m1 = Math.round(Math.max(ma, mb) / snap) * snap;
    if (m1 - m0 < MIN_SPAN) { m0 = Math.round((m0 + m1 - MIN_SPAN) / 2); m1 = m0 + MIN_SPAN; }
    if (m0 < 0) { m1 -= m0; m0 = 0; }
    if (m1 > 1440) { m0 -= m1 - 1440; m1 = 1440; }
    return [m0, m1];
  };
  let saveT = null;      // a move waiting to go into the address
  let unsaved = false;   // the view has moved since the address was written
  /** a new stretch, or the whole day (null), for the page to draw */
  const ask = (z) => { clearTimeout(saveT); saveT = null; unsaved = false; fine.at = null; onZoom(z); };
  /** zoom to [m0, m1]; false when that is the view already */
  const zoomTo = ([m0, m1]) => {
    const whole = m0 <= 0 && m1 >= 1440;
    if (whole ? !zoomed : m0 === v0 && m1 === v1) return false;
    ask(whole ? null : [m0, m1]);
    return true;
  };

  // ---- moving along the day when zoomed: the chart moves at once, the address follows when the move ends
  let raf = 0;
  let ptr = null;      // where the pointer last was over the chart: { x, y, strip }
  let pan = null;      // a press on the strip: { id, off }, off being the minute held less the view's start
  let drag = null;     // a press on the chart: { px, m, id, moved }; a drag marks a stretch to zoom into
  let pressed = null;  // where the last press began, "chart" or "strip" (the pointer is held by the chart, so a
                       // double-click's target never says)
  el.__busy = () => drag != null || pan != null || saveT != null;
  const render = () => {
    raf = 0;
    if (!width || !el.isConnected) return;
    el.innerHTML = draw(width);
    onView([v0, v1]);
    const b = box();
    if (!b || pan) return;
    if (kbd.live) keyCursor();
    else if (ptr && !ptr.strip) pointAt(b, ptr.x - b.r.left, ptr.x, ptr.y);
  };
  /** the view to start at minute a, inside the day; false when it starts there already */
  const moveTo = (a) => {
    a = Math.max(0, Math.min(1440 - span, a));
    if (Math.abs(a - v0) < 1e-6) return false;
    v0 = a; v1 = a + span; unsaved = true;
    raf ||= requestAnimationFrame(render);
    return true;
  };
  /** the view into the address, in whole minutes; the exact view is kept for the redraw that follows */
  const save = () => {
    clearTimeout(saveT); saveT = null;
    if (!el.isConnected) return;
    if (!unsaved) { onIdle(); return; }
    unsaved = false;
    const r0 = Math.round(v0);
    fine.at = [r0, r0 + span]; fine.v = [v0, v1];
    if (zoom && r0 === zoom[0]) onIdle(); else onZoom([r0, r0 + span]);
  };
  const saveSoon = (ms) => { clearTimeout(saveT); saveT = setTimeout(save, ms); };
  const panTip = (e) => showTip(`<strong>${clock(v0)} to ${clockTo(v1)}</strong>`, e.clientX, e.clientY);

  // ---- the pointer: hover reads a minute, a drag marks a stretch and zooms into it, a tap (touch) reads a
  // minute. On the strip, a press beside the box brings the box there and a drag moves it.
  el.onpointerdown = (e) => {
    if (e.button !== 0 || !e.target.closest?.("svg")) return;
    const b = box();
    if (!b) return;
    const px = e.clientX - b.r.left;
    pressed = "chart";
    if (zoomed && e.target.closest(".ov")) {
      pressed = "strip";
      clearTimeout(saveT); saveT = null;   // a move still waiting is saved when this press ends
      const m = ((px - b.L) / b.PW) * 1440;
      if (!e.target.closest(".ov-grip")) moveTo(m - span / 2);
      pan = { id: e.pointerId, off: m - v0 };
      el.classList.add("is-panning");
      el.setPointerCapture?.(e.pointerId);
      showCross(b, 0, false);
      panTip(e);
      return;
    }
    if (px < b.L || px > b.L + b.PW) return;
    clearTimeout(saveT); saveT = null;
    drag = { px, m: minuteAt(b, px), id: e.pointerId, moved: false };
    el.setPointerCapture?.(e.pointerId);
  };
  el.onpointermove = (e) => {
    const b = box();
    if (!b) return;
    const px = e.clientX - b.r.left;
    if (pan) { moveTo(((px - b.L) / b.PW) * 1440 - pan.off); panTip(e); return; }
    if (!drag) {
      kbd.live = false;
      ptr = { x: e.clientX, y: e.clientY, strip: !!e.target.closest?.(".ov") };
      if (ptr.strip) { showCross(b, 0, false); hideTip(); } else pointAt(b, px, e.clientX, e.clientY);
      return;
    }
    if (!drag.moved && Math.abs(px - drag.px) < 6) return;
    drag.moved = true;
    const a = Math.max(b.L, Math.min(drag.px, px)), z = Math.min(b.L + b.PW, Math.max(drag.px, px));
    const sel = b.svg.querySelector(".zoom-sel");
    sel.setAttribute("x", a); sel.setAttribute("width", Math.max(0, z - a)); sel.setAttribute("visibility", "visible");
    showCross(b, px, false);
    const [m0, m1] = stretch(drag.m, minuteAt(b, px));
    showTip(`<strong>${clock(m0)} to ${clockTo(m1)}</strong><div class="tip-row"><span>${esc(minutes(m1 - m0))}</span><span>Let go to zoom in</span></div>`, e.clientX, e.clientY);
  };
  const endDrag = (e, apply) => {
    const d = drag;
    drag = null;
    try { el.releasePointerCapture?.(d.id); } catch { /* already released */ }
    const b = box();
    b?.svg.querySelector(".zoom-sel")?.setAttribute("visibility", "hidden");
    hideTip();
    if (apply && b && d.moved && zoomTo(stretch(d.m, minuteAt(b, e.clientX - b.r.left)))) return;
    if (apply && b && !d.moved && e.pointerType !== "mouse") pointAt(b, e.clientX - b.r.left, e.clientX, e.clientY);
    save();
  };
  const endPan = () => {
    const p = pan;
    pan = null;
    try { el.releasePointerCapture?.(p.id); } catch { /* already released */ }
    el.classList.remove("is-panning");
    hideTip();
    save();
  };
  el.onpointerup = (e) => { if (pan) endPan(); else if (drag) endDrag(e, true); };
  el.onpointercancel = (e) => { if (pan) endPan(); else if (drag) endDrag(e, false); };
  el.onpointerleave = () => {
    if (drag || pan) return;
    ptr = null;
    hideTip();
    el.querySelector(".cross")?.setAttribute("visibility", "hidden");
  };
  el.ondblclick = () => { if (zoomed && pressed !== "strip") ask(null); };

  // a sideways scroll (two fingers on a trackpad, or Shift and the wheel) moves a zoomed chart along the day;
  // an up-and-down scroll still scrolls the page
  el.onwheel = (e) => {
    if (!zoomed || e.ctrlKey) return;
    const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.shiftKey ? e.deltaY : 0;
    if (!d) return;
    e.preventDefault();   // the page never scrolls sideways here, and the browser never swipes back a page
    const b = box();
    if (!b || drag || pan) return;
    kbd.live = false;
    ptr = { x: e.clientX, y: e.clientY, strip: !!e.target.closest?.(".ov") };
    moveTo(v0 + ((d * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? b.PW : 1)) / b.PW) * span);
    saveSoon(300);
  };

  // ---- the keyboard: the arrows, Home and End move a minute along the view (a zoomed view follows the
  // arrows past its edges), Page Up and Page Down move a zoomed view by its width, + and − zoom around the
  // minute, Escape shows the whole day
  function keyCursor() {
    const b = box();
    if (!b) return;
    const first = Math.ceil(v0 - 0.5), last = Math.max(first, Math.min(Math.floor(v1 - 0.5), shown - 1));
    if (kbd.m == null || kbd.m < first || kbd.m > last) kbd.m = nowMin != null && nowMin >= v0 && nowMin <= v1 ? Math.max(first, Math.min(last, nowMin - 1)) : Math.round((first + last) / 2);
    const px = xAt(b, kbd.m + 0.5);
    showCross(b, px, true);
    readout(kbd.m, b.r.left + px, b.r.top + 24);
  }
  el.onfocus = () => { if (el.matches(":focus-visible")) { kbd.live = true; keyCursor(); } };
  el.onblur = () => { hideTip(); el.querySelector(".cross")?.setAttribute("visibility", "hidden"); };
  el.onkeydown = (e) => {
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    const first = Math.ceil(v0 - 0.5), last = Math.max(first, Math.min(Math.floor(v1 - 0.5), shown - 1));
    const end = Math.max(0, Math.min(1440, shown) - 1);   // the day's last minute with data
    const step = Math.max(1, Math.round(span / 48));
    const m = kbd.m ?? Math.round((first + last) / 2);
    const around = (s) => {   // zoom to a span of s minutes, keeping the minute at the same place
      s = Math.max(MIN_SPAN, Math.min(1440, Math.round(s)));
      const a = Math.max(0, Math.min(1440 - s, Math.round(m - ((m - v0) / span) * s)));
      zoomTo([a, a + s]);
    };
    const go = (n) => {   // the minute to n, and a zoomed view along with it when n is outside the view
      kbd.m = Math.max(0, Math.min(end, n));
      if (kbd.m < first) moveTo(kbd.m);
      else if (kbd.m > Math.floor(v1 - 0.5)) moveTo(kbd.m + 1 - span);
    };
    if (e.key === "ArrowLeft") go(m - step);
    else if (e.key === "ArrowRight") go(m + step);
    else if (e.key === "Home") kbd.m = first;
    else if (e.key === "End") kbd.m = last;
    else if (zoomed && (e.key === "PageUp" || e.key === "PageDown")) {
      const from = v0;
      moveTo(v0 + (e.key === "PageUp" ? -span : span));
      kbd.m = Math.max(0, Math.min(end, Math.round(m + v0 - from)));
    } else if (e.key === "+" || e.key === "=") { kbd.m = m; around(span / 2); }
    else if (e.key === "-" || e.key === "_") { kbd.m = m; around(span * 2); }
    else if (e.key === "Escape" && zoomed) ask(null);
    else return;
    e.preventDefault();
    kbd.live = true;
    if (unsaved) saveSoon(500);
    if (!raf && el.isConnected) keyCursor();
  };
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

