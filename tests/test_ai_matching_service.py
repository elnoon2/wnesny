"""The site's AI matching glue (app/services/ai_matching.py): the overlap rule at accept time and the Best Value
estimate, with real supported map points. No network: rides are created with make_ride (no routing call)."""

from datetime import timedelta

import pytest

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models.base import local_now
from app.services import ai_matching, fare_service, request_service
from app.services.ai_matching import SearchQuery
from tests.factories import make_request, make_ride, make_user

# Mohandessin -> Downtown; the passenger rides Dokki -> Tahrir (supported points, on the way).
RIDE_POINTS = {"origin_lat": 30.05326, "origin_lng": 31.20186, "destination_lat": 30.0618, "destination_lng": 31.246}
PICKUP, DROPOFF = (30.03823, 31.21136), (30.04439, 31.23575)


def ride_at(driver, when, **overrides):
    return make_ride(driver, departure_time=when, **{**RIDE_POINTS, **overrides})


def pending(ride, passenger):
    request = make_request(ride, passenger)
    request.pickup_lat, request.pickup_lng = PICKUP
    request.dropoff_lat, request.dropoff_lng = DROPOFF
    db.session.flush()
    return request


@pytest.fixture
def when():
    return (local_now() + timedelta(days=2)).replace(hour=9, minute=0, second=0, microsecond=0)


# ---- Overlap at accept time -----------------------------------------------------------------------------------


def test_driver_cannot_accept_two_overlapping_trips(app, when):
    driver = make_user()
    first, second = ride_at(driver, when), ride_at(driver, when + timedelta(minutes=10))
    request_service.accept_request(pending(first, make_user()).id, driver)
    late = pending(second, make_user())
    db.session.commit()

    with pytest.raises(BusinessRuleError, match="driver already has a confirmed trip"):
        request_service.accept_request(late.id, driver)
    assert db.session.get(type(late), late.id).status == "pending"


def test_passenger_cannot_be_confirmed_on_two_overlapping_trips(app, when):
    passenger = make_user()
    a, b = make_user(), make_user()
    ride_a, ride_b = ride_at(a, when), ride_at(b, when)  # the same short part of the trip at the same time
    request_service.accept_request(pending(ride_a, passenger).id, a)
    second = pending(ride_b, passenger)
    db.session.commit()

    with pytest.raises(BusinessRuleError, match="passenger already has a confirmed trip"):
        request_service.accept_request(second.id, b)


def test_back_to_back_trips_do_not_overlap(app, when):
    driver = make_user()
    first = ride_at(driver, when)
    request_service.accept_request(pending(first, make_user()).id, driver)
    later = ride_at(driver, when + timedelta(hours=3))
    request = pending(later, make_user())
    db.session.commit()

    assert ai_matching.overlap_problem(request) is None
    assert request_service.accept_request(request.id, driver).status == "accepted"


# ---- Best Value estimate --------------------------------------------------------------------------------------


def test_estimate_offer_prices_the_passengers_part_and_the_pickup_time(app, when):
    ride = ride_at(make_user(), when)
    offer = fare_service.estimate_offer(ride, PICKUP, DROPOFF)

    assert offer is not None and offer["total_piasters"] > 0
    assert when <= offer["pickup_at"] <= when + timedelta(minutes=15)


@pytest.mark.parametrize("change", [{"origin_lat": None, "origin_lng": None}, {"mode": "instant"}])
def test_estimate_offer_is_none_without_points_or_for_ride_now(app, when, change):
    assert fare_service.estimate_offer(ride_at(make_user(), when, **change), PICKUP, DROPOFF) is None


def test_estimate_offer_is_none_outside_the_supported_area(app, when):
    assert fare_service.estimate_offer(ride_at(make_user(), when), (30.5, 31.5), DROPOFF) is None


def test_best_value_marks_exactly_one_ride_and_needs_points(app, when):
    rides = [ride_at(make_user(), when), ride_at(make_user(), when + timedelta(minutes=5))]
    results = [{"ride": r} for r in rides]

    summary = fare_service.mark_best_value(results, SearchQuery(pickup=PICKUP, dropoff=DROPOFF))
    assert summary is not None and sum(r["best_value"] for r in results) == 1
    assert results[0]["best_value"]                        # same price: the earlier pickup wins

    plain = [{"ride": r} for r in rides]
    assert fare_service.mark_best_value(plain, SearchQuery()) is None
    assert not any(r["best_value"] for r in plain)
