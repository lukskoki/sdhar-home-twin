import numpy as np

from ml.metrics import coarse_scores, scores, tolerant_accuracy


def test_tolerant_accuracy_accepts_a_shift_within_ten_minutes():
    true = np.array(["SLEEP"] * 20 + ["EAT"] * 20, dtype=object)
    pred = np.array(["SLEEP"] * 25 + ["EAT"] * 15, dtype=object)     # 5 minutes late
    users = np.array(["u"] * 40, dtype=object)
    assert tolerant_accuracy(true, pred, users) == 1.0
    assert scores(true, pred, users)["accuracy"] == 35 / 40


def test_coarse_groups_merge_food_activities():
    true = np.array(["COOK", "EAT"], dtype=object)
    pred = np.array(["MAKE SIMPLE FOOD", "EAT"], dtype=object)
    assert coarse_scores(true, pred)["accuracy"] == 1.0
