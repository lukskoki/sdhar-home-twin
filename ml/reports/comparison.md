# Activity model comparison

Train days 1-40 (105,208 labelled minutes), validation days 41-47 (17,989), test days 48-62 (41,091). 158 features per resident-minute (154 used by the models). Models and settings are chosen on validation; every test number is computed once. Run took 3 min.

## 1. Feature design: seasonal drift (lecture 6)

| features | n | val macro-F1 | test acc | test macro-F1 | F1 EAT | F1 TAKE MEDS | acc ±10 min | val minutes out of range | test minutes out of range |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| all features | 158 | 0.623 | 86.8% | 0.559 | 0.796 | 0.581 | 88.9% | 0.9% | 74.2% |
| without absolute temperature/humidity | 154 | 0.631 | 87.0% | 0.579 | 0.776 | 0.710 | 88.9% | 0.5% | 1.5% |

Training covers late April to May and the replay plays June: the absolute temperature and humidity follow the weather and leave the training range, while their 15-minute changes (cooking, showering) do not. Rule (drop the levels unless validation macro-F1 falls by more than 0.01): **without absolute temperature/humidity**, dropped temp_th1, temp_th2, humi_th1, humi_th2.

## 2. Models (one per family, lecture 4)

| model | family | features | val macro-F1 | test acc | test macro-F1 | F1 EAT | F1 TAKE MEDS | acc ±10 min | fit s | ms per minute |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| hour-of-day prior | baseline | 154 | 0.123 | 60.3% | 0.113 | 0.424 | 0.000 | 63.7% | 0.0 | 0.15 |
| logistic regression | statistical | 154 | 0.494 | 78.5% | 0.481 | 0.647 | 0.429 | 81.0% | 1.9 | 0.15 |
| random forest | classical ML | 154 | 0.594 | 86.5% | 0.549 | 0.783 | 0.621 | 88.5% | 2.2 | 15.16 |
| LightGBM | classical ML | 154 | 0.631 | 87.0% | 0.579 | 0.776 | 0.710 | 88.9% | 9.5 | 0.31 |
| GRU (30 min sequence) | deep learning | 59 | 0.545 | 80.0% | 0.460 | 0.753 | 0.357 | 82.4% | 15.1 | 0.26 |
| dataset authors' predictions (97.2% of test minutes) | baseline |  |  | 72.5% | 0.248 | 0.239 | 0.222 | 75.9% |  |  |
| LightGBM on the same minutes |  |  |  | 87.8% | 0.585 | 0.784 | 0.710 | 89.7% |  |  |

Chosen: **LightGBM** (highest validation macro-F1 among the models the twin can run without PyTorch). The strategy experiments below use LightGBM; validation, drift and failures use the chosen model.

Per resident on the test days (accuracy / macro-F1), fairness (lecture 6):

| model | user1 | user2 |
| --- | --- | --- |
| hour-of-day prior | 63.3% / 0.155 | 57.3% / 0.088 |
| logistic regression | 82.4% / 0.550 | 74.5% / 0.450 |
| random forest | 90.0% / 0.643 | 83.0% / 0.509 |
| LightGBM | 89.9% / 0.654 | 84.0% / 0.530 |
| GRU (30 min sequence) | 83.7% / 0.564 | 76.3% / 0.394 |

## 3. Representations (lecture 3)

| variant | features | val macro-F1 | test acc | test macro-F1 | F1 EAT | F1 TAKE MEDS | acc ±10 min |
| --- | --- | --- | --- | --- | --- | --- | --- |
| time snapshot (LightGBM) | 59 | 0.493 | 83.9% | 0.483 | 0.664 | 0.480 | 86.0% |
| sliding windows (LightGBM) | 154 | 0.631 | 87.0% | 0.579 | 0.776 | 0.710 | 88.9% |
| time series (GRU on snapshots) | 59 | 0.545 | 80.0% | 0.460 | 0.753 | 0.357 | 82.4% |

Time snapshot = only the state at this minute. Sliding windows = plus counts over the last 5 and 15 min and time since each sensor fired. Time series = a GRU reads the last 30 snapshots.

## 4. Data sources (LightGBM)

| variant | features | val macro-F1 | test acc | test macro-F1 | F1 EAT | F1 TAKE MEDS | acc ±10 min |
| --- | --- | --- | --- | --- | --- | --- | --- |
| time only | 4 | 0.165 | 57.0% | 0.181 | 0.424 | 0.000 | 60.6% |
| + BLE room | 21 | 0.361 | 76.0% | 0.340 | 0.566 | 0.038 | 78.6% |
| + ambient sensors | 152 | 0.621 | 87.2% | 0.565 | 0.781 | 0.667 | 89.2% |
| + wristband (all) | 154 | 0.631 | 87.0% | 0.579 | 0.776 | 0.710 | 88.9% |
| all but BLE | 136 | 0.603 | 81.7% | 0.511 | 0.712 | 0.556 | 83.9% |
| all but ambient | 23 | 0.356 | 77.1% | 0.360 | 0.555 | 0.133 | 79.8% |

## 5. Class weights (LightGBM)

| variant | features | val macro-F1 | test acc | test macro-F1 | F1 EAT | F1 TAKE MEDS | acc ±10 min |
| --- | --- | --- | --- | --- | --- | --- | --- |
| none | 154 | 0.607 | 86.5% | 0.513 | 0.779 | 0.476 | 88.8% |
| balanced (inverse frequency, cap 100) | 154 | 0.574 | 86.2% | 0.570 | 0.771 | 0.448 | 88.0% |
| square root of inverse frequency, cap 30 (used) |  | 0.631 | 87.0% | 0.579 | 0.776 | 0.710 | 88.9% |

## 6. Temporal smoothing of LightGBM probabilities (HMM)

| variant | features | val macro-F1 | test acc | test macro-F1 | F1 EAT | F1 TAKE MEDS | acc ±10 min |
| --- | --- | --- | --- | --- | --- | --- | --- |
| none |  | 0.631 | 87.0% | 0.579 | 0.776 | 0.710 | 88.9% |
| moving average 3 min (causal) |  | 0.566 | 86.5% | 0.530 | 0.772 | 0.231 | 89.2% |
| HMM forward filter (causal, live) |  | 0.556 | 86.2% | 0.519 | 0.780 | 0.191 | 89.6% |
| HMM Viterbi (offline, uses the future) |  | 0.595 | 87.2% | 0.574 | 0.805 | 0.609 | 89.5% |

Transitions from the training labels (mean probability of staying in the same activity from one minute to the next: 0.8458). Chosen on validation: power 1.0, divided by the class prior. Use the filter live: no (it must beat no smoothing on validation macro-F1).

## 7. One model for both residents or one each (test accuracy / macro-F1)

| resident | one model for both | one model each |
| --- | --- | --- |
| user1 | 89.9% / 0.654 | 90.7% / 0.633 |
| user2 | 84.0% / 0.530 | 83.1% / 0.453 |

## 8. Data leakage: random split vs split by day (lecture 3)

| split | train minutes | test acc | test macro-F1 | F1 EAT | F1 TAKE MEDS | acc ±10 min |
| --- | --- | --- | --- | --- | --- | --- |
| random split of minutes (75/25, days 1-62) | 123,154 | 97.1% | 0.893 | 0.943 | 0.778 | 98.4% |
| split by day (train 1-47, test 48-62) | 123,197 | 86.7% | 0.574 | 0.773 | 0.714 | 88.7% |

The random split overestimates accuracy by 10.5 points and macro-F1 by 0.319: neighbouring minutes share their sliding windows, so the test minutes are almost copies of training minutes (Tello, Degeler & Lazovik 2024).

## 9. Static vs periodic retraining (lecture 5), offline what-if

| model | test acc | test macro-F1 | F1 EAT | F1 TAKE MEDS | acc ±10 min |
| --- | --- | --- | --- | --- | --- |
| static (trained on days 1-40) | 87.0% | 0.579 | 0.776 | 0.710 | 88.9% |
| retrained weekly on all earlier days | 86.7% | 0.579 | 0.784 | 0.667 | 88.6% |

The retrained model learns from test days before each week it predicts, so it is only a what-if. The deployed model stays the static one: the rubric asks for training only on data before the replay.

## 10. Reporting invalid conditions (lectures 5 and 6)

**UNKNOWN for low confidence.** Below a top probability of 0.44 the validation predictions are more often wrong than right, so the twin says UNKNOWN. On the test days that is 5.2% of minutes; accuracy on the rest rises from 87.0% to 89.7%, and 24.9% of all errors are caught.

**An activity the model never saw** (trained without it):

| left out | test minutes | flagged UNKNOWN | other minutes flagged | called instead |
| --- | --- | --- | --- | --- |
| WORK | 625 | 44.3% | 7.5% | OTHER 91.0%, WATCH TV 4.8%, EAT 1.9% |
| COOK | 255 | 51.8% | 8.4% | MAKE SIMPLE FOOD 52.5%, OTHER 17.6%, EAT 11.4% |

**Out-of-range inputs** (outside the 0.1-99.9 percentile of training, 10 continuous features): 1.5% of test minutes; accuracy there 74.5% vs 87.1% elsewhere. Most flagged: d15_humi_th1 (0.5%), powe_p1 (0.4%), d15_temp_th2 (0.4%), d15_humi_th2 (0.2%), powe_p2 (0.1%).

**Cross-model validation** (the chosen model against a second model, lecture 6):

| second model | agree | accuracy when they agree | when they disagree | share of errors in disagreements |
| --- | --- | --- | --- | --- |
| forest | 94.9% | 89.5% | 39.6% | 23.8% |
| logreg | 83.6% | 91.3% | 64.7% | 44.4% |
| gru | 85.3% | 91.2% | 62.5% | 42.2% |

**Abstraction vs resolution** (lecture 6): 19 activities give accuracy 87.0% and macro-F1 0.579; the same predictions in 9 coarse groups give 88.7% and 0.777.

**Silent sensors** (one sensor silent 1.5x longer than its longest silence in training while the rest of the home reports): on the real validation days 18.4% of minutes, on the real test days 32.9%. Flagged: v1 on days 43, 44, 58, 59, 60, 61, 62.

**Interpretability**: share of LightGBM gain by feature group: ambient_window 44.6%, ambient_now 16.3%, ble_now 14.4%, time 12.8%, ble_window 8.3%, wearable_now 2.1%, wearable_window 1.1%, own_room_window 0.4%. Top features: hour_sin (7.5%), powe_p1 (6.6%), since_fix (6.6%), me_away (5.4%), illu_l2 (4.3%), ago_c6 (3.0%), hour_cos (2.9%), n15_v5 (2.7%), me_bedroom (2.7%), illu_l1 (2.3%).

## 11. Sensors failing during the test days (lecture 6, degraded sensors)

| sensor failure | LightGBM acc | macro-F1 | F1 EAT | F1 TAKE MEDS | forest acc | logistic acc | the warning for it | all warnings (share of minutes) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none (all sensors work) | 87.0% | 0.579 | 0.776 | 0.710 | 86.5% | 78.5% |  | sensor v1 silent 32.9%, wristband silent 17.6% |
| wristbands off | 86.2% | 0.560 | 0.765 | 0.688 | 86.0% | 79.7% | wristband silent: 77.4% of minutes, first after 0.5 h | wristband silent 77.4%, sensor v1 silent 32.9% |
| BLE off | 62.5% | 0.233 | 0.486 | 0.000 | 43.2% | 53.1% | no BLE fix: 72.5% of minutes, first after 0.2 h | no BLE fix 72.5%, sensor v1 silent 32.9% |
| medicine drawer (c2) off | 86.9% | 0.540 | 0.776 | 0.000 | 86.4% | 77.8% | sensor c2 silent: 89.9% of minutes, first after 36.2 h | sensor c2 silent 89.9%, sensor v1 silent 32.9%, wristband silent 17.6% |
| kitchen motion (m6) off | 86.4% | 0.519 | 0.760 | 0.667 | 85.5% | 68.5% | sensor m6 silent: 96.6% of minutes, first after 12.2 h | sensor m6 silent 96.6%, sensor v1 silent 32.9%, wristband silent 17.6% |

The models were trained with every sensor working. Warnings are checked every 15 minutes of the test days. A wristband that is taken off and a bed sensor that stopped on day 58 also warn in the run without failures: those are real.

## 12. Masked sensor: the BLE room estimated from the other sensors (lecture 6)

Test accuracy 81.3% (always guessing the most common room: 42.7%). Per room: bathroom 56.8%, kitchen 57.5%, bedroom 80.4%, study 29.3%, hallway 24.8%, living_room 38.8%, away 97.6%.

## 13. Drift per day (lecture 6)

| day | accuracy | macro-F1 | mean PSI | features with PSI > 0.25 | label JS divergence |
| --- | --- | --- | --- | --- | --- |
| 41 | 94.3% | 0.708 | 0.089 | 8.7% | 0.021 |
| 42 | 84.3% | 0.660 | 0.064 | 6.7% | 0.038 |
| 43 | 95.6% | 0.574 | 0.255 | 22.7% | 0.102 |
| 44 | 91.1% | 0.562 | 0.178 | 16.0% | 0.053 |
| 45 | 91.0% | 0.798 | 0.052 | 4.0% | 0.041 |
| 46 | 86.2% | 0.591 | 0.107 | 9.3% | 0.028 |
| 47 | 93.4% | 0.769 | 0.070 | 8.0% | 0.015 |
| 48 | 93.1% | 0.673 | 0.065 | 5.3% | 0.015 |
| 49 | 92.6% | 0.820 | 0.132 | 11.3% | 0.046 |
| 50 | 97.5% | 0.706 | 0.098 | 5.3% | 0.065 |
| 51 | 81.4% | 0.536 | 0.419 | 30.7% | 0.109 |
| 52 | 76.3% | 0.637 | 0.137 | 10.0% | 0.042 |
| 53 | 81.0% | 0.461 | 0.119 | 9.3% | 0.026 |
| 54 | 87.3% | 0.552 | 0.101 | 8.0% | 0.019 |
| 55 | 94.5% | 0.714 | 0.108 | 4.7% | 0.036 |
| 56 | 92.2% | 0.643 | 0.129 | 8.7% | 0.023 |
| 57 | 93.4% | 0.801 | 0.141 | 12.0% | 0.052 |
| 58 | 66.0% | 0.457 | 0.195 | 10.7% | 0.032 |
| 59 | 78.1% | 0.637 | 0.167 | 14.0% | 0.028 |
| 60 | 93.2% | 0.762 | 0.187 | 10.0% | 0.024 |
| 61 | 82.4% | 0.666 | 0.177 | 8.0% | 0.029 |
| 62 | 91.7% | 0.713 | 0.197 | 8.7% | 0.032 |

Spearman correlation of daily accuracy with mean PSI: -0.219 (p = 0.329); with label divergence: 0.026 (p = 0.909). Most drifting features on the test days: temp_th1 (8.204), temp_th2 (8.158), humi_th2 (5.704), humi_th1 (3.47), ago_v1 (3.1), illu_l2 (2.591), ago_v8 (2.207), powe_p1 (1.107). Not used by the model: temp_th1, temp_th2, humi_th2, humi_th1.
