"""The twin as one constituent system of a care system of systems: a PROPOSED use case, not a working
integration (GET /api/sos, and GET /api/sos/view for people). No partner system is connected; the
document says so at the top and for each partner.

describe() is pure: it takes what the running twin has now (its state view, its rules version, its
alerts and stored days, its routes) and returns the descriptor. Its top-level keys are stable:

  status        "proposed - no partner system is connected"
  system        the twin: id, name, kind (a digital shadow: alerts go to a human, nothing is actuated),
                rules_version and model_version as the running twin has them, and the interfaces it
                already has (its MQTT topics under {prefix}/twin/..., its REST routes)
  principles    what every exchange keeps (provenance, confidence, no dataset labels, the human decides,
                least data per partner, each partner keeps its own operation and owner)
  constituents  the proposed partner systems: what each would consume from the twin, what it could
                provide back, and over which interface
  exchanges     example messages built from the twin's real outputs now (the latest alert, one stored
                day, the health summary); where none exists yet, the payload says so instead of a number
  emergent      what only the combination achieves
  open_issues   what has to be settled before any of this could run

The dataset's activity labels never appear here: an exchange copies only the fields a partner needs,
and the alert's carer name for itself is not one of them (a test checks the whole document).
"""
from __future__ import annotations

import json
from pathlib import Path

VIEW_TEMPLATE = Path(__file__).with_name("sos_view.html")
STATUS = "proposed - no partner system is connected"
PROPOSED = "proposed"
SYSTEM_ID = "sdhar-home-twin"
TOP_LEVEL_KEYS = ("status", "system", "principles", "constituents", "exchanges", "emergent", "open_issues")

# the fields of an alert a partner gets (views.alert has more: the twin's own bookkeeping)
ALERT_FIELDS = ("id", "kind", "severity", "title", "text", "confidence", "reasons", "user", "activity",
                "since", "deadline", "raised_at", "status", "resolved_at", "resolution")
# the care metrics a GP would read, and the fields of each that keep its provenance
GP_METRICS = ("sleep", "meals", "medication", "night_bathroom_visits", "time_out_of_home")
METRIC_FIELDS = ("value", "unit", "source", "provenance", "unobserved_share", "note")
FULL_DAY = 0.9   # coverage of a day the twin saw well enough to show as the example (as the trends' filled points)


def twin_topics(prefix: str) -> list[dict]:
    """The MQTT topics the twin already publishes (backend/publish.py, docs/mqtt.md)."""
    b = f"{prefix}/twin"
    return [
        {"topic": f"{b}/residents/{{user}}/state", "retained": True, "what": "where the resident is and the model's estimate, every simulated minute"},
        {"topic": f"{b}/health", "retained": True, "what": "data quality: open causes (house gap, ambient outage) and stale sensors"},
        {"topic": f"{b}/alerts", "retained": False, "what": "one message per alert raised, resolved or closed"},
        {"topic": f"{b}/alerts/active", "retained": True, "what": "the active alerts, whenever they change"},
        {"topic": f"{b}/metrics/{{user}}/{{date}}", "retained": True, "what": "a day's care metrics, whenever the stored day changes"},
    ]


def partner_topic(prefix: str, partner: str, what: str) -> str:
    """A topic a partner would publish back on: proposed, not in the broker's ACL today."""
    return f"{prefix}/partners/{partner}/{what}"


def constituents(prefix: str) -> list[dict]:
    b = f"{prefix}/twin"
    return [
        {"id": "gp-ehr", "name": "GP practice / electronic health record", "owner": "the resident's GP practice",
         "consumes": ["the stored daily care metrics (sleep, meals, doses, night bathroom visits, time out of the home), each with its provenance and unobserved share",
                      "the alert history, for a consultation"],
         "provides": ["changes to the care plan that move a routine (a new dose time), so the twin watches the right window"],
         "interface": {"consumes": {"route": "GET /api/metrics?user={user}&from={date}&to={date}"},
                       "provides": {"topic": partner_topic(prefix, "gp-ehr", "care-plan/{user}")}},
         "status": PROPOSED},
        {"id": "pharmacy-dispenser", "name": "Pharmacy / smart pill dispenser", "owner": "the pharmacy, or the dispenser's service provider",
         "consumes": ["'dose not confirmed' alerts only", "the dose windows the twin watches"],
         "provides": ["the dispenser's log: when a compartment was opened, per resident and dose"],
         "interface": {"consumes": {"topic": f"{b}/alerts", "filter": "kind = medication_not_confirmed"},
                       "provides": {"topic": partner_topic(prefix, "pharmacy-dispenser", "{user}/dispensed")}},
         "status": PROPOSED},
        {"id": "homecare-agency", "name": "Home-care agency planning", "owner": "the home-care agency",
         "consumes": ["routine alerts (meal or dose not confirmed) and their outcome", "a daily summary per resident"],
         "provides": ["the visit plan and each visit's outcome, so a visit explains time out of the home or a missed routine"],
         "interface": {"consumes": {"route": "GET /api/alerts/history?user={user}&from={date}"},
                       "provides": {"topic": partner_topic(prefix, "homecare-agency", "{user}/visits")}},
         "status": PROPOSED},
        {"id": "alarm-centre", "name": "Alarm centre (personal emergency response)", "owner": "the alarm-centre operator",
         "consumes": ["the active alerts", "the twin's health: when it cannot observe the home, it cannot raise alerts either"],
         "provides": ["the outcome of a call (resident reached, nobody answered, help sent)"],
         "interface": {"consumes": {"topic": f"{b}/alerts/active"},
                       "provides": {"topic": partner_topic(prefix, "alarm-centre", "{user}/calls")}},
         "note": "the twin is not an emergency system: its alerts come after a routine's window has passed",
         "status": PROPOSED},
        {"id": "family-app", "name": "Family app", "owner": "the resident's family (an app run by the care provider)",
         "consumes": ["at home or out, and the activity group now, with how sure the twin is; never sensor values"],
         "provides": ["planned outings with the resident, which explain time out of the home"],
         "interface": {"consumes": {"topic": f"{b}/residents/{{user}}/state", "fields": ["location_label", "estimate.group", "estimate.confidence", "observability"]},
                       "provides": {"topic": partner_topic(prefix, "family-app", "{user}/outings")}},
         "status": PROPOSED},
        {"id": "municipality", "name": "Municipality (social services statistics)", "owner": "the municipality",
         "consumes": ["aggregated, anonymised statistics only (for example alerts per kind per month over many homes); nothing per resident"],
         "provides": ["nothing per resident"],
         "interface": {"consumes": {"route": "proposed: an aggregate export over many twins, not one home"}},
         "status": PROPOSED},
    ]


def principles() -> list[dict]:
    return [
        {"id": "provenance", "text": "Every value carries its provenance: observed (it came from a sensor message), estimated (inferred by the activity model or a rule) or unknown. Missing data is never sent as 0: it is null with the reason, and a count with unobserved time is 'at least'."},
        {"id": "confidence", "text": "Every estimate carries the model's confidence, and every alert its confidence (normal or low) with the reasons."},
        {"id": "no-dataset-labels", "text": "The dataset's activity labels are for evaluation inside the twin only and never leave it: no exchange carries them."},
        {"id": "human-decides", "text": "The twin is a digital shadow: an alert goes to a person, who decides. Neither the twin nor a partner acts on the home or the resident automatically."},
        {"id": "least-data", "text": "Each partner gets only the fields it needs, enforced like the broker's per-service ACL (docs/broker.md): one login and one topic set per partner."},
        {"id": "independence", "text": "Each partner keeps its own operation and its own owner (operational and managerial independence): the twin works without any of them, and none depends on the twin to do its own job."},
    ]


def emergent() -> list[dict]:
    return [
        {"id": "dose-cross-check", "needs": [SYSTEM_ID, "pharmacy-dispenser", "homecare-agency"],
         "what": "A 'dose not confirmed' alert is checked against the dispenser's log before a carer is sent: a compartment opened in the window means the dose was likely taken and the model missed it; a closed one makes the alert stronger."},
        {"id": "visit-planning", "needs": [SYSTEM_ID, "homecare-agency"],
         "what": "The agency plans visits from the routine alerts of the last days, and a visit's outcome explains the twin's time out of the home or a missed meal, instead of raising another alert."},
        {"id": "trend-for-gp", "needs": [SYSTEM_ID, "gp-ehr", "family-app"],
         "what": "Weeks of sleep, meals and night bathroom visits with their provenance reach the GP together with the family's planned outings, so a change in routine can be told apart from a holiday."},
    ]


def open_issues() -> list[dict]:
    return [
        {"id": "consent-gdpr", "issue": "Consent and GDPR: health data of a resident at home (special category, art. 9). Who asks for consent per partner, how it is withdrawn, the legal basis of each exchange and how long each partner keeps the data."},
        {"id": "liability", "issue": "Who is liable for an alert that was wrong, late or missing: the twin's operator, the model's provider, or the partner who acted (or did not act) on it."},
        {"id": "contract-versioning", "issue": "Versioning of the contract: the topics and fields here change with the twin (rules_version, model_version). Partners need a versioned schema, a deprecation period and a way to say which version they read."},
        {"id": "partner-fidelity", "issue": "Fidelity of a partner's data: a dispenser log or a visit record can be late, wrong or missing too. The twin would need the same provenance and gap rules for what partners send as for its own sensors."},
    ]


def _alert_payload(a: dict, event: str | None = None) -> dict:
    out = {k: a.get(k) for k in ALERT_FIELDS}
    return {"event": event or ("raised" if a.get("status") == "active" else a.get("status")), **out, "run_id": a.get("run_id")}


def _latest_alert(state: dict, recent: list[dict], history: list[dict], kind: str | None = None) -> dict | None:
    """The newest alert the twin has (active now, recently resolved, else the stored history), of a kind."""
    pool = [*state.get("alerts", []), *recent, *history]
    pool = [a for a in pool if kind is None or a.get("kind") == kind]
    return max(pool, key=lambda a: a.get("raised_at") or "", default=None)


def _day_payload(row: dict) -> dict:
    m = row.get("metrics") or {}
    return {"user": row["user"], "date": row["date"], "coverage": row.get("coverage"),
            "metrics": {k: {f: m[k].get(f) for f in METRIC_FIELDS} for k in GP_METRICS if k in m}}


def _health_payload(state: dict) -> dict:
    h = state.get("health") or {}
    return {"ts": state.get("now"), "run_id": state.get("run_id"),
            "causes": [{"kind": c.get("kind"), "text": c.get("text"), "start": c.get("start")} for c in h.get("causes", [])],
            "stale_sensors": list(h.get("stale_sensors", [])),
            "residents": [{"user": r.get("user"), "observability": r.get("observability"),
                           "location": r.get("location_label")} for r in state.get("residents", [])]}


def exchanges(state: dict, recent: list[dict], history: list[dict], days: list[dict], prefix: str) -> list[dict]:
    b = f"{prefix}/twin"
    out = []
    a = _latest_alert(state, recent, history)
    out.append({"id": "latest-alert", "from": SYSTEM_ID, "to": "homecare-agency", "topic": f"{b}/alerts",
                "payload": _alert_payload(a) if a else
                {"note": "no alert has been raised yet (fresh start): nothing to send"}})
    dose = _latest_alert(state, recent, history, kind="medication_not_confirmed")
    out.append({"id": "dose-not-confirmed", "from": SYSTEM_ID, "to": "pharmacy-dispenser", "topic": f"{b}/alerts",
                "payload": _alert_payload(dose) if dose else
                {"note": "no 'dose not confirmed' alert yet: nothing to send"},
                "reply": {"from": "pharmacy-dispenser", "to": SYSTEM_ID,
                          "topic": partner_topic(prefix, "pharmacy-dispenser", "{user}/dispensed"),
                          "payload": {"note": "proposed: the dispenser's log for that dose window; no dispenser is connected, so there is no real reply"}}})
    # the newest day the twin saw almost whole (a replay's last stub would be a poor example), else the newest
    day = next((d for d in reversed(days) if (d.get("coverage") or 0) >= FULL_DAY), days[-1] if days else None)
    out.append({"id": "one-day", "from": SYSTEM_ID, "to": "gp-ehr",
                "route": f"GET /api/metrics?user={day['user']}&from={day['date']}&to={day['date']}" if day else "GET /api/metrics",
                "payload": _day_payload(day) if day else
                {"note": "no day stored yet (fresh start): a day is stored once the twin has seen most of it"}})
    out.append({"id": "health", "from": SYSTEM_ID, "to": "alarm-centre", "topic": f"{b}/health",
                "payload": _health_payload(state) if state.get("now") else
                {"note": "the twin has had no message from the home yet: no health to report"}})
    return out


def describe(state: dict, rules_version: str, routes: list[str], recent: list[dict] | None = None,
             history: list[dict] | None = None, days: list[dict] | None = None, prefix: str = "home") -> dict:
    """The descriptor. state: views.state(...) of the running twin; rules_version: rules.rules_version();
    routes: the REST routes it serves; recent: alerts resolved or closed lately; history: the stored
    alert history, newest first; days: the stored daily rows, oldest first."""
    # the model version on the estimates the twin holds now; before the first estimate, the one in meta.json
    seen = sorted({r["estimate"]["model_version"] for r in state.get("residents", [])
                   if (r.get("estimate") or {}).get("model_version")})
    return {
        "status": STATUS,
        "system": {
            "id": SYSTEM_ID, "name": "SDHAR-HOME digital twin",
            "kind": "digital shadow",
            "kind_note": "data flows from the home to the twin only; alerts go to a person, nothing is actuated",
            "rules_version": rules_version,
            "model_version": seen[0] if len(seen) == 1 else state.get("model_version"),
            "as_of": state.get("now"), "run_id": state.get("run_id"),
            "interfaces": {"mqtt": twin_topics(prefix), "rest": sorted(routes)},
        },
        "principles": principles(),
        "constituents": constituents(prefix),
        "exchanges": exchanges(state, recent or [], history or [], days or [], prefix),
        "emergent": emergent(),
        "open_issues": open_issues(),
    }


def view_html(doc: dict) -> str:
    """The descriptor as one self-contained HTML page (backend/sos_view.html): the JSON is embedded, so
    the page needs no request, no CDN and works offline. <, > and & are escaped inside the JSON, so no
    value can close the script element."""
    data = json.dumps(doc, ensure_ascii=False).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return VIEW_TEMPLATE.read_text(encoding="utf-8").replace("__SOS_JSON__", data)
