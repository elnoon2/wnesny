# Walkthrough for the oral exam: the Naive Bayes model (step D)

Read with the code open. The model is described in `NAIVE_BAYES.md`, the numbers in `VALIDATION_RESULTS.md`, the
rules in `EVALUATION_PROTOCOL.md` (version 1.1).

## 1. The modules

| Module | Purpose | Key functions |
|---|---|---|
| `app/ai/naive_bayes.py` | the app-side scorer, standard library only | `load_params`, `check_params`, `fnv1a_64`, `bin_of`, `contribution`, `predict`, `sigmoid`, `match_percentage` |
| `app/ai/nb_explanations.py` | the sentence templates (one file, for review) | `TEMPLATES`, `bin_class`, `phrase` |
| `ai_lab/model_config.py` | every model and evaluation setting, quoting the protocol | constants |
| `ai_lab/naive_bayes.py` | training by hand: bins, Laplace tables, mutual information, the parameter file | `fit_spec`, `likelihood_table`, `train`, `mutual_information`, `select_primary`, `score_frame` |
| `ai_lab/metrics.py` | AUC, log loss, Brier, accuracy, reliability, ECE, NDCG@3, MRR, precision@3, bootstrap | one small function each |
| `ai_lab/baselines.py` | random, nearest driver, route and time, the weighted engine adapted, logistic regression | `*_scores`, `engine_score`, `fit_logistic` |
| `ai_lab/calibration.py` | Platt scaling by Newton's method, rider-grouped folds | `fit_platt`, `rider_folds`, `cross_validated_platt` |
| `ai_lab/experiment.py` | train on train, tune alpha, evaluate every method on validation | `run` |
| `ai_lab/analysis_validation.py` | control, missing information, interaction, calibration, errors | `run` |

## 2. Design decisions and rejected alternatives

| Decision | Rejected alternative | Why |
|---|---|---|
| Naive Bayes written by hand | scikit-learn's `CategoricalNB` | every line must be explainable; the learning core is 76 lines with its docstrings (about 50 of code) |
| One variable per concept (protocol v1.1) | all 10 columns | correlated evidence would be counted twice; the naive-full diagnostic shows the cost (slope 0.62) |
| Bins from quantiles of the training split | equal-width bins, or bins from all data | equal-frequency bins have enough rows each; using validation would leak |
| Laplace smoothing | no smoothing | a bin with 0 training rows would give log(0) |
| Log space | multiply probabilities | many small numbers underflow to 0 |
| Skip missing evidence | fill with 0 or the mean | 0 is a false statement; skipping is exactly the model without the variable |
| One scoring function (the app's) used by training too | a second, vectorised scorer | two implementations can disagree; now they cannot |
| FNV-1a checksum written by hand | `hashlib` | the existing import rule for `app/ai/` allows no `hashlib`; FNV-1a is a few lines |
| Ties broken by ride id | random tie-breaking | results must repeat exactly |
| Bootstrap over riders | over rows | rows of one rider are not independent |
| Platt evaluated with rider-grouped folds | fit and evaluate on the same rows | in-sample numbers flatter the recalibration |

## 3. Likely viva questions

1. **Why Naive Bayes?** A course technique; training is counting; every prediction splits into one readable
   contribution per variable; missing evidence is handled exactly; it works with little data.
2. **What does "naive" mean?** It assumes the evidence variables are independent once we know whether the trip was
   good. So the joint likelihood is a product, and the log-odds is a sum.
3. **Why log space?** Multiplying many probabilities below 1 underflows to 0 in floating point; adding their logs
   never does (a test uses 400 variables where the plain product is 0).
4. **What does Laplace smoothing do?** It adds alpha to every count, so no bin has probability 0 and no log is
   infinite. Alpha was tried at 0.5, 1 and 2 on validation; it made no real difference.
5. **Why bins?** Naive Bayes with categories is simple to count and explain. The edges come from the training split
   only, by a fixed rule written in the protocol.
6. **Why is missing evidence skipped?** Hiding interests is a privacy choice. Skipping the variable equals the model
   without it, exactly; filling in 0 would claim "no shared interests".
7. **What does the percentage mean?** The model's expected probability of a good trip (rating 4 or 5). Nothing about
   the people themselves.
8. **Why is the test split closed?** So the final comparison is made once, with rules fixed before seeing it. The
   loader refuses without `final=True` and logs every opening; this step never opened it.
9. **Why may logistic regression beat it?** It does not assume independence and can learn an interaction. On
   validation it ties with Naive Bayes overall and wins in the small talkative-and-shared-interests subgroup.
10. **What does the control variable show?** Education has no true effect. The model gives it about zero weight
    (log ratios -0.02 and +0.05), so it does not invent effects.
11. **Is the model over- or under-confident?** With one variable per concept it is well calibrated (Platt slope
    1.02). With all 10 columns it is over-confident (slope 0.62), because correlated evidence is counted twice.
12. **Why is the data simulated?** There is no real compatibility data, and real ratings with interests and gender
    are personal data. We know the truth of the simulation, so we can check the model; the price is circularity.
13. **Why did `peak_flag` change no ranking metric?** All candidates of one rider have about the same pickup time,
    so peak is the same for all of them: it moves every probability, never the order.
14. **Why the hand-written checksum?** To refuse a damaged or hand-edited parameter file; FNV-1a is short enough to
    explain and needs no extra module in the app.

## 4. What you must read and run yourself

**Read:** `app/ai/naive_bayes.py` (all), `ai_lab/naive_bayes.py` (the learning core between the rulers),
`ai_lab/metrics.py` (`auc`, `ndcg_at_3`, `scenario_metrics`), `docs/ai/NAIVE_BAYES.md` section 4.

**Run:**

```powershell
venv-analysis\Scripts\python -m ai_lab.experiment --date 2026-11-28
```

```powershell
venv-analysis\Scripts\python -m ai_lab.analysis_validation
```

```powershell
venv-analysis\Scripts\python -m pytest tests\test_ai_nb_app.py tests\test_ai_nb_lab.py -v
```

**Then do** `docs/ai/NB_REWRITE_EXERCISE.md`, and recompute the worked example of `NAIVE_BAYES.md` section 4 with a
calculator.
