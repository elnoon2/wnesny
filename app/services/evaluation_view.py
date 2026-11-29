"""Read the evaluation summaries for the Results dashboard and the AI demo. Standard library only (json), never
NumPy or pandas.

The Results dashboard shows the one-time final run on the test split (protocol v1.2): app/static/evaluation/
final_summary.json, written by `python -m ai_lab.export_dashboard` from ai_lab/results/final_results.json.
"""

import json
import os

MISSING_MESSAGE = ("No final results yet. They come from the one-time test run (ai_lab/final_run.py); copy them for "
                   "this page with `venv-analysis\\Scripts\\python -m ai_lab.export_dashboard`, then reload.")
MALFORMED_MESSAGE = ("The final results file could not be read. Copy it again with "
                     "`venv-analysis\\Scripts\\python -m ai_lab.export_dashboard`.")
RANKING_METRICS = ("ndcg3", "mrr", "precision3")


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _valid(summary) -> bool:
    """The shape the dashboard needs: a hypothesis verdict, the comparisons and the ranking table with numbers."""
    if not isinstance(summary, dict) or summary.get("kind") != "wnesny-final-results":
        return False
    if not isinstance(summary.get("h1"), dict) or not isinstance(summary.get("comparisons"), list):
        return False
    ranking = summary.get("ranking")
    if not isinstance(ranking, list) or not ranking:
        return False
    for row in ranking:
        for metric in RANKING_METRICS:
            item = row.get(metric) if isinstance(row, dict) else None
            if not isinstance(item, dict) or not all(_number(item.get(k)) for k in ("mean", "ci_low", "ci_high")):
                return False
    return True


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


def chart_path(summary: dict, key: str, static_folder: str) -> str | None:
    """The static path of a chart named in the summary, only if the file exists and the name is a plain PNG path."""
    filename = (summary.get("charts") or {}).get(key)
    if not isinstance(filename, str) or ".." in filename or not filename.startswith("evaluation/") \
            or not filename.endswith(".png"):
        return None
    return filename if os.path.isfile(os.path.join(static_folder, filename)) else None


def load_json(path: str, required_keys=()) -> tuple[dict | None, str | None]:
    """A generated evaluation summary (pricing, interests) or a friendly message. Standard json only."""
    if not path or not os.path.isfile(path):
        return None, ("No results yet. Generate them with the commands in the README (Evaluation), then reload "
                      "this page.")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError):
        return None, "The results file could not be read. Generate it again (see the README)."
    if not isinstance(data, dict) or any(key not in data for key in required_keys):
        return None, "The results file could not be read. Generate it again (see the README)."
    return data, None
