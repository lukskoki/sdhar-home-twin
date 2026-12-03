// Pure logic: turns the backend's answers into what the pages show (the inbox items, a resident's days,
// the usual value, a routine's history). No DOM and no network here, so it can be tested alone.

import { localDate, localMinute, dateShort, shortDay, time, hours, secondsBetween, median, clock } from "./core.js";
import { alertKind, alertTitle, residentName, routineName, roomName, sensorName } from "./words.js";

export const liveDate = (state) => localDate(state.now);

const KIND_ICON = { meal: "utensils", medication: "pill", sensor: "wifi-off", other: "bell" };

/** the inbox: alerts that need a look, routines being watched now, and earlier alerts up to now */
export function inboxItems(state, history, limits) {
  const items = [];
  const sensors = Object.fromEntries((state.health?.sensors || []).map((s) => [s.id, s]));
  const seen = new Set();
  for (const a of state.alerts || []) {
    seen.add(a.id);
    items.push(alertItem(a, "now", sensors));
  }
  for (const w of state.watching || []) {
    const r = (limits?.routines || []).find((x) => x.id === w.routine_id);
    const name = routineName(w.activity, r ? r.window_start_min : localMinute(w.start));
    const ok = w.seen >= w.seen_min;
    items.push({
      id: `watch:${w.routine_id}@${localDate(w.start)}`, group: "watching", kind: w.activity === "TAKE MEDS" ? "medication" : "meal",
      title: ok ? `${name} seen` : `${name} not seen yet`, user: w.user, who: residentName(w.user),
      sub: ok ? `seen for ${w.seen} min` : `watching until ${clockOf(w.deadline)}`,
      when: "now", time: w.start, tone: ok ? "ok" : "accent", icon: ok ? "check" : "eye", watch: w, routine: r, name,
    });
  }
  const now = new Date(state.now);
  for (const a of history?.alerts || []) {
    if (seen.has(a.id) || new Date(a.raised_at) > now) continue;
    seen.add(a.id);
    items.push(alertItem(a, "earlier", sensors));
  }
  const order = { now: 0, watching: 1, earlier: 2 };
  items.sort((x, y) => order[x.group] - order[y.group] || new Date(y.time) - new Date(x.time));
  return items;
}
const clockOf = (iso) => clock(localMinute(iso));

function alertItem(a, group, sensors) {
  const kind = alertKind(a);
  const s = a.sensor ? sensors[a.sensor] : null;
  const end = endedAt(a);
  const silent = end && a.since ? `silent for ${hours(secondsBetween(a.since, end) / 3600)}` : a.since ? `silent ${group === "now" ? "since" : "from"} ${shortDay(a.since)}, ${time(a.since)}` : "silent";
  return {
    id: a.id, group, kind, title: kind === "sensor" ? `${s ? sensorName(s) : "A"} sensor silent` : alertTitle(a),
    user: a.user, who: kind === "sensor" ? (s ? roomName(s.room) : "The home") : residentName(a.user),
    sub: kind === "sensor" ? silent : `${a.confidence || "normal"} confidence`,
    when: group === "now" ? "now" : dateShort(a.date || localDate(a.since || a.raised_at)),
    time: a.raised_at || a.since, tone: group === "now" ? "warn" : "neutral", icon: KIND_ICON[kind], alert: a, sensor: s,
  };
}

/** when an alert ended, if it did after it was raised. An alert closed by a jump of the replay (a seek or
    the loop) carries the new position's time, which can be days earlier: that is no end in the home's time. */
export function endedAt(a) {
  if (!a.resolved_at) return null;
  return new Date(a.resolved_at) >= new Date(a.raised_at || a.since) ? a.resolved_at : null;
}

export const FILTERS = [
  ["all", "All", () => true],
  ["open", "Open", (i) => i.group !== "earlier"],
  ["meal", "Meals", (i) => i.kind === "meal"],
  ["medication", "Medication", (i) => i.kind === "medication"],
  ["sensor", "Sensors", (i) => i.kind === "sensor"],
];

/** a resident's stored days before the live date (oldest first) and the live day */
export function residentDays(metrics, user, today) {
  const past = (metrics?.days || []).filter((d) => d.user === user && d.date < today).sort((a, b) => a.date.localeCompare(b.date));
  const live = (metrics?.live || []).find((d) => d.user === user && d.date === today) || null;
  return { past, live };
}

/** the usual value of a metric: the median of the days the twin saw well (coverage of 90% or more) */
export function usual(days, key, field = "value") {
  return median(days.filter((d) => d.coverage >= 0.9).map((d) => d.metrics?.[key]?.[field]));
}

/** what happened to one routine on each day: confirmed, not confirmed, out of home */
export function routineHistory(days, routineId) {
  return days.map((d) => {
    const m = d.metrics || {};
    const all = [...(m.meals?.routines || []), ...(m.medication?.routines || [])];
    const r = all.find((x) => x.routine_id === routineId);
    return { date: d.date, status: r ? r.status : null };
  });
}

/** today's state of a routine: seen, being watched now, not seen, or still to come */
export function routineToday(routine, live, state) {
  const w = (state.watching || []).find((x) => x.routine_id === routine.id);
  if (w) return w.seen >= w.seen_min ? { status: "seen", watch: w } : { status: "watching", watch: w };
  const h = live ? routineHistory([live], routine.id)[0] : null;
  if (h?.status) return { status: h.status };
  const nowMin = localMinute(state.now);
  return routine.window_start_min > nowMin ? { status: "later" } : { status: null };
}

