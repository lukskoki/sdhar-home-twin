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

Needs the cleaned dataset for those days (python -m common.data; DTE_DATA_DIR) and the model
(ml/model, LightGBM). Writes backend/reports/alerts_{validation|test}_<rules version>.{md,json}.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import date

import pandas as pd

from common.bus import Topics, activity_message, event_message
from common.schema import EVENTS_FILE, LABELS_FILE, iso, utc_ns
from backend.rules import ROOT, frozen, rules_version
from backend.twin import limits as limits_mod
from backend.twin.messages import parse
from backend.twin.state import initial_state
from backend.twin.transition import transition

VALIDATION = (41, 47)
TEST = (48, 62)
REPORTS = ROOT / "backend" / "reports"
TEST_RUNS = REPORTS / "test_runs.json"
CLOCK_EVERY = pd.Timedelta(seconds=30)
HOME_COVERAGE = 0.9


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


def run(lim, msgs) -> tuple[dict, list]:
    """The judged windows (the final version of each) and every alert event."""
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
    return windows, alerts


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


def markdown(name: str, days, version: str, summary: dict, rows: list[dict], alerts: list) -> str:
    head = (f"# Alert rules on the {name} days {days[0]}-{days[1]}\n\n"
            f"Rules version `{version}`, made by `python -m backend.evaluate{' --final' if name == 'test' else ''}` "
            f"on {date.today()}. Definitions: backend/evaluate.py.\n\n"
            "| routine | windows | confirmed (of which not in the labels) | suppressed | raised normal | raised low | "
            "false alerts | correct alerts | misses at home |\n|---|---|---|---|---|---|---|---|---|\n")
    lines = []
    for rid, s in summary.items():
        sup = ", ".join(f"{k} {v}" for k, v in sorted(s["suppressed_by"].items())) or "-"
        lines.append(f"| {rid} | {s['windows']} | {s['confirmed']} ({s['confirmed_but_not_happened']}) | "
                     f"{s['suppressed']} ({sup}) | {s['raised_normal']} | {s['raised_low']} | {s['false_alerts']} | "
                     f"{s['correct_alerts']} | {s['misses_at_home']} |")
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
            "", *routines_table()]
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
    windows, alerts = run(lim, stream(ev, est, t0, t_end))
    rows = [score(o, lb) for o in windows.values()]
    summary = summarize(rows)
    REPORTS.mkdir(parents=True, exist_ok=True)
    stem = REPORTS / f"alerts_{name}_{version}"
    stem.with_suffix(".json").write_text(json.dumps({"days": list(days), "rules_version": version,
                                                     "summary": summary, "windows": rows}, indent=2) + "\n")
    md = markdown(name, days, version, summary, rows, alerts)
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
