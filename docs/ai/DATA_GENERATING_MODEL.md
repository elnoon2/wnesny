# The data-generating model (simulated training data for Naive Bayes)

Generated on 2026-11-28 by `python -m ai_lab.generate` (seed 2026, 98 seconds). All numbers below come from running
`ai_lab/generate.py` and `ai_lab/sanity.py` on the committed files. **Everything is simulated: no real person,
email or student record is used.** The column-by-column description is in `ai_lab/data_dictionary.md`.

## 1. Why simulate

- There is no real data on ride-sharing compatibility in Cairo: the app has 4 demo reviews (`AUDIT.md`, section 8).
- Real ratings with interests, gender and routes would be personal data. Collecting them needs consent and time
  the course does not have.
- A simulation lets us know the truth. We can check whether the model finds what we put in (and does not find what
  we did not put in: the control variable).

The price is **circularity** (section 8): the results can only show how the method behaves under our assumptions.

## 2. The world

| Part | How it is made | Assumption and reason |
|---|---|---|
| People | 900 drivers and 3,000 riders, each with the app's real fields: 3 to 8 of the 20 app interests, conversation preference (talkative, quiet, depends), gender (female, male), same-gender preference (10%), education level, institution and field (simulated names), education visibility | the app's vocabularies (`ai_lab/vocab.py`, tested against the app) |
| Interest communities | 5 hidden communities; community k likes 6 neighbouring interests of the app's list; each interest pick comes from the community pool with probability 0.75, otherwise from all 20 | people who share a community share interests; the community is hidden, interests are a noisy copy of it |
| Education | drawn independently of everything else | needed for the control variable (b7 = 0): education must have no path to the outcome |
| Hidden effects | per driver: quality, normal with sd 0.5; per rider: pickiness, normal with sd 0.4 | some drivers are better company; some riders rate harder; the model never sees these |
| Splits | drivers and riders are each shuffled and cut 60 / 20 / 20 into train, validation and test BEFORE any candidate is searched | no person appears in two splits |
| Places | 6 corridors between 14 zone hubs (each zone's first original public point), at least 5 km apart, used in both directions; a place is a hub plus up to 1.0 km in a random direction | trips concentrate on busy corridors; the offset makes snapping real (every place snaps to the hub or a neighbour) |
| Times | one working day (Monday 2026-12-07); 30% of trips in the morning wave (07-10), 30% in the evening wave (16-20), 30% in an off-peak midday wave (12-15), each normal around the middle of its window with sd 25 minutes; 10% anywhere 06-22 | people travel at similar times; without waves almost no two trips line up (in a first quick run without waves, 89% of riders had fewer than 3 feasible rides) |
| Rides | each driver offers one ride; half also offer the way back | commuters drive there and back |
| Requests | "demand follows supply": each rider copies the corridor, direction and time of one random ride of their own split, then draws their own pickup, drop-off and a wanted time from -20 to +25 minutes around that ride's departure | otherwise riders and drivers rarely meet; the reference ride gets no advantage afterwards and is not guaranteed feasible |

## 3. Candidates: only feasible pairs

For every rider, the rides **of the rider's own split** are searched:

1. Time window: only rides whose departure lies between `wanted - 15 - longest stored trip` and `wanted + 15`
   (no other ride can arrive in time).
2. `app.ai.constraints.first_violation` with the v2 travel-time model and the 1.5 km snap limit: the real rules.
3. A rider with fewer than 3 feasible rides is dropped. A rider with more than 12 keeps a seeded random 12.

| Search step | Count |
|---|---:|
| Pairs inside the time window | 345,312 |
| Refused: wrong direction (first failed rule) | 156,217 |
| Refused: detour over 10 minutes | 109,238 |
| Refused: same-gender preference | 30,294 |
| Refused: arrival gap over 15 minutes | 26,718 |
| Feasible pairs kept | 15,403 |
| Riders dropped (fewer than 3 feasible rides) | 1,100 of 3,000 |
| Riders capped at 12 candidates | 572 |

The open, seat, own-ride, block, location, distinct-points and overlap rules never refused a pair: every ride is
open with a free seat, nobody blocked anyone, all places are within 1.0 km of a stored point, and there are no
confirmed bookings in the simulation. Every exported pair is re-checked with `check_all` in the tests.

## 4. The outcome

The **true** values generate the outcome. The model will only see the masked values (section 5).

```
u = b0 + b1*jaccard + b2*detour_min + b3*peak + b4*|arrival_gap| + b5*conversation_match
      + b6*both_talkative*jaccard + b7*education_match + driver_effect + rider_effect + noise
rating = 1 + (number of cut-points -1, 0, 1, 2 that u exceeds)        good = rating >= 4  (u > 1)
```

| Term | Value | Unit | Reason (ASSUMPTION) |
|---|---:|---|---|
| b0 | 1.6482 | | **calibrated**, not chosen: set so that 62% of pairs are good (allowed range 50% to 75%) |
| b1 jaccard | +2.5 | per unit of Jaccard | shared interests make the ride pleasant; the effect the product is built on |
| b2 detour | -0.10 | per minute | a longer detour annoys the driver and delays the rider |
| b3 peak | -0.30 | if the pickup is at peak | traffic and stress |
| b4 abs gap | -0.06 | per minute | waiting or being rushed |
| b5 conversation | +0.8 | per unit (1 same, 0.5 one "depends", 0 talkative with quiet) | a talker with a quiet person is uncomfortable |
| b6 talkative x jaccard | +1.5 | per unit of Jaccard when both are talkative | **the interaction**: two talkers with shared interests enjoy it much more; Naive Bayes cannot represent a product of two variables |
| b7 education | **0** | | **the control**: no true effect |
| driver effect sd | 0.5 | | hidden per-driver quality |
| rider effect sd | 0.4 | | hidden per-rider pickiness |
| noise sd | 0.8 | | everything not modelled |

The app's matching weights (`MATCH_WEIGHTS`) appear nowhere; a test changes them and checks that the labels stay
identical. Peak is the app's fare rule: Sunday to Thursday, 07-10 and 16-20.

**Counterfactual assumption:** every feasible pair has a rating, as if that trip had happened. In a real system,
ratings exist only for trips that happened, and those were chosen by people (and by the old ranking): selection
bias. Our data has none of it, so real data would be harder.

## 5. Masking: what the model sees

- 20% of riders hide their interests: their `jaccard` and `shared_interest_count` are **missing** (empty), never 0.
- 40% of people do not make education public: `education_match` is shown only when both did (37% of pairs).
- Hiding never changes the truth: `hidden_truth.csv` keeps the true values, and a test regenerates the data with
  nobody hiding and checks that every rating stays the same.
- Nothing is imputed.

## 6. Results of the sanity checks

| Check | Result |
|---|---|
| Pairs | 15,403 (train 11,850; validation 1,917; test 1,636) |
| Rider scenarios | train 1,319; validation 310; test 271 |
| Drivers in pairs | train 506; validation 156; test 156 |
| Candidates per scenario | median 8 overall (train 10, validation 5, test 5); min 3, max 12 |
| Positive rate | 0.620 (train 0.626, validation 0.622, test 0.578) |
| Ratings 1 / 2 / 3 / 4 / 5 | 2.4% / 10.6% / 25.0% / 31.4% / 30.6% |
| Peak share of pairs | 65.7% (good rate 0.591 at peak, 0.675 off-peak) |
| Mean detour / mean absolute arrival gap | 5.6 / 7.5 minutes |
| Missing: jaccard and shared count / education match | 20.2% / 62.7% |
| Good rate by conversation pair | same 0.750; one depends 0.600; talkative with quiet 0.460 |
| Both talkative | 11% of pairs |
| Good rate by rider gender | female 0.618, male 0.622 |

Correlation of each evidence variable with `good` (point-biserial, shown values only):

| Variable | r | p | n |
|---|---:|---:|---:|
| jaccard | +0.240 | < 0.001 | 12,289 |
| shared_interest_count | +0.235 | < 0.001 | 12,289 |
| detour_min | -0.192 | < 0.001 | 15,403 |
| arrival_gap_abs_min | -0.164 | < 0.001 | 15,403 |
| peak_flag | -0.082 | < 0.001 | 15,403 |
| ride_distance_km | +0.046 | < 0.001 | 15,403 |
| arrival_gap_min (signed) | -0.021 | 0.008 | 15,403 |
| **education_match** | **+0.019** | **0.16** | 5,743 |
| hour_of_day | +0.005 | 0.56 | 15,403 |

**The control works:** with education shown, the good rate is 0.623 without a match and 0.643 with one (difference
+0.020, chi-square p = 0.17): no detectable association, as it should be with b7 = 0. `ride_distance_km` has no term
in u, but a small correlation (r = +0.046) through the corridors: it is linked to where the trip goes, which is
linked to detours and times. That is a real side effect of the world, not a hidden term.

## 7. What is realistic and what is not

| Realistic enough | Not realistic |
|---|---|
| the app's real vocabularies and constraints | one day, 6 corridors, 14 hubs |
| hidden driver and rider effects, noise | demand copies supply |
| missing values from privacy choices | every feasible pair is rated (no selection bias) |
| travel times from real OSRM road data | free-flow times, snapping error of several minutes |
| an interaction and a control variable | the coefficients are our assumptions, not measured |
|  | validation and test have fewer drivers, so fewer candidates per rider (median 5) than train (10) |

## 8. Circularity: what the results can and cannot support

We wrote the formula that creates the ratings, and Naive Bayes will learn from those ratings. So it **will** find
that interests help and that detours hurt, because we put that in. The results **can** support: the training and
evaluation code works; the model recovers known effects and ignores the control; it is (or is not) calibrated; it
ranks better or worse than simple rules **in this simulated world**; the interaction costs Naive Bayes something we
can measure. They **cannot** support: that real riders in Cairo care about interests this much; that the
probabilities are true for real trips; that the app would rank real rides well. That needs real ratings (for
example the survey in `evaluation/SURVEY.md`).

## 9. Files

| File | Rows | Size | Content |
|---|---:|---:|---|
| `ai_lab/data/pairs.csv` | 15,403 | 5.7 MB | identifiers, split, masked evidence, outcome, analysis-only columns |
| `ai_lab/data/hidden_truth.csv` | 15,403 | 1.1 MB | true values and hidden effects (kept apart on purpose) |
| `ai_lab/data/generation_summary.json` | | 5 KB | config, counts, search statistics, run time |

`pairs.csv` is over 5 MB (5.7 MB), mostly because of the analysis-only columns (coordinates, times, interest lists)
kept to re-check feasibility and to run the weighted-engine baseline.
