// The care portal: sign-in, the app shell (sidebar, home clock, person menu, theme) and the router.
// Pages live in pages/*.js. Each renders into its own element and may return
// {navigate(route), update(state, push), destroy()}: navigate for a new address on the same page (another
// alert, the other resident), update for each live state the twin pushes.

import { $, $$, esc, route, time, day, minutes, openMenu, openDialog } from "./core.js";
import { icon } from "./icons.js";
import { account, signOut, signIn, ACCOUNTS } from "./auth.js";
import { live, watchFeed, scenario, setScenario, SCENARIOS, forget } from "./data.js";
import * as signin from "./pages/signin.js";
import * as residents from "./pages/residents.js";
import * as alerts from "./pages/alerts.js";
import * as home from "./pages/home.js";
import * as validation from "./pages/validation.js";

const PAGES = { residents, alerts, home, validation };
const app = $("#app");
const ctx = { state: null, status: "connecting", feed: null, page: null, pageKey: "", seq: 0, stopLive: null, stopFeed: null };

// ---- theme: the person's choice, else the system's (rules 4.3) ----
const THEME_KEY = "care.theme";
function storedTheme() { try { return localStorage.getItem(THEME_KEY); } catch { return null; } }
function applyTheme(t) {
  document.documentElement.dataset.theme = t;
  const b = $("#theme");
  if (b) {
    b.innerHTML = icon(t === "dark" ? "sun" : "moon");
    b.setAttribute("aria-label", t === "dark" ? "Switch to light theme" : "Switch to dark theme");
  }
}
applyTheme(storedTheme() || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
function toggleTheme() {
  const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  try { localStorage.setItem(THEME_KEY, t); } catch { /* kept for this page only */ }
  applyTheme(t);
}

// ---- the shell ----
function shell(acc) {
  if ($("#shell")?.dataset.account === acc.id) return;
  app.innerHTML = `
  <a class="skip-link" href="#main" data-skip>Skip to content</a>
  <div class="shell" id="shell" data-account="${acc.id}">
    <aside class="sidebar" id="sidebar" aria-label="Main">
      <a class="brand" href="#/residents/user1">${brand()}</a>
      <div class="home-clock" id="home-clock"></div>
      <nav class="nav" aria-label="Pages">
        <a class="nav-link" data-nav="residents" href="#/residents/user1">${icon("users")}<span>Residents</span></a>
        <a class="nav-link" data-nav="alerts" href="#/alerts">${icon("bell")}<span>Alerts</span><span class="counter" id="nav-count" hidden></span></a>
        <a class="nav-link" data-nav="home" href="#/home">${icon("house")}<span>Home and sensors</span></a>
        <div class="nav-group label-caps">Evaluation</div>
        <a class="nav-link" data-nav="validation" href="#/validation">${icon("gauge")}<span>Validation</span></a>
      </nav>
      <div class="sidebar-foot">
        <button class="person" id="person" type="button" aria-haspopup="menu" aria-expanded="false">
          <span class="avatar">${esc(acc.initials)}</span>
          <span class="person-text"><span class="person-name">${esc(acc.name)}</span><span class="person-role">${esc(acc.role)}</span></span>
        </button>
        <button class="icon-btn" id="theme" type="button"></button>
      </div>
    </aside>
    <div class="menu-scrim" id="menu-scrim"></div>
    <header class="topbar">
      <button class="icon-btn" id="menu-btn" type="button" aria-label="Open the menu" aria-expanded="false" aria-controls="sidebar">${icon("menu")}</button>
      <a class="brand" href="#/residents/user1">${brand()}</a>
      <span class="spacer"></span>
    </header>
    <main class="main" id="main" tabindex="-1"></main>
  </div>`;
  ctx.pageKey = "";
  applyTheme(document.documentElement.dataset.theme);
  $("#theme").onclick = toggleTheme;
  $("#person").onclick = (e) => personMenu(e.currentTarget, acc);
  $("#menu-btn").onclick = () => phoneMenu(!$("#shell").classList.contains("menu-open"));
  $("#menu-scrim").onclick = () => phoneMenu(false);
  $("#sidebar").addEventListener("click", (e) => { if (e.target.closest(".nav-link, .brand")) phoneMenu(false); });
  $("[data-skip]").onclick = (e) => { e.preventDefault(); $("#main").focus(); };
  clockLine();
  navCount();
}
const brand = () => `<span class="brand-mark">${icon("house")}</span><span class="brand-name">Home Twin<span>Care portal</span></span>`;

function phoneMenu(open) {
  if (!$("#shell")) return;
  $("#shell").classList.toggle("menu-open", open);
  $("#menu-btn").setAttribute("aria-expanded", String(open));
  $("#menu-btn").setAttribute("aria-label", open ? "Close the menu" : "Open the menu");
  // while the menu is open, the page behind it cannot be reached (the focus stays in the menu)
  for (const el of [$(".skip-link"), $(".topbar"), $("#main")]) el?.toggleAttribute("inert", open);
  if (open) $("#sidebar .nav-link")?.focus();
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && $("#shell")?.classList.contains("menu-open")) { phoneMenu(false); $("#menu-btn").focus(); } });
// a window widened past the phone layout closes the phone menu, so nothing stays inert
matchMedia("(max-width: 960px)").addEventListener("change", (e) => { if (!e.matches && $("#shell")?.classList.contains("menu-open")) phoneMenu(false); });

function personMenu(btn, acc) {
  const sc = scenario();
  const scen = acc.scenarios ? `<div class="menu-sep"></div><div class="menu-label label-caps">Show the app with</div>${SCENARIOS.map(([k, n]) =>
    `<button class="menu-item" role="menuitemradio" aria-checked="${k === sc}" data-action="scenario:${k}">${k === sc ? icon("check", "check") : icon("chart-line")}${esc(n)}</button>`).join("")}` : "";
  openMenu(btn, `
    <div class="menu-head"><div class="strong">${esc(acc.name)}</div><div class="note">${esc(acc.role)} · demo account</div></div>
    <button class="menu-item" role="menuitem" data-action="switch">${icon("users")}Switch demo account</button>
    ${scen}
    <div class="menu-sep"></div>
    <button class="menu-item" role="menuitem" data-action="signout">${icon("log-out")}Sign out</button>`, (action) => {
    if (action === "signout") { signOut(); setScenario("live"); location.hash = "#/sign-in"; render(); }
    else if (action === "switch") demoAccounts();
    else if (action?.startsWith("scenario:")) { setScenario(action.split(":")[1]); reload(); }
  });
}

/** one dialog of demo accounts in groups, each a large row; one click signs in (rules 15) */
export function demoAccounts() {
  const groups = [...new Set(ACCOUNTS.map((a) => a.group))];
  openDialog("Try a demo account", `
    <button class="icon-btn icon-btn--quiet dialog-close" type="button" aria-label="Close" data-close>${icon("x")}</button>
    <h2 class="dialog-title">Try a demo account</h2>
    <p class="muted mt-6">Each account sees the same home, replayed from the SDHAR-HOME dataset.</p>
    <div class="mt-20">${groups.map((g) => `<div class="account-group"><div class="label-caps">${esc(g)}</div>${ACCOUNTS.filter((a) => a.group === g).map((a) => `
      <button class="account-row" type="button" data-account="${a.id}">
        <span class="avatar">${esc(a.initials)}</span>
        <span class="row-main"><span class="row-title">${esc(a.name)}, ${esc(a.role.toLowerCase())}</span>
        <span class="row-sub">${esc(a.situation)}. You will find: ${esc(a.finds.toLowerCase())}.</span></span>
        ${icon("chevron-right")}
      </button>`).join("")}</div>`).join("")}</div>`, (box, close) => {
    box.querySelector("[data-close]").onclick = close;
    box.addEventListener("click", (e) => {
      const row = e.target.closest("[data-account]");
      if (!row) return;
      signIn(row.dataset.account);
      close();
      location.hash = "#/residents/user1";
      render(true);
    });
  });
}

// ---- the home clock: the twin's time, and whether the replay runs ----
function clockLine() {
  const el = $("#home-clock");
  if (!el) return;
  const s = ctx.state;
  let html;
  if (s && !s.now && ctx.status !== "offline") {
    // connected, but the twin has had no message yet: its clock has not started
    html = `<div class="home-clock-time">${icon("clock")}<span>No data yet</span></div><div class="note">Waiting for the replay to send the home's readings</div>`;
  } else if (ctx.status === "offline" || !s) {
    html = `<div class="home-clock-time">${icon("wifi-off")}${ctx.status === "offline" ? "Not connected" : "Connecting"}</div><div class="note">${ctx.status === "offline" ? "The twin's service does not answer" : "Reading the twin's state"}</div>`;
  } else {
    const c = s.clock || {};
    const how = c.paused ? "Replay paused" : c.speed && c.speed !== 1 ? `Replay running at ${Math.round(c.speed)}× speed` : "Replay running";
    const f = ctx.feed;
    // no message for a while (replay or broker down): the twin's time stands still, so say so
    const line = f?.stalled
      ? `<div class="note feed-stalled">${icon("triangle-alert")}<span>No data from the home for ${esc(waited(f.last_message_s_ago))}</span></div>`
      : `<div class="note">${how}${ctx.status === "reconnecting" ? " · reconnecting" : ""}</div>`;
    html = `<div class="home-clock-time">${icon("clock")}<span>${time(s.now)}</span><span class="home-clock-date">${esc(day(s.now))}</span></div>${line}`;
  }
  if (el._html !== html) { el.innerHTML = html; el._html = html; }
}
const waited = (sec) => (sec == null ? "a while" : sec < 90 ? `${Math.round(sec)} s` : minutes(sec / 60));
function navCount() {
  const el = $("#nav-count");
  if (!el) return;
  const n = ctx.state?.alerts?.length || 0;
  if (String(n) !== el.textContent) { el.textContent = n; el.classList.remove("bump"); void el.offsetWidth; el.classList.add("bump"); }
  el.hidden = !n;
  el.setAttribute("aria-label", `${n} alert${n === 1 ? "" : "s"} need a look`);
}

function startLive() {
  if (ctx.stopLive) return;
  ctx.stopLive = live((s, push) => {
    ctx.state = s;
    clockLine();
    navCount();
    ctx.page?.update?.(s, push);
  }, (st) => { if (st !== ctx.status) { ctx.status = st; clockLine(); } });
  ctx.stopFeed = watchFeed((f) => { ctx.feed = f; clockLine(); });
}
function stopLive() {
  ctx.stopLive?.(); ctx.stopFeed?.();
  Object.assign(ctx, { stopLive: null, stopFeed: null, state: null, feed: null, status: "connecting" });
}
/** start again from the service: after a scenario change, or "Try again" on a page that did not load */
function reload() { forget(); stopLive(); render(true); }

// ---- the router ----
async function render(force = false) {
  const acc = account();
  const r = route();
  if (!acc) {
    stopLive();
    ctx.page?.destroy?.();
    ctx.page = null; ctx.pageKey = "";
    if (r.parts[0] !== "sign-in") history.replaceState(null, "", "#/sign-in");
    signin.render(app, { demoAccounts, onSignedIn: () => { location.hash = "#/residents/user1"; render(true); } });
    return;
  }
  if (!r.parts.length || r.parts[0] === "sign-in" || !PAGES[r.parts[0]]) { history.replaceState(null, "", "#/residents/user1"); return render(force); }
  shell(acc);
  startLive();
  const name = r.parts[0];
  const key = `${name}|${acc.id}|${scenario()}`;
  $$(".nav-link").forEach((a) => (a.dataset.nav === name ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  // the same page at a new address (another alert, the other resident): the page moves itself
  if (!force && key === ctx.pageKey && ctx.page?.navigate) { ctx.page.navigate(r); return; }

  // a new page: in its own element, so a slower earlier page can never write into this one
  const seq = ++ctx.seq;
  const moved = ctx.pageKey !== "";
  ctx.page?.destroy?.();
  ctx.page = null;
  ctx.pageKey = key;
  const main = $("#main");
  const root = document.createElement("div");
  root.className = "page";
  main.replaceChildren(root);
  if (moved) scrollTo(0, 0);
  const banner = scenario() === "live" ? "" : scenarioBanner();
  let page;
  try {
    page = (await PAGES[name].render(root, { route: r, account: acc, banner })) || {};
  } catch (e) {
    console.error(e);
    root.innerHTML = `<div class="content">${banner}<div class="panel state-error"><div class="empty-title">This page did not load</div><p class="muted">${esc(e.plain || "Something in the page broke. Try again, and if it stays, reload the browser tab.")}</p><button class="btn" type="button" data-reload>${icon("refresh-cw")}Try again</button></div></div>`;
    page = {};
  }
  if (seq !== ctx.seq) { page.destroy?.(); return; }
  ctx.page = page;
  // after a move, the keyboard and the screen reader start at the new page's title (rules 17)
  if (moved && !root.contains(document.activeElement)) ($(".page-title", root) || main).focus({ preventScroll: true });
}
function scenarioBanner() {
  const [, n, d] = SCENARIOS.find(([k]) => k === scenario());
  return `<div class="notice notice--warn" role="status">${icon("info")}<div class="notice-body"><strong>Demo scenario: ${esc(n.toLowerCase())}.</strong> ${esc(d)}. Nothing here is live.</div><button class="btn btn--small" type="button" data-live>Back to live data</button></div>`;
}
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-live]")) { setScenario("live"); reload(); }
  else if (e.target.closest("[data-reload]")) reload();
});

window.addEventListener("hashchange", () => render());
render();
