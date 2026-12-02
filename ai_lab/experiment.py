"""Step D experiment: fit on TRAIN, evaluate on VALIDATION. The test split is never opened here.

    venv-analysis\\Scripts\\python -m ai_lab.experiment --date 2026-11-28

Writes app/ai/data/nb_params_v1.json (the primary model) and ai_lab/results/: validation_results.json and .csv,
tuning_log.csv, calibration_table.csv, contributions.csv. Every number here is a development result, not a final
claim (protocol v1.1): the confirmatory run on the test split happens once, later.
"""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from ai_lab import baselines, metrics, model_config as mc
from ai_lab import naive_bayes as nb
from ai_lab.protocol import FREEZE_PATH, PROTOCOL_PATH, text_hash
from ai_lab.splits import DATA_DIR, load_train, load_validation

RESULTS_DIR = Path(__file__).resolve().parent / "results"
RANKING = ("ndcg3", "mrr", "precision3", "ndcg3_graded")


def model_meta(data_dir: Path, date_text: str) -> dict:
    """What the parameter file records about its origin. The date is passed in: nothing here reads the clock."""
    return {"protocol_sha256": text_hash(PROTOCOL_PATH), "training_file": "ai_lab/data/pairs.csv (train split)",
            "training_file_sha256": nb.text_sha256(Path(data_dir) / "pairs.csv"), "seed": mc.SEED,
            "trained_on": date_text}


def tune_alpha(train: pd.DataFrame, valid: pd.DataFrame, variables: list, meta: dict) -> tuple[float, pd.DataFrame]:
    """Section 8: try every alpha of the grid, keep the lowest validation log loss (ties: first in the grid)."""
    log = []
    for alpha in mc.ALPHA_GRID:
        params = nb.train(train, variables, alpha, meta)
        probability = nb.score_frame(params, valid)["probability"]
        log.append({"alpha": alpha, "validation_log_loss": metrics.log_loss(valid["good"], probability),
                    "validation_brier": metrics.brier(valid["good"], probability)})
    table = pd.DataFrame(log)
    best = float(table.loc[table["validation_log_loss"].idxmin(), "alpha"])
    return best, table


def nb_models(train: pd.DataFrame, primary: list, alpha: float, meta: dict) -> dict:
    """The primary model, the naive-full diagnostic, and one ablation per primary variable."""
    models = {"naive_bayes": nb.train(train, primary, alpha, meta),
              "naive_full_diagnostic": nb.train(train, list(mc.FULL_EVIDENCE), alpha, meta)}
    for name in primary:
        models[f"nb_without_{name}"] = nb.train(train, [v for v in primary if v != name], alpha, meta)
    return models


def all_scores(train: pd.DataFrame, valid: pd.DataFrame, models: dict, engine_cfg: dict) -> tuple[dict, dict]:
    """Probabilities of every probabilistic model, and one ranking score per candidate for every method."""
    probabilities = {name: nb.score_frame(params, valid)["probability"] for name, params in models.items()}
    primary = models["naive_bayes"]
    overlap = next(v for v in primary["evidence"] if v in ("jaccard", "shared_interest_count"))
    fits = {}
    for name, interaction in (("logistic_regression", False), ("logistic_regression_interaction", True)):
        fits[name] = baselines.fit_logistic(train, primary, overlap, interaction)
        probabilities[name] = baselines.logistic_scores(valid, primary, fits[name])
    scores = {"random": baselines.random_scores(valid), "nearest_driver": baselines.nearest_scores(valid),
              "route_and_time": baselines.route_time_scores(valid),
              "weighted_engine_adapted": baselines.weighted_engine_scores(valid, engine_cfg), **probabilities}
    fit_summary = {k: {"method": v["method"], "columns": len(v["columns"])} for k, v in fits.items()}
    return scores, {"logistic_fits": fit_summary,
                    "probabilities": probabilities}


def ranking_table(valid: pd.DataFrame, scores: dict, indices: np.ndarray) -> tuple[pd.DataFrame, dict]:
    """Mean and 95% bootstrap interval (riders resampled) of every ranking metric for every method."""
    per_method, rows = {}, []
    for method, score in scores.items():
        table = metrics.per_scenario(valid.assign(score=score), "score")
        per_method[method] = table
        for metric in RANKING:
            mean, low, high = metrics.bootstrap_mean_ci(table[metric].to_numpy(), indices)
            rows.append({"method": method, "metric": metric, "mean": mean, "ci_low": low, "ci_high": high,
                         "n_scenarios_scored": int(table[metric].notna().sum()), "label": mc.DEVELOPMENT_LABEL})
    return pd.DataFrame(rows), per_method


def wilcoxon_against(per_method: dict, a: str, b: str, indices: np.ndarray) -> dict:
    """Exploratory paired Wilcoxon on NDCG@3 (scored scenarios), effect size r = Z / sqrt(n), and the bootstrap
    interval of the mean difference."""
    diff = (per_method[a]["ndcg3"] - per_method[b]["ndcg3"]).dropna()
    result = stats.wilcoxon(diff, zero_method="wilcox", method="approx")
    nonzero = int((diff != 0).sum())
    mean, low, high = metrics.bootstrap_mean_ci((per_method[a]["ndcg3"] - per_method[b]["ndcg3"]).to_numpy(), indices)
    return {"comparison": f"{a} vs {b}", "metric": "ndcg3", "n_scenarios": int(len(diff)), "n_nonzero": nonzero,
            "mean_difference": mean, "ci_low": low, "ci_high": high, "statistic": float(result.statistic),
            "p_value": float(result.pvalue), "z": float(result.zstatistic),
            # r = |Z| / sqrt(n), signed like the mean difference (SciPy's Z sign follows its own convention).
            "effect_size_r": float(np.sign(mean) * abs(result.zstatistic) / np.sqrt(nonzero)) if nonzero else None,
            "label": mc.DEVELOPMENT_LABEL + " (exploratory; the confirmatory test is on the test split)"}


def contribution_table(params: dict, valid: pd.DataFrame) -> pd.DataFrame:
    """For every primary variable and bin: its log-likelihood ratio and how many validation rows fall in it."""
    rows = []
    for name in params["evidence"]:
        spec = params["variables"][name]
        labels = nb.labels_of(spec, valid[name])
        for level in spec["levels"]:
            rows.append({"variable": name, "bin": level, "edges": json.dumps(spec.get("edges")),
                         "p_good": spec["p_good"][level], "p_not_good": spec["p_not_good"][level],
                         "log_odds_contribution": float(np.log(spec["p_good"][level] / spec["p_not_good"][level])),
                         "validation_rows": int((labels == level).sum())})
        rows.append({"variable": name, "bin": "missing", "edges": "", "p_good": None, "p_not_good": None,
                     "log_odds_contribution": 0.0, "validation_rows": int(labels.isna().sum())})
    return pd.DataFrame(rows)


def run(date_text: str, data_dir: Path = DATA_DIR, results_dir: Path = RESULTS_DIR,
        params_path: Path = nb.PARAMS_PATH) -> dict:
    train, valid = load_train(data_dir), load_validation(data_dir)
    meta = model_meta(data_dir, date_text)
    primary, mi_table = nb.select_primary(train)
    alpha, tuning = tune_alpha(train, valid, primary, meta)
    models = nb_models(train, primary, alpha, meta)
    models["naive_bayes"]["selection"] = {"mutual_information_nats": mi_table, "chosen": primary}
    models["naive_bayes"]["checksum"] = nb.app_nb.checksum(models["naive_bayes"])
    nb.write_params(models["naive_bayes"], params_path)
    engine_cfg = baselines.engine_config()
    scores, extra = all_scores(train, valid, models, engine_cfg)
    indices = metrics.bootstrap_indices(valid["scenario_id"].nunique(), mc.BOOTSTRAP_RESAMPLES, mc.SEED)
    ranking, per_method = ranking_table(valid, scores, indices)
    classifier = {name: metrics.classifier_metrics(valid["good"].to_numpy(), p.to_numpy())
                  for name, p in extra["probabilities"].items()}
    calibration = metrics.reliability_table(valid["good"].to_numpy(), extra["probabilities"]["naive_bayes"].to_numpy())
    results = {
        "label": mc.DEVELOPMENT_LABEL, "split": "validation", "protocol_version": mc.PROTOCOL_VERSION,
        "freeze": json.loads(Path(FREEZE_PATH).read_text(encoding="utf-8")),
        "train_rows": int(len(train)), "validation_rows": int(len(valid)),
        "validation_scenarios": int(valid["scenario_id"].nunique()),
        "primary_evidence": primary, "mutual_information_nats": mi_table, "alpha": alpha,
        "tuning": tuning.to_dict("records"), "engine_config": engine_cfg, "logistic_fits": extra["logistic_fits"],
        "classifier": classifier, "ranking": ranking.to_dict("records"),
        "wilcoxon_nb_vs_route_and_time": wilcoxon_against(per_method, "naive_bayes", "route_and_time", indices),
        "calibration_table_naive_bayes": calibration.to_dict("records"),
        "bootstrap": {"resamples": mc.BOOTSTRAP_RESAMPLES, "seed": mc.SEED, "unit": "rider scenario"},
    }
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "validation_results.json").write_text(json.dumps(results, indent=1, default=float) + "\n",
                                                         encoding="utf-8", newline="\n")
    ranking.to_csv(results_dir / "validation_results.csv", index=False, lineterminator="\n")
    tuning.to_csv(results_dir / "tuning_log.csv", index=False, lineterminator="\n")
    calibration.to_csv(results_dir / "calibration_table.csv", index=False, lineterminator="\n")
    contribution_table(models["naive_bayes"], valid).to_csv(results_dir / "contributions.csv", index=False,
                                                            lineterminator="\n")
    return results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fit on train, evaluate on validation (the test split stays closed).")
    parser.add_argument("--date", required=True, help="training date written into the parameter file")
    args = parser.parse_args(argv)
    results = run(args.date)
    print(json.dumps({"primary_evidence": results["primary_evidence"], "alpha": results["alpha"],
                      "nb": results["classifier"]["naive_bayes"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
