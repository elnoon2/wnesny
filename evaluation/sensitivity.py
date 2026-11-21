"""Sensitivity and robustness analyses. Reuse the prepared factor scores; nothing is re-scored by hand."""

import numpy as np

from evaluation import methods, metrics, stats, synthetic

FACTORS = methods.FACTORS


def mean_metric(prepared_list, weights, metric="ndcg@5", split=None) -> float:
    values = []
    for prepared in prepared_list:
        grades = {c.ride.id: prepared.scenario.labels[c.ride.id] for c in prepared.candidates}
        if not metrics.evaluable(grades):
            continue
        value = metrics.evaluate(methods.rank_by_weights(prepared, weights, split), grades)[metric]
        if value is not None:
            values.append(value)
    return float(np.mean(values)) if values else float("nan")


def with_interests_weight(w: float, base=None) -> dict:
    """Set the interests weight to w and rescale the other three proportionally so the total stays 1."""
    base = base or methods.DEFAULT_WEIGHTS
    others = {f: v for f, v in base.items() if f != "interests"}
    total = sum(others.values())
    return {"interests": w, **{f: v / total * (1 - w) for f, v in others.items()}}


def interests_sweep(prepared_list) -> list:
    rows = []
    for w in np.round(np.arange(0.05, 0.851, 0.10), 2):
        weights = with_interests_weight(float(w))
        rows.append({"interests_weight": float(w), "ndcg5": mean_metric(prepared_list, weights, "ndcg@5"),
                     "mrr": mean_metric(prepared_list, weights, "mrr")})
    return rows


def weight_vectors(prepared_list, n: int, seed: int) -> dict:
    """Random weight vectors from a flat Dirichlet distribution, compared with the default weights."""
    rng = np.random.default_rng(seed)
    rows = []
    for vector in rng.dirichlet(np.ones(len(FACTORS)), size=n):
        weights = {f: float(v) for f, v in zip(FACTORS, vector)}
        rows.append({**weights, "ndcg5": mean_metric(prepared_list, weights)})
    default = mean_metric(prepared_list, methods.DEFAULT_WEIGHTS)
    ordered = sorted(rows, key=lambda r: r["ndcg5"], reverse=True)
    better = sum(1 for r in rows if r["ndcg5"] > default)
    return {
        "n": n,
        "rows": rows,
        "best": ordered[0],
        "worst": ordered[-1],
        "default_ndcg5": default,
        "default_rank": better + 1,  # 1 = better than every random vector
        "default_percentile": float(100 * (1 - better / n)),
    }


def stability(prepared_list, change: float = 0.20) -> dict:
    """Kendall tau and top-3 overlap between default rankings and rankings with one weight changed by +/-20%."""
    taus, overlaps, variants = [], [], []
    for factor in FACTORS:
        for sign in (+1, -1):
            perturbed = dict(methods.DEFAULT_WEIGHTS)
            perturbed[factor] *= 1 + sign * change
            total = sum(perturbed.values())
            perturbed = {f: v / total for f, v in perturbed.items()}
            variant_taus, variant_overlaps = [], []
            for prepared in prepared_list:
                base = methods.rank_by_weights(prepared, methods.DEFAULT_WEIGHTS)
                other = methods.rank_by_weights(prepared, perturbed)
                tau = stats.kendall_tau(base, other)
                if tau is not None:
                    variant_taus.append(tau)
                if base:
                    k = min(3, len(base))
                    variant_overlaps.append(len(set(base[:k]) & set(other[:k])) / k)
            taus += variant_taus
            overlaps += variant_overlaps
            variants.append({"factor": factor, "change": f"{'+' if sign > 0 else '-'}{int(change * 100)}%",
                             "kendall_tau": float(np.mean(variant_taus)) if variant_taus else None,
                             "top3_overlap": float(np.mean(variant_overlaps)) if variant_overlaps else None})
    return {"kendall_tau_mean": float(np.mean(taus)), "top3_overlap_mean": float(np.mean(overlaps)),
            "variants": variants}


def missing_data(dataset, seed: int, shares=(0.0, 0.2, 0.4, 0.6)) -> list:
    """Hide a growing share of users' interests and education and re-run engine and baseline."""
    rows = []
    for share in shares:
        hidden = synthetic.hide_data(dataset, share, seed + int(share * 1000))
        prepared = methods.prepare(hidden)
        rows.append({
            "hidden_share": share,
            "engine_ndcg5": mean_metric(prepared, methods.DEFAULT_WEIGHTS, "ndcg@5"),
            "engine_mrr": mean_metric(prepared, methods.DEFAULT_WEIGHTS, "mrr"),
            "baseline_ndcg5": mean_metric(prepared, {"route": 1.0}, "ndcg@5"),
        })
    return rows


def route_time_split(prepared_list) -> list:
    return [{"split": float(s), "ndcg5": mean_metric(prepared_list, methods.DEFAULT_WEIGHTS, "ndcg@5", split=float(s)),
             "mrr": mean_metric(prepared_list, methods.DEFAULT_WEIGHTS, "mrr", split=float(s))}
            for s in np.round(np.arange(0.0, 1.001, 0.1), 1)]
