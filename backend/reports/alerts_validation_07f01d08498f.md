# Alert rules on the validation days 41-47

Rules version `07f01d08498f`, made by `python -m backend.evaluate` on 2026-11-30. Definitions: backend/evaluate.py.

| routine | windows | confirmed (of which not in the labels) | suppressed | raised normal | raised low | false alerts | correct alerts | misses at home |
|---|---|---|---|---|---|---|---|---|
| user1-eat-1 | 7 | 1 (0) | 6 (not detected (likely out) 6) | 0 | 0 | 0 | 0 | 0 |
| user1-eat-4 | 7 | 5 (0) | 2 (not detected (likely out) 2) | 0 | 0 | 0 | 0 | 0 |
| user1-eat-5 | 7 | 5 (1) | 2 (not detected (likely out) 2) | 0 | 0 | 0 | 0 | 0 |
| user2-eat-1 | 7 | 5 (2) | 1 (not detected (likely out) 1) | 0 | 1 | 0 | 1 | 0 |
| user2-eat-3 | 7 | 6 (0) | 1 (not detected (likely out) 1) | 0 | 0 | 0 | 0 | 0 |
| user2-take-meds-2 | 6 | 4 (1) | 1 (not detected (likely out) 1) | 0 | 1 | 0 | 1 | 1 |
| all | 41 | 26 (4) | 13 (not detected (likely out) 13) | 0 | 2 | 0 | 2 | 1 |

## Every window

| routine | start (UTC) | twin | confidence / reasons | labelled minutes | out | unlabelled | span | verdict |
|---|---|---|---|---|---|---|---|---|
| user1-eat-1 | 2022-06-02T03:56 | suppressed | not detected (likely out) | 3 | 52 | 0 | 63 |  |
| user2-eat-1 | 2022-06-02T06:08 | seen |  | 0 | 0 | 91 | 285 |  |
| user1-eat-4 | 2022-06-02T12:56 | seen |  | 36 | 4 | 0 | 92 |  |
| user1-eat-5 | 2022-06-02T19:26 | seen |  | 66 | 56 | 0 | 136 |  |
| user2-eat-3 | 2022-06-02T19:28 | seen |  | 65 | 52 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-02T20:51 | raised | low model unsure for 3 min | 0 | 0 | 0 | 231 | correct alert |
| user1-eat-1 | 2022-06-03T03:56 | suppressed | not detected (likely out) | 4 | 43 | 0 | 63 |  |
| user2-eat-1 | 2022-06-03T06:08 | raised | low model unsure for 7 min | 0 | 0 | 0 | 285 | correct alert |
| user1-eat-4 | 2022-06-03T12:56 | seen |  | 36 | 0 | 0 | 92 |  |
| user1-eat-5 | 2022-06-03T19:26 | suppressed | not detected (likely out) | 0 | 136 | 0 | 136 |  |
| user2-eat-3 | 2022-06-03T19:28 | seen |  | 121 | 0 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-03T20:51 | seen |  | 2 | 0 | 0 | 231 |  |
| user1-eat-1 | 2022-06-04T03:56 | suppressed | not detected (likely out) | 0 | 63 | 0 | 63 |  |
| user2-eat-1 | 2022-06-04T06:08 | seen |  | 0 | 176 | 0 | 285 |  |
| user1-eat-4 | 2022-06-04T12:56 | suppressed | not detected (likely out) | 0 | 0 | 92 | 92 |  |
| user1-eat-5 | 2022-06-04T19:26 | suppressed | not detected (likely out) | 0 | 0 | 136 | 136 |  |
| user2-eat-3 | 2022-06-04T19:28 | suppressed | not detected (likely out) | 0 | 126 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-04T20:51 | suppressed | not detected (likely out) | 0 | 88 | 0 | 231 |  |
| user1-eat-1 | 2022-06-05T03:56 | suppressed | not detected (likely out) | 0 | 0 | 63 | 63 |  |
| user2-eat-1 | 2022-06-05T06:08 | seen |  | 8 | 264 | 0 | 285 |  |
| user1-eat-4 | 2022-06-05T12:56 | suppressed | not detected (likely out) | 0 | 0 | 92 | 92 |  |
| user1-eat-5 | 2022-06-05T19:26 | seen |  | 85 | 0 | 19 | 136 |  |
| user2-eat-3 | 2022-06-05T19:28 | seen |  | 78 | 11 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-05T20:51 | seen |  | 0 | 0 | 0 | 231 | miss at home |
| user1-eat-1 | 2022-06-06T03:56 | seen |  | 5 | 44 | 0 | 63 |  |
| user2-eat-1 | 2022-06-06T06:08 | seen |  | 11 | 264 | 0 | 285 |  |
| user1-eat-4 | 2022-06-06T12:56 | seen |  | 48 | 14 | 0 | 92 |  |
| user1-eat-5 | 2022-06-06T19:26 | seen |  | 36 | 0 | 0 | 136 |  |
| user2-eat-3 | 2022-06-06T19:28 | seen |  | 39 | 3 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-06T20:51 | seen |  | 1 | 0 | 0 | 231 |  |
| user1-eat-1 | 2022-06-07T03:56 | suppressed | not detected (likely out) | 4 | 52 | 0 | 63 |  |
| user2-eat-1 | 2022-06-07T06:08 | suppressed | not detected (likely out) | 0 | 63 | 0 | 285 |  |
| user1-eat-4 | 2022-06-07T12:56 | seen |  | 57 | 18 | 0 | 92 |  |
| user1-eat-5 | 2022-06-07T19:26 | seen |  | 45 | 69 | 0 | 136 |  |
| user2-eat-3 | 2022-06-07T19:28 | seen |  | 46 | 71 | 0 | 127 |  |
| user2-take-meds-2 | 2022-06-07T20:51 | seen |  | 1 | 0 | 0 | 231 |  |
| user1-eat-1 | 2022-06-08T03:56 | suppressed | not detected (likely out) | 3 | 40 | 0 | 63 |  |
| user2-eat-1 | 2022-06-08T06:08 | seen |  | 25 | 0 | 0 | 285 |  |
| user1-eat-4 | 2022-06-08T12:56 | seen |  | 19 | 18 | 0 | 92 |  |
| user1-eat-5 | 2022-06-08T19:26 | seen |  | 0 | 60 | 0 | 136 |  |
| user2-eat-3 | 2022-06-08T19:28 | seen |  | 41 | 86 | 0 | 127 |  |

## Data alerts raised

sensor_stale: 1
