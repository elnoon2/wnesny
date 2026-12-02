"""M3 statistical analysis of the simulated matching data, on the TRAIN split only.

    venv-analysis\\Scripts\\python -m ai_lab.stats_analysis          # re-run notebooks/m3_statistical_analysis.ipynb

The notebook calls these functions and explains each result. Every function takes a DataFrame and returns plain
numbers or a small DataFrame, so the tests (tests/test_stats_analysis.py) can check them on tiny made-up data.

Why the TRAIN split only: the test split was opened once for the frozen final run (docs/ai/FINAL_RESULTS.md) and must
not be used again; the validation split was used for model choices. A descriptive analysis of the training data
changes neither.

Independence: one rider has several candidate rides, so rows (pairs) are NOT independent. Tests that need independent
observations use ONE value per rider (riders are independent by construction); row-level tests say so where they
are used.
"""

import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

DATA_FILE = Path(__file__).resolve().parent / "data" / "pairs.csv"
NOTEBOOK = Path(__file__).resolve().parent.parent / "notebooks" / "m3_statistical_analysis.ipynb"
ALPHA = 0.05

NUMERIC = ["detour_min", "ride_distance_km", "arrival_gap_min", "arrival_gap_abs_min", "shared_interest_count",
           "jaccard", "driver_to_pickup_min", "hour_of_day"]


# ---- data -----------------------------------------------------------------------------------------


def load_train(path: Path = DATA_FILE) -> pd.DataFrame:
    """The TRAIN rows of pairs.csv. Refuses a file without a split column, so the test rows can never slip in."""
    pairs = pd.read_csv(path)
    if "split" not in pairs.columns:
        raise ValueError("pairs.csv has no split column: refusing to analyse it.")
    train = pairs[pairs["split"] == "train"].reset_index(drop=True)
    if train.empty:
        raise ValueError("No training rows found.")
    return train


def describe(df: pd.DataFrame, columns=NUMERIC) -> pd.DataFrame:
    """Count, missing share, mean, sd, quartiles, skewness for each numeric column (missing values left out)."""
    rows = []
    for name in columns:
        values = df[name].dropna()
        rows.append({"variable": name, "n": int(values.size), "missing_share": round(float(df[name].isna().mean()), 3),
                     "mean": values.mean(), "sd": values.std(ddof=1), "min": values.min(), "q1": values.quantile(0.25),
                     "median": values.median(), "q3": values.quantile(0.75), "max": values.max(),
                     "skew": stats.skew(values)})
    return pd.DataFrame(rows).set_index("variable").round(3)


# ---- confidence intervals -------------------------------------------------------------------------


def wilson_interval(successes: int, n: int, confidence: float = 0.95) -> tuple[float, float]:
    """Wilson score interval for a proportion (better than the normal one near 0 or 1)."""
    if n <= 0:
        raise ValueError("n must be positive.")
    z = stats.norm.ppf(1 - (1 - confidence) / 2)
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centre - half, centre + half


def mean_interval(values, confidence: float = 0.95) -> tuple[float, float, float]:
    """(mean, low, high): the t interval for a mean."""
    values = np.asarray(values, dtype=float)
    n = values.size
    mean = values.mean()
    half = stats.t.ppf(1 - (1 - confidence) / 2, n - 1) * values.std(ddof=1) / math.sqrt(n)
    return mean, mean - half, mean + half


def proportion_difference_interval(x1: int, n1: int, x2: int, n2: int, confidence: float = 0.95):
    """(difference p1 - p2, low, high): the Wald interval for a difference of two independent proportions."""
    p1, p2 = x1 / n1, x2 / n2
    z = stats.norm.ppf(1 - (1 - confidence) / 2)
    half = z * math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    return p1 - p2, p1 - p2 - half, p1 - p2 + half


def rider_good_rate_interval(df: pd.DataFrame, confidence: float = 0.95) -> dict:
    """The share of good pairs, with a Wilson interval (rows) AND a t interval over rider means (riders are the
    independent units). If the two agree, the clustering does not change the conclusion."""
    good = int(df["good"].sum())
    low, high = wilson_interval(good, len(df), confidence)
    per_rider = df.groupby("rider_id")["good"].mean()
    mean, r_low, r_high = mean_interval(per_rider, confidence)
    return {"pairs": len(df), "good": good, "share": good / len(df), "wilson_low": low, "wilson_high": high,
            "riders": int(per_rider.size), "rider_mean": mean, "rider_low": r_low, "rider_high": r_high}


# ---- probability modelling ------------------------------------------------------------------------


def fit_distance_models(distances) -> pd.DataFrame:
    """Fit lognormal, gamma, Weibull (location 0) and normal by maximum likelihood; AIC and the KS statistic for each.
    The KS p-value is approximate because the parameters are estimated from the same data."""
    x = np.asarray(distances, dtype=float)
    rows = []
    for name, dist, fixed_zero in (("lognormal", stats.lognorm, True), ("gamma", stats.gamma, True),
                                   ("weibull", stats.weibull_min, True), ("normal", stats.norm, False)):
        params = dist.fit(x, floc=0) if fixed_zero else dist.fit(x)
        k = len(params) - (1 if fixed_zero else 0)
        loglik = float(np.sum(dist.logpdf(x, *params)))
        ks = stats.kstest(x, dist.cdf, args=params)
        rows.append({"model": name, "params": tuple(round(float(p), 4) for p in params), "aic": 2 * k - 2 * loglik,
                     "ks_stat": float(ks.statistic), "ks_p": float(ks.pvalue)})
    return pd.DataFrame(rows).sort_values("aic").set_index("model")


def lognormal_tail(distances, threshold_km: float) -> dict:
    """P(distance > threshold) from the fitted lognormal against the observed share."""
    x = np.asarray(distances, dtype=float)
    shape, loc, scale = stats.lognorm.fit(x, floc=0)
    return {"threshold_km": threshold_km, "model": float(stats.lognorm.sf(threshold_km, shape, loc, scale)),
            "observed": float(np.mean(x > threshold_km)), "mu": math.log(scale), "sigma": shape}


def binomial_good_count_fit(df: pd.DataFrame, candidates: int) -> dict:
    """For riders with exactly `candidates` candidate rides: is the number of good candidates Binomial(n, p)?
    p is the pooled good share of those riders (1 parameter estimated). Chi-square goodness of fit, with the
    tail bins merged until every expected count is at least 5; also the dispersion ratio (observed variance /
    binomial variance; about 1 means binomial, above 1 means riders differ more than a binomial allows)."""
    sizes = df.groupby("rider_id").size()
    riders = sizes[sizes == candidates].index
    counts = df[df["rider_id"].isin(riders)].groupby("rider_id")["good"].sum()
    n_riders = int(counts.size)
    if n_riders == 0:
        raise ValueError(f"No rider has exactly {candidates} candidates.")
    p = counts.sum() / (n_riders * candidates)
    observed = np.bincount(counts.astype(int), minlength=candidates + 1).astype(float)
    expected = stats.binom.pmf(np.arange(candidates + 1), candidates, p) * n_riders
    obs_bins, exp_bins = _merge_small(observed, expected)
    chi2 = float(np.sum((obs_bins - exp_bins) ** 2 / exp_bins))
    dof = len(obs_bins) - 1 - 1                      # bins - 1 - one estimated parameter
    return {"candidates": candidates, "riders": n_riders, "p": float(p),
            "observed": observed.astype(int).tolist(), "expected": [round(float(e), 1) for e in expected],
            "chi2": chi2, "dof": dof, "p_value": float(stats.chi2.sf(chi2, dof)) if dof > 0 else float("nan"),
            "dispersion": float(counts.var(ddof=1) / (candidates * p * (1 - p)))}


def _merge_small(observed: np.ndarray, expected: np.ndarray, minimum: float = 5.0):
    """Merge neighbouring bins from both tails until every expected count is at least `minimum`."""
    obs, exp = list(observed), list(expected)
    while len(exp) > 2 and exp[0] < minimum:
        first_exp, first_obs = exp.pop(0), obs.pop(0)   # pop first: an index read before the pop would be stale
        exp[0] += first_exp
        obs[0] += first_obs
    while len(exp) > 2 and exp[-1] < minimum:
        last_exp, last_obs = exp.pop(), obs.pop()
        exp[-1] += last_exp
        obs[-1] += last_obs
    return np.array(obs), np.array(exp)


def random_top3_has_good(p_good: float, k: int = 3) -> float:
    """Under the binomial model (independent candidates), the chance that k random candidates include a good one."""
    return 1 - (1 - p_good) ** k


def observed_random_top3_has_good(df: pd.DataFrame, k: int = 3) -> float:
    """The same chance computed exactly from the data: for each rider with at least k candidates, g of them good,
    a random top k misses every good one with the hypergeometric probability C(n-g, k) / C(n, k); averaged over
    riders. No independence assumption."""
    per_rider = df.groupby("rider_id")["good"].agg(["size", "sum"])
    per_rider = per_rider[per_rider["size"] >= k]
    miss = [math.comb(int(n - g), k) / math.comb(int(n), k) for n, g in zip(per_rider["size"], per_rider["sum"])]
    return float(1 - np.mean(miss))


# ---- hypothesis tests ------------------------------------------------------------------------------


def rider_detour_differences(df: pd.DataFrame) -> pd.Series:
    """Per rider with both kinds of candidates: mean detour of the good ones minus mean detour of the others."""
    means = df.groupby(["rider_id", "good"])["detour_min"].mean().unstack().dropna()
    return (means[1] - means[0]).rename("detour_difference")


def paired_tests(differences) -> dict:
    """The paired t-test (parametric) and the Wilcoxon signed-rank test (non-parametric) on the same per-rider
    differences, with the checks their assumptions need: Shapiro-Wilk and skewness for normality, skewness for the
    Wilcoxon symmetry assumption, Cohen's d_z as the effect size and the 95% t interval of the mean difference."""
    d = np.asarray(differences, dtype=float)
    t = stats.ttest_1samp(d, 0.0)
    w = stats.wilcoxon(d)
    mean, low, high = mean_interval(d)
    shapiro = stats.shapiro(d)
    return {"n": int(d.size), "mean": mean, "sd": float(d.std(ddof=1)), "ci_low": low, "ci_high": high,
            "t": float(t.statistic), "t_p": float(t.pvalue), "df": int(d.size - 1),
            "wilcoxon_stat": float(w.statistic), "wilcoxon_p": float(w.pvalue),
            "cohen_dz": float(mean / d.std(ddof=1)), "shapiro_w": float(shapiro.statistic),
            "shapiro_p": float(shapiro.pvalue), "skew": float(stats.skew(d)), "median": float(np.median(d))}


def chi_square_independence(df: pd.DataFrame, column: str) -> dict:
    """Chi-square test of independence between `column` and good (rows with the column shown), the smallest
    expected count (the test needs at least 5 in every cell) and Cramer's V as the effect size."""
    shown = df.dropna(subset=[column])
    table = pd.crosstab(shown[column], shown["good"])
    result = stats.chi2_contingency(table)
    n = int(table.to_numpy().sum())
    v = math.sqrt(result.statistic / (n * (min(table.shape) - 1)))
    rates = shown.groupby(column)["good"].agg(["mean", "size"])
    return {"column": column, "n": n, "chi2": float(result.statistic), "dof": int(result.dof),
            "p_value": float(result.pvalue), "min_expected": float(result.expected_freq.min()), "cramers_v": v,
            "table": table, "rates": rates}


# ---- correlation and regression -------------------------------------------------------------------


def correlations_with_good(df: pd.DataFrame, columns=NUMERIC) -> pd.DataFrame:
    """Point-biserial (Pearson with the 0/1 outcome) and Spearman correlation of each variable with good."""
    rows = []
    for name in columns:
        shown = df[[name, "good"]].dropna()
        pb = stats.pearsonr(shown[name], shown["good"])
        sp = stats.spearmanr(shown[name], shown["good"])
        rows.append({"variable": name, "n": len(shown), "point_biserial_r": pb.statistic, "pb_p": pb.pvalue,
                     "spearman_rho": sp.statistic, "spearman_p": sp.pvalue})
    return pd.DataFrame(rows).set_index("variable")


def logistic_regression(df: pd.DataFrame):
    """good ~ detour + |arrival gap| + shared interests (0 when hidden, plus a hidden flag) + conversation pair +
    peak, with standard errors clustered by rider. Returns (fitted model, odds-ratio table with 95% intervals,
    variance inflation factors of the numeric predictors)."""
    import statsmodels.formula.api as smf
    from statsmodels.stats.outliers_influence import variance_inflation_factor

    data = df.copy()
    data["interests_shown"] = data["shared_interest_count"].notna().astype(int)
    data["shared_interests"] = data["shared_interest_count"].fillna(0)
    formula = ("good ~ detour_min + arrival_gap_abs_min + shared_interests + interests_shown"
               " + C(conversation_pair, Treatment('same')) + peak_flag")
    groups = pd.factorize(data["rider_id"])[0]
    model = smf.logit(formula, data).fit(disp=0, cov_type="cluster", cov_kwds={"groups": groups})
    ci = model.conf_int()
    table = pd.DataFrame({"odds_ratio": np.exp(model.params), "low": np.exp(ci[0]), "high": np.exp(ci[1]),
                          "p_value": model.pvalues})
    numeric = data[["detour_min", "arrival_gap_abs_min", "shared_interests", "interests_shown", "peak_flag"]]
    exog = np.column_stack([np.ones(len(numeric)), numeric.to_numpy(dtype=float)])
    vif = pd.Series([variance_inflation_factor(exog, i + 1) for i in range(numeric.shape[1])],
                    index=numeric.columns, name="vif")
    return model, table, vif


def main() -> None:
    """Execute the notebook in place (its outputs are saved inside it)."""
    import nbformat
    from nbclient import NotebookClient

    notebook = nbformat.read(NOTEBOOK, as_version=4)
    NotebookClient(notebook, timeout=600, kernel_name="python3",
                   resources={"metadata": {"path": str(NOTEBOOK.parent)}}).execute()
    nbformat.write(notebook, NOTEBOOK)
    print(f"Executed {NOTEBOOK}")


if __name__ == "__main__":
    main()
