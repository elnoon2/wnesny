"""Batch assignment as a Constraint Optimisation Problem, solved by backtracking with MRV, forward checking and a
bound. Standard library only; no clock, no randomness: every tie has a fixed rule.

The problem
- Variables: the riders. Domain of a rider: its feasible candidates (already passed app.ai.constraints.check_all)
  plus UNMATCHED (None).
- Constraints: one rider per ride (one seat); one ride per rider (one value per variable); the trips of one driver do
  not overlap, neither with the driver's confirmed trips nor with each other (half-open [start, end): touching is
  allowed).
- Objective, lexicographic: (1) as many matched riders as possible, (2) then the largest sum of probabilities of the
  matched pairs. A plain CSP only asks "is there an assignment?"; we ask for the BEST one, so it is a Constraint
  Optimisation Problem. Unmatched riders are allowed (UNMATCHED is always in every domain), so a solution always
  exists.

Tie rules: riders by rider id; candidates by probability (high first), then ride id; UNMATCHED is tried last.
The limit is a NODE limit (a count of tried values), never a clock, so a run always gives the same answer.
The search starts from the greedy solution as its incumbent (protocol v1.2): stopping at the limit can never return
anything worse than greedy.
"""

from dataclasses import dataclass, field
from datetime import datetime

EPSILON = 1e-12           # two probability sums closer than this are treated as equal
UNMATCHED = None


@dataclass(frozen=True)
class Candidate:
    """One feasible (rider, ride) pair. probability = the model's P(good trip); [trip_start, trip_end) = the driver's
    new trip (departure to arrival at the destination, from app.ai.constraints.driver_interval)."""

    rider_id: str
    ride_id: str
    driver_id: str
    probability: float
    trip_start: datetime
    trip_end: datetime
    pickup_minutes: float = 0.0       # driver to pickup; only the nearest-driver baseline uses it


@dataclass(frozen=True)
class Instance:
    riders: tuple                      # rider ids
    candidates: dict                   # rider id -> tuple of Candidate
    driver_busy: dict = field(default_factory=dict)   # driver id -> tuple of confirmed (start, end) intervals


@dataclass(frozen=True)
class TraceEvent:
    kind: str                          # choose, try, remove, wipeout, backtrack, new_best, prune, incumbent, limit
    sentence: str


@dataclass(frozen=True)
class Solution:
    assignment: dict                   # rider id -> Candidate or None
    matched: int
    total_probability: float
    nodes_visited: int
    complete: bool
    optimal: bool
    trace: tuple = ()


# ---- Constraints between two choices ----------------------------------------------------------------------------


def overlaps(a_start, a_end, b_start, b_end) -> bool:
    """Half-open intervals overlap when each starts before the other ends; touching does not count."""
    return a_start < b_end and b_start < a_end


def conflict(a: Candidate, b: Candidate) -> bool:
    """Two choices cannot both be made: same ride (one seat), or same driver with overlapping trips."""
    if a.ride_id == b.ride_id:
        return True
    return a.driver_id == b.driver_id and overlaps(a.trip_start, a.trip_end, b.trip_start, b.trip_end)


def clashes_with_busy(candidate: Candidate, driver_busy: dict) -> bool:
    return any(overlaps(candidate.trip_start, candidate.trip_end, start, end)
               for start, end in driver_busy.get(candidate.driver_id, ()))


def value_order(candidates) -> list:
    """Best first: probability high to low, then ride id."""
    return sorted(candidates, key=lambda c: (-c.probability, c.ride_id))


def initial_domains(instance: Instance) -> dict:
    """The real candidates of every rider, minus those that clash with the driver's confirmed trips (a unary
    constraint, checked once)."""
    domains = {}
    for rider in sorted(instance.riders):
        usable = [c for c in instance.candidates.get(rider, ()) if not clashes_with_busy(c, instance.driver_busy)]
        domains[rider] = value_order(usable)
    return domains


def score(assignment: dict) -> tuple:
    """(matched riders, sum of probabilities): compared lexicographically."""
    chosen = [c for c in assignment.values() if c is not None]
    return len(chosen), sum(c.probability for c in chosen)


def better(a: tuple, b: tuple) -> bool:
    """Is objective a strictly better than b? More matched riders wins; then a larger probability sum."""
    return a[0] > b[0] or (a[0] == b[0] and a[1] > b[1] + EPSILON)


# ---- Greedy: the incumbent and a baseline ------------------------------------------------------------------------


def greedy(instance: Instance) -> dict:
    """Take pairs by descending probability (ties: ride id, then rider id), skipping a pair whose rider is matched or
    that conflicts with a pair already taken. Never breaks a constraint."""
    domains = initial_domains(instance)
    pairs = sorted((c for r in domains for c in domains[r]), key=lambda c: (-c.probability, c.ride_id, c.rider_id))
    assignment = {r: UNMATCHED for r in domains}
    taken = []
    for c in pairs:
        if assignment[c.rider_id] is None and not any(conflict(c, t) for t in taken):
            assignment[c.rider_id] = c
            taken.append(c)
    return assignment


# ---- The search core --------------------------------------------------------------------------------------------


class Search:
    """Backtracking with MRV, forward checking and branch and bound. State lives here so the core stays short."""

    def __init__(self, instance: Instance, node_limit: int, trace: bool):
        self.domains = initial_domains(instance)
        self.node_limit, self.nodes, self.stopped = node_limit, 0, False
        self.best = greedy(instance)
        self.best_score = score(self.best)
        self.events = [] if trace else None
        self.log("incumbent", f"Start from the greedy solution: {self.best_score[0]} matched, "
                              f"total {self.best_score[1]:.2f}.")

    def log(self, kind: str, sentence: str) -> None:
        if self.events is not None:
            self.events.append(TraceEvent(kind, sentence))

    def choose_rider(self, assignment: dict, domains: dict) -> str:
        """MRV: the unassigned rider with the fewest remaining candidates; ties by rider id."""
        rider = min((r for r in domains if r not in assignment), key=lambda r: (len(domains[r]), r))
        self.log("choose", f"MRV picks rider {rider}: {len(domains[rider])} option(s) left.")
        return rider

    def bound(self, assignment: dict, domains: dict) -> tuple:
        """Optimistic best of this branch, from two limits that both hold for any completion:
        - each open rider gets at most one ride, worth at most its best remaining candidate;
        - each remaining ride gets at most one rider, worth at most its best remaining candidate.
        So: extra matches <= min(open riders, distinct rides), extra probability <= the smaller of the two sums.
        The true best of the branch can never be higher, so pruning on it never loses the optimum."""
        matched, total = score(assignment)
        open_riders = [r for r in domains if r not in assignment and domains[r]]
        best_of_ride = {}
        for rider in open_riders:
            for c in domains[rider]:
                best_of_ride[c.ride_id] = max(best_of_ride.get(c.ride_id, 0.0), c.probability)
        by_rider = sum(domains[r][0].probability for r in open_riders)
        extra = min(len(open_riders), len(best_of_ride))
        return matched + extra, total + min(by_rider, sum(best_of_ride.values()))

    def forward_check(self, chosen: Candidate, domains: dict, assignment: dict) -> dict:
        """Remove every candidate that conflicts with the choice from the OTHER open riders. A rider left with no
        candidate is a 'wipe-out': not a dead end (UNMATCHED is always possible), the bound decides."""
        reduced = {}
        for r, options in domains.items():
            if r in assignment or r == chosen.rider_id:
                reduced[r] = options
                continue
            kept = [c for c in options if not conflict(chosen, c)]
            if len(kept) < len(options):
                self.log("remove", f"Forward checking removes {len(options) - len(kept)} option(s) of rider {r}.")
                if options and not kept:
                    self.log("wipeout", f"Rider {r} has no option left and can only stay unmatched.")
            reduced[r] = kept
        return reduced

    def search(self, assignment: dict, domains: dict) -> None:
        if len(assignment) == len(domains):
            if better(score(assignment), self.best_score):
                self.best, self.best_score = dict(assignment), score(assignment)
                self.log("new_best", f"New best: {self.best_score[0]} matched, total {self.best_score[1]:.2f}.")
            return
        if not better(self.bound(assignment, domains), self.best_score):
            self.log("prune", "Bound: this branch cannot beat the best solution; prune.")
            return
        rider = self.choose_rider(assignment, domains)
        for value in domains[rider] + [UNMATCHED]:
            if self.nodes >= self.node_limit:
                self.stopped = True
                self.log("limit", "Node limit reached; keep the best solution found so far.")
                return
            self.nodes += 1
            self.log("try", f"Try rider {rider} with ride {value.ride_id} (p = {value.probability:.2f})."
                     if value else f"Try rider {rider} unmatched.")
            assignment[rider] = value
            next_domains = domains if value is None else self.forward_check(value, domains, assignment)
            self.search(assignment, next_domains)
            del assignment[rider]
            self.log("backtrack", f"Back from rider {rider}: try its next option.")
            if self.stopped:
                return


def solve(instance: Instance, node_limit: int, trace: bool = False) -> Solution:
    """The best assignment found within node_limit tried values. complete and optimal are True only if the search
    finished (then the bound proves no better assignment exists)."""
    run = Search(instance, node_limit, trace)
    run.search({}, run.domains)
    matched, total = run.best_score
    return Solution(assignment={r: run.best.get(r) for r in sorted(instance.riders)}, matched=matched,
                    total_probability=total, nodes_visited=run.nodes, complete=not run.stopped,
                    optimal=not run.stopped, trace=tuple(run.events or ()))


def violations(assignment: dict, instance: Instance) -> int:
    """How many chosen pairs break a constraint (a second rider on a ride, overlapping trips of one driver, a clash
    with a confirmed trip, or a pair that is not one of the rider's candidates)."""
    chosen = [c for c in assignment.values() if c is not None]
    bad = sum(1 for c in chosen if c not in instance.candidates.get(c.rider_id, ()) or
              clashes_with_busy(c, instance.driver_busy))
    bad += sum(1 for i, a in enumerate(chosen) for b in chosen[i + 1:] if conflict(a, b))
    return bad
