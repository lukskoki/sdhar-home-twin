"""The "time series" representation from lecture 3: a recurrent network (GRU) reads the last
WINDOW per-minute snapshots of a resident and outputs the activity at the last minute.

It gets only snapshot features (rooms, doors open, readings, this minute's activations), so it has
to learn the temporal patterns that the sliding-window features hand to the tree models.
Missing values are flagged and filled with the training median (lecture 3), then standardised.

Needs PyTorch (ml/requirements-gru.txt); the rest of ml does not. ml.compare runs it in a process
of its own, `python -m ml.gru JOB OUT`, because on macOS PyTorch and LightGBM bring different
copies of the OpenMP runtime and one process with both hangs or crashes.
"""
from __future__ import annotations

import json
import sys
import time
import warnings

import numpy as np
from sklearn.metrics import f1_score

from ml.metrics import latency_ms
from ml.schema import ACTIVITIES

K = len(ACTIVITIES)
WINDOW = 30


class GRUModel:
    name, family = "GRU (30 min sequence)", "deep learning"

    def __init__(self, window: int = WINDOW, hidden: int = 64, epochs: int = 12, batch: int = 512,
                 lr: float = 2e-3, patience: int = 3, seed: int = 7):
        self.window, self.hidden, self.epochs, self.batch = window, hidden, epochs, batch
        self.lr, self.patience, self.seed = lr, patience, seed

    # -- inputs -------------------------------------------------------------------------
    def prepare(self, X: np.ndarray, users: np.ndarray, fit_rows: np.ndarray) -> None:
        """Scale every row of X (one per resident and minute, sorted by resident, then minute) with
        statistics of the training rows. users[i] is the resident of row i."""
        X = np.asarray(X, np.float32)
        train = X[fit_rows]
        self.has_nan = np.isnan(train).any(0) | np.isnan(X).any(0)
        self.median = np.nanmedian(train, 0)
        self.median = np.where(np.isnan(self.median), 0, self.median)
        flags = np.isnan(X[:, self.has_nan]).astype(np.float32)
        X = np.where(np.isnan(X), self.median, X)
        X = np.concatenate([X, flags], 1)
        mu, sd = X[fit_rows].mean(0), X[fit_rows].std(0)
        self.X = ((X - mu) / np.where(sd > 0, sd, 1)).astype(np.float32)
        users = np.asarray(users)
        first = np.zeros(len(users), int)                  # first row of each row's user block
        starts = np.flatnonzero(np.r_[True, users[1:] != users[:-1]])
        for s, e in zip(starts, np.r_[starts[1:], len(users)]):
            first[s:e] = s
        self.first = first

    def _windows(self, rows: np.ndarray):
        import torch
        offs = np.arange(-self.window + 1, 1)
        idx = np.maximum(rows[:, None] + offs[None, :], self.first[rows][:, None])  # pad with the first row
        return torch.from_numpy(self.X[idx])

    # -- training -----------------------------------------------------------------------
    def fit(self, rows, y, w_class, rows_val, y_val):
        import torch
        from torch import nn

        torch.manual_seed(self.seed)
        np.random.seed(self.seed)

        class Net(nn.Module):
            def __init__(s, d, h):
                super().__init__()
                s.gru = nn.GRU(d, h, batch_first=True)
                s.drop = nn.Dropout(0.2)
                s.out = nn.Linear(h, K)

            def forward(s, x):
                _, h = s.gru(x)
                return s.out(s.drop(h[-1]))

        self.net = Net(self.X.shape[1], self.hidden)
        opt = torch.optim.Adam(self.net.parameters(), lr=self.lr)
        loss_fn = nn.CrossEntropyLoss(weight=torch.tensor(w_class, dtype=torch.float32))
        yt = torch.from_numpy(np.asarray(y, np.int64))
        best, best_state, bad = -1.0, None, 0
        self.history = []
        for epoch in range(self.epochs):
            t0 = time.time()
            self.net.train()
            order = np.random.permutation(len(rows))
            total = 0.0
            for b in range(0, len(order), self.batch):
                sel = order[b:b + self.batch]
                opt.zero_grad()
                loss = loss_fn(self.net(self._windows(rows[sel])), yt[sel])
                loss.backward()
                opt.step()
                total += float(loss) * len(sel)
            pred = self.predict_proba(rows_val).argmax(1)
            f1 = f1_score(y_val, pred, average="macro", labels=sorted(set(y_val)), zero_division=0)
            self.history.append({"epoch": epoch + 1, "loss": round(total / len(rows), 4),
                                 "val_macro_f1": round(float(f1), 4), "seconds": round(time.time() - t0, 1)})
            print(f"  GRU epoch {epoch + 1}: loss {total / len(rows):.3f}  val macro-F1 {f1:.3f}"
                  f"  ({time.time() - t0:.0f}s)", flush=True)
            if f1 > best:
                best, bad = f1, 0
                best_state = {k: v.clone() for k, v in self.net.state_dict().items()}
            else:
                bad += 1
                if bad >= self.patience:
                    break
        self.net.load_state_dict(best_state)
        self.best_val_macro_f1 = round(float(best), 4)
        return self

    def predict_proba(self, rows: np.ndarray) -> np.ndarray:
        import torch
        self.net.eval()
        out = []
        with torch.no_grad():
            for b in range(0, len(rows), 4096):
                out.append(torch.softmax(self.net(self._windows(rows[b:b + 4096])), 1).numpy())
        return np.concatenate(out) if out else np.zeros((0, K))


def run_job(job: str, out: str) -> None:
    """Train on the rows of JOB (an .npz that ml.compare.run_gru writes) and write the GRU's
    probabilities for the validation and test rows, its timings and its epochs to OUT."""
    with np.load(job) as f:
        d = dict(f)
    g = GRUModel(epochs=int(d["epochs"]))
    g.prepare(d["X"], d["users"], d["train"])
    t0 = time.time()
    g.fit(d["train"], d["y_train"], d["class_weights"], d["val"], d["y_val"])
    fit_s = time.time() - t0
    two = d["test"][:2]
    np.savez(out, pv=g.predict_proba(d["val"]), pt=g.predict_proba(d["test"]), fit_seconds=fit_s,
             latency_ms=latency_ms(lambda: g.predict_proba(two)), history=json.dumps(g.history))


if __name__ == "__main__":
    warnings.filterwarnings("ignore", category=UserWarning)     # as in ml.compare
    run_job(*sys.argv[1:3])
