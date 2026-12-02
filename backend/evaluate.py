"""python -m backend.evaluate: the alert rules, offline, on recorded days, scored against the labels.

    python -m backend.evaluate                 validation days 41-47 (the default; as often as needed)
    python -m backend.evaluate --final         test days 48-62, ONCE per rule version (guarded)

Alert-rule decisions are made on days 41-47 only: the model was tuned on them, the twin's baselines
were learned on 1-40, and 48-62 are the model's test days (and what the replay shows). The test
evaluation refuses to run twice for the same rule version (backend/rules.py), and refuses at all
unless the rules are frozen (backend/config/frozen_rules.json).

It runs the same code as the live twin. The recorded events go through common.bus.event_message,
as the replay publishes them, with a clock message every 30 simulated seconds (the replay at 60x).
The model's estimates come from ml.predict run on the same events, which is the same as the live
service (`docker compose run --rm smoke` checks that). Each estimate arrives right after the clock
message that passes its minute. Everything goes through backend.twin.messages.parse and
transition().

Each judged window is then compared with the labels over its span (window start -> deadline):

  happened      the labels show the activity for at least the seen rule's minutes (5 EAT, 1 TAKE MEDS)
  home all span no OUT HOME label in the span, and labels cover >= 90 % of it
  false alert   raised, but the labels show it happened
  correct alert raised, and the labels show it did not happen
  miss at home  the labels show it did not happen while the resident was home the whole span, but the
                twin confirmed it (wrongly) or suppressed it

The report also scores the twin's location against the labels on every Madrid day recorded for at
least half (backend/validation.py, the same functions as the dashboard's validation panel): minute
by minute, precision and recall of BLE "away", of the hall rule's "likely out" and of either against
OUT HOME; time out of home against the labelled OUT HOME minutes; night bathroom visits from BLE
inside the labelled sleep span against the labelled BATHROOM ACTIVITY episodes.

The test report says which test days were looked at before (LOOKED_AT) and gives the alert summary
for the untouched days separately.

Needs the cleaned dataset for those days (python -m common.data; DTE_DATA_DIR) and the model
(ml/model, LightGBM). Writes backend/reports/alerts_{validation|test}_<rules version>.{md,json}.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date, timedelta

import pandas as pd

from common.bus import Topics, activity_message, event_message
from common.schema import EVENTS_FILE, LABELS_FILE, iso, utc_ns
from backend import validation as V
from backend.rules import ROOT, frozen, rules_version
from backend.twin import limits as limits_mod
from backend.twin import metrics as M
from backend.twin.routines import LOCAL
from backend.twin.messages import parse
from backend.twin.state import initial_state
from backend.twin.transition import transition

VALIDATION = (41, 47)
TEST = (48, 62)
REPORTS = ROOT / "backend" / "reports"
TEST_RUNS = REPORTS / "test_runs.json"
CLOCK_EVERY = pd.Timedelta(seconds=30)
HOME_COVERAGE = 0.9
# Test days looked at before the rules were frozen (docs/genai_backend_frontend.md, S2 review): the
# test report must say so, and gives the alert summary without them as well.
LOOKED_AT = (48, 52)
LOOKED_AT_NOTE = (
    "**Days 48-52 were looked at before this evaluation.** During slice S2 (30 Nov 2026), before alert-rule "
    "decisions were restricted to the validation days 41-47, days 48-52 were played at 3600x and every judged "
    "window was compared with the labels (12 confirmed, 17 suppressed, 2 raised; the 13 June medication notice "
    "for user2 was a false alert: the labels show the dose was taken). That look shaped choice 2 of S2 "
    "(minutes the model is unsure about lower an alert's confidence and never suppress it), which was then "
    "kept on principle and checked on days 41-47. So days 48-52 are not untouched for these rules; days 53-62 "
    "are. The summary below is given for 48-62 and for 53-62 alone.")
MIN_LOCATION_COVERAGE = 0.5            # the trends' display convention: a day recorded for less is left out


# ---- the message stream ----

def load(days: tuple[int, int]) -> tuple[pd.DataFrame, pd.DataFrame]:
    if not EVENTS_FILE.exists() or not LABELS_FILE.exists():
        raise SystemExit(f"Missing {EVENTS_FILE}: prepare days {days[0]}-{days[1]} with python -m common.data "
                         f"(DTE_DATA_DIR)")
    ev = pd.read_parquet(EVENTS_FILE)
    ev["ts"] = utc_ns(ev["ts"])
    lb = pd.read_parquet(LABELS_FILE)
    have = set(ev["day"].unique())
    missing = [d for d in range(days[0], days[1] + 1) if d not in have]
    if missing:
        raise SystemExit(f"{EVENTS_FILE} lacks days {missing}")
    ev = ev[(ev["day"] >= days[0]) & (ev["day"] <= days[1])].sort_values("ts", kind="stable").reset_index(drop=True)
    return ev, lb


def estimates(ev: pd.DataFrame, t0: pd.Timestamp, t_end: pd.Timestamp) -> list[dict]:
    from ml.predict import ActivityModel           # LightGBM: only the evaluation needs it
    model = ActivityModel.load()
    minutes = pd.date_range(t0, t_end, freq="1min")
    est = model.predict_frame(ev, minutes).to_dict("records")
    return sorted(est, key=lambda e: e["minute"])


def stream(ev: pd.DataFrame, est: list[dict], t0: pd.Timestamp, t_end: pd.Timestamp, topics: Topics = Topics()):
    """(topic, payload) in the order the backend would receive them from the replay and the model."""
    ts = ev["ts"].astype("int64").to_numpy()          # ns since 1970, UTC
    rows = ev[["ts", "sensor_id", "sensor_type", "room", "value", "state"]].itertuples(index=False)
    i, j, clock = 0, 0, t0
    while clock <= t_end:
        while i < len(ts) and ts[i] <= clock.value:
            r = next(rows)
            yield event_message(topics, r.ts, str(r.sensor_id), str(r.sensor_type), r.room, r.value, r.state)
            i += 1
        yield topics.clock, {"sim_ts": iso(clock), "speed": 60.0, "day": None, "paused": False}
        now = iso(clock)
        while j < len(est) and est[j]["minute"] <= now:
            yield topics.activity(est[j]["user"]), activity_message(est[j])
            j += 1
        clock += CLOCK_EVERY


def run(lim, msgs, ledger: dict | None = None) -> tuple[dict, list]:
    """The judged windows (the final version of each) and every alert event. With `ledger`, also
    collects the minute ledger per resident (for the location scores)."""
    state = initial_state(lim)
    windows, alerts = {}, []
    for topic, payload in msgs:
        m = parse(topic, payload)
        if m is None:
            continue
        state = transition(state, m)
        for o in state.outputs.occurrences:
            windows[(o.routine_id, o.start)] = o
        alerts += state.outputs.alerts
        if ledger is not None:
            for r in state.outputs.closed_minutes:
                ledger.setdefault(r.user, []).append(asdict(r))
    return windows, alerts


# ---- location against the labels (backend/validation.py) ----

def dataset_labels(lb: pd.DataFrame, user: str) -> V.Labels:
    """The labelled intervals as label changes, the way the replay publishes them (a gap -> None)."""
    g = lb[lb["user"] == user].sort_values("start")
    changes, rows = [], list(g[["start", "end", "activity"]].itertuples(index=False))
    for i, r in enumerate(rows):
        changes.append((pd.Timestamp(r.start).to_pydatetime(), str(r.activity)))
        if i + 1 == len(rows) or rows[i + 1].start > r.end:
            changes.append((pd.Timestamp(r.end).to_pydatetime(), None))
    return V.Labels(changes)


def locations(ledger: dict, lb: pd.DataFrame, rules) -> list[dict]:
    out = []
    for user, rows in sorted(ledger.items()):
        lab = dataset_labels(lb, user)
        first, last = rows[0]["minute"].astimezone(LOCAL).date(), rows[-1]["minute"].astimezone(LOCAL).date()
        d = first
        while d <= last:
            loc = V.location_day(user, d, rows, lab, rules)
            if loc["coverage"] >= MIN_LOCATION_COVERAGE:
                out.append(loc)
            d += timedelta(days=1)
    return out


def pct(v) -> str:
    return "-" if v is None else f"{v:.1%}"


def location_lines(locs: list[dict]) -> list[str]:
    users = sorted({x["user"] for x in locs})
    lines = ["", "## Location against the labels", "",
             f"Madrid days recorded for at least {MIN_LOCATION_COVERAGE:.0%}: {len({x['date'] for x in locs})}. "
             "Minute by minute over the recorded, labelled minutes; OUT HOME is the label. *Either* is what the "
             "twin counts as time out of home.", "",
             "| resident | BLE away: precision / recall | hall rule likely out: precision / recall | either: precision / recall "
             "| labelled OUT HOME min (of which BLE could not place) | time out within 15 min of the labels (labelled minutes only) | night bathroom visits, BLE = labels (in the labelled sleep span) |",
             "|---|---|---|---|---|---|---|"]
    for who in users + ["all"]:
        s = V.sum_location([x for x in locs if who == "all" or x["user"] == who])
        o = s["out_minutes"]
        t, nb = s["time_out"], s["night_bathroom"]
        lines.append(f"| {who} | {pct(o['away']['precision'])} / {pct(o['away']['recall'])} | "
                     f"{pct(o['likely_out']['precision'])} / {pct(o['likely_out']['recall'])} | "
                     f"{pct(o['either']['precision'])} / {pct(o['either']['recall'])} | "
                     f"{s['labelled_out_minutes']:,} ({s['unobserved_out_minutes']:,}) | "
                     f"{t['within_15_min']} of {t['days']} days (mean difference {t['mean_difference_min']} min) | "
                     f"{nb['same']} of {nb['nights']} nights (BLE {nb['from_ble']}, labels {nb['from_labels']}) |")
    lines += ["", "| day | resident | recorded | time out over the labelled minutes: twin / labels (min) | either: precision / recall | "
              "night bathroom: BLE / labels |", "|---|---|---|---|---|---|"]
    for x in sorted(locs, key=lambda x: (x["date"], x["user"])):
        nb = x["night_bathroom"]
        lines.append(f"| {x['date']} | {x['user']} | {x['coverage']:.0%} | {x['time_out']['from_twin']} / "
                     f"{x['time_out']['from_labels']} | {pct(x['out_minutes']['either']['precision'])} / "
                     f"{pct(x['out_minutes']['either']['recall'])} | "
                     f"{'-' if nb is None else str(nb['from_ble']) + ' / ' + str(nb['from_labels'])} |")
    return lines


# ---- scoring against the labels ----

def label_minutes(lb: pd.DataFrame, user: str, start, end) -> Counter:
    """Labelled minutes per activity in [start, end), and None for unlabelled minutes."""
    minutes = pd.date_range(pd.Timestamp(start).ceil("min"), pd.Timestamp(end), freq="1min", inclusive="left")
    mine = lb[(lb["user"] == user) & (lb["end"] > minutes[0]) & (lb["start"] <= minutes[-1])] if len(minutes) else lb[:0]
    out = Counter()
    for m in minutes:
        hit = mine[(mine["start"] <= m) & (mine["end"] > m)]
        out[hit["activity"].iloc[-1] if len(hit) else None] += 1
    return out


def score(o, lb: pd.DataFrame) -> dict:
    c = label_minutes(lb, o.user, o.start, o.deadline)
    total = sum(c.values())
    happened = c.get(o.activity, 0) >= o.seen_min
    home = c.get("OUT HOME", 0) == 0 and (total - c.get(None, 0)) >= HOME_COVERAGE * total
    raised = o.status == "raised"
    return {"routine_id": o.routine_id, "user": o.user, "activity": o.activity, "start": iso(o.start),
            "deadline": iso(o.deadline), "status": o.status, "confidence": o.confidence,
            "reasons": list(o.reasons), "seen": o.seen, "seen_later": o.seen_later_at is not None,
            "labelled_minutes": c.get(o.activity, 0), "labelled_out_minutes": c.get("OUT HOME", 0),
            "unlabelled_minutes": c.get(None, 0), "span_minutes": total,
            "happened": happened, "home_all_span": home,
            "false_alert": raised and happened, "correct_alert": raised and not happened,
            "miss_at_home": (not happened) and home and not raised}


def summarize(rows: list[dict]) -> dict:
    by = defaultdict(list)
    for r in rows:
        by[r["routine_id"]].append(r)
    out = {}
    for rid, rs in sorted(by.items()) + [("all", rows)]:
        reasons = Counter(k for r in rs if r["status"] == "suppressed" for k in r["reasons"])
        out[rid] = {
            "windows": len(rs),
            "confirmed": sum(r["status"] == "seen" for r in rs),
            "confirmed_but_not_happened": sum(r["status"] == "seen" and not r["happened"] for r in rs),
            "suppressed": sum(r["status"] == "suppressed" for r in rs),
            "suppressed_by": dict(reasons),
            "raised_normal": sum(r["status"] == "raised" and r["confidence"] == "normal" for r in rs),
            "raised_low": sum(r["status"] == "raised" and r["confidence"] == "low" for r in rs),
            "false_alerts": sum(r["false_alert"] for r in rs),
            "correct_alerts": sum(r["correct_alert"] for r in rs),
            "misses_at_home": sum(r["miss_at_home"] for r in rs),
        }
    return out


def routines_table() -> list[str]:
    """Every learned routine with its monitorability (backend/config/baselines.json, days 1-40)."""
    base = json.loads(limits_mod.BASELINES_FILE.read_text())
    out = ["## Routines (learned on days 1-40)", "",
           "Monitored only with support >= 50 % and, on >= 50 % of the occurrences, the labelled activity long "
           "enough to meet the seen rule (backend/baselines.py).", "",
           "| routine | window (local) | support | monitorable share | monitored | reason |", "|---|---|---|---|---|---|"]
    for r in base["routines"]:
        w0, w1 = int(r["window_start_min"]), int(r["window_end_min"])
        out.append(f"| {r['id']} | {w0 // 60:02d}:{w0 % 60:02d}-{w1 // 60:02d}:{w1 % 60:02d} | {r['support']:.2f} | "
                   f"{r['monitorable_share']:.2f} | {'yes' if r['monitored'] else 'no'} | {r['monitored_reason']} |")
    return out


SUMMARY_HEAD = ("| routine | windows | confirmed (of which not in the labels) | suppressed | raised normal | raised low | "
                "false alerts | correct alerts | misses at home |\n|---|---|---|---|---|---|---|---|---|\n")


def summary_lines(summary: dict) -> list[str]:
    lines = []
    for rid, s in summary.items():
        sup = ", ".join(f"{k} {v}" for k, v in sorted(s["suppressed_by"].items())) or "-"
        lines.append(f"| {rid} | {s['windows']} | {s['confirmed']} ({s['confirmed_but_not_happened']}) | "
                     f"{s['suppressed']} ({sup}) | {s['raised_normal']} | {s['raised_low']} | {s['false_alerts']} | "
                     f"{s['correct_alerts']} | {s['misses_at_home']} |")
    return lines


def markdown(name: str, days, version: str, summary: dict, rows: list[dict], alerts: list,
             untouched: tuple | None = None, untouched_summary: dict | None = None, locs: list | None = None) -> str:
    head = (f"# Alert rules on the {name} days {days[0]}-{days[1]}\n\n"
            f"Rules version `{version}`, made by `python -m backend.evaluate{' --final' if name == 'test' else ''}` "
            f"on {date.today()}. Definitions: backend/evaluate.py.\n\n"
            + (LOOKED_AT_NOTE + "\n\n" if name == "test" else "")
            + (f"### Days {days[0]}-{days[1]}\n\n" if untouched else "") + SUMMARY_HEAD)
    lines = summary_lines(summary)
    if untouched:
        lines += ["", f"### Days {untouched[0]}-{untouched[1]} only (never looked at before)", "",
                  SUMMARY_HEAD.rstrip("\n"), *summary_lines(untouched_summary)]
    detail = ["", "## Every window", "",
              "| routine | start (UTC) | twin | confidence / reasons | labelled minutes | out | unlabelled | span | verdict |",
              "|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: r["start"]):
        verdict = ("false alert" if r["false_alert"] else "correct alert" if r["correct_alert"]
                   else "miss at home" if r["miss_at_home"] else "")
        why = r["confidence"] or ""
        if r["reasons"]:
            why = (why + " " if why else "") + "; ".join(r["reasons"])
        detail.append(f"| {r['routine_id']} | {r['start'][:16]} | {r['status']}{' (seen later)' if r['seen_later'] else ''} | "
                      f"{why} | {r['labelled_minutes']} | {r['labelled_out_minutes']} | {r['unlabelled_minutes']} | "
                      f"{r['span_minutes']} | {verdict} |")
    data_alerts = Counter(a.kind for a in alerts if a.status == "active" and a.kind not in
                          ("meal_not_confirmed", "medication_not_confirmed"))
    tail = ["", "## Data alerts raised", "", ", ".join(f"{k}: {v}" for k, v in sorted(data_alerts.items())) or "none",
            *(location_lines(locs) if locs else []), "", *routines_table()]
    return head + "\n".join(lines) + "\n" + "\n".join(detail) + "\n" + "\n".join(tail) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--final", action="store_true", help="the test days 48-62, once per rule version")
    args = ap.parse_args(argv)
    version = rules_version()
    if args.final:
        days, name = TEST, "test"
        fz = frozen()
        if fz is None or fz.get("rules_version") != version:
            print(f"Refusing: the rules ({version}) are not frozen. Validate on days 41-47 and freeze them first "
                  f"(backend/config/frozen_rules.json).", file=sys.stderr)
            return 2
        runs = json.loads(TEST_RUNS.read_text()) if TEST_RUNS.exists() else {}
        if version in runs:
            print(f"Refusing: rules version {version} was already evaluated on the test days on "
                  f"{runs[version]['date']} ({runs[version]['report']}). Change and re-validate the rules first.",
                  file=sys.stderr)
            return 2
    else:
        days, name = VALIDATION, "validation"
    lim = limits_mod.load()
    ev, lb = load(days)
    t0 = ev["ts"].min().floor("D")
    t_end = t0 + pd.Timedelta(days=days[1] - days[0] + 1) - pd.Timedelta(minutes=1)
    print(f"days {days[0]}-{days[1]}: {len(ev):,} events, rules {version}; estimating with the model ...")
    est = estimates(ev, t0, t_end)
    ledger: dict = {}
    windows, alerts = run(lim, stream(ev, est, t0, t_end), ledger)
    rows = [score(o, lb) for o in windows.values()]
    summary = summarize(rows)
    untouched = untouched_summary = None
    if args.final:
        untouched = (LOOKED_AT[1] + 1, days[1])
        cut = iso(t0 + pd.Timedelta(days=untouched[0] - days[0]))
        untouched_summary = summarize([r for r in rows if r["start"] >= cut])
    locs = locations(ledger, lb, M.MetricRules.from_settings(limits_mod.settings()))
    REPORTS.mkdir(parents=True, exist_ok=True)
    stem = REPORTS / f"alerts_{name}_{version}"
    stem.with_suffix(".json").write_text(json.dumps({
        "days": list(days), "rules_version": version, "summary": summary,
        **({"looked_at_before": list(LOOKED_AT), "looked_at_note": LOOKED_AT_NOTE,
            "untouched_days": list(untouched), "untouched_summary": untouched_summary} if args.final else {}),
        "windows": rows,
        "location": {"per_day": locs, "summary": {u: V.sum_location([x for x in locs if u == "all" or x["user"] == u])
                                                  for u in sorted({x["user"] for x in locs}) + ["all"]}}},
        indent=2, default=str) + "\n")
    md = markdown(name, days, version, summary, rows, alerts, untouched, untouched_summary, locs)
    stem.with_suffix(".md").write_text(md)
    print(md.split("\n## Every window")[0])
    print(f"-> {stem}.md, .json")
    if args.final:
        runs = json.loads(TEST_RUNS.read_text()) if TEST_RUNS.exists() else {}
        runs[version] = {"date": str(date.today()), "report": str(stem.relative_to(ROOT)) + ".md"}
        TEST_RUNS.write_text(json.dumps(runs, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
