# Qwen local results (24/24 trials)

| Mode | Passed | Logical median (s) | Wall median (s) | Output tokens | Input tokens | Reported cached tokens | Peak input | Tools | Forks | Raw calls | Control calls | Unmetered requests | Paired logical speedup |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| normal | 6/8 | 1.71 | 5.67 | 3,340 | 23,539 | 18,164 (32/32 requests) | 1,571 | 34 | 0 | 0 | 65 | 0 | — |
| branch-native+codec-serial | 8/8 | 2.24 | 8.53 | 3,973 | 56,221 | — | 1,431 | 36 | 16 | 63 | 95 | 0 | 0.93× (n=6) |
| branch-native+codec | 8/8 | 1.70 | 8.78 | 3,860 | 46,445 | — | 1,513 | 31 | 13 | 54 | 85 | 0 | 1.08× (n=6) |

| Task | Repeat | Candidate | Ordinary pass | Candidate pass | Logical ordinary → candidate (s) | Forks | Joined outputs | Logical scheduling headroom (s) |
|---|---:|---|---|---|---:|---:|---:|---:|
| dispatch-notes | 0 | branch-native+codec-serial | True | True | 2.450 → 2.415 | 2 | 2 | 0.000 |
| inventory-reports | 0 | branch-native+codec-serial | True | True | 1.760 → 2.065 | 2 | 2 | 0.000 |
| newline-edge | 0 | branch-native+codec-serial | False | True | 1.025 → 2.945 | 1 | 1 | 0.000 |
| paired-configs | 0 | branch-native+codec-serial | True | True | 1.780 → 1.735 | 2 | 2 | 0.000 |
| python-module | 0 | branch-native+codec-serial | True | True | 1.080 → 1.585 | 1 | 1 | 0.000 |
| route-consistency | 0 | branch-native+codec-serial | False | True | 5.890 → 3.545 | 6 | 3 | 0.000 |
| single-notice | 0 | branch-native+codec-serial | True | True | 1.065 → 3.965 | 1 | 1 | 0.000 |
| xml-filter | 0 | branch-native+codec-serial | True | True | 1.650 → 1.610 | 1 | 1 | 0.000 |
| dispatch-notes | 0 | branch-native+codec | True | True | 2.450 → 1.820 | 2 | 2 | 0.650 |
| inventory-reports | 0 | branch-native+codec | True | True | 1.760 → 1.675 | 2 | 2 | 0.265 |
| newline-edge | 0 | branch-native+codec | False | True | 1.025 → 4.755 | 1 | 1 | 0.070 |
| paired-configs | 0 | branch-native+codec | True | True | 1.780 → 1.490 | 2 | 2 | 0.250 |
| python-module | 0 | branch-native+codec | True | True | 1.080 → 1.315 | 1 | 1 | 0.135 |
| route-consistency | 0 | branch-native+codec | False | True | 5.890 → 1.725 | 3 | 3 | 0.425 |
| single-notice | 0 | branch-native+codec | True | True | 1.065 → 2.975 | 1 | 1 | 0.135 |
| xml-filter | 0 | branch-native+codec | True | True | 1.650 → 1.475 | 1 | 1 | 0.140 |

Logical decode uses 200 tokens/s per active continuation. Unmetered requests have unknown decode time. Paired speedups include jointly passing trials with complete metering only. Scheduling headroom is the emitted tokens of that exact trace at a single serial clock minus its measured logical critical path. It does not predict what a serial model would have emitted.
