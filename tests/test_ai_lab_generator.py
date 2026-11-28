"""Tests for the simulated training data (ai_lab/). They need the analysis packages and skip without them.

Most tests use the quick configuration, generated once per module into a temporary folder. The tests marked "default
data" read the committed full dataset in ai_lab/data/ (skipped if it is not there).
"""

import ast
import socket
from datetime import datetime
from pathlib import Path

import pytest

pd = pytest.importorskip("pandas")
np = pytest.importorskip("numpy")
pytest.importorskip("scipy")

from ai_lab import dictionary, generate, sanity  # noqa: E402
from ai_lab.config import Config  # noqa: E402
from app.ai import constraints as c  # noqa: E402
from app.ai.travel_time import TravelTimeModel  # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = PROJECT / "ai_lab" / "data"
needs_default_data = pytest.mark.skipif(not (DEFAULT_DATA / "pairs.csv").exists(),
                                        reason="The full dataset ai_lab/data/pairs.csv has not been generated.")


def run_quick(out_dir: Path, cfg: Config = None) -> dict:
    cfg = cfg or Config.quick()
    frame, info = generate.generate(cfg)
    return generate.write_outputs(frame, info, out_dir, with_dictionary=False)


@pytest.fixture(scope="module")
def quick(tmp_path_factory):
    """The quick dataset, generated once with the network blocked (a hidden request would fail here)."""
    out = tmp_path_factory.mktemp("quick")
    real_connect, real_lookup = socket.socket.connect, socket.getaddrinfo

    def refuse(*args, **kwargs):
        raise AssertionError("The generator tried to use the network.")
    socket.socket.connect, socket.getaddrinfo = refuse, refuse
    try:
        paths = run_quick(out)
    finally:
        socket.socket.connect, socket.getaddrinfo = real_connect, real_lookup
    return {"paths": paths, "pairs": pd.read_csv(paths["pairs"]), "truth": pd.read_csv(paths["hidden_truth"])}


# ---- Determinism -----------------------------------------------------------------------------------------------


def test_same_seed_gives_byte_identical_files(quick, tmp_path):
    again = run_quick(tmp_path)
    for name in ("pairs", "hidden_truth"):
        assert again[name].read_bytes() == quick["paths"][name].read_bytes()


def test_a_different_seed_gives_different_files(quick, tmp_path):
    other = run_quick(tmp_path, Config.quick(seed=2027))
    assert other["pairs"].read_bytes() != quick["paths"]["pairs"].read_bytes()


# ---- Splits and feasibility ------------------------------------------------------------------------------------


def test_no_driver_or_rider_appears_in_two_splits(quick):
    pairs = quick["pairs"]
    assert (pairs.groupby("driver_id")["split"].nunique() == 1).all()
    assert (pairs.groupby("rider_id")["split"].nunique() == 1).all()
    assert set(pairs["split"]) == {"train", "validation", "test"}


def test_every_exported_pair_is_feasible_under_the_real_constraints(quick):
    model, cfg = TravelTimeModel.from_files(), Config.quick()
    limits = c.Limits(now=datetime.combine(cfg.anchor_monday, datetime.min.time()), max_snap_km=cfg.max_snap_km)
    for row in quick["pairs"].itertuples():
        offer = c.RideOffer(id=row.ride_id, driver_id=row.driver_id, origin=(row.origin_lat, row.origin_lng),
                            destination=(row.destination_lat, row.destination_lng),
                            departure=datetime.fromisoformat(row.departure_time), driver_gender=row.driver_gender,
                            driver_same_gender_only=bool(row.driver_same_gender_only))
        request = c.RideRequest(rider_id=row.rider_id, pickup=(row.pickup_lat, row.pickup_lng),
                                dropoff=(row.dropoff_lat, row.dropoff_lng),
                                wanted=datetime.fromisoformat(row.wanted_time), rider_gender=row.rider_gender,
                                rider_same_gender_only=bool(row.rider_same_gender_only))
        report = c.check_all(offer, request, model, limits)
        assert report.feasible, (row.pair_id, report.violated)
        assert report.detour_min == pytest.approx(row.detour_min, abs=1e-4)


def test_candidate_sets_have_3_to_12_candidates(quick):
    sizes = quick["pairs"].groupby("scenario_id").size()
    assert sizes.min() >= 3 and sizes.max() <= 12


# ---- Outcome ---------------------------------------------------------------------------------------------------


def test_positive_rate_is_inside_the_configured_range(quick):
    low, high = Config.quick().positive_rate_range
    assert low <= quick["pairs"]["good"].mean() <= high


def test_labels_do_not_depend_on_the_apps_matching_weights(quick, tmp_path, monkeypatch):
    from app.config import BaseConfig
    monkeypatch.setattr(BaseConfig, "MATCH_WEIGHTS", {"interests": 0.0, "route": 1.0, "education": 0.0,
                                                      "conversation": 0.0, "field": 0.0})
    monkeypatch.setattr(BaseConfig, "MATCH_TIME_WINDOW_MIN", 120)
    again = run_quick(tmp_path)
    assert again["pairs"].read_bytes() == quick["paths"]["pairs"].read_bytes()


def test_rating_follows_from_the_hidden_truth_alone(quick):
    """Recompute u from hidden_truth.csv and the unmasked numbers: the exported rating must follow."""
    from ai_lab.outcome import ratings
    cfg, pairs, truth = Config.quick(), quick["pairs"], quick["truth"]
    u = (truth["b0"] + cfg.coef("b1_jaccard") * truth["true_jaccard"] + cfg.coef("b2_detour") * pairs["detour_min"]
         + cfg.coef("b3_peak") * pairs["peak_flag"] + cfg.coef("b4_abs_gap") * pairs["arrival_gap_abs_min"]
         + cfg.coef("b5_conversation") * truth["conversation_match"]
         + cfg.coef("b6_talkative_x_jaccard") * truth["both_talkative"] * truth["true_jaccard"]
         + truth["driver_effect"] + truth["rider_effect"] + truth["noise"])
    assert np.abs(u - truth["latent_u"]).max() < 1e-3
    assert (ratings(truth["latent_u"].to_numpy(), cfg) == pairs["rating"].to_numpy()).all()


def test_education_coefficient_is_exactly_zero():
    assert Config().coef("b7_education") == 0.0


@needs_default_data
def test_education_is_not_associated_with_the_outcome_on_the_full_data():
    control = sanity.education_control(pd.read_csv(DEFAULT_DATA / "pairs.csv"))
    assert control["n"] > 2000
    assert control["p"] > 0.05                   # chi-square test of independence
    assert abs(control["difference"]) < 0.03     # good-rate difference between match 1 and match 0


# ---- Masking ---------------------------------------------------------------------------------------------------


def test_hidden_values_are_missing_never_zero(quick):
    pairs, truth = quick["pairs"], quick["truth"]
    hidden = pairs["interests_hidden"] == 1
    assert hidden.any() and (~hidden).any()
    assert pairs.loc[hidden, ["jaccard", "shared_interest_count"]].isna().all().all()
    assert pairs.loc[~hidden, ["jaccard", "shared_interest_count"]].notna().all().all()
    assert truth.loc[hidden, "true_jaccard"].notna().all()
    edu_hidden = pairs["education_hidden"] == 1
    assert pairs.loc[edu_hidden, "education_match"].isna().all()
    assert pairs.loc[~edu_hidden, "education_match"].notna().all()


def test_hiding_never_changes_the_outcome(quick, tmp_path):
    from dataclasses import replace
    nothing_hidden = replace(Config.quick(), hide_interests_rate=0.0, education_hidden_rate=0.0)
    paths = run_quick(tmp_path, nothing_hidden)
    open_pairs = pd.read_csv(paths["pairs"])
    assert open_pairs["jaccard"].notna().all()
    assert (open_pairs["good"].to_numpy() == quick["pairs"]["good"].to_numpy()).all()
    assert (open_pairs["rating"].to_numpy() == quick["pairs"]["rating"].to_numpy()).all()


# ---- Columns ---------------------------------------------------------------------------------------------------


def test_gender_and_hidden_truth_are_not_evidence():
    evidence = set(dictionary.EVIDENCE_COLUMNS)
    assert not evidence & {"rider_gender", "driver_gender", "rider_same_gender_only", "driver_same_gender_only"}
    assert not evidence & set(dictionary.HIDDEN_COLUMNS)
    assert len(dictionary.EVIDENCE_COLUMNS) >= 8


def test_dictionary_lists_exactly_the_exported_columns(quick):
    assert list(quick["pairs"].columns) == dictionary.PAIRS_COLUMNS
    assert list(quick["truth"].columns) == dictionary.HIDDEN_COLUMNS
    written = pd.read_csv(PROJECT / "ai_lab" / "data_dictionary.csv")
    assert list(zip(written["name"], written["file"])) == [(col.name, col.file) for col in dictionary.COLUMNS]
    assert set(written["role"]) <= set(dictionary.ROLES)


@needs_default_data
def test_default_data_has_at_least_1000_rows_and_8_evidence_variables():
    pairs = pd.read_csv(DEFAULT_DATA / "pairs.csv")
    assert len(pairs) >= 1000
    assert len([name for name in dictionary.EVIDENCE_COLUMNS if name in pairs.columns]) >= 8
    assert 0.50 <= pairs["good"].mean() <= 0.75


def test_vocabularies_match_the_app():
    from ai_lab import vocab
    from app.models.user import CONVERSATION_PREFERENCES, EDUCATION_VISIBILITIES, GENDERS
    from app.services.interest_service import DEFAULT_INTERESTS
    from app.services.validation import EDUCATION_LEVEL_LABELS
    assert vocab.INTERESTS == DEFAULT_INTERESTS
    assert vocab.CONVERSATION_PREFERENCES == CONVERSATION_PREFERENCES
    assert vocab.GENDERS == GENDERS
    assert vocab.EDUCATION_VISIBILITIES == EDUCATION_VISIBILITIES
    assert vocab.EDUCATION_LEVELS == tuple(EDUCATION_LEVEL_LABELS)


# ---- No network, no clock, no app imports ----------------------------------------------------------------------

FORBIDDEN = ("datetime.now", ".now(", "utcnow", "date.today", ".today(", "time.time(", "import urllib",
             "from urllib", "import socket", "from socket", "http.client", "import requests", "import random")


def test_ai_lab_never_reads_the_clock_or_uses_the_network():
    for path in sorted((PROJECT / "ai_lab").glob("*.py")):
        source = path.read_text(encoding="utf-8")
        for forbidden in FORBIDDEN:
            assert forbidden not in source, f"{path.name} contains {forbidden!r}"
        # time.perf_counter is allowed only where a run time is reported (never inside the logic): generate.main, and
        # (step E) assignment_experiment.timed, which measures the solver and the baselines from outside.
        if "perf_counter" in source:
            assert path.name in ("generate.py", "assignment_experiment.py")


def test_nothing_under_app_imports_ai_lab():
    for path in (PROJECT / "app").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not any(name.split(".")[0] == "ai_lab" for name in names), path
