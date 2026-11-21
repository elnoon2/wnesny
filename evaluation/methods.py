"""Ranking methods compared in the evaluation. All rank the SAME filtered candidates.

The engine's logic is reused from app.services.matching_service (pure functions only):
hard filters (passes_hard_filters), factor scores (factor_scores), weighting (combine), sort order (ranking_key)
and the route/time recombination (route_score). Nothing here re-implements scoring.
"""

import random
from dataclasses import dataclass

from app.services import matching_service as ms

DEFAULT_WEIGHTS = {"interests": 0.45, "route": 0.25, "education": 0.20, "conversation": 0.10}
FACTORS = ("interests", "route", "education", "conversation")


def default_config(weights=None, split=0.75) -> ms.MatchConfig:
    """Mirrors the app's defaults in app/config.py (weights, split, detour, window, chat matrix)."""
    return ms.MatchConfig(weights=dict(weights or DEFAULT_WEIGHTS), split=split, max_detour_m=3000,
                          time_window_min=120, max_reasons=3, low_score=35)


@dataclass
class Candidate:
    ride: object
    scores: dict  # factor -> score or None (computed once with the default config)
    route_parts: dict  # spatial / text / time parts, to recombine the route factor with another split
    details: dict


@dataclass
class PreparedScenario:
    scenario: object
    candidates: list  # Candidate objects that PASS the hard filters
    removed: list  # (ride, reason) removed by the hard filters


def prepare(dataset, cfg: ms.MatchConfig | None = None) -> list:
    """Apply the engine's hard filters and compute every factor score once per (scenario, ride)."""
    cfg = cfg or default_config()
    prepared = []
    for scenario in dataset.scenarios:
        passenger = scenario.passenger
        kept, removed = [], []
        for ride in scenario.candidates:
            reason = ms.hard_filter_reason(ride.departure_time, ride.route_points, scenario.query, cfg)
            if reason:
                removed.append((ride, reason))
                continue
            scores, details = ms.factor_scores(passenger, passenger.interests, ride, ride.driver.interests,
                                               ride.route_points, scenario.query, cfg)
            kept.append(Candidate(ride, scores, details["route_parts"], details))
        prepared.append(PreparedScenario(scenario, kept, removed))
    return prepared


def score_with(candidate: Candidate, weights: dict, split: float | None = None) -> int | None:
    scores = candidate.scores
    if split is not None:
        parts = candidate.route_parts
        scores = dict(scores, route=ms.route_score(parts["spatial"], parts["text"], parts["time"], split))
    combined = ms.combine(scores, weights)
    return combined[0] if combined else None


def rank_by_weights(prepared: PreparedScenario, weights: dict, split: float | None = None) -> list:
    """Ride ids, best first, using the app's own ranking order."""
    scored = [(score_with(c, weights, split), c.ride) for c in prepared.candidates]
    scored.sort(key=lambda item: ms.ranking_key(item[0], item[1].departure_time, item[1].id))
    return [ride.id for _, ride in scored]


def rank_random(prepared: PreparedScenario, seed: int) -> list:
    ids = [c.ride.id for c in prepared.candidates]
    random.Random(seed * 100_003 + prepared.scenario.id).shuffle(ids)
    return ids


def without(factor: str, weights=None) -> dict:
    return {f: w for f, w in (weights or DEFAULT_WEIGHTS).items() if f != factor}


def method_table() -> dict:
    """name -> (label, weights or None for random). Ablations drop one factor; combine() renormalises the rest."""
    table = {
        "random": ("Random ranking", None),
        "baseline": ("Baseline: route and time only", {"route": 1.0}),
        "engine": ("Wnesny engine (default weights)", dict(DEFAULT_WEIGHTS)),
        "equal_weights": ("Equal weights (0.25 each)", {f: 0.25 for f in FACTORS}),
    }
    for factor in FACTORS:
        table[f"no_{factor}"] = (f"Engine without {factor}", without(factor))
    return table


def rank_all(prepared_list: list, seed: int) -> dict:
    """method -> list of ranked id lists (one per scenario, same order as prepared_list)."""
    rankings = {}
    for name, (_, weights) in method_table().items():
        if weights is None:
            rankings[name] = [rank_random(p, seed) for p in prepared_list]
        else:
            rankings[name] = [rank_by_weights(p, weights) for p in prepared_list]
    return rankings
