"""Sanity checks of the generated data, BEFORE any model exists.

    venv-analysis\\Scripts\\python -m ai_lab.sanity

Why: if the data does not behave as the data-generating model says (for example education turns out to be related
to the outcome), every later result would be about a bug, not about the model. The numbers printed here are copied
into docs/ai/DATA_GENERATING_MODEL.md.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from ai_lab.dictionary import EVIDENCE_COLUMNS

DATA_DIR = Path(__file__).resolve().parent / "data"
NUMERIC = ["shared_interest_count", "jaccard", "detour_min", "arrival_gap_min", "arrival_gap_abs_min", "peak_flag",
           "hour_of_day", "education_match", "ride_distance_km"]


def load_pairs(data_dir: Path = DATA_DIR) -> pd.DataFrame:
    return pd.read_csv(data_dir / "pairs.csv")


def correlations_with_good(pairs: pd.DataFrame) -> dict:
    """Point-biserial correlation (Pearson with a 0/1 outcome) of each numeric evidence column, on the rows where
    the value is shown. Missing values are left out, never filled in."""
    result = {}
    for name in NUMERIC:
        shown = pairs[[name, "good"]].dropna()
        r, p = stats.pearsonr(shown[name], shown["good"])
        result[name] = {"r": round(float(r), 4), "p": float(f"{p:.3g}"), "n": int(len(shown))}
    return result


def good_rate_by_conversation(pairs: pd.DataFrame) -> dict:
    return {k: round(float(v), 4) for k, v in pairs.groupby("conversation_pair")["good"].mean().items()}


def education_control(pairs: pd.DataFrame) -> dict:
    """The control: education has NO true effect, so good should not depend on education_match. A chi-square test
    of independence on the rows where education is shown."""
    shown = pairs.dropna(subset=["education_match"])
    table = pd.crosstab(shown["education_match"], shown["good"])
    chi2, p, _, _ = stats.chi2_contingency(table)
    rates = shown.groupby("education_match")["good"].mean()
    return {"n": int(len(shown)), "good_rate_if_match_0": round(float(rates.loc[0]), 4),
            "good_rate_if_match_1": round(float(rates.loc[1]), 4),
            "difference": round(float(rates.loc[1] - rates.loc[0]), 4), "chi2": round(float(chi2), 3),
            "p": round(float(p), 4)}


def missingness(pairs: pd.DataFrame) -> dict:
    return {name: round(float(pairs[name].isna().mean()), 4) for name in EVIDENCE_COLUMNS}


def candidates_per_scenario(pairs: pd.DataFrame) -> dict:
    sizes = pairs.groupby(["split", "scenario_id"]).size()
    return {split: {"scenarios": int(len(s)), "median": float(s.median()), "min": int(s.min()), "max": int(s.max())}
            for split, s in sizes.groupby(level=0)}


def report(data_dir: Path = DATA_DIR) -> dict:
    pairs = load_pairs(data_dir)
    return {
        "rows": int(len(pairs)), "positive_rate": round(float(pairs["good"].mean()), 4),
        "positive_rate_by_split": {k: round(float(v), 4) for k, v in pairs.groupby("split")["good"].mean().items()},
        "rating_share": {int(k): round(float(v), 4) for k, v in pairs["rating"].value_counts(normalize=True)
                         .sort_index().items()},
        "correlation_with_good": correlations_with_good(pairs),
        "good_rate_by_conversation_pair": good_rate_by_conversation(pairs),
        "education_control": education_control(pairs),
        "missing_share": missingness(pairs),
        "candidates_per_scenario": candidates_per_scenario(pairs),
        "people_per_split": {split: {"riders": int(part["rider_id"].nunique()),
                                     "drivers": int(part["driver_id"].nunique())}
                             for split, part in pairs.groupby("split")},
        "detour_min_mean": round(float(pairs["detour_min"].mean()), 2),
        "arrival_gap_abs_mean": round(float(pairs["arrival_gap_abs_min"].mean()), 2),
        "peak_share": round(float(pairs["peak_flag"].mean()), 4),
        "both_shown_jaccard_mean": round(float(np.nanmean(pairs["jaccard"])), 4),
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=1))
