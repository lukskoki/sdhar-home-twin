# Alert rules on the validation days 41-47

Rules version `afde6e4ed388`, made by `python -m backend.evaluate` on 2026-11-30. Definitions: backend/evaluate.py.

| routine | windows | confirmed (of which not in the labels) | suppressed | raised normal | raised low | false alerts | correct alerts | misses at home |
|---|---|---|---|---|---|---|---|---|
| user1-eat-4 | 7 | 5 (0) | 2 (not detected (likely out) 2) | 0 | 0 | 0 | 0 | 0 |
| user1-eat-5 | 7 | 5 (1) | 2 (not detected (likely out) 2) | 0 | 0 | 0 | 0 | 0 |
| user2-eat-1 | 7 | 5 (2) | 1 (not detected (likely out) 1) | 0 | 1 | 0 | 1 | 0 |
| user2-eat-3 | 7 | 6 (0) | 1 (not detected (likely out) 1) | 0 | 0 | 0 | 0 | 0 |
| user2-take-meds-2 | 6 | 4 (1) | 1 (not detected (likely out) 1) | 0 | 1 | 0 | 1 | 1 |
| all | 34 | 25 (4) | 7 (not detected (likely out) 7) | 0 | 2 | 0 | 2 | 1 |

## Every window

| routine | start (UTC) | twin | confidence / reasons | labelled minutes | out | unlabelled | span | verdict |
|---|---|---|---|---|---|---|---|---|
| user2-eat-1 | 2022-06-02T06:08 | seen |  | 0 | 0 | 91 | 285 |  |
| user1-eat-4 | 2022-06-02T12:56 | seen |  | 36 | 4 | 0 | 92 |  |
| user1-eat-5 | 2022-06-02T19:26 | seen |  | 66 | 56 | 0 | 136 |  |
| user2-eat-3 | 2022-06-02T19:28 | seen |  | 65 | 52 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-02T20:51 | raised | low model unsure for 3 min | 0 | 0 | 0 | 231 | correct alert |
| user2-eat-1 | 2022-06-03T06:08 | raised | low model unsure for 7 min | 0 | 0 | 0 | 285 | correct alert |
| user1-eat-4 | 2022-06-03T12:56 | seen |  | 36 | 0 | 0 | 92 |  |
| user1-eat-5 | 2022-06-03T19:26 | suppressed | not detected (likely out) | 0 | 136 | 0 | 136 |  |
| user2-eat-3 | 2022-06-03T19:28 | seen |  | 121 | 0 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-03T20:51 | seen |  | 2 | 0 | 0 | 231 |  |
| user2-eat-1 | 2022-06-04T06:08 | seen |  | 0 | 176 | 0 | 285 |  |
| user1-eat-4 | 2022-06-04T12:56 | suppressed | not detected (likely out) | 0 | 0 | 92 | 92 |  |
| user1-eat-5 | 2022-06-04T19:26 | suppressed | not detected (likely out) | 0 | 0 | 136 | 136 |  |
| user2-eat-3 | 2022-06-04T19:28 | suppressed | not detected (likely out) | 0 | 126 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-04T20:51 | suppressed | not detected (likely out) | 0 | 88 | 0 | 231 |  |
| user2-eat-1 | 2022-06-05T06:08 | seen |  | 8 | 264 | 0 | 285 |  |
| user1-eat-4 | 2022-06-05T12:56 | suppressed | not detected (likely out) | 0 | 0 | 92 | 92 |  |
| user1-eat-5 | 2022-06-05T19:26 | seen |  | 85 | 0 | 19 | 136 |  |
| user2-eat-3 | 2022-06-05T19:28 | seen |  | 78 | 11 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-05T20:51 | seen |  | 0 | 0 | 0 | 231 | miss at home |
| user2-eat-1 | 2022-06-06T06:08 | seen |  | 11 | 264 | 0 | 285 |  |
| user1-eat-4 | 2022-06-06T12:56 | seen |  | 48 | 14 | 0 | 92 |  |
| user1-eat-5 | 2022-06-06T19:26 | seen |  | 36 | 0 | 0 | 136 |  |
| user2-eat-3 | 2022-06-06T19:28 | seen |  | 39 | 3 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-06T20:51 | seen |  | 1 | 0 | 0 | 231 |  |
| user2-eat-1 | 2022-06-07T06:08 | suppressed | not detected (likely out) | 0 | 63 | 0 | 285 |  |
| user1-eat-4 | 2022-06-07T12:56 | seen |  | 57 | 18 | 0 | 92 |  |
| user1-eat-5 | 2022-06-07T19:26 | seen |  | 45 | 69 | 0 | 136 |  |
| user2-eat-3 | 2022-06-07T19:28 | seen |  | 46 | 71 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-07T20:51 | seen |  | 1 | 0 | 0 | 231 |  |
| user2-eat-1 | 2022-06-08T06:08 | seen |  | 25 | 0 | 0 | 285 |  |
| user1-eat-4 | 2022-06-08T12:56 | seen |  | 19 | 18 | 0 | 92 |  |
| user1-eat-5 | 2022-06-08T19:26 | seen |  | 0 | 60 | 0 | 136 |  |
| user2-eat-3 | 2022-06-08T19:28 | seen |  | 41 | 86 | 0 | 127 |  |

## Data alerts raised

sensor_stale: 1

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
