"""Evaluation package. Skipped entirely when the analysis packages are not installed."""

import json
import math
import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

for _package in ("numpy", "pandas", "scipy", "statsmodels", "matplotlib"):
    pytest.importorskip(_package)

from app.services import matching_service as ms  # noqa: E402
from evaluation import methods, metrics, run_evaluation, synthetic  # noqa: E402

QUICK = json.loads((run_evaluation.ROOT / "config.json").read_text())["quick"]
TINY = dict(QUICK, users=40, rides=30, scenarios=12, weight_vectors=5, bootstrap_resamples=50)


def summary_numbers(summary: dict) -> dict:
    return {k: v for k, v in summary.items() if k != "generated_at"}


# ---- Reproducibility ------------------------------------------------------------------------------


def test_same_seed_gives_identical_data_and_summary(tmp_path):
    a, b = synthetic.generate(7, TINY), synthetic.generate(7, TINY)
    assert [(u.interests, u.community) for u in a.users] == [(u.interests, u.community) for u in b.users]
    assert [(r.route_points, r.departure_time) for r in a.rides] == [(r.route_points, r.departure_time) for r in b.rides]
    assert [s.labels for s in a.scenarios] == [s.labels for s in b.scenarios]

    first = run_evaluation.run(quick=True, out_dir=tmp_path / "one", copy_to=None)
    second = run_evaluation.run(quick=True, out_dir=tmp_path / "two", copy_to=None)
    assert summary_numbers(first) == summary_numbers(second)
    assert first["seed"] == second["seed"] == run_evaluation.load_config(run_evaluation.ROOT / "config.json", True)[0]


def test_different_seeds_give_different_data():
    a, b = synthetic.generate(1, TINY), synthetic.generate(2, TINY)

    assert [u.interests for u in a.users] != [u.interests for u in b.users]
    assert [s.labels for s in a.scenarios] != [s.labels for s in b.scenarios]


# ---- Ground truth independence --------------------------------------------------------------------


def test_ground_truth_does_not_depend_on_engine_weights(monkeypatch):
    before = synthetic.generate(11, TINY)
    monkeypatch.setattr(methods, "DEFAULT_WEIGHTS", {"interests": 0.0, "route": 0.0, "education": 0.0, "conversation": 1.0})
    monkeypatch.setattr(ms, "combine", lambda *a, **k: pytest.fail("labels must not call the engine"))
    after = synthetic.generate(11, TINY)

    assert [s.labels for s in before.scenarios] == [s.labels for s in after.scenarios]
    assert [s.clean_labels for s in before.scenarios] == [s.clean_labels for s in after.scenarios]


def test_label_noise_changes_some_labels_but_not_all():
    data = synthetic.generate(5, dict(TINY, scenarios=60, label_noise=0.1))
    pairs = [(s.labels[r], s.clean_labels[r]) for s in data.scenarios for r in s.labels]
    changed = sum(1 for noisy, clean in pairs if noisy != clean)

    assert 0 < changed < len(pairs) * 0.25


# ---- Hard filters ---------------------------------------------------------------------------------


def test_hard_filters_remove_wrong_direction_and_out_of_window_rides():
    data = synthetic.generate(3, dict(TINY, scenarios=40))
    prepared = methods.prepare(data)
    cfg = methods.default_config()

    reasons = [reason for p in prepared for _, reason in p.removed]
    assert "wrong direction" in reasons and "outside time window" in reasons
    for p in prepared:
        for candidate in p.candidates:  # nothing that fails a filter survives
            assert ms.passes_hard_filters(candidate.ride.departure_time, candidate.ride.route_points, p.scenario.query, cfg)
        for ride, reason in p.removed:
            if reason == "outside time window":
                assert abs((ride.departure_time - p.scenario.query.wanted_time).total_seconds()) > 120 * 60
            else:  # removed as wrong direction: the ride really drives the opposite way or another line
                assert not (ride.corridor == p.scenario.trip["corridor"] and ride.direction == p.scenario.trip["direction"])


# ---- Metrics on a hand-made example ---------------------------------------------------------------


def test_metrics_on_hand_made_example():
    grades = {"a": 3, "b": 0, "c": 2, "d": 0, "e": 1}
    ranked = ["b", "a", "d", "c", "e"]

    assert metrics.precision_at_k(ranked, grades, 3) == pytest.approx(1 / 3)
    assert metrics.recall_at_k(ranked, grades, 3) == pytest.approx(1 / 2)
    assert metrics.mrr(ranked, grades) == pytest.approx(1 / 2)
    ideal = (7 / math.log2(2) + 3 / math.log2(3) + 1 / math.log2(4))
    actual = (7 / math.log2(3) + 3 / math.log2(5) + 1 / math.log2(6))
    assert metrics.ndcg_at_k(ranked, grades, 5) == pytest.approx(actual / ideal)
    assert metrics.best_rank(ranked, grades) == 2

    perfect = ["a", "c", "e", "b", "d"]
    assert metrics.ndcg_at_k(perfect, grades, 5) == pytest.approx(1.0)
    assert metrics.mrr(perfect, grades) == 1.0 and metrics.best_rank(perfect, grades) == 1


def test_every_metric_is_within_its_valid_range(tmp_path):
    summary = run_evaluation.run(quick=True, out_dir=tmp_path, copy_to=None)
    import pandas as pd
    frame = pd.read_csv(tmp_path / "per_scenario_metrics.csv")

    for column in ("precision@3", "recall@3", "mrr", "ndcg@5"):
        values = frame[column].dropna()
        assert ((values >= 0) & (values <= 1)).all(), column
    assert (frame["best_rank"] >= 1).all() and (frame["best_rank"] <= frame["candidates"]).all()
    for method in summary["methods"].values():
        for item in method["metrics"].values():
            assert item["ci_low"] <= item["mean"] <= item["ci_high"]


def test_undefined_cases_are_reported_not_invented():
    assert metrics.recall_at_k(["a"], {"a": 0}) is None
    assert metrics.ndcg_at_k(["a"], {"a": 0}) is None
    assert not metrics.evaluable({"a": 1, "b": 0})


# ---- The engine on a clearly structured dataset ---------------------------------------------------


def test_engine_beats_random_on_a_clearly_structured_dataset():
    """Two communities with disjoint interests; the relevant drivers share the passenger's interests."""
    when = datetime(2030, 1, 1, 9, 0)

    def user(uid, interests):
        return SimpleNamespace(id=uid, interests=interests, conversation_preference="quiet",
                               education_visibility="private", education_level=None, institution=None,
                               field_of_study=None)

    scenarios = []
    for sid in range(1, 21):
        passenger = user(1000 + sid, ["Music", "Travel", "Reading"])
        rides, labels = [], {}
        for k in range(8):
            relevant = k % 4 == 0
            driver = user(sid * 100 + k, ["Music", "Travel", "Reading"] if relevant else ["Gaming", "Cars", "Law"])
            rides.append(SimpleNamespace(id=sid * 100 + k, driver=driver, route_points=None, departure_time=when,
                                         origin="", destination=""))
            labels[sid * 100 + k] = 3 if relevant else 0
        scenarios.append(SimpleNamespace(id=sid, passenger=passenger, query=ms.MatchQuery(), candidates=rides,
                                         labels=labels))
    prepared = methods.prepare(SimpleNamespace(scenarios=scenarios))

    def mean_ndcg(rank):
        return sum(metrics.ndcg_at_k(rank(p), p.scenario.labels, 5) for p in prepared) / len(prepared)

    engine = mean_ndcg(lambda p: methods.rank_by_weights(p, methods.DEFAULT_WEIGHTS))
    random_ = mean_ndcg(lambda p: methods.rank_random(p, seed=1))
    assert engine == pytest.approx(1.0)
    assert engine > random_ + 0.2


# ---- Missing data is never a penalty --------------------------------------------------------------


def test_hiding_data_never_lowers_a_score_through_a_penalty():
    """Removing a factor's data drops that factor; the score becomes the renormalised average of the rest."""
    data = synthetic.generate(9, TINY)
    hidden = synthetic.hide_data(data, 1.0, seed=1)  # everyone hides interests and education
    cfg = methods.default_config()
    for scenario in hidden.scenarios:
        for ride in scenario.candidates:
            if not ms.passes_hard_filters(ride.departure_time, ride.route_points, scenario.query, cfg):
                continue
            scores, _ = ms.factor_scores(scenario.passenger, scenario.passenger.interests, ride, ride.driver.interests,
                                         ride.route_points, scenario.query, cfg)
            assert scores["interests"] is None and scores["education"] is None  # skipped, not zero
            only_available = {f: s for f, s in scores.items() if s is not None}
            expected = ms.combine(only_available, {f: methods.DEFAULT_WEIGHTS[f] for f in only_available})
            assert ms.combine(scores, methods.DEFAULT_WEIGHTS) == expected


def test_hide_data_keeps_latent_truth():
    data = synthetic.generate(9, TINY)
    hidden = synthetic.hide_data(data, 0.6, seed=2)

    assert [s.labels for s in hidden.scenarios] == [s.labels for s in data.scenarios]
    assert sum(1 for u in hidden.users if not u.interests) > 0


# ---- Outputs and isolation ------------------------------------------------------------------------


def test_quick_run_writes_summary_csvs_charts_and_survey(tmp_path):
    out, static = tmp_path / "results", tmp_path / "static"

    summary = run_evaluation.run(quick=True, out_dir=out, copy_to=static)

    for name in ("summary.json", "per_scenario_metrics.csv", "sensitivity_interests_weight.csv",
                 "sensitivity_weight_vectors.csv", "sensitivity_stability.csv", "sensitivity_missing_data.csv",
                 "sensitivity_route_time_split.csv", "survey_scenarios.csv", *run_evaluation.CHARTS.values()):
        assert (out / name).is_file(), name
    assert (static / "summary.json").is_file() and (static / "method_comparison.png").is_file()
    saved = json.loads((out / "summary.json").read_text())
    assert saved["seed"] == summary["seed"] and saved["params"]["scenarios"] == QUICK["scenarios"]
    assert {"engine", "baseline", "random", "equal_weights", "no_interests"} <= set(saved["methods"])
    assert len(saved["tests"]) == 4 and all("synthetic" in t["interpretation"] for t in saved["tests"])

    import pandas as pd
    survey = pd.read_csv(out / "survey_scenarios.csv")
    assert len(survey) == 15
    assert survey["rating_sensible_1_to_5"].isna().all()
    assert not survey["explanation"].str.contains(r"\b(?:safe|safety|trust)", case=False, regex=True).any()


def test_evaluation_never_opens_the_database(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "missing" / "nowhere" / "dev.db"))

    def refuse(*args, **kwargs):
        raise AssertionError("the evaluation must not open a database")

    monkeypatch.setattr(sqlite3, "connect", refuse)

    summary = run_evaluation.run(quick=True, out_dir=tmp_path / "out", copy_to=None)

    assert summary["dataset"]["scenarios_evaluated"] > 0
    assert not (tmp_path / "missing").exists()
