"""Tests for the app-side Naive Bayes scorer (app/ai/naive_bayes.py). Standard library only: they run without pandas.

The hand-made parameter files below are built in code, with their checksum computed by the module itself.
"""

import ast
import copy
import json
import math
from pathlib import Path

import pytest

from app.ai import naive_bayes as nb
from app.ai.nb_explanations import TEMPLATES

FORBIDDEN_WORDS = ("safe", "safety", "trust", "trustworthy")


def category(p_good: dict, p_not_good: dict, floor_good: float = 0.01, floor_not_good: float = 0.01) -> dict:
    return {"kind": "category", "levels": sorted(p_good), "p_good": p_good, "p_not_good": p_not_good,
            "floor_good": floor_good, "floor_not_good": floor_not_good}


def make_params(prior: float, variables: dict, threshold: float = 0.2) -> dict:
    params = {"format": nb.FORMAT, "protocol_version": "1.1", "alpha": 1.0, "evidence": list(variables),
              "prior_good": prior, "variables": variables, "explanation_threshold": threshold}
    params["checksum"] = nb.checksum(params)
    return params


@pytest.fixture
def teaching(tmp_path) -> Path:
    """The worked example from our teaching, written to a file and loaded through load_params."""
    params = make_params(0.4, {
        "interests": category({"many": 0.7, "few": 0.3}, {"many": 0.3, "few": 0.7}),
        "route": category({"close": 0.9, "far": 0.1}, {"close": 0.4, "far": 0.6}),
        "time": category({"close": 0.8, "far": 0.2}, {"close": 0.5, "far": 0.5}),
    })
    path = tmp_path / "params.json"
    path.write_text(json.dumps(params), encoding="utf-8")
    return path


# ---- The worked example ---------------------------------------------------------------------------------------


def test_teaching_example_all_three_pieces_of_evidence(teaching):
    # good:     0.4 x 0.7 x 0.9 x 0.8 = 0.2016
    # not good: 0.6 x 0.3 x 0.4 x 0.5 = 0.0360
    # P(good | many, close, close) = 0.2016 / (0.2016 + 0.036) = 0.848
    params = nb.load_params(teaching)
    prediction = nb.predict(params, {"interests": "many", "route": "close", "time": "close"})
    assert round(prediction.probability, 3) == 0.848
    assert prediction.probability == pytest.approx(0.2016 / (0.2016 + 0.036), abs=1e-12)


def test_teaching_example_with_the_time_missing(teaching):
    # good:     0.4 x 0.7 x 0.9 = 0.252
    # not good: 0.6 x 0.3 x 0.4 = 0.072
    # P(good | many, close) = 0.252 / (0.252 + 0.072) = 0.778
    params = nb.load_params(teaching)
    missing_key = nb.predict(params, {"interests": "many", "route": "close"})
    none_value = nb.predict(params, {"interests": "many", "route": "close", "time": None})
    assert round(missing_key.probability, 3) == 0.778
    assert missing_key.probability == pytest.approx(0.252 / (0.252 + 0.072), abs=1e-12)
    assert none_value == missing_key


# ---- Missing evidence -------------------------------------------------------------------------------------------


def test_missing_evidence_equals_the_model_without_that_variable(teaching):
    params = nb.load_params(teaching)
    without_time = dict(params, evidence=["interests", "route"])
    for value in (None, float("nan")):
        hidden = nb.predict(params, {"interests": "few", "route": "far", "time": value})
        removed = nb.predict(without_time, {"interests": "few", "route": "far"})
        assert hidden.log_odds == removed.log_odds


def test_missing_never_behaves_like_zero():
    params = make_params(0.5, {"shared": {"kind": "count", "cap": 3, "levels": ["0", "1", "2", "3+"],
                                          "p_good": {"0": 0.1, "1": 0.2, "2": 0.3, "3+": 0.4},
                                          "p_not_good": {"0": 0.4, "1": 0.3, "2": 0.2, "3+": 0.1},
                                          "floor_good": 0.01, "floor_not_good": 0.01}})
    zero = nb.predict(params, {"shared": 0})
    missing = nb.predict(params, {"shared": None})
    assert missing.log_odds == 0.0                       # prior 0.5: log-odds 0, nothing added
    assert zero.log_odds == pytest.approx(math.log(0.1 / 0.4))
    assert missing.probability > zero.probability


# ---- Contributions and explanations -----------------------------------------------------------------------------


def test_contributions_sum_to_log_odds_minus_prior(teaching):
    params = nb.load_params(teaching)
    prediction = nb.predict(params, {"interests": "few", "route": "close", "time": "far"})
    total = sum(c.log_odds for c in prediction.contributions)
    assert total == pytest.approx(prediction.log_odds - nb.prior_log_odds(params), abs=1e-12)


def test_unseen_category_uses_the_floor_not_zero_or_infinity():
    params = make_params(0.5, {"chat": category({"same": 0.6, "other": 0.4}, {"same": 0.3, "other": 0.7},
                                                floor_good=0.02, floor_not_good=0.04)})
    prediction = nb.predict(params, {"chat": "never seen"})
    assert prediction.contributions[0].log_odds == pytest.approx(math.log(0.02 / 0.04))
    assert math.isfinite(prediction.log_odds) and 0 < prediction.probability < 1


def test_long_evidence_lists_do_not_underflow():
    # 400 pieces of evidence with P = 0.1 vs 0.9: the plain product 0.1^400 is 0 in floating point.
    variables = {f"v{i}": category({"x": 0.1, "y": 0.9}, {"x": 0.9, "y": 0.1}) for i in range(400)}
    params = make_params(0.5, variables)
    prediction = nb.predict(params, {f"v{i}": "x" for i in range(400)})
    assert 0.1 ** 400 == 0.0
    assert prediction.log_odds == pytest.approx(400 * math.log(0.1 / 0.9))
    assert math.isfinite(prediction.log_odds) and prediction.probability >= 0.0


def test_explanations_at_most_three_sorted_and_negative_never_sounds_positive():
    variables = {name: category({"hi": g, "lo": 1 - g}, {"hi": b, "lo": 1 - b})
                 for name, g, b in (("detour_min", 0.2, 0.8), ("conversation_pair", 0.9, 0.3),
                                    ("peak_flag", 0.55, 0.45), ("education_match", 0.7, 0.2),
                                    ("ride_distance_km", 0.6, 0.3))}
    for spec in variables.values():
        spec.update({"kind": "quantile", "edges": [1.0], "levels": ["b0", "b1"],
                     "p_good": {"b0": spec["p_good"]["hi"], "b1": spec["p_good"]["lo"]},
                     "p_not_good": {"b0": spec["p_not_good"]["hi"], "b1": spec["p_not_good"]["lo"]}})
    params = make_params(0.5, variables)
    prediction = nb.predict(params, {name: 0.0 for name in variables})      # every value falls in bin b0
    sizes = [abs(c.log_odds) for c in prediction.contributions]
    assert sizes == sorted(sizes, reverse=True)
    assert len(prediction.reasons) == 3
    detour = next(c for c in prediction.contributions if c.variable == "detour_min")
    assert detour.log_odds < 0
    detour_sentences = [r for r in prediction.reasons if "detour" in r]
    assert detour_sentences and all(r.endswith("which lowers the match.") for r in detour_sentences)
    assert all("peak" not in r and "busy" not in r for r in prediction.reasons)   # |log(0.55/0.45)| < 0.2


def test_no_template_or_reason_contains_forbidden_words(teaching):
    texts = [t for table in TEMPLATES.values() for t in table.values()]
    texts += list(nb.predict(nb.load_params(teaching), {"interests": "many"}).reasons)
    for text in texts:
        assert not any(word in text.lower() for word in FORBIDDEN_WORDS), text


# ---- The parameter file -----------------------------------------------------------------------------------------


def test_modified_parameter_file_is_refused(teaching, tmp_path):
    params = json.loads(teaching.read_text(encoding="utf-8"))
    params["prior_good"] = 0.9                       # edited by hand, checksum not updated
    path = tmp_path / "edited.json"
    path.write_text(json.dumps(params), encoding="utf-8")
    with pytest.raises(nb.ParamsRefused, match="checksum"):
        nb.load_params(path)


def test_incompatible_protocol_version_or_format_is_refused(teaching, tmp_path):
    for field, value in (("protocol_version", "1"), ("format", "something-else/9")):
        params = json.loads(teaching.read_text(encoding="utf-8"))
        params[field] = value
        params["checksum"] = nb.checksum(params)        # a valid checksum does not make it compatible
        path = tmp_path / f"{field}.json"
        path.write_text(json.dumps(params), encoding="utf-8")
        with pytest.raises(nb.ParamsRefused):
            nb.load_params(path)


@pytest.mark.skipif(not nb.PARAMS_PATH.exists(), reason="nb_params_v1.json has not been trained yet.")
def test_the_real_parameter_file_loads_and_never_uses_gender_or_identifiers():
    params = nb.load_params()
    assert len(params["evidence"]) == 7
    banned = {"rider_gender", "driver_gender", "pair_id", "scenario_id", "rider_id", "driver_id", "ride_id",
              "true_jaccard", "driver_effect", "rider_effect", "noise", "latent_u", "hour_of_day"}
    assert not banned & set(params["evidence"])
    prediction = nb.predict(params, {})
    assert prediction.probability == pytest.approx(params["prior_good"])
    assert 0 <= nb.match_percentage(prediction) <= 100


# ---- Module rules -----------------------------------------------------------------------------------------------

APP_AI = Path(__file__).resolve().parents[1] / "app" / "ai"
STDLIB_OK = {"json", "math", "dataclasses", "pathlib", "typing"}


@pytest.mark.parametrize("name", ["naive_bayes.py", "nb_explanations.py"])
def test_app_side_imports_only_the_standard_library_and_app_ai(name):
    tree = ast.parse((APP_AI / name).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
            [node.module] if isinstance(node, ast.ImportFrom) else []
        for module in names:
            assert module.split(".")[0] in STDLIB_OK or module.startswith("app.ai"), f"{name} imports {module}"


@pytest.mark.parametrize("name", ["naive_bayes.py", "nb_explanations.py"])
def test_app_side_never_reads_the_clock_or_the_network(name):
    source = (APP_AI / name).read_text(encoding="utf-8")
    for forbidden in ("datetime", "time.time", ".now(", "today(", "random", "socket", "urllib", "http"):
        assert forbidden not in source, f"{name} contains {forbidden!r}"


def test_prediction_is_deterministic(teaching):
    params = nb.load_params(teaching)
    evidence = {"interests": "many", "route": "far", "time": "close"}
    assert nb.predict(copy.deepcopy(params), evidence) == nb.predict(params, evidence)


def test_checksum_changes_when_any_byte_changes():
    # FNV-1a of the empty input is the offset basis itself.
    assert nb.fnv1a_64(b"") == "cbf29ce484222325"
    assert nb.fnv1a_64(b"prior 0.62") != nb.fnv1a_64(b"prior 0.63")
