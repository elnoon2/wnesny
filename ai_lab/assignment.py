"""References and baselines for batch assignment (analysis and tests only; the app never imports this).

- hungarian: the exact reference for instances WITHOUT same-driver overlaps (scipy.optimize.linear_sum_assignment).
- brute_force: tries every assignment; for tiny instances, including same-driver overlaps.
- greedy (app.ai.csp.greedy), random, nearest driver, independent top choice: the baselines.
All return an assignment dict {rider id: Candidate or None}; score it with app.ai.csp.score.
"""

import itertools

import numpy as np
from scipy.optimize import linear_sum_assignment

from app.ai import csp


def has_same_driver_pairs(instance: csp.Instance) -> bool:
    """True if one driver has two different rides among the candidates (then overlaps are possible and the
    Hungarian method does not model the problem)."""
    rides_of = {}
    for options in instance.candidates.values():
        for c in options:
            rides_of.setdefault(c.driver_id, set()).add(c.ride_id)
    return any(len(rides) > 1 for rides in rides_of.values()) or bool(instance.driver_busy)


def hungarian(instance: csp.Instance) -> dict:
    """The lexicographic optimum as ONE linear assignment.

    Rows = riders. Columns = rides, then one 'unmatched' column per rider.
    cost(rider, ride) = -(M + probability) if the pair is feasible, BIG otherwise; cost(rider, own unmatched) = 0;
    cost(rider, someone else's unmatched) = BIG.

    Why M = (number of riders) + 1 makes the objective lexicographic: an assignment with k matched riders and
    probability sum S costs -(k * M + S), and 0 <= S <= k < M. Compare k + 1 matched (sum S') with k matched (sum S):
    the difference in cost is (k * M + S) - ((k + 1) * M + S') = -(M + S' - S) <= -(M - S) <= -(M - k) < 0.
    So one more matched rider always lowers the cost, whatever the probabilities; with equal k, the larger S has the
    lower cost. Minimising the cost is therefore "most matched riders first, then the largest sum". BIG is never
    chosen because a 0-cost unmatched column is always available to every rider.

    Only valid WITHOUT same-driver overlaps (it knows nothing about driver intervals); check has_same_driver_pairs.
    """
    riders = sorted(instance.riders)
    rides = sorted({c.ride_id for r in riders for c in instance.candidates.get(r, ())})
    m = len(riders) + 1.0
    big = 1e6 * m
    cost = np.full((len(riders), len(rides) + len(riders)), big)
    lookup = {}
    for i, rider in enumerate(riders):
        cost[i, len(rides) + i] = 0.0
        for c in instance.candidates.get(rider, ()):
            j = rides.index(c.ride_id)
            cost[i, j] = -(m + c.probability)
            lookup[(i, j)] = c
    rows, cols = linear_sum_assignment(cost)
    assignment = {rider: None for rider in riders}
    for i, j in zip(rows, cols):
        if j < len(rides) and (i, j) in lookup:
            assignment[riders[i]] = lookup[(i, j)]
    return assignment


def brute_force(instance: csp.Instance) -> dict:
    """Every combination of one value (a candidate or None) per rider; keep the best one that breaks no constraint.
    Exponential: only for tiny instances."""
    riders = sorted(instance.riders)
    choices = [list(instance.candidates.get(r, ())) + [None] for r in riders]
    best, best_score = {r: None for r in riders}, (0, 0.0)
    for combination in itertools.product(*choices):
        assignment = dict(zip(riders, combination))
        if csp.violations(assignment, instance) == 0 and csp.better(csp.score(assignment), best_score):
            best, best_score = assignment, csp.score(assignment)
    return best


def first_come(instance: csp.Instance, preference) -> dict:
    """Riders in rider-id order each take their FIRST preferred candidate whose ride is still free (seat and rider
    rules only; same-driver overlaps are not checked, so they are counted as violations later)."""
    used, assignment = set(), {}
    for rider in sorted(instance.riders):
        assignment[rider] = None
        for c in preference(rider, list(instance.candidates.get(rider, ()))):
            if c.ride_id not in used:
                assignment[rider] = c
                used.add(c.ride_id)
                break
    return assignment


def random_assignment(instance: csp.Instance, seed: int) -> dict:
    """Each rider (in rider-id order) takes a random free candidate (seeded shuffle of its candidates)."""
    rng = np.random.default_rng(seed)
    return first_come(instance, lambda r, options: [options[i] for i in rng.permutation(len(options))])


def nearest_driver(instance: csp.Instance) -> dict:
    """Each rider takes the free candidate with the smallest driver-to-pickup time (ties by ride id)."""
    return first_come(instance, lambda r, options: sorted(options, key=lambda c: (c.pickup_minutes, c.ride_id)))


def independent_top_choice(instance: csp.Instance) -> dict:
    """Each rider wants only its OWN best candidate; conflicts are first come, first served in rider-id order, and a
    rider who loses its top choice stays unmatched. Shows why riders cannot each pick their best on their own."""
    used, assignment = set(), {}
    for rider in sorted(instance.riders):
        options = csp.value_order(instance.candidates.get(rider, ()))
        top = options[0] if options else None
        assignment[rider] = top if top is not None and top.ride_id not in used else None
        if assignment[rider] is not None:
            used.add(top.ride_id)
    return assignment
