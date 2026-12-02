# Assignment results: development results on the validation split

**Development results on the validation split, not final claims** (protocol v1.2 section 6). The confirmatory run is
on the test split, once, with exactly these settings. Raw numbers: `ai_lab/results/assignment_validation.json`,
`assignment_validation_instances.csv`, chart `assignment_validation_runtime.png`.

## 1. How the instances were built

- Validation riders grouped by the hour of their wanted time. The largest batch is **08:00-09:00 with 88 unique
  riders** (and their candidate rides).
- For each size 5, 10, 20, 40 and 80: **10 instances**, each a seeded draw of distinct riders from that batch
  (seed (2026, size, instance)). Riders repeat across instances (all 88 appear somewhere), so the instances are not
  independent: the intervals below are descriptive.
- Candidates are the rows of `pairs.csv`; weights are the raw Naive Bayes probabilities; node limit 100,000.
- No driver has a confirmed booking in the simulated data.

## 2. Methods (mean over the 10 instances, 95% bootstrap interval over instances)

Matched rate = matched riders / riders in the instance. Total probability = sum of P(good) of the matched pairs.
Violations = pairs breaking a constraint, summed over the 10 instances. The Hungarian rows cover only the instances
where it applies (7 at size 5, 3 at size 10), so their means are over fewer instances.

| Riders | Method | Matched rate | Total probability | Violations |
|---:|---|---|---|---:|
| 5 | **solver** | 1.000 [1.000, 1.000] | 3.96 [3.81, 4.10] | 0 |
| 5 | greedy | 1.000 [1.000, 1.000] | 3.96 [3.81, 4.10] | 0 |
| 5 | random | 1.000 [1.000, 1.000] | 3.10 [2.82, 3.36] | 0 |
| 5 | nearest driver (descriptive) | 1.000 [1.000, 1.000] | 3.24 [2.93, 3.56] | 2 |
| 5 | independent top choice (descriptive) | 0.980 [0.940, 1.000] | 3.88 [3.67, 4.08] | 0 |
| 10 | **solver** | 1.000 [1.000, 1.000] | 7.77 [7.58, 7.93] | 0 |
| 10 | greedy | 1.000 [1.000, 1.000] | 7.75 [7.56, 7.92] | 0 |
| 10 | random | 1.000 [1.000, 1.000] | 5.83 [5.42, 6.22] | 3 |
| 10 | nearest driver | 1.000 [1.000, 1.000] | 6.18 [5.89, 6.46] | 1 |
| 10 | independent top choice | 0.900 [0.850, 0.950] | 7.01 [6.66, 7.40] | 0 |
| 20 | **solver** | 1.000 [1.000, 1.000] | 15.42 [15.16, 15.63] | 0 |
| 20 | greedy | 0.980 [0.965, 0.995] | 14.92 [14.50, 15.27] | 0 |
| 20 | random | 1.000 [1.000, 1.000] | 11.74 [11.39, 12.11] | 2 |
| 20 | nearest driver | 0.995 [0.985, 1.000] | 11.91 [11.41, 12.39] | 8 |
| 20 | independent top choice | 0.775 [0.730, 0.820] | 12.13 [11.36, 12.87] | 3 |
| 40 | **solver** | 0.953 [0.925, 0.978] | 26.43 [25.55, 27.24] | 0 |
| 40 | greedy | 0.858 [0.832, 0.883] | 25.43 [24.60, 26.16] | 0 |
| 40 | random | 0.893 [0.878, 0.905] | 20.81 [20.22, 21.43] | 14 |
| 40 | nearest driver | 0.910 [0.885, 0.932] | 22.38 [21.50, 23.32] | 20 |
| 40 | independent top choice | 0.608 [0.580, 0.633] | 18.69 [17.99, 19.35] | 11 |
| 80 | **solver** | 0.662 [0.654, 0.670] | 32.86 [32.50, 33.24] | 0 |
| 80 | greedy | 0.581 [0.578, 0.585] | 35.66 [35.49, 35.84] | 0 |
| 80 | random | 0.651 [0.639, 0.664] | 29.91 [29.25, 30.52] | 32 |
| 80 | nearest driver | 0.648 [0.641, 0.654] | 31.77 [31.44, 32.12] | 31 |
| 80 | independent top choice | 0.412 [0.408, 0.417] | 25.74 [25.45, 26.01] | 20 |

**Reading:**
- The solver never breaks a constraint. Random, nearest driver and independent top choice do (the same-driver
  overlap rule): up to 32 violations at 80 riders. Their matched rates are therefore not achievable as they stand.
- At 5 and 10 riders greedy ties the solver almost exactly (the problem is easy). From 20 riders the solver matches
  more riders than greedy (1.000 vs 0.980; 0.953 vs 0.858 at 40; 0.662 vs 0.581 at 80).
- **At 80 riders greedy has the higher probability sum (35.66 vs 32.86).** That is not a failure of the objective:
  the solver puts matching more riders first (lexicographic), so it accepts lower-probability pairs to serve more
  people. Greedy serves fewer riders with better pairs.
- Independent top choice shows the conflict problem: when every rider grabs its own best ride, many lose it to an
  earlier rider (only 41% matched at 80 riders).

## 3. Agreement with the Hungarian reference

| Riders | Instances where Hungarian applies | Solver equals Hungarian | Largest gap |
|---:|---:|---:|---:|
| 5 | 7 of 10 | 7 | 0 |
| 10 | 3 of 10 | 3 | 0 |
| 20, 40, 80 | 0 of 10 | - | - |

The protocol applies the Hungarian method only where no driver has two rides in the instance; from 20 riders on,
every instance has such a driver. In the tests (random instances) the solver equals Hungarian on 250 of 250
instances and brute force on 100 of 100 tiny instances with overlaps.

## 4. Run time and the node limit

| Riders | Solver median / 95th percentile | Nodes median (max) | Instances at the node limit | Hungarian median | Greedy median |
|---:|---|---|---:|---:|---:|
| 5 | 0.10 ms / 0.21 ms | 0 (7) | 0 of 10 | 0.05 ms | 0.04 ms |
| 10 | 1.0 ms / 4.5 ms | 28.5 (268) | 0 of 10 | 0.07 ms | 0.09 ms |
| 20 | 43 ms / 478 ms | 1,806 (24,799) | 0 of 10 | - | 0.19 ms |
| 40 | 3.1 s / 4.6 s | 100,000 | **10 of 10** | - | 0.55 ms |
| 80 | 2.6 s / 3.1 s | 100,000 | **10 of 10** | - | 1.3 ms |

The solver's run time grows very fast with the number of riders; Hungarian and greedy stay below a few milliseconds.
**From 40 riders the node limit is hit on every instance**, so those answers are the best found, not proven optimal.

**How far from optimal could they be?** A descriptive bound (not pre-registered): the Hungarian method run while
ignoring the same-driver overlap rule solves an easier problem, so no feasible assignment can beat it. Gap between
that bound and the solver: 0 at 5 and 10 riders; at 20 riders 0 matched and 0.04 probability on average (the solver
is proven optimal there, so this is the effect of the overlap rule); at 40 riders 1.4 matched riders (at most 4) and
1.7 probability; at 80 riders 4.2 matched riders (at most 5) and 8.3 probability. The true optimum lies somewhere in
between; the bound may be far from reachable.

## 5. Platt sensitivity (exploratory)

Rerunning the solver on the same 50 instances with Platt-recalibrated probabilities (a = 1.024, b = 0.003) changed
**0 assignments** (0 of 1,550 rider slots). With a slope this close to 1 the recalibration does not change the
choices.

## 6. Open threats

- The instances reuse riders from one batch of 88; they are not independent samples.
- No confirmed bookings exist in the simulated data.
- The solver does not scale to 40+ riders within 100,000 nodes; the test run will show the same.
- The weights are the model's estimates on simulated data.
