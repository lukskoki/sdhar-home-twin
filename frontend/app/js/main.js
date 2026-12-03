// The care portal: one calm care view, no sign-in. The app shell is a top bar (the name and the home
// clock) above the page, and the router. Pages live in pages/*.js. The resident page is the one people
// see; the alerts, home and validation pages are in no menu but still open by their address
// (#/alerts, #/home, #/validation). Each page renders into its own element and may return
// {navigate(route), update(state, push), destroy()}: navigate for a new address on the same page (another
// alert, the other resident), update for each live state the twin pushes.

import { $, esc, route, time, day, minutes } from "./core.js";
import { icon } from "./icons.js";
import { live, watchFeed, forget } from "./data.js";
import * as residents from "./pages/residents.js";
import * as alerts from "./pages/alerts.js";
import * as home from "./pages/home.js";
import * as validation from "./pages/validation.js";

const PAGES = { residents, alerts, home, validation };
const app = $("#app");
const ctx = { state: null, status: "connecting", feed: null, page: null, pageKey: "", seq: 0, stopLive: null, stopFeed: null };

// ---- the shell: a top bar with the name on the left and the home clock on the right ----
function shell() {
  if ($("#shell")) return;
  app.innerHTML = `
  <a class="skip-link" href="#main" data-skip>Skip to content</a>
  <div class="shell" id="shell">
    <header class="topbar">
      <a class="brand" href="#/residents/user1"><span class="brand-mark">${icon("house")}</span><span class="brand-name">Home Twin</span></a>
      <span class="spacer"></span>
      <div class="home-clock" id="home-clock" aria-live="polite"></div>
    </header>
    <main class="main" id="main" tabindex="-1"></main>
  </div>`;
  $("[data-skip]").onclick = (e) => { e.preventDefault(); $("#main").focus(); };
  clockLine();
}

// ---- the home clock: the twin's time, and whether the replay runs, on one line ("22:20 Sat 18 Jun · 60× speed") ----
function clockLine() {
  const el = $("#home-clock");
  if (!el) return;
  const s = ctx.state;
  let html;
  if (s && !s.now && ctx.status !== "offline") {
    // connected, but the twin has had no message yet: its clock has not started
    html = `${icon("clock")}<span>No data from the home yet</span>`;
  } else if (ctx.status === "offline" || !s) {
    html = `${icon("wifi-off")}<span>${ctx.status === "offline" ? "Not connected" : "Connecting"}</span>`;
  } else {
    const c = s.clock || {};
    const how = c.paused ? "paused" : c.speed && c.speed !== 1 ? `${Math.round(c.speed)}× speed` : "real time";
    const f = ctx.feed;
    // no message for a while (replay or broker down): the twin's time stands still, so say so
    const tail = f?.stalled
      ? `<span class="feed-stalled">${icon("triangle-alert")}no data for ${esc(waited(f.last_message_s_ago))}</span>`
      : `<span class="home-clock-how">${how}${ctx.status === "reconnecting" ? " · reconnecting" : ""}</span>`;
    html = `<span class="home-clock-time">${time(s.now)}</span><span class="home-clock-date">${esc(day(s.now))}</span><span class="home-clock-sep" aria-hidden="true">·</span>${tail}`;
  }
  if (el._html !== html) { el.innerHTML = html; el._html = html; }
}
const waited = (sec) => (sec == null ? "a while" : sec < 90 ? `${Math.round(sec)} s` : minutes(sec / 60));

function startLive() {
  if (ctx.stopLive) return;
  ctx.stopLive = live((s, push) => {
    ctx.state = s;
    clockLine();
    ctx.page?.update?.(s, push);
  }, (st) => { if (st !== ctx.status) { ctx.status = st; clockLine(); } });
  ctx.stopFeed = watchFeed((f) => { ctx.feed = f; clockLine(); });
}
function stopLive() {
  ctx.stopLive?.(); ctx.stopFeed?.();
  Object.assign(ctx, { stopLive: null, stopFeed: null, state: null, feed: null, status: "connecting" });
}
/** start again from the service: "Try again" on a page that did not load */
function reload() { forget(); stopLive(); render(true); }

// ---- the router: /app/ and #/ open Resident 1 ----
async function render(force = false) {
  const r = route();
  if (!r.parts.length || !PAGES[r.parts[0]]) { history.replaceState(null, "", "#/residents/user1"); return render(force); }
  shell();
  startLive();
  const name = r.parts[0];
  // the same page at a new address (another alert, the other resident): the page moves itself
  if (!force && name === ctx.pageKey && ctx.page?.navigate) { ctx.page.navigate(r); return; }

  // a new page: in its own element, so a slower earlier page can never write into this one
  const seq = ++ctx.seq;
  const moved = ctx.pageKey !== "";
  ctx.page?.destroy?.();
  ctx.page = null;
  ctx.pageKey = name;
  const main = $("#main");
  const root = document.createElement("div");
  root.className = `page page--${name}`;
  main.replaceChildren(root);
  if (moved) scrollTo(0, 0);
  let page;
  try {
    // banner: the pages still take one; it held the demo scenarios of the removed accounts, so it is empty
    page = (await PAGES[name].render(root, { route: r, banner: "" })) || {};
  } catch (e) {
    console.error(e);
    root.innerHTML = `<div class="content"><div class="panel state-error"><div class="empty-title">This page did not load</div><p class="muted">${esc(e.plain || "Something in the page broke. Try again, and if it stays, reload the browser tab.")}</p><button class="btn" type="button" data-reload>${icon("refresh-cw")}Try again</button></div></div>`;
    page = {};
  }
  if (seq !== ctx.seq) { page.destroy?.(); return; }
  ctx.page = page;
  // after a move, the keyboard and the screen reader start at the new page's title (rules 17)
  if (moved && !root.contains(document.activeElement)) ($(".page-title", root) || main).focus({ preventScroll: true });
}
document.addEventListener("click", (e) => { if (e.target.closest("[data-reload]")) reload(); });

window.addEventListener("hashchange", () => render());
render();
