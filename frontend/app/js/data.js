// Data hooks: the only module that talks to the backend (docs/backend.md). Pages ask for data here.

import { setZone } from "./core.js";
import { setSensors } from "./words.js";

/** each state that arrives sets the home's time zone and the sensors' names before any page draws it */
function prime(s) {
  if (s) { setZone(s.tz); setSensors(s.health?.sensors); }
  return s;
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
  const hit = cache.get(path);
  if (!fresh && hit && Date.now() - hit.t < ttl) return hit.p;
  const p = fetch(path, { headers: { accept: "application/json" } }).then(async (res) => {
    if (!res.ok) throw new ApiError(res.status, await res.text());
    const data = await res.json();
    if (path === "/api/state") prime(data);
    return data;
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
      onState(m.state, m);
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
