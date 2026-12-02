from datetime import timedelta

import pytest
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Notification, Ride, RideRequest
from app.models.base import local_now
from app.services import notification_service, request_service, ride_service
from tests.factories import start_trip, make_request, make_ride, make_user


def notifications_for(user):
    return db.session.scalars(select(Notification).where(Notification.user_id == user.id)).all()


def statuses(*requests):
    db.session.expire_all()
    return [db.session.get(RideRequest, r.id).status for r in requests]


@pytest.fixture
def ride_with_driver(app):
    driver = make_user(name="Driver Dina")
    ride = make_ride(driver)
    db.session.commit()
    return ride, driver


# create_request


def test_create_request_is_pending_and_notifies_driver(ride_with_driver):
    ride, driver = ride_with_driver
    passenger = make_user(name="Passenger Pat")

    request = request_service.create_request(ride.id, passenger)

    assert request.status == "pending"
    assert (request.ride_id, request.passenger_id) == (ride.id, passenger.id)
    [notification] = notifications_for(driver)
    assert notification.type == "request_received"
    assert "Passenger Pat" in notification.text


def test_user_cannot_request_own_ride(ride_with_driver):
    ride, driver = ride_with_driver

    with pytest.raises(BusinessRuleError, match="cannot request your own ride"):
        request_service.create_request(ride.id, driver)
    assert db.session.query(RideRequest).count() == 0


@pytest.mark.parametrize("status", ["cancelled", "completed"])
def test_no_requests_on_cancelled_or_completed_ride(app, status):
    ride = make_ride(make_user(), status=status)

    with pytest.raises(BusinessRuleError, match=f"This ride is {status} and no longer accepts requests"):
        request_service.create_request(ride.id, make_user())
    assert db.session.query(RideRequest).count() == 0


def test_no_requests_on_past_ride(app):
    ride = make_ride(make_user(), departure_time=local_now() - timedelta(minutes=5))

    with pytest.raises(BusinessRuleError, match="already departed"):
        request_service.create_request(ride.id, make_user())


def test_no_request_when_ride_already_has_accepted_passenger(ride_with_driver):
    ride, _ = ride_with_driver
    make_request(ride, make_user(), status="accepted")

    with pytest.raises(BusinessRuleError, match="This ride is already full."):
        request_service.create_request(ride.id, make_user())


@pytest.mark.parametrize("earlier_status", ["pending", "accepted", "rejected", "cancelled"])
def test_no_duplicate_request_from_same_passenger(app, earlier_status):
    ride = make_ride(make_user())
    passenger = make_user()
    make_request(ride, passenger, status=earlier_status)
    if earlier_status == "accepted":
        # Make the ride "not full" so the duplicate check is what stops it.
        db.session.get(RideRequest, ride.requests[0].id).status = "cancelled"
        db.session.flush()

    with pytest.raises(BusinessRuleError, match="already sent a request"):
        request_service.create_request(ride.id, passenger)


def test_create_request_for_missing_ride(app):
    with pytest.raises(BusinessRuleError, match="Ride not found."):
        request_service.create_request(4040, make_user())


def test_one_passenger_can_request_many_rides(app):
    passenger = make_user()
    request_service.create_request(make_ride(make_user()).id, passenger)
    request_service.create_request(make_ride(make_user()).id, passenger)

    assert len(request_service.list_my_requests(passenger)) == 2


# accept_request


def test_accepting_auto_rejects_other_pending_requests_and_notifies_everyone(ride_with_driver):
    ride, driver = ride_with_driver
    chosen, other_1, other_2, already_rejected = make_user(), make_user(), make_user(), make_user()
    chosen_req = make_request(ride, chosen)
    other_req_1 = make_request(ride, other_1)
    other_req_2 = make_request(ride, other_2)
    rejected_req = make_request(ride, already_rejected, status="rejected")
    db.session.commit()

    request_service.accept_request(chosen_req.id, driver)

    assert statuses(chosen_req, other_req_1, other_req_2, rejected_req) == ["accepted", "rejected", "rejected", "rejected"]
    assert [n.type for n in notifications_for(chosen)] == ["request_accepted"]
    assert [n.type for n in notifications_for(other_1)] == ["request_rejected"]
    assert [n.type for n in notifications_for(other_2)] == ["request_rejected"]
    assert notifications_for(already_rejected) == []  # it was not auto-rejected now, so no new message
    assert db.session.get(Ride, ride.id).status == "open"


def test_only_driver_can_accept(ride_with_driver):
    ride, _ = ride_with_driver
    passenger = make_user()
    req = make_request(ride, passenger)
    db.session.commit()

    for intruder in (passenger, make_user()):
        with pytest.raises(BusinessRuleError, match="Only the driver can accept"):
            request_service.accept_request(req.id, intruder)
    assert statuses(req) == ["pending"]


@pytest.mark.parametrize("status", ["accepted", "rejected", "cancelled"])
def test_only_pending_request_can_be_accepted(ride_with_driver, status):
    ride, driver = ride_with_driver
    req = make_request(ride, make_user(), status=status)

    with pytest.raises(BusinessRuleError, match="Only a pending request can be accepted"):
        request_service.accept_request(req.id, driver)


@pytest.mark.parametrize("status", ["cancelled", "completed"])
def test_cannot_accept_on_closed_ride(app, status):
    driver = make_user()
    ride = make_ride(driver, status=status)
    req = make_request(ride, make_user())

    with pytest.raises(BusinessRuleError, match=f"This ride is {status}"):
        request_service.accept_request(req.id, driver)


def test_accept_missing_request(app):
    with pytest.raises(BusinessRuleError, match="Request not found."):
        request_service.accept_request(999, make_user())


def test_second_accept_through_service_fails_and_keeps_first_accepted(ride_with_driver):
    ride, driver = ride_with_driver
    first = make_request(ride, make_user())
    # A request that is still pending even though another was accepted (e.g. created before a race).
    db.session.commit()
    request_service.accept_request(first.id, driver)
    late = make_request(ride, make_user())
    db.session.commit()

    with pytest.raises(BusinessRuleError, match="This ride already has an accepted passenger."):
        request_service.accept_request(late.id, driver)
    assert statuses(first, late) == ["accepted", "pending"]


def test_database_guard_on_second_accept_becomes_business_rule_error(ride_with_driver, monkeypatch):
    """Skip the service's own pre-check so only the partial unique index can stop the second accept."""
    ride, driver = ride_with_driver
    first = make_request(ride, make_user(), status="accepted")  # inserted directly
    second = make_request(ride, make_user())
    third = make_request(ride, make_user())
    db.session.commit()
    monkeypatch.setattr(ride_service, "accepted_request", lambda ride: None)

    with pytest.raises(BusinessRuleError, match="This ride already has an accepted passenger."):
        request_service.accept_request(second.id, driver)

    monkeypatch.undo()
    assert statuses(first, second, third) == ["accepted", "pending", "pending"]
    assert db.session.query(Notification).count() == 0


def test_failed_accept_leaves_nothing_half_changed(ride_with_driver, monkeypatch):
    ride, driver = ride_with_driver
    chosen = make_request(ride, make_user())
    others = [make_request(ride, make_user()) for _ in range(3)]
    db.session.commit()

    calls = {"n": 0}
    real_create = notification_service.create_notification

    def fail_on_third_notification(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("mail server exploded")
        return real_create(*args, **kwargs)

    monkeypatch.setattr(notification_service, "create_notification", fail_on_third_notification)
    with pytest.raises(RuntimeError):
        request_service.accept_request(chosen.id, driver)
    monkeypatch.undo()

    assert calls["n"] == 3  # it really failed part-way through
    assert statuses(chosen, *others) == ["pending"] * 4
    assert db.session.query(Notification).count() == 0


# reject_request


def test_driver_rejects_pending_request_and_passenger_is_notified(ride_with_driver):
    ride, driver = ride_with_driver
    passenger = make_user()
    req = make_request(ride, passenger)

    request_service.reject_request(req.id, driver)

    assert statuses(req) == ["rejected"]
    assert [n.type for n in notifications_for(passenger)] == ["request_rejected"]


def test_only_driver_can_reject(ride_with_driver):
    ride, _ = ride_with_driver
    passenger = make_user()
    req = make_request(ride, passenger)

    with pytest.raises(BusinessRuleError, match="Only the driver can reject"):
        request_service.reject_request(req.id, passenger)
    assert statuses(req) == ["pending"]


@pytest.mark.parametrize("status", ["accepted", "rejected", "cancelled"])
def test_only_pending_request_can_be_rejected(ride_with_driver, status):
    ride, driver = ride_with_driver
    req = make_request(ride, make_user(), status=status)

    with pytest.raises(BusinessRuleError, match="Only a pending request can be rejected"):
        request_service.reject_request(req.id, driver)


# cancel_request


@pytest.mark.parametrize("status", ["pending", "accepted"])
def test_passenger_cancels_request_and_driver_is_notified(ride_with_driver, status):
    ride, driver = ride_with_driver
    passenger = make_user(name="Passenger Pat")
    req = make_request(ride, passenger, status=status)

    request_service.cancel_request(req.id, passenger)

    assert statuses(req) == ["cancelled"]
    [notification] = notifications_for(driver)
    assert notification.type == "request_cancelled"
    assert "Passenger Pat" in notification.text


def test_only_passenger_can_cancel(ride_with_driver):
    ride, driver = ride_with_driver
    req = make_request(ride, make_user())

    for intruder in (driver, make_user()):
        with pytest.raises(BusinessRuleError, match="Only the passenger who sent this request can cancel it"):
            request_service.cancel_request(req.id, intruder)
    assert statuses(req) == ["pending"]


@pytest.mark.parametrize("status", ["rejected", "cancelled"])
def test_cannot_cancel_rejected_or_cancelled_request(ride_with_driver, status):
    ride, _ = ride_with_driver
    passenger = make_user()
    req = make_request(ride, passenger, status=status)

    with pytest.raises(BusinessRuleError, match="Only a pending or accepted request can be cancelled"):
        request_service.cancel_request(req.id, passenger)


@pytest.mark.parametrize("ride_status", ["cancelled", "completed"])
def test_cannot_cancel_request_once_ride_is_closed(app, ride_status):
    passenger = make_user()
    req = make_request(make_ride(make_user(), status=ride_status), passenger, status="accepted")

    with pytest.raises(BusinessRuleError, match=f"This ride is {ride_status}"):
        request_service.cancel_request(req.id, passenger)


def test_cancelling_accepted_request_reopens_ride_for_new_passenger(ride_with_driver):
    ride, driver = ride_with_driver
    first, competitor, newcomer = make_user(), make_user(), make_user()
    first_req = make_request(ride, first)
    competitor_req = make_request(ride, competitor)
    db.session.commit()
    request_service.accept_request(first_req.id, driver)

    request_service.cancel_request(first_req.id, first)

    db.session.expire_all()
    assert db.session.get(Ride, ride.id).status == "open"
    # The competitor who was auto-rejected stays rejected (documented in docs/development-guide.md).
    assert statuses(competitor_req) == ["rejected"]
    # A new passenger can now request and be accepted.
    new_req = request_service.create_request(ride.id, newcomer)
    request_service.accept_request(new_req.id, driver)
    assert statuses(first_req, new_req) == ["cancelled", "accepted"]


# complete_ride now that requests exist


def test_complete_ride_succeeds_after_accept(ride_with_driver):
    ride, driver = ride_with_driver
    req = request_service.create_request(ride.id, make_user())
    request_service.accept_request(req.id, driver)

    start_trip(ride.id, driver)  # en route, arrived, started with the PIN
    assert ride_service.complete_ride(ride.id, driver).status == "completed"


def test_complete_ride_still_rejected_without_accepted_request(ride_with_driver):
    ride, driver = ride_with_driver
    request_service.create_request(ride.id, make_user())

    with pytest.raises(BusinessRuleError, match="once a passenger has been accepted"):
        ride_service.complete_ride(ride.id, driver)


def test_complete_ride_rejected_after_accepted_passenger_cancels(ride_with_driver):
    ride, driver = ride_with_driver
    passenger = make_user()
    req = request_service.create_request(ride.id, passenger)
    request_service.accept_request(req.id, driver)
    request_service.cancel_request(req.id, passenger)

    with pytest.raises(BusinessRuleError, match="once a passenger has been accepted"):
        ride_service.complete_ride(ride.id, driver)


# Ride cancellation still behaves the same with notification_service


def test_cancel_ride_notifies_accepted_passenger_via_helper(ride_with_driver):
    ride, driver = ride_with_driver
    passenger = make_user()
    req = request_service.create_request(ride.id, passenger)
    request_service.accept_request(req.id, driver)

    ride_service.cancel_ride(ride.id, driver)

    assert [n.type for n in notifications_for(passenger)] == ["request_accepted", "ride_cancelled"]


def test_create_notification_does_not_commit(app):
    user = make_user()
    db.session.commit()

    notification_service.create_notification(user.id, "test", "hello")
    db.session.rollback()

    assert db.session.query(Notification).count() == 0


# Listing


def test_list_requests_for_ride_is_driver_only(ride_with_driver):
    ride, driver = ride_with_driver
    req = make_request(ride, make_user())

    assert request_service.list_requests_for_ride(ride.id, driver) == [req]
    with pytest.raises(BusinessRuleError, match="Only the driver can see the requests"):
        request_service.list_requests_for_ride(ride.id, make_user())


def test_list_incoming_requests_pending_first_then_newest(app):
    driver = make_user()
    ride_a, ride_b = make_ride(driver), make_ride(driver)
    now = local_now()
    old_rejected = make_request(ride_a, make_user(), status="rejected")
    old_rejected.created_at = now - timedelta(hours=3)
    old_pending = make_request(ride_a, make_user())
    old_pending.created_at = now - timedelta(hours=2)
    new_pending = make_request(ride_b, make_user())
    new_pending.created_at = now - timedelta(hours=1)
    new_accepted = make_request(ride_b, make_user(), status="accepted")
    new_accepted.created_at = now
    make_request(make_ride(make_user()), make_user())  # someone else's ride
    db.session.commit()

    assert request_service.list_incoming_requests(driver) == [new_pending, old_pending, new_accepted, old_rejected]


def test_list_my_requests_newest_first(app):
    passenger = make_user()
    older = make_request(make_ride(make_user()), passenger)
    older.created_at = local_now() - timedelta(days=1)
    newer = make_request(make_ride(make_user()), passenger)
    make_request(make_ride(make_user()), make_user())
    db.session.commit()

    assert request_service.list_my_requests(passenger) == [newer, older]


# ---- Maps: private pickup and drop-off ------------------------------------------------------------


def test_create_request_stores_pickup_and_dropoff_rounded(app):
    # A ride with map points (Sheikh Zayed -> 6th of October); the request's points are on the way.
    ride = make_ride(make_user(), origin_lat=30.02562, origin_lng=30.98684, destination_lat=29.97245,
                     destination_lng=30.94481)
    db.session.commit()

    req = request_service.create_request(
        ride.id, make_user(),
        pickup_text=" Arkan Plaza gate ", pickup_lat="30.0225312", pickup_lng="30.9787654",
        dropoff_text="Badya gate 2", dropoff_lat=29.98, dropoff_lng=30.94,
    )

    assert (req.pickup_text, req.pickup_lat, req.pickup_lng) == ("Arkan Plaza gate", 30.02253, 30.97877)
    assert (req.dropoff_text, req.dropoff_lat, req.dropoff_lng) == ("Badya gate 2", 29.98, 30.94)


def test_create_request_with_text_only_points(ride_with_driver):
    ride, _ = ride_with_driver

    req = request_service.create_request(ride.id, make_user(), pickup_text="Mall entrance")

    assert (req.pickup_text, req.pickup_lat, req.dropoff_text) == ("Mall entrance", None, None)


@pytest.mark.parametrize("points", [
    {"pickup_text": "Gate", "pickup_lat": 30.0},                              # half-given
    {"dropoff_text": "Gate", "dropoff_lng": 31.0},
    {"pickup_text": "Gate", "pickup_lat": 91, "pickup_lng": 31},              # out of range
    {"dropoff_text": "Gate", "dropoff_lat": 30, "dropoff_lng": "east"},
    {"pickup_lat": 30, "pickup_lng": 31},                                     # coordinates without text
])
def test_create_request_rejects_invalid_or_half_given_points(ride_with_driver, points):
    ride, _ = ride_with_driver

    with pytest.raises(BusinessRuleError):
        request_service.create_request(ride.id, make_user(), **points)
    assert db.session.query(RideRequest).count() == 0


def test_create_request_without_points_still_works(ride_with_driver):
    ride, _ = ride_with_driver

    req = request_service.create_request(ride.id, make_user())

    assert req.pickup_text is req.pickup_lat is req.dropoff_text is req.dropoff_lat is None


def test_private_points_visible_only_to_driver_and_that_passenger(ride_with_driver):
    ride, driver = ride_with_driver
    passenger = make_user()
    req = request_service.create_request(ride.id, passenger, pickup_text="Secret gate", pickup_lat=30, pickup_lng=31)

    assert request_service.private_points(req, driver)["pickup"]["label"] == "Secret gate"
    assert request_service.private_points(req, passenger)["pickup"]["label"] == "Secret gate"
    assert request_service.private_points(req, make_user()) is None
    assert request_service.private_points(req, None) is None
    assert request_service.request_map_data(req, make_user()) is None
    assert request_service.request_map_data(req, driver)["points"][-1]["kind"] == "pickup"


def test_ride_public_map_data_never_contains_passenger_points(ride_with_driver):
    ride, _ = ride_with_driver
    ride.origin_lat, ride.origin_lng = 30.0, 31.0
    request_service.create_request(ride.id, make_user(), pickup_text="Secret gate", pickup_lat=30.1, pickup_lng=31.1)

    data = ride_service.map_data(ride)

    assert [p["kind"] for p in data["points"]] == ["origin"]
    assert "Secret gate" not in str(data)
