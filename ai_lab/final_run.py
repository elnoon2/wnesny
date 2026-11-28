"""The ONE-TIME final run on the test split (protocol v1.2). Written in step E, NOT executed.

    venv-analysis\\Scripts\\python -m ai_lab.final_run                                   # print the plan, do nothing
    venv-analysis\\Scripts\\python -m ai_lab.final_run --confirm-final --when "2026-12-10 09:00"
    venv-analysis\\Scripts\\python -m ai_lab.final_run --dry-run-on-validation --out <temporary folder>

With --confirm-final it refuses to start unless: the protocol freeze verifies, the model freeze verifies, the git tag
nb-validation-done exists (or --no-git-check is given when git is not installed), and ai_lab/data/test_access.log
has no entry yet (the test split opens exactly once). Then it opens the test split, applies the FROZEN train-only
models (no refitting) and the frozen Platt recalibrator, runs every pre-registered comparison and writes
ai_lab/results/final_results.json and docs/ai/FINAL_RESULTS.md, marking H1 supported or not supported by the written
criteria, whichever way it goes.

--dry-run-on-validation swaps the test loader for the validation loader and writes ONLY to the folder given by --out;
it never opens the test split and never writes docs/. It exists so the script can be tested before the real run.
The time of the access-log line is passed in (--when): nothing here reads the clock.
"""

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.multitest import multipletests

from ai_lab import assignment_experiment, baselines, calibration, frozen_models, metrics, model_config as mc
from ai_lab import naive_bayes as nb
from ai_lab import protocol, splits
from ai_lab.analysis_validation import error_analysis, group_table, hidden_truth_for
from app.ai import naive_bayes as app_nb

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = PROJECT_ROOT / "ai_lab" / "results"
DOC_PATH = PROJECT_ROOT / "docs" / "ai" / "FINAL_RESULTS.md"
GIT_TAG = "nb-validation-done"
MIN_PRACTICAL_DIFFERENCE = 0.03
# Section 7: the 9 pre-registered comparisons, in this order (8 and 9: the logistic models are fitted and frozen).
COMPARISONS = (("naive_bayes", "route_and_time", "ndcg3"), ("naive_bayes", "weighted_engine_adapted", "ndcg3"),
               ("naive_bayes", "nearest_driver", "ndcg3"), ("naive_bayes", "random", "ndcg3"),
               ("naive_bayes", "route_and_time", "mrr"), ("naive_bayes", "route_and_time", "precision3"),
               ("naive_bayes", "route_and_time", "ndcg3_graded"), ("naive_bayes", "logistic_regression", "ndcg3"),
               ("naive_bayes", "logistic_regression_interaction", "ndcg3"))


class FinalRunRefused(RuntimeError):
    """A precondition of the one-time final run is not met."""


# ---- Preconditions ----------------------------------------------------------------------------------------------


def require_git_tag(no_git_check: bool, runner=subprocess.run) -> str:
    """The tag nb-validation-done must exist. If git itself is missing, only --no-git-check lets the run continue."""
    try:
        found = runner(["git", "tag", "--list", GIT_TAG], capture_output=True, text=True, cwd=PROJECT_ROOT)
    except FileNotFoundError:
        if no_git_check:
            return "git not available; skipped by --no-git-check"
        raise FinalRunRefused("git is not available. Install it, or pass --no-git-check to run without the tag.")
    if found.stdout.strip() != GIT_TAG:
        raise FinalRunRefused(f"The git tag {GIT_TAG} does not exist. Tag the validated state first.")
    return f"git tag {GIT_TAG} found"


def require_unopened(data_dir: Path = splits.DATA_DIR) -> None:
    """The test split opens exactly once: any line in the access log means it was already opened."""
    log = Path(data_dir) / splits.ACCESS_LOG
    if log.exists() and log.read_text(encoding="utf-8").strip():
        raise FinalRunRefused(f"{log} already has an entry: the test split was opened before. The final run never "
                              f"runs twice.")


# ---- The analysis (the same code for the dry run and the real run) ----------------------------------------------


def frozen_inputs() -> dict:
    """The frozen train-only models and the frozen Platt parameters (protocol v1.2 section 6a: no refitting)."""
    freeze = protocol.verify_model_freeze()
    return {"params": app_nb.load_params(), "logistic": frozen_models.load(), "platt": freeze["platt"],
            "freeze": freeze}


def method_scores(rows: pd.DataFrame, inputs: dict) -> tuple[dict, dict]:
    """One score per candidate for every method, and the probabilities of the probabilistic ones."""
    params = inputs["params"]
    scored = nb.score_frame(params, rows)
    probabilities = {"naive_bayes": scored["probability"],
                     "naive_bayes_platt": pd.Series(calibration.apply_platt(scored["log_odds"].to_numpy(),
                                                                            inputs["platt"]["a"], inputs["platt"]["b"]),
                                                    index=rows.index)}
    for name, model in inputs["logistic"].items():
        probabilities[name] = baselines.logistic_scores(rows, params, model)
    scores = {"random": baselines.random_scores(rows), "nearest_driver": baselines.nearest_scores(rows),
              "route_and_time": baselines.route_time_scores(rows),
              "weighted_engine_adapted": baselines.weighted_engine_scores(rows, baselines.engine_config()),
              "naive_bayes": probabilities["naive_bayes"],
              "logistic_regression": probabilities["logistic_regression"],
              "logistic_regression_interaction": probabilities["logistic_regression_interaction"]}
    return scores, probabilities


def confirmatory_tests(per_method: dict, indices: np.ndarray) -> list:
    """Section 7: paired two-sided Wilcoxon per comparison, Holm over all 9, r = |Z| / sqrt(n) signed like the mean
    difference, and the bootstrap interval of the mean difference."""
    rows = []
    for a, b, metric in COMPARISONS:
        diff_all = per_method[a][metric] - per_method[b][metric]
        diff = diff_all.dropna()
        nonzero = int((diff != 0).sum())
        test = stats.wilcoxon(diff, zero_method="wilcox", method="approx") if nonzero else None
        mean, low, high = metrics.bootstrap_mean_ci(diff_all.to_numpy(), indices)
        rows.append({"comparison": f"{a} vs {b}", "metric": metric, "n_scenarios": int(len(diff)),
                     "n_nonzero": nonzero, "mean_difference": mean, "ci_low": low, "ci_high": high,
                     "p_value": float(test.pvalue) if test else 1.0,
                     "effect_size_r": float(np.sign(mean) * abs(test.zstatistic) / np.sqrt(nonzero)) if test else 0.0})
    holm = multipletests([r["p_value"] for r in rows], alpha=0.05, method="holm")
    for row, adjusted, reject in zip(rows, holm[1], holm[0]):
        row["p_holm"], row["significant_after_holm"] = float(adjusted), bool(reject)
    return rows


def h1_verdict(primary: dict) -> dict:
    """Section 9: supported only if direction, Holm significance and the practical size all hold."""
    checks = {"direction_positive": primary["mean_difference"] > 0,
              "holm_p_below_0_05": primary["p_holm"] < 0.05,
              "difference_at_least_0_03": primary["mean_difference"] >= MIN_PRACTICAL_DIFFERENCE,
              "interval_excludes_0": primary["ci_low"] > 0}
    return {"checks": checks, "supported": all(checks.values())}


def fairness_table(rows: pd.DataFrame, probability: pd.Series) -> dict:
    """Section 11, by rider and by driver gender: AUC, ECE, mean predicted versus observed (gender used ONLY here)."""
    out = {}
    for column in ("rider_gender", "driver_gender"):
        groups = group_table(rows, probability, rows[column])
        for group in groups:
            part = rows[column] == group["group"]
            table = metrics.reliability_table(rows.loc[part, "good"].to_numpy(), probability[part].to_numpy())
            group["ece"] = metrics.expected_calibration_error(table)
        out[column] = groups
    return out


def analyse(rows: pd.DataFrame, label: str, out_dir: Path, sizes: tuple = assignment_experiment.SIZES) -> dict:
    inputs = frozen_inputs()
    scores, probabilities = method_scores(rows, inputs)
    indices = metrics.bootstrap_indices(rows["scenario_id"].nunique(), mc.BOOTSTRAP_RESAMPLES, mc.SEED)
    from ai_lab.experiment import ranking_table
    ranking, per_method = ranking_table(rows, scores, indices)
    tests = confirmatory_tests(per_method, indices)
    y = rows["good"].to_numpy()
    results = {
        "label": label, "protocol_version": inputs["freeze"]["protocol_version"], "model_freeze": inputs["freeze"],
        "rows": int(len(rows)), "scenarios": int(rows["scenario_id"].nunique()),
        "ranking": ranking.assign(label=label).to_dict("records"), "comparisons": tests,
        "h1": h1_verdict(tests[0]),
        "classifier": {name: metrics.classifier_metrics(y, p.to_numpy()) for name, p in probabilities.items()},
        "calibration_raw": metrics.reliability_table(y, probabilities["naive_bayes"].to_numpy()).to_dict("records"),
        "calibration_platt": metrics.reliability_table(y, probabilities["naive_bayes_platt"].to_numpy())
        .to_dict("records"),
        "fairness": fairness_table(rows, probabilities["naive_bayes"]),
        "errors": error_analysis(rows, probabilities["naive_bayes"], hidden_truth_for(rows["pair_id"])),
        "assignment": assignment_experiment.run(rows, inputs["params"], inputs["platt"], label, out_dir, sizes),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "final_results.json").write_text(json.dumps(results, indent=1, default=float) + "\n",
                                                encoding="utf-8", newline="\n")
    return results


def markdown(results: dict) -> str:
    """The plain report: H1 first, then every pre-registered comparison, whichever way they went."""
    h1 = results["h1"]
    lines = [f"# Final results ({results['label']})", "",
             f"Protocol version {results['protocol_version']}; {results['scenarios']} rider scenarios, "
             f"{results['rows']} pairs.", "",
             f"## H1: {'SUPPORTED' if h1['supported'] else 'NOT SUPPORTED'}", ""]
    lines += [f"- {name.replace('_', ' ')}: {'yes' if ok else 'no'}" for name, ok in h1["checks"].items()]
    lines += ["", "## Pre-registered comparisons (Holm over 9)", "",
              "| Comparison | Metric | Mean difference [95% CI] | p (Holm) | r | Significant |",
              "|---|---|---|---|---|---|"]
    for row in results["comparisons"]:
        lines.append(f"| {row['comparison']} | {row['metric']} | {row['mean_difference']:+.3f} "
                     f"[{row['ci_low']:+.3f}, {row['ci_high']:+.3f}] | {row['p_holm']:.4f} | "
                     f"{row['effect_size_r']:+.2f} | {'yes' if row['significant_after_holm'] else 'no'} |")
    return "\n".join(lines) + "\n"


# ---- Command line -----------------------------------------------------------------------------------------------


PLAN = """The final run would:
 1. verify the protocol freeze and the model freeze, the git tag nb-validation-done, and that the test split was
    never opened;
 2. open the test split ONCE (load_test with final=True; one line in ai_lab/data/test_access.log);
 3. apply the frozen train-only Naive Bayes, the frozen logistic models and the frozen Platt recalibrator;
 4. compute every ranking and classifier metric, the 9 Holm-corrected Wilcoxon comparisons, bootstrap intervals,
    calibration, the fairness table, the error analysis and the assignment experiment on test batches;
 5. write ai_lab/results/final_results.json and docs/ai/FINAL_RESULTS.md with H1 supported or not supported.
Nothing was done. Add --confirm-final --when "<date and time>" to run it for real."""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="The one-time final run on the test split.")
    parser.add_argument("--confirm-final", action="store_true")
    parser.add_argument("--when", default="", help="date and time for the access log (required with the flag)")
    parser.add_argument("--caller", default="ai_lab.final_run")
    parser.add_argument("--no-git-check", action="store_true")
    parser.add_argument("--dry-run-on-validation", action="store_true")
    parser.add_argument("--out", type=Path, help="output folder of the dry run (required for it)")
    args = parser.parse_args(argv)

    if args.dry_run_on_validation:
        if args.out is None:
            parser.error("--dry-run-on-validation needs --out <temporary folder>")
        protocol.verify()
        results = analyse(splits.load_validation(), "DRY RUN on validation (not a result)", args.out)
        (args.out / "FINAL_RESULTS_dry_run.md").write_text(markdown(results), encoding="utf-8", newline="\n")
        print(f"Dry run written to {args.out}. H1 checks on validation: {results['h1']['checks']}")
        return 0
    if not args.confirm_final:
        print(PLAN)
        return 0
    if not args.when:
        parser.error("--confirm-final needs --when \"<date and time>\" for the access log")
    protocol.verify()
    protocol.verify_model_freeze()
    print(require_git_tag(args.no_git_check))
    require_unopened()
    test = splits.load_test(final=True, caller=args.caller, when=args.when)
    results = analyse(test, "FINAL RESULT on the test split", RESULTS_DIR)
    DOC_PATH.write_text(markdown(results), encoding="utf-8", newline="\n")
    print(f"H1 {'supported' if results['h1']['supported'] else 'not supported'}. See {DOC_PATH}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
