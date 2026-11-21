"""Ranking metrics, computed per scenario (so paired tests are possible). Standard library only.

`ranked` is a list of item ids, best first. `grades` maps id -> graded relevance (0..3).
An item counts as relevant for precision / recall / MRR when its grade is >= RELEVANT_GRADE.
"""

import math

RELEVANT_GRADE = 2
METRICS = ("precision@3", "recall@3", "mrr", "ndcg@5", "best_rank")


def precision_at_k(ranked, grades, k=3) -> float:
    return sum(1 for item in ranked[:k] if grades.get(item, 0) >= RELEVANT_GRADE) / k


def recall_at_k(ranked, grades, k=3) -> float | None:
    relevant = sum(1 for g in grades.values() if g >= RELEVANT_GRADE)
    if relevant == 0:
        return None
    return sum(1 for item in ranked[:k] if grades.get(item, 0) >= RELEVANT_GRADE) / relevant


def mrr(ranked, grades) -> float:
    for position, item in enumerate(ranked, start=1):
        if grades.get(item, 0) >= RELEVANT_GRADE:
            return 1 / position
    return 0.0


def dcg(gains) -> float:
    return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(gains))


def ndcg_at_k(ranked, grades, k=5) -> float | None:
    ideal = dcg(sorted(grades.values(), reverse=True)[:k])
    if ideal == 0:
        return None
    return dcg([grades.get(item, 0) for item in ranked[:k]]) / ideal


def best_rank(ranked, grades) -> int | None:
    """1-based position of the first item with the highest grade present (lower is better)."""
    if not ranked:
        return None
    top = max(grades.get(item, 0) for item in ranked)
    return next(i for i, item in enumerate(ranked, start=1) if grades.get(item, 0) == top)


def evaluate(ranked, grades) -> dict:
    return {
        "precision@3": precision_at_k(ranked, grades, 3),
        "recall@3": recall_at_k(ranked, grades, 3),
        "mrr": mrr(ranked, grades),
        "ndcg@5": ndcg_at_k(ranked, grades, 5),
        "best_rank": best_rank(ranked, grades),
    }


def evaluable(grades_after_filter: dict) -> bool:
    """A scenario is used only if at least one remaining candidate is relevant (otherwise NDCG/recall are undefined)."""
    return any(g >= RELEVANT_GRADE for g in grades_after_filter.values())
