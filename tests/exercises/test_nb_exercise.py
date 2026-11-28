"""Checks YOUR hand-written Naive Bayes core (docs/ai/NB_REWRITE_EXERCISE.md) against hand-computed cases.

Skipped unless the environment variable NB_EXERCISE_FILE points to your file, for example:

    $env:NB_EXERCISE_FILE = "C:\\path\\to\\my_nb.py"
    venv\\Scripts\\python -m pytest tests\\exercises\\test_nb_exercise.py -v
"""

import importlib.util
import math
import os

import pytest

PATH = os.environ.get("NB_EXERCISE_FILE")
pytestmark = pytest.mark.skipif(not PATH, reason="Set NB_EXERCISE_FILE to your own implementation to run this.")


@pytest.fixture(scope="module")
def mine():
    spec = importlib.util.spec_from_file_location("my_nb", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_case_1_laplace(mine):
    # 3 of 4 good rows are "same", 2 levels, alpha 1: (3 + 1) / (4 + 1 * 2) = 4/6
    assert mine.laplace(3, 4, 1.0, 2) == pytest.approx(4 / 6)
    # a level never seen: (0 + 1) / (4 + 2) = 1/6, never 0
    assert mine.laplace(0, 4, 1.0, 2) == pytest.approx(1 / 6)


def test_case_2_teaching_example_all_evidence(mine):
    # prior 0.4; (0.7, 0.3), (0.9, 0.4), (0.8, 0.5) -> 0.2016 / (0.2016 + 0.036) = 0.848
    lo = mine.log_odds(0.4, [(0.7, 0.3), (0.9, 0.4), (0.8, 0.5)])
    assert lo == pytest.approx(math.log(0.2016 / 0.036))
    assert round(mine.probability(lo), 3) == 0.848


def test_case_3_missing_evidence_is_skipped(mine):
    # the time evidence is missing (None): 0.252 / (0.252 + 0.072) = 0.778
    lo = mine.log_odds(0.4, [(0.7, 0.3), (0.9, 0.4), None])
    assert round(mine.probability(lo), 3) == 0.778


def test_train_table(mine):
    values = ["same", "same", "same", "other", None, "other", "other", "same"]
    goods = [1, 1, 1, 1, 1, 0, 0, 0]
    p_good, p_not_good = mine.train_table(values, goods, ["other", "same"], 1.0)
    assert p_good == pytest.approx({"other": 2 / 6, "same": 4 / 6})
    assert p_not_good == pytest.approx({"other": 3 / 5, "same": 2 / 5})
