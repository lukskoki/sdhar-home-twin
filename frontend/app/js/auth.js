// Demo accounts (rules 15: on demo deployments only). The backend has no sign-in yet, so the accounts are
// checked in this browser; the sign-in page says so.

export const ACCOUNTS = [
  {
    id: "carer", username: "carer", password: "carer", name: "Lucía Moreno", initials: "LM",
    role: "Carer, evening shift", group: "Care team",
    situation: "You are on the evening shift for both residents",
    finds: "Their alerts, what they do now, their day, the last 12 days and the twin's validation",
    scenarios: false,
  },
  {
    id: "engineer", username: "engineer", password: "engineer", name: "Pablo Ruiz", initials: "PR",
    role: "Twin engineer", group: "Twin team",
    situation: "You look after the digital twin and its sensors",
    finds: "Everything a carer sees, plus the demo scenarios that show the app with no data or while data arrives",
    scenarios: true,
  },
];

const KEY = "care.account";
const local = (() => { try { return window.localStorage; } catch { return null; } })();

export function account() {
  let id = null;
  try { id = local?.getItem(KEY); } catch { /* signed out */ }
  return ACCOUNTS.find((a) => a.id === (id || signIn.current)) || null;
}
export function signIn(id) {
  try { local?.setItem(KEY, id); } catch { /* the session lasts until the page reloads */ }
  signIn.current = id;
}
export function signOut() {
  try { local?.removeItem(KEY); } catch { /* nothing stored */ }
  signIn.current = null;
}

/** check typed details; returns {account} or {field, error} with what to do */
export function check(username, password) {
  const u = String(username || "").trim().toLowerCase();
  if (!u) return { field: "username", error: "Type your username, for example carer." };
  const a = ACCOUNTS.find((x) => x.username === u);
  if (!a) return { field: "username", error: `There is no account called "${u}". Use carer or engineer, or pick a demo account below.` };
  if (!password) return { field: "password", error: "Type your password." };
  if (password !== a.password) return { field: "password", error: `That is not the password for ${u}. On this demo it is the same as the username.` };
  return { account: a };
}
