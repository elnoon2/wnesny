"""Pins the documented differences between the CURRENT engine's hard filter and the new AI constraints.

docs/ai/CONSTRAINTS_VS_CURRENT.md shows these cases as a table. The old filter is called exactly as it is today
(app/services/matching_service.hard_filter_reason, with the app's own MATCH_* config); it is not changed.

Approximation used for the old filter: it normally gets the ride's OSRM street polyline. Here it gets the straight
line A -> D, plus the stored A -> D distance and duration, because there is no network in tests.
"""

from datetime import datetime, timedelta

import pytest

from app.ai import constraints as c
from app.ai.travel_time import V1_MATRIX_PATH, TravelTimeModel
from app.config import BaseConfig
from app.services import matching_service as ms

pytestmark = pytest.mark.skipif(not V1_MATRIX_PATH.exists(),
                                reason=f"The old matrix {V1_MATRIX_PATH} is not in this checkout.")

T0 = datetime(2030, 3, 4, 8, 0)
LIMITS = c.Limits(now=datetime(2030, 3, 4, 6, 0))
ZAYED, TAHRIR, MOHANDESSIN, DOKKI = "sheikh_zayed:0", "downtown:0", "mohandessin:0", "dokki:0"


@pytest.fixture(scope="module")
def model():
    return TravelTimeModel.from_v1_file()   # the cases were computed on the 23-point (v1) matrix


def point(model, point_id):
    return next((p.lat, p.lng) for p in model.points if p.id == point_id)


def compare(model, a, b, cc, d, departure=T0, wanted=None, driver_busy=(), rider_busy=(), pickup=None):
    """Return (old reason or None, tuple of new violated constraints)."""
    origin, destination = point(model, a), point(model, d)
    pickup = pickup or point(model, b)
    dropoff = point(model, cc)
    config = ms.MatchConfig.from_app({k: getattr(BaseConfig, k) for k in dir(BaseConfig) if k.startswith("MATCH_")})
    query = ms.MatchQuery(wanted_time=wanted, pickup=pickup, dropoff=dropoff)
    old = ms.hard_filter_reason(departure, [list(origin), list(destination)], query, config,
                                int(model.km(a, d) * 1000), int(model.minutes(a, d) * 60))
    new = c.check_all(c.RideOffer(1, 10, origin, destination, departure, driver_busy=driver_busy),
                      c.RideRequest(20, pickup, dropoff, wanted, rider_busy=rider_busy), model, LIMITS)
    return old, new.violated


def test_case_1_departure_on_time_but_arrival_23_minutes_late(model):
    assert compare(model, ZAYED, MOHANDESSIN, DOKKI, TAHRIR, wanted=T0) == (None, ("arrival_time_ok",))


def test_case_2_departure_23_minutes_early_but_arrival_on_time(model):
    early = T0 - timedelta(minutes=23)
    assert compare(model, ZAYED, MOHANDESSIN, DOKKI, TAHRIR, departure=early, wanted=T0) == \
        ("outside time window", ())


def test_case_3_old_estimate_refuses_a_short_real_detour(model):
    assert compare(model, "giza_square:0", DOKKI, MOHANDESSIN, "sheikh_zayed:1") == ("detour too long", ())


def test_case_4_old_estimate_accepts_a_31_minute_real_detour(model):
    assert compare(model, "mokattam:0", "maadi:0", "haram:0", "sixth_october:1") == (None, ("detour_within_limit",))


def test_case_5_old_filter_misses_a_cheaper_reverse_order(model):
    assert compare(model, "haram:1", MOHANDESSIN, DOKKI, "abbassia:0") == (None, ("direction_valid",))


def test_case_6_driver_overlap_exists_only_in_the_new_rules(model):
    busy = ((T0 + timedelta(minutes=20), T0 + timedelta(minutes=60)),)
    assert compare(model, ZAYED, MOHANDESSIN, DOKKI, TAHRIR, driver_busy=busy) == (None, ("no_overlap_driver",))


def test_case_7_rider_overlap_exists_only_in_the_new_rules(model):
    busy = ((T0 + timedelta(minutes=20), T0 + timedelta(minutes=40)),)
    assert compare(model, ZAYED, MOHANDESSIN, DOKKI, TAHRIR, rider_busy=busy) == (None, ("no_overlap_rider",))


def test_case_8_unsupported_location_is_refused_only_by_the_new_rules(model):
    zayed, mohandessin = point(model, ZAYED), point(model, MOHANDESSIN)
    halfway = ((zayed[0] + mohandessin[0]) / 2, (zayed[1] + mohandessin[1]) / 2)   # about 5 km from any point
    assert compare(model, ZAYED, None, DOKKI, TAHRIR, pickup=halfway) == (None, ("locations_supported",))


def test_case_9_both_accept_an_on_route_rider_without_a_time(model):
    assert compare(model, ZAYED, MOHANDESSIN, DOKKI, TAHRIR) == (None, ())


def test_case_10_both_refuse_a_wrong_direction_rider(model):
    old, new = compare(model, ZAYED, "downtown:1", "sheikh_zayed:1", TAHRIR)
    assert old == "wrong direction"
    assert "direction_valid" in new
