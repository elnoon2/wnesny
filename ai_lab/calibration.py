"""Platt recalibration, protocol v1.1 section 4: p = sigmoid(a * log_odds + b), two parameters, fitted by hand.

Why Platt: Naive Bayes counts correlated evidence as if it were independent, so its log-odds are often too large in
size (over-confident). Platt learns a slope a (a < 1 shrinks the log-odds) and a shift b. It is monotonic, so it never
changes the order of candidates inside a scenario: only the probabilities change, never the ranking.

Evaluation is out of sample: 5 folds grouped by rider (a rider never in two folds), fit on 4, predict the 5th.
"""

import numpy as np
import pandas as pd

from ai_lab import model_config as mc


def fit_platt(log_odds: np.ndarray, y: np.ndarray, iterations: int = 50) -> tuple[float, float]:
    """Maximum likelihood for (a, b) by Newton's method on two parameters (start a = 1, b = 0: no change).

    gradient = X^T (y - p), Hessian = -X^T diag(p (1 - p)) X with X = [log_odds, 1]; a tiny ridge (1e-9) keeps the
    2 x 2 system solvable."""
    x = np.column_stack([np.asarray(log_odds, dtype=float), np.ones(len(log_odds))])
    y = np.asarray(y, dtype=float)
    theta = np.array([1.0, 0.0])
    for _ in range(iterations):
        p = 1 / (1 + np.exp(-(x @ theta)))
        gradient = x.T @ (y - p)
        hessian = x.T @ (x * (p * (1 - p))[:, None]) + 1e-9 * np.eye(2)
        step = np.linalg.solve(hessian, gradient)
        theta = theta + step
        if np.max(np.abs(step)) < 1e-10:
            break
    return float(theta[0]), float(theta[1])


def apply_platt(log_odds: np.ndarray, a: float, b: float) -> np.ndarray:
    return 1 / (1 + np.exp(-(a * np.asarray(log_odds, dtype=float) + b)))


def rider_folds(riders: pd.Series, folds: int = mc.CV_FOLDS, seed: int = mc.SEED) -> pd.Series:
    """Fold number per row: the sorted unique riders are shuffled with the seed and dealt round-robin to the folds,
    so every row of one rider is in the same fold."""
    unique = np.array(sorted(riders.unique()))
    shuffled = unique[np.random.default_rng(seed).permutation(len(unique))]
    fold_of = {rider: i % folds for i, rider in enumerate(shuffled)}
    return riders.map(fold_of)


def cross_validated_platt(log_odds: pd.Series, y: pd.Series, riders: pd.Series) -> tuple[pd.Series, list]:
    """Out-of-fold recalibrated probabilities, and the (a, b) of every fold."""
    folds = rider_folds(riders)
    out = pd.Series(np.nan, index=log_odds.index)
    fitted = []
    for fold in range(mc.CV_FOLDS):
        held = folds == fold
        a, b = fit_platt(log_odds[~held].to_numpy(), y[~held].to_numpy())
        out[held] = apply_platt(log_odds[held].to_numpy(), a, b)
        fitted.append({"fold": fold, "a": a, "b": b, "n_held_out": int(held.sum())})
    return out, fitted
