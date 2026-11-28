# Evaluation protocol for the Naive Bayes ranking

Version: 1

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
expected calibration error `ECE = sum over bins of (bin size / n) * |observed - predicted|`. Any recalibration
(for example Platt scaling) is fitted on the **validation** split only and reported next to the uncalibrated model.

## 5. Baselines and comparison models

| Method | Score of a candidate (higher ranks first) |
|---|---|
| Random | a seeded random number (seed 2026 + scenario order) |
| Nearest driver | `-driver_to_pickup_min` |
| **Route and time** (the H1 baseline) | `-detour_min`, ties by `-arrival_gap_abs_min` |
| Current weighted engine | the app's pure scoring functions from `app/services/matching_service.py` (`interests_score`, `chat_score`, `combine` with `MATCH_WEIGHTS`), called through a small adapter in `ai_lab/`. They import without an app context (checked in step B). Inputs: the shown interests, the conversation preferences, `education_match` mapped to the education factor (1 to 1.0, 0 to 0.0, missing skipped) and a route factor from the same detour and gap. The adapter is tested for equality against the engine on sample pairs. |
| **Naive Bayes** | P(good) from the evidence columns of `ai_lab/dictionary.py` |
| NB ablations | the same model without one evidence variable at a time (10 models) |
| Logistic regression (optional) | statsmodels, the same binned evidence; once without and once with the interaction `both talkative x jaccard` |

**Control check:** in Naive Bayes, the log-likelihood ratios of `education_match` must be close to 0 (absolute value
at most 0.1 for both bins), because education has no true effect. A larger value is reported as a finding.

## 6. Assignment evaluation (for the solver step)

Batch instances are built from the TEST split only:

- Group test riders into batches by the hour of their wanted time (06:00 to 07:00, 07:00 to 08:00, ...). A batch
  holds its riders and every ride that appears among their candidates; the feasible pairs are exactly the rows of
  `pairs.csv`, the weights are the model's probabilities.
- Size sweep: from the largest batch, draw seeded sub-batches of 5, 10, 20, 40 and 80 riders (or fewer if the batch
  is smaller), 20 draws per size.
- Metrics: matched-rider rate, total probability of the matched pairs, run time (median and 95th percentile), and
  constraint violations (must be 0).
- Reference: the Hungarian method (`scipy.optimize.linear_sum_assignment`, analysis and tests only), on instances
  where no driver has two rides in the batch. The solver must reach the same matched count and total probability.
- Baselines: greedy by highest probability, and random assignment.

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

## 8. Tuning rules

- Bin edges of the numeric evidence are chosen **on the training split** by one fixed rule: quantile bins (at most
  5 per variable, equal-frequency, edges rounded to one decimal), counts are whole-number variables kept as their
  values (0, 1, 2, 3 or more).
- The Laplace alpha (from 0.5, 1, 2) and any threshold or recalibration are chosen **on the validation split** only,
  by log loss.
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
