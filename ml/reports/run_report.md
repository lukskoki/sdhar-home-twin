# Full ML run: what was done, why, and results

Machine: MacBook Pro (Mac17,9), Apple M5 Pro (15 cores), 24 GB RAM, Python 3.14.6, run on 2026-11-28.

## 1. Setup
- **What:** checked out branch `ml-model` (commit `aea3aaa`), created `.venv-ml`, installed `ml/requirements-gru.txt` (includes PyTorch for the GRU baseline).
- **Why:** a clean, reproducible environment; no code was changed.
- **Result:** installed without errors.

## 2. Data
- **What:** `./ml/download_data.sh` (SDHAR-HOME, 62 day zips) and `python -m ml.data`.
- **Why:** the comparison and the twin's model are trained on the real SDHAR-HOME recordings.
- **Result:** all 62 days loaded; activity hours per resident printed (largest classes: OUT HOME ~550 h, SLEEP 384 h / 474 h, WATCH TV 108 h / 73 h; smallest: LAUNDRY, MEDITATE, TAKE MEDS < 3 h).

## 3. Sanity tests
- **What:** `python -m pytest ml/tests -q` before training.
- **Why:** check the data and feature code (online features must equal offline ones) before spending 1–2 h on the run.
- **Result:** 15 passed, 4 skipped (the model tests, since no model exists yet).

## 4. Model comparison (`python -m ml.compare`)
- **What:** `caffeinate -i python -m ml.compare`.
- **Result:** failed after 1 s, before any training: LightGBM could not load `libomp.dylib` (the OpenMP runtime is not installed on this Mac). Not a code problem; fix is `brew install libomp`, then rerun. Installed libomp with Homebrew (LightGBM 4.7.0 now imports) and pulled b555562 (README note on libomp), then restarted the run.
- **Why compare:** pick the best model for the twin on held-out days by comparing simple baselines (hour prior, logistic regression), a random forest, LightGBM and a GRU.
- **Result (2nd try):** failed after 12 s, right after building features (178,558 rows x 158 features). `pd.merge_asof` in `ml/dataset.py:57` (`attach_labels`) refuses to join `datetime64[ns, UTC]` feature minutes with `datetime64[us, UTC]` label starts. This comes from pandas 3.1.1 (installed because requirements don't pin pandas), which keeps microsecond resolution instead of converting to nanoseconds. Needs a code fix (cast both keys to the same unit) or pinning `pandas<3`. Fixed upstream in 17da61e (all timestamps go through `schema.utc_ns`, pandas < 4 pinned). Pulled it, reinstalled requirements, re-ran `ml.data` and the tests (15 passed, 4 skipped), then started the 3rd compare run.
- **Result (3rd try):** got past the label merge and through feature selection (chose "without absolute temperature/humidity"), hour prior, logistic regression and random forest, but was killed during the GRU at ~18:28 when the terminal session that had started it ended (no error, the process was tied to that session).
- **4th try (21:01):** restarted detached with `nohup caffeinate -ims` so it no longer depends on the session. Hung in the GRU again: after 1 h the process was asleep at 0 % CPU. A stack sample showed it waiting forever on an OpenMP barrier, with three copies of `libomp.dylib` loaded (sklearn's, PyTorch's and Homebrew's for LightGBM). Small tests showed LightGBM + PyTorch deadlock in one process (even with 1 torch thread), while sklearn + PyTorch is fine. So the 3rd run was most likely stuck the same way, not just killed.
- **Fix (environment only, no code change):** run with `DYLD_LIBRARY_PATH=.venv-ml/lib/python3.14/site-packages/torch/lib`, so LightGBM loads PyTorch's libomp and only one OpenMP runtime exists. The variable is set via `/usr/bin/env` right before Python, because macOS strips `DYLD_*` when going through `sh`/`caffeinate`.
- **5th try (22:05):** one libomp loaded, GRU trains at ~2 s per epoch. **Finished in 3 min (179 s)**, exit 0. The whole run turned out to be minutes, not hours: the earlier "long" runs were the deadlock.
- **Results** (test = days 48-62, 41,091 minutes; full tables in `comparison.md`):

| model | test acc | test macro-F1 | F1 TAKE MEDS |
| --- | --- | --- | --- |
| hour-of-day prior | 60.3% | 0.113 | 0.000 |
| logistic regression | 78.5% | 0.481 | 0.429 |
| random forest | 86.5% | 0.549 | 0.621 |
| **LightGBM (chosen)** | **87.0%** | **0.579** | **0.710** |
| GRU (30 min) | 80.0% | 0.460 | 0.357 |
| dataset authors' predictions | 72.5% | 0.248 | 0.222 |

  - Absolute temperature/humidity were dropped: training is April-May and the test is June, so their levels leave the training range (74% of test minutes out of range). Dropping them raised test macro-F1 from 0.559 to 0.579.
  - Sliding-window features beat both the single snapshot (0.483) and the GRU on sequences (0.460).
  - The ambient sensors carry most of the signal: without them macro-F1 falls to 0.360, without BLE to 0.511.
  - The model is fairer to user1 than to user2 (macro-F1 0.654 vs 0.530).

## 5. Twin's model (`python -m ml.train`)
- **What:** trains the chosen setup (LightGBM, 154 features) on days 1-40, with the same `DYLD_LIBRARY_PATH`.
- **Why:** this is the model the digital twin loads for live predictions.
- **Result:** 25 s. `ml/model/model.txt` (4.0 MB) + `meta.json`. Validation: accuracy 90.6%, macro-F1 0.631. The HMM smoothing did not help on validation, so it is not used. Predictions below confidence 0.444 become UNKNOWN.

## 6. Final tests
- `pytest ml/tests -q`: **19 passed** (the 4 model tests now run too).

## Note for teammates (macOS)
LightGBM (Homebrew libomp) and PyTorch (its own libomp) deadlock in one process. This run therefore used `DYLD_LIBRARY_PATH=<venv>/lib/python3.x/site-packages/torch/lib`.

**No longer needed (commit 4cffb6c):** `ml.compare` now trains the GRU in its own process (`python -m ml.gru`), which never loads LightGBM. A quick run on this Mac at 22:31 finished without the variable (exit 0, 203 s, same GRU epochs as in the cloud), and the 19 tests pass.
