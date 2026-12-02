// Data hooks: the only module that talks to the backend (docs/backend.md). Pages ask for data here, so
// every page can also be shown in the demo scenarios of rules 12 (nothing connected, data arriving).

import { setZone } from "./core.js";
import { setSensors } from "./words.js";

/** each state that arrives sets the home's time zone and the sensors' names before any page draws it */
function prime(s) {
  if (s) { setZone(s.tz); setSensors(s.health?.sensors); }
  return s;
}

const store = (() => { try { return window.sessionStorage; } catch { return null; } })();
export const SCENARIOS = [
  ["live", "Live data", "What the twin reports now"],
  ["arriving", "Data arriving", "The replay has just started: no estimate and no history yet"],
  ["offline", "Nothing connected", "The twin's service does not answer"],
];
export function scenario() {
  try { return store?.getItem("care.scenario") || "live"; } catch { return "live"; }
}
export function setScenario(s) {
  try { s === "live" ? store?.removeItem("care.scenario") : store?.setItem("care.scenario", s); } catch { /* the page still works without it */ }
}

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail);
    this.status = status;
  }
  /** what went wrong, in plain words */
  get plain() {
    if (this.status === "offline") return "The twin's service does not answer. Start it with docker compose up, then try again.";
    if (this.status === 404) return "The service does not know this page of data yet. Pull the latest backend and restart it.";
    return "The twin's service answered with an error. Try again in a moment.";
  }
}

const cache = new Map();
async function get(path, { fresh = false, ttl = 15000 } = {}) {
  const sc = scenario();
  if (sc === "offline") throw new ApiError("offline", "offline");
  const hit = cache.get(path);
  if (!fresh && hit && Date.now() - hit.t < ttl) return hit.p;
  const p = fetch(path, { headers: { accept: "application/json" } }).then(async (res) => {
    if (!res.ok) throw new ApiError(res.status, await res.text());
    const data = await res.json();
    if (path === "/api/state") prime(data);
    return sc === "arriving" ? arriving(path, data) : data;
  }).catch((e) => {
    cache.delete(path);
    throw e instanceof ApiError ? e : new ApiError("offline", String(e));
  });
  cache.set(path, { t: Date.now(), p });
  return p;
}
export const forget = () => cache.clear();

export const getState = (o) => get("/api/state", { ttl: 2000, ...o });
export const getAlerts = (o) => get("/api/alerts", o);
export const getHistory = (o) => get("/api/alerts/history", o);
export const getMetrics = (o) => get("/api/metrics", o);
export const getLimits = (o) => get("/api/limits", { ttl: 600000, ...o });
export const getDay = (date, o) => get(`/api/day?date=${encodeURIComponent(date)}&detail=1`, o);
export const getValidation = (o) => get("/api/validation", { ttl: 600000, ...o });

/** the backend's feed watchdog (GET /api/status, feed): onFeed({stalled, last_message_s_ago}) now and
    every 10 s, or onFeed(null) when the backend does not report it. The twin's time only moves with
    messages, so a stopped replay or broker shows only here. */
export function watchFeed(onFeed) {
  if (scenario() === "offline") return () => {};
  let stopped = false;
  const tick = async () => {
    try { const s = await get("/api/status", { fresh: true }); if (!stopped) onFeed(s.feed || null); }
    catch { if (!stopped) onFeed(null); }
  };
  tick();
  const t = setInterval(tick, 10000);
  return () => { stopped = true; clearInterval(t); };
}

/** live state over the backend's websocket (pushed when the twin changes), polling as a fallback.
    onState(state, push): push carries the backend's change counters (metrics_changes, alerts_changes);
    it is missing when the state came from polling. */
export function live(onState, onStatus) {
  if (scenario() === "offline") { onStatus("offline"); return () => {}; }
  let ws = null, closed = false, retry = 1000, poll = null, fails = 0, timer = null;
  const fallback = () => {
    if (poll) return;
    poll = setInterval(async () => {
      try { onState(await getState({ fresh: true })); onStatus("live"); } catch { onStatus("offline"); }
    }, 5000);
  };
  const open = () => {
    timer = null;
    let got = false;
    try {
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
    } catch { fallback(); return; }
    ws.onmessage = (e) => {
      let m;
      try { m = JSON.parse(e.data); } catch { return; }
      if (m.type !== "state") return;
      got = true; fails = 0; retry = 1000;
      onStatus("live");
      prime(m.state);
      onState(scenario() === "arriving" ? arriving("/api/state", m.state) : m.state, m);
    };
    ws.onclose = () => {
      if (closed) return;
      fails = got ? 1 : fails + 1;
      onStatus(fails >= 3 ? "offline" : "reconnecting");   // a few tries with no answer: the service is down
      timer = setTimeout(open, retry);
      retry = Math.min(retry * 2, 15000);
    };
  };
  open();
  return () => { closed = true; clearTimeout(timer); ws?.close(); clearInterval(poll); };
}

/** the "data arriving" scenario: a replay that has just started, before the model's first estimate */
function arriving(path, data) {
  const d = structuredClone(data);
  if (path === "/api/state") {
    for (const r of d.residents || []) {
      r.estimate = null; r.last_known_estimate = null;
      r.band = { bpm: null, last_ts: null, alive: false };
    }
    d.watching = []; d.alerts = [];
    d.arriving = { started: d.now, wait_min: 120, done: 0.35 };
  } else if (path === "/api/alerts") { d.active = []; d.recent = []; }
  else if (path === "/api/alerts/history") { d.alerts = []; }
  else if (path === "/api/metrics") { d.days = []; d.live = []; }
  else if (path.startsWith("/api/day")) {
    for (const r of d.residents || []) { r.activity = []; r.rooms = []; r.bpm = []; r.steps = []; r.location = []; r.shown_minutes = 0; }
  } else if (path === "/api/validation") { d.days = []; d.confusion = {}; d.location = {}; }
  return d;
}
