// Words from the carer's world for what the twin reports: residents, activities, rooms, sensors and
// routines. Never an id, an enum value or "null" on screen (rules 3).

import { clock, sentence, day, time, hours } from "./core.js";

export const RESIDENTS = ["user1", "user2"];
export const residentName = (u) => (u === "user1" ? "Resident 1" : u === "user2" ? "Resident 2" : "The home");
export const residentInitials = (u) => (u === "user1" ? "R1" : u === "user2" ? "R2" : "");

const ACTIVITY = {
  SLEEP: "Sleeping", EAT: "Eating", COOK: "Cooking", "MAKE SIMPLE FOOD": "Making a snack", DISHWASHING: "Washing dishes",
  "BATHROOM ACTIVITY": "In the bathroom", SHOWER: "Showering", DRESS: "Dressing", CHORES: "Doing chores", LAUNDRY: "Doing laundry",
  PET: "With the pet", "TAKE MEDS": "Taking medication", "WATCH TV": "Watching TV", READ: "Reading", RELAX: "Relaxing",
  MEDITATE: "Meditating", WORK: "Working", "OUT HOME": "Out of the home", OTHER: "Something else", UNKNOWN: "Not sure",
};
export const activityName = (a) => ACTIVITY[a] || sentence(String(a || "").toLowerCase());

/** activity groups: the categories of the day lane, in a fixed order (never cycled) */
export const GROUPS = [
  ["SLEEP", "Sleep", "g-sleep"], ["FOOD", "Meals and cooking", "g-food"], ["HYGIENE", "Hygiene", "g-hygiene"],
  ["HOUSEWORK", "Housework", "g-housework"], ["MEDICATION", "Medication", "g-medication"], ["LEISURE", "Leisure", "g-leisure"],
  ["WORK", "Work", "g-work"], ["OUT HOME", "Out of the home", "g-out-home"], ["OTHER", "Other", "g-other"],
];
const GROUP = Object.fromEntries(GROUPS.map(([k, n, c]) => [k, { name: n, cls: c }]));
export const groupClass = (g) => (GROUP[g] || GROUP.OTHER).cls;
export const groupName = (g) => (GROUP[g] || GROUP.OTHER).name;

export const ROOMS = [["bedroom", "Bedroom"], ["bathroom", "Bathroom"], ["kitchen", "Kitchen"], ["living_room", "Living room"],
  ["study", "Study"], ["hallway", "Hallway"], ["out", "Out"]];
const ROOM = Object.fromEntries(ROOMS);
export const roomName = (r) => ROOM[r] || (r === "away" ? "Away" : r === "likely_out" ? "Probably out" : sentence(String(r || "").replace(/_/g, " ")));

/** where a resident is: "Bedroom", placed by Bluetooth or estimated */
export function place(loc) {
  if (!loc || !loc.value) return { text: "Not placed", how: "no room signal" };
  const v = loc.value;
  if (v === "away") return { text: "Out of the home", how: "the wristband is out of Bluetooth range" };
  if (v === "likely_out") return { text: "Probably out", how: "estimated from the street door and the hallway" };
  return { text: roomName(v), how: loc.provenance === "observed" ? "placed by Bluetooth" : "estimated" };
}

/** a routine by its window's local start, as the backend names it (views.routine_name) */
export function routineName(activity, startMin) {
  const m = ((startMin % 1440) + 1440) % 1440;
  if (activity === "EAT") return m < 660 ? "Breakfast" : m < 1020 ? "Lunch" : "Dinner";
  if (activity === "TAKE MEDS") return m < 720 ? "Morning dose" : m < 1080 ? "Afternoon dose" : "Evening dose";
  return activityName(activity);
}
export const routineWindow = (r) => `${clock(r.window_start_min)}–${clock(r.window_start_min + r.width_min)}`;

// ---- Sensors ----
const SENSOR_TYPE = { contact: "Door contact", illuminance: "Light sensor", movement: "Motion sensor", temphum: "Temperature and humidity",
  vibration: "Vibration sensor", power: "Power plug" };
export const sensorType = (t) => SENSOR_TYPE[t] || sentence(String(t || ""));
export const SENSOR_ICON = { contact: "door-closed", illuminance: "lightbulb", movement: "move", temphum: "thermometer", vibration: "vibrate", power: "plug" };

function baseName(s) {
  let o = String(s.object || s.id);
  o = o.replace(/^temp\/humidity/, "temperature and humidity");
  o = o.replace(/\s*\(uncertain\)/, "");
  o = o.replace(/^motion \((?:[a-z ]+), ([^)]+)\)$/, "motion, $1").replace(/^motion \(([^)]+)\)$/, (m, r) => (ROOMS.some(([, n]) => n.toLowerCase() === r) || r === "hall" ? "motion" : `motion, ${r}`));
  return sentence(o);
}
// sensors of the same kind in one room get a number: "Dining chair 1" to "Dining chair 4", "Bed 1" and "Bed 2"
const NUMBER = new Map();
export function setSensors(list) {
  const groups = new Map();
  for (const s of list || []) {
    const k = `${s.room}|${baseName(s)}`;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(s.id);
  }
  NUMBER.clear();
  for (const ids of groups.values()) {
    if (ids.length > 1) ids.sort((a, b) => a.localeCompare(b, "en", { numeric: true })).forEach((id, i) => NUMBER.set(id, i + 1));
  }
}
/** "Bed 1"; "Motion, sofa zone"; "Refrigerator door" */
export const sensorName = (s) => (NUMBER.has(s.id) ? `${baseName(s)} ${NUMBER.get(s.id)}` : baseName(s));
/** the dataset is not sure which object some sensors sit on */
export const sensorUnsure = (s) => /\(uncertain\)/.test(String(s?.object || ""));
export function sensorValue(s) {
  const v = s.values || {};
  const out = [];
  for (const [k, x] of Object.entries(v)) {
    const val = x && typeof x === "object" ? x.value : x;
    if (val == null) continue;
    if (k === "temperature") out.push(`${val.toFixed(1)} °C`);
    else if (k === "humidity") out.push(`${Math.round(val)}% humidity`);
    else if (k === "illuminance") out.push(`${Math.round(val)} lx`);
    else if (k === "power") out.push(`${val < 1 ? val.toFixed(1) : Math.round(val)} W`);
    else if (k === "movement") out.push(val === "clear" ? "no motion" : "motion");
    else out.push(String(val).replace(/_/g, " "));
  }
  return out.join(" · ");
}

// ---- Alerts ----
/** the backend's text with residents' names instead of ids, and time ranges with a dash */
export function alertText(a) {
  let t = String(a.text || "");
  t = t.replace(/^user(\d):\s*/, "").replace(/\buser(\d)\b/g, "Resident $1");
  t = t.replace(/(\d\d:\d\d)-(\d\d:\d\d)/g, "$1–$2");
  t = t.replace(/\bthe model\b/gi, "the twin");
  return sentence(t);
}
/** one of an alert's reasons: "model unsure for 16 min" reads "The twin was unsure for 16 min" */
export const reasonText = (r) => sentence(String(r || "").replace(/^model unsure\b/i, "the twin was unsure").replace(/\bthe model\b/gi, "the twin"));
/** a silent sensor in words: which one, since when, and the limit it passed */
export function sensorAlertText(a, s, limitS) {
  const what = s ? `The ${sensorName(s).toLowerCase()} sensor in the ${roomName(s.room).toLowerCase()}` : "A sensor";
  const since = a.since ? ` since ${day(a.since)}, ${time(a.since)}` : "";
  const lim = limitS ? ` That is longer than its limit of ${hours(limitS / 3600)}, a margin above its longest silence in the training days.` : "";
  return `${what} has not reported${since}.${lim}`;
}
export const alertTitle = (a) => sentence(a.label || a.title || "Alert");
export function alertKind(a) {
  if (a.kind === "sensor_stale" || a.sensor) return "sensor";
  if (a.activity === "TAKE MEDS" || /medication/.test(a.kind || "")) return "medication";
  if (a.activity === "EAT" || /meal/.test(a.kind || "")) return "meal";
  return "other";
}
const jumped = (a) => /jump/.test(`${a.outcome || ""} ${a.resolution || ""}`);
const runEnded = (a) => /run ended/.test(`${a.outcome || ""} ${a.resolution || ""}`);
/** how an alert ended, short: for lists */
export function outcomeText(a) {
  if (a.status === "active") return "Needs a look";
  if (jumped(a)) return "Closed by a jump of the replay";
  if (runEnded(a)) return "Closed when the replay started again";
  const o = String(a.outcome || a.resolution || a.status || "");
  return sentence(o.replace(/^expired: /, "expired, ").replace(/;/g, ","));
}
/** how an alert ended, in full: for the alert itself */
export function outcomeLong(a) {
  if (a.status === "active") return "It still needs a look.";
  if (jumped(a)) return "It was closed when the replay jumped to another time (a seek or the loop back to the start), not by anything in the home.";
  if (runEnded(a)) return "It was closed when its replay ended (the twin restarted, or the replay started again), not by anything in the home.";
  const r = String(a.resolution || a.outcome || a.status || "");
  return `${r.replace(/^expired: /, "").split(/;\s*/).map(sentence).join(". ")}.`;
}
