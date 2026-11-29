"""Temporal smoothing of the classifier's per-minute probabilities with a hidden Markov model.

Activities last many minutes, so the activity at minute t depends on the one at t-1. The hidden
state is the activity; the transition matrix A comes from the training labels; the classifier
gives the evidence. The forward filter is the discrete counterpart of the Kalman filter from
lecture 3: a predict step (alpha @ A) and an update step (times the evidence), using only the past,
so it can run live during a replay. Viterbi uses the whole day (also the future) and is only an
offline reference.

The classifier outputs p(activity | x). The HMM needs a likelihood p(x | activity), which is
proportional to p(activity | x) / p(activity), where p(activity) is the class prior the classifier
learnt (with class weights, the weighted training prior). Dividing by it is optional
(model_prior=None uses the probabilities as they are), and `power` < 1 trusts the classifier less;
both are chosen on the validation days.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

EPS = 1e-9


def transition_matrix(sequences: list[np.ndarray], k: int, alpha: float = 1.0) -> np.ndarray:
    """Row-normalised counts of minute-to-minute label changes, with add-alpha smoothing."""
    counts = np.full((k, k), alpha)
    for seq in sequences:
        if len(seq) > 1:
            np.add.at(counts, (seq[:-1], seq[1:]), 1)
    return counts / counts.sum(1, keepdims=True)


def segments(users: np.ndarray, minutes: np.ndarray) -> list[np.ndarray]:
    """Index runs of consecutive minutes per user (rows sorted by user, minute)."""
    m = pd.DatetimeIndex(minutes)
    if m.tz is not None:
        m = m.tz_convert("UTC").tz_localize(None)
    minutes = m.as_unit("ns").asi8 // 60_000_000_000
    users = np.asarray(users, dtype=object)
    new = np.ones(len(users), bool)
    new[1:] = (users[1:] != users[:-1]) | (np.diff(minutes) != 1)
    starts = np.flatnonzero(new)
    ends = np.append(starts[1:], len(users))
    return [np.arange(s, e) for s, e in zip(starts, ends)]


def _evidence(probs: np.ndarray, model_prior: np.ndarray | None, power: float) -> np.ndarray:
    e = np.maximum(probs, EPS)
    if model_prior is not None:
        e = e / np.maximum(model_prior, EPS)
    e = e ** power
    return e / e.sum(1, keepdims=True)


def forward_filter(probs: np.ndarray, A: np.ndarray, start: np.ndarray, model_prior: np.ndarray | None,
                   segs: list[np.ndarray], power: float = 1.0) -> np.ndarray:
    """Causal filtered probabilities p(activity_t | x_1..x_t), segment by segment."""
    ev = _evidence(probs, model_prior, power)
    out = np.empty_like(probs)
    for idx in segs:
        a = start * ev[idx[0]]
        a /= a.sum()
        out[idx[0]] = a
        for i in idx[1:]:
            a = (a @ A) * ev[i]
            a /= a.sum()
            out[i] = a
    return out


def step(prev: np.ndarray | None, probs: np.ndarray, A: np.ndarray, start: np.ndarray,
         model_prior: np.ndarray | None, power: float = 1.0) -> np.ndarray:
    """One live filter step for one resident: the previous filtered state and this minute's probabilities."""
    e = _evidence(probs[None, :], model_prior, power)[0]
    a = (start if prev is None else prev @ A) * e
    return a / a.sum()


def viterbi(probs: np.ndarray, A: np.ndarray, start: np.ndarray, model_prior: np.ndarray | None,
            segs: list[np.ndarray], power: float = 1.0) -> np.ndarray:
    """Most likely activity sequence per segment (offline: it also looks at the future)."""
    logA = np.log(A + EPS)
    ev = np.log(_evidence(probs, model_prior, power) + EPS)
    path = np.empty(len(probs), int)
    for idx in segs:
        n, k = len(idx), A.shape[0]
        delta = np.log(start + EPS) + ev[idx[0]]
        back = np.empty((n, k), int)
        for j in range(1, n):
            cand = delta[:, None] + logA
            back[j] = cand.argmax(0)
            delta = cand.max(0) + ev[idx[j]]
        best = int(delta.argmax())
        for j in range(n - 1, -1, -1):
            path[idx[j]] = best
            best = back[j, best] if j else best
    return path
