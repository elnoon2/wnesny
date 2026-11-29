from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Notification, Ride, RideRequest
from app.models.base import local_now
from app.services import profile_service, ride_service
from tests.factories import start_trip, make_request, make_ride, make_user


def tomorrow() -> datetime:
    return local_now() + timedelta(days=1)


# Supported map points (matching needs both): Sheikh Zayed -> 6th of October.
POINTS = {"origin_lat": 30.02562, "origin_lng": 30.98684, "dest_lat": 29.97245, "dest_lng": 30.94481}


def create(driver, origin, destination, when, notes=None, **kw):
    return ride_service.create_ride(driver, origin, destination, when, notes, **{**POINTS, **kw})


@pytest.fixture
def no_routing(monkeypatch):
    """The routing service is down: the ride is still created, without a drawn route (no network in tests)."""
    from app.services import geo_service as geo

    def unavailable(*coords):
        raise BusinessRuleError(geo.UNAVAILABLE_MESSAGE)

    monkeypatch.setattr(geo, "get_route", unavailable)


# create_ride


def test_create_ride_saves_open_ride_with_stripped_fields(app, no_routing):
    driver = make_user()
    when = tomorrow()

    ride = create(driver, "  Sheikh Zayed ", " Badya University  ", when, "  Leaving from the mall gate ")

    assert ride.id is not None
    assert (ride.origin, ride.destination) == ("Sheikh Zayed", "Badya University")
    assert ride.departure_time == when
    assert ride.notes == "Leaving from the mall gate"
    assert ride.status == "open"
    assert ride.driver == driver


def test_create_ride_accepts_datetime_local_string(app, no_routing):
    when = tomorrow().replace(second=0)

    ride = create(make_user(), "A", "B", when.strftime("%Y-%m-%dT%H:%M"))

    assert ride.departure_time == when


def test_create_ride_stores_empty_notes_as_none(app, no_routing):
    assert create(make_user(), "A", "B", tomorrow(), "   ").notes is None


@pytest.mark.parametrize("when", [lambda: local_now() - timedelta(minutes=1), lambda: local_now() - timedelta(days=3)])
def test_create_ride_rejects_past_departure_time(app, when):
    with pytest.raises(BusinessRuleError, match="must be in the future"):
        ride_service.create_ride(make_user(), "A", "B", when())


@pytest.mark.parametrize("value", ["", "tomorrow", "2026-13-45T10:00", None])
def test_create_ride_rejects_invalid_departure_time(app, value):
    with pytest.raises(BusinessRuleError, match="valid departure date and time"):
        ride_service.create_ride(make_user(), "A", "B", value)


@pytest.mark.parametrize(("origin", "destination", "message"), [
    ("", "Badya University", "Origin is required"),
    ("   ", "Badya University", "Origin is required"),
    ("Sheikh Zayed", "", "Destination is required"),
    ("x" * 256, "Badya University", "Origin must be at most 255"),
])
def test_create_ride_rejects_missing_or_long_addresses(app, origin, destination, message):
    with pytest.raises(BusinessRuleError, match=message):
        ride_service.create_ride(make_user(), origin, destination, tomorrow())


@pytest.mark.parametrize("destination", ["Sheikh Zayed", "sheikh zayed", "  SHEIKH ZAYED  "])
def test_create_ride_rejects_identical_origin_and_destination(app, destination):
    with pytest.raises(BusinessRuleError, match="must be different"):
        ride_service.create_ride(make_user(), "Sheikh Zayed", destination, tomorrow())


def test_create_ride_rejects_long_notes(app):
    with pytest.raises(BusinessRuleError, match="Notes must be at most 500"):
        ride_service.create_ride(make_user(), "A", "B", tomorrow(), "x" * 501)


def test_rejected_create_saves_nothing(app):
    with pytest.raises(BusinessRuleError):
        ride_service.create_ride(make_user(), "A", "a", tomorrow())

    assert db.session.query(Ride).count() == 0


# search_rides


def test_search_returns_only_open_future_rides(app):
    driver = make_user()
    open_future = make_ride(driver)
    make_ride(driver, departure_time=local_now() - timedelta(hours=1))
    make_ride(driver, status="cancelled")
    make_ride(driver, status="completed")

    assert ride_service.search_rides() == [open_future]


def test_search_orders_by_departure_time_ascending(app):
    driver = make_user()
    later = make_ride(driver, departure_time=local_now() + timedelta(days=3))
    sooner = make_ride(driver, departure_time=local_now() + timedelta(hours=2))

    assert ride_service.search_rides() == [sooner, later]


def test_search_is_limited_to_50_results(app):
    driver = make_user()
    for hours in range(1, 56):
        make_ride(driver, departure_time=local_now() + timedelta(hours=hours))

    assert len(ride_service.search_rides()) == 50


def test_search_filters_origin_and_destination_case_insensitive_contains(app):
    driver = make_user()
    zayed_badya = make_ride(driver, origin="Sheikh Zayed, Arkan Plaza", destination="Badya University")
    make_ride(driver, origin="Maadi", destination="Badya University")
    make_ride(driver, origin="Sheikh Zayed", destination="Cairo Airport")

    assert ride_service.search_rides(origin="zayed", destination="BADYA") == [zayed_badya]
    assert len(ride_service.search_rides(origin="  ZAYED ")) == 2
    assert len(ride_service.search_rides(destination="badya")) == 2


def test_search_treats_like_wildcards_literally(app):
    driver = make_user()
    make_ride(driver, origin="Sheikh Zayed")

    assert ride_service.search_rides(origin="%") == []
    assert ride_service.search_rides(origin="_") == []


def test_search_filters_by_day(app):
    driver = make_user()
    day = (local_now() + timedelta(days=5)).date()
    early = make_ride(driver, departure_time=datetime.combine(day, datetime.min.time()))
    late = make_ride(driver, departure_time=datetime.combine(day, datetime.max.time()).replace(microsecond=0))
    make_ride(driver, departure_time=datetime.combine(day + timedelta(days=1), datetime.min.time()))
    make_ride(driver, departure_time=datetime.combine(day - timedelta(days=1), datetime.max.time()))

    assert ride_service.search_rides(date=day) == [early, late]
    assert ride_service.search_rides(date=day.isoformat()) == [early, late]


def test_search_rejects_invalid_date(app):
    with pytest.raises(BusinessRuleError, match="valid date"):
        ride_service.search_rides(date="21/11/2026")


def test_search_excludes_given_driver(app):
    me, other = make_user(), make_user()
    make_ride(me)
    theirs = make_ride(other)

    assert ride_service.search_rides(exclude_driver=me) == [theirs]


# get_ride / list_driver_rides


def test_get_ride_raises_for_missing_ride(app):
    with pytest.raises(BusinessRuleError, match="Ride not found."):
        ride_service.get_ride(12345)


def test_list_driver_rides_includes_all_statuses_newest_first(app):
    driver, other = make_user(), make_user()
    first = make_ride(driver, created_at=local_now() - timedelta(days=2), status="completed")
    second = make_ride(driver, created_at=local_now() - timedelta(days=1), status="cancelled")
    third = make_ride(driver, created_at=local_now())
    make_ride(other)

    assert ride_service.list_driver_rides(driver) == [third, second, first]


# cancel_ride


def test_cancel_keeps_ride_cancels_pending_requests_and_notifies_accepted_passenger(app):
    driver = make_user()
    ride = make_ride(driver)
    accepted_passenger = make_user()
    accepted = make_request(ride, accepted_passenger, status="accepted")
    pending_1 = make_request(ride, make_user())
    pending_2 = make_request(ride, make_user())
    rejected = make_request(ride, make_user(), status="rejected")
    db.session.commit()

    ride_service.cancel_ride(ride.id, driver)

    db.session.expire_all()
    kept = db.session.get(Ride, ride.id)
    assert kept is not None
    assert kept.status == "cancelled"
    assert kept.cancelled_at is not None
    assert db.session.query(RideRequest).count() == 4
    assert pending_1.status == pending_2.status == "cancelled"
    assert accepted.status == "accepted"
    assert rejected.status == "rejected"

    notifications = db.session.scalars(select(Notification)).all()
    assert len(notifications) == 1
    assert notifications[0].user_id == accepted_passenger.id
    assert notifications[0].type == "ride_cancelled"
    assert "Sheikh Zayed" in notifications[0].text and "cancelled" in notifications[0].text
    assert notifications[0].is_read is False


def test_cancel_without_accepted_passenger_creates_no_notification(app):
    driver = make_user()
    ride = make_ride(driver)
    make_request(ride, make_user())

    ride_service.cancel_ride(ride.id, driver)

    assert db.session.query(Notification).count() == 0


def test_only_driver_can_cancel(app):
    ride = make_ride(make_user())
    db.session.commit()

    with pytest.raises(BusinessRuleError, match="Only the driver can cancel"):
        ride_service.cancel_ride(ride.id, make_user())
    assert ride.status == "open"


@pytest.mark.parametrize("status", ["cancelled", "completed"])
def test_cancel_rejects_ride_that_is_not_open(app, status):
    driver = make_user()
    ride = make_ride(driver, status=status)

    with pytest.raises(BusinessRuleError, match="Only an open ride can be cancelled"):
        ride_service.cancel_ride(ride.id, driver)


def test_cannot_cancel_twice(app):
    driver = make_user()
    ride = make_ride(driver)
    ride_service.cancel_ride(ride.id, driver)

    with pytest.raises(BusinessRuleError, match="This ride is cancelled"):
        ride_service.cancel_ride(ride.id, driver)


def test_cancel_missing_ride(app):
    with pytest.raises(BusinessRuleError, match="Ride not found."):
        ride_service.cancel_ride(999, make_user())


def test_cancel_is_all_or_nothing(app, monkeypatch):
    driver = make_user()
    ride = make_ride(driver)
    pending = make_request(ride, make_user())
    make_request(ride, make_user(), status="accepted")
    db.session.commit()

    def broken_commit():
        raise RuntimeError("database went away")

    monkeypatch.setattr(db.session, "commit", broken_commit)
    with pytest.raises(RuntimeError):
        ride_service.cancel_ride(ride.id, driver)
    monkeypatch.undo()

    db.session.expire_all()
    assert db.session.get(Ride, ride.id).status == "open"
    assert db.session.get(RideRequest, pending.id).status == "pending"
    assert db.session.query(Notification).count() == 0


# complete_ride


def test_complete_ride_with_accepted_passenger(app):
    driver = make_user()
    ride = make_ride(driver)
    make_request(ride, make_user(), status="accepted")

    start_trip(ride.id, driver)  # en route, arrived, started with the PIN
    assert ride_service.complete_ride(ride.id, driver).status == "completed"


def test_complete_rejected_without_accepted_request(app):
    driver = make_user()
    ride = make_ride(driver)
    make_request(ride, make_user(), status="pending")
    make_request(ride, make_user(), status="rejected")

    with pytest.raises(BusinessRuleError, match="once a passenger has been accepted"):
        ride_service.complete_ride(ride.id, driver)
    assert ride.status == "open"


def test_only_driver_can_complete(app):
    ride = make_ride(make_user())
    passenger = make_user()
    make_request(ride, passenger, status="accepted")

    with pytest.raises(BusinessRuleError, match="Only the driver can complete"):
        ride_service.complete_ride(ride.id, passenger)


@pytest.mark.parametrize("status", ["cancelled", "completed"])
def test_complete_rejects_ride_that_is_not_open(app, status):
    driver = make_user()
    ride = make_ride(driver, status=status)
    make_request(ride, make_user(), status="accepted")

    with pytest.raises(BusinessRuleError, match="Only an open ride can be completed"):
        ride_service.complete_ride(ride.id, driver)


def test_completed_ride_cannot_be_cancelled(app):
    driver = make_user()
    ride = make_ride(driver)
    make_request(ride, make_user(), status="accepted")
    start_trip(ride.id, driver)  # en route, arrived, started with the PIN
    ride_service.complete_ride(ride.id, driver)

    with pytest.raises(BusinessRuleError, match="This ride is completed"):
        ride_service.cancel_ride(ride.id, driver)


# can_view_education


@pytest.mark.parametrize(("visibility", "stranger", "anonymous"), [
    ("public", True, True),
    ("matches", False, False),
    ("private", False, False),
])
def test_education_visibility_for_strangers(app, visibility, stranger, anonymous):
    owner = make_user(education_visibility=visibility)

    assert profile_service.can_view_education(owner, make_user()) is stranger
    assert profile_service.can_view_education(owner, None) is anonymous
    assert profile_service.can_view_education(owner, owner) is True


@pytest.mark.parametrize("owner_is_driver", [True, False])
def test_matches_visibility_allows_users_sharing_an_accepted_ride(app, owner_is_driver):
    owner, other = make_user(education_visibility="matches"), make_user()
    driver, passenger = (owner, other) if owner_is_driver else (other, owner)
    make_request(make_ride(driver), passenger, status="accepted")

    assert profile_service.can_view_education(owner, other) is True


def test_matches_visibility_ignores_pending_requests(app):
    owner, other = make_user(education_visibility="matches"), make_user()
    make_request(make_ride(owner), other, status="pending")

    assert profile_service.can_view_education(owner, other) is False


def test_private_visibility_hides_even_from_accepted_passenger(app):
    owner, other = make_user(education_visibility="private"), make_user()
    make_request(make_ride(owner), other, status="accepted")

    assert profile_service.can_view_education(owner, other) is False


# ---- Maps: coordinates and routes ----------------------------------------------------------------

from app.services import geo_service  # noqa: E402

FAKE_ROUTE = {"points": [[30.02253, 30.97877], [30.0, 30.95], [29.98, 30.94]], "distance_m": 24123, "duration_s": 2102}


def test_create_ride_with_both_points_stores_route_distance_and_duration(app, monkeypatch):
    calls = []

    def fake_get_route(*coords):
        calls.append(coords)
        assert db.session.query(Ride).count() == 0  # routing happens BEFORE anything is written
        return FAKE_ROUTE

    monkeypatch.setattr(geo_service, "get_route", fake_get_route)

    ride = ride_service.create_ride(make_user(), "Arkan Plaza", "Badya University", tomorrow(),
                                    origin_lat="30.0225312", origin_lng="30.9787654", dest_lat=29.98, dest_lng=30.94)

    assert calls == [(30.02253, 30.97877, 29.98, 30.94)]
    assert (ride.origin_lat, ride.origin_lng, ride.destination_lat, ride.destination_lng) == (30.02253, 30.97877, 29.98, 30.94)
    assert ride_service.route_points(ride) == FAKE_ROUTE["points"]
    assert (ride.distance_m, ride.duration_s) == (24123, 2102)


def test_create_ride_when_routing_fails_still_creates_ride_without_route(app, monkeypatch):
    def unavailable(*coords):
        raise BusinessRuleError(geo_service.UNAVAILABLE_MESSAGE)

    monkeypatch.setattr(geo_service, "get_route", unavailable)

    ride = ride_service.create_ride(make_user(), "Arkan Plaza", "Badya University", tomorrow(),
                                    **POINTS)

    assert ride.id is not None
    assert (ride.origin_lat, ride.destination_lat) == (POINTS["origin_lat"], POINTS["dest_lat"])
    assert ride.route_geometry is None and ride.distance_m is None and ride.duration_s is None


def test_create_ride_without_coordinates_is_refused(app, monkeypatch):
    monkeypatch.setattr(geo_service, "get_route", lambda *a: pytest.fail("routing must not be called"))

    with pytest.raises(BusinessRuleError, match="choose the start and the destination on the map"):
        ride_service.create_ride(make_user(), "Arkan Plaza", "Badya University", tomorrow())
    assert db.session.query(Ride).count() == 0


def test_create_ride_with_only_origin_point_is_refused(app, monkeypatch):
    monkeypatch.setattr(geo_service, "get_route", lambda *a: pytest.fail("routing needs both points"))

    with pytest.raises(BusinessRuleError, match="matching needs both points"):
        ride_service.create_ride(make_user(), "Arkan Plaza", "Badya University", tomorrow(),
                                 origin_lat=POINTS["origin_lat"], origin_lng=POINTS["origin_lng"])


def test_create_ride_outside_the_supported_area_is_refused(app, monkeypatch):
    monkeypatch.setattr(geo_service, "get_route", lambda *a: pytest.fail("routing must not be called"))

    with pytest.raises(BusinessRuleError, match="supported point"):
        create(make_user(), "Far Away", "Badya University", tomorrow(), origin_lat=30.5, origin_lng=31.5)
    assert db.session.query(Ride).count() == 0


@pytest.mark.parametrize("coords", [
    {"origin_lat": 30.02},                                   # one coordinate alone
    {"dest_lng": 30.94},
    {"origin_lat": 95, "origin_lng": 30},                   # out of range
    {"dest_lat": 30, "dest_lng": -200},
])
def test_create_ride_rejects_invalid_coordinates_and_saves_nothing(app, monkeypatch, coords):
    monkeypatch.setattr(geo_service, "get_route", lambda *a: FAKE_ROUTE)

    with pytest.raises(BusinessRuleError):
        ride_service.create_ride(make_user(), "Arkan Plaza", "Badya University", tomorrow(), **coords)
    assert db.session.query(Ride).count() == 0


def test_route_points_ignores_corrupt_geometry(app):
    ride = make_ride(make_user(), route_geometry="not json")

    assert ride_service.route_points(ride) is None
