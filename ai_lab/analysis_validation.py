"""Checks and analysis on the VALIDATION split (development results, not final claims). The test split stays closed.

    venv-analysis\\Scripts\\python -m ai_lab.analysis_validation

Reads the parameter file written by ai_lab.experiment and writes ai_lab/results/validation_analysis.json.
1. the control (education), 2. missing information, 3. the interaction, 4. calibration and Platt,
5. error analysis, 6. scenarios that cannot tell methods apart.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from ai_lab import baselines, calibration, metrics, model_config as mc
from ai_lab import naive_bayes as nb
from ai_lab.experiment import RESULTS_DIR
from ai_lab.splits import DATA_DIR, load_train, load_validation
from app.ai import naive_bayes as app_nb


def hidden_truth_for(pair_ids: pd.Series, data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """hidden_truth.csv rows of the given pairs only (the file has no split column, so rows are kept by pair_id
    right after reading; no other row is used)."""
    truth = pd.read_csv(Path(data_dir) / "hidden_truth.csv")
    return truth[truth["pair_id"].isin(set(pair_ids))].set_index("pair_id")


# ---- 1. Control -------------------------------------------------------------------------------------------------


def contributions_of(params: dict, rows: pd.DataFrame, variable: str) -> pd.Series:
    """The log-odds contribution of one variable on every row (0 where it is missing). pandas stores a missing
    label as NaN, not None, so pd.isna is the right test here."""
    spec = params["variables"][variable]
    labels = nb.labels_of(spec, rows[variable])
    return labels.map(lambda b: 0.0 if pd.isna(b) else app_nb.contribution(spec, b)).astype(float)


def changes_ranking(rows: pd.DataFrame, with_score: pd.Series, without_score: pd.Series) -> float:
    """Share of scenarios whose candidate order changes when the score changes from one to the other."""
    changed = 0
    groups = rows.assign(a=with_score, b=without_score).groupby("scenario_id")
    for _, part in groups:
        changed += not metrics.ranked(part, "a")["ride_id"].tolist() == metrics.ranked(part, "b")["ride_id"].tolist()
    return changed / groups.ngroups


def control_check(params: dict, valid: pd.DataFrame, indices: np.ndarray) -> dict:
    spec = params["variables"]["education_match"]
    llr = {b: float(np.log(spec["p_good"][b] / spec["p_not_good"][b])) for b in spec["levels"]}
    contribution = contributions_of(params, valid, "education_match")
    shown = valid["education_match"].notna()
    per_scenario = contribution.abs().groupby(valid["scenario_id"]).mean().sort_index()
    mean, low, high = metrics.bootstrap_mean_ci(per_scenario.to_numpy(), indices)
    log_odds = nb.score_frame(params, valid)["log_odds"]
    return {"log_likelihood_ratio_per_bin": llr, "limit": mc.CONTROL_LLR_LIMIT,
            "within_limit": all(abs(v) <= mc.CONTROL_LLR_LIMIT for v in llr.values()),
            "mean_abs_contribution_where_shown": float(contribution[shown].abs().mean()),
            "mean_abs_contribution_per_scenario": {"mean": mean, "ci_low": low, "ci_high": high},
            "share_of_scenarios_whose_order_changes": changes_ranking(valid, log_odds, log_odds - contribution)}


# ---- 2. Missing information -------------------------------------------------------------------------------------


def missing_property(params: dict, valid: pd.DataFrame, sample: int = 300) -> dict:
    """For every variable: predicting with that value set to None equals the model without the variable, exactly."""
    rows = valid.head(sample)[params["evidence"]].to_dict("records")
    result = {}
    for name in params["evidence"]:
        reduced = dict(params, evidence=[v for v in params["evidence"] if v != name])
        equal = all(app_nb.predict(params, {**row, name: None}).log_odds == app_nb.predict(reduced, row).log_odds
                    for row in rows)
        result[name] = {"pairs_checked": len(rows), "exactly_equal": equal}
    return result


def hiding_effect(params: dict, valid: pd.DataFrame, probability: pd.Series) -> dict:
    """How the probabilities and the ranking quality of riders who hide interests compare with the others."""
    hidden = valid["interests_hidden"] == 1
    prior = params["prior_good"]
    table = metrics.per_scenario(valid.assign(score=probability), "score")
    hidden_scenarios = valid.groupby("scenario_id")["interests_hidden"].first().sort_index() == 1
    return {"prior": prior,
            "mean_abs_distance_to_prior": {"hidden": float((probability[hidden] - prior).abs().mean()),
                                           "shown": float((probability[~hidden] - prior).abs().mean())},
            "auc": {"hidden": metrics.auc(valid.loc[hidden, "good"], probability[hidden]),
                    "shown": metrics.auc(valid.loc[~hidden, "good"], probability[~hidden])},
            "ndcg3": {"hidden": float(table.loc[hidden_scenarios[hidden_scenarios].index, "ndcg3"].mean()),
                      "shown": float(table.loc[hidden_scenarios[~hidden_scenarios].index, "ndcg3"].mean())},
            "n_pairs": {"hidden": int(hidden.sum()), "shown": int((~hidden).sum())}}


# ---- 3. Interaction ---------------------------------------------------------------------------------------------


def interaction_diagnosis(valid: pd.DataFrame, probabilities: dict) -> dict:
    """Both talkative and Jaccard >= 0.4 (shown values only): the case Naive Bayes cannot represent."""
    subgroup = (baselines.both_talkative(valid) == 1) & (valid["jaccard"] >= mc.HIGH_OVERLAP_JACCARD)
    y = valid.loc[subgroup, "good"]
    out = {"n_pairs": int(subgroup.sum()), "observed_good_rate": float(y.mean()) if len(y) else None}
    for name in ("naive_bayes", "logistic_regression", "logistic_regression_interaction"):
        p = probabilities[name][subgroup]
        out[name] = {"mean_predicted": float(p.mean()), "log_loss": metrics.log_loss(y, p),
                     "brier": metrics.brier(y, p)}
    return out


# ---- 4. Calibration ---------------------------------------------------------------------------------------------


def calibration_report(params: dict, valid: pd.DataFrame, log_odds: pd.Series) -> dict:
    y = valid["good"]
    raw = app_probability = 1 / (1 + np.exp(-log_odds))
    recalibrated, folds = calibration.cross_validated_platt(log_odds, y, valid["rider_id"])
    a_all, b_all = calibration.fit_platt(log_odds.to_numpy(), y.to_numpy())
    report = {}
    for name, p in (("raw", app_probability), ("platt_out_of_fold", recalibrated)):
        table = metrics.reliability_table(y.to_numpy(), p.to_numpy())
        report[name] = {**metrics.classifier_metrics(y.to_numpy(), p.to_numpy()), "table": table.to_dict("records"),
                        "mean_predicted": float(p.mean()), "observed": float(y.mean())}
    report["platt_folds"] = folds
    report["platt_final_for_test_run"] = {"a": a_all, "b": b_all, "fitted_on": "whole validation split"}
    report["reading"] = ("over-confident (a < 1: the log-odds are too large)" if a_all < 1
                         else "under-confident (a > 1: the log-odds are too small)")
    report["raw_extremes"] = {"share_below_0.2": float((raw < 0.2).mean()),
                              "share_above_0.8": float((raw > 0.8).mean())}
    return report


def double_counting(train: pd.DataFrame, valid: pd.DataFrame, params: dict) -> dict:
    """The naive-full diagnostic (all 10 v1 columns) against the primary model: the Platt slope a shows whether the
    log-odds are too large (a < 1, over-confident), as counting the same information twice predicts."""
    full = nb.train(train, list(mc.FULL_EVIDENCE), params["alpha"], {})
    out = {}
    for name, model in (("primary", params), ("naive_full", full)):
        log_odds = nb.score_frame(model, valid)["log_odds"]
        a, b = calibration.fit_platt(log_odds.to_numpy(), valid["good"].to_numpy())
        p = 1 / (1 + np.exp(-log_odds))
        out[name] = {"platt_a": a, "platt_b": b, "ece": metrics.expected_calibration_error(
            metrics.reliability_table(valid["good"].to_numpy(), p.to_numpy())),
            "mean_abs_log_odds": float(log_odds.abs().mean())}
    return out


# ---- 5. Error analysis ------------------------------------------------------------------------------------------


def group_table(valid: pd.DataFrame, probability: pd.Series, groups: pd.Series) -> list:
    rows = []
    for key, index in groups.groupby(groups).groups.items():
        y, p = valid.loc[index, "good"], probability[index]
        rows.append({"group": str(key), "n": int(len(index)), "mean_predicted": float(p.mean()),
                     "observed": float(y.mean()),
                     "auc": metrics.auc(y, p) if 0 < y.sum() < len(y) else None})
    return rows


def error_analysis(valid: pd.DataFrame, probability: pd.Series, truth: pd.DataFrame) -> dict:
    """The 10 most confident mistakes each way (team only), and group tables. Gender is used ONLY here."""
    frame = valid.assign(probability=probability)
    shown_cols = ["pair_id", "scenario_id", "probability", "good", "rating", "shared_interest_count", "jaccard",
                  "detour_min", "arrival_gap_abs_min", "peak_flag", "conversation_pair", "education_match"]
    truth_cols = ["true_jaccard", "both_talkative", "driver_effect", "rider_effect", "noise", "latent_u"]

    def with_truth(part):
        joined = part[shown_cols].join(truth[truth_cols], on="pair_id")
        return joined.round(4).to_dict("records")
    scenario_size = valid.groupby("scenario_id")["ride_id"].transform("size")
    return {
        "false_high": with_truth(frame[frame["good"] == 0].nlargest(10, "probability")),
        "false_low": with_truth(frame[frame["good"] == 1].nsmallest(10, "probability")),
        "by_peak": group_table(valid, probability, valid["peak_flag"]),
        "by_interests_hidden": group_table(valid, probability, valid["interests_hidden"]),
        "by_candidates_per_scenario": group_table(valid, probability, pd.cut(scenario_size, [2, 4, 6, 12])),
        "by_detour": group_table(valid, probability, pd.cut(valid["detour_min"], [-0.01, 2, 5, 10])),
        "by_abs_gap": group_table(valid, probability, pd.cut(valid["arrival_gap_abs_min"], [-0.01, 5, 10, 15])),
        "by_rider_gender": group_table(valid, probability, valid["rider_gender"]),
        "by_driver_gender": group_table(valid, probability, valid["driver_gender"]),
    }


# ---- 6. Small-sample reality ------------------------------------------------------------------------------------


def informative_scenarios(valid: pd.DataFrame, scores: dict) -> dict:
    """Scenarios with no good candidate or only good ones cannot tell any two methods apart on binary metrics."""
    goods = valid.groupby("scenario_id")["good"].agg(["sum", "size"])
    none, every = goods["sum"] == 0, goods["sum"] == goods["size"]
    informative = goods.index[~none & ~every]
    side_by_side = {}
    for method, score in scores.items():
        table = metrics.per_scenario(valid.assign(score=score), "score")
        side_by_side[method] = {"ndcg3_all_scored": float(table["ndcg3"].mean()),
                                "ndcg3_informative_only": float(table.loc[informative, "ndcg3"].mean())}
    return {"scenarios": int(len(goods)), "no_good_candidate": int(none.sum()),
            "only_good_candidates": int(every.sum()),
            "informative": int(len(informative)), "ndcg3": side_by_side}


def run(data_dir: Path = DATA_DIR, results_dir: Path = RESULTS_DIR, params_path: Path = app_nb.PARAMS_PATH) -> dict:
    train, valid = load_train(data_dir), load_validation(data_dir)
    params = app_nb.load_params(params_path)
    scored = nb.score_frame(params, valid)
    overlap = next(v for v in params["evidence"] if v in ("jaccard", "shared_interest_count"))
    fits = {name: baselines.fit_logistic(train, params, overlap, flag)
            for name, flag in (("logistic_regression", False), ("logistic_regression_interaction", True))}
    probabilities = {"naive_bayes": scored["probability"],
                     **{name: baselines.logistic_scores(valid, params, fit) for name, fit in fits.items()}}
    scores = {"random": baselines.random_scores(valid), "nearest_driver": baselines.nearest_scores(valid),
              "route_and_time": baselines.route_time_scores(valid),
              "weighted_engine_adapted": baselines.weighted_engine_scores(valid, baselines.engine_config()),
              **probabilities}
    indices = metrics.bootstrap_indices(valid["scenario_id"].nunique(), mc.BOOTSTRAP_RESAMPLES, mc.SEED)
    report = {
        "label": mc.DEVELOPMENT_LABEL, "split": "validation",
        "control": control_check(params, valid, indices),
        "missing_information": {"per_variable": missing_property(params, valid),
                                "hiding_interests": hiding_effect(params, valid, scored["probability"]),
                                "note": "applies to Naive Bayes only (protocol v1.1 section 11)"},
        "interaction": interaction_diagnosis(valid, probabilities),
        "calibration": calibration_report(params, valid, scored["log_odds"]),
        "double_counting_diagnostic": double_counting(train, valid, params),
        "errors": error_analysis(valid, scored["probability"], hidden_truth_for(valid["pair_id"], data_dir)),
        "small_sample": informative_scenarios(valid, scores),
    }
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "validation_analysis.json").write_text(json.dumps(report, indent=1, default=float) + "\n",
                                                          encoding="utf-8", newline="\n")
    return report


if __name__ == "__main__":
    out = run()
    print(json.dumps({k: out[k] for k in ("control", "interaction", "small_sample")}, indent=1, default=float))
