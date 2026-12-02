"""Tests for the training side, the metrics, the baselines and the experiment (ai_lab/). They need the analysis
packages and skip without them. Every hand-computed answer has its arithmetic in a comment.
"""

import ast
import math
from pathlib import Path

import pytest

pd = pytest.importorskip("pandas")
np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
pytest.importorskip("statsmodels")

from ai_lab import baselines, calibration, dictionary, metrics, model_config as mc  # noqa: E402
from ai_lab import naive_bayes as nb  # noqa: E402
from ai_lab import protocol  # noqa: E402
from app.ai import naive_bayes as app_nb  # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]
REAL_DATA = PROJECT / "ai_lab" / "data" / "pairs.csv"
needs_data = pytest.mark.skipif(not REAL_DATA.exists(), reason="ai_lab/data/pairs.csv has not been generated.")


# ---- Training ---------------------------------------------------------------------------------------------------


def test_laplace_smoothing_on_a_tiny_table():
    # Category "chat" in 5 good rows: same, same, same, other, (missing); 3 bad rows: other, other, same.
    # Levels K = 2 (other, same), alpha = 1. Missing rows are not counted: n_good = 4, n_bad = 3.
    # P(same | good) = (3 + 1) / (4 + 2) = 4/6;  P(other | good) = (1 + 1) / 6 = 2/6
    # P(same | bad)  = (1 + 1) / (3 + 2) = 2/5;  P(other | bad)  = (2 + 1) / 5 = 3/5
    # floor (unseen): good 1/6, bad 1/5
    rows = pd.DataFrame({"conversation_pair": ["same", "same", "same", "other", None, "other", "other", "same"],
                         "good": [1, 1, 1, 1, 1, 0, 0, 0]})
    spec = nb.fit_spec("conversation_pair", rows["conversation_pair"])
    table = nb.likelihood_table(spec, nb.labels_of(spec, rows["conversation_pair"]), rows["good"], alpha=1.0)
    assert table["p_good"] == pytest.approx({"other": 2 / 6, "same": 4 / 6})
    assert table["p_not_good"] == pytest.approx({"other": 3 / 5, "same": 2 / 5})
    assert (table["floor_good"], table["floor_not_good"]) == pytest.approx((1 / 6, 1 / 5))


def test_an_unseen_category_gives_neither_zero_nor_infinity():
    rows = pd.DataFrame({"conversation_pair": ["same", "same", "one_depends", "same"], "good": [1, 0, 1, 1],
                         "ride_id": list("abcd")})
    params = nb.train(rows, ["conversation_pair"], 1.0, {})
    prediction = app_nb.predict(params, {"conversation_pair": "talkative_quiet"})   # never seen in training
    assert math.isfinite(prediction.log_odds) and 0 < prediction.probability < 1


def test_bin_edges_come_from_the_training_rows_only():
    train = pd.DataFrame({"detour_min": np.linspace(0, 10, 101), "good": [1, 0] * 50 + [1]})
    first = nb.train(train, ["detour_min"], 1.0, {})
    # Changing validation rows cannot change the edges: they are never passed to training.
    validation_a = pd.DataFrame({"detour_min": [0.1, 9.9]})
    validation_b = pd.DataFrame({"detour_min": [5.0, 5.0]})
    nb.score_frame(first, validation_a)
    nb.score_frame(first, validation_b)
    second = nb.train(train, ["detour_min"], 1.0, {})
    # Quantiles of 0..10 in steps of 0.1 at 20/40/60/80% are 2, 4, 6, 8.
    assert first["variables"]["detour_min"]["edges"] == second["variables"]["detour_min"]["edges"] == [2, 4, 6, 8]


@needs_data
def test_training_twice_gives_byte_identical_parameter_files(tmp_path):
    from ai_lab.splits import load_train
    train = load_train()
    primary, _ = nb.select_primary(train)
    meta = {"seed": mc.SEED, "trained_on": "2026-11-28"}
    a = nb.write_params(nb.train(train, primary, 0.5, meta), tmp_path / "a.json")
    b = nb.write_params(nb.train(train, primary, 0.5, meta), tmp_path / "b.json")
    assert a.read_bytes() == b.read_bytes()


@needs_data
def test_trainer_side_scores_equal_the_app_scorer_on_a_sample():
    from ai_lab.splits import load_validation
    params = app_nb.load_params()
    sample = load_validation().head(200)
    trainer = nb.score_frame(params, sample)
    by_hand = [app_nb.predict(params, row) for row in sample[params["evidence"]].to_dict("records")]
    assert trainer["log_odds"].tolist() == [p.log_odds for p in by_hand]
    # An independent vectorised recomputation from the tables agrees to rounding error.
    total = np.full(len(sample), math.log(params["prior_good"] / (1 - params["prior_good"])))
    for name in params["evidence"]:
        spec = params["variables"][name]
        labels = nb.labels_of(spec, sample[name])
        def ratio(b, spec=spec):
            good = spec["p_good"].get(b, spec["floor_good"])
            return math.log(good / spec["p_not_good"].get(b, spec["floor_not_good"]))
        total += labels.map(lambda b: 0.0 if pd.isna(b) else ratio(b)).to_numpy()
    assert np.allclose(total, trainer["log_odds"].to_numpy(), atol=1e-12)


def test_evidence_lists_never_hold_gender_hidden_truth_or_identifiers():
    banned = {"rider_gender", "driver_gender", "rider_same_gender_only", "driver_same_gender_only", "pair_id",
              "scenario_id", "rider_id", "driver_id", "ride_id", "split", "rating", "good",
              *dictionary.HIDDEN_COLUMNS}
    assert not banned & set(mc.FULL_EVIDENCE)
    assert not banned & set(mc.ALWAYS_IN_PRIMARY) and not banned & {v for pair in mc.REDUNDANT_PAIRS for v in pair}
    assert "hour_of_day" not in dictionary.EVIDENCE_COLUMNS


@needs_data
def test_primary_selection_keeps_one_variable_per_concept():
    from ai_lab.splits import load_train
    chosen, table = nb.select_primary(load_train())
    assert len(chosen) == 7 and "hour_of_day" not in chosen
    for first, second in mc.REDUNDANT_PAIRS:
        assert (first in chosen) != (second in chosen)
        assert set(table) >= {first, second}


# ---- Metrics ----------------------------------------------------------------------------------------------------


def test_auc_with_ties():
    # good scores 0.8, 0.5; bad scores 0.5, 0.2. Pairs (good, bad): (0.8, 0.5) win, (0.8, 0.2) win,
    # (0.5, 0.5) tie = 1/2, (0.5, 0.2) win -> 3.5 / 4 = 0.875
    assert metrics.auc(np.array([1, 1, 0, 0]), np.array([0.8, 0.5, 0.5, 0.2])) == pytest.approx(0.875)


def test_brier_and_log_loss():
    y, p = np.array([1, 0]), np.array([0.8, 0.4])
    # Brier = ((0.8 - 1)^2 + (0.4 - 0)^2) / 2 = (0.04 + 0.16) / 2 = 0.10
    assert metrics.brier(y, p) == pytest.approx(0.10)
    # log loss = -(ln 0.8 + ln 0.6) / 2 = (0.22314 + 0.51083) / 2 = 0.36699
    assert metrics.log_loss(y, p) == pytest.approx(-(math.log(0.8) + math.log(0.6)) / 2)


def test_calibration_table_and_ece():
    # 4 predictions, 2 equal-frequency bins: [0.1, 0.2] with outcomes [0, 1] and [0.7, 0.9] with [1, 1].
    # bin 1: predicted 0.15, observed 0.5; bin 2: predicted 0.8, observed 1.0
    # ECE = 0.5 * |0.5 - 0.15| + 0.5 * |1.0 - 0.8| = 0.175 + 0.1 = 0.275
    table = metrics.reliability_table(np.array([1, 0, 1, 1]), np.array([0.9, 0.1, 0.2, 0.7]), bins=2)
    assert table["mean_predicted"].tolist() == pytest.approx([0.15, 0.8])
    assert table["observed"].tolist() == pytest.approx([0.5, 1.0])
    assert metrics.expected_calibration_error(table) == pytest.approx(0.275)


def scenario(goods, scores, ratings=None, ride_ids=None):
    return pd.DataFrame({"scenario_id": "S", "ride_id": ride_ids or [f"r{i}" for i in range(len(goods))],
                         "good": goods, "score": scores, "rating": ratings or [4 if g else 2 for g in goods]})


def test_ndcg_mrr_precision_on_a_hand_made_scenario():
    # Ranked goods: 0, 1, 1, 0. DCG@3 = 0/1 + 1/log2(3) + 1/log2(4) = 0.63093 + 0.5 = 1.13093
    # Ideal: 1, 1, 0 -> 1 + 0.63093 = 1.63093. NDCG@3 = 0.69342. MRR = 1/2. precision@3 = 2/3.
    result = metrics.scenario_metrics(scenario([0, 1, 1, 0], [0.9, 0.8, 0.7, 0.1]), "score")
    assert result["ndcg3"] == pytest.approx((1 / math.log2(3) + 0.5) / (1 + 1 / math.log2(3)))
    assert result["mrr"] == pytest.approx(0.5)
    assert result["precision3"] == pytest.approx(2 / 3)


def test_scenarios_with_no_good_or_only_good_candidates():
    none = metrics.scenario_metrics(scenario([0, 0, 0], [3, 2, 1], ratings=[1, 3, 2]), "score")
    assert math.isnan(none["ndcg3"]) and math.isnan(none["mrr"]) and math.isnan(none["precision3"])
    # graded gain rating - 1 = 0, 2, 1 in ranked order; still defined
    assert not math.isnan(none["ndcg3_graded"])
    every = metrics.scenario_metrics(scenario([1, 1, 1], [1, 2, 3]), "score")
    assert every["ndcg3"] == 1.0 and every["mrr"] == 1.0 and every["precision3"] == 1.0


def test_ties_are_broken_by_ride_id_never_randomly():
    # Equal scores: ride "a" ranks before ride "b", so the good ride "b" lands second: MRR = 1/2, every time.
    frame = scenario([0, 1], [0.5, 0.5], ride_ids=["a", "b"])
    assert [metrics.scenario_metrics(frame, "score")["mrr"] for _ in range(5)] == [0.5] * 5


def test_bootstrap_resamples_riders_and_is_deterministic():
    first = metrics.bootstrap_indices(7, 50, seed=2026)
    second = metrics.bootstrap_indices(7, 50, seed=2026)
    assert (first == second).all() and first.shape == (50, 7) and first.max() < 7
    values = np.array([0.0, 1.0, np.nan, 1.0, 0.0, 1.0, 1.0])     # one value per rider scenario; NaN = not scored
    mean, low, high = metrics.bootstrap_mean_ci(values, first)
    assert mean == pytest.approx(4 / 6) and low <= mean <= high


# ---- Baselines --------------------------------------------------------------------------------------------------


def candidates():
    return pd.DataFrame({
        "scenario_id": ["S"] * 3, "ride_id": ["r1", "r2", "r3"],
        "driver_to_pickup_min": [9.0, 2.0, 5.0], "detour_min": [4.0, 4.0, 1.0],
        "arrival_gap_abs_min": [3.0, 1.0, 9.0], "arrival_gap_min": [3.0, -1.0, 9.0],
        "rider_interests_shown": ["Music;Travel", "", "Music"], "driver_interests": ["Music;Travel", "Music", "Gaming"],
        "rider_conversation": ["quiet", "quiet", "talkative"], "driver_conversation": ["quiet", "talkative", "quiet"],
        "education_match": [1.0, np.nan, 0.0], "good": [1, 0, 0], "rating": [5, 3, 2]})


def test_every_baseline_returns_one_score_per_candidate():
    rows = candidates()
    for scores in (baselines.random_scores(rows), baselines.nearest_scores(rows), baselines.route_time_scores(rows),
                   baselines.weighted_engine_scores(rows, baselines.engine_config())):
        assert len(scores) == len(rows) and scores.index.equals(rows.index)


def test_nearest_and_route_and_time_pick_the_expected_candidate():
    rows = candidates()
    assert metrics.ranked(rows.assign(s=baselines.nearest_scores(rows)), "s")["ride_id"].iloc[0] == "r2"
    # detours 4, 4, 1: r3 first; r1 and r2 tie on detour 4, then the smaller gap (r2: 1) comes before r1 (3).
    order = metrics.ranked(rows.assign(s=baselines.route_time_scores(rows)), "s")["ride_id"].tolist()
    assert order == ["r3", "r2", "r1"]


def test_random_baseline_is_seeded():
    rows = candidates()
    assert baselines.random_scores(rows).tolist() == baselines.random_scores(rows).tolist()


def test_weighted_engine_adapter_uses_the_original_functions():
    from ai_lab import legacy_engine as ms
    cfg = baselines.engine_config()
    row = next(candidates().itertuples())
    expected = ms.combine({
        "interests": ms.interests_score(["Music", "Travel"], ["Music", "Travel"]),
        "route": ms.route_score(ms.SpatialResult(1 - 4.0 / 10), None, 1 - 3.0 / 15, cfg["split"]),
        "education": 1.0, "conversation": ms.chat_score("quiet", "quiet", cfg["chat_matrix"]), "field": None,
    }, cfg["weights"])[0]
    assert baselines.engine_score(row, cfg) == expected


def test_weighted_engine_adaptation_by_hand():
    # place = 1 - 4/10 = 0.6; time = 1 - 3/15 = 0.8; route = 0.75 * 0.6 + 0.25 * 0.8 = 0.65
    assert baselines.place_score(4.0) == pytest.approx(0.6)
    assert baselines.time_score(-3.0) == pytest.approx(0.8)
    assert baselines.place_score(12.0) == 0.0 and baselines.time_score(20.0) == 0.0
    from ai_lab import legacy_engine as ms
    assert ms.route_score(ms.SpatialResult(0.6), None, 0.8, 0.75) == pytest.approx(0.65)


# ---- Calibration ------------------------------------------------------------------------------------------------


def test_platt_is_monotonic_and_folds_keep_riders_together():
    log_odds = np.array([-2.0, -1.0, 0.5, 2.0])
    p = calibration.apply_platt(log_odds, 0.6, 0.2)
    assert (np.diff(p) > 0).all()                        # order kept: the ranking cannot change
    riders = pd.Series(["R1", "R1", "R2", "R3", "R3", "R4", "R5", "R6"])
    folds = calibration.rider_folds(riders)
    assert folds[0] == folds[1] and folds[3] == folds[4]
    assert folds.tolist() == calibration.rider_folds(riders).tolist()


# ---- The test split stays closed ---------------------------------------------------------------------------------


def test_ai_lab_never_opens_the_test_split():
    # splits.py defines the loader. final_run.py (step E) is the ONE module allowed to open the test split, exactly
    # once, behind its own guards (tests/test_ai_final_run.py checks those guards and that tests never call it).
    for path in (PROJECT / "ai_lab").glob("*.py"):
        source = path.read_text(encoding="utf-8")
        if path.name == "final_run.py":
            assert source.count("splits.load_test(") == 1 and source.count("splits.load_test(final=True") == 1
            continue
        if path.name == "splits.py":
            continue
        assert "load_test" not in source and "final=True" not in source, path.name


@needs_data
def test_experiment_leaves_the_test_access_log_unchanged(tmp_path):
    from ai_lab import experiment
    log = PROJECT / "ai_lab" / "data" / "test_access.log"
    before = log.read_bytes() if log.exists() else None
    experiment.run("2026-11-28", results_dir=tmp_path / "results", params_path=tmp_path / "params.json")
    after = log.read_bytes() if log.exists() else None
    assert before == after


def test_the_protocol_freeze_still_verifies():
    record = protocol.verify()
    assert record["version"] == "1.2"       # amended to v1.2 in step E, before any assignment or test result


def test_archived_engine_settings_match_the_recorded_run():
    """The frozen old-engine settings must equal the ones written into the validation results."""
    import json
    from pathlib import Path
    recorded = json.loads((Path(__file__).resolve().parent.parent / "ai_lab" / "results" / "validation_results.json")
                          .read_text(encoding="utf-8"))["engine_config"]
    assert baselines.engine_config() == recorded


def test_site_never_imports_the_archived_engine():
    from pathlib import Path
    app_dir = Path(__file__).resolve().parent.parent / "app"
    for path in app_dir.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "legacy_engine" not in text and "matching_service" not in text, path
