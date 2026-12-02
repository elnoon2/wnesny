"""Checks YOUR hand-written MRV and forward checking (docs/ai/CSP_REWRITE_EXERCISE.md) against hand-computed cases.

Skipped unless the environment variable CSP_EXERCISE_FILE points to your file, for example:

    $env:CSP_EXERCISE_FILE = "C:\\path\\to\\my_csp.py"
    venv\\Scripts\\python -m pytest tests\\exercises\\test_csp_exercise.py -v
"""

import importlib.util
import os

import pytest

PATH = os.environ.get("CSP_EXERCISE_FILE")
pytestmark = pytest.mark.skipif(not PATH, reason="Set CSP_EXERCISE_FILE to your own implementation to run this.")

TEACHING = {"R1": ["A", "B"], "R2": ["A"], "R3": ["B", "C"]}


@pytest.fixture(scope="module")
def mine():
    spec = importlib.util.spec_from_file_location("my_csp", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_case_1_mrv_picks_the_most_constrained_rider(mine):
    # sizes: R1 2, R2 1, R3 2 -> R2
    assert mine.mrv(TEACHING, assigned=set()) == "R2"
    # with R2 assigned: R1 2 and R3 2 tie -> smaller id R1
    assert mine.mrv(TEACHING, assigned={"R2"}) == "R1"


def test_case_2_forward_checking_removes_the_taken_ride(mine):
    # R2 takes A: A disappears from R1 and from no one else; R2's own domain is left alone
    reduced = mine.forward_check(TEACHING, "R2", "A", conflicting={})
    assert reduced == {"R1": ["B"], "R2": ["A"], "R3": ["B", "C"]}
    assert TEACHING["R1"] == ["A", "B"]              # the input is not changed


def test_case_3_same_driver_overlap(mine):
    # rides X and Y belong to one driver and overlap: taking X also removes Y from the others
    domains = {"R1": ["X"], "R2": ["Y", "Z"], "R3": ["X", "Y"]}
    reduced = mine.forward_check(domains, "R1", "X", conflicting={"X": {"Y"}, "Y": {"X"}})
    assert reduced == {"R1": ["X"], "R2": ["Z"], "R3": []}
