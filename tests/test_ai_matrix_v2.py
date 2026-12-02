"""Tests for the v2 travel-time files (app/ai/data/) and their build script (tools/build_travel_matrix.py).

No network: every test in this file runs with sockets blocked (the `no_network` fixture), so a hidden request
would fail the test instead of reaching a server.
"""

import hashlib
import importlib
import json
import socket
import sys
from datetime import datetime

import pytest

from app.ai import constraints as c
from app.ai.travel_time import (DATA_DIR, V1_MATRIX_PATH, V2_MATRIX_PATH, V2_META_PATH, V2_POINTS_PATH,
                                TravelTimeModel, UnsupportedLocation, haversine_km)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any attempt to open a connection or resolve a host name fails loudly."""
    def refuse(*args, **kwargs):
        raise AssertionError("A test tried to use the network.")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture(scope="module")
def v2():
    return TravelTimeModel.from_files()


@pytest.fixture(scope="module")
def meta():
    return json.loads(V2_META_PATH.read_text(encoding="utf-8"))


# ---- The committed v2 files ------------------------------------------------------------------------------------


def test_v2_is_the_default_and_has_every_ordered_pair(v2):
    assert len(v2.points) == 66
    assert v2.missing_pairs() == []
    assert len(v2.minutes_by_pair) == 66 * 65


def test_v2_has_no_negative_value_and_zero_on_the_diagonal(v2):
    assert min(v2.minutes_by_pair.values()) > 0
    assert min(v2.km_by_pair.values()) > 0
    raw = json.loads(V2_MATRIX_PATH.read_text(encoding="utf-8"))
    for i in range(len(raw["point_ids"])):
        assert raw["minutes"][i][i] == 0 and raw["km"][i][i] == 0
    assert all(value is not None for row in raw["minutes"] + raw["km"] for value in row)


def test_meta_point_count_and_validation_match(v2, meta):
    assert meta["point_count"] == len(v2.points)
    assert meta["existing_points"] + meta["generated_points"] == meta["point_count"]
    assert meta["validation"]["ok"] is True
    assert meta["validation"]["missing"] == 0


def test_meta_checksums_match_the_files(meta):
    for path in (V2_POINTS_PATH, V2_MATRIX_PATH):
        assert hashlib.sha256(path.read_bytes()).hexdigest() == meta["sha256"][path.name]


def test_the_23_original_points_are_first_with_the_same_ids():
    points = json.loads(V2_POINTS_PATH.read_text(encoding="utf-8"))["points"]
    existing = [p for p in points if p["source"] == "existing"]
    assert len(existing) == 23
    assert points[:23] == existing          # first, in order


@pytest.mark.skipif(not V1_MATRIX_PATH.exists(), reason="The old 23-point matrix is not in this checkout.")
def test_the_23_original_points_keep_their_coordinates():
    old = {p["id"]: (p["lat"], p["lng"]) for p in json.loads(V1_MATRIX_PATH.read_text(encoding="utf-8"))["points"]}
    new = {p.id: (p.lat, p.lng) for p in TravelTimeModel.from_files().points}
    assert {pid: new[pid] for pid in old} == old


def test_point_spacing_is_at_least_0_6_km(v2):
    points = v2.points
    closest = min(haversine_km(a.lat, a.lng, b.lat, b.lng) for i, a in enumerate(points) for b in points[i + 1:])
    assert closest >= 0.6


def test_the_point_set_is_the_same_on_every_load(v2):
    again = TravelTimeModel.from_files()
    assert again.points == v2.points
    assert again.minutes_by_pair == v2.minutes_by_pair


def test_generated_points_moved_at_most_150_m():
    points = json.loads(V2_POINTS_PATH.read_text(encoding="utf-8"))["points"]
    assert all(p["moved_m"] <= 150 for p in points)
    assert all(p["moved_m"] == 0 for p in points if p["source"] == "existing")


def test_data_folder_holds_only_json_files():
    # Step D added the Naive Bayes parameter file (nb_params_v1.json) to this folder, so the rule is now:
    # only JSON files, and the three v2 travel-time files are among them.
    assert {p.suffix for p in DATA_DIR.iterdir()} == {".json"}
    names = {p.name for p in DATA_DIR.iterdir()}
    assert {"travel_points_v2.json", "travel_matrix_v2.json", "travel_matrix_v2.meta.json"} <= names


# ---- The snap limit lives only in Limits ----------------------------------------------------------------------


def test_v2_snapping_still_refuses_beyond_the_limit(v2):
    with pytest.raises(UnsupportedLocation):
        v2.snap(30.30, 31.20, 1.0)          # far north of every point


def test_the_snap_limit_comes_only_from_limits(v2):
    assert not hasattr(v2, "max_snap_km")
    assert c.Limits(now=datetime(2030, 1, 1)).max_snap_km == c.DEFAULT_MAX_SNAP_KM == 1.5
    tahrir = next(p for p in v2.points if p.id == "downtown:0")
    pickup = (30.0664, 31.23575)                    # north of Tahrir, about 1.11 km from Ramses Station
    nearest_km = v2.nearest(*pickup).snap_km
    assert 1.0 < nearest_km < 1.5
    ride = c.RideOffer(1, 10, (tahrir.lat, tahrir.lng), (30.0742, 31.3459), datetime(2030, 1, 1, 9))
    request = c.RideRequest(20, pickup, (30.0857, 31.3302))
    strict = c.check_all(ride, request, v2, c.Limits(now=datetime(2030, 1, 1), max_snap_km=1.0))
    loose = c.check_all(ride, request, v2, c.Limits(now=datetime(2030, 1, 1), max_snap_km=1.5))
    assert "locations_supported" in strict.violated
    assert "locations_supported" not in loose.violated


def test_v2_constraints_run_with_the_network_blocked(v2):
    ids = {p.id: (p.lat, p.lng) for p in v2.points}
    report = c.check_all(c.RideOffer(1, 10, ids["sheikh_zayed:0"], ids["downtown:0"], datetime(2030, 1, 1, 8)),
                         c.RideRequest(20, ids["mohandessin:0"], ids["dokki:0"]), v2,
                         c.Limits(now=datetime(2030, 1, 1)))
    assert report.feasible


# ---- The build script -----------------------------------------------------------------------------------------


def test_build_script_import_makes_no_network_call():
    sys.modules.pop("tools.build_travel_matrix", None)
    module = importlib.import_module("tools.build_travel_matrix")    # the fixture would fail any connection
    assert hasattr(module, "main")


def test_build_script_dry_run_prints_the_plan_offline(capsys):
    from tools import build_travel_matrix as build
    assert build.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Plan: 67 points at most")
    assert "44 'nearest' requests" in out and "16 table blocks of 20 x 20" in out and "at most 60 requests" in out


def test_build_script_point_selection_is_deterministic_with_a_fake_nearest():
    from tools import build_travel_matrix as build
    def fake_nearest(lat, lng):            # move every candidate about 55 m north, never the network
        return lat + 0.0005, lng
    quiet = lambda message: None           # noqa: E731
    first = build.select_points(fake_nearest, quiet)
    second = build.select_points(fake_nearest, quiet)
    assert first == second
    assert [p.id for p in first[:23]] == [p.id for p in build.load_existing_points()]
    assert all(50 < p.moved_m < 60 for p in first if p.source == "generated")


def test_build_script_drops_a_candidate_that_moved_too_far():
    from tools import build_travel_matrix as build
    messages = []
    points = build.select_points(lambda lat, lng: (lat + 0.01, lng), messages.append)   # about 1.1 km
    assert all(p.source == "existing" for p in points)
    assert any("nearest road is" in m for m in messages)


def test_build_script_user_agent_default_matches_the_app(monkeypatch):
    from app.config import BaseConfig
    from tools import build_travel_matrix as build
    assert build.DEFAULT_USER_AGENT == "Wnesny/1.0 (student project; set MAP_USER_AGENT in .env)"
    if "MAP_USER_AGENT" not in __import__("os").environ:
        assert BaseConfig.MAP_USER_AGENT == build.DEFAULT_USER_AGENT


def test_build_script_validation_reports_problems():
    from tools import build_travel_matrix as build
    good = build.validate([[0, 5], [6, 0]], [[0, 1.0], [1.1, 0]])
    bad = build.validate([[0, None], [-1, 0]], [[0, 1.0], [1.1, 0.5]])
    assert good["ok"] and good["missing"] == 0
    assert not bad["ok"] and bad["missing"] == 1 and bad["negative"] == 1 and bad["bad_diagonal"] == 1
