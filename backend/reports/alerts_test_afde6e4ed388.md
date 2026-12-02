# Alert rules on the test days 48-62

Rules version `afde6e4ed388`, made by `python -m backend.evaluate --final` on 2026-11-30. Definitions: backend/evaluate.py.

**Days 48-52 were looked at before this evaluation.** During slice S2 (30 Nov 2026), before alert-rule decisions were restricted to the validation days 41-47, days 48-52 were played at 3600x and every judged window was compared with the labels (12 confirmed, 17 suppressed, 2 raised; the 13 June medication notice for user2 was a false alert: the labels show the dose was taken). That look shaped choice 2 of S2 (minutes the model is unsure about lower an alert's confidence and never suppress it), which was then kept on principle and checked on days 41-47. So days 48-52 are not untouched for these rules; days 53-62 are. The summary below is given for 48-62 and for 53-62 alone.

### Days 48-62

| routine | windows | confirmed (of which not in the labels) | suppressed | raised normal | raised low | false alerts | correct alerts | misses at home |
|---|---|---|---|---|---|---|---|---|
| user1-eat-4 | 15 | 10 (0) | 5 (not detected (likely out) 5) | 0 | 0 | 0 | 0 | 0 |
| user1-eat-5 | 15 | 13 (0) | 2 (not detected (likely out) 2) | 0 | 0 | 0 | 0 | 0 |
| user2-eat-1 | 15 | 6 (1) | 6 (not detected (likely out) 6) | 0 | 3 | 0 | 3 | 1 |
| user2-eat-3 | 15 | 10 (2) | 5 (not detected (likely out) 5) | 0 | 0 | 0 | 0 | 0 |
| user2-take-meds-2 | 14 | 5 (0) | 3 (not detected (likely out) 3) | 0 | 6 | 2 | 4 | 0 |
| all | 74 | 44 (3) | 21 (not detected (likely out) 21) | 0 | 9 | 2 | 7 | 1 |

### Days 53-62 only (never looked at before)

| routine | windows | confirmed (of which not in the labels) | suppressed | raised normal | raised low | false alerts | correct alerts | misses at home |
|---|---|---|---|---|---|---|---|---|
| user1-eat-4 | 10 | 7 (0) | 3 (not detected (likely out) 3) | 0 | 0 | 0 | 0 | 0 |
| user1-eat-5 | 10 | 10 (0) | 0 (-) | 0 | 0 | 0 | 0 | 0 |
| user2-eat-1 | 10 | 3 (0) | 4 (not detected (likely out) 4) | 0 | 3 | 0 | 3 | 0 |
| user2-eat-3 | 10 | 9 (2) | 1 (not detected (likely out) 1) | 0 | 0 | 0 | 0 | 0 |
| user2-take-meds-2 | 9 | 4 (0) | 0 (-) | 0 | 5 | 1 | 4 | 0 |
| all | 49 | 33 (2) | 8 (not detected (likely out) 8) | 0 | 8 | 1 | 7 | 0 |

## Every window

| routine | start (UTC) | twin | confidence / reasons | labelled minutes | out | unlabelled | span | verdict |
|---|---|---|---|---|---|---|---|---|
| user2-eat-1 | 2022-06-09T06:08 | seen |  | 0 | 0 | 0 | 285 | miss at home |
| user1-eat-4 | 2022-06-09T12:56 | seen |  | 49 | 14 | 0 | 92 |  |
| user1-eat-5 | 2022-06-09T19:26 | seen |  | 27 | 61 | 0 | 136 |  |
| user2-eat-3 | 2022-06-09T19:28 | suppressed | not detected (likely out) | 0 | 127 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-09T20:51 | suppressed | not detected (likely out) | 0 | 231 | 0 | 231 |  |
| user2-eat-1 | 2022-06-10T06:08 | suppressed | not detected (likely out) | 0 | 85 | 0 | 285 |  |
| user1-eat-4 | 2022-06-10T12:56 | seen |  | 33 | 0 | 0 | 92 |  |
| user1-eat-5 | 2022-06-10T19:26 | seen |  | 53 | 0 | 0 | 136 |  |
| user2-eat-3 | 2022-06-10T19:28 | suppressed | not detected (likely out) | 0 | 105 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-10T20:51 | suppressed | not detected (likely out) | 0 | 231 | 0 | 231 |  |
| user2-eat-1 | 2022-06-11T06:08 | seen |  | 28 | 0 | 0 | 285 |  |
| user1-eat-4 | 2022-06-11T12:56 | suppressed | not detected (likely out) | 0 | 92 | 0 | 92 |  |
| user1-eat-5 | 2022-06-11T19:26 | suppressed | not detected (likely out) | 0 | 136 | 0 | 136 |  |
| user2-eat-3 | 2022-06-11T19:28 | suppressed | not detected (likely out) | 0 | 127 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-11T20:51 | suppressed | not detected (likely out) | 0 | 231 | 0 | 231 |  |
| user2-eat-1 | 2022-06-12T06:08 | suppressed | not detected (likely out) | 0 | 0 | 285 | 285 |  |
| user1-eat-4 | 2022-06-12T12:56 | suppressed | not detected (likely out) | 0 | 0 | 92 | 92 |  |
| user1-eat-5 | 2022-06-12T19:26 | suppressed | not detected (likely out) | 0 | 0 | 107 | 136 |  |
| user2-eat-3 | 2022-06-12T19:28 | suppressed | not detected (likely out) | 0 | 0 | 114 | 127 |  |
| user2-take-meds-2 | 2022-06-12T20:51 | seen |  | 1 | 0 | 31 | 231 |  |
| user2-eat-1 | 2022-06-13T06:08 | seen |  | 13 | 0 | 0 | 285 |  |
| user1-eat-4 | 2022-06-13T12:56 | seen |  | 39 | 19 | 0 | 92 |  |
| user1-eat-5 | 2022-06-13T19:26 | seen |  | 33 | 5 | 0 | 136 |  |
| user2-eat-3 | 2022-06-13T19:28 | seen |  | 30 | 0 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-13T20:51 | raised | low model unsure for 9 min | 1 | 0 | 0 | 231 | false alert |
| user2-eat-1 | 2022-06-14T06:08 | raised | low model unsure for 27 min | 0 | 0 | 0 | 285 | correct alert |
| user1-eat-4 | 2022-06-14T12:56 | suppressed | not detected (likely out) | 0 | 88 | 0 | 92 |  |
| user1-eat-5 | 2022-06-14T19:26 | seen |  | 63 | 0 | 0 | 136 |  |
| user2-eat-3 | 2022-06-14T19:28 | seen |  | 62 | 0 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-14T20:51 | raised | low model unsure for 7 min | 0 | 0 | 0 | 231 | correct alert |
| user2-eat-1 | 2022-06-15T06:08 | raised | low model unsure for 31 min | 0 | 0 | 0 | 285 | correct alert |
| user1-eat-4 | 2022-06-15T12:56 | suppressed | not detected (likely out) | 30 | 21 | 0 | 92 |  |
| user1-eat-5 | 2022-06-15T19:26 | seen |  | 24 | 0 | 0 | 136 |  |
| user2-eat-3 | 2022-06-15T19:28 | seen |  | 36 | 24 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-15T20:51 | raised | low model unsure for 8 min | 0 | 0 | 0 | 231 | correct alert |
| user2-eat-1 | 2022-06-16T06:08 | seen |  | 15 | 219 | 0 | 285 |  |
| user1-eat-4 | 2022-06-16T12:56 | seen |  | 20 | 55 | 0 | 92 |  |
| user1-eat-5 | 2022-06-16T19:26 | seen |  | 41 | 62 | 0 | 136 |  |
| user2-eat-3 | 2022-06-16T19:28 | seen |  | 32 | 81 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-16T20:51 | seen |  | 2 | 0 | 0 | 231 |  |
| user2-eat-1 | 2022-06-17T06:08 | raised | low model unsure for 47 min | 0 | 0 | 0 | 285 | correct alert |
| user1-eat-4 | 2022-06-17T12:56 | suppressed | not detected (likely out) | 0 | 77 | 0 | 92 |  |
| user1-eat-5 | 2022-06-17T19:26 | seen |  | 35 | 3 | 0 | 136 |  |
| user2-eat-3 | 2022-06-17T19:28 | suppressed | not detected (likely out) | 0 | 109 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-17T20:51 | seen |  | 1 | 26 | 0 | 231 |  |
| user2-eat-1 | 2022-06-18T06:08 | seen |  | 8 | 266 | 0 | 285 |  |
| user1-eat-4 | 2022-06-18T12:56 | seen |  | 33 | 0 | 0 | 92 |  |
| user1-eat-5 | 2022-06-18T19:26 | seen |  | 40 | 0 | 0 | 136 |  |
| user2-eat-3 | 2022-06-18T19:28 | seen |  | 40 | 59 | 5 | 127 |  |
| user2-take-meds-2 | 2022-06-18T20:51 | seen |  | 1 | 0 | 0 | 231 |  |
| user2-eat-1 | 2022-06-19T06:08 | suppressed | not detected (likely out) | 24 | 50 | 0 | 285 |  |
| user1-eat-4 | 2022-06-19T12:56 | seen |  | 28 | 0 | 0 | 92 |  |
| user1-eat-5 | 2022-06-19T19:26 | seen |  | 78 | 0 | 0 | 136 |  |
| user2-eat-3 | 2022-06-19T19:28 | seen |  | 0 | 127 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-19T20:51 | raised | low model unsure for 37 min | 0 | 231 | 0 | 231 | correct alert |
| user2-eat-1 | 2022-06-20T06:08 | suppressed | not detected (likely out) | 0 | 102 | 40 | 285 |  |
| user1-eat-4 | 2022-06-20T12:56 | seen |  | 32 | 21 | 0 | 92 |  |
| user1-eat-5 | 2022-06-20T19:26 | seen |  | 25 | 0 | 0 | 136 |  |
| user2-eat-3 | 2022-06-20T19:28 | seen |  | 27 | 0 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-20T20:51 | raised | low model unsure for 16 min | 0 | 0 | 0 | 231 | correct alert |
| user2-eat-1 | 2022-06-21T06:08 | seen |  | 32 | 125 | 0 | 285 |  |
| user1-eat-4 | 2022-06-21T12:56 | seen |  | 45 | 18 | 0 | 92 |  |
| user1-eat-5 | 2022-06-21T19:26 | seen |  | 38 | 0 | 0 | 136 |  |
| user2-eat-3 | 2022-06-21T19:28 | seen |  | 36 | 0 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-21T20:51 | seen |  | 1 | 0 | 0 | 231 |  |
| user2-eat-1 | 2022-06-22T06:08 | suppressed | not detected (likely out) | 12 | 239 | 0 | 285 |  |
| user1-eat-4 | 2022-06-22T12:56 | seen |  | 35 | 4 | 0 | 92 |  |
| user1-eat-5 | 2022-06-22T19:26 | seen |  | 80 | 0 | 0 | 136 |  |
| user2-eat-3 | 2022-06-22T19:28 | seen |  | 78 | 0 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-22T20:51 | raised | low model unsure for 18 min | 1 | 0 | 0 | 231 | false alert |
| user2-eat-1 | 2022-06-23T06:08 | suppressed | not detected (likely out) | 0 | 277 | 0 | 285 |  |
| user1-eat-4 | 2022-06-23T12:56 | seen |  | 50 | 16 | 0 | 92 |  |
| user1-eat-5 | 2022-06-23T19:26 | seen |  | 36 | 0 | 0 | 136 |  |
| user2-eat-3 | 2022-06-23T19:28 | seen |  | 0 | 16 | 0 | 127 |  |

## Data alerts raised

sensor_stale: 1

## Location against the labels

Madrid days recorded for at least 50%: 15. Minute by minute over the recorded, labelled minutes; OUT HOME is the label. *Either* is what the twin counts as time out of home.

| resident | BLE away: precision / recall | hall rule likely out: precision / recall | either: precision / recall | labelled OUT HOME min (of which BLE could not place) | time out within 15 min of the labels (labelled minutes only) | night bathroom visits, BLE = labels (in the labelled sleep span) |
|---|---|---|---|---|---|---|
| user1 | 80.3% / 4.5% | 92.2% / 94.6% | 91.6% / 99.1% | 8,383 (0) | 10 of 15 days (mean difference 45.5 min) | 7 of 13 nights (BLE 9, labels 0) |
| user2 | 83.5% / 3.8% | 93.5% / 82.3% | 93.0% / 86.1% | 8,074 (0) | 7 of 15 days (mean difference -40.2 min) | 4 of 11 nights (BLE 10, labels 0) |
| all | 81.7% / 4.2% | 92.8% / 88.6% | 92.3% / 92.7% | 16,457 (0) | 17 of 30 days (mean difference 2.7 min) | 11 of 24 nights (BLE 19, labels 0) |

| day | resident | recorded | time out over the labelled minutes: twin / labels (min) | either: precision / recall | night bathroom: BLE / labels |
|---|---|---|---|---|---|
| 2022-06-09 | user1 | 92% | 661 / 668 | 100.0% / 99.0% | - |
| 2022-06-09 | user2 | 92% | 355 / 369 | 100.0% / 96.2% | - |
| 2022-06-10 | user1 | 100% | 497 / 500 | 100.0% / 99.4% | 2 / 0 |
| 2022-06-10 | user2 | 100% | 841 / 880 | 100.0% / 95.6% | - |
| 2022-06-11 | user1 | 100% | 577 / 583 | 100.0% / 99.0% | 1 / 0 |
| 2022-06-11 | user2 | 100% | 833 / 868 | 100.0% / 96.0% | 2 / 0 |
| 2022-06-12 | user1 | 100% | 491 / 445 | 90.6% / 100.0% | - |
| 2022-06-12 | user2 | 100% | 444 / 444 | 100.0% / 100.0% | - |
| 2022-06-13 | user1 | 100% | 915 / 543 | 58.8% / 99.1% | 0 / 0 |
| 2022-06-13 | user2 | 100% | 116 / 121 | 100.0% / 95.9% | 0 / 0 |
| 2022-06-14 | user1 | 100% | 732 / 739 | 99.9% / 98.9% | 0 / 0 |
| 2022-06-14 | user2 | 100% | 210 / 255 | 100.0% / 82.3% | 1 / 0 |
| 2022-06-15 | user1 | 100% | 1015 / 754 | 74.3% / 100.0% | 0 / 0 |
| 2022-06-15 | user2 | 100% | 332 / 358 | 99.1% / 91.9% | 2 / 0 |
| 2022-06-16 | user1 | 100% | 714 / 723 | 99.9% / 98.6% | 0 / 0 |
| 2022-06-16 | user2 | 100% | 809 / 815 | 100.0% / 99.3% | 1 / 0 |
| 2022-06-17 | user1 | 100% | 872 / 877 | 99.9% / 99.3% | 0 / 0 |
| 2022-06-17 | user2 | 100% | 352 / 358 | 99.7% / 98.0% | 0 / 0 |
| 2022-06-18 | user1 | 100% | 50 / 20 | 34.0% / 85.0% | 2 / 0 |
| 2022-06-18 | user2 | 100% | 806 / 840 | 99.4% / 95.4% | 0 / 0 |
| 2022-06-19 | user1 | 100% | 251 / 257 | 99.6% / 97.3% | 0 / 0 |
| 2022-06-19 | user2 | 100% | 614 / 411 | 18.2% / 27.3% | 0 / 0 |
| 2022-06-20 | user1 | 100% | 593 / 594 | 99.2% / 99.0% | 1 / 0 |
| 2022-06-20 | user2 | 100% | 519 / 1074 | 98.3% / 47.5% | - |
| 2022-06-21 | user1 | 100% | 618 / 601 | 96.3% / 99.0% | 1 / 0 |
| 2022-06-21 | user2 | 100% | 208 / 234 | 100.0% / 88.9% | 2 / 0 |
| 2022-06-22 | user1 | 100% | 534 / 530 | 98.7% / 99.4% | 0 / 0 |
| 2022-06-22 | user2 | 100% | 233 / 239 | 100.0% / 97.5% | 1 / 0 |
| 2022-06-23 | user1 | 100% | 546 / 549 | 99.5% / 98.9% | 2 / 0 |
| 2022-06-23 | user2 | 100% | 799 / 808 | 100.0% / 98.9% | 1 / 0 |

## Routines (learned on days 1-40)

Monitored only with support >= 50 % and, on >= 50 % of the occurrences, the labelled activity long enough to meet the seen rule (backend/baselines.py).

| routine | window (local) | support | monitorable share | monitored | reason |
|---|---|---|---|---|---|
| user1-eat-1 | 05:56-05:59 | 0.64 | 0.24 | no | not monitored: too short to confirm: only 24% of occurrences last >= 5 labelled EAT min (median 3 min, IQR 3-4) |
| user1-eat-2 | 08:44-08:44 | 0.03 | 1.00 | no | not monitored: support 3% < 50% |
| user1-eat-3 | 11:15-12:01 | 0.23 | 1.00 | no | not monitored: support 23% < 50% |
| user1-eat-4 | 14:56-15:27 | 0.72 | 1.00 | yes | monitored: support 72% >= 50%; long enough to confirm: 100% of occurrences last >= 5 labelled EAT min (median 34 min, IQR 28-37) |
| user1-eat-5 | 21:26-22:42 | 0.82 | 1.00 | yes | monitored: support 82% >= 50%; long enough to confirm: 100% of occurrences last >= 5 labelled EAT min (median 35.5 min, IQR 30-44) |
| user1-take-meds-1 | 06:06-06:14 | 0.13 | 0.80 | no | not monitored: support 13% < 50% |
| user1-take-meds-2 | 11:27-11:37 | 0.05 | 1.00 | no | not monitored: support 5% < 50% |
| user1-take-meds-3 | 14:40-15:41 | 0.13 | 1.00 | no | not monitored: support 13% < 50% |
| user1-take-meds-4 | 20:34-00:11 | 0.23 | 1.00 | no | not monitored: support 23% < 50% |
| user2-eat-1 | 08:08-11:53 | 0.80 | 0.90 | yes | monitored: support 79% >= 50%; long enough to confirm: 90% of occurrences last >= 5 labelled EAT min (median 12 min, IQR 8-28) |
| user2-eat-2 | 14:55-15:27 | 0.41 | 1.00 | no | not monitored: support 41% < 50% |
| user2-eat-3 | 21:28-22:35 | 0.64 | 1.00 | yes | monitored: support 64% >= 50%; long enough to confirm: 100% of occurrences last >= 5 labelled EAT min (median 41 min, IQR 32-42) |
| user2-take-meds-1 | 05:54-05:54 | 0.03 | 1.00 | no | not monitored: support 3% < 50% |
| user2-take-meds-2 | 22:51-01:42 | 0.77 | 0.87 | yes | monitored: support 77% >= 50%; long enough to confirm: 87% of occurrences last >= 1 labelled TAKE MEDS min (median 1 min, IQR 1-1) |
