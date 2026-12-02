"""The comparison methods of protocol v1.1 section 5. Every function returns ONE score per candidate row (higher ranks
first), so all methods go through the same ranking code in metrics.py.
"""

import warnings

import numpy as np
import pandas as pd

from ai_lab import model_config as mc
from ai_lab.naive_bayes import labels_of

# ---- Simple rules -----------------------------------------------------------------------------------------------


def random_scores(rows: pd.DataFrame) -> pd.Series:
    """Seeded random numbers: scenario number k (in sorted scenario order) uses seed 2026 + k, its candidates are
    taken in ride_id order. Same data, same scores."""
    scores = pd.Series(0.0, index=rows.index)
    for k, (_, part) in enumerate(rows.groupby("scenario_id", sort=True)):
        ordered = part.sort_values("ride_id").index
        scores.loc[ordered] = np.random.default_rng(mc.SEED + k).random(len(ordered))
    return scores


def nearest_scores(rows: pd.DataFrame) -> pd.Series:
    """Nearest driver: the smallest driver-to-pickup travel time ranks first."""
    return -rows["driver_to_pickup_min"]


def route_time_scores(rows: pd.DataFrame) -> pd.Series:
    """Route and time (the H1 baseline): smallest detour first, ties by smallest absolute arrival gap. Turned into
    one score: minus the candidate's position in that order inside its scenario."""
    ordered = rows.sort_values(["scenario_id", "detour_min", "arrival_gap_abs_min", "ride_id"], kind="mergesort")
    position = ordered.groupby("scenario_id").cumcount()
    return -position.reindex(rows.index).astype(float)


# ---- The weighted engine, adapted to model units ----------------------------------------------------------------


def engine_config() -> dict:
    """The old engine's settings, frozen in ai_lab/legacy_engine.py (they are written into the results file)."""
    from ai_lab import legacy_engine
    return {"weights": dict(legacy_engine.CONFIG["weights"]), "split": legacy_engine.CONFIG["split"],
            "chat_matrix": dict(legacy_engine.CONFIG["chat_matrix"])}


def place_score(detour_min: float) -> float:
    """Model-units place score: 1 - detour / 10, clipped to 0..1 (protocol v1.1)."""
    return float(min(1.0, max(0.0, 1 - detour_min / 10)))


def time_score(gap_min: float) -> float:
    """Model-units time score: 1 - |gap| / 15, clipped to 0..1 (protocol v1.1)."""
    return float(min(1.0, max(0.0, 1 - abs(gap_min) / 15)))


def split_interests(text) -> list[str]:
    """';'-separated interests; an empty or missing cell means the interests are hidden (factor skipped)."""
    return [] if not isinstance(text, str) or not text else text.split(";")


def engine_score(row, cfg: dict) -> float:
    """The old engine's pure functions (ai_lab/legacy_engine.py) on the visible evidence: interests_score, chat_score, route_score, combine.
    Education: 1 -> 1.0, 0 -> 0.0, missing skipped. The preferred-field factor does not exist here (skipped).
    A pair with no factor at all scores -1, below every real score."""
    from ai_lab import legacy_engine as ms
    education = None if pd.isna(row.education_match) else float(row.education_match)
    scores = {
        "interests": ms.interests_score(split_interests(row.rider_interests_shown),
                                        split_interests(row.driver_interests)),
        "route": ms.route_score(ms.SpatialResult(place_score(row.detour_min)), None, time_score(row.arrival_gap_min),
                                cfg["split"]),
        "education": education,
        "conversation": ms.chat_score(row.rider_conversation, row.driver_conversation, cfg["chat_matrix"]),
        "field": None,
    }
    combined = ms.combine(scores, cfg["weights"])
    return -1.0 if combined is None else float(combined[0])


def weighted_engine_scores(rows: pd.DataFrame, cfg: dict) -> pd.Series:
    return pd.Series([engine_score(row, cfg) for row in rows.itertuples()], index=rows.index)


# ---- Logistic regression (comparison only, never deployed) ------------------------------------------------------


def both_talkative(rows: pd.DataFrame) -> pd.Series:
    return ((rows["rider_conversation"] == "talkative") & (rows["driver_conversation"] == "talkative")).astype(int)


def design(rows: pd.DataFrame, params: dict, overlap: str, interaction: bool, columns=None) -> pd.DataFrame:
    """One-hot bins of the primary variables with an explicit "missing" level (no imputed value), the first level of
    each variable left out as the reference, plus an intercept. With interaction=True: one column per overlap bin
    times both-talkative, 0 where the overlap is missing."""
    parts = []
    for name in params["evidence"]:
        labels = labels_of(params["variables"][name], rows[name]).fillna("missing")
        parts.append(pd.get_dummies(labels, prefix=name, dtype=float))
    frame = pd.concat(parts, axis=1)
    if interaction:
        overlap_bins = labels_of(params["variables"][overlap], rows[overlap])
        talk = both_talkative(rows)
        for level in params["variables"][overlap]["levels"]:
            frame[f"talk_x_{overlap}_{level}"] = ((overlap_bins == level) & (talk == 1)).astype(float)
    if columns is None:
        references = [f"{name}_{params['variables'][name]['levels'][0]}" for name in params["evidence"]]
        references.append(f"talk_x_{overlap}_{params['variables'][overlap]['levels'][0]}")
        columns = sorted(c for c in frame.columns if c not in references)
    frame = frame.reindex(columns=columns, fill_value=0.0)
    frame.insert(0, "intercept", 1.0)
    return frame


def fit_logistic(train_rows: pd.DataFrame, params: dict, overlap: str, interaction: bool) -> dict:
    """statsmodels Logit; if it does not converge or separates, the fixed ridge of the protocol
    (GLM fit_regularized, alpha = 0.01, L1_wt = 0). Returns the columns, the coefficients and how it was fitted."""
    import statsmodels.api as sm
    x = design(train_rows, params, overlap, interaction)
    y = train_rows["good"].to_numpy()
    method = "maximum likelihood"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            result = sm.Logit(y, x).fit(disp=0, maxiter=200)
            ok = bool(result.mle_retvals.get("converged", False)) and not caught
        except Exception:                                   # perfect separation raises in statsmodels
            ok = False
    if not ok:
        method = f"ridge (alpha={mc.RIDGE_ALPHA}, L1_wt=0)"
        result = sm.GLM(y, x, family=sm.families.Binomial()).fit_regularized(alpha=mc.RIDGE_ALPHA, L1_wt=0)
    return {"columns": list(x.columns[1:]), "coef": np.asarray(result.params, dtype=float), "method": method,
            "overlap": overlap, "interaction": interaction}


def logistic_scores(rows: pd.DataFrame, params: dict, model: dict) -> pd.Series:
    x = design(rows, params, model["overlap"], model["interaction"], columns=model["columns"])
    return pd.Series(1 / (1 + np.exp(-(x.to_numpy() @ model["coef"]))), index=rows.index)
