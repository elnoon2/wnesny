# Evaluation protocol for the Naive Bayes ranking

Version: 1.2

## Changes from v1.1

Amendment decided by the project owner on 2026-11-28, **before any assignment result existed and before the test
split was ever opened**. Version 1.1 is kept unchanged in `EVALUATION_PROTOCOL_v1.1.md` with its freeze in
`protocol_freeze_v1.1.json`. Nothing else changed: the question, H1, the primary metric NDCG@3, the splits, the
minimum practical difference (+0.03), the success criteria, the confidence-interval and Wilcoxon procedure, the Holm
family and alpha are exactly as in v1.1.

1. **Final model, no refitting (new section 6a).** The one-time test run applies the frozen TRAIN-only Naive Bayes
   (`app/ai/data/nb_params_v1.json`), the frozen TRAIN-only logistic comparison models, and the Platt recalibrator
   fitted on the whole validation split from the outputs of the TRAIN-only model. `docs/ai/model_freeze.json`,
   written before any test access, records their checksums and the Platt parameters; the final run refuses any
   mismatch.
2. **Assignment experiment (section 6).** The confirmatory run uses the TEST split only, with the pre-registered
   methods (the solver, the Hungarian method as the correctness reference, greedy, random). A development run of the
   same experiment on the VALIDATION split is allowed and labelled "development result"; nothing chosen from it may
   change before the test run. Nearest driver and independent top choice are added as descriptive comparisons with
   bootstrap intervals, outside the Holm family. **Instances per size: 10 (v1.1 said 20 draws per size).** Riders are
   unique inside one instance and may repeat across instances, so instance-level comparisons are descriptive.
3. **Assignment weights (section 6).** The raw Naive Bayes probabilities. Platt is a calibration diagnostic only; an
   exploratory sensitivity check reruns the same instances with the Platt probabilities and counts changed
   assignments.
4. **Node limit (section 6).** 100,000 nodes per instance in every experiment. The solver starts from the greedy
   solution as its first incumbent, so a limit hit never returns anything worse than greedy. A limit hit is a
   reported result; changing the limit needs a new protocol version before the test run.

## Changes from v1

Amendment decided by the project owner on 2026-11-28, **before any model was trained and before any validation
result existed**. Version 1 is kept unchanged in `EVALUATION_PROTOCOL_v1.md` with its freeze in
`protocol_freeze_v1.json`. Nothing else changed: the question, H1, the primary metric NDCG@3, the splits, the minimum
practical difference (+0.03), the success criteria, the confidence-interval and Wilcoxon procedure and alpha are
exactly as in v1.

1. **Redundant evidence (section 5).** v1 used all 10 evidence columns. v1.1: the primary Naive Bayes model uses one
   variable per concept. For each redundant pair (`shared_interest_count` vs `jaccard`, `arrival_gap_min` vs
   `arrival_gap_abs_min`) the variable with the higher mutual information with `good` on the TRAIN split is kept
   (same quantile bins as section 8, ties broken by dictionary order). `peak_flag` is kept over `hour_of_day`, which
   becomes analysis-only. The primary model therefore has 7 variables. A "naive full" diagnostic model with all 10
   columns is added. The ablations become 7 models (one per primary variable) plus the diagnostic.
2. **Recalibration (sections 4 and 8).** v1 allowed "for example Platt scaling" fitted on validation. v1.1 fixes the
   procedure: Platt scaling only (two parameters on the log-odds, no isotonic), evaluated out of sample by 5-fold
   cross-validation on the validation split, folds grouped by rider, seeded; the final recalibrator for the test run
   is fitted on the whole validation split.
3. **Logistic regression (section 5).** v1 said "the same binned evidence". v1.1 adds: one-hot bins with an explicit
   "missing" level per variable that can be missing; the interaction is built from the same binned evidence and is 0
   where the overlap is missing; a fixed ridge penalty is used only if the plain fit does not converge or separates.
   It is a comparison model only, never deployed.
4. **Weighted engine (section 5).** v1 said "a route factor from the same detour and gap". v1.1 fixes the
   adaptation to model units: place = 1 - detour/10, time = 1 - |gap|/15, and names the method "weighted engine
   (adapted to model units)".
5. **Comparisons and the Holm family (section 7).** The list of 9 comparisons is unchanged in membership and
   order; "NB" in it now means the 7-variable primary model. The ablations and the naive-full diagnostic are
   exploratory, as the ablations already were in v1 (no tests, not in the Holm family).
6. **Responsible AI (section 11).** The "hiding is not penalised" check applies to Naive Bayes only; logistic
   regression treats "missing" as its own level and can move a probability either way.

Written on 2026-11-28, **before any model exists**. The hashes of this file and of `ai_lab/config.py` are recorded
in `docs/ai/protocol_freeze.json` (`python -m ai_lab.protocol verify`). Any change after the freeze needs a new
version number, a written reason in section 13, and a new freeze. The data is described in
`docs/ai/DATA_GENERATING_MODEL.md`.

## 1. Question and hypotheses

**Question:** among the rides that are feasible for a rider, does a Naive Bayes estimate of P(rating >= 4) put good
rides in the top three more often than simple rules?

- **H1 (primary):** on the TEST split, Naive Bayes has a higher mean NDCG@3 than the route-and-time baseline.
- H0: no difference (or the baseline is better).
- Secondary questions (reported, not used to decide H1): the other ranking metrics and baselines, the classifier
  quality and calibration, the ablations, and the assignment results.

## 2. Unit of analysis

The **rider scenario**: one rider's request with its 3 to 12 feasible candidate rides. Every metric is computed per
scenario, then averaged over scenarios. Bootstrap resampling and tests resample **scenarios (riders)**, never rows,
because rows of the same rider are not independent.

## 3. Ranking metrics

For a scenario, a method gives every candidate a score; candidates are sorted by score (ties broken by ride id, so
the order is deterministic).

| Metric | Definition | Gain |
|---|---|---|
| **NDCG@3 (primary)** | DCG@3 / ideal DCG@3, DCG@3 = sum over the top 3 of gain / log2(position + 1) | binary: `good` (1 or 0) |
| MRR | 1 / position of the first good candidate | binary |
| precision@3 | good candidates in the top 3 / min(3, number of candidates) | binary |
| NDCG@3 graded (secondary) | as NDCG@3 | `rating - 1` (0 to 4) |

**Scenarios without any good candidate:** binary NDCG@3, MRR and precision@3 are undefined or constant for them, so
they are **left out** of the binary metrics. Their count is reported for every split. They stay in the graded NDCG@3
(left out only if every candidate has rating 1). Scenarios where every candidate is good score 1.0 for every method;
they stay in (they add zero differences, which the Wilcoxon test drops). Validation numbers measured on 2026-11-28
for orientation: 310 scenarios, 10 without a good candidate, 53 with only good candidates.

## 4. Classifier metrics

On every pair of the split: AUC, log loss, Brier score, accuracy at threshold 0.5, and calibration: a reliability
table with **10 equal-frequency bins** of predicted probability (mean predicted versus observed share of good) and the
expected calibration error `ECE = sum over bins of (bin size / n) * |observed - predicted|`.

**Recalibration (v1.1):** Platt scaling only: `p = sigmoid(a * log_odds + b)`, two parameters, no isotonic.
It is evaluated out of sample by 5-fold cross-validation on the **validation** split: folds are grouped by rider
(a rider is never split across folds), assigned by a seeded shuffle of the riders (seed 2026); fit on 4 folds,
predict the 5th, pool the out-of-fold predictions. The raw model is reported next to the recalibrated one (log loss,
Brier, ECE, reliability table), as development results. The final recalibrator for the one-time test run is fitted
on the whole validation split. Platt scaling is monotonic, so it never changes the order of candidates inside a
scenario: it changes the probabilities, not the ranking.

## 5. Baselines and comparison models

| Method | Score of a candidate (higher ranks first) |
|---|---|
| Random | a seeded random number (seed 2026 + scenario order) |
| Nearest driver | `-driver_to_pickup_min` |
| **Route and time** (the H1 baseline) | `-detour_min`, ties by `-arrival_gap_abs_min` |
| Weighted engine (adapted to model units) | the app's pure scoring functions from `app/services/matching_service.py` (`interests_score`, `chat_score`, `route_score`, `combine` with `MATCH_WEIGHTS` read from the current configuration at run time and written into the results), called through a small adapter in `ai_lab/`. Only the visible (masked) evidence: the shown interests (hidden interests are missing and the factor is skipped), the conversation preferences, `education_match` mapped to the education factor (1 to 1.0, 0 to 0.0, missing skipped); the preferred-field factor does not exist in the data and is skipped. Route factor in model units: place = 1 - detour/10 and time = 1 - |gap|/15, both clipped to 0..1, combined by the engine's own `route_score` (0.75 place + 0.25 time). No extra hard filters: every method sees the same feasible candidates. This is an adaptation, not the original engine. Tested for equality with the original pure functions on samples, and on hand-computed examples. |
| **Naive Bayes (primary)** | P(good) from 7 variables, one per concept: `detour_min`, `peak_flag`, `conversation_pair`, `education_match`, `ride_distance_km`, the one of `shared_interest_count` / `jaccard` and the one of `arrival_gap_min` / `arrival_gap_abs_min` with the higher mutual information with `good` on the TRAIN split (same bins as section 8; ties by dictionary order). The chosen variables and the mutual-information table are stored in the parameter file and in the results. `hour_of_day` is analysis-only. |
| Naive full (diagnostic) | the same Naive Bayes with all 10 v1 evidence columns, to show the effect of counting the same information twice on log loss, Brier and calibration. Exploratory. |
| NB ablations | the primary model without one of its variables at a time (7 models). Exploratory. |
| Logistic regression (comparison only, never deployed) | statsmodels, the same binned evidence as the primary model, one-hot encoded with an explicit "missing" level for every variable that can be missing (no imputed values); once without and once with the interaction `both talkative x interest overlap`, built from the same binned overlap evidence (one indicator per overlap bin, multiplied by both-talkative) and 0 where the overlap is missing. If the plain maximum-likelihood fit does not converge or separates, a fixed ridge penalty is used: statsmodels `GLM(...).fit_regularized(alpha=0.01, L1_wt=0)`, and this is reported. |

**Control check:** in Naive Bayes, the log-likelihood ratios of `education_match` must be close to 0 (absolute value
at most 0.1 for both bins), because education has no true effect. A larger value is reported as a finding.

## 6. Assignment evaluation (for the solver step)

The confirmatory batch instances are built from the TEST split only (v1.2: a development run of exactly the same
construction on the VALIDATION split is allowed, labelled "development result"; nothing chosen from it may change
before the test run):

- Group test riders into batches by the hour of their wanted time (06:00 to 07:00, 07:00 to 08:00, ...). A batch
  holds its riders and every ride that appears among their candidates; the feasible pairs are exactly the rows of
  `pairs.csv`, the weights are the model's probabilities (v1.2: the RAW Naive Bayes probabilities; Platt is a
  calibration diagnostic only, with an exploratory sensitivity rerun that counts changed assignments).
- Size sweep: from the largest batch, draw seeded sub-batches of 5, 10, 20, 40 and 80 riders (or fewer if the batch
  is smaller), **10 instances per size (v1.2)**. Riders are unique inside one instance and may repeat across
  instances; the number of unique riders available is reported with how each size was built.
- Node limit (v1.2): 100,000 nodes per instance. The solver starts from the greedy solution as its first incumbent.
  Per size, the share of instances that hit the limit and the objective gap to the Hungarian method (where it
  applies) are reported.
- Metrics: matched-rider rate, total probability of the matched pairs, run time (median and 95th percentile), and
  constraint violations (must be 0).
- Reference: the Hungarian method (`scipy.optimize.linear_sum_assignment`, analysis and tests only), on instances
  where no driver has two rides in the batch. The solver must reach the same matched count and total probability.
- Baselines: greedy by highest probability, and random assignment.
- Descriptive comparisons (v1.2, outside the Holm family, bootstrap intervals only): nearest driver (smallest
  driver-to-pickup time), and independent top choice (each rider takes their own best candidate; conflicts are
  resolved first come, first served in rider id order).

## 6a. The final model (v1.2)

No refitting before the test run. The final run applies the frozen TRAIN-only Naive Bayes
(`app/ai/data/nb_params_v1.json`), the frozen TRAIN-only logistic comparison models, and the Platt recalibrator
fitted on the whole validation split from the outputs of the TRAIN-only model. `docs/ai/model_freeze.json` is
written before any test access by `ai_lab/protocol.py`; it holds the FNV-1a checksum of the parameter file, the
checksum of the saved logistic models, the Platt parameters, the config hash and the protocol version. The final run
verifies it and refuses to run on any mismatch.

## 7. Statistics

- Paired **Wilcoxon signed-rank** test on the per-scenario metric, two-sided, alpha 0.05.
- **Holm** correction over this full list of pre-registered comparisons (all on the TEST split):
  1. NB vs route and time, NDCG@3 (**primary, H1**)
  2. NB vs current weighted engine, NDCG@3
  3. NB vs nearest driver, NDCG@3
  4. NB vs random, NDCG@3
  5. NB vs route and time, MRR
  6. NB vs route and time, precision@3
  7. NB vs route and time, graded NDCG@3
  8. NB vs logistic regression without interaction, NDCG@3 (only if that model is fitted)
  9. NB vs logistic regression with interaction, NDCG@3 (only if that model is fitted)
- Effect size: `r = Z / sqrt(n)` from the Wilcoxon statistic, and the mean difference.
- 95% confidence intervals for every mean and every mean difference: bootstrap over scenarios, 2,000 resamples,
  seed 2026, percentile method.
- Ablations, classifier metrics and assignment results are reported with confidence intervals but without tests.
- v1.1: the list above and the Holm family are unchanged in membership and order (9 comparisons). "NB" means the
  7-variable primary model. The 7 ablations and the naive-full diagnostic are exploratory: no tests, not in the
  Holm family.

## 8. Tuning rules

- Bin edges of the numeric evidence are chosen **on the training split** by one fixed rule: quantile bins (at most
  5 per variable, equal-frequency, edges rounded to one decimal), counts are whole-number variables kept as their
  values (0, 1, 2, 3 or more).
- The Laplace alpha (from 0.5, 1, 2) and any threshold or recalibration are chosen **on the validation split** only,
  by log loss.
- v1.1: the choice between the redundant variables of section 5 is made on the **training split** only, by mutual
  information with `good` on the binned values (rows where the variable is shown). The Platt recalibrator follows
  section 4.
- The **test split is opened exactly once**, for the final run, through `ai_lab.splits.load_test(final=True, ...)`,
  which writes a line to `ai_lab/data/test_access.log`. The commit hash of the code is recorded with the results.

## 9. Success criteria

H1 is **supported** only if all three hold:

1. Direction: the mean NDCG@3 of Naive Bayes is higher than that of route and time.
2. Significance: the Holm-adjusted p-value of comparison 1 is below 0.05.
3. Practical size: the mean difference is at least **+0.03 NDCG@3**, and its 95% bootstrap interval excludes 0.
   Why 0.03: on the validation split a random ranking already scores 0.71 and a perfect one 1.00 (scenarios with a
   good candidate). 0.03 is about a tenth of that gap: roughly one rider in ten getting a good ride one place
   higher. A smaller gain would not change what users see.

**Not support:** any other outcome. **A result in which a baseline wins, or there is no difference, is acceptable.
It will be reported in full and analysed, not hidden or re-run with other settings.**

## 10. Error analysis plan

Inspect and report:

- The 30 pairs with the highest predicted probability but `good = 0` (false-high), and the 30 lowest predicted with
  `good = 1` (false-low), with their evidence and, from `hidden_truth.csv`, which hidden part explains the error
  (driver effect, rider effect, noise or the interaction).
- Peak versus off-peak pairs.
- Riders who hide interests versus riders who show them.
- Both talkative with high interest overlap (Jaccard >= 0.4): the interaction Naive Bayes cannot represent.
- Per gender group of the rider and of the driver.

## 11. Responsible AI checks

- **Gender is not model evidence.** It is only in `pairs.csv` as an analysis-only column for this check; a test
  checks that it is not in the evidence list.
- **Fairness table** by rider gender and by driver gender: AUC, ECE, mean predicted probability versus observed
  share of good, with bootstrap intervals.
- **Missing information is never penalised.** A rider who hides interests must not get a lower predicted
  probability than the same rider with that evidence simply removed; in Naive Bayes the variable is skipped, never
  treated as 0. This is tested in the model step.
- v1.1: this check applies to **Naive Bayes only**. Logistic regression gives "missing" its own level with its own
  learned weight, so hiding can move its probability up or down; it is a comparison model and is never deployed.
- The percentage shown to users means "expected probability of a good trip according to the model". It is never a
  safety or trust score.

## 12. Threats to validity

- **Circularity:** the data comes from a model we wrote. Naive Bayes will find the directions we put in (interests
  help, detour hurts). The results show that the method works under these assumptions, not what real riders in Cairo
  prefer.
- **Snapping error:** with the 1.5 km limit, the typical detour error from snapping is about 7 minutes, against a
  10-minute limit (`docs/ai/COVERAGE.md`). Detours and arrival gaps are model units.
- **Counterfactual ratings:** every feasible pair has a rating as if the trip had happened. Real systems only see
  ratings of trips that happened (selection bias).
- **Supply density differs between splits:** the validation and test splits have fewer drivers (20% each), so their
  riders have fewer candidates (median 5) than training riders (median 10). Ranking metrics on test are therefore
  computed over shorter lists than the model was trained on.
- **Demand follows supply:** riders copy the corridor and rough time of a ride. Real demand is less tidy.
- **One simulated day, few corridors:** 6 corridors between 14 zone hubs on one Monday.

## 13. Change log

- Version 1 (2026-11-28): first version, frozen before any model was trained.
- Version 1.1 (2026-11-28): amendment by the project owner before any model was trained or any validation result
  existed; see "Changes from v1" at the top.
- Version 1.2 (2026-11-28): amendment by the project owner before any assignment result existed and before the test
  split was opened; see "Changes from v1.1" at the top.
