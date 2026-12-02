"""The M3 statistical analysis functions (ai_lab/stats_analysis.py), on tiny made-up data. Runs in venv-analysis."""

import math

import pytest

pd = pytest.importorskip("pandas")
np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
pytest.importorskip("statsmodels")

from ai_lab import stats_analysis as s  # noqa: E402


def test_load_train_keeps_only_train_rows_and_refuses_a_file_without_splits(tmp_path):
    path = tmp_path / "pairs.csv"
    pd.DataFrame({"split": ["train", "test", "validation", "train"], "good": [1, 0, 1, 0]}).to_csv(path, index=False)
    train = s.load_train(path)
    assert list(train["split"].unique()) == ["train"] and len(train) == 2
    pd.DataFrame({"good": [1, 0]}).to_csv(path, index=False)
    with pytest.raises(ValueError, match="no split column"):
        s.load_train(path)


def test_wilson_interval_matches_the_textbook_value():
    low, high = s.wilson_interval(50, 100)
    assert low == pytest.approx(0.4038, abs=1e-4) and high == pytest.approx(0.5962, abs=1e-4)
    low, high = s.wilson_interval(0, 20)          # stays inside [0, 1], unlike the normal interval
    assert low == pytest.approx(0.0, abs=1e-12) and 0 < high < 0.2


def test_mean_interval_is_the_t_interval():
    mean, low, high = s.mean_interval([1, 2, 3, 4, 5])
    half = 2.7764451 * math.sqrt(2.5) / math.sqrt(5)
    assert mean == 3 and low == pytest.approx(3 - half) and high == pytest.approx(3 + half)


def test_proportion_difference_interval():
    diff, low, high = s.proportion_difference_interval(60, 100, 40, 100)
    assert diff == pytest.approx(0.2) and low < 0.2 < high and high - 0.2 == pytest.approx(0.2 - low)


def test_small_bins_are_merged_from_both_tails():
    obs, exp = s._merge_small(np.array([1, 2, 30, 40, 3, 1.0]), np.array([0.5, 2.0, 30, 40, 4.0, 1.5]))
    assert exp.tolist() == [32.5, 40.0, 5.5] and obs.tolist() == [33, 40, 4]   # 1.5 + 4.0 already reaches 5
    assert exp.sum() == pytest.approx(78.0)


def frame(goods_per_rider):
    rows = []
    for rider, goods in enumerate(goods_per_rider):
        for i, good in enumerate(goods):
            rows.append({"rider_id": f"R{rider}", "good": good, "detour_min": 3.0 + i if good else 6.0 + i})
    return pd.DataFrame(rows)


def test_binomial_fit_reports_counts_and_dispersion():
    rng = np.random.default_rng(1)
    df = frame([list(rng.binomial(1, 0.6, 4)) for _ in range(400)])
    fit = s.binomial_good_count_fit(df, 4)
    assert fit["riders"] == 400 and sum(fit["observed"]) == 400 and fit["dof"] >= 1
    assert 0.5 < fit["p"] < 0.7 and 0.7 < fit["dispersion"] < 1.3   # truly binomial data: about 1
    with pytest.raises(ValueError):
        s.binomial_good_count_fit(df, 9)


def test_random_top3_binomial_and_exact():
    assert s.random_top3_has_good(0.5) == pytest.approx(0.875)
    df = frame([[1, 0, 0, 0], [0, 0, 0, 0]])         # rider 1: 1 good of 4 -> miss 3/4 ... rider 2: never
    assert s.observed_random_top3_has_good(df) == pytest.approx((0.75 + 0.0) / 2)


def test_paired_tests_on_per_rider_differences():
    df = frame([[1, 0, 1, 0], [1, 1, 0, 0], [0, 1, 0, 1]] * 10)
    diffs = s.rider_detour_differences(df)
    assert len(diffs) == 30 and (diffs < 0).all()      # good candidates have the shorter detours here
    result = s.paired_tests(diffs + np.linspace(-0.5, 0.5, 30))
    assert result["mean"] < 0 and result["ci_high"] < 0 and result["t_p"] < 0.05 and result["wilcoxon_p"] < 0.05
    assert result["cohen_dz"] < 0 and result["df"] == 29


def test_chi_square_independence_and_cramers_v():
    df = pd.DataFrame({"group": ["a"] * 100 + ["b"] * 100, "good": [1] * 80 + [0] * 20 + [1] * 40 + [0] * 60})
    result = s.chi_square_independence(df, "group")
    assert result["dof"] == 1 and result["p_value"] < 0.001 and result["min_expected"] == 40
    assert 0.3 < result["cramers_v"] < 0.5


def test_logistic_regression_returns_odds_ratios_and_vif():
    rng = np.random.default_rng(3)
    n = 600
    detour = rng.uniform(0, 10, n)
    df = pd.DataFrame({"rider_id": [f"R{i // 6}" for i in range(n)], "detour_min": detour,
                       "arrival_gap_abs_min": rng.uniform(0, 15, n),
                       "shared_interest_count": np.where(rng.random(n) < 0.2, np.nan, rng.integers(0, 4, n)),
                       "conversation_pair": rng.choice(["same", "one_depends", "talkative_quiet"], n),
                       "peak_flag": rng.integers(0, 2, n)})
    df["good"] = (rng.random(n) < 1 / (1 + np.exp(-(2 - 0.3 * df["detour_min"])))).astype(int)
    _, table, vif = s.logistic_regression(df)
    assert table.loc["detour_min", "odds_ratio"] < 1 and table.loc["detour_min", "high"] < 1
    assert set(vif.index) == {"detour_min", "arrival_gap_abs_min", "shared_interests", "interests_shown", "peak_flag"}
