"""Every metric of the protocol, written by hand (sections 3, 4 and 7). No scikit-learn.

Ranking rule used everywhere: candidates are sorted by score, highest first; equal scores are ordered by ride_id
(ascending). It is fixed and deterministic, never random.
"""

import math

import numpy as np
import pandas as pd

EPS = 1e-15   # probabilities are clipped to [EPS, 1 - EPS] in the log loss, so log(0) never happens


# ---- Classifier metrics (section 4) -----------------------------------------------------------------------------


def auc(y: np.ndarray, p: np.ndarray) -> float:
    """Rank-sum (Mann-Whitney) AUC: the chance that a random good pair scores above a random bad pair; ties count
    half, through average ranks. AUC = (sum of the ranks of the good pairs - n1(n1+1)/2) / (n1 * n0)."""
    y, p = np.asarray(y), np.asarray(p, dtype=float)
    ranks = pd.Series(p).rank(method="average").to_numpy()
    n1 = int(y.sum())
    n0 = len(y) - n1
    return float((ranks[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def log_loss(y: np.ndarray, p: np.ndarray) -> float:
    """Mean of -[y log p + (1 - y) log(1 - p)]."""
    p = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    y = np.asarray(y)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(y: np.ndarray, p: np.ndarray) -> float:
    """Mean of (p - y)^2: 0 is perfect; always saying 0.5 gives 0.25."""
    return float(np.mean((np.asarray(p, dtype=float) - np.asarray(y)) ** 2))


def accuracy(y: np.ndarray, p: np.ndarray, threshold: float = 0.5) -> float:
    """Share of pairs where (p >= threshold) equals y."""
    return float(np.mean((np.asarray(p) >= threshold).astype(int) == np.asarray(y)))


def reliability_table(y: np.ndarray, p: np.ndarray, bins: int = 10) -> pd.DataFrame:
    """Equal-frequency bins: sort by p (ties by original position, a stable sort), cut into `bins` nearly equal
    groups. For each: size, mean predicted, observed share of good."""
    order = np.argsort(np.asarray(p, dtype=float), kind="stable")
    rows = []
    for number, part in enumerate(np.array_split(order, bins)):
        rows.append({"bin": number + 1, "n": len(part), "mean_predicted": float(np.mean(np.asarray(p)[part])),
                     "observed": float(np.mean(np.asarray(y)[part]))})
    return pd.DataFrame(rows)


def expected_calibration_error(table: pd.DataFrame) -> float:
    """ECE = sum over bins of (bin size / n) * |observed - mean predicted|."""
    weights = table["n"] / table["n"].sum()
    return float((weights * (table["observed"] - table["mean_predicted"]).abs()).sum())


def classifier_metrics(y: np.ndarray, p: np.ndarray) -> dict:
    table = reliability_table(y, p)
    return {"auc": auc(y, p), "log_loss": log_loss(y, p), "brier": brier(y, p), "accuracy": accuracy(y, p),
            "ece": expected_calibration_error(table), "n": int(len(y))}


# ---- Ranking metrics (section 3) --------------------------------------------------------------------------------


def ranked(scenario: pd.DataFrame, score: str) -> pd.DataFrame:
    """The scenario's candidates in ranking order: score descending, ties by ride_id ascending."""
    return scenario.sort_values([score, "ride_id"], ascending=[False, True], kind="mergesort")


def dcg_at_3(gains: np.ndarray) -> float:
    """sum over the top 3 positions i = 1, 2, 3 of gain_i / log2(i + 1)."""
    top = np.asarray(gains[:3], dtype=float)
    return float(np.sum(top / np.log2(np.arange(2, len(top) + 2))))


def ndcg_at_3(gains_in_ranked_order: np.ndarray) -> float:
    """DCG@3 / ideal DCG@3; NaN when the ideal is 0 (no gain at all: the scenario cannot be scored)."""
    ideal = dcg_at_3(np.sort(np.asarray(gains_in_ranked_order))[::-1])
    return math.nan if ideal == 0 else dcg_at_3(gains_in_ranked_order) / ideal


def reciprocal_rank(good_in_ranked_order: np.ndarray) -> float:
    """1 / position of the first good candidate; NaN when there is none."""
    hits = np.flatnonzero(np.asarray(good_in_ranked_order) == 1)
    return math.nan if len(hits) == 0 else 1.0 / (hits[0] + 1)


def precision_at_3(good_in_ranked_order: np.ndarray) -> float:
    """Good candidates in the top 3 / min(3, number of candidates); NaN when the scenario has no good candidate."""
    good = np.asarray(good_in_ranked_order)
    if good.sum() == 0:
        return math.nan
    return float(good[:3].sum() / min(3, len(good)))


def scenario_metrics(scenario: pd.DataFrame, score: str) -> dict:
    """All ranking metrics of one scenario. Binary metrics are NaN without any good candidate (left out, section 3);
    graded NDCG uses rating - 1 and is NaN only if every candidate has rating 1."""
    order = ranked(scenario, score)
    good = order["good"].to_numpy()
    return {"ndcg3": math.nan if good.sum() == 0 else ndcg_at_3(good), "mrr": reciprocal_rank(good),
            "precision3": precision_at_3(good), "ndcg3_graded": ndcg_at_3(order["rating"].to_numpy() - 1)}


def per_scenario(rows: pd.DataFrame, score: str) -> pd.DataFrame:
    """One row per scenario (indexed by scenario_id, sorted) with every ranking metric."""
    records = {sid: scenario_metrics(part, score) for sid, part in rows.groupby("scenario_id", sort=True)}
    return pd.DataFrame.from_dict(records, orient="index")


# ---- Bootstrap over riders (section 7) --------------------------------------------------------------------------


def bootstrap_indices(n_scenarios: int, resamples: int, seed: int) -> np.ndarray:
    """resamples x n_scenarios indices drawn with replacement. Scenarios are riders (one request each), so this
    resamples riders (clusters), never single rows. Same seed, same indices."""
    return np.random.default_rng(seed).integers(0, n_scenarios, size=(resamples, n_scenarios))


def bootstrap_mean_ci(values: np.ndarray, indices: np.ndarray) -> tuple[float, float, float]:
    """(mean, 2.5th percentile, 97.5th percentile) of the mean over resampled scenarios; NaN values (scenarios that
    cannot be scored) are ignored inside each resample."""
    values = np.asarray(values, dtype=float)
    means = np.nanmean(values[indices], axis=1)
    return float(np.nanmean(values)), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))
