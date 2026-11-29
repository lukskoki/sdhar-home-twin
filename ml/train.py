"""Train the activity model the twin uses and save it to ml/model/.

    python -m ml.train                       # about 5 minutes
    python -m ml.train --quick --out /tmp/m  # small and fast, only to check that it runs

It takes the choices ml.compare made on the validation days (which model, which features; read
from ml/reports/comparison.json, else LightGBM without the absolute temperature/humidity), trains
on days 1-40 (LightGBM stops adding trees on days 41-47) and fits on days 41-47 what the twin
needs at run time:

  UNKNOWN threshold   below this confidence the estimate is UNKNOWN (ConfidenceGate)
  HMM filter          minute-to-minute transitions from the training labels, used only if it
                      beats no smoothing on validation macro-F1
  range check         0.1-99.9 percentile of each continuous input on the training days
  silence check       the longest silence of each sensor on the training days

It never looks at the test days (48-62): those are what the replay plays.
"""
from __future__ import annotations

import argparse
import json
import pickle
import subprocess
import sys
import time
import warnings

import numpy as np
import pandas as pd

from ml import hmm
from pathlib import Path

from ml.dataset import SPLITS, class_weights, labelled, load_events, load_features, split_mask
from ml.features import feature_columns
from ml.metrics import scores
from ml.models import GBM, Forest, LogReg
from ml.schema import ACTIVITIES, MODEL_DIR, REPORT_DIR
from ml.validation import (
    BAND_ALIVE_MIN, BAND_SILENT_MIN, BLE_ALIVE_MIN, BLE_SILENT_MIN, STALE_ALL_MIN, STALE_AMBIENT_MIN,
    ConfidenceGate, RangeCheck, SilenceCheck, gate_report,
)

warnings.filterwarnings("ignore", category=UserWarning)
ACT = np.array(ACTIVITIES, dtype=object)
K = len(ACTIVITIES)
LEVEL_COLUMNS = ("temp_th1", "temp_th2", "humi_th1", "humi_th2")
CONTINUOUS_PREFIX = ("powe_", "temp_", "humi_", "illu_", "d15_")
MODELS = {"lightgbm": GBM, "forest": Forest, "logreg": LogReg}


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def choices() -> dict:
    """Model and feature set chosen by ml.compare on the validation days."""
    f = REPORT_DIR / "comparison.json"
    if f.exists():
        r = json.loads(f.read_text())
        return {"model": r["models"]["chosen"], "drop": r["features"].get("dropped", list(LEVEL_COLUMNS)),
                "source": str(f.name)}
    return {"model": "lightgbm", "drop": list(LEVEL_COLUMNS), "source": "defaults (no comparison.json yet)"}


def version() -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                             check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        sha = "nogit"
    return f"{time.strftime('%Y%m%d')}-{sha}"


def tune_filter(P: np.ndarray, frame: pd.DataFrame, rows: np.ndarray, true: np.ndarray, users: np.ndarray,
                A: np.ndarray, start: np.ndarray, prior: np.ndarray) -> tuple[dict, np.ndarray]:
    """Choose power and prior division on the validation days; keep the filter only if it helps."""
    segs = hmm.segments(frame["user"].to_numpy(object), frame["minute"].to_numpy())
    base = scores(true, ACT[P[rows].argmax(1)])["macro_f1"]
    best = (base, None, None, P)
    for divide in (True, False):
        for power in (0.25, 0.5, 0.75, 1.0):
            F = hmm.forward_filter(P, A, start, prior if divide else None, segs, power)
            f1 = scores(true, ACT[F[rows].argmax(1)])["macro_f1"]
            if f1 > best[0]:
                best = (f1, divide, power, F)
    f1, divide, power, F = best
    info = {"use": divide is not None, "val_macro_f1_without": base, "val_macro_f1_with": f1}
    if divide is not None:
        info.update({"power": power, "divide_by_prior": divide, "A": A.round(8).tolist(),
                     "start": start.round(8).tolist(), "model_prior": prior.round(8).tolist() if divide else None})
    return info, F


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--quick", action="store_true", help="every 4th training minute, fast LightGBM (testing only)")
    ap.add_argument("--out", default=str(MODEL_DIR), help="where to save the model (default ml/model)")
    args = ap.parse_args(argv)
    out_dir = Path(args.out)
    t0 = time.time()
    ch = choices()
    log(f"choices from {ch['source']}: model {ch['model']}, dropping {ch['drop'] or 'nothing'}")
    feat = load_features()
    cols = [c for c in feature_columns(feat) if c not in ch["drop"]]
    data = labelled(feat)
    tr, va = split_mask(data, "train"), split_mask(data, "val")
    full_tr = tr.copy()
    if args.quick:                                      # every 4th training minute, as ml.compare --quick
        tr = np.zeros(len(tr), bool)
        tr[np.flatnonzero(full_tr)[::4]] = True
    y = data["y"].to_numpy()
    cw = class_weights(y[tr])
    w = cw[y]

    log(f"training {ch['model']} on {tr.sum():,} minutes (days 1-40), {len(cols)} features")
    model = (GBM(params={"learning_rate": 0.2}) if args.quick and ch["model"] == "lightgbm"
             else MODELS[ch["model"]]())
    model.fit(data.loc[tr, cols], y[tr], w[tr], data.loc[va, cols], y[va], w[va])

    # Validation days, every minute (labelled or not) in time order, as the twin sees them live.
    frame = feat[feat["day"].isin(SPLITS["val"])]
    P = model.predict_proba(frame[cols])
    where = np.full(len(feat), -1)
    where[frame.index.to_numpy()] = np.arange(len(frame))
    rows = where[data.loc[va, "pos"].to_numpy()]
    true, users = data.loc[va, "activity"].to_numpy(object), data.loc[va, "user"].to_numpy(object)

    d = data[full_tr]                                  # transitions need consecutive minutes
    segs_tr = hmm.segments(d["user"].to_numpy(object), d["minute"].to_numpy())
    A = hmm.transition_matrix([y[full_tr][s] for s in segs_tr], K)
    freq = np.bincount(y[full_tr], minlength=K).astype(float) + 1
    start = freq / freq.sum()
    prior = freq * cw
    prior /= prior.sum()
    filt, F = tune_filter(P, frame, rows, true, users, A, start, prior)
    log(f"HMM filter: {'used' if filt['use'] else 'not used'} (val macro-F1 {filt['val_macro_f1_without']} -> "
        f"{filt['val_macro_f1_with']})")

    conf, pred = F[rows].max(1), ACT[F[rows].argmax(1)]
    gate = ConfidenceGate().fit(conf, pred == true)
    log(f"UNKNOWN below confidence {gate.tau:.3f}")
    cont = [c for c in cols if c.startswith(CONTINUOUS_PREFIX) or c in ("bpm", "steps10")]
    rc = RangeCheck(cont).fit(feat[feat["day"].isin(SPLITS["train"])])
    ev = load_events()
    sc = SilenceCheck().fit(ev[ev["day"].isin(SPLITS["train"])])

    out_dir.mkdir(parents=True, exist_ok=True)
    if ch["model"] == "lightgbm":
        model.booster.save_model(str(out_dir / "model.txt"), num_iteration=model.best_iteration)
        model_file = "model.txt"
    else:
        model_file = "model.pkl"
        with open(out_dir / model_file, "wb") as fh:
            pickle.dump(model, fh)
    meta = {
        "version": version() + ("-quick" if args.quick else ""), "kind": ch["model"], "model_file": model_file, "trained_on_days": [1, 40],
        "tuned_on_days": [41, 47], "choices_from": ch["source"], "features": cols, "classes": ACTIVITIES,
        "class_weights": cw.round(4).tolist(), "trees_per_class": getattr(model, "best_iteration", None),
        "unknown_below": round(gate.tau, 4), "hmm": filt, "range_check": rc.to_dict(), "silence": sc.to_dict(),
        "stale": {"all_min": STALE_ALL_MIN, "ambient_min": STALE_AMBIENT_MIN, "ble_silent_min": BLE_SILENT_MIN,
                  "band_alive_min": BAND_ALIVE_MIN, "band_silent_min": BAND_SILENT_MIN,
                  "ble_alive_min": BLE_ALIVE_MIN},
        "validation": {"scores": scores(true, pred, users),
                       "unknown_gate": gate_report(conf, pred == true, gate.unknown(conf))},
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1))
    size = (out_dir / model_file).stat().st_size / 1e6
    log(f"saved {out_dir / model_file} ({size:.1f} MB) and meta.json in {time.time() - t0:.0f}s; "
        f"validation: {meta['validation']['scores']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
