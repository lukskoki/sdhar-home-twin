// History: every alert up to now (the stored days' history and the ones open now), drawn as one row per
// resident (and one for the home's sensors) by day, with a time range toggle (?range=7|14|all) and the
// list under it. A mark opens the alert's page.
//
// Live updates: the twin's state redraws the open alerts at once; the history is fetched again when the
// twin says an alert changed (at most every 10 s) and when the replay jumps to another day.

import { esc, href, patch, replaceParams, localDate, dateLabel, dateShort, addDays, showTip, hideTip } from "../core.js";
import { icon } from "../icons.js";
import { getState, getHistory, getMetrics } from "../data.js";
import { inboxItems, liveDate } from "../model.js";
import { RESIDENTS, residentName, outcomeText } from "../words.js";

export const RANGES = [["7", "7 days"], ["14", "14 days"], ["all", "All"]];
const ROWS = [...RESIDENTS.map((u) => [u, residentName(u)]), [null, "The home (sensors)"]];
export const KINDS = [["meal", "Meal not confirmed", "utensils"], ["medication", "Dose not confirmed", "pill"], ["sensor", "Sensor silent", "wifi-off"]];

/** every alert up to the twin's now, newest first, each with its local date (the day its window or gap began) */
export function alertsUpToNow(state, history) {
  return inboxItems(state, history, null).filter((i) => i.alert)
    .map((i) => ({ ...i, date: i.alert.date || localDate(i.alert.since || i.alert.raised_at) }))
    .sort((a, b) => new Date(b.time) - new Date(a.time));
}

/** the first stored day (GET /api/metrics), where "All" begins */
export const firstStored = (metrics) => (metrics?.days || []).reduce((m, x) => (!m || x.date < m ? x.date : m), null);

/** the local dates of a range, oldest first, ending on the live date; "all" from the first stored day
    (or the first alert, if earlier) */
export function rangeDays(range, today, alerts, stored = null) {
  let first;
  if (range === "all") first = alerts.reduce((m, a) => (a.date < m ? a.date : m), stored && stored < today ? stored : today);
  else first = addDays(today, -(Number(range) - 1));
  const out = [];
  for (let d = first; d <= today; d = addDays(d, 1)) out.push(d);
  return out;
}

export async function render(root, { route, banner }) {
  document.title = "History · Home Twin";
  const d = { root, banner, params: route.params, at: 0 };
  root.innerHTML = `<div class="content content--calm">${banner}
    <header class="calm-head"><h1 class="page-title" tabindex="-1">Alert history</h1></header>
    <section class="panel"><div class="skeleton skeleton--chart"></div></section></div>`;
  const [st, hi, me] = await Promise.allSettled([getState(), getHistory(), getMetrics()]);
  if (st.status === "rejected") {
    root.innerHTML = `<div class="content content--calm"><header class="calm-head"><h1 class="page-title" tabindex="-1">Alert history</h1></header>
      <div class="panel state-error"><div class="empty-title">The home is not connected</div><p class="muted">${esc(st.reason?.plain || "")}</p>
      <button class="btn" type="button" data-reload>${icon("refresh-cw")}Try again</button></div></div>`;
    return {};
  }
  d.state = st.value;
  d.history = hi.status === "fulfilled" ? hi.value : null;
  d.first = me.status === "fulfilled" ? firstStored(me.value) : null;
  draw(d);
  return {
    navigate(r) { d.params = r.params; draw(d); },
    update(state, push) {
      const jumped = liveDate(state) !== liveDate(d.state) || state.run_id !== d.state.run_id;
      d.state = state;
      const changed = push && d.changes != null && push.alerts_changes !== d.changes;
      if (push) d.changes = push.alerts_changes;
      if (jumped || changed) refetch(d, jumped);
      draw(d);
    },
    destroy() { d.dead = true; clearTimeout(d.timer); hideTip(); },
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
  const range = RANGES.some(([k]) => k === d.params.get("range")) ? d.params.get("range") : "14";
  const head = `<header class="calm-head"><h1 class="page-title" tabindex="-1">Alert history</h1>
    <div class="seg" role="radiogroup" aria-label="Time range">${RANGES.map(([k, n]) =>
      `<button type="button" role="radio" aria-checked="${k === range}" data-range="${k}" data-key="r-${k}">${esc(n)}</button>`).join("")}</div></header>`;
  if (!d.state.now) {
    patch(d.root.firstElementChild, `${d.banner}${head}<section class="panel"><p class="calm-empty">No data from the home yet: the history fills in once the replay sends the first readings.</p></section>`);
    bind(d);
    return;
  }
  const today = liveDate(d.state);
  const all = alertsUpToNow(d.state, d.history);
  const days = rangeDays(range, today, all, d.first);
  const shown = all.filter((a) => a.date >= days[0] && a.date <= today);
  const per = ROWS.map(([u, n]) => [n, shown.filter((a) => (a.user || null) === u).length]).filter(([, c]) => c);
  const kindsShown = KINDS.map(([k, n]) => [n, shown.filter((a) => a.kind === k).length]).filter(([, c]) => c);
  const span = days.length === 1 ? "today" : `${dateShort(days[0])} to ${dateShort(today)}`;
  const summary = shown.length
    ? `${shown.length} alert${shown.length === 1 ? "" : "s"} from ${span}: ${per.map(([n, c]) => `${n.replace(" (sensors)", "")} ${c}`).join(", ")}.`
    : `No alerts from ${span}.`;

  const cols = `grid-template-columns: 150px repeat(${days.length}, minmax(0, 1fr)) 44px`;
  const dayHead = days.map((x) => dayHeader(x, today)).join("");
  const rows = ROWS.map(([u, n]) => {
    const mine = shown.filter((a) => (a.user || null) === u);
    const cells = days.map((x) => {
      const here = mine.filter((a) => a.date === x).sort((a, b) => new Date(a.time) - new Date(b.time));
      return `<div class="hx-cell${x === today ? " hx-cell--today" : ""}" role="cell">${here.map((a) => mark(a)).join("")}</div>`;
    }).join("");
    return `<div class="hx-row" role="row" style="${cols}"><div class="hx-name" role="rowheader">${esc(n)}</div>${cells}<div class="hx-count" role="cell">${mine.length || ""}</div></div>`;
  }).join("");
  const legend = `<div class="legend">${KINDS.map(([k, n, ic]) => `<span class="legend-item"><span class="hx-mark hx-mark--${k} hx-mark--key" aria-hidden="true">${icon(ic)}</span>${esc(n)}</span>`).join("")}
    <span class="legend-item"><span class="hx-mark hx-mark--key hx-mark--open hx-mark--plain" aria-hidden="true"></span>Ringed: open now</span></div>`;
  const list = shown.length ? `<ul class="rows" role="list">${shown.map((a) => `<li><a class="row-link" href="${href(["alerts", a.id])}" data-key="l-${esc(a.id)}">
      <span class="status-icon status-icon--${a.group === "now" ? "warn" : "neutral"}">${icon(a.icon)}</span>
      <span class="row-main"><span class="row-title">${esc(a.title)}</span><span class="row-sub">${esc(a.who)} · ${esc(dateLabel(a.date))} · ${esc(a.group === "now" ? "Open now" : outcomeText(a.alert))}</span></span>
      ${icon("chevron-right")}</a></li>`).join("")}</ul>`
    : `<p class="calm-empty">Nothing to list for this range.</p>`;

  patch(d.root.firstElementChild, `${d.banner}${head}
    <section class="panel" aria-labelledby="hx-title">
      <div class="panel-head"><h2 class="panel-title" id="hx-title">Alerts by day</h2><span class="panel-aside">${esc(summary)}</span></div>
      ${legend}
      <div class="hx-grid" role="table" aria-label="Alerts per resident and day, ${esc(span)}">
        <div class="hx-row hx-row--head" role="row" style="${cols}"><div role="columnheader"><span class="visually-hidden">Resident</span></div>${dayHead}<div class="hx-count" role="columnheader">Total</div></div>
        ${rows}
      </div>
      ${d.history ? "" : `<p class="note">${icon("info")} Earlier alerts did not load; only the open ones are shown.</p>`}
    </section>
    <section class="panel" aria-labelledby="hx-list-title">
      <div class="panel-head"><h2 class="panel-title" id="hx-list-title">All alerts in this range</h2><span class="panel-aside">newest first</span></div>
      ${list}
    </section>`);
  bind(d);
}

/** a day's column head: the weekday over the day of the month ("Tue" / "14"), the month where it starts */
export function dayHeader(x, today) {
  const [wd, dd, mon] = dateLabel(x).split(/\s/);
  const first = x.endsWith("-01");
  return `<div class="hx-day${x === today ? " hx-day--today" : ""}" role="columnheader" aria-label="${esc(dateLabel(x))}${x === today ? ", today" : ""}">
    <span class="hx-wd">${esc(x === today ? "Today" : wd)}</span><span class="hx-dd">${esc(dd)}${first ? ` ${esc(mon)}` : ""}</span></div>`;
}

function mark(a) {
  const words = `${a.title}, ${a.who}, ${dateLabel(a.date)}: ${a.group === "now" ? "open now" : outcomeText(a.alert)}`;
  return `<a class="hx-mark hx-mark--${a.kind}${a.group === "now" ? " hx-mark--open" : ""}" href="${href(["alerts", a.id])}" data-key="m-${esc(a.id)}"
    data-tip="${esc(JSON.stringify([a.title, `${a.who} · ${dateLabel(a.date)}`, a.group === "now" ? "Open now" : outcomeText(a.alert)]))}" aria-label="${esc(words)}">${icon(a.icon)}</a>`;
}

function bind(d) {
  d.root.querySelectorAll("[data-range]").forEach((b) => {
    b.onclick = () => {
      replaceParams({ range: b.dataset.range === "14" ? null : b.dataset.range });
      d.params.set("range", b.dataset.range);
      draw(d);
      d.root.querySelector(`[data-range="${b.dataset.range}"]`)?.focus();
    };
  });
  if (d.bound) return;
  d.bound = true;
  const tip = (e) => {
    const m = e.target.closest?.("[data-tip]");
    if (!m) { hideTip(); return; }
    const [t, w, o] = JSON.parse(m.dataset.tip);
    const r = m.getBoundingClientRect();
    showTip(`<strong>${esc(t)}</strong><div>${esc(w)}</div><div>${esc(o)}</div>`, e.clientX ?? r.right, e.clientY ?? r.bottom);
  };
  d.root.addEventListener("pointerover", tip);
  d.root.addEventListener("pointerleave", hideTip);
  d.root.addEventListener("focusin", (e) => { if (e.target.matches?.("[data-tip]")) { const r = e.target.getBoundingClientRect(); tip({ target: e.target, clientX: r.right, clientY: r.bottom }); } });
  d.root.addEventListener("focusout", hideTip);
}
