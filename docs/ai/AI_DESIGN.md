# Wnesny AI design: CSP assignment and Naive Bayes ranking

Status: design only, written 2026-11-28, before any code or result exists. Read `docs/ai/AUDIT.md` first: it lists
what the current code does. Decisions still open are in `docs/ai/OPEN_QUESTIONS.md`.

---

## A. Problem and scope

**What the AI decides.**

1. **Can this rider and this driver share a trip at all?** A yes or no from hard constraints (the CSP stage).
2. **Among the trips that are possible, which are likely to go well?** A probability from a Naive Bayes model.
3. **For a group of riders and a group of drivers, who goes with whom** so that nobody is double booked (the CSP
   assignment).

**What the AI does not decide.**

- It does not book anything. An assignment is a **suggestion**. The booking is confirmed only after the driver
  accepts, inside a database transaction that re-checks every rule (`request_service.accept_request`).
- It does not judge safety, trust or personality. It never uses gender as evidence.
- It does not set prices (`pricing.py` does that).

**Two usage modes.**

| Mode | Input | Output |
|---|---|---|
| Individual search | one rider's request | the feasible rides, the **top 3** by Naive Bayes probability, each with reasons |
| Batch assignment | many open requests and many open rides | at most one ride per rider and one rider per ride, no overlaps, as many riders matched as possible |

**What the match percentage means.** "The expected probability of a good trip (rated 4 or 5) according to the
model." Shown as for example "74% expected good trip". It is **never** a safety or trust rating, and the page says
so, as it does today.

**Fixed decisions this design follows.** One seat per ride. Door to door: driver from A, pickup B, drop-off C,
driver's destination D; the rider does not walk. Detour `T(A,B) + T(B,C) + T(C,D) - T(A,D) <= 10` minutes.
Driver's estimated arrival at B within 15 minutes of the rider's wanted time. No overlapping confirmed bookings for
one driver.

---

## B. The CSP, formally

### B.1 Notation

- Riders `r1 ... rn`. Each rider has pickup `B`, drop-off `C`, wanted time `w`.
- Rides `d1 ... dm`. A ride is one trip offer by one driver: origin `A`, destination `D`, departure `t0`. One driver
  may offer several rides.
- `T(X, Y)` = travel time in minutes from X to Y (section D says where it comes from).
- For rider r on ride d:
  - `eta(r, d) = t0 + T(A, B)`: when the driver reaches the pickup.
  - `detour(r, d) = T(A,B) + T(B,C) + T(C,D) - T(A,D)`.
  - `busy(r, d) = [t0, t0 + T(A,B) + T(B,C) + T(C,D)]`: the time the driver is occupied.

### B.2 Variables and domains

- **One variable per rider**: `X_r`.
- **Domain**: the rides that pass every unary constraint, plus the special value `NONE` (rider not matched).
  `NONE` is always in the domain, so the problem always has a solution.

### B.3 Constraints

**Unary (checked once, before search; they shrink the domains).** Ride d stays in `D(X_r)` only if:

| # | Constraint | Exact test |
|---|---|---|
| U1 | Seat free | ride d has no accepted request |
| U2 | Detour | `detour(r, d) <= 10` |
| U3 | Pickup time | `abs(eta(r, d) - w) <= 15` |
| U4 | Direction | a separate constraint: pickup before drop-off must not cost more detour than the reverse order. It does not follow from U2: in `CONSTRAINTS.md` example 4 the detour is 4.60 minutes (within the limit) but the reverse order costs 3.93 |
| U5 | Not own ride, not blocked | as `request_service._check_can_request` |
| U6 | Same-gender preference | `gender_service.pair_allowed(driver, rider)` |
| U7 | Driver free | `busy(r, d)` does not overlap any **confirmed** booking of d's driver |
| U8 | Rider free | `busy(r, d)` does not overlap any confirmed booking of the rider |
| U9 | Travel time known | every T needed is available (section D) |

**Binary and global (checked during search).**

| # | Constraint | Meaning |
|---|---|---|
| G1 | One rider per ride | `AllDifferent` over the X values that are not `NONE` |
| G2 | No overlapping bookings for one driver | if `X_r1 = d1` and `X_r2 = d2`, d1 and d2 belong to the same driver, then `busy(r1, d1)` and `busy(r2, d2)` must not overlap |
| G3 | One ride per rider | automatic: each rider is one variable with one value |

G1 is a set of binary "not equal" constraints. G2 is binary between two riders, and it is the one that makes the
problem more than a plain assignment problem.

### B.4 Objective: this is a Constraint Optimization Problem

Compare two complete assignments by the pair, in this order:

1. **Number of matched riders** (more is better).
2. **Sum of Naive Bayes probabilities** of the matched pairs (more is better).

So a solution that matches 3 riders with total probability 1.80 beats one that matches 2 with total 1.70. Unmatched
riders are allowed (`NONE`), but every one costs a whole point on the first criterion.

### B.5 Search procedure

```
solve(variables, domains):
    best = (all NONE)
    backtrack(empty assignment, domains)
    return best, proven_optimal

backtrack(assignment, domains):
    if time is up: stop, proven_optimal = false
    if every variable is assigned:
        if value(assignment) > value(best): best = assignment
        return
    if bound(assignment, domains) <= value(best): return       # prune
    X = MRV: the unassigned variable with the fewest real values left (ties: the rider with the earliest wanted time, then id)
    for each value v of X, best probability first, NONE last:
        new_domains = forward_check(X = v, domains)
        backtrack(assignment + {X = v}, new_domains)
```

- **MRV (minimum remaining values):** pick the rider with the fewest possible rides. A rider with one option is
  placed before a flexible rider takes that option.
- **Forward checking:** after `X = d`, remove d from every other rider's domain (G1), and remove every ride of the
  same driver whose busy interval overlaps (G2). Because `NONE` is always left, forward checking never empties a
  domain. It instead **lowers the bound**, which is what prunes.
- **Bound:** an optimistic value for any completion: `(matched so far + unassigned riders that still have a real
  value, probability so far + sum over those riders of their best remaining probability)`. If it cannot beat the
  best solution, stop this branch.
- **Time limit:** 2 seconds (config). On timeout return the best assignment found and say it is not proven optimal.
- **Value order:** highest probability first, so the first complete assignment is usually good and the bound prunes
  early.

### B.6 Worked example: greedy fails, MRV matches everyone

Three riders, three rides (three different drivers). After the unary constraints the domains and Naive Bayes
probabilities are:

| Rider | Feasible rides (probability) |
|---|---|
| R1 | D1 (0.90), D2 (0.60) |
| R2 | D1 (0.70) |
| R3 | D2 (0.80), D3 (0.50) |

**Greedy by rider order** (each rider takes its best free ride):

1. R1 takes D1 (0.90).
2. R2: D1 is taken. R2 is **unmatched**.
3. R3 takes D2 (0.80).

Result: 2 matched, total 1.70.

**Greedy by best pair overall** (take the highest remaining probability): R1–D1 (0.90), then R3–D2 (0.80), then
R2 has nothing. Also 2 matched, 1.70.

**Backtracking with MRV and forward checking:**

| Step | Domains before the step (real values) | Choice | Forward checking |
|---|---|---|---|
| 1 | R1 {D1, D2}, R2 {D1}, R3 {D2, D3} | MRV picks **R2** (1 value). R2 = D1 | remove D1: R1 {D2}, R3 {D2, D3} |
| 2 | R1 {D2}, R3 {D2, D3} | MRV picks **R1** (1 value). R1 = D2 | remove D2: R3 {D3} |
| 3 | R3 {D3} | R3 = D3 | nothing left |

Result: 3 matched, total 0.70 + 0.60 + 0.50 = 1.80. The bound then proves no better solution exists: any
assignment with 3 matched riders must give R2 = D1, which forces R1 = D2 and R3 = D3. The search returns this one
and stops.

The lesson for the oral exam: greedy grabs R1's best ride and blocks R2's only option. MRV looks at the most
constrained rider first.

---

## C. Validating the solver

**Independent reference: the Hungarian algorithm**, `scipy.optimize.linear_sum_assignment`. It is used **only** in
tests and in `evaluation/`. SciPy is in `evaluation/requirements-analysis.txt`, not in `requirements.txt`, so the
Flask app never imports it. Tests that need it skip themselves when SciPy is missing, as `tests/test_evaluation.py`
already does.

**How to encode our objective for the Hungarian method.** Rows = riders. Columns = rides plus one dummy "unmatched"
column per rider. Cost of a feasible pair = `-(1000 + p)`; cost of an infeasible pair = `+10^6`; cost of a rider's
own dummy = 0; cost of another rider's dummy = `+10^6`. Minimising the total cost then maximises matched riders
first, then total probability: one more matched rider is worth 1000, and the whole sum of probabilities is at most
n, so this holds while n < 1000.

**The honest point.** With one seat per ride and **no overlap constraint**, this is a weighted bipartite assignment
problem. The Hungarian method solves it exactly in `O(n^3)`. Our backtracking search is exponential in the worst
case. **The CSP is not faster.** We still use it because:

1. It is the technique the course asks for, and every step (MRV, forward checking, the bound) can be shown by hand.
2. Each constraint is a separate, readable rule, so we can say exactly why a rider was not matched.
3. It handles constraints the Hungarian method cannot: **G2 (one driver, several rides, no overlap)** is not an
   assignment constraint. With G2, the problem is no longer a plain assignment.

**How agreement proves correctness.**

| Instances | Reference | What must agree |
|---|---|---|
| No driver has two rides (no G2) | Hungarian | same number matched and same total probability (to 1e-9); the assignment itself may differ when there are ties |
| With G2, small (n ≤ 7) | brute force over all assignments | same objective value |
| Every instance | independent checker | zero constraint violations in the CSP output |

Run on at least 1,000 random seeded instances. One disagreement is a bug.

---

## D. Where travel times come from

The audit found: users pick **any point** on the map; the stored OSRM matrix covers only **23 public points**
(506 ordered pairs) and is not used by matching; the app calls OSRM live; when OSRM fails, the detour rule is not
enforced.

| Option | How | Offline and deterministic? | Pros | Cons |
|---|---|---|---|---|
| 1. Stored matrix between public points | look up `simulation/reference/zone_routes.json` | **yes** | exact, fast, reproducible, verified; the `simulation/` file was never committed, the v2 files in `app/ai/data/` are meant to be | only works if A, B, C, D are among the 23 points; free clicks are not |
| 2. Snap any point to the nearest public point | nearest point, then option 1 | yes | works for any click | **breaks door to door**: the snap can be kilometres away, so the real detour and ETA are wrong |
| 3. One OSRM `table` call per search or batch | `geo_service.get_route_table` over all A, B, C, D | no (network, OSRM changes) | real roads, any point, one call | fails when OSRM is down; results change over time; not usable in tests |
| 4. Straight-line estimate | haversine × road factor ÷ speed | yes | always available | an estimate; this is what produced the 95.3% gap |

**Which make the hard constraints deterministic and offline:** options 1, 2 and 4. Only option 1 is also exact.

**What to do when a pair is missing:** treat the pair as **infeasible** (constraint U9). Never assume a missing
time is fine. Report how many pairs were dropped for this reason.

**Recommendation (for you to confirm).**

- **For the AI work (solver, model, evaluation, tests, demo page): option 1.** Pickups, drop-offs, origins and
  destinations are chosen from the 23 public points. Everything is exact, offline and reproducible, which the rubric
  and the oral exam need.
- **For the live app: option 3 with a fallback.** One OSRM table call per search; if it fails, option 4, with the
  result marked "estimated" on the page; keep the exact request-time measurement that exists today. I do **not**
  recommend option 2, because it contradicts the door-to-door decision.

**Changes this needs.**

1. A pure module `travel_time` with `T(x, y)` from the matrix, `None` for a missing pair.
2. A decision on the **traffic factor**: the matrix is free-flow; `pricing.py` assumes 1.5× off-peak and 2.0× peak.
   The 10-minute rule should use one or the other, the same everywhere.
3. Batch mode and the demo need point ids (`"downtown:0"`) on requests and rides, or a lookup from coordinates to an
   exact public point.
4. The ETA definition (`t0 + T(A,B)`) replaces the departure-time comparison in `hard_filter_reason`.
5. When OSRM fails at request time, decide whether the request is refused or sent as "unverified" (today: sent).

This choice is yours: see `OPEN_QUESTIONS.md`, questions 1 to 3.

---

## E. Naive Bayes specification

### E.1 Target

`Y = 1` if the trip's rating is 4 or 5, `Y = 0` otherwise. The model gives `P(Y = 1 | evidence)`.

### E.2 Evidence variables and bins

All are known **before** the trip. Bins are fixed now, before training, so we cannot tune them on the test set.

| Variable | Bins | Why these bins |
|---|---|---|
| Shared interests (count) | 0, 1, 2, 3+ | small integers are easy to explain; 3+ is rare |
| Conversation pair | same, one is "depends", talkative with quiet | the three cases the app already uses |
| Education match (both public only) | same field, same institution only, neither | the cases `education_score` already uses |
| Detour (minutes) | 0–2, 2–5, 5–10 | above 10 is already infeasible |
| Pickup wait gap `abs(eta - w)` (minutes) | 0–5, 5–10, 10–15 | above 15 is already infeasible |
| Peak hour | yes, no | `pricing.is_peak` (Sunday to Thursday, 07–10 and 16–20) |

**Never evidence:** gender, the same-gender preference, names, photos, car model, ids, price.

### E.3 Parameters

- **Prior:** `P(Y = 1)` = share of good trips in the training set.
- **Likelihood tables:** for each variable i, each bin v and each class y: `P(x_i = v | Y = y)`.
- **Laplace smoothing** with `alpha = 1` (alpha chosen from {0.5, 1, 2} on the validation set only):
  `P(x_i = v | y) = (count(x_i = v, y) + alpha) / (count(y with x_i observed) + alpha * K_i)`, where `K_i` is the
  number of bins.

### E.4 Prediction in log space

```
log_odds = log(P(Y=1) / P(Y=0)) + sum over OBSERVED variables i of log(P(x_i | Y=1) / P(x_i | Y=0))
P(good) = 1 / (1 + exp(-log_odds))
```

Log space avoids multiplying many small numbers. Each term in the sum is that variable's **contribution**.

**Missing or private variable: skipped.** If education is private or a rider has no interests, that term is left
out. In Naive Bayes this is exact: it is the same as summing over every possible value of the missing variable. It
is never a penalty. A test must show that hiding a variable gives exactly the probability computed without that
variable.

### E.5 Worked example

Prior `P(good) = 0.60`. Evidence: 2 shared interests, same conversation style, detour 7 minutes, education private.

| Term | P(· given good) | P(· given not good) | log ratio |
|---|---|---|---|
| Prior | 0.60 | 0.40 | +0.405 |
| 2 shared interests | 0.30 | 0.15 | +0.693 |
| Same conversation style | 0.50 | 0.30 | +0.511 |
| Detour 5–10 min | 0.20 | 0.35 | −0.560 |
| Education | private | | skipped |
| **Total** | | | **+1.049** |

`P(good) = 1 / (1 + e^(-1.049)) = 0.74`, shown as "74% expected good trip".

### E.6 Explanations

Sort the observed contributions. Show the two largest positive ones and the largest negative one in plain words,
without numbers:

- "You share 2 interests: this raises the estimate."
- "You both prefer the same conversation style: this raises the estimate."
- "The driver's detour is about 7 minutes: this lowers the estimate."

### E.7 Calibration

On the validation and test sets:

- **Reliability table**: 5 bins of predicted probability (0–0.2, ..., 0.8–1); for each, the mean prediction and the
  observed share of good trips. Bins with fewer than 30 trips are marked.
- **Brier score** `mean((p - y)^2)` and **log loss**.

Naive Bayes is often over-confident because it counts correlated evidence twice. We report that honestly. A
calibration fix (for example Platt scaling fitted on the validation set) is optional and is reported separately.

### E.8 Why Naive Bayes, its weakness, and the alternative

- **Why:** it is a course technique; training is counting; every prediction splits into readable contributions;
  missing data is handled exactly; it works with small data.
- **Weakness:** it assumes the evidence variables are independent given the class. Interests and education, or
  detour and wait time, may not be.
- **Alternative baseline:** logistic regression on the same bins (one-hot), trained offline with scikit-learn. It
  does not assume independence. If it wins clearly, we report it.

### E.9 Where the code runs

- **Training (offline):** `evaluation/`, pandas and NumPy, writes a small JSON file of parameters:
  `{"version", "trained_at", "alpha", "prior", "variables": {name: {"bins": [...], "log_likelihood": {"1": [...], "0": [...]}}}}`.
- **App (online):** a pure module using only `json` and `math` reads that file and computes the log odds and the
  contributions. No NumPy, no pandas, no scikit-learn in the app.

---

## F. Data and the target

### F.1 What exists

There is no honest training data today (audit, section 8): 4 real reviews from the demo seed, and synthetic
ratings that are fixed formulas of the engine's own features with no noise.

### F.2 A new generator

A new script in `evaluation/` generates synthetic trips. The rating is built from:

| Part | Observable to the model? | Example |
|---|---|---|
| Rider and driver community (hidden) | no; interests are a noisy copy of it | same community +1.2 |
| Conversation pair | yes | talkative with quiet −0.8 |
| Detour minutes | yes (binned) | −0.08 per minute |
| Pickup wait gap | yes (binned) | −0.05 per minute |
| Peak hour | yes | −0.2 |
| Per-driver effect | **no** | each driver `N(0, 0.4)`, a "good driver" effect |
| Per-rider leniency | **no** | each rider `N(0, 0.3)` |
| Interaction | **no** | talkative driver on a long trip −0.4 |
| Noise | **no** | `N(0, 0.6)` per trip |
| Education | yes | **true effect 0**: a negative control |

`rating = clip(round(3.2 + sum of parts), 1, 5)`. The numbers above are placeholders. They will be written in a
config file **before** training and never changed after seeing test results.

### F.3 How we avoid rediscovering our own formula

- The model sees only the binned observables. The hidden community, per-person effects, interactions and noise are
  invisible to it, so it cannot reproduce the formula exactly.
- The generator does **not** import `matching_service` weights.
- **Negative control:** education has zero true effect; the model should find likelihood ratios near 1. If it does
  not, something leaks.

### F.4 What stays circular, said plainly

We chose which observables matter and in which direction. The model will find those directions because we put them
there. So the results **can** show that: the code learns what is in the data; calibration and the evaluation
machinery work; the CSP and the model behave correctly; one method beats another **under these assumptions**. They
**cannot** show: what real riders in Cairo care about; real-world accuracy; that the probabilities are true for
real trips. Real ratings (the survey in `evaluation/SURVEY.md`, or real reviews) are needed for that.

### F.5 Split

Generate **three separate worlds** with disjoint drivers and riders: train, validation, test. A random split of
trips would put the same driver in train and test, and the per-driver effect would leak (the model would partly
memorise drivers through correlated features). Separate worlds remove that leak with no loss of data.

| Split | Drivers | Riders | Rated trips (target) |
|---|---:|---:|---:|
| Train | 300 | 800 | 20,000 |
| Validation | 100 | 250 | 5,000 |
| Test | 100 | 250 | 5,000 |

Trips are drawn only from pairs that pass the hard constraints (on the 23-point matrix), so the model learns on
feasible trips, as in use.

### F.6 Sanity checks (before any model)

- Rating distribution: share with rating ≥ 4 between 40% and 70%; every rating value used.
- Monotonic: the share of good trips falls as detour and wait gap rise; rises with shared interests.
- Per-driver mean ratings vary (the driver effect is visible).
- Education's good-trip share is flat across bins (the negative control).
- No driver or rider id appears in two splits.

---

## G. Pre-registered evaluation protocol

Written before any result exists. Changes after seeing test results are not allowed; if one is needed, it is
reported as a deviation.

### G.1 Metrics

| Task | Metrics |
|---|---|
| Ranking (individual search) | NDCG@3, MRR, precision@3 (relevant = rating ≥ 4) |
| Assignment (batch) | matched-rider rate, total probability, run time, nodes expanded, constraint violations (must be 0) |
| Classifier | accuracy at 0.5, AUC, log loss, Brier score, reliability table |

### G.2 Baselines

| Task | Baselines |
|---|---|
| Ranking | random; nearest driver (smallest detour); route and time only; the **current weighted engine with the app's real config** (15 min, 10 min); Naive Bayes; logistic regression (optional) |
| Assignment | greedy by probability; CSP without MRV (fixed order); CSP with MRV and forward checking; Hungarian (no-overlap instances); brute force (small instances) |
| Classifier | prior only (always the base rate); logistic regression |

### G.3 Statistics

- Ranking metrics per rider, paired between methods: Wilcoxon signed-rank tests, Holm correction across all
  comparisons, rank-biserial effect size.
- Bootstrap 95% confidence intervals (2,000 resamples, fixed seed) for every mean.
- Classifier metrics: bootstrap confidence intervals over trips, grouped by rider.

### G.4 Tuning rules

- Only Laplace alpha and the optional calibration are tuned, on the **validation** set only, by log loss.
- The test set is used **once**, after the code is frozen; the git commit hash is recorded with the results.

### G.5 What counts as success

- CSP: same objective as Hungarian on 100% of no-overlap instances; same as brute force on 100% of small instances;
  0 violations; under 2 seconds for 50 riders × 50 rides.
- Naive Bayes: Brier and log loss better than prior only; reliability table within 0.1 per bin with 30+ trips.
- Ranking: Naive Bayes better than random and than the current engine on NDCG@3 (Holm-corrected p < 0.05).

**A result in which a baseline wins is acceptable. It will be reported and analysed, not hidden.** The current
evaluation already shows the simple route-and-time baseline beating the weighted engine on MRR; we keep reporting
that kind of result.

### G.6 Error analysis plan

Inspect and write up:

- The 20 trips with the highest predicted probability that were rated below 4, and the 20 lowest predictions rated
  4 or 5: which evidence pushed them, and which hidden part (driver effect, interaction, noise) explains the error.
- Unmatched riders in batch mode: empty domain (no feasible ride) versus lost to competition.
- Instances where the solver hit the time limit.
- Metrics per group: peak and off-peak, short and long trips, riders with missing interests or private education.

### G.7 Run time versus problem size

Riders = rides in {5, 10, 20, 40, 80, 160}; feasible-pair density 10% and 30%; 20 seeded instances each. Report the
median and 95th percentile time and nodes for: CSP without MRV, with MRV, with MRV and forward checking, and the
Hungarian method. Plot time against size on a log scale. Note where the 2-second limit is hit.

---

## H. Responsible AI plan

- **Gender is sensitive.** Stored as today (`users.gender`, `users.same_gender_only`), never shown to others, used
  only as a hard filter (U6), **never** as model evidence, never inferred from anything. Two existing messages let a
  refused passenger infer the driver's gender (`gender_service.DRIVER_PREFERENCE_MESSAGE`,
  `instant_service.no_driver_reason`); we propose neutral wording ("This ride is not available to you.").
- **Missing information is never penalised.** Skipped in Naive Bayes (E.4). Test: for every variable, the
  probability with the variable hidden equals the probability computed by a model without that variable.
- **Fairness check (offline, synthetic).** Compare matched-rider rate, mean predicted probability and Brier score
  across groups: gender, riders with missing interests, private education, peak and off-peak, long and short trips.
  Report differences with confidence intervals. These are checks of the mechanism, not proof about real people.
- **Calibration.** Reported per group (G.1, E.7). A percentage is shown only if calibration on validation is
  acceptable; otherwise the page shows "high / medium / low" instead.
- **Failure cases.** OSRM down; no feasible ride; time limit reached; parameter file missing or broken (then the app
  falls back to the current weighted engine and says so). Each has a test.
- **Privacy of pickup points.** Pickup and drop-off stay private to the rider and the accepted driver (as today,
  `request_service.private_points`). The solver runs on the server; logs never contain coordinates; evaluation uses
  synthetic data only.
- **The score is not a safety rating.** "The match percentage is the model's estimate of a good trip. It is not a
  safety or trust rating."

---

## I. Implementation plan

Each step is one small prompt with its own tests and a short doc. The current weighted engine stays: it is a
**baseline** in the evaluation and the **fallback** in the app.

1. **Travel time.** A pure `travel_time` module on the 23-point matrix: `T(x, y)`, missing pair → `None`. Tests.
2. **Feasibility.** A pure module with `eta`, `detour`, `busy` and `is_feasible(rider, ride, bookings)` for U1 to U9.
   Tests for each constraint, allowed and rejected. **Written by hand by a team member.**
3. **CSP solver.** A pure module: domains, MRV, forward checking, bound, time limit, `NONE`. Tests include the worked
   example of B.6. **Written by hand.**
4. **Solver validation.** Hungarian and brute-force references in `tests/` and `evaluation/` (skip without SciPy),
   1,000 random instances, an independent violation checker.
5. **Generator and sanity checks.** The F.2 generator, three worlds, the F.6 report.
6. **Naive Bayes.** Training script (pandas, NumPy) writing the JSON parameters; a stdlib prediction module with
   log odds, contributions and explanations; the missing-variable test. **The counting and the prediction are
   written by hand.**
7. **Evaluation.** The G protocol: metrics, baselines, statistics, error analysis, run-time experiment.
8. **App integration behind a switch.** Config `MATCH_ENGINE = "weighted"` (default) or `"nb"`. `rank_rides` keeps
   its signature; with `"nb"` and a valid parameter file it filters with the feasibility module and ranks by
   probability, otherwise it uses today's engine. Existing tests keep passing because the default does not change;
   new tests run with `"nb"`. A batch-assignment section is added to `/ai-demo` on public points.
9. **Booking rules.** Add the overlap check for drivers and riders to `request_service.accept_request` (inside the
   transaction), with tests. This changes product behaviour and needs your approval.
10. **Docs.** Update `docs/PROJECT.md` and `docs/development-guide.md` (they describe the weighted engine and say "no
    complex ML"), write the Responsible AI section and one page of oral-exam notes per module.

**For the oral exam,** every member should be able to run the B.6 example by hand, compute the E.5 example by hand,
and explain why the Hungarian method is the reference.

---

## J. Risks and open questions, ranked

1. **No real outcome data.** Every model result is about synthetic assumptions. Mitigation: say so everywhere; run
   the survey.
2. **Travel-time source not decided.** Without a decision, the hard constraints are either not deterministic or not
   door to door. (Open question 1.)
3. **The current time rule contradicts the decision** (departure versus arrival at pickup). Changing it changes
   which rides users see. (Open question 2.)
4. **No overlap rule in the product.** The CSP can respect it, but the database and services do not yet. (Open
   question 4.)
5. **Docs and the proposal disagree.** The project docs describe a weighted engine and say "no complex ML". (Open
   question 7.)
6. **Naive Bayes may lose** to the route-and-time baseline or to logistic regression. That is an acceptable result
   if reported.
7. **Exponential worst case** for the CSP. Mitigation: bound, time limit, the run-time experiment.
8. **Free-flow versus traffic times** change how strict the 10-minute rule really is. (Open question 3.)
9. **Team ownership.** If the solver and the model are generated rather than written, the oral exam is at risk.
   Steps 2, 3 and 6 are marked to be written by hand.
