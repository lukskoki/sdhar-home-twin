import numpy as np
import pandas as pd

from ml import hmm


def sticky(k=3, stay=0.95):
    A = np.full((k, k), (1 - stay) / (k - 1))
    np.fill_diagonal(A, stay)
    return A


def test_transition_matrix_counts_changes():
    A = hmm.transition_matrix([np.array([0, 0, 0, 1, 1])], k=2, alpha=0.0)
    assert np.allclose(A, [[2 / 3, 1 / 3], [0, 1]])


def test_segments_break_on_user_and_gap():
    t = pd.date_range("2022-06-01 10:00", periods=4, freq="1min", tz="UTC")
    minutes = np.array([t[0], t[1], t[3], t[0]])            # gap after the second row, then a new user
    segs = hmm.segments(np.array(["u1", "u1", "u1", "u2"], dtype=object), minutes)
    assert [list(s) for s in segs] == [[0, 1], [2], [3]]


def test_filter_smooths_a_one_minute_blip_and_step_matches():
    k = 3
    probs = np.tile([0.8, 0.1, 0.1], (6, 1))
    probs[3] = [0.3, 0.6, 0.1]                               # one noisy minute
    A, start, prior = sticky(k), np.full(k, 1 / k), np.full(k, 1 / k)
    segs = [np.arange(6)]
    out = hmm.forward_filter(probs, A, start, prior, segs)
    assert probs[3].argmax() == 1 and out[3].argmax() == 0  # the filter keeps activity 0
    a = None
    for i in range(6):                                       # the live step gives the same numbers
        a = hmm.step(a, probs[i], A, start, prior)
        assert np.allclose(a, out[i])
    assert (hmm.viterbi(probs, A, start, prior, segs) == 0).all()


def test_filter_without_prior_and_power():
    probs = np.array([[0.6, 0.4], [0.6, 0.4]])
    out = hmm.forward_filter(probs, np.eye(2), np.array([0.5, 0.5]), None, [np.arange(2)], power=1.0)
    assert np.allclose(out.sum(1), 1) and out[1, 0] > out[0, 0]
