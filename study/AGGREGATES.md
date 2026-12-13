# Hosted pilot experimental aggregates

| Fixture | Mode | Success | Exact typed bodies | Exact readback, EOS normalized | Median s | Cut requests |
|---|---|---:|---:|---:|---:|---:|
| dsml-runtime-cut | parallel | 3/5 | 3/5 | 3/5 | 2.91 | 20 |
| dsml-runtime-cut | serial | 1/5 | 4/5 | 1/5 | 4.84 | 20 |
| dsml-runtime-scoped | parallel | 4/5 | 4/5 | 4/5 | 3.72 | 0 |
| dsml-runtime-scoped | serial | 4/5 | 4/5 | 4/5 | 6.16 | 0 |
| dsml-runtime-seeded | parallel | 3/5 | 5/5 | 5/5 | 3.21 | 0 |
| dsml-runtime-seeded | serial | 2/5 | 2/5 | 2/5 | 4.23 | 0 |
| dsml-runtime | parallel | 0/5 | 0/5 | 0/5 | 2.36 | 0 |
| dsml-runtime | serial | 0/5 | 0/5 | 0/5 | 2.25 | 0 |

| Suite | Mode | Success / graded | Agent s | Batches | Forks | Join | Cache/input | USD metered |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| swe-ansible-extra | fork | 2/2 | 60.69 | 0 | 0 | 0 | 95% | 0.03407 |
| swe-ansible-extra | normal | 2/2 | 65.37 | 0 | 0 | 0 | 93% | 0.04095 |
| swe-ansible-extra | tool | 1/2 | 73.82 | 0 | 0 | 0 | 94% | 0.03964 |
| swe-ansible-v3 | fork | 1/1 | 82.83 | 0 | 0 | 0 | 97% | 0.02544 |
| swe-ansible-v3 | normal | 1/1 | 107.36 | 0 | 0 | 0 | 96% | 0.03331 |
| swe-ansible-v3 | tool | 1/1 | 77.45 | 0 | 0 | 0 | 95% | 0.02353 |
| swe-openlibrary-extra | fork | 1/1 | 84.79 | 0 | 0 | 0 | 95% | 0.02838 |
| swe-openlibrary-extra | normal | 1/1 | 67.68 | 0 | 0 | 0 | 95% | 0.02316 |
| swe-openlibrary-extra | tool | 1/1 | 78.53 | 0 | 0 | 0 | 94% | 0.02919 |
| swe-openlibrary-old-final | fork | 1/1 | 87.47 | 1 | 3 | 1 | 93% | 0.02413+ |
| swe-openlibrary-old-final | normal | 0/1 | 36.08 | 0 | 0 | 0 | 71% | 0.01252 |
| swe-openlibrary-old-final | tool | 0/1 | 38.42 | 0 | 0 | 0 | 77% | 0.01281 |
| swe-openlibrary-v3 | fork | 1/1 | 90.70 | 0 | 0 | 0 | 95% | 0.03032 |
| swe-openlibrary-v3 | normal | 1/1 | 90.45 | 0 | 0 | 0 | 95% | 0.03817 |
| swe-openlibrary-v3 | tool | 1/1 | 93.12 | 0 | 0 | 0 | 95% | 0.03173 |
| swe-qutebrowser-slots | fork | 2/2 | 47.45 | 2 | 9 | 1 | 93% | 0.02404+ |
| swe-qutebrowser-slots | normal | 1/2 | 45.83 | 0 | 0 | 0 | 93% | 0.02930 |
| swe-qutebrowser-slots | tool | 2/2 | 52.06 | 0 | 0 | 0 | 91% | 0.02401 |
| swe-qutebrowser-v4 | fork | 1/1 | 38.09 | 1 | 4 | 0 | 93% | 0.00974+ |
| swe-qutebrowser-v4 | normal | 1/1 | 44.89 | 0 | 0 | 0 | 91% | 0.01358 |
| swe-qutebrowser-v4 | tool | 1/1 | 48.29 | 1 | 0 | 1 | 81% | 0.02874 |

A + after cost marks requests without provider usage, including client-truncated streams.

| Fixed checkpoint | Mode | Success | Stage median s | Incomplete batches |
|---|---|---:|---:|---:|
| swe-fixed-checkpoint | fork | 0/3 | 3.83 | 3 |
| swe-fixed-checkpoint | normal | 2/3 | 5.95 | 1 |
| swe-fixed-checkpoint | tool | 3/3 | 4.26 | 0 |
| swe-fixed-isolated-leaf | fork | 0/3 | 2.86 | 3 |
| swe-fixed-isolated-leaf | normal | 2/3 | 5.51 | 1 |
| swe-fixed-isolated-leaf | tool | 3/3 | 3.45 | 0 |
| swe-fixed-slots | fork | 1/3 | 3.94 | 0 |
| swe-fixed-slots | normal | 3/3 | 6.99 | 0 |
| swe-fixed-slots | tool | 3/3 | 4.28 | 0 |
| swe-openlibrary-checkpoint | fork | 1/3 | 3.65 | 1 |
| swe-openlibrary-checkpoint | normal | 3/3 | 5.92 | 0 |
| swe-openlibrary-checkpoint | tool | 3/3 | 4.56 | 0 |
| swe-plan-sensitivity | fork-explicit-condition | 3/4 | 3.34 | 0 |
| swe-plan-sensitivity | fork-original | 0/4 | 4.24 | 0 |
| swe-qutebrowser-checkpoint | fork | 2/3 | 1.74 | 1 |
| swe-qutebrowser-checkpoint | normal | 3/3 | 4.84 | 0 |
| swe-qutebrowser-checkpoint | tool | 3/3 | 1.82 | 0 |
| swe-qutebrowser-checkpoint-retry | fork | 1/3 | 1.81 | 1 |
| swe-qutebrowser-checkpoint-retry | normal | 3/3 | 4.50 | 0 |
| swe-qutebrowser-checkpoint-retry | tool | 2/3 | 1.77 | 0 |
