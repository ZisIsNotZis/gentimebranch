# Qwen local results (24/24 trials)

| Mode | Passed | Logical median (s) | Wall median (s) | Output tokens | Input tokens | Reported cached tokens | Peak input | Tools | Forks | Raw calls | Control calls | Unmetered requests | Paired logical speedup |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| normal | 4/8 | 1.81 | 16.17 | 3,566 | 23,627 | 18,263 (32/32 requests) | 1,354 | 33 | 0 | 0 | 66 | 0 | — |
| branch-native+codec | 5/8 | 1.42 | 15.00 | 3,028 | 46,334 | — | 1,283 | 29 | 13 | 54 | 85 | 0 | 1.24× (n=4) |
| branch-tool+codec | 5/8 | 1.57 | 19.55 | 8,449 | 54,891 | 25,968 (45/64 requests) | 1,792 | 47 | 19 | 19 | 134 | 0 | 1.12× (n=4) |

| Task | Repeat | Candidate | Ordinary pass | Candidate pass | Logical ordinary → candidate (s) | Forks | Joined outputs | Logical scheduling headroom (s) |
|---|---:|---|---|---|---:|---:|---:|---:|
| dispatch-notes | 0 | branch-native+codec | False | False | 2.995 → 1.840 | 2 | 2 | 0.520 |
| inventory-reports | 0 | branch-native+codec | True | True | 1.605 → 1.490 | 2 | 2 | 0.295 |
| newline-edge | 0 | branch-native+codec | False | True | 1.740 → 1.010 | 1 | 1 | 0.070 |
| paired-configs | 0 | branch-native+codec | True | True | 1.870 → 1.335 | 2 | 2 | 0.250 |
| python-module | 0 | branch-native+codec | True | True | 5.330 → 1.280 | 1 | 1 | 0.190 |
| route-consistency | 0 | branch-native+codec | False | False | 2.100 → 3.115 | 3 | 3 | 0.425 |
| single-notice | 0 | branch-native+codec | False | False | 0.855 → 1.700 | 1 | 1 | 0.135 |
| xml-filter | 0 | branch-native+codec | True | True | 1.335 → 1.345 | 1 | 1 | 0.140 |
| dispatch-notes | 0 | branch-tool+codec | False | False | 2.995 → 14.335 | 3 | 2 | 0.475 |
| inventory-reports | 0 | branch-tool+codec | True | True | 1.605 → 2.780 | 3 | 1 | 0.000 |
| newline-edge | 0 | branch-tool+codec | False | True | 1.740 → 1.640 | 1 | 1 | 0.000 |
| paired-configs | 0 | branch-tool+codec | True | True | 1.870 → 1.510 | 2 | 2 | 0.125 |
| python-module | 0 | branch-tool+codec | True | True | 5.330 → 1.320 | 1 | 1 | 0.000 |
| route-consistency | 0 | branch-tool+codec | False | False | 2.100 → 16.975 | 7 | 2 | 0.290 |
| single-notice | 0 | branch-tool+codec | False | False | 0.855 → 1.460 | 1 | 1 | 0.000 |
| xml-filter | 0 | branch-tool+codec | True | True | 1.335 → 1.335 | 1 | 1 | 0.000 |

Logical decode uses 200 tokens/s per active continuation. Unmetered requests have unknown decode time. Paired speedups include jointly passing trials with complete metering only. Scheduling headroom is the emitted tokens of that exact trace at a single serial clock minus its measured logical critical path. It does not predict what a serial model would have emitted.
