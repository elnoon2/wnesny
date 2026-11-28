"""The outcome: how good a trip would be, from an INDEPENDENT latent model (not the app's matching weights).

    u = b0 + b1*jaccard + b2*detour + b3*peak + b4*|gap| + b5*conversation_match
        + b6*both_talkative*jaccard + b7*education_match + driver_effect + rider_effect + noise
    rating = 1 + number of cut-points below u           good = rating >= 4

The TRUE values go in here. What the model will later SEE is masked separately (generate.py), and masking never
changes these numbers.
"""

import numpy as np
import pandas as pd

from ai_lab.config import Config


def jaccard(first: tuple, second: tuple) -> float:
    """|A and B| / |A or B|; 0 when both are empty."""
    a, b = set(first), set(second)
    return len(a & b) / len(a | b) if a | b else 0.0


def conversation_pair(rider: str, driver: str) -> str:
    """The three cases the app distinguishes: same preference, one is "depends", talkative with quiet."""
    if rider == driver:
        return "same"
    if "depends" in (rider, driver):
        return "one_depends"
    return "talkative_quiet"


CONVERSATION_MATCH = {"same": 1.0, "one_depends": 0.5, "talkative_quiet": 0.0}


def education_match(rider, driver) -> int:
    """1 if the two people have the same field of study or the same institution (true value, before masking)."""
    return int(rider.field_of_study == driver.field_of_study or rider.institution == driver.institution)


def latent_without_intercept(truth: pd.DataFrame, cfg: Config) -> np.ndarray:
    """Every term of u except b0, as one NumPy array (one value per pair)."""
    return (cfg.coef("b1_jaccard") * truth["true_jaccard"]
            + cfg.coef("b2_detour") * truth["detour_min"]
            + cfg.coef("b3_peak") * truth["peak_flag"]
            + cfg.coef("b4_abs_gap") * truth["arrival_gap_abs_min"]
            + cfg.coef("b5_conversation") * truth["conversation_match"]
            + cfg.coef("b6_talkative_x_jaccard") * truth["both_talkative"] * truth["true_jaccard"]
            + cfg.coef("b7_education") * truth["true_education_match"]
            + truth["driver_effect"] + truth["rider_effect"] + truth["noise"]).to_numpy()


def calibrate_intercept(partial_u: np.ndarray, cfg: Config) -> float:
    """b0 such that the share of good trips (u above the 3rd cut-point) equals positive_rate_target.

    Closed form: shift u so that the (1 - target) quantile sits exactly on the cut-point. One line, no search.
    """
    good_cut = cfg.rating_cutpoints[2]
    return float(good_cut - np.quantile(partial_u, 1 - cfg.positive_rate_target))


def ratings(latent_u: np.ndarray, cfg: Config) -> np.ndarray:
    """Ordinal 1..5: one star plus one for every cut-point that u is above."""
    cuts = np.array(cfg.rating_cutpoints)
    return 1 + (latent_u[:, None] > cuts[None, :]).sum(axis=1)
