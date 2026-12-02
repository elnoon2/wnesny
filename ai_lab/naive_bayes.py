"""Training Naive Bayes by hand: bins from the training split, Laplace-smoothed likelihood tables, the parameter file.

Scoring is NOT reimplemented here: score_frame calls app.ai.naive_bayes.predict for every row, so the app and the
experiments use one and the same scoring code (a test checks the numbers are identical).

The learning core (fit bins, count, smooth) is the short block between the two rulers below.
"""

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from ai_lab import model_config as mc
from app.ai import naive_bayes as app_nb

PARAMS_PATH = app_nb.PARAMS_PATH


def kind_of(variable: str) -> str:
    if variable in mc.COUNT_VARIABLES:
        return "count"
    return "category" if variable in mc.CATEGORY_VARIABLES else "quantile"


def labels_of(spec: dict, series: pd.Series) -> pd.Series:
    """The bin label of every row, or None where the value is missing (missing is never a bin)."""
    return series.map(lambda v: None if app_nb.is_missing(v) else app_nb.bin_of(spec, v))


# ---- learning core ----------------------------------------------------------------------------------------------


def fit_spec(variable: str, train_values: pd.Series) -> dict:
    """How to bin one variable, learned from the TRAINING rows only (missing values left out)."""
    present = train_values.dropna()
    kind = kind_of(variable)
    if kind == "quantile":
        steps = np.arange(1, mc.N_QUANTILE_BINS) / mc.N_QUANTILE_BINS          # 0.2, 0.4, 0.6, 0.8
        edges = sorted({round(float(q), mc.EDGE_DECIMALS) for q in present.quantile(steps)})
        return {"kind": "quantile", "edges": edges, "levels": [f"b{i}" for i in range(len(edges) + 1)]}
    if kind == "count":
        return {"kind": "count", "cap": mc.COUNT_CAP,
                "levels": [str(i) for i in range(mc.COUNT_CAP)] + [f"{mc.COUNT_CAP}+"]}
    spec = {"kind": "category"}
    spec["levels"] = sorted({app_nb.bin_of(spec, v) for v in present})
    return spec


def likelihood_table(spec: dict, labels: pd.Series, good: pd.Series, alpha: float) -> dict:
    """P(bin | good) and P(bin | not good) with Laplace smoothing:
    (count of the bin in the class + alpha) / (rows of the class where the variable is present + alpha * K)."""
    present = labels.notna()
    k = len(spec["levels"])
    table = dict(spec)
    for outcome, key in ((1, "good"), (0, "not_good")):
        in_class = labels[present & (good == outcome)]
        n = len(in_class)
        counts = in_class.value_counts()
        table[f"p_{key}"] = {level: (int(counts.get(level, 0)) + alpha) / (n + alpha * k) for level in spec["levels"]}
        table[f"floor_{key}"] = alpha / (n + alpha * k)        # for a bin never seen in training
    return table


def train(train_rows: pd.DataFrame, variables: list[str], alpha: float, meta: dict) -> dict:
    """The full parameter dictionary (with its checksum) for the given evidence variables."""
    good = train_rows["good"]
    tables = {}
    for name in variables:
        spec = fit_spec(name, train_rows[name])
        tables[name] = likelihood_table(spec, labels_of(spec, train_rows[name]), good, alpha)
    params = {"format": app_nb.FORMAT, "protocol_version": mc.PROTOCOL_VERSION, **meta, "alpha": alpha,
              "evidence": list(variables), "prior_good": float(good.mean()), "variables": tables,
              "explanation_threshold": mc.EXPLANATION_THRESHOLD}
    params["checksum"] = app_nb.checksum(params)
    return params


# ---- end of the learning core -----------------------------------------------------------------------------------


def mutual_information(labels: pd.Series, good: pd.Series) -> float:
    """I(bin; good) in nats on the rows where the variable is present: sum of p(b,y) log(p(b,y) / (p(b) p(y)))."""
    present = labels.notna()
    joint = pd.crosstab(labels[present], good[present], normalize=True)
    p_bin, p_y = joint.sum(axis=1), joint.sum(axis=0)
    total = 0.0
    for b in joint.index:
        for y in joint.columns:
            p = joint.loc[b, y]
            if p > 0:
                total += p * math.log(p / (p_bin[b] * p_y[y]))
    return total


def select_primary(train_rows: pd.DataFrame) -> tuple[list[str], dict]:
    """Protocol v1.1 section 5: one variable per concept, by mutual information on TRAIN (ties: first of the pair).
    Returns the primary variables in dictionary order and the mutual-information table."""
    table, chosen = {}, set(mc.ALWAYS_IN_PRIMARY)
    for first, second in mc.REDUNDANT_PAIRS:
        for name in (first, second):
            spec = fit_spec(name, train_rows[name])
            table[name] = mutual_information(labels_of(spec, train_rows[name]), train_rows["good"])
        chosen.add(first if table[first] >= table[second] else second)
    return [name for name in mc.FULL_EVIDENCE if name in chosen], table


def score_frame(params: dict, rows: pd.DataFrame) -> pd.DataFrame:
    """log_odds and probability of every row, through the APP's predict (one scoring implementation)."""
    predictions = [app_nb.predict(params, record) for record in rows[params["evidence"]].to_dict("records")]
    return pd.DataFrame({"log_odds": [p.log_odds for p in predictions],
                         "probability": [p.probability for p in predictions]}, index=rows.index)


def text_sha256(path: Path) -> str:
    """SHA-256 of a text file with line endings normalised, so a Windows checkout gives the same value."""
    text = Path(path).read_text(encoding="utf-8").replace("\r\n", "\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def params_text(params: dict) -> str:
    """The exact file text: sorted keys, two-space indent, '\\n' endings, so training twice gives the same bytes."""
    return json.dumps(params, sort_keys=True, indent=2) + "\n"


def write_params(params: dict, path: Path = PARAMS_PATH) -> Path:
    Path(path).write_text(params_text(params), encoding="utf-8", newline="\n")
    return Path(path)
