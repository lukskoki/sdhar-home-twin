"""The classifiers compared in ml.compare, one per model family from lecture 4
(statistical, classical ML, deep learning in ml.gru), plus a baseline without sensors.

All share one interface: fit(X, y, w, X_val, y_val, w_val) and predict_proba(X) -> (n, 19) array
over ACTIVITIES. y holds class indices; w are per-row weights (class weights, see
ml.dataset.class_weights).
"""
from __future__ import annotations

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ml.schema import ACTIVITIES

K = len(ACTIVITIES)
SEED = 7

LGBM_PARAMS = {
    "objective": "multiclass",
    "num_class": K,
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_data_in_leaf": 100,
    "feature_fraction": 0.6,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "verbose": -1,
    "seed": SEED,
    "num_threads": 0,
}


def _full(probs: np.ndarray, classes: np.ndarray) -> np.ndarray:
    """Probabilities over the classes a model saw -> all K classes (unseen ones get 0)."""
    out = np.zeros((len(probs), K))
    out[:, classes] = probs
    return out


class HourPrior:
    """Baseline without sensors: the most common activity for this resident at this half hour."""
    name, family = "hour-of-day prior", "baseline"

    def _keys(self, X: pd.DataFrame) -> np.ndarray:
        hour = (np.arctan2(X["hour_sin"], X["hour_cos"]) % (2 * np.pi)) * 24 / (2 * np.pi)
        return (np.floor(hour * 2).astype(int) % 48) * 2 + X["is_user1"].astype(int).to_numpy()

    def fit(self, X, y, w=None, *_):
        self.table = np.ones((96, K))                      # add-one smoothing
        np.add.at(self.table, (self._keys(X), y), 1)
        self.table /= self.table.sum(1, keepdims=True)
        return self

    def predict_proba(self, X):
        return self.table[self._keys(X)]


class LogReg:
    """Multinomial logistic regression. It cannot take missing values, so as lecture 3 says:
    flag them, fill them (median), never silently zero-fill."""
    name, family = "logistic regression", "statistical"

    def __init__(self, C: float = 1.0):
        self.model = make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
                                   LogisticRegression(C=C, max_iter=600, tol=1e-3))

    def fit(self, X, y, w=None, *_):
        self.model.fit(X.to_numpy(float), y, logisticregression__sample_weight=w)
        return self

    def predict_proba(self, X):
        return _full(self.model.predict_proba(X.to_numpy(float)), self.model[-1].classes_)


class Forest:
    """Random forest (bagged decision trees); handles missing values itself."""
    name, family = "random forest", "classical ML"

    def __init__(self, n_estimators: int = 300, min_samples_leaf: int = 3):
        self.model = RandomForestClassifier(n_estimators=n_estimators, min_samples_leaf=min_samples_leaf,
                                            max_features="sqrt", n_jobs=-1, random_state=SEED)

    def fit(self, X, y, w=None, *_):
        self.columns = list(X.columns)
        self.model.fit(X.to_numpy(float), y, sample_weight=w)
        return self

    def predict_proba(self, X):
        return _full(self.model.predict_proba(X.to_numpy(float)), self.model.classes_)

    def importance(self) -> pd.Series:
        return pd.Series(self.model.feature_importances_, index=self.columns)


class GBM:
    """LightGBM gradient-boosted trees; the validation days decide when to stop adding trees."""
    name, family = "LightGBM", "classical ML"

    def __init__(self, params: dict | None = None, rounds: int | None = None):
        self.params = {**LGBM_PARAMS, **(params or {})}
        self.rounds = rounds            # fixed number of trees (no validation set needed)

    def fit(self, X, y, w=None, X_val=None, y_val=None, w_val=None):
        train = lgb.Dataset(X, y, weight=w)
        if self.rounds is None:
            val = lgb.Dataset(X_val, y_val, weight=w_val, reference=train)
            self.booster = lgb.train(self.params, train, num_boost_round=2000, valid_sets=[val],
                                     callbacks=[lgb.early_stopping(100, verbose=False)])
            self.best_iteration = self.booster.best_iteration
        else:
            self.booster = lgb.train(self.params, train, num_boost_round=self.rounds)
            self.best_iteration = self.rounds
        return self

    def predict_proba(self, X):
        return self.booster.predict(X, num_iteration=self.best_iteration)

    def importance(self) -> pd.Series:
        return pd.Series(self.booster.feature_importance("gain"), index=self.booster.feature_name())
