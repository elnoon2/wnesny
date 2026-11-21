# Evaluation of the Wnesny matching engine

This folder tests whether the matching engine (`app/services/matching_service.py`) ranks rides better than simple
alternatives. It uses **synthetic data only**. It never touches the app's database, never uses the network, and the
Flask app never imports anything from here.

## Install (separate environment)

The analysis packages (NumPy, pandas, SciPy, statsmodels, Matplotlib) are **not** app dependencies. Install them in
their own virtual environment, together with the app's requirements:

```powershell
python -m venv venv-analysis
venv-analysis\Scripts\python -m pip install -r requirements.txt -r evaluation/requirements-analysis.txt
```

## Run

From the project root:

```powershell
venv-analysis\Scripts\python -m evaluation.run_evaluation --quick
venv-analysis\Scripts\python -m evaluation.run_evaluation
```

| Option      | Effect                                                                              |
|-------------|-------------------------------------------------------------------------------------|
| `--quick`   | Small sizes from `config.json` ("quick"). Finishes in a few seconds.                |
| `--out DIR` | Write the results somewhere else (default `evaluation/results/`).                   |
| `--no-copy` | Don't copy `summary.json` and the charts to `app/static/evaluation/`.               |

The **seed** and every size live in `evaluation/config.json`. The same seed always gives the same data and the same
numbers, and the seed is recorded in `summary.json`.

## How it works

1. **Synthetic data** (`synthetic.py`):
   - **Users:** each belongs to one of K hidden interest communities. They mostly pick interests from their
     community's pool, plus random interests from a global pool (the noise rate). Conversation preference, home area
     and education are random. About 40% of users hide their education or leave it empty.
   - **Rides:** each drives along a straight "corridor" across a synthetic Cairo, in one direction, with a route of 6
     points and a departure time.
   - **Scenarios:** each has one passenger, a preferred time and pickup/drop-off points near a corridor. The 10–12
     candidate rides are rides the engine has to rank (same corridor and direction, or other rides in the time
     window), plus some built to fail the hard filters: up to 2 going the wrong direction and 1 outside the time
     window.
2. **Ground truth comes from the hidden variables, never from the engine's score** (`true_grade`):
   - **3:** same community, usable route and good time.
   - **2:** usable route and good time, different community.
   - **1:** same community, but the route or time is weak.
   - **0:** otherwise.

   A route is "usable" when the ride is on the passenger's corridor, goes the same way, covers the trip, and both
   points are within 800 m of the corridor. "Good time" means within 45 minutes. Each label is then replaced by a
   random other grade with probability 0.1 (label noise), to mimic people disagreeing.
3. **Methods** (`methods.py`): all rank the same candidates after the engine's own hard filters
   (`passes_hard_filters`):
   - random
   - **baseline:** route and time only, like a classic ride-sharing search
   - the **Wnesny engine** with its default weights
   - four **ablations**, each with one factor removed
   - **equal weights**

   Scores come from the engine's pure functions (`factor_scores`, `combine`, `route_score`, `ranking_key`). The
   scoring is not re-implemented here.
4. **Metrics** (`metrics.py`): precision@3, recall@3, MRR, NDCG@5, and the rank of the best ride, all per scenario. A
   ride is relevant when its grade is at least 2. Scenarios with no relevant candidate left after filtering are
   skipped, because NDCG and recall are undefined for them. The number used is reported.
5. **Statistics** (`stats.py`):
   - paired **Wilcoxon** signed-rank tests of engine vs baseline and engine vs random, on NDCG@5 and MRR
   - **Holm** correction across the tests (statsmodels)
   - rank-biserial effect size and median difference
   - seeded **bootstrap** 95% confidence intervals (2,000 resamples) for every mean
6. **Sensitivity** (`sensitivity.py`):
   - an interests-weight sweep from 0.05 to 0.85
   - 200 random Dirichlet weight vectors, and where the default weights rank among them
   - stability: Kendall tau and top-3 overlap when each weight changes by ±20%
   - missing data: 0–60% of users hide interests and education
   - the route/time split from 0 to 1

## Outputs (`evaluation/results/`)

| File                                         | Meaning                                                                |
|----------------------------------------------|------------------------------------------------------------------------|
| `summary.json`                               | Every number, plus the seed, parameters and a timestamp. Read by the Results Dashboard (`/matching-demo`). |
| `per_scenario_metrics.csv`                   | One row per scenario and method.                                       |
| `sensitivity_*.csv`                          | The tables behind each sensitivity analysis.                           |
| `method_comparison.png`                      | Means with 95% confidence intervals per method.                        |
| `interests_sweep.png`, `weight_vectors.png`, `missing_data.png`, `route_time_split.png` | The sensitivity charts. |
| `survey_scenarios.csv`                       | 15 anonymous examples for a small real-user survey (see `SURVEY.md`).  |

`summary.json` and the PNGs are also copied to `app/static/evaluation/`, so the app can show them without installing
any analysis package.

## Limitations (please read)

- **The ground truth is synthetic.** It is generated from assumptions: compatibility follows hidden interest
  communities, and a ride is good when route and time fit. If real compatibility works differently, these results
  don't carry over.
- **The setup favours some signals by construction.** Interests are drawn from the same hidden communities that
  define the truth, so the interest factor *can* find that signal. Route and time define grades 2 and 3, so the
  route factor matters a lot here. Our default weights were chosen by design, not fitted to this data. The
  sensitivity analysis shows how the results depend on them.
- **Label noise is random and uniform.** Real disagreement between people is not.
- **Distances are straight-line**, along simple straight routes. There are no real roads, traffic or detours in time.
- **Results are supporting evidence only.** They help compare variants and catch regressions. They do not show that
  real riders will prefer the recommendations. **Real-user feedback is needed**: start with the survey in
  `SURVEY.md`.
- The match score is a **recommendation score**, not a safety or trust rating.
