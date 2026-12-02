"""Tests for app/ai/travel_time.py: snapping, directed lookups, the real stored matrix.

No network, no database. Small hand-made data with known answers. Points on the equator are used because there
0.01 degree of longitude is the same distance everywhere, which makes ties exact.
"""

import pytest

from app.ai.travel_time import MissingPair, TravelTimeModel, UnsupportedLocation, V1_MATRIX_PATH, haversine_km

POINTS = [("a", 0.0, -0.01), ("b", 0.0, 0.01), ("c", 0.0, 0.05)]
PAIRS = {
    ("a", "b"): (4.0, 2.2),
    ("b", "a"): (6.0, 2.5),   # deliberately different: one-way streets make directions differ
    ("a", "c"): (10.0, 6.7),
    ("c", "a"): (11.0, 6.9),
    ("b", "c"): (7.0, 4.5),
    ("c", "b"): (7.5, 4.6),
}


LIMIT_KM = 5.0   # the snap limit is always passed in; the model has none of its own


def model(points=POINTS, pairs=PAIRS):
    return TravelTimeModel.from_data(points, pairs)


# ---- Snapping ------------------------------------------------------------------------------------------------


def test_snap_picks_the_nearest_point():
    snap = model().snap(0.0, 0.011, LIMIT_KM)
    assert snap.point_id == "b"
    assert snap.snap_km == pytest.approx(haversine_km(0.0, 0.011, 0.0, 0.01))


def test_snap_tie_goes_to_the_smaller_id_whatever_the_point_order():
    # (0, 0) is exactly halfway between a (-0.01) and b (+0.01).
    assert model().snap(0.0, 0.0, LIMIT_KM).point_id == "a"
    reversed_order = model(points=list(reversed(POINTS)))
    assert reversed_order.snap(0.0, 0.0, LIMIT_KM).point_id == "a"


def test_point_beyond_max_snap_km_is_unsupported():
    one_point = model(points=[("a", 0.0, 0.0)], pairs={})
    with pytest.raises(UnsupportedLocation, match="the limit is 1.0 km"):
        one_point.snap(0.0, 0.02, 1.0)   # about 2.2 km away


def test_boundary_snap_distance_passes():
    limit = haversine_km(0.0, 0.0, 0.0, 0.005)
    one_point = model(points=[("a", 0.0, 0.0)], pairs={})
    assert one_point.snap(0.0, 0.005, limit).snap_km == limit


def test_the_model_has_no_snap_limit_of_its_own():
    assert not hasattr(model(), "max_snap_km")
    with pytest.raises(TypeError):
        model().snap(0.0, 0.03)          # the limit must be given
    with pytest.raises(UnsupportedLocation):
        model().snap(0.0, 0.03, 0.1)


def test_nearest_has_no_limit():
    assert model().nearest(0.0, 0.2).point_id == "c"


# ---- Lookups -------------------------------------------------------------------------------------------------


def test_same_point_is_zero_minutes_and_zero_km():
    m = model()
    assert m.minutes("b", "b") == 0.0
    assert m.km("b", "b") == 0.0


def test_directed_times_are_read_as_stored():
    m = model()
    assert m.minutes("a", "b") == 4.0
    assert m.minutes("b", "a") == 6.0
    assert m.km("b", "a") == 2.5


def test_missing_pair_raises():
    m = model(pairs={("a", "b"): (4.0, 2.2)})
    with pytest.raises(MissingPair):
        m.minutes("b", "a")
    assert ("b", "a") in m.missing_pairs()


def test_unknown_point_is_a_missing_pair_even_to_itself():
    with pytest.raises(MissingPair):
        model().minutes("nowhere", "nowhere")


def test_leg_minutes_snaps_both_ends_and_reports_the_snap_distances():
    leg = model().leg_minutes(0.0, -0.011, 0.0, 0.012, LIMIT_KM)
    assert (leg.from_id, leg.to_id, leg.minutes, leg.km) == ("a", "b", 4.0, 2.2)
    assert leg.from_snap_km == pytest.approx(haversine_km(0.0, -0.011, 0.0, -0.01))
    assert leg.to_snap_km == pytest.approx(haversine_km(0.0, 0.012, 0.0, 0.01))


def test_leg_minutes_refuses_an_unsupported_end():
    with pytest.raises(UnsupportedLocation):
        model().leg_minutes(0.0, -0.01, 1.0, 1.0, 0.5)


@pytest.mark.parametrize("bad_pairs", [{("a", "zz"): (1.0, 1.0)}, {("a", "b"): (-1.0, 1.0)}])
def test_bad_data_is_refused_when_the_model_is_built(bad_pairs):
    with pytest.raises(ValueError):
        model(pairs=bad_pairs)


def test_duplicate_point_ids_are_refused():
    with pytest.raises(ValueError):
        model(points=[("a", 0.0, 0.0), ("a", 1.0, 1.0)], pairs={})


# ---- The old (v1) stored matrix, 23 points; the v2 matrix is tested in test_ai_matrix_v2.py ---------------------

real = pytest.mark.skipif(not V1_MATRIX_PATH.exists(),
                          reason=f"The old matrix {V1_MATRIX_PATH} is not in this checkout "
                                 "(simulation/ is not committed).")


@real
def test_real_matrix_has_every_ordered_pair_and_no_negative_value():
    m = TravelTimeModel.from_v1_file()
    assert len(m.points) == 23
    assert m.missing_pairs() == []
    assert len(m.minutes_by_pair) == 23 * 22
    assert min(m.minutes_by_pair.values()) > 0
    assert min(m.km_by_pair.values()) > 0


@real
def test_real_matrix_snaps_a_stored_point_to_itself():
    m = TravelTimeModel.from_v1_file()
    tahrir = next(p for p in m.points if p.id == "downtown:0")
    assert m.snap(tahrir.lat, tahrir.lng, 1.0).point_id == "downtown:0"
