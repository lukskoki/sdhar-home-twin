"""Compare models and strategies for recognising activities; write tables and figures for the report.

    python -m ml.compare                 # everything: about 3 minutes on an M5 Pro laptop
    python -m ml.compare --quick         # small and fast, only to check that everything runs
    python -m ml.compare --only models,smoothing
    python -m ml.compare --no-gru        # without PyTorch

The rules for every experiment: train on days 1-40, choose and tune on days 41-47 (validation),
test once on days 48-62 (the days a replay plays). Results go to ml/reports/comparison.json and
comparison.md, figures to ml/figures/.

Experiments, and the lecture each one comes from:
  features        absolute temperature/humidity levels or only their changes (seasonal drift, L06)
  models          one model per family (L04): hour-of-day baseline, logistic regression, random
                  forest, LightGBM, GRU, and the dataset authors' own predictions
  representations time snapshot vs sliding windows vs time series (L03)
  sources         which data sources matter (time, BLE, ambient sensors, wristband)
  weights         class weights for rare activities
  smoothing       HMM forward filter (causal, like a Kalman filter, L03) vs Viterbi (offline)
  per_resident    one model for both residents vs one per resident (fairness, L06)
  leakage         random split of minutes vs split by day (L03, Tello, Degeler & Lazovik 2024)
  retraining      static model vs retrained every week (L05, Alamin et al. 2022), offline only
  validation      UNKNOWN for low confidence, unseen activity, out-of-range inputs, cross-model
                  disagreement, coarser abstraction, feature importance (L05, L06)
  degraded        sensors failing during the test days, and whether the twin reports it (L06),
                  with the per-sensor silence check
  masked_room     estimate the BLE room from the other sensors, compare with BLE (L06)
  drift           error-based (accuracy per day) and P(X) drift (PSI per day) (L06)
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import tempfile
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from common.schema import AUTHOR_PRED_FILE, USERS, sensor_rooms
from ml import hmm
from ml.dataset import SPLITS, attach_labels, class_weights, labelled, load_events, load_features, split_mask
from ml.features import LOCATIONS, build_features, feature_columns, feature_groups, snapshot_columns, source_columns
from ml.metrics import coarse_scores, latency_ms, per_group, scores
from ml.models import GBM, Forest, HourPrior, LogReg
from ml.schema import ACTIVITIES, ML_DIR, REPORT_DIR
from ml.validation import (
    ConfidenceGate, PSIReference, RangeCheck, SilenceCheck, gate_report, sensor_ages_many, source_ages_many,
    staleness, warning_kind,
)

warnings.filterwarnings("ignore", category=UserWarning)
ACT = np.array(ACTIVITIES, dtype=object)
K = len(ACTIVITIES)
EXPERIMENTS = ["features", "models", "representations", "sources", "weights", "smoothing", "per_resident",
               "leakage", "retraining", "validation", "degraded", "masked_room", "drift"]
CONTINUOUS_PREFIX = ("powe_", "temp_", "humi_", "illu_", "d15_")
# Absolute temperature and humidity follow the weather and the season, not the residents.
LEVEL_COLUMNS = ("temp_th1", "temp_th2", "humi_th1", "humi_th2")
MAX_VAL_LOSS_FOR_ROBUST = 0.01
DEPLOYABLE = ("logreg", "forest", "lightgbm")     # what ml.train can ship (no PyTorch in the twin)


def continuous(cols: list[str]) -> list[str]:
    return [c for c in cols if c.startswith(CONTINUOUS_PREFIX) or c in ("bpm", "steps10")]


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


class Ctx:
    """Data, splits and the models trained so far (later experiments reuse them)."""

    def __init__(self, quick: bool, gru: bool):
        self.quick, self.use_gru = quick, gru
        self.feat = load_features()
        self.all_cols = feature_columns(self.feat)
        self.cols = self.all_cols                    # the model's features, set by exp_features
        self.data = labelled(self.feat)
        self.m = {s: split_mask(self.data, s) for s in SPLITS}
        self.full_train = self.m["train"].copy()     # all training minutes (label statistics)
        if quick:                                    # every 4th training minute, to run fast
            keep = np.zeros(len(self.data), bool)
            keep[np.flatnonzero(self.m["train"])[::4]] = True
            self.m["train"] = keep
        self.y = self.data["y"].to_numpy()
        self.true = self.data["activity"].to_numpy(object)
        self.users = self.data["user"].to_numpy(object)
        self.days = self.data["day"].to_numpy()
        self.cw = class_weights(self.y[self.m["train"]])
        self.w = self.cw[self.y]
        self.store: dict[str, dict] = {}
        self.prefit: dict[str, dict] = {}            # results of models already fitted (reused)
        self.main = "lightgbm"                       # the model chosen on validation (exp_models)
        self.train_rows = self.feat[self.feat["day"].isin(SPLITS["train"])]

    def gbm(self, **kw) -> GBM:
        if self.quick:
            return GBM(params={"learning_rate": 0.2, **kw.pop("params", {})}, rounds=kw.pop("rounds", None) or None,
                       **kw)
        return GBM(**kw)

    def rounds(self) -> int:
        return int(self.store["lightgbm"]["model"].best_iteration)


def predict(p: np.ndarray) -> np.ndarray:
    return ACT[p.argmax(1)]


def run_tabular(ctx: Ctx, model, cols: list[str], key: str | None = None, w: np.ndarray | None = None,
                train: np.ndarray | None = None, val: np.ndarray | None = None,
                test: np.ndarray | None = None) -> dict:
    """Fit on train rows, early-stop / choose on val rows, score val and test rows."""
    tr = ctx.m["train"] if train is None else train
    va = ctx.m["val"] if val is None else val
    te = ctx.m["test"] if test is None else test
    w = ctx.w if w is None else w
    d = ctx.data
    t0 = time.time()
    model.fit(d.loc[tr, cols], ctx.y[tr], w[tr], d.loc[va, cols], ctx.y[va], w[va])
    fit_s = time.time() - t0
    pv, pt = model.predict_proba(d.loc[va, cols]), model.predict_proba(d.loc[te, cols])
    res = {"features": len(cols), "fit_seconds": round(fit_s, 1),
           "val": scores(ctx.true[va], predict(pv), ctx.users[va]),
           "test": scores(ctx.true[te], predict(pt), ctx.users[te])}
    if hasattr(model, "best_iteration"):
        res["trees_per_class"] = int(model.best_iteration)
    if key:
        ctx.store[key] = {"model": model, "cols": cols, "pv": pv, "pt": pt}
    return res


# --- experiments -----------------------------------------------------------------------------

def out_of_range(ctx: Ctx, cols: list[str]) -> dict:
    rc = RangeCheck(continuous(cols)).fit(ctx.train_rows)
    return {split: round(float(rc.flags(ctx.data.loc[ctx.m[split]]).any(axis=1).mean()), 4) for split in ("val", "test")}


def exp_features(ctx: Ctx) -> dict:
    """Training covers late April to May; the replay plays June. Absolute temperature and humidity
    follow the weather, so keep them or only their 15-minute changes (which carry the cooking and
    shower signal)? Decided on the validation days: the drift-robust set unless it loses more than
    MAX_VAL_LOSS_FOR_ROBUST macro-F1. All later experiments use the chosen set."""
    robust = [c for c in ctx.all_cols if c not in LEVEL_COLUMNS]
    variants = {"all features": ctx.all_cols, "without absolute temperature/humidity": robust}
    res = {}
    for name, cols in variants.items():
        log(f"features: LightGBM, {name}")
        res[name] = run_tabular(ctx, ctx.gbm(), cols, key=f"lightgbm/{name}")
        res[name]["out_of_range_share"] = out_of_range(ctx, cols)
    a, b = (res[k]["val"]["macro_f1"] for k in variants)
    chosen = "without absolute temperature/humidity" if b >= a - MAX_VAL_LOSS_FOR_ROBUST else "all features"
    ctx.cols = variants[chosen]
    ctx.store["lightgbm"] = ctx.store.pop(f"lightgbm/{chosen}")
    ctx.store = {k: v for k, v in ctx.store.items() if not k.startswith("lightgbm/")}
    ctx.prefit["lightgbm"] = res[chosen]
    res["dropped"] = list(LEVEL_COLUMNS) if chosen != "all features" else []
    res["chosen"] = chosen
    res["rule"] = f"drop the levels unless validation macro-F1 falls by more than {MAX_VAL_LOSS_FOR_ROBUST}"
    log(f"features: chosen = {chosen}")
    return res


def exp_models(ctx: Ctx) -> dict:
    res = {}
    specs = [("prior", HourPrior()), ("logreg", LogReg()),
             ("forest", Forest(n_estimators=40 if ctx.quick else 300)), ("lightgbm", ctx.gbm())]
    te = ctx.m["test"]
    for key, model in specs:
        if key in ctx.prefit:                          # fitted in exp_features on the same columns
            model, r = ctx.store[key]["model"], dict(ctx.prefit[key])
            r.pop("out_of_range_share", None)
        else:
            log(f"models: {model.name}")
            r = run_tabular(ctx, model, ctx.cols, key=key)
        x2 = ctx.data.loc[te, ctx.cols].iloc[:2]
        r["latency_ms_per_minute"] = latency_ms(lambda: model.predict_proba(x2))
        r["per_user_test"] = per_group(ctx.true[te], predict(ctx.store[key]["pt"]), ctx.users[te])
        res[key] = {"name": model.name, "family": model.family, **r}
    if ctx.use_gru:
        res["gru"] = run_gru(ctx)
    cands = [k for k in DEPLOYABLE if k in res]
    res["chosen"] = ctx.main = max(cands, key=lambda k: res[k]["val"]["macro_f1"])
    res["rule"] = "highest validation macro-F1 among the models the twin can run without PyTorch"
    log(f"models: chosen on validation = {res['chosen']}")
    res["authors"] = authors_baseline(ctx)
    return res


def run_gru(ctx: Ctx) -> dict:
    """Train and test the GRU in a process of its own (python -m ml.gru), which loads PyTorch and
    never LightGBM. On macOS the two bring different copies of the OpenMP runtime, and a process
    that loads both hangs or crashes, whichever comes first. This one has LightGBM loaded."""
    from ml.gru import WINDOW, GRUModel             # ml.gru imports PyTorch only inside its methods
    log("models: GRU (in its own process)")
    cols = snapshot_columns(ctx.cols)
    pos = ctx.data["pos"].to_numpy()
    tr, va, te = ctx.m["train"], ctx.m["val"], ctx.m["test"]
    with tempfile.TemporaryDirectory() as tmp:
        job, out = Path(tmp) / "job.npz", Path(tmp) / "out.npz"
        np.savez(job, X=ctx.feat[cols].to_numpy(np.float32), users=pd.factorize(ctx.feat["user"])[0],
                 train=pos[tr], val=pos[va], test=pos[te], y_train=ctx.y[tr], y_val=ctx.y[va],
                 class_weights=ctx.cw, epochs=2 if ctx.quick else 12)
        cmd = [sys.executable, "-m", "ml.gru", str(job), str(out)]
        code = subprocess.run(cmd, cwd=ML_DIR.parent).returncode
        if code != 0:
            raise RuntimeError(f"the GRU process failed (exit code {code}); --no-gru skips the GRU")
        with np.load(out) as r:
            pv, pt, fit_s, lat = r["pv"], r["pt"], float(r["fit_seconds"]), float(r["latency_ms"])
            history = json.loads(str(r["history"]))
    ctx.store["gru"] = {"cols": cols, "pv": pv, "pt": pt}
    return {"name": GRUModel.name, "family": GRUModel.family, "features": len(cols), "window_minutes": WINDOW,
            "fit_seconds": round(fit_s, 1), "epochs": history,
            "val": scores(ctx.true[va], predict(pv), ctx.users[va]),
            "test": scores(ctx.true[te], predict(pt), ctx.users[te]),
            "latency_ms_per_minute": lat,
            "per_user_test": per_group(ctx.true[te], predict(pt), ctx.users[te])}


def authors_baseline(ctx: Ctx) -> dict:
    """The dataset authors' own predictions, on the test minutes they cover."""
    if not AUTHOR_PRED_FILE.exists():
        return {}
    te = ctx.m["test"]
    test = ctx.data.loc[te, ["user", "minute", "activity"]].reset_index(drop=True)
    ap = attach_labels(test[["user", "minute"]], pd.read_parquet(AUTHOR_PRED_FILE), col="author")
    ap = test.merge(ap, on=["user", "minute"], how="left")
    has = ap["author"].notna().to_numpy()
    sub = ap[has]
    out = {"name": "dataset authors' predictions", "family": "baseline", "coverage": round(float(has.mean()), 4),
           "test": scores(sub["activity"].to_numpy(object), sub["author"].to_numpy(object),
                          sub["user"].to_numpy(object))}
    ours = predict(ctx.store[ctx.main]["pt"])[has]
    out["ours_on_same_minutes"] = scores(sub["activity"].to_numpy(object), ours, sub["user"].to_numpy(object))
    return out


def exp_representations(ctx: Ctx, models: dict) -> dict:
    log("representations: time snapshot (LightGBM)")
    snap = snapshot_columns(ctx.cols)
    res = {"time snapshot (LightGBM)": run_tabular(ctx, ctx.gbm(), snap),
           "sliding windows (LightGBM)": {k: models["lightgbm"][k] for k in ("features", "val", "test")}}
    if "gru" in models:
        res["time series (GRU on snapshots)"] = {k: models["gru"][k] for k in ("features", "val", "test")}
    return res


def exp_sources(ctx: Ctx, models: dict) -> dict:
    configs = [("time only", ("time",)), ("+ BLE room", ("time", "ble")),
               ("+ ambient sensors", ("time", "ble", "ambient")),
               ("+ wristband (all)", ("time", "ble", "ambient", "wearable")),
               ("all but BLE", ("time", "ambient", "wearable")),
               ("all but ambient", ("time", "ble", "wearable"))]
    res = {}
    for name, src in configs:
        cols = source_columns(ctx.cols, src)
        if len(cols) == len(ctx.cols):
            res[name] = {k: models["lightgbm"][k] for k in ("features", "val", "test")}
            continue
        log(f"sources: {name}")
        res[name] = run_tabular(ctx, ctx.gbm(), cols)
    return res


def exp_weights(ctx: Ctx, models: dict) -> dict:
    tr = ctx.m["train"]
    freq = np.bincount(ctx.y[tr], minlength=K).astype(float)
    balanced = np.minimum(freq.sum() / (K * np.maximum(freq, 1)), 100)
    res = {}
    for name, cw in (("none", np.ones(K)), ("balanced (inverse frequency, cap 100)", balanced)):
        log(f"weights: {name}")
        res[name] = run_tabular(ctx, ctx.gbm(), ctx.cols, w=cw[ctx.y])
    res["square root of inverse frequency, cap 30 (used)"] = {k: models["lightgbm"][k] for k in ("val", "test")}
    return res


def all_minute_probs(ctx: Ctx, key: str, split: str) -> tuple[np.ndarray, pd.DataFrame]:
    """Model probabilities for every minute of a split's days (labelled or not), as live."""
    s = ctx.store[key]
    frame = ctx.feat[ctx.feat["day"].isin(SPLITS[split])]
    return s["model"].predict_proba(frame[s["cols"]]), frame


def exp_smoothing(ctx: Ctx) -> dict:
    log("smoothing: HMM forward filter and Viterbi")
    tr = ctx.full_train                                # transitions need consecutive minutes
    d = ctx.data[tr]
    segs_train = hmm.segments(d["user"].to_numpy(object), d["minute"].to_numpy())
    y_tr = ctx.y[tr]
    A = hmm.transition_matrix([y_tr[s] for s in segs_train], K)
    freq = np.bincount(y_tr, minlength=K).astype(float) + 1
    start = freq / freq.sum()
    model_prior = freq * ctx.cw
    model_prior /= model_prior.sum()
    local = {}
    for split in ("val", "test"):
        P, frame = all_minute_probs(ctx, ctx.main, split)
        segs = hmm.segments(frame["user"].to_numpy(object), frame["minute"].to_numpy())
        where = np.full(len(ctx.feat), -1)
        where[frame.index.to_numpy()] = np.arange(len(frame))
        rows = where[ctx.data.loc[ctx.m[split], "pos"].to_numpy()]
        local[split] = (P, segs, rows)

    def evaluate(split, P_out=None, path=None):
        P, segs, rows = local[split]
        m = ctx.m[split]
        pred = ACT[path[rows]] if path is not None else predict(P_out[rows])
        return scores(ctx.true[m], pred, ctx.users[m])

    def moving_avg(P, segs, k=3):
        out = np.empty_like(P)
        for s in segs:
            out[s] = pd.DataFrame(P[s]).rolling(k, min_periods=1).mean().to_numpy()
        return out

    res = {"none": {"val": evaluate("val", local["val"][0]), "test": evaluate("test", local["test"][0])},
           "moving average 3 min (causal)": {sp: evaluate(sp, moving_avg(local[sp][0], local[sp][1]))
                                             for sp in ("val", "test")}}
    tuning = {}
    P, segs, _ = local["val"]
    for divide in (True, False):
        for power in (0.25, 0.5, 0.75, 1.0):
            prior = model_prior if divide else None
            tuning[(divide, power)] = evaluate("val", hmm.forward_filter(P, A, start, prior, segs, power))["macro_f1"]
    divide, best = max(tuning, key=tuning.get)
    prior = model_prior if divide else None
    res["HMM forward filter (causal, live)"] = {
        "power": best, "divide_by_prior": divide,
        "val_macro_f1_grid": {f"{'divide' if d else 'raw'} power {p}": v for (d, p), v in tuning.items()},
        **{sp: evaluate(sp, hmm.forward_filter(local[sp][0], A, start, prior, local[sp][1], best))
           for sp in ("val", "test")}}
    res["HMM Viterbi (offline, uses the future)"] = {
        "power": best, **{sp: evaluate(sp, path=hmm.viterbi(local[sp][0], A, start, prior, local[sp][1], best))
                          for sp in ("val", "test")}}
    res["use_filter"] = res["HMM forward filter (causal, live)"]["val"]["macro_f1"] > res["none"]["val"]["macro_f1"]
    res["self_transition_mean"] = round(float(np.diag(A).mean()), 4)
    res["hmm"] = {"A": A.round(6).tolist(), "start": start.round(6).tolist(),
                  "model_prior": model_prior.round(6).tolist() if divide else None, "power": best}
    return res


def exp_per_resident(ctx: Ctx, models: dict) -> dict:
    res = {"one model for both (used)": models["lightgbm"]["per_user_test"]}
    per = {}
    for u in USERS:
        log(f"per_resident: model for {u} only")
        mine = ctx.users == u
        r = run_tabular(ctx, ctx.gbm(), ctx.cols, train=ctx.m["train"] & mine, val=ctx.m["val"] & mine,
                        test=ctx.m["test"] & mine)
        per[u] = {"minutes": r["test"]["minutes"], "accuracy": r["test"]["accuracy"], "macro_f1": r["test"]["macro_f1"]}
    res["one model per resident"] = per
    return res


def exp_leakage(ctx: Ctx) -> dict:
    """Same model, same number of trees; only the split differs."""
    rounds = ctx.rounds()
    pool = np.ones(len(ctx.data), bool)
    if ctx.quick:
        pool = np.zeros(len(ctx.data), bool)
        pool[::4] = True
    rng = np.random.default_rng(7)
    rand = rng.random(len(ctx.data)) < 0.75
    days = ctx.days
    splits = {
        "random split of minutes (75/25, days 1-62)": (pool & rand, pool & ~rand),
        "split by day (train 1-47, test 48-62)": (pool & (days <= 47), pool & (days >= 48)),
    }
    res = {}
    for name, (tr, te) in splits.items():
        log(f"leakage: {name}")
        cw = class_weights(ctx.y[tr])
        model = GBM(params={"learning_rate": 0.2} if ctx.quick else None, rounds=rounds)
        model.fit(ctx.data.loc[tr, ctx.cols], ctx.y[tr], cw[ctx.y[tr]])
        p = model.predict_proba(ctx.data.loc[te, ctx.cols])
        res[name] = {"train_minutes": int(tr.sum()), "test": scores(ctx.true[te], predict(p), ctx.users[te])}
    a, b = res.values()
    res["overestimate"] = {k: round(a["test"][k] - b["test"][k], 4) for k in ("accuracy", "macro_f1")}
    return res


def exp_retraining(ctx: Ctx) -> dict:
    """Offline what-if: the deployed model stays the static one (trained before the replay)."""
    rounds = ctx.rounds()
    te = ctx.m["test"]
    static = predict(ctx.store["lightgbm"]["pt"])
    periodic = np.empty(te.sum(), dtype=object)
    test_days = ctx.days[te]
    blocks = [(48, 54), (55, 61), (62, 62)]
    for a, b in blocks:
        log(f"retraining: train on days 1-{a - 1}, predict days {a}-{b}")
        tr = ctx.days <= a - 1
        if ctx.quick:
            tr = tr & (np.arange(len(tr)) % 4 == 0)
        cw = class_weights(ctx.y[tr])
        model = GBM(params={"learning_rate": 0.2} if ctx.quick else None, rounds=rounds)
        model.fit(ctx.data.loc[tr, ctx.cols], ctx.y[tr], cw[ctx.y[tr]])
        blk = (ctx.days >= a) & (ctx.days <= b)
        periodic[(test_days >= a) & (test_days <= b)] = predict(model.predict_proba(ctx.data.loc[blk, ctx.cols]))
    true = ctx.true[te]
    return {"blocks": blocks,
            "static (trained on days 1-40)": {"test": scores(true, static, ctx.users[te]),
                                              "per_day": per_group(true, static, test_days)},
            "retrained weekly on all earlier days": {"test": scores(true, periodic, ctx.users[te]),
                                                     "per_day": per_group(true, periodic, test_days)}}


def exp_validation(ctx: Ctx, models: dict) -> dict:
    res = {}
    va, te = ctx.m["val"], ctx.m["test"]
    s = ctx.store[ctx.main]
    conf_v, conf_t = s["pv"].max(1), s["pt"].max(1)
    ok_v = predict(s["pv"]) == ctx.true[va]
    ok_t = predict(s["pt"]) == ctx.true[te]
    gate = ConfidenceGate().fit(conf_v, ok_v)
    res["unknown_gate"] = {"tau": round(gate.tau, 3), "test": gate_report(conf_t, ok_t, gate.unknown(conf_t)),
                           "val": gate_report(conf_v, ok_v, gate.unknown(conf_v)),
                           "calibration_val": gate.curve.to_dict("list")}

    # An activity the model never saw: does low confidence catch it, or is it called something known?
    unseen = {}
    for cls in ("WORK", "COOK"):
        log(f"validation: train without {cls}")
        ci = ACTIVITIES.index(cls)
        tr, vv = ctx.m["train"] & (ctx.y != ci), ctx.m["val"] & (ctx.y != ci)
        m = ctx.gbm()
        m.fit(ctx.data.loc[tr, ctx.cols], ctx.y[tr], ctx.w[tr], ctx.data.loc[vv, ctx.cols], ctx.y[vv], ctx.w[vv])
        pv = m.predict_proba(ctx.data.loc[vv, ctx.cols])
        g = ConfidenceGate().fit(pv.max(1), predict(pv) == ctx.true[vv])
        pt = m.predict_proba(ctx.data.loc[te, ctx.cols])
        flagged = g.unknown(pt.max(1))
        is_cls = ctx.true[te] == cls
        called = pd.Series(predict(pt)[is_cls]).value_counts(normalize=True).head(3).round(3).to_dict()
        unseen[cls] = {"test_minutes": int(is_cls.sum()), "tau": round(g.tau, 3),
                       "flagged_unknown_share": round(float(flagged[is_cls].mean()), 4),
                       "flagged_share_other_minutes": round(float(flagged[~is_cls].mean()), 4),
                       "called_instead": called}
    res["unseen_activity"] = unseen

    cont = continuous(ctx.cols)
    rc = RangeCheck(cont).fit(ctx.train_rows)
    out_v = rc.flags(ctx.data.loc[va]).any(axis=1).to_numpy()
    out_t = rc.flags(ctx.data.loc[te]).any(axis=1).to_numpy()
    res["out_of_range"] = {
        "features_checked": len(cont), "flagged_share_val": round(float(out_v.mean()), 4),
        "flagged_share_test": round(float(out_t.mean()), 4),
        "accuracy_test_flagged": round(float(ok_t[out_t].mean()), 4) if out_t.any() else None,
        "accuracy_test_not_flagged": round(float(ok_t[~out_t].mean()), 4),
        "most_flagged": rc.flags(ctx.data.loc[te]).mean().sort_values(ascending=False).head(5).round(4).to_dict()}

    cross = {}
    for other in ("lightgbm", "forest", "logreg", "gru"):
        if other not in ctx.store or other == ctx.main:
            continue
        a, b = predict(s["pt"]), predict(ctx.store[other]["pt"])
        agree = a == b
        cross[other] = {"agreement": round(float(agree.mean()), 4),
                        "accuracy_when_agree": round(float(ok_t[agree].mean()), 4),
                        "accuracy_when_disagree": round(float(ok_t[~agree].mean()), 4),
                        "errors_in_disagreement": round(float((~agree)[~ok_t].mean()), 4)}
    res["cross_model"] = cross

    res["abstraction"] = {"19 activities": {k: models[ctx.main]["test"][k] for k in ("accuracy", "macro_f1")},
                          "9 coarse groups": coarse_scores(ctx.true[te], predict(s["pt"]))}

    imp = (s if hasattr(s["model"], "importance") else ctx.store["lightgbm"])["model"].importance()
    imp = imp / imp.sum()
    groups = feature_groups(ctx.cols)
    by_group = {g: round(float(imp[c].sum()), 4) for g, c in groups.items()}
    res["importance"] = {"top": imp.sort_values(ascending=False).head(15).round(4).to_dict(), "by_group": by_group}
    res["range_check"] = rc.to_dict()
    res["silence"] = silence_on_real_days(ctx)
    res["per_class_test"] = per_class(ctx.true[te], predict(s["pt"]))
    res["confusion_test"] = confusion(ctx.true[te], predict(s["pt"]))
    return res


def silence_on_real_days(ctx: Ctx) -> dict:
    """The silence check on the real validation and test days (nothing injected)."""
    ev = load_events()
    sc = SilenceCheck().fit(ev[ev["day"].isin(SPLITS["train"])])
    out = {"longest_silence_in_training_h": {k: round(v / 60, 1) for k, v in sc.longest_min.items()}}
    for split in ("val", "test"):
        mins = pd.DatetimeIndex(ctx.feat.loc[ctx.feat["day"].isin(SPLITS[split]), "minute"].drop_duplicates()
                                .sort_values())[::15]
        ages = sensor_ages_many(ev, mins, list(sc.limit_min))
        live = source_ages_many(ev, mins, USERS)["any"].to_numpy() < 30
        flag = ages.ge(pd.Series(sc.limit_min)[ages.columns], axis=1)[live]
        days = pd.Series(ctx.feat.drop_duplicates("minute").set_index("minute")["day"]).reindex(flag.index)
        out[split] = {"minutes_flagged": round(float(flag.any(axis=1).mean()), 4),
                      "sensors": {c: sorted({int(d) for d in days[flag[c]].dropna()}) for c in flag if flag[c].any()}}
    return out


def per_class(true, pred) -> dict:
    from sklearn.metrics import precision_recall_fscore_support
    present = [a for a in ACTIVITIES if a in set(true)]
    p, r, f, n = precision_recall_fscore_support(true, pred, labels=present, zero_division=0)
    return {a: {"precision": round(float(p[i]), 3), "recall": round(float(r[i]), 3), "f1": round(float(f[i]), 3),
                "minutes": int(n[i])} for i, a in enumerate(present)}


def confusion(true, pred) -> dict:
    from sklearn.metrics import confusion_matrix
    present = [a for a in ACTIVITIES if a in set(true)]
    cm = confusion_matrix(true, pred, labels=present).astype(float)
    cm = cm / np.maximum(cm.sum(1, keepdims=True), 1)
    return {"labels": present, "matrix": cm.round(3).tolist()}


def exp_degraded(ctx: Ctx) -> dict:
    """A sensor fails for all test days. Models were trained with it; does accuracy hold up, and
    does the twin notice? (detection = share of test minutes with a staleness warning)"""
    ev = load_events()
    t, sid = ev["sensor_type"].astype(str), ev["sensor_id"].astype(str)
    test_day = ev["day"].isin(SPLITS["test"])
    scenarios = {"none (all sensors work)": np.ones(len(ev), bool),
                 "wristbands off": ~t.isin(["bpm", "steps"]).to_numpy(),
                 "BLE off": (t != "presence").to_numpy(),
                 "medicine drawer (c2) off": (sid != "c2").to_numpy(),
                 "kitchen motion (m6) off": (sid != "m6").to_numpy()}
    targets = {"wristbands off": "wristband silent", "BLE off": "no BLE fix",
               "medicine drawer (c2) off": "sensor c2 silent", "kitchen motion (m6) off": "sensor m6 silent"}
    sc = SilenceCheck().fit(ev[ev["day"].isin(SPLITS["train"])])
    minutes = pd.DatetimeIndex(ctx.feat["minute"].drop_duplicates().sort_values())
    te = ctx.m["test"]
    pos = ctx.data.loc[te, "pos"].to_numpy()
    all_test = pd.DatetimeIndex(ctx.feat.loc[ctx.feat["day"].isin(SPLITS["test"]), "minute"].drop_duplicates()
                                .sort_values())
    test_minutes = all_test[::15]
    res = {}
    for name, keep in scenarios.items():
        log(f"degraded: {name}")
        ev_s = ev[keep | ~test_day.to_numpy()]
        f = build_features(ev_s, minutes, sensor_rooms())
        f = f.sort_values(["user", "minute"], kind="stable").reset_index(drop=True)
        X = f.iloc[pos]
        r = {}
        for key in ("lightgbm", "forest", "logreg"):
            if key in ctx.store:
                p = ctx.store[key]["model"].predict_proba(X[ctx.store[key]["cols"]])
                r[key] = scores(ctx.true[te], predict(p), ctx.users[te])
        ages = source_ages_many(ev_s, test_minutes, USERS)
        sages = sensor_ages_many(ev_s, test_minutes, list(sc.limit_min))
        kinds = []
        for i, row in enumerate(ages.itertuples(index=False)):
            stale, ws = staleness(row._asdict(), USERS)
            if not stale:
                ws = ws + sc.warnings(sages.iloc[i].to_dict())
            kinds.append({warning_kind(w) for w in ws} | ({"no data at all (stale)"} if stale else set()))
        r["minutes_with_warning"] = round(float(np.mean([bool(k) for k in kinds])), 4)
        counts = pd.Series([k for ks in kinds for k in ks], dtype=object).value_counts() / len(kinds)
        r["warnings"] = counts.head(4).round(4).to_dict()
        if name in targets:
            hit = np.array([targets[name] in ks for ks in kinds])
            r["target_warning"] = targets[name]
            r["target_share"] = round(float(hit.mean()), 4)
            r["detected_after_h"] = (round(float((test_minutes[hit.argmax()] - all_test[0]) / pd.Timedelta(hours=1)), 1)
                                     if hit.any() else None)
        res[name] = r
    return res


def exp_masked_room(ctx: Ctx) -> dict:
    """Lecture 6: mask a sensor, estimate it from the others, compare with the real reading.
    Here the BLE room of each resident is estimated from time, ambient sensors and wristband."""
    log("masked_room: room from the other sensors")
    cols = source_columns(ctx.cols, ("time", "ambient", "wearable"))
    room = ctx.feat[[f"me_{r}" for r in LOCATIONS]].to_numpy().argmax(1)
    day = ctx.feat["day"]
    tr, va, te = (day.isin(SPLITS[s]).to_numpy().copy() for s in ("train", "val", "test"))
    if ctx.quick:
        tr = tr & (np.arange(len(tr)) % 4 == 0)
    m = GBM(params={"num_class": len(LOCATIONS), **({"learning_rate": 0.2} if ctx.quick else {})})
    m.fit(ctx.feat.loc[tr, cols], room[tr], None, ctx.feat.loc[va, cols], room[va], None)
    pred = m.predict_proba(ctx.feat.loc[te, cols]).argmax(1)
    ok = pred == room[te]
    per_day = pd.Series(ok).groupby(day[te].to_numpy()).mean().round(4)
    per_room = {LOCATIONS[i]: round(float(ok[room[te] == i].mean()), 3) for i in range(len(LOCATIONS))
                if (room[te] == i).any()}
    return {"features": len(cols), "test_accuracy": round(float(ok.mean()), 4),
            "per_day_accuracy": {str(k): v for k, v in per_day.items()}, "per_room_accuracy": per_room,
            "majority_room_baseline": round(float((room[te] == np.bincount(room[tr]).argmax()).mean()), 4)}


def exp_drift(ctx: Ctx) -> dict:
    log("drift: accuracy and PSI per day")
    s = ctx.store[ctx.main]
    out = {}
    va, te = ctx.m["val"], ctx.m["test"]
    out["accuracy_per_day"] = {**per_group(ctx.true[va], predict(s["pv"]), ctx.days[va]),
                               **per_group(ctx.true[te], predict(s["pt"]), ctx.days[te])}
    calendar = ("hour_sin", "hour_cos", "weekend", "is_user1")       # fixed by the calendar, not drift
    ref = PSIReference().fit(ctx.train_rows[[c for c in ctx.all_cols if c not in calendar]])
    psi_rows = {}
    for d in list(SPLITS["val"]) + list(SPLITS["test"]):
        psi_rows[d] = ref.score(ctx.feat.loc[ctx.feat["day"] == d, list(ref.ref)])
    psi_all = pd.DataFrame(psi_rows).T
    psi = psi_all[[c for c in ctx.cols if c in psi_all]]
    lab_train = pd.Series(ctx.true[ctx.m["train"]]).value_counts(normalize=True)
    label_js = {}
    for d in psi.index:
        mask = ctx.days == d
        p = pd.Series(ctx.true[mask]).value_counts(normalize=True).reindex(lab_train.index.union(
            pd.Index(np.unique(ctx.true[mask]))), fill_value=0)
        q = lab_train.reindex(p.index, fill_value=0)
        mid = (p + q) / 2
        js = 0.5 * (p[p > 0] * np.log(p[p > 0] / mid[p > 0])).sum() + 0.5 * (q[q > 0] * np.log(q[q > 0] / mid[q > 0])).sum()
        label_js[str(d)] = round(float(js), 4)
    out["mean_psi_per_day"] = {str(d): round(float(v), 4) for d, v in psi.mean(axis=1).items()}
    out["share_features_psi_over_0.25_per_day"] = {str(d): round(float(v), 4) for d, v in (psi > 0.25).mean(axis=1).items()}
    out["label_js_per_day"] = label_js
    top = psi_all.loc[list(SPLITS["test"])].mean().sort_values(ascending=False).head(8).round(3)
    out["top_drifting_features_test"] = top.to_dict()
    out["top_drifting_not_used_by_model"] = [c for c in top.index if c not in ctx.cols]
    acc = pd.Series({int(k): v["accuracy"] for k, v in out["accuracy_per_day"].items()})
    common = acc.index.intersection(psi.index)
    rho_psi = spearmanr(psi.mean(axis=1)[common], acc[common])
    rho_lab = spearmanr(pd.Series({int(k): v for k, v in label_js.items()})[common], acc[common])
    out["spearman_accuracy_vs_mean_psi"] = {"rho": round(float(rho_psi.statistic), 3), "p": round(float(rho_psi.pvalue), 3)}
    out["spearman_accuracy_vs_label_js"] = {"rho": round(float(rho_lab.statistic), 3), "p": round(float(rho_lab.pvalue), 3)}
    return out


# --- main ------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--quick", action="store_true", help="small and fast, only to check that it runs")
    ap.add_argument("--only", default="", help="comma-separated experiments (features and models always run)")
    ap.add_argument("--no-gru", action="store_true", help="skip the GRU (no PyTorch needed)")
    args = ap.parse_args(argv)
    only = [e for e in args.only.split(",") if e] or EXPERIMENTS
    use_gru = not args.no_gru
    # Only looked up, never imported here: the GRU runs in a process of its own (see run_gru).
    if use_gru and importlib.util.find_spec("torch") is None:
        log("PyTorch not installed: skipping the GRU (pip install -r ml/requirements-gru.txt)")
        use_gru = False
    t0 = time.time()
    ctx = Ctx(args.quick, use_gru)
    log(f"{len(ctx.data):,} labelled minutes: train {ctx.m['train'].sum():,}, val {ctx.m['val'].sum():,}, "
        f"test {ctx.m['test'].sum():,}; {len(ctx.cols)} features")
    REPORT_DIR.mkdir(exist_ok=True)
    out_file = REPORT_DIR / ("comparison_quick.json" if args.quick else "comparison.json")
    results = {"meta": {"quick": args.quick, "started": time.strftime("%Y-%m-%d %H:%M"),
                        "split": {"train_days": [1, 40], "val_days": [41, 47], "test_days": [48, 62]},
                        "minutes": {s: int(ctx.m[s].sum()) for s in SPLITS}, "features": len(ctx.cols),
                        "class_weights": dict(zip(ACTIVITIES, ctx.cw.round(2).tolist()))}}

    def save():
        results["meta"]["seconds"] = round(time.time() - t0)
        out_file.write_text(json.dumps(results, indent=1, default=str))

    results["features"] = exp_features(ctx)
    results["meta"]["model_features"] = len(ctx.cols)
    save()
    results["models"] = models = exp_models(ctx)
    save()
    steps = {"representations": lambda: exp_representations(ctx, models),
             "sources": lambda: exp_sources(ctx, models), "weights": lambda: exp_weights(ctx, models),
             "smoothing": lambda: exp_smoothing(ctx), "per_resident": lambda: exp_per_resident(ctx, models),
             "leakage": lambda: exp_leakage(ctx), "retraining": lambda: exp_retraining(ctx),
             "validation": lambda: exp_validation(ctx, models), "degraded": lambda: exp_degraded(ctx),
             "masked_room": lambda: exp_masked_room(ctx), "drift": lambda: exp_drift(ctx)}
    for name in EXPERIMENTS[2:]:
        if name in only:
            results[name] = steps[name]()
            save()
    log(f"done in {time.time() - t0:.0f}s -> {out_file}")
    from ml.report import write_report
    write_report(results, quick=args.quick)
    return 0


if __name__ == "__main__":
    sys.exit(main())
