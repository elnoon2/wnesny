"""Statistics: paired Wilcoxon tests, effect sizes, bootstrap confidence intervals (SciPy, statsmodels, NumPy)."""

import numpy as np
from scipy import stats
from statsmodels.stats.multitest import multipletests

ALPHA = 0.05


def bootstrap_ci(values, resamples: int, seed: int, level: float = 0.95) -> dict:
    """Mean and percentile bootstrap CI of the mean (seeded)."""
    data = np.asarray([v for v in values if v is not None], dtype=float)
    if data.size == 0:
        return {"mean": None, "ci_low": None, "ci_high": None, "n": 0}
    rng = np.random.default_rng(seed)
    means = rng.choice(data, size=(resamples, data.size), replace=True).mean(axis=1)
    low, high = np.percentile(means, [(1 - level) / 2 * 100, (1 + level) / 2 * 100])
    return {"mean": float(data.mean()), "ci_low": float(low), "ci_high": float(high), "n": int(data.size)}


def rank_biserial(differences) -> float:
    """Matched-pairs rank-biserial correlation, the usual effect size for the Wilcoxon signed-rank test (-1..1)."""
    d = np.asarray([x for x in differences if x != 0], dtype=float)
    if d.size == 0:
        return 0.0
    ranks = stats.rankdata(np.abs(d))
    positive, negative = ranks[d > 0].sum(), ranks[d < 0].sum()
    return float((positive - negative) / (positive + negative))


def _effect_label(r: float) -> str:
    size = abs(r)
    return "large" if size >= 0.5 else "medium" if size >= 0.3 else "small" if size >= 0.1 else "negligible"


def wilcoxon_paired(a, b, metric: str, name_a: str, name_b: str) -> dict:
    """Two-sided paired Wilcoxon signed-rank test of a vs b on per-scenario values."""
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    x = np.asarray([p[0] for p in pairs], dtype=float)
    y = np.asarray([p[1] for p in pairs], dtype=float)
    diff = x - y
    if np.count_nonzero(diff) == 0:
        p_value, statistic = 1.0, 0.0
    else:
        result = stats.wilcoxon(x, y, zero_method="wilcox", alternative="two-sided")
        p_value, statistic = float(result.pvalue), float(result.statistic)
    effect = rank_biserial(diff)
    return {
        "metric": metric, "comparison": f"{name_a} vs {name_b}", "a": name_a, "b": name_b, "n": int(diff.size),
        "mean_a": float(x.mean()) if x.size else None, "mean_b": float(y.mean()) if y.size else None,
        "median_difference": float(np.median(diff)) if diff.size else None,
        "mean_difference": float(diff.mean()) if diff.size else None,
        "statistic": statistic, "p_value": p_value,
        "effect_size_rank_biserial": effect, "effect_size_label": _effect_label(effect),
    }


def adjust_and_interpret(tests: list, labels: dict) -> list:
    """Holm correction across all tests (statsmodels) and a plain-English sentence for each."""
    if not tests:
        return tests
    reject, p_holm, _, _ = multipletests([t["p_value"] for t in tests], alpha=ALPHA, method="holm")
    for test, significant, adjusted in zip(tests, reject, p_holm):
        test["p_holm"] = float(adjusted)
        test["significant"] = bool(significant)
        a, b = labels.get(test["a"], test["a"]), labels.get(test["b"], test["b"])
        better = "higher" if (test["mean_difference"] or 0) > 0 else "lower"
        if significant:
            sentence = (f"On {test['metric'].upper()}, {a} scored {better} than {b} "
                        f"(mean {test['mean_a']:.3f} vs {test['mean_b']:.3f}, n={test['n']} scenarios). "
                        f"The difference is statistically significant at alpha 0.05 after Holm correction "
                        f"(p={adjusted:.4f}), with a {test['effect_size_label']} effect size "
                        f"(r={test['effect_size_rank_biserial']:.2f}).")
        else:
            sentence = (f"On {test['metric'].upper()}, the difference between {a} and {b} "
                        f"(mean {test['mean_a']:.3f} vs {test['mean_b']:.3f}, n={test['n']}) is not statistically "
                        f"significant at alpha 0.05 after Holm correction (p={adjusted:.4f}).")
        test["interpretation"] = sentence + (" These data are synthetic, so treat this as supporting evidence only,"
                                             " not as proof about real riders.")
    return tests


def kendall_tau(order_a, order_b) -> float | None:
    """Kendall tau between two orderings of the same items (None if fewer than 2 items or undefined)."""
    if len(order_a) < 2:
        return None
    position_b = {item: i for i, item in enumerate(order_b)}
    tau = stats.kendalltau(range(len(order_a)), [position_b[item] for item in order_a]).statistic
    return None if tau is None or np.isnan(tau) else float(tau)
