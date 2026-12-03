// Small shared helpers: escaping, formatting in the home's time zone, the address (hash route and its
// parameters), the tooltip, dialogs and menus. Pure where it can be; nothing here calls the network.

export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

// ---- Time, in the home's zone (the server's idea of the day, never the computer's clock) ----
let TZ = "Europe/Madrid";
export const setZone = (tz) => { if (tz) TZ = tz; };
const fmtCache = new Map();
function fmt(opts) {
  const key = TZ + JSON.stringify(opts);
  if (!fmtCache.has(key)) fmtCache.set(key, new Intl.DateTimeFormat("en-GB", { timeZone: TZ, ...opts }));
  return fmtCache.get(key);
}
const parts = (iso, opts) => Object.fromEntries(fmt(opts).formatToParts(new Date(iso)).map((p) => [p.type, p.value]));

/** "22:20" */
export const time = (iso) => (iso ? fmt({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(iso)) : "");
// a date keeps its words on one line (never "24" at a line end and "Jun" on the next)
const keep = (s) => s.split(" ").join(" ");
/** "Wed 22 Jun" */
export const day = (iso) => (iso ? keep(fmt({ weekday: "short", day: "numeric", month: "short" }).format(new Date(iso))) : "");
/** "22 Jun" */
export const shortDay = (iso) => (iso ? keep(fmt({ day: "numeric", month: "short" }).format(new Date(iso))) : "");
/** "Wednesday 22 June" */
export const longDay = (iso) => (iso ? keep(fmt({ weekday: "long", day: "numeric", month: "long" }).format(new Date(iso))) : "");
/** the local date "2022-06-22" of a UTC time */
export function localDate(iso) {
  const p = parts(iso, { year: "numeric", month: "2-digit", day: "2-digit" });
  return `${p.year}-${p.month}-${p.day}`;
}
/** minutes after local midnight */
export function localMinute(iso) {
  const p = parts(iso, { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
  return Number(p.hour) * 60 + Number(p.minute) + Number(p.second) / 60;
}
/** a local date "2022-06-22" shown as "Wed 22 Jun" (noon UTC keeps it on that date in any zone near Europe) */
export const dateLabel = (d) => day(`${d}T12:00:00Z`);
export const dateShort = (d) => shortDay(`${d}T12:00:00Z`);
export function addDays(d, n) {
  const t = new Date(`${d}T12:00:00Z`);
  t.setUTCDate(t.getUTCDate() + n);
  return t.toISOString().slice(0, 10);
}
/** "21:26" from minutes after midnight (wraps past 24 h) */
export function clock(min) {
  const m = ((Math.round(min) % 1440) + 1440) % 1440;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

// ---- Numbers and durations ----
const nf = new Intl.NumberFormat("en-GB");
export const num = (n) => nf.format(Math.round(n));
export const pct = (x) => `${Math.round(x * 100)}%`;
/** "45 min", "5 h 40 min", "13 h" */
export function minutes(m) {
  if (m == null || Number.isNaN(m)) return "";
  const r = Math.round(m);
  if (r < 60) return `${r} min`;
  const h = Math.floor(r / 60), mm = r % 60;
  return mm ? `${h} h ${mm} min` : `${h} h`;
}
export const hours = (h) => minutes(h * 60);
/** "18 s ago", "44 min ago", "5 h ago", "3 days ago", measured on the twin's clock */
export function ago(seconds) {
  if (seconds == null) return "";
  if (seconds < 60) return `${Math.max(1, Math.round(seconds))} s ago`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 48 * 3600) return `${Math.round(seconds / 3600)} h ago`;
  return `${Math.round(seconds / 86400)} days ago`;
}
export const secondsBetween = (a, b) => (new Date(b) - new Date(a)) / 1000;
export const sentence = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
export const median = (xs) => {
  const v = xs.filter((x) => x != null).sort((a, b) => a - b);
  if (!v.length) return null;
  const i = Math.floor(v.length / 2);
  return v.length % 2 ? v[i] : (v[i - 1] + v[i]) / 2;
};

// ---- The address: "#/residents/user1?show=open" ----
export function route() {
  const raw = location.hash.replace(/^#/, "") || "/";
  const [path, query] = raw.split("?");
  return { parts: path.split("/").filter(Boolean).map(decodeURIComponent), params: new URLSearchParams(query || "") };
}
export function href(parts, params = {}) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v != null && v !== ""));
  const s = q.toString();
  return `#/${parts.map(encodeURIComponent).join("/")}${s ? `?${s}` : ""}`;
}
/** change what is shown without a new history entry (rules 7.4): filters and toggles */
export function replaceParams(changes) {
  const r = route();
  for (const [k, v] of Object.entries(changes)) (v == null || v === "") ? r.params.delete(k) : r.params.set(k, v);
  const q = r.params.toString();
  history.replaceState(null, "", `#/${r.parts.map(encodeURIComponent).join("/")}${q ? `?${q}` : ""}`);
}

// ---- Tooltip (one, shared) ----
export function showTip(html, x, y) {
  const tip = $("#tip");
  tip.innerHTML = html;
  tip.hidden = false;
  const r = tip.getBoundingClientRect();
  const left = Math.min(Math.max(8, x + 14), innerWidth - r.width - 8);
  const top = y + 16 + r.height > innerHeight - 8 ? y - r.height - 12 : y + 16;
  tip.style.left = `${left}px`;
  tip.style.top = `${Math.max(8, top)}px`;
}
export const hideTip = () => { $("#tip").hidden = true; };

// ---- Dialogs and menus: trap focus, close on Escape and on the scrim, give focus back ----
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select, textarea, [tabindex]:not([tabindex="-1"])';
function trap(box, e) {
  if (e.key !== "Tab") return;
  const f = $$(FOCUSABLE, box).filter((el) => el.offsetParent !== null);
  if (!f.length) return;
  const first = f[0], last = f[f.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
}

/** open a modal dialog; returns close(). `build(box, close)` fills it. */
export function openDialog(label, html, build) {
  const opener = document.activeElement;
  const scrim = document.createElement("div");
  scrim.className = "scrim";
  const box = document.createElement("div");
  box.className = "dialog";
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-modal", "true");
  box.setAttribute("aria-label", label);
  box.innerHTML = html;
  document.body.append(scrim, box);
  const onKey = (e) => { if (e.key === "Escape") close(); else trap(box, e); };
  function close() {
    document.removeEventListener("keydown", onKey);
    box.classList.add("leaving");
    scrim.classList.add("leaving");
    setTimeout(() => { box.remove(); scrim.remove(); }, matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 280);
    if (opener && opener.focus) opener.focus();
  }
  document.addEventListener("keydown", onKey);
  scrim.addEventListener("click", close);
  build?.(box, close);
  ($(FOCUSABLE, box) || box).focus();
  return close;
}

/** a menu that grows out of its button (upwards from the sidebar foot); arrows, Home, End, Escape */
export function openMenu(button, html, onPick) {
  closeMenus();
  const menu = document.createElement("div");
  menu.className = "menu";
  menu.setAttribute("role", "menu");
  menu.innerHTML = html;
  document.body.append(menu);
  const b = button.getBoundingClientRect();
  const m = { width: menu.offsetWidth, height: menu.offsetHeight };   // its layout size: the opening animation scales it
  const left = Math.min(b.left, innerWidth - m.width - 12);
  const up = b.top - m.height - 8 > 8;
  menu.style.left = `${Math.max(12, left)}px`;
  menu.style.top = `${up ? b.top - m.height - 8 : b.bottom + 8}px`;
  menu.style.transformOrigin = up ? "bottom left" : "top left";
  button.setAttribute("aria-expanded", "true");
  const items = $$('[role="menuitem"], [role="menuitemradio"]', menu);
  items[0]?.focus();
  const onKey = (e) => {
    const i = items.indexOf(document.activeElement);
    if (e.key === "Escape") { e.preventDefault(); close(); button.focus(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
    else if (e.key === "Home") { e.preventDefault(); items[0].focus(); }
    else if (e.key === "End") { e.preventDefault(); items[items.length - 1].focus(); }
    else if (e.key === "Tab") close();
  };
  const onDown = (e) => { if (!menu.contains(e.target) && e.target !== button && !button.contains(e.target)) close(); };
  function close() {
    document.removeEventListener("keydown", onKey);
    document.removeEventListener("pointerdown", onDown);
    menu.remove();
    button.setAttribute("aria-expanded", "false");
  }
  menu.addEventListener("click", (e) => {
    const it = e.target.closest('[role="menuitem"], [role="menuitemradio"]');
    if (!it) return;
    close();
    onPick?.(it.dataset.action, it);
  });
  document.addEventListener("keydown", onKey);
  setTimeout(() => document.addEventListener("pointerdown", onDown));
  closeMenus.current = close;
  return close;
}
export function closeMenus() { closeMenus.current?.(); closeMenus.current = null; }

/** replace an element's content only when it changed, and keep the keyboard focus on the same control
    (by its data-key, else its place among the links and buttons), so a live update never takes it away */
export function patch(el, html) {
  if (!el || el._html === html) return false;
  const a = document.activeElement;
  const inside = a && a !== el && el.contains(a);
  const key = inside ? a.dataset?.key : null;
  const idx = inside && !key ? $$("a, button", el).indexOf(a) : -1;
  el.innerHTML = html;
  el._html = html;
  if (key) $(`[data-key="${CSS.escape(key)}"]`, el)?.focus({ preventScroll: true });
  else if (idx >= 0) $$("a, button", el)[idx]?.focus({ preventScroll: true });
  return true;
}

/** keep a callback in step with an element's width */
export function onWidth(el, fn) {
  let w = 0;
  const ro = new ResizeObserver(([e]) => {
    const nw = Math.round(e.contentRect.width);
    if (nw && nw !== w) { w = nw; fn(nw); }
  });
  ro.observe(el);
  return () => ro.disconnect();
}
