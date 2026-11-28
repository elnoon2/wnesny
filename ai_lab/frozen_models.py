"""The frozen TRAIN-only logistic comparison models (protocol v1.2 section 6a): saved once, loaded by the final run.

Why save them: refitting them later would be "the same" only if nothing changed in between; a saved file with a
checksum in docs/ai/model_freeze.json proves the final run uses exactly what was frozen before the test split opened.
"""

import json
from pathlib import Path

import numpy as np

from ai_lab import baselines

LOGISTIC_PATH = Path(__file__).resolve().parent / "results" / "logistic_models_v1.json"
NAMES = (("logistic_regression", False), ("logistic_regression_interaction", True))


def overlap_variable(params: dict) -> str:
    return next(v for v in params["evidence"] if v in ("jaccard", "shared_interest_count"))


def fit_and_save(train_rows, params: dict, path: Path = LOGISTIC_PATH) -> Path:
    """Fit both logistic models on TRAIN with the primary model's bins and write them as plain JSON."""
    models = {}
    for name, interaction in NAMES:
        fit = baselines.fit_logistic(train_rows, params, overlap_variable(params), interaction)
        models[name] = {"columns": fit["columns"], "coef": [float(v) for v in fit["coef"]], "method": fit["method"],
                        "overlap": fit["overlap"], "interaction": fit["interaction"]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(models, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return path


def load(path: Path = LOGISTIC_PATH) -> dict:
    """The saved models, with the coefficients back as NumPy arrays for baselines.logistic_scores."""
    models = json.loads(Path(path).read_text(encoding="utf-8"))
    for model in models.values():
        model["coef"] = np.asarray(model["coef"], dtype=float)
    return models
