# Qwen local results (12/12 trials)

| Mode | Passed | Logical median (s) | Wall median (s) | Output tokens | Input tokens | Reported cached tokens | Peak input | Tools | Forks | Raw calls | Control calls | Unmetered requests | Paired logical speedup |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| normal | 4/4 | 3.87 | 7.90 | 2,796 | 3,666 | 0 (4/4 requests) | 922 | 0 | 0 | 0 | 8 | 0 | — |
| branch-tool+ready-think | 3/4 | 4.79 | 10.13 | 5,963 | 20,295 | 5,452 (16/20 requests) | 1,388 | 0 | 16 | 4 | 42 | 0 | 0.69× (n=3) |
| branch-tool+ready-compose | 3/4 | 2.28 | 7.19 | 4,326 | 20,691 | 9,095 (20/20 requests) | 1,454 | 0 | 16 | 0 | 40 | 0 | 1.43× (n=3) |

| Task | Repeat | Candidate | Ordinary pass | Candidate pass | Logical ordinary → candidate (s) | Forks | Joined outputs | Logical scheduling headroom (s) |
|---|---:|---|---|---|---:|---:|---:|---:|
| joint-decision-1 | 0 | branch-tool+ready-think | True | True | 2.225 → 3.220 | 4 | 4 | 2.315 |
| joint-decision-2 | 0 | branch-tool+ready-think | True | True | 4.010 → 5.550 | 4 | 4 | 2.740 |
| joint-decision-3 | 0 | branch-tool+ready-think | True | False | 3.985 → 4.030 | 4 | 4 | 3.110 |
| joint-decision-4 | 0 | branch-tool+ready-think | True | True | 3.760 → 5.995 | 4 | 4 | 2.855 |
| joint-decision-1 | 0 | branch-tool+ready-compose | True | True | 2.225 → 1.555 | 4 | 4 | 2.445 |
| joint-decision-2 | 0 | branch-tool+ready-compose | True | True | 4.010 → 3.795 | 4 | 4 | 2.930 |
| joint-decision-3 | 0 | branch-tool+ready-compose | True | True | 3.985 → 2.235 | 4 | 4 | 3.105 |
| joint-decision-4 | 0 | branch-tool+ready-compose | True | False | 3.760 → 2.325 | 4 | 4 | 3.240 |

| Mode | Labeled answers correct | Complete groups passed |
|---|---:|---:|
| normal | 16/16 | 4/4 |
| branch-tool+ready-think | 16/16 | 3/4 |
| branch-tool+ready-compose | 15/16 | 3/4 |

Logical decode uses 200 tokens/s per active continuation. Unmetered requests have unknown decode time. Paired speedups include jointly passing trials with complete metering only. Scheduling headroom is the emitted tokens of that exact trace at a single serial clock minus its measured logical critical path. It does not predict what a serial model would have emitted.
