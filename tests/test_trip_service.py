"""Trip stages after acceptance: on the way, arrived, started with a one-time pickup PIN, completed."""

import re

import pytest
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Notification, Ride, RideRequest
from app.services import request_service, review_service, ride_service, trip_service
from tests.factories import make_ride, make_user, start_trip


@pytest.fixture
def booked(app):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver)
    db.session.commit()
    request = request_service.create_request(ride.id, passenger)
    request_service.accept_request(request.id, driver)
    return ride, driver, passenger, db.session.get(RideRequest, request.id)


def test_accepting_creates_a_four_digit_pin_for_the_passenger(booked):
    _, _, _, request = booked
    assert request.pickup_pin and len(request.pickup_pin) == 4 and request.pickup_pin.isdigit()
    assert request.pin_attempts == 0


def test_stages_must_go_in_order(booked):
    ride, driver, _, request = booked
    with pytest.raises(BusinessRuleError, match="can't move"):
        trip_service.mark_arrived(ride.id, driver)
    with pytest.raises(BusinessRuleError, match="can't move"):
        trip_service.start_trip(ride.id, driver, request.pickup_pin)
    with pytest.raises(BusinessRuleError, match="Start the ride"):
        ride_service.complete_ride(ride.id, driver)

    trip_service.mark_en_route(ride.id, driver)
    with pytest.raises(BusinessRuleError, match="can't move"):
        trip_service.mark_en_route(ride.id, driver)  # no repeating a stage
    trip_service.mark_arrived(ride.id, driver)
    trip_service.start_trip(ride.id, driver, request.pickup_pin)
    assert ride_service.complete_ride(ride.id, driver).status == "completed"
    assert db.session.get(Ride, ride.id).trip_stage == "completed"


def test_only_the_driver_moves_the_trip(booked):
    ride, _, passenger, _ = booked
    for action in (trip_service.mark_en_route, trip_service.mark_arrived):
        with pytest.raises(BusinessRuleError, match="Only the driver"):
            action(ride.id, passenger)
    with pytest.raises(BusinessRuleError, match="Only the driver"):
        trip_service.mark_en_route(ride.id, make_user())


def test_trip_needs_an_accepted_passenger(app):
    driver = make_user()
    ride = make_ride(driver)
    db.session.commit()
    with pytest.raises(BusinessRuleError, match="Accept a passenger"):
        trip_service.mark_en_route(ride.id, driver)


def test_wrong_pin_counts_attempts_and_locks(app, booked):
    ride, driver, passenger, request = booked
    app.config["TRIP_PIN_MAX_ATTEMPTS"] = 3
    trip_service.mark_en_route(ride.id, driver)
    trip_service.mark_arrived(ride.id, driver)
    wrong = "0000" if request.pickup_pin != "0000" else "1111"
    with pytest.raises(BusinessRuleError, match="2 attempts left"):
        trip_service.start_trip(ride.id, driver, wrong)
    with pytest.raises(BusinessRuleError, match="1 attempt left"):
        trip_service.start_trip(ride.id, driver, "12")  # malformed also counts
    with pytest.raises(BusinessRuleError, match="Too many wrong PINs"):
        trip_service.start_trip(ride.id, driver, wrong)
    # Locked: even the right PIN is refused until the passenger makes a new one.
    with pytest.raises(BusinessRuleError, match="Too many wrong PINs"):
        trip_service.start_trip(ride.id, driver, request.pickup_pin)
    assert db.session.get(RideRequest, request.id).pin_attempts == 3

    with pytest.raises(BusinessRuleError, match="Only the accepted passenger"):
        trip_service.reset_pin(ride.id, driver)
    fresh = trip_service.reset_pin(ride.id, passenger)
    assert fresh.pin_attempts == 0
    trip_service.start_trip(ride.id, driver, fresh.pickup_pin)
    assert db.session.get(Ride, ride.id).trip_stage == "started"


def test_pin_is_one_time(booked):
    ride, driver, _, request = booked
    pin = request.pickup_pin
    start_trip(ride.id, driver)
    stored = db.session.get(RideRequest, request.id)
    assert stored.pickup_pin is None and stored.pin_verified_at is not None
    with pytest.raises(BusinessRuleError):
        trip_service.start_trip(ride.id, driver, pin)


def test_started_ride_cannot_be_cancelled_or_withdrawn(booked):
    ride, driver, passenger, request = booked
    start_trip(ride.id, driver)
    with pytest.raises(BusinessRuleError, match="already started"):
        ride_service.cancel_ride(ride.id, driver)
    with pytest.raises(BusinessRuleError, match="already started"):
        request_service.cancel_request(request.id, passenger)


def test_withdrawal_before_start_resets_the_trip(booked):
    ride, driver, passenger, request = booked
    trip_service.mark_en_route(ride.id, driver)
    request_service.cancel_request(request.id, passenger)
    assert db.session.get(Ride, ride.id).trip_stage is None


def test_each_stage_notifies_and_completion_invites_reviews(booked):
    ride, driver, passenger, _ = booked
    start_trip(ride.id, driver)
    ride_service.complete_ride(ride.id, driver)
    types = list(db.session.scalars(select(Notification.type).where(Notification.user_id == passenger.id)
                                    .order_by(Notification.id)))
    assert types[-4:] == ["trip_en_route", "trip_arrived", "trip_started", "ride_completed"]
    links = set(db.session.scalars(select(Notification.link).where(Notification.type == "ride_completed")))
    assert links == {f"/rides/{ride.id}/review"}
    assert review_service.get_review_context(ride.id, passenger).can_review
    assert review_service.get_review_context(ride.id, driver).can_review


def test_pin_shown_only_to_the_passenger(booked):
    ride, driver, passenger, request = booked
    assert trip_service.trip_panel(ride, passenger)["pin"] == request.pickup_pin
    assert trip_service.trip_panel(ride, driver)["pin"] is None
    assert trip_service.trip_panel(ride, make_user()) is None
    assert trip_service.trip_panel(ride, None) is None


def test_old_accepted_request_without_pin_gets_one(app):
    from tests.factories import make_request
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver)
    request = make_request(ride, passenger, status="accepted")  # as before the migration: no PIN
    db.session.commit()
    assert request.pickup_pin is None
    panel = trip_service.trip_panel(ride, passenger)
    assert panel["pin"] and len(panel["pin"]) == 4


def test_trip_routes_and_pin_on_page(app, client_for, booked):
    ride, driver, passenger, request = booked
    d, p = client_for(driver), client_for(passenger)
    assert request.pickup_pin in p.get(f"/rides/{ride.id}").get_data(as_text=True)
    # The public map settings (the covered area's coordinates) are left out: a 4-digit PIN can occur inside them.
    driver_page = re.sub(r'<script type="application/json" id="map-config">.*?</script>', "",
                         d.get(f"/rides/{ride.id}").get_data(as_text=True), flags=re.S)
    assert request.pickup_pin not in driver_page
    for path in ("en-route", "arrived"):
        assert d.post(f"/rides/{ride.id}/trip/{path}", data={"csrf_token": d.csrf_token}).status_code == 302
    # The passenger cannot start their own ride.
    p.post(f"/rides/{ride.id}/trip/start", data={"csrf_token": p.csrf_token, "pin": request.pickup_pin})
    assert db.session.get(Ride, ride.id).trip_stage == "arrived"
    d.post(f"/rides/{ride.id}/trip/start", data={"csrf_token": d.csrf_token, "pin": request.pickup_pin})
    db.session.expire_all()
    assert db.session.get(Ride, ride.id).trip_stage == "started"
    # CSRF is required.
    assert d.post(f"/rides/{ride.id}/trip/en-route").status_code == 400
