# Exercise: write the Naive Bayes core by hand

Goal: write the heart of training and scoring yourself, on paper first, then in one small Python file, **without
any tool**. Then let the test check you. Time: about one hour.

## The four functions

```python
def laplace(count: int, class_total: int, alpha: float, levels: int) -> float:
    """P(bin | class) with Laplace smoothing."""

def train_table(values: list, goods: list, levels: list, alpha: float) -> tuple[dict, dict]:
    """(P(level | good), P(level | not good)) for every level. A value None is missing and is not counted."""

def log_odds(prior_good: float, likelihoods: list) -> float:
    """likelihoods holds (P(bin | good), P(bin | not good)) for every variable, or None when it is missing."""

def probability(log_odds: float) -> float:
    """The sigmoid."""
```

## The formulas

- Laplace: `(count + alpha) / (class_total + alpha * levels)`. `class_total` counts only rows of that class where the
  value is present.
- Prior log-odds: `log(prior / (1 - prior))`.
- Log-odds: prior log-odds plus, for every piece of evidence that is NOT None, `log(p_good / p_not_good)`.
  None adds nothing.
- Probability: `1 / (1 + exp(-log_odds))`.

## Three cases to compute by hand first

1. **Laplace.** 4 good rows with the value present, 3 of them "same"; 2 levels; alpha 1.
   `(3 + 1) / (4 + 2) = 0.667`. A level with count 0: `(0 + 1) / 6 = 0.167`, never 0.
2. **All evidence.** Prior 0.4; likelihoods (0.7, 0.3), (0.9, 0.4), (0.8, 0.5).
   Good: `0.4 x 0.7 x 0.9 x 0.8 = 0.2016`. Not good: `0.6 x 0.3 x 0.4 x 0.5 = 0.036`.
   `0.2016 / (0.2016 + 0.036) = 0.848`. In log-odds: `log(0.2016 / 0.036) = 1.723`.
3. **Missing time.** Same, but the last piece is None.
   Good: `0.4 x 0.7 x 0.9 = 0.252`. Not good: `0.6 x 0.3 x 0.4 = 0.072`. `0.252 / 0.324 = 0.778`.

Check: in case 3 you did not use 0, 0.5 or any "default" for the time. You left it out.

## Run the check

Save your file anywhere (for example `C:\Users\you\my_nb.py`), then:

```powershell
$env:NB_EXERCISE_FILE = "C:\Users\you\my_nb.py"
```

```powershell
venv\Scripts\python -m pytest tests\exercises\test_nb_exercise.py -v
```

Without the variable the test is skipped, so it never disturbs the normal test run.

## Then compare

Open `ai_lab/naive_bayes.py` (`likelihood_table`) and `app/ai/naive_bayes.py` (`contributions_for`, `predict`,
`sigmoid`) and find each of your four functions in them. Explain to a teammate why `sigmoid` there has two branches.
