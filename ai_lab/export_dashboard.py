"""Copy the final results into the small JSON file the site's Results dashboard reads (the app never imports ai_lab).

    venv-analysis\\Scripts\\python -m ai_lab.export_dashboard

Reads ai_lab/results/final_results.json (the one-time test run) and writes app/static/evaluation/final_summary.json
plus the run-time chart. Only numbers that are already in the final results are copied; nothing is recomputed.
"""

import json
import shutil
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
FINAL = PROJECT / "ai_lab" / "results" / "final_results.json"
CHART = PROJECT / "ai_lab" / "results" / "assignment_FINAL_runtime.png"
OUT_DIR = PROJECT / "app" / "static" / "evaluation"
METHOD_LABELS = {"naive_bayes": "Naive Bayes (the model the site uses)", "logistic_regression": "Logistic regression",
                 "logistic_regression_interaction": "Logistic regression with the interaction",
                 "weighted_engine_adapted": "Old weighted engine (adapted, retired)",
                 "route_and_time": "Route and time only", "nearest_driver": "Nearest driver", "random": "Random"}


def ranking_rows(final: dict) -> list:
    table = {}
    for row in final["ranking"]:
        entry = table.setdefault(row["method"], {"method": row["method"], "label": METHOD_LABELS.get(row["method"])})
        entry[row["metric"]] = {"mean": row["mean"], "ci_low": row["ci_low"], "ci_high": row["ci_high"]}
    order = list(METHOD_LABELS)
    return sorted(table.values(), key=lambda r: order.index(r["method"]) if r["method"] in order else 99)


def assignment_rows(final: dict) -> list:
    keep = ("riders", "method", "matched_rate", "matched_rate_low", "matched_rate_high", "total_probability",
            "violations_total", "seconds_median", "limit_hit_share", "hungarian_applies", "equals_hungarian")
    return [{k: row.get(k) for k in keep} for row in final["assignment"]["summary"]
            if row["method"] in ("solver", "hungarian", "greedy", "random", "nearest_driver", "independent_top_choice")]


def summary(final: dict) -> dict:
    return {
        "kind": "wnesny-final-results", "label": final["label"], "protocol_version": final["protocol_version"],
        "scenarios": final["scenarios"], "pairs": final["rows"], "h1": final["h1"],
        "comparisons": final["comparisons"], "ranking": ranking_rows(final),
        "classifier": {k: final["classifier"][k] for k in ("naive_bayes", "naive_bayes_platt", "logistic_regression")},
        "calibration": final["calibration_raw"], "fairness": final["fairness"],
        "assignment": {"rows": assignment_rows(final), "unique_riders": final["assignment"]["unique_riders_in_batch"],
                       "node_limit": final["assignment"]["node_limit"],
                       "instances_per_size": final["assignment"]["instances_per_size"]},
        "charts": {"assignment_runtime": "evaluation/assignment_runtime.png"},
    }


def main() -> int:
    final = json.loads(FINAL.read_text(encoding="utf-8"))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "final_summary.json").write_text(json.dumps(summary(final), indent=1, default=float) + "\n",
                                                encoding="utf-8", newline="\n")
    shutil.copy(CHART, OUT_DIR / "assignment_runtime.png")
    print(f"wrote {OUT_DIR / 'final_summary.json'} and the run-time chart")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
