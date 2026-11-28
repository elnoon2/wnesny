# Final results (FINAL RESULT on the test split)

Protocol version 1.2; 271 rider scenarios, 1636 pairs.

## H1: SUPPORTED

- direction positive: yes
- holm p below 0 05: yes
- difference at least 0 03: yes
- interval excludes 0: yes

## Pre-registered comparisons (Holm over 9)

| Comparison | Metric | Mean difference [95% CI] | p (Holm) | r | Significant |
|---|---|---|---|---|---|
| naive_bayes vs route_and_time | ndcg3 | +0.120 [+0.090, +0.152] | 0.0000 | +0.58 | yes |
| naive_bayes vs weighted_engine_adapted | ndcg3 | +0.048 [+0.024, +0.071] | 0.0001 | +0.37 | yes |
| naive_bayes vs nearest_driver | ndcg3 | +0.134 [+0.098, +0.174] | 0.0000 | +0.49 | yes |
| naive_bayes vs random | ndcg3 | +0.155 [+0.119, +0.193] | 0.0000 | +0.56 | yes |
| naive_bayes vs route_and_time | mrr | +0.100 [+0.065, +0.137] | 0.0000 | +0.56 | yes |
| naive_bayes vs route_and_time | precision3 | +0.080 [+0.057, +0.105] | 0.0000 | +0.59 | yes |
| naive_bayes vs route_and_time | ndcg3_graded | +0.064 [+0.049, +0.082] | 0.0000 | +0.48 | yes |
| naive_bayes vs logistic_regression | ndcg3 | +0.005 [-0.001, +0.011] | 0.1225 | +0.51 | no |
| naive_bayes vs logistic_regression_interaction | ndcg3 | +0.008 [+0.001, +0.015] | 0.0427 | +0.53 | yes |
