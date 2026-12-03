// The alerts inbox on the left (design B): what needs a look, the routines being watched now and earlier
// alerts, with filters in the address. Shared by the residents page and the alerts page.

import { esc, href, replaceParams, patch } from "./core.js";
import { icon } from "./icons.js";
import { FILTERS } from "./model.js";

const GROUPS = [["now", "Needs a look"], ["watching", "Being watched now"], ["earlier", "Earlier"]];

/** el: the <aside>; items from model.inboxItems; selected: the open item's id. Redraws only what changed,
    so a live update keeps the list's scroll and the keyboard focus. */
export function renderInbox(el, items, { filter = "all", selected = null, onFilter } = {}) {
  const f = FILTERS.find(([k]) => k === filter) || FILTERS[0];
  const shown = items.filter(f[2]);
  const counts = Object.fromEntries(FILTERS.map(([k, , fn]) => [k, items.filter(fn).length]));
  const chips = FILTERS.filter(([k]) => k === "all" || k === "open" || counts[k] > 0 || k === f[0]).map(([k, n]) =>
    `<button class="chip" type="button" data-filter="${k}" data-key="f-${k}" aria-pressed="${k === f[0]}">${k === f[0] ? icon("check") : ""}${esc(n)} <span class="num">${counts[k]}</span></button>`).join("");
  const body = GROUPS.map(([g, title]) => {
    const rows = shown.filter((i) => i.group === g);
    if (!rows.length) return "";
    return `<h3 class="inbox-group label-caps">${esc(title)}</h3><ul role="list">${rows.map((i) => row(i, i.id === selected, f[0])).join("")}</ul>`;
  }).join("");
  patch(el, `
    <div class="inbox-head">
      <h2 class="panel-title">Alerts</h2>
      <div class="cluster" role="group" aria-label="Show">${chips}</div>
    </div>
    ${body || `<div class="inbox-empty"><div class="empty"><div class="empty-title">${f[0] === "all" ? "No alerts yet" : `No ${esc(f[1].toLowerCase())} alerts`}</div><p>Alerts appear when a meal or a dose is not seen in its usual window, or when a sensor stops reporting.</p></div></div>`}`);
  el.querySelectorAll("[data-filter]").forEach((b) => {
    b.onclick = () => {
      replaceParams({ show: b.dataset.filter === "all" ? null : b.dataset.filter });
      onFilter?.(b.dataset.filter);
    };
  });
}

function row(i, on, filter) {
  return `<li><a class="inbox-item" data-key="i-${esc(i.id)}" href="${href(["alerts", i.id], { show: filter === "all" ? null : filter })}"${on ? ' aria-current="true"' : ""}>
    <span class="status-icon status-icon--${i.tone}">${icon(i.icon)}</span>
    <span class="inbox-text"><span class="row-title">${esc(i.title)}</span><span class="row-sub">${esc(i.who)} · ${esc(i.sub)}</span></span>
    <span class="inbox-when">${esc(i.when)}</span>
  </a></li>`;
}
