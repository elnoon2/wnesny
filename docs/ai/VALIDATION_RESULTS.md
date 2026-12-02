# Development results on the validation split

**Development results on the validation split, not final claims.** Fitted on TRAIN (11,850 pairs), evaluated on
VALIDATION (1,917 pairs, 310 rider scenarios), protocol version 1.1, seed 2026, bootstrap of 2,000 resamples over
riders. The test split has not been opened. Raw numbers: `ai_lab/results/`.

## 1. Ranking (mean and 95% bootstrap interval)

Binary metrics use the 300 scenarios that have at least one good candidate; graded NDCG@3 uses all 310.

| Method | NDCG@3 (primary) | MRR | precision@3 | graded NDCG@3 |
|---|---|---|---|---|
| **Naive Bayes** | **0.836** [0.810, 0.861] | 0.911 [0.886, 0.933] | 0.737 [0.708, 0.765] | 0.898 [0.885, 0.911] |
| Logistic regression with interaction | 0.836 [0.811, 0.860] | 0.908 [0.884, 0.930] | 0.739 [0.711, 0.766] | 0.897 [0.885, 0.910] |
| Logistic regression | 0.832 [0.806, 0.857] | 0.906 [0.881, 0.928] | 0.734 [0.706, 0.763] | 0.896 [0.883, 0.909] |
| Naive full (diagnostic, 10 columns) | 0.833 [0.807, 0.859] | 0.901 [0.876, 0.925] | 0.737 [0.708, 0.765] | 0.896 [0.883, 0.910] |
| Weighted engine (adapted to model units) | 0.822 [0.794, 0.849] | 0.905 [0.879, 0.927] | 0.722 [0.692, 0.751] | 0.890 [0.877, 0.902] |
| **Route and time** (H1 baseline) | **0.766** [0.735, 0.796] | 0.857 [0.828, 0.884] | 0.680 [0.650, 0.711] | 0.843 [0.827, 0.859] |
| Nearest driver | 0.720 [0.687, 0.752] | 0.809 [0.777, 0.841] | 0.647 [0.617, 0.678] | 0.819 [0.802, 0.837] |
| Random | 0.712 [0.678, 0.744] | 0.795 [0.763, 0.827] | 0.646 [0.613, 0.678] | 0.816 [0.797, 0.834] |

**Reading:** Naive Bayes ranks above route and time by **+0.070 NDCG@3** [0.042, 0.097] (exploratory Wilcoxon
signed-rank: 300 scenarios, 159 with a difference, p = 6.2e-7, effect size r = +0.40). That is above the minimum
practical difference of +0.03. But: the weighted engine (adapted) is only 0.014 behind Naive Bayes, and the two
logistic regressions are level with it; their intervals overlap almost completely. **On validation, Naive Bayes does
not beat logistic regression.** The confirmatory test (Holm family of 9 comparisons) happens once, on the test split.

## 2. Ablations (exploratory)

| Model | NDCG@3 | log loss | AUC |
|---|---:|---:|---:|
| Naive Bayes (all 7) | 0.836 | 0.5888 | 0.719 |
| without conversation_pair | 0.811 | 0.6130 | 0.684 |
| without shared_interest_count | 0.820 | 0.6070 | 0.691 |
| without arrival_gap_abs_min | 0.821 | 0.6024 | 0.701 |
| without detour_min | 0.822 | 0.6056 | 0.695 |
| without education_match | 0.834 | 0.5890 | 0.719 |
| without peak_flag | 0.836 | 0.5913 | 0.714 |
| without ride_distance_km | 0.836 | 0.5887 | 0.719 |

Conversation, interests, gap and detour carry the ranking. Removing `peak_flag` or `ride_distance_km` changes no
ranking metric at all: inside one rider's scenario they are nearly the same for every candidate. Peak still helps the
probabilities (log loss 0.5913 without it). Removing education changes almost nothing, as a control should.

## 3. Classifier metrics

| Model | AUC | log loss | Brier | accuracy at 0.5 | ECE |
|---|---:|---:|---:|---:|---:|
| Naive Bayes | 0.719 | 0.5888 | 0.2023 | 0.685 | 0.029 |
| Naive full (diagnostic) | 0.705 | 0.6158 | 0.2119 | 0.677 | 0.069 |
| Logistic regression | 0.719 | 0.5906 | 0.2029 | 0.685 | 0.032 |
| Logistic regression with interaction | 0.717 | 0.5915 | 0.2032 | 0.684 | 0.027 |

Both logistic models were fitted by plain maximum likelihood (they converged and did not separate; no ridge needed).

## 4. Calibration

| | log loss | Brier | ECE | mean predicted / observed |
|---|---:|---:|---:|---|
| Raw Naive Bayes | 0.5888 | 0.2023 | 0.029 | 0.619 / 0.622 |
| Platt, 5-fold out of fold (grouped by rider) | 0.5909 | 0.2033 | 0.022 | 0.622 / 0.622 |

Reliability table of the raw model (10 equal-frequency bins, predicted / observed): 0.28/0.28, 0.41/0.43, 0.49/0.46,
0.56/0.59, 0.61/0.67, 0.66/0.62, 0.71/0.65, 0.76/0.79, 0.82/0.82, 0.89/0.91.

**Verdict: well calibrated.** The Platt slope fitted on the whole validation split is a = 1.02 (b = 0.003); the five
fold slopes are 0.99 to 1.07. A slope of 1 means no correction is needed: Platt lowers the ECE a little but makes the
log loss slightly worse (0.5909 vs 0.5888), so it does not clearly help. The independence assumption would make the
model over-confident if correlated evidence were counted twice: the naive-full diagnostic shows exactly that (slope
0.62, ECE 0.069). Platt is monotonic, so it never changes the order inside a scenario. (Its pooled out-of-fold AUC,
0.716, differs from the raw 0.719 only because each fold has its own slope; pairs of different riders can swap.)
The recalibrator for the test run (fitted on the whole validation split) is stored in
`ai_lab/results/validation_analysis.json`, separate from the raw model.

## 5. Checks

**Control (education):** log-likelihood ratios -0.020 (no match) and +0.053 (match), inside the protocol limit of
0.1. Mean absolute contribution per scenario 0.0115 [0.0104, 0.0128] log-odds. It still changes the order of
candidates in 12% of scenarios: only where two candidates were already almost tied. Approximately zero, as intended.

**Missing information (Naive Bayes only):** for all 7 variables, setting the value to missing gives exactly the same
log-odds as the model without that variable (300 pairs each). Riders who hide interests get probabilities closer to
the prior (mean distance 0.121 vs 0.155) and the ranking is less sharp for them (NDCG@3 0.811 vs 0.842; AUC 0.66 vs
0.73): less evidence, less separation, but no penalty. Logistic regression treats "missing" as its own level and is
not covered by this property.

**Interaction (both talkative, Jaccard at least 0.4):** only **11 validation pairs**, all good. Log loss there:
Naive Bayes 0.170, logistic regression 0.148, **logistic regression with interaction 0.101** (mean predicted 0.85,
0.87, 0.91). The logistic model with the interaction wins in this subgroup, as the simulator's design predicts, but
11 pairs are far too few to conclude anything.

## 6. Error analysis

| Group | pairs | mean predicted | observed | AUC |
|---|---:|---:|---:|---:|
| off-peak | 610 | 0.676 | 0.679 | 0.673 |
| peak | 1,307 | 0.592 | 0.595 | 0.728 |
| interests shown | 1,519 | 0.618 | 0.628 | 0.733 |
| interests hidden | 398 | 0.625 | 0.598 | 0.663 |
| 3-4 candidates | 412 | 0.637 | 0.648 | 0.729 |
| 5-6 candidates | 365 | 0.626 | 0.603 | 0.781 |
| 7-12 candidates | 1,140 | 0.610 | 0.618 | 0.694 |
| detour 0-2 min | 308 | 0.767 | 0.799 | 0.670 |
| detour 2-5 min | 443 | 0.676 | 0.668 | 0.705 |
| detour 5-10 min | 1,166 | 0.558 | 0.557 | 0.697 |
| gap 0-5 min | 674 | 0.695 | 0.705 | 0.722 |
| gap 5-10 min | 621 | 0.620 | 0.615 | 0.665 |
| gap 10-15 min | 622 | 0.536 | 0.539 | 0.735 |
| rider female | 1,004 | 0.607 | 0.610 | 0.721 |
| rider male | 913 | 0.632 | 0.635 | 0.715 |
| driver female | 965 | 0.615 | 0.613 | 0.714 |
| driver male | 952 | 0.623 | 0.630 | 0.722 |

Gender is used only in this table. The groups are close in AUC and calibration. Riders who hide interests are
slightly over-predicted (0.625 vs 0.598). The 10 most confident mistakes each way (in the JSON, team only) are
explained by the hidden parts: confident false-high pairs have a negative rider effect or negative noise (for
example rider effect -0.97, or noise -1.34); confident false-low pairs have large positive noise (up to +2.19), often
with a talkative-quiet pair and no shared interests, which the model rightly scores low.

## 7. Scenarios that cannot tell methods apart

Of 310 scenarios, 10 have no good candidate and 53 only good candidates: **63 (20%) cannot tell any two methods
apart** on binary metrics. On the 247 informative scenarios only:

| Method | NDCG@3, all scored | NDCG@3, informative only |
|---|---:|---:|
| Naive Bayes | 0.836 | 0.800 |
| Logistic regression with interaction | 0.836 | 0.801 |
| Logistic regression | 0.832 | 0.795 |
| Weighted engine (adapted) | 0.822 | 0.784 |
| Route and time | 0.766 | 0.715 |
| Nearest driver | 0.720 | 0.659 |
| Random | 0.712 | 0.650 |

The order of the methods is the same; the differences are a little larger on informative scenarios.

## 8. Open threats

- Simulated data and circularity (`DATA_GENERATING_MODEL.md`).
- Validation has short candidate lists (median 5) against training (median 10).
- The interaction subgroup is tiny; the test split will not be much larger.
- The weighted engine here is an adaptation to model units, not the original engine.
- Alpha barely matters (log losses equal to 4 decimals), so its choice is not informative.
