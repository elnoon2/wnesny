# Wnesny (ونسني): AI-matched ride sharing for Cairo and Giza

**Final report, Integrated Mega Project (M5), Fall 2026**
School of Computing and Data Science, Badya University
Courses: CS 312 Programming with Python · AI 306 Probability and Statistics for Data Science · CO 208 Introduction to
Artificial Intelligence

**DRAFT.** Every number below comes from the repository (files are named in each section). Parts marked
*(team to fill)* must be completed by the team before submission.

| Team number | *(team to fill)* |
|---|---|
| Supervisor | *(team to fill)* |
| Repository | https://github.com/elnoon2/wnesny |

| Member | ID | Lead role |
|---|---|---|
| Youssef Essam | *(ID)* | Project manager |
| Nour Elkassy | *(ID)* | Data and statistics lead |
| Mohamed Osama | *(ID)* | AI lead |
| Toqa Waleed | *(ID)* | Database and web lead |
| Nada Moataz | *(ID)* | Quality and documentation lead |

**AI-use statement (summary).** The team used Claude (Anthropic) through Claude Code to draft and review code, tests
and documents. Every output was read, run and tested before it was kept; no data or result was produced by an AI tool.
The full statement, with each use and how it was checked, is in `docs/ai_use_statement.md` and `docs/AI_USE_LOG.md`.

---

## 2. Abstract

Students and young workers in Cairo and Giza often travel the same routes alone, and existing ride apps match people
only by location and time. Wnesny is a web application in which one account can offer or join a shared ride, and the
system recommends the rides most likely to give a good trip. Matching works in two stages: 12 hard constraints remove
every ride that is not feasible (direction, detour of at most 10 minutes, arrival within 15 minutes, no overlap,
gender preference, blocks), then a Naive Bayes model ranks the remaining rides by the probability of a good trip and
explains its rank in plain sentences. Because no real ratings exist, we generated simulated data from a documented
model and froze the evaluation protocol before opening a held-out test split once. On 271 test riders, Naive Bayes
reached NDCG@3 = 0.846 [0.818, 0.873], against 0.726 for a route-and-time baseline (difference +0.120
[+0.090, +0.152], Holm p < 0.001), so our main hypothesis H1 is supported in the simulated world. The system is a
Flask application with 17 database tables and 1,416 passing tests.

## 3. Introduction

### 3.1 Problem

Many people in Cairo and Giza make the same daily trips at the same hours: to universities, to work, back home. A
shared ride lowers the cost for the passenger and covers part of the fuel for the driver, but people hesitate to ride
with strangers, and a bad match (a long detour, a late pickup, two people who do not get along) ends the habit. Common
apps rank only by distance and time. The question behind this project is: **among the rides that can physically take
a passenger, which one is most likely to give a good trip, and can we show why?**

### 3.2 Objectives

| # | Objective | Measure | Result |
|---|---|---|---|
| O1 | Show only rides that are really feasible | every shown ride passes all 12 hard constraints | met: the matcher never shows a ride that fails a constraint (tested) |
| O2 | Rank feasible rides better than simple rules | NDCG@3 on a held-out test split, against 5 baselines, pre-registered | met: +0.120 over route and time (H1 supported) |
| O3 | Explain each rank | up to 3 reasons per ride, derived from the model | met: reasons from the Naive Bayes contributions |
| O4 | A working web system with the AI in use | Flask app, database, tests | met: 17 tables, 1,416 tests passing |

### 3.3 Users

One account can be a **driver** on one trip and a **passenger** on another. An **admin** (a server-side flag) reviews
reports. There are two ways to share a ride: **scheduled rides** (a driver publishes a ride; a passenger searches and
requests a seat) and **Ride now** (drivers go online; a passenger asks for a ride now and the request is offered to the
best driver first).

## 4. Data

### 4.1 Why the data is simulated

There is no public dataset of ride-sharing compatibility in Cairo. The app itself had only 4 demo reviews, and
collecting real ratings with interests, gender and routes would mean collecting personal data, which needs written
consent and is out of scope (TOR B1). We therefore **simulated** the data from a written generating model. This has
one real advantage: we know the truth, so we can check whether the model finds the effects we put in and ignores the
one we did not (a control variable). It also has a cost, discussed in section 9: the results describe our simulated
world, not real riders.

### 4.2 Datasets

| Dataset | Size | Produced by | Used for |
|---|---|---|---|
| AI matching pairs (`ai_lab/data/pairs.csv`) | 15,403 rider–ride pairs × 41 columns (9 evidence variables, outcome, analysis columns); generated, not committed | `python -m ai_lab.generate` (seed 2026) | training and evaluating the matcher; M3 statistics |
| Synthetic Egyptian trips (`data/raw/egypt_trips_full.csv`) | 12,000 trips × 18 fields | `python -m simulation.generate_egypt` | fare experiment |
| Interest answers (`evaluation/interests/labeled_answers.jsonl`) | 160 synthetic Egyptian Arabic answers | written by the team | interest-suggestion experiment |
| Travel-time points (`app/ai/data/travel_points_v3.json`) | 231 public points in Cairo and Giza | OpenStreetMap points, OSRM road times | the travel-time model |

The fare simulator takes only statistical shapes (price ratios, surge size, noise) from the public Kaggle dataset
"Uber and Lyft Dataset Boston, MA"; no Boston row or price is copied (`simulation/README.md`).

### 4.3 How the matching data is generated (`docs/ai/DATA_GENERATING_MODEL.md`)

- **People:** 900 drivers and 3,000 riders with the app's real fields: 3 to 8 of the 20 app interests, conversation
  preference (talkative, quiet, depends), gender, a same-gender preference (10%), education. Interests come from 5
  hidden communities, so people of one community share interests.
- **Splits first:** drivers and riders are shuffled and cut 60/20/20 into train, validation and test **before** any
  pair is searched, so no person appears in two splits.
- **Places and times:** 6 corridors between 14 zone hubs, one working day with morning, midday and evening waves.
- **Candidates:** for each rider, the rides of the same split are checked with the app's own constraint code
  (`app.ai.constraints.first_violation`). Of 345,312 pairs inside the time window, 15,403 are feasible. Riders with
  fewer than 3 feasible rides are dropped (1,100 of 3,000); riders with more than 12 keep a random 12.
- **Outcome:** a hidden score
  `u = b0 + 2.5·jaccard − 0.10·detour − 0.30·peak − 0.06·|gap| + 0.8·conversation + 1.5·both_talkative·jaccard
  + 0·education + driver effect + rider effect + noise`, turned into a 1–5 rating; **good = rating ≥ 4**. b0 is
  calibrated so that about 62% of pairs are good. Education has **zero** effect on purpose (the control), and the
  interaction term is something Naive Bayes cannot represent.
- **Masking:** 20% of riders hide their interests and 40% of people hide their education. Hidden values are left
  **missing**, never filled in.

| Split | Pairs | Rider scenarios | Good rate |
|---|---:|---:|---:|
| Train | 11,850 | 1,319 | 0.626 |
| Validation | 1,917 | 310 | 0.622 |
| Test | 1,636 | 271 | 0.578 |

### 4.4 Cleaning and validation

Because the data is generated, "cleaning" means **validation**: every exported pair is re-checked against all 12
constraints in the tests; the data files carry checksums; a test regenerates the data with nobody hiding anything and
checks that every rating stays the same (hiding never changes the truth); another test changes the old app weights and
checks that the labels do not move. The fare simulator's Boston input was cleaned with documented rules and row counts
(`simulation/README.md`, section 1).

### 4.5 Data dictionary

The full dictionary of the matching data (41 columns, with type, unit, allowed values, why a value can be missing,
and role) is generated from the code into `ai_lab/data_dictionary.md`. The evidence variables are:

| Variable | Meaning | Missing when |
|---|---|---|
| `shared_interest_count` | interests both people list | the rider hides their interests |
| `detour_min` | extra minutes the driver drives to carry the rider | never |
| `arrival_gap_abs_min` | minutes between the driver's arrival and the wanted time | never |
| `peak_flag` | pickup in a peak window (Sun–Thu, 07–10, 16–20) | never |
| `conversation_pair` | same, one_depends, talkative_quiet | never |
| `education_match` | same field or institution | either person hides their education |
| `ride_distance_km` | the rider's own trip on the road | never |

The trip dataset's dictionary is in `data/README.md`; the database tables are in `docs/database-schema.md`.

## 5. Statistical analysis

All analysis is in `notebooks/m3_statistical_analysis.ipynb` (functions in `ai_lab/stats_analysis.py`, 10 tests) and
uses **only the training split**. One rider has several candidate rides, so pairs are not independent; where a test
needs independent observations we use **one value per rider**.

### 5.1 Exploratory analysis

62.5% of training pairs are good. Detour lies between 0 and 10 minutes and the arrival gap between −15 and +15 by
construction (the constraints cut them: truncation, not outliers). 12.3% of pairs need no detour at all, mostly
because the rider is picked up at the driver's start, and these pairs are good more often (0.775 against 0.604).
Interests are missing for about 21% of pairs and education for 63%. Two people with the same conversation style give
the highest good share (0.754), a talkative person with a quiet one the lowest (0.463), and the good share rises with
shared interests from 0.46 (none) to about 0.87 (five). `shared_interest_count` and `jaccard` carry almost the same
information (ρ = 0.96), so the model keeps only one of them. *(Figures: notebook sections 1.2–1.4.)*

### 5.2 Probability modelling

- **Ride distance.** We fitted lognormal, gamma, Weibull and normal distributions by maximum likelihood to one
  distance per distinct ride. The lognormal has the lowest AIC (4310.9; gamma 4355.5; normal 4498.9). The Q-Q plot
  and a KS statistic (D = 0.12) show it is not exact: distances are lumpy because rides start and end at fixed points.
  We use it only as a summary (median ≈ 15.1 km); it gives P(ride > 25 km) = 0.047 against 0.059 observed.
- **Good options per rider.** If candidates were independent, the number of good options of a rider with 12
  candidates would be Binomial(12, p). A chi-square goodness-of-fit test on 593 riders **rejects** this
  (χ² = 192.7, df = 7, p < 0.001; dispersion ratio 1.76). Riders differ, so their options are correlated. This matters:
  the binomial model says a random ranking puts a good ride in the top 3 with probability 0.947, the data says 0.929.
  This is why the AI evaluation resamples **riders**, never rows.

### 5.3 Confidence intervals

| Quantity | Method | 95% interval |
|---|---|---|
| Share of good pairs | Wilson over pairs; t over riders' own shares | 0.625 [0.617, 0.634]; riders [0.617, 0.641] |
| Detour of good minus not-good options, within a rider | t interval on one difference per rider | −1.08 minutes [−1.21, −0.96] |
| Good share: same conversation style minus talkative–quiet | difference of proportions | +29 percentage points [27, 31] |

### 5.4 Hypothesis tests (α = 0.05)

| Question | Test | Assumptions checked | Result |
|---|---|---|---|
| Do good options have shorter detours? | **paired t-test** (parametric), one difference per rider | independence by design; normality: Shapiro–Wilk rejects exact normality (W = 0.987, n = 1,184), but the histogram is bell-shaped, skewness −0.21, Q-Q straight except the tails, and n is large | t(1183) = −16.68, p < 0.001; effect d_z = −0.48 (medium) |
| The same question without normality | **Wilcoxon signed-rank** (non-parametric) | independence; rough symmetry | p < 0.001; median difference −0.93 min |
| Is the outcome independent of the conversation pairing? | **chi-square test of independence** | expected counts ≥ 5 (smallest 970); rows are clustered, so p is approximate | χ²(2) = 578.9, p < 0.001; Cramér's V = 0.22 |
| Control: education | chi-square test of independence | as above | p = 0.31: not rejected |

All significant p-values are below 10⁻¹⁶, so a Bonferroni correction over the four tests changes nothing.

### 5.5 Correlation and regression

Point-biserial correlations with the outcome are all weak (shared interests r ≈ 0.24, detour −0.19, absolute gap
−0.17; r² < 6% each): no single variable decides a trip. A **logistic regression** with standard errors clustered by
rider gives these odds ratios (all p < 0.001): **0.85 per minute of detour**, 0.91 per minute of arrival gap, **1.65
per shared interest**, 0.23 for a talkative–quiet pair against the same style, 0.63 for peak hours. All VIFs are below
1.4; pseudo R² = 0.14, which is modest because the outcome is noisy by design.

### 5.6 Interpretation and limitations

- The effects found are the effects we put into the generating model; the analysis **recovers** them and correctly
  finds **no** evidence for education (the control). This shows the analysis works; it is not evidence about real
  riders in Cairo.
- p = 0.31 for education does not prove there is no effect: the interval says any effect is between −1.5 and +4.8
  percentage points, so it is small if it exists.
- With about 12,000 pairs almost any difference is "significant"; we report effect sizes (d_z, V, odds ratios) and
  intervals, which carry the meaning.
- Detour and arrival gap are truncated by the constraints, so their distributions describe feasible pairs only.

## 6. AI component

### 6.1 Formulation

- **Task:** for a passenger's request (pickup, drop-off, wanted time) and a set of open rides, return the feasible
  rides ranked by the probability of a good trip, with reasons.
- **Stage 1, constraint satisfaction (course technique: CSP).** Each (ride, request) pair is checked against 12 hard
  constraints: open and in the future, free seat, not own ride, not blocked, gender preference, supported places
  (each point must snap to one of 231 stored points within 1.5 km), distinct pickup and drop-off, right direction,
  detour ≤ 10 model minutes, arrival gap ≤ 15 minutes, no time overlap for the driver, no time overlap for the
  passenger (`app/ai/constraints.py`). Travel times come from a matrix of OSRM road times between the stored points
  (`app/ai/travel_time.py`).
- **Stage 2, Bayesian reasoning (course technique: Naive Bayes).** Features: the 7 evidence variables in section 4.5.
  Target: good trip (rating ≥ 4). Output: P(good | evidence), shown as a match percentage, plus up to three reasons.
- **Why AI is needed:** among feasible rides, which one gives a good trip depends on several weak signals at once
  (section 5.5: no variable has r² above 6%). A fixed rule cannot weigh them; a probabilistic model learns the weights
  from data, handles missing evidence naturally, and its additive form gives honest explanations.

### 6.2 The technique

Naive Bayes assumes the evidence variables are independent once we know whether the trip was good, so

`log-odds = log(P(good)/P(not good)) + Σ over present evidence of log(P(bin | good) / P(bin | not good))`,
`P(good | evidence) = 1 / (1 + e^(−log-odds))`.

Design choices, each justified in `docs/ai/NAIVE_BAYES.md`:

- **Bins** at the 20/40/60/80% quantiles of the training values (counts and categories kept as they are).
- **Laplace smoothing** with α = 0.5, chosen on validation by log loss (0.5, 1 and 2 gave practically the same
  result); it stops a rare bin from getting probability 0.
- **One variable per concept,** chosen by mutual information on train (shared count over Jaccard; absolute gap over
  signed gap; peak flag over hour).
- **Missing evidence is skipped:** a hidden value adds exactly 0, so hiding interests never counts against anyone.
- **Never evidence:** gender, the same-gender preference and identifiers.
- **Explanations:** a reason is shown when a contribution is above 0.2 in absolute value, strongest first, at most
  three; a negative contribution is phrased as "..., which lowers the match".
- **Frozen parameters:** `app/ai/data/nb_params_v1.json` carries a 64-bit FNV-1a checksum and is refused if changed.
  The app scores with the standard library only.

Learned prior: P(good) = 0.6255. The strongest contributions are 3 or more shared interests (+0.846), no shared
interests (−0.656), same conversation style (+0.608), talkative–quiet (−0.662), the shortest detours (+0.668) and the
largest gaps (−0.460). Education, the control, gets almost nothing (−0.020 / +0.053), as it should.

**Batch assignment (lab only).** For many passengers at once, `app/ai/csp.py` solves a constraint optimisation
problem: each rider is a variable, its domain is its feasible rides, and two riders may not share a seat or create an
overlap. It uses backtracking with MRV, forward checking and a node limit, maximising first the number of matched
riders and then the total probability. It is compared with greedy assignment in section 6.4; the live site does not
use it.

### 6.3 Evaluation design

- **Pre-registration.** The protocol (`docs/ai/EVALUATION_PROTOCOL.md`), the metric, the baselines, the hypothesis
  and the decision rule were written and frozen with checksums **before** training. The model was frozen after
  tuning on validation. The test split was opened **once**, on 2026-11-28.
- **Metric:** NDCG@3 per rider scenario (only the top 3 are seen on a phone), plus MRR, precision@3 and graded
  NDCG@3. Intervals: 95% bootstrap over riders. Tests: Wilcoxon signed-rank on paired per-rider differences, Holm
  correction over the 9 pre-registered comparisons.
- **H1:** Naive Bayes ranks better than route-and-time, with a difference of at least 0.03, Holm p < 0.05 and an
  interval excluding 0.
- **Baselines:** random; nearest driver (driver's time to the pickup); **route and time** (detour plus gap, the
  natural non-AI rule); the **old weighted engine** of the app, adapted; and two **logistic regressions** (with and
  without the interaction) as stronger learned references.

### 6.4 Results (test split, 271 scenarios, 1,636 pairs; `docs/ai/FINAL_RESULTS.md`)

| Method | NDCG@3 [95% CI] | MRR | Precision@3 |
|---|---|---:|---:|
| Random | 0.691 [0.657, 0.724] | 0.790 | 0.614 |
| Nearest driver | 0.712 [0.677, 0.747] | 0.792 | 0.635 |
| Route and time | 0.726 [0.691, 0.759] | 0.814 | 0.639 |
| Old weighted engine | 0.799 [0.770, 0.827] | 0.872 | 0.690 |
| **Naive Bayes** | **0.846 [0.818, 0.873]** | **0.914** | **0.719** |
| Logistic regression | 0.842 [0.813, 0.869] | 0.908 | 0.718 |
| Logistic regression with interaction | 0.838 [0.810, 0.865] | 0.902 | 0.717 |

| Comparison (NDCG@3) | Mean difference [95% CI] | p (Holm) | Effect r |
|---|---|---|---:|
| NB vs route and time | **+0.120 [+0.090, +0.152]** | < 0.001 | 0.58 |
| NB vs old weighted engine | +0.048 [+0.024, +0.071] | < 0.001 | 0.37 |
| NB vs nearest driver | +0.134 [+0.098, +0.174] | < 0.001 | 0.49 |
| NB vs random | +0.155 [+0.119, +0.193] | < 0.001 | 0.56 |
| NB vs logistic regression | +0.005 [−0.001, +0.011] | 0.12 | — |

**H1 is supported:** all four conditions hold. Naive Bayes also beats the old engine clearly. It is **not**
significantly better than logistic regression; the two learned models are practically equal, and we chose Naive Bayes
for its handling of missing evidence and its explanations, not for accuracy. As a classifier on the test split it
has AUC 0.735, accuracy 0.682 and expected calibration error 0.043 (well calibrated without Platt scaling).

**Batch assignment (test, 10 instances per size, node limit 100,000).** The solver never breaks a constraint, while
random, nearest-driver and independent-top-choice assignments do (up to 25 violations at 80 riders). With 80 riders the
solver matches 81.5% of riders against 75.9% for greedy; greedy has a higher probability sum (46.5 against 44.9)
because the solver puts serving more riders first. From 40 riders the solver reaches its node limit in every
instance, so for large batches it is a good feasible answer, not a proven optimum.

### 6.5 Error analysis

- **Where it is weaker:** riders who hide their interests (AUC 0.651 against 0.749), peak-hour trips (the model
  predicts 0.598 against 0.544 observed: optimistic at peak), and medium detours of 2–5 minutes (AUC 0.689).
- **Confident mistakes:** the 10 most confident wrong "good" predictions (P from 0.86 to 0.95) are mostly pairs with
  several shared interests, the same conversation style and short detours, yet rated 1–3. In 8 of the 10 the hidden
  driver effect is negative, and three involve the same driver (effect −1.87): the model cannot see a driver's
  personal quality, and nothing in the data shows it.
- **The interaction:** the generating model rewards two talkative people with shared interests together, which Naive
  Bayes cannot represent; in practice the logistic model with that interaction did not do better (0.838), so the
  cost was small in this data.

## 7. System design

### 7.1 Requirements

25 functional and 6 non-functional requirements are listed in `docs/requirements.md`, all done and tested. The main
ones: register and keep a profile; publish, search, request and accept scheduled rides; Ride now with dispatch to one
driver at a time; the trip step by step (on the way, arrived, started only with the passenger's one-time PIN,
completed); live tracking until pickup; fare quote and simulated payment; chat, reviews, notifications; block and
report with an admin review; the AI matching, its results dashboard and a page to try the model.

### 7.2 UML and ER diagrams

- Use cases (20 use cases, 4 actors plus the AI engine): `docs/diagrams/use-cases.md`
- Classes (15 model classes and the service and AI modules): `docs/diagrams/class-diagram.md`
- ER diagram (17 tables): `docs/diagrams/database-relationships.md`
- Architecture: `docs/diagrams/architecture.md`, explained in `docs/architecture.md`

*(For the PDF: export the Mermaid diagrams as images and place them here.)*

### 7.3 Architecture

A Flask application factory with blueprints. Routes only parse the request and render the answer; the business rules
are in a service layer (`app/services/`); the AI is pure Python in `app/ai/` with no Flask and no database, so the
same code runs in the site and in the offline lab, and the evaluated numbers describe what the site really does.
SQLAlchemy models with Alembic migrations sit on SQLite (development and tests); the schema is
PostgreSQL-compatible. Maps use Leaflet with OpenStreetMap tiles, place search uses Nominatim, and street routes come
from OSRM.

### 7.4 Database

17 tables in third normal form: users, interests, user_interests, rides, ride_preferred_interests, ride_requests,
messages, fare_quotes, payments, reviews, notifications, blocks, reports, onboarding_answers, interest_suggestions,
zones and zone_routes. The
database enforces the important rules itself: a partial unique index allows at most one accepted passenger per ride,
another allows a passenger only one pending Ride now offer (so a trip is never offered to two drivers at once),
CHECK constraints cover every status, rating and amount, and foreign keys are enforced in SQLite with
`PRAGMA foreign_keys=ON`.

## 8. Implementation and testing

- **Code organisation:** `app/` (models, routes, services, AI, templates), `ai_lab/` (data generation, training,
  evaluation, statistics), `simulation/` and `evaluation/` (fare and interest experiments), `tools/` (building the
  travel-time matrix), `migrations/`, `tests/`.
- **Libraries:** Flask 3, SQLAlchemy 2, Alembic, Flask-Login, Bootstrap 5, Leaflet; for analysis pandas, NumPy, SciPy,
  statsmodels, matplotlib and scikit-learn (in a separate environment, `evaluation/requirements-analysis.txt`).
- **Tests:** pytest, **1,416 passed and 22 skipped** on 14 Dec 2026. They cover every constraint at its limits, the
  Naive Bayes maths (including missing evidence and the checksum), the data generator and the frozen protocol, every
  service, every route's authorisation, bad input, the full trip workflow, migrations and a sweep of all pages.
- **Running it:** the README gives the commands for a clean machine (`flask --app run db upgrade`, `seed-interests`,
  `load-zones`, `seed-demo`, `run`) and for Docker (bonus).
- **Other AI parts in the app:** interest suggestions from Egyptian Arabic, English or Franco-Arabic answers
  (lexicon, Arabic normalisation, negation and character 3-grams; precision 0.973, recall 0.855 on 80 synthetic test
  answers, optimistic because the team wrote both the lexicon and the answers), and a fare formula compared with
  learned models (Gradient Boosting MAE 4.56 EGP against 4.26 for the formula on synthetic trips; the booking flow
  keeps the formula). A zone page computes shortest paths with Dijkstra.
- **Web pages:** home, register and login, profile and interests, publish and search rides, ride page with map and
  fare, requests, Ride now for drivers and passengers, the live trip, chat, payments, reviews, notifications, member
  dashboard, blocks and reports, admin reports, **the results dashboard `/matching-demo`** (final test results with a
  chart and a "try the model" panel) and the AI demo page `/ai-demo`.

## 9. Responsible AI

- **Fairness.** Gender is never evidence for the model; it is used only for a member's own same-gender preference. On
  the test split the model works similarly for both groups: rider gender female AUC 0.744 / male 0.726; driver gender
  female 0.732 / male 0.739. Calibration error is 0.051 and 0.039 for female and male riders. These gaps are small,
  but the test groups are only about 800 pairs each, so we cannot rule out small differences.
- **Bias from the data.** The simulated world contains only the effects we wrote; a real system would also suffer
  **selection bias** (ratings exist only for trips that happened, chosen by people and by the ranking itself), which
  our data does not have. Real data would be harder.
- **Privacy.** All evaluation data is synthetic. Hiding interests or education is respected: hidden values are skipped,
  never guessed, and never count against a person. Live location is shared only with the accepted passenger and stops
  at pickup. No card number is stored; payments are simulated.
- **Failure cases.** The model cannot see a driver's personal behaviour (section 6.5), it is optimistic at peak hours,
  and it is weaker when interests are hidden. Places more than 1.5 km from a stored point are refused with a clear
  message rather than guessed. The match percentage is a model estimate, and the page says so.
- **Transparency.** Every rank comes with its reasons; every ride that is not shown fails a named constraint.

## 10. Conclusion and future work

Wnesny shows that a simple, explainable probabilistic model on top of strict constraints can rank shared rides
clearly better than distance-and-time rules: +0.120 NDCG@3 over route and time on a held-out test split, with a
protocol frozen before the test was opened. The limits are equally clear: the data is simulated, so the result shows
that the method works under our assumptions, not that real riders in Cairo behave this way.

Future work: collect real, consented ratings (for example with a short survey after each trip) and re-train; model
riders' and drivers' personal effects (for example a hierarchical model); try a beta-binomial model for options per
rider; extend the travel-time matrix beyond 231 points and add traffic; use the CSP solver for real batch dispatch with
a time limit.

## 11. References

*(team: format in one citation style)*

1. Kaggle, "Uber and Lyft Dataset Boston, MA" (`rideshare_kaggle.csv`), used only for statistical shapes.
2. OpenStreetMap contributors, map data and tiles, https://www.openstreetmap.org (ODbL).
3. Project OSRM, Open Source Routing Machine, https://project-osrm.org.
4. Nominatim, OpenStreetMap geocoding, https://nominatim.org.
5. Russell, S. and Norvig, P., *Artificial Intelligence: A Modern Approach*, 4th ed., Pearson, 2020 (CSP, Naive Bayes).
6. Järvelin, K. and Kekäläinen, J., "Cumulated gain-based evaluation of IR techniques", *ACM TOIS* 20(4), 2002 (NDCG).
7. Holm, S., "A simple sequentially rejective multiple test procedure", *Scandinavian Journal of Statistics* 6, 1979.
8. Wilson, E. B., "Probable inference, the law of succession, and statistical inference", *JASA* 22, 1927.
9. Efron, B. and Tibshirani, R., *An Introduction to the Bootstrap*, Chapman & Hall, 1993.
10. Software: Flask, SQLAlchemy, Alembic, Flask-Login, Bootstrap, Leaflet, pandas, NumPy, SciPy, statsmodels,
    matplotlib, scikit-learn, pytest.
11. Anthropic, Claude (Claude Code), used as described in the AI-use statement.

## 12. Appendices

### A. Individual contributions *(team to fill; must agree with Git history, the progress log and peer evaluations)*

| Member | Lead role | Main contributions | Evidence (PRs, commits) |
|---|---|---|---|
| Youssef Essam | Project manager | M3 and M4 implementation: Flask app and features, AI matching (constraints, Naive Bayes, CSP), simulated AI data and evaluation, statistics notebook, demo video tooling, M5 documents | PR #10, PR #11, M5 docs PR |
| Nour Elkassy | Data and statistics lead | *(to fill)* | *(to fill)* |
| Mohamed Osama | AI lead | *(to fill)* | *(to fill)* |
| Toqa Waleed | Database and web lead | M2 database schema, migrations, services and tests; M2 documents *(to complete)* | PR #2, PR #3, PR #6, PR #7 |
| Nada Moataz | Quality and documentation lead | *(to fill)* | *(to fill)* |

### B. User guide

1. **Install** (see `README.md`): create a virtual environment, `pip install -r requirements.txt`, then
   `flask --app run db upgrade`, `flask --app run seed-interests`, `flask --app run load-zones`,
   `flask --app run seed-demo`, and `flask --app run run --port 5050`. On Windows, `start.bat` does the same. With
   Docker, the README gives the build and run commands.
2. **Register** and accept the terms; answer the short welcome questions or skip them; accept or remove the suggested
   interests.
3. **As a driver:** publish a ride on the map (start, destination, time, optional conversation style and interests),
   then accept one request. Or press **Go online** for Ride now and accept or reject offers.
4. **As a passenger:** search with pickup, drop-off and time. You see only rides that fit, best match first, with the
   match percentage, up to three reasons and your price. Send a request, or press **Ride now**.
5. **The trip:** follow the car until pickup, give the driver your PIN to start, pay, and review each other after the
   trip.
6. **Try the AI:** open **/matching-demo** for the final results and to try the model with your own inputs, and
   **/ai-demo** for the fare and interest results.
7. **Problems:** block or report a member from their profile; an admin reviews reports.
