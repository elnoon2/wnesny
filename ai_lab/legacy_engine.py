"""OLD ENGINE, KEPT ONLY AS A BASELINE. The site never imports this file.

These are the pure scoring functions of the retired weighted matching engine (formerly app/services/matching_service.py)
and the settings it ran with when the frozen evaluation protocol (v1.2) was written. They are kept unchanged so the
"weighted_engine_adapted" baseline in ai_lab/baselines.py, and with it the one-time final results, stay reproducible.
Do not tune or extend them: the site now matches with app/services/ai_matching.py (Naive Bayes + hard constraints).
"""

import math
from dataclasses import dataclass

# The MATCH_* settings of app/config.py at the time of the final run (they are also written into the results files).
CONFIG = {
    "weights": {"interests": 0.45, "route": 0.25, "education": 0.20, "conversation": 0.10, "field": 0.10},
    "split": 0.75,
    "chat_matrix": {"same": 1.0, "talkative_quiet": 0.2, "depends": 0.7},
}
DEFAULT_CHAT_MATRIX = CONFIG["chat_matrix"]


def interests_score(a, b) -> float | None:
    """Jaccard similarity of two collections of interest names."""
    a, b = {str(x).casefold() for x in a or ()}, {str(x).casefold() for x in b or ()}
    if not a or not b:
        return None
    return len(a & b) / len(a | b)


def chat_score(p1: str | None, p2: str | None, matrix: dict | None = None) -> float | None:
    if not p1 or not p2:
        return None
    matrix = matrix or DEFAULT_CHAT_MATRIX
    if p1 == p2:
        return matrix["same"]
    if "depends" in (p1, p2):
        return matrix["depends"]
    return matrix["talkative_quiet"]


@dataclass(frozen=True)
class SpatialResult:
    score: float | None
    pickup_m: float | None = None
    dropoff_m: float | None = None
    wrong_direction: bool = False


def route_score(spatial: SpatialResult | None, text: float | None, time: float | None, split: float) -> float | None:
    """R = split * place + (1 - split) * time when both exist, else whichever exists."""
    place = spatial.score if spatial is not None and spatial.score is not None else text
    if place is not None and time is not None:
        return split * place + (1 - split) * time
    return place if place is not None else time


def combine(scores: dict, weights: dict):
    """Weighted average over available factors, weights renormalised to sum to 1.

    Returns (score 0-100 as int, {factor: {score, weight_used, contribution}}) or None when nothing is available.
    """
    available = {f: s for f, s in scores.items() if s is not None and weights.get(f, 0) > 0}
    total_weight = sum(weights[f] for f in available)
    if not available or total_weight <= 0:
        return None
    breakdown = {}
    for factor, score in available.items():
        weight_used = weights[factor] / total_weight
        breakdown[factor] = {"score": score, "weight_used": weight_used, "contribution": score * weight_used * 100}
    # Round half up (Python's round() sends .5 to the even number), with a tiny epsilon against float noise.
    total = math.floor(sum(item["contribution"] for item in breakdown.values()) + 0.5 + 1e-9)
    return max(0, min(100, total)), breakdown
