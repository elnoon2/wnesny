"""Step E, Task 0: a float NaN is MISSING evidence, exactly like None or an absent key (standard library only)."""

import math

import pytest

from app.ai import naive_bayes as nb


def model() -> dict:
    variables = {
        "a": {"kind": "category", "levels": ["x", "y"], "p_good": {"x": 0.7, "y": 0.3},
              "p_not_good": {"x": 0.2, "y": 0.8}, "floor_good": 0.01, "floor_not_good": 0.01},
        "b": {"kind": "quantile", "edges": [1.0], "levels": ["b0", "b1"], "p_good": {"b0": 0.6, "b1": 0.4},
              "p_not_good": {"b0": 0.3, "b1": 0.7}, "floor_good": 0.01, "floor_not_good": 0.01},
    }
    params = {"format": nb.FORMAT, "protocol_version": "1.1", "alpha": 1.0, "evidence": ["a", "b"],
              "prior_good": 0.6, "variables": variables, "explanation_threshold": 0.2}
    params["checksum"] = nb.checksum(params)
    return params


@pytest.mark.parametrize("missing", [float("nan"), math.nan, None])
def test_nan_none_and_absent_key_are_the_same(missing):
    params = model()
    absent = nb.predict(params, {"a": "x"})
    assert nb.predict(params, {"a": "x", "b": missing}) == absent


def test_nan_equals_the_model_without_that_variable():
    params = model()
    without_b = dict(params, evidence=["a"])
    assert nb.predict(params, {"a": "y", "b": float("nan")}).log_odds == nb.predict(without_b, {"a": "y"}).log_odds


def test_nan_is_never_binned_as_a_value():
    params = model()
    prediction = nb.predict(params, {"a": "x", "b": float("nan")})
    assert [c.variable for c in prediction.contributions] == ["a"]
    assert nb.is_missing(float("nan")) and nb.is_missing(None) and not nb.is_missing(0.0)


def test_numpy_nan_is_missing_too():
    np = pytest.importorskip("numpy")
    params = model()
    assert nb.predict(params, {"a": "x", "b": np.float64("nan")}) == nb.predict(params, {"a": "x"})
