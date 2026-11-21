"""Read the evaluation summary for the Results Dashboard. Standard library only (json), never NumPy/pandas."""

import json
import os

HEADLINE = ("engine", "baseline", "random")
HEADLINE_METRICS = ("ndcg@5", "mrr", "precision@3")
MISSING_MESSAGE = ("No evaluation results yet. Generate them with "
                   "`venv-analysis\\Scripts\\python -m evaluation.run_evaluation --quick` "
                   "(see evaluation/README.md), then reload this page.")
MALFORMED_MESSAGE = ("The evaluation results file could not be read. Re-generate it with "
                     "`python -m evaluation.run_evaluation --quick` (see evaluation/README.md).")


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _valid(summary) -> bool:
    if not isinstance(summary, dict):
        return False
    methods = summary.get("methods")
    if not isinstance(methods, dict):
        return False
    for name in HEADLINE:
        metrics = methods.get(name, {}).get("metrics") if isinstance(methods.get(name), dict) else None
        if not isinstance(metrics, dict):
            return False
        for metric in HEADLINE_METRICS:
            item = metrics.get(metric)
            if not isinstance(item, dict) or not all(_number(item.get(k)) for k in ("mean", "ci_low", "ci_high")):
                return False
    return (isinstance(summary.get("tests", []), list) and isinstance(summary.get("dataset", {}), dict)
            and isinstance(summary.get("weights_default", {}), dict))


def load_summary(path: str) -> tuple[dict | None, str | None]:
    """(summary, None) when the file exists and has the expected shape, else (None, friendly message)."""
    if not path or not os.path.isfile(path):
        return None, MISSING_MESSAGE
    try:
        with open(path, encoding="utf-8") as f:
            summary = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError):
        return None, MALFORMED_MESSAGE
    if not _valid(summary):
        return None, MALFORMED_MESSAGE
    return summary, None


def available_charts(summary: dict, static_folder: str) -> list[dict]:
    """Charts listed in the summary that actually exist in app/static/evaluation/."""
    titles = {
        "method_comparison": "Method comparison with 95% confidence intervals",
        "interests_sweep": "Changing the interests weight",
        "weight_vectors": "Default weights among random weight vectors",
        "missing_data": "Hiding interests and education",
        "route_time_split": "Route factor: place vs time split",
    }
    charts = []
    for key, filename in (summary.get("charts") or {}).items():
        if not isinstance(filename, str) or "/" in filename or "\\" in filename or not filename.endswith(".png"):
            continue
        if os.path.isfile(os.path.join(static_folder, "evaluation", filename)):
            charts.append({"key": key, "title": titles.get(key, key), "filename": f"evaluation/{filename}"})
    return charts
