"""Scores used everywhere in ml.compare (all on labelled minutes)."""
from __future__ import annotations

import time

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score

from ml.schema import ACTIVITIES

TOLERANCE_MIN = 10          # the dataset authors' rule: correct if the activity occurs within +-10 min
KEY_CLASSES = ("EAT", "TAKE MEDS")   # what a carer-facing twin needs most (meals, medication)

# Coarser abstraction of the 19 activities (lecture 6, fidelity: abstraction vs resolution).
COARSE = {
    "SLEEP": "SLEEP", "OUT HOME": "OUT HOME", "WORK": "WORK", "OTHER": "OTHER", "TAKE MEDS": "MEDICATION",
    "COOK": "FOOD", "MAKE SIMPLE FOOD": "FOOD", "EAT": "FOOD", "DISHWASHING": "FOOD",
    "BATHROOM ACTIVITY": "HYGIENE", "SHOWER": "HYGIENE", "DRESS": "HYGIENE",
    "CHORES": "HOUSEWORK", "LAUNDRY": "HOUSEWORK", "PET": "HOUSEWORK",
    "WATCH TV": "LEISURE", "READ": "LEISURE", "RELAX": "LEISURE", "MEDITATE": "LEISURE",
}


def tolerant_accuracy(true: np.ndarray, pred: np.ndarray, users: np.ndarray, tol: int = TOLERANCE_MIN) -> float:
    """Share of minutes whose predicted activity occurs in the labels within +-tol minutes.
    Rows must be sorted by user and minute."""
    classes = {a: i for i, a in enumerate(ACTIVITIES)}
    hits = np.zeros(len(true), bool)
    for user in np.unique(users):
        idx = np.flatnonzero(users == user)
        onehot = np.zeros((len(idx), len(ACTIVITIES)))
        onehot[np.arange(len(idx)), [classes[a] for a in true[idx]]] = 1
        near = pd.DataFrame(onehot).rolling(2 * tol + 1, center=True, min_periods=1).max().to_numpy()
        hits[idx] = near[np.arange(len(idx)), [classes[a] for a in pred[idx]]] > 0
    return float(hits.mean())


def class_f1(true: np.ndarray, pred: np.ndarray, cls: str) -> float | None:
    if not (true == cls).any():
        return None
    return round(float(f1_score(true == cls, pred == cls, zero_division=0)), 4)


def scores(true: np.ndarray, pred: np.ndarray, users: np.ndarray | None = None) -> dict:
    """Accuracy, macro-F1 over the activities that occur, F1 of the key activities, +-10 min accuracy."""
    true, pred = np.asarray(true, dtype=object), np.asarray(pred, dtype=object)
    out = {
        "minutes": int(len(true)),
        "accuracy": round(float(accuracy_score(true, pred)), 4),
        "balanced_accuracy": round(float(balanced_accuracy_score(true, pred)), 4),
        "macro_f1": round(float(f1_score(true, pred, average="macro", labels=sorted(set(true)), zero_division=0)), 4),
    }
    for cls in KEY_CLASSES:
        out[f"f1_{cls.lower().replace(' ', '_')}"] = class_f1(true, pred, cls)
    if users is not None:
        out["accuracy_pm10min"] = round(tolerant_accuracy(true, pred, np.asarray(users)), 4)
    return out


def coarse_scores(true: np.ndarray, pred: np.ndarray) -> dict:
    t = np.array([COARSE.get(a, a) for a in true], dtype=object)
    p = np.array([COARSE.get(a, a) for a in pred], dtype=object)
    return {
        "classes": len(set(COARSE.values())),
        "accuracy": round(float(accuracy_score(t, p)), 4),
        "macro_f1": round(float(f1_score(t, p, average="macro", labels=sorted(set(t)), zero_division=0)), 4),
    }


def per_group(true: np.ndarray, pred: np.ndarray, groups: np.ndarray) -> dict:
    """Accuracy and macro-F1 per value of `groups` (a day number, a user, ...)."""
    out = {}
    for g in sorted(np.unique(groups), key=lambda v: (str(type(v)), v)):
        m = groups == g
        out[str(g)] = {"minutes": int(m.sum()),
                       "accuracy": round(float(accuracy_score(true[m], pred[m])), 4),
                       "macro_f1": round(float(f1_score(true[m], pred[m], average="macro",
                                                        labels=sorted(set(true[m])), zero_division=0)), 4)}
    return out


def latency_ms(fn, reps: int = 30) -> float:
    """Milliseconds per call of fn, after one warm-up call."""
    fn()
    t0 = time.perf_counter()
    for _ in range(reps):
        fn()
    return round((time.perf_counter() - t0) / reps * 1000, 2)
