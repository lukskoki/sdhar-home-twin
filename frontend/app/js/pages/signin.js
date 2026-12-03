// Sign-in: a full-window flow (rules 7.5 and 15), one card on the page background, the logo top left.

import { $ } from "../core.js";
import { icon } from "../icons.js";
import { check, signIn } from "../auth.js";

export function render(app, { onSignedIn, demoAccounts }) {
  app.innerHTML = `
  <div class="flow">
    <header class="flow-top"><span class="brand"><span class="brand-mark">${icon("house")}</span><span class="brand-name">Home Twin<span>Care portal</span></span></span></header>
    <main class="flow-main" id="main">
      <div class="flow-card">
        <div>
          <h1 class="dialog-title">Sign in to see the residents</h1>
          <p class="muted signin-lead">Their alerts, what they do now and how their days went, from the home's digital twin.</p>
        </div>
        <form id="signin" novalidate>
          <div class="field">
            <label for="username">Username</label>
            <input class="input" id="username" name="username" autocomplete="username" autocapitalize="none" spellcheck="false" aria-describedby="username-error">
            <div class="field-error" id="username-error" hidden></div>
          </div>
          <div class="field">
            <label for="password">Password</label>
            <input class="input" id="password" name="password" type="password" autocomplete="current-password" aria-describedby="password-error">
            <div class="field-error" id="password-error" hidden></div>
          </div>
          <button class="btn btn--primary btn--block" type="submit">Sign in</button>
        </form>
        <div class="or">or</div>
        <button class="btn btn--block" type="button" id="demo">${icon("users")}Try a demo account</button>
        <p class="note">This is a demo: accounts are checked in this browser, not by a server.</p>
      </div>
    </main>
    <footer class="flow-foot">A digital twin of a two-person home, replayed from the SDHAR-HOME dataset.</footer>
  </div>`;
  const form = $("#signin");
  const show = (field, msg) => {
    for (const f of ["username", "password"]) {
      const input = $(`#${f}`), err = $(`#${f}-error`);
      const on = f === field;
      input.setAttribute("aria-invalid", "false");
      if (on) { void input.offsetWidth; input.setAttribute("aria-invalid", "true"); }   // the nudge plays on every try
      err.hidden = !on;
      err.textContent = on ? msg : "";
    }
    if (field) $(`#${field}`).focus();
  };
  for (const f of ["username", "password"]) {
    $(`#${f}`).addEventListener("input", () => { if ($(`#${f}`).getAttribute("aria-invalid") === "true") { $(`#${f}`).setAttribute("aria-invalid", "false"); $(`#${f}-error`).hidden = true; } });
  }
  form.onsubmit = (e) => {
    e.preventDefault();
    const res = check(form.username.value, form.password.value);
    if (res.error) { show(res.field, res.error); return; }
    signIn(res.account.id);
    onSignedIn();
  };
  $("#demo").onclick = () => demoAccounts();
  $("#username").focus();
  document.title = "Sign in · Home Twin";
}
