"""Tests for the batch-assignment solver (app/ai/csp.py). The solver tests need only the standard library; the
comparisons with the Hungarian method and brute force need SciPy and NumPy (skipped without them).
"""

import ast
import random
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.ai import csp

T0 = datetime(2030, 3, 4, 8, 0)
PROJECT = Path(__file__).resolve().parents[1]


def cand(rider, ride, p, driver=None, start=0, minutes=40):
    begin = T0 + timedelta(minutes=start)
    return csp.Candidate(rider, ride, driver or f"drv-{ride}", p, begin, begin + timedelta(minutes=minutes))


def instance(candidates, busy=None):
    riders = tuple(sorted({c.rider_id for c in candidates} | set()))
    grouped = {r: tuple(c for c in candidates if c.rider_id == r) for r in riders}
    return csp.Instance(riders, grouped, busy or {})


def teaching():
    # Rider 1: A 0.95, B 0.85; Rider 2: A 0.90; Rider 3: B 0.92, C 0.80. Every other pair is infeasible.
    return instance([cand("R1", "A", 0.95), cand("R1", "B", 0.85), cand("R2", "A", 0.90),
                     cand("R3", "B", 0.92), cand("R3", "C", 0.80)])


def rides_of(assignment):
    return {r: (c.ride_id if c else None) for r, c in assignment.items()}


# ---- The teaching example ---------------------------------------------------------------------------------------


def test_greedy_leaves_rider_2_unmatched():
    # Greedy takes 0.95 (R1-A), then 0.92 (R3-B); R2's only ride A is gone: 2 matched, 0.95 + 0.92 = 1.87.
    result = csp.greedy(teaching())
    assert rides_of(result) == {"R1": "A", "R2": None, "R3": "B"}
    assert csp.score(result) == (2, pytest.approx(1.87))


def test_solver_matches_all_three():
    # R2-A, R1-B, R3-C: 3 matched, 0.90 + 0.85 + 0.80 = 2.55
    solution = csp.solve(teaching(), node_limit=100_000)
    assert rides_of(solution.assignment) == {"R1": "B", "R2": "A", "R3": "C"}
    assert (solution.matched, solution.total_probability) == (3, pytest.approx(2.55))
    assert solution.complete and solution.optimal


def test_trace_shows_mrv_starts_with_rider_2():
    solution = csp.solve(teaching(), node_limit=100_000, trace=True)
    first_choice = next(e for e in solution.trace if e.kind == "choose")
    assert first_choice.sentence == "MRV picks rider R2: 1 option(s) left."
    kinds = {e.kind for e in solution.trace}
    assert {"incumbent", "choose", "try", "remove", "new_best", "backtrack"} <= kinds


def test_tracing_does_not_change_the_result_and_is_deterministic():
    plain = csp.solve(teaching(), node_limit=100_000)
    traced = csp.solve(teaching(), node_limit=100_000, trace=True)
    again = csp.solve(teaching(), node_limit=100_000, trace=True)
    assert plain.assignment == traced.assignment and plain.nodes_visited == traced.nodes_visited
    assert traced.trace == again.trace


# ---- Constraints ------------------------------------------------------------------------------------------------


def test_one_rider_per_ride_and_unmatched_is_allowed():
    solution = csp.solve(instance([cand("R1", "A", 0.9), cand("R2", "A", 0.8)]), node_limit=1000)
    assert rides_of(solution.assignment) == {"R1": "A", "R2": None}
    assert csp.violations(solution.assignment, instance([cand("R1", "A", 0.9), cand("R2", "A", 0.8)])) == 0


def test_rider_with_an_empty_domain_stays_unmatched():
    inst = csp.Instance(("R1", "R2"), {"R1": (cand("R1", "A", 0.7),), "R2": ()})
    solution = csp.solve(inst, node_limit=1000)
    assert rides_of(solution.assignment) == {"R1": "A", "R2": None} and solution.optimal


def test_two_overlapping_rides_of_one_driver_are_never_both_chosen():
    # Driver D has ride X 08:00-08:40 and ride Y 08:20-09:00: they overlap, so only one can be taken.
    inst = instance([cand("R1", "X", 0.9, driver="D", start=0), cand("R2", "Y", 0.8, driver="D", start=20)])
    solution = csp.solve(inst, node_limit=1000)
    assert solution.matched == 1 and rides_of(solution.assignment)["R1"] == "X"


def test_touching_rides_of_one_driver_are_allowed():
    # X 08:00-08:40 and Y 08:40-09:20 only touch: both can be taken.
    inst = instance([cand("R1", "X", 0.9, driver="D", start=0), cand("R2", "Y", 0.8, driver="D", start=40)])
    assert csp.solve(inst, node_limit=1000).matched == 2


def test_a_confirmed_trip_of_the_driver_removes_the_candidate():
    busy = {"D": ((T0 + timedelta(minutes=30), T0 + timedelta(minutes=90)),)}
    inst = instance([cand("R1", "X", 0.9, driver="D", start=0)], busy)
    assert csp.solve(inst, node_limit=1000).matched == 0
    assert csp.violations({"R1": inst.candidates["R1"][0]}, inst) == 1


def test_more_matched_riders_beat_a_higher_probability_sum():
    # R1 could take A (0.99) alone; matching both (R1-B 0.1, R2-A 0.1) gives 2 riders and wins despite 0.2 < 0.99.
    inst = instance([cand("R1", "A", 0.99), cand("R1", "B", 0.10), cand("R2", "A", 0.10)])
    solution = csp.solve(inst, node_limit=1000)
    assert solution.matched == 2 and rides_of(solution.assignment) == {"R1": "B", "R2": "A"}


# ---- Node limit -------------------------------------------------------------------------------------------------


def dense(seed, riders=10, rides=9):
    rng = random.Random(seed)
    return instance([cand(f"R{i:02d}", f"X{j:02d}", round(rng.random(), 3)) for i in range(riders)
                     for j in range(rides)])


def test_node_limit_returns_the_best_found_and_says_so():
    solution = csp.solve(dense(1), node_limit=3)
    assert not solution.complete and not solution.optimal and solution.nodes_visited == 3


@pytest.mark.parametrize("seed", range(20))
def test_a_node_limited_run_is_never_worse_than_greedy(seed):
    inst = dense(seed)
    greedy_score = csp.score(csp.greedy(inst))
    for limit in (0, 1, 5, 50):
        solution = csp.solve(inst, node_limit=limit)
        assert not csp.better(greedy_score, (solution.matched, solution.total_probability))
        assert csp.violations(solution.assignment, inst) == 0


# ---- Module rules -----------------------------------------------------------------------------------------------


def test_csp_imports_only_the_standard_library():
    tree = ast.parse((PROJECT / "app" / "ai" / "csp.py").read_text(encoding="utf-8"))
    allowed = {"dataclasses", "datetime", "typing"}
    for node in ast.walk(tree):
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
            [node.module] if isinstance(node, ast.ImportFrom) else []
        assert all(n.split(".")[0] in allowed or n.startswith("app.ai") for n in names), names


def test_csp_never_reads_the_clock_and_uses_no_randomness():
    source = (PROJECT / "app" / "ai" / "csp.py").read_text(encoding="utf-8")
    for forbidden in (".now(", "utcnow", "today(", "time.time", "perf_counter", "monotonic", "import random",
                      "from random", "random.", "shuffle"):
        assert forbidden not in source, forbidden


def test_no_app_module_imports_scipy():
    for path in (PROJECT / "app").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not any(n.split(".")[0] in ("scipy", "ai_lab") for n in names), path


# ---- Against the references (SciPy) -----------------------------------------------------------------------------


def random_instance(seed, max_riders=12, max_rides=12, shared_drivers=False):
    rng = random.Random(seed)
    riders, rides = rng.randint(1, max_riders), rng.randint(1, max_rides)
    density = rng.choice([0.0, 0.1, 0.3, 0.6, 1.0])
    pool = [(f"X{j:02d}", f"d{(j // 2) if shared_drivers else j:02d}", rng.randrange(0, 120)) for j in range(rides)]
    return instance([cand(f"R{i:02d}", ride, round(rng.random(), 3), driver=driver, start=start)
                     for i in range(riders) for ride, driver, start in pool if rng.random() < density]
                    ) if density else csp.Instance(tuple(f"R{i:02d}" for i in range(riders)), {})


def test_solver_equals_hungarian_on_250_instances_without_overlaps():
    pytest.importorskip("scipy")
    from ai_lab import assignment
    checked = 0
    for seed in range(250):
        inst = random_instance(seed)
        assert not assignment.has_same_driver_pairs(inst)
        solution = csp.solve(inst, node_limit=100_000)
        reference = csp.score(assignment.hungarian(inst))
        assert solution.optimal
        assert solution.matched == reference[0] and solution.total_probability == pytest.approx(reference[1], abs=1e-9)
        checked += 1
    assert checked >= 200


def test_solver_equals_brute_force_on_100_tiny_instances_with_overlaps():
    pytest.importorskip("scipy")
    from ai_lab import assignment
    overlapping = 0
    for seed in range(1000, 1100):
        inst = random_instance(seed, max_riders=5, max_rides=4, shared_drivers=True)
        overlapping += assignment.has_same_driver_pairs(inst)
        solution = csp.solve(inst, node_limit=100_000)
        reference = csp.score(assignment.brute_force(inst))
        assert solution.matched == reference[0] and solution.total_probability == pytest.approx(reference[1], abs=1e-9)
        assert csp.violations(solution.assignment, inst) == 0
    assert overlapping > 30


def test_solver_is_never_worse_than_greedy_on_random_instances():
    for seed in range(300):
        inst = random_instance(seed)
        solution = csp.solve(inst, node_limit=100_000)
        assert not csp.better(csp.score(csp.greedy(inst)), (solution.matched, solution.total_probability))


def test_hungarian_cost_is_lexicographic():
    pytest.importorskip("scipy")
    from ai_lab import assignment
    inst = instance([cand("R1", "A", 0.99), cand("R1", "B", 0.10), cand("R2", "A", 0.10)])
    assert csp.score(assignment.hungarian(inst)) == (2, pytest.approx(0.2))


# ---- Baselines --------------------------------------------------------------------------------------------------


def test_independent_top_choice_shows_the_conflict_problem():
    pytest.importorskip("scipy")
    from ai_lab import assignment
    # R1's top is A (0.95) and R2's only option is A: R1 comes first, so R2 loses A and stays unmatched.
    result = assignment.independent_top_choice(teaching())
    assert rides_of(result) == {"R1": "A", "R2": None, "R3": "B"}


def test_nearest_driver_and_seeded_random():
    pytest.importorskip("scipy")
    from ai_lab import assignment
    near = csp.Candidate("R1", "A", "d1", 0.2, T0, T0 + timedelta(minutes=30), pickup_minutes=2.0)
    far = csp.Candidate("R1", "B", "d2", 0.9, T0, T0 + timedelta(minutes=30), pickup_minutes=9.0)
    inst = csp.Instance(("R1",), {"R1": (far, near)})
    assert assignment.nearest_driver(inst)["R1"].ride_id == "A"
    assert assignment.random_assignment(dense(3), seed=7) == assignment.random_assignment(dense(3), seed=7)
