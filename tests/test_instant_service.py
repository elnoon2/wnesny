"""Instant "Ride now" mode, through the services. Fake clock, no network, nothing sleeps."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Interest, Notification, Ride, RideRequest
from app.models.base import set_clock
from app.services import (
    chat_service,
    geo_service,
    instant_service,
    request_service,
    review_service,
    ride_service,
    safety_service,
)
from app.services.instant_service import InstantRequestNotFound
from app.services.ai_matching import SearchQuery as MatchQuery
from tests.factories import start_trip, make_request, make_ride, make_user

START = datetime(2030, 3, 1, 8, 0, 0)
# Supported map points (app/ai/data/travel_points_v2.json). Drivers start in Downtown and drive east to Nasr City;
# the passenger's trip goes east between them (Downtown east -> Nasr City west).
DRIVER_AT, DRIVER_DEST = (30.04439, 31.23575), (30.07327, 31.34587)
PICKUP = ("Downtown gate", 30.05314, 31.2544)
DROPOFF = ("Nasr City gate", 30.06355, 31.3219)
FAR_AT, FAR_DEST = (30.01917, 31.50374), (30.01888, 31.51202)   # New Cairo: well over 15 minutes from the pickup
WEST_AT, WEST_DEST = (30.06394, 31.28989), (30.04258, 31.22407)  # Abbassia -> Zamalek: the other way


class FakeNow:
    def __init__(self, start):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


@pytest.fixture(autouse=True)
def now(app):
    fake = FakeNow(START)
    set_clock(fake)
    yield fake
    set_clock(None)


@pytest.fixture(autouse=True)
def straight_routes(monkeypatch):
    """Routing returns a straight line from the start to the destination (no network)."""
    calls = []

    def fake_route(o_lat, o_lng, d_lat, d_lng):
        calls.append((o_lat, o_lng, d_lat, d_lng))
        points = [[o_lat, o_lng + (d_lng - o_lng) * k / 4] if o_lat == d_lat else
                  [o_lat + (d_lat - o_lat) * k / 4, o_lng + (d_lng - o_lng) * k / 4] for k in range(5)]
        return {"points": points, "distance_m": 10000, "duration_s": 900}

    monkeypatch.setattr(geo_service, "get_route", fake_route)
    return calls


def online(driver, at=DRIVER_AT, dest=DRIVER_DEST, dest_text="Nasr City"):
    return instant_service.go_online(driver, dest_text, dest[0], dest[1], at[0], at[1])


def ride_now(passenger, pickup=PICKUP, dropoff=DROPOFF):
    return instant_service.request_now(passenger, pickup[0], pickup[1], pickup[2], dropoff[0], dropoff[1], dropoff[2])


def reload(obj):
    db.session.expire_all()
    return db.session.get(type(obj), obj.id)


# ---- go_online -----------------------------------------------------------------------------------


def test_go_online_creates_instant_ride_with_route(app, straight_routes):
    driver = make_user()

    ride = online(driver)

    assert (ride.mode, ride.status, ride.origin, ride.destination) == ("instant", "open", "Current location", "Nasr City")
    assert (ride.current_lat, ride.current_lng, ride.location_updated_at) == (*DRIVER_AT, START)
    assert ride.departure_time == START
    assert ride_service.route_points(ride)[0] == list(DRIVER_AT) and ride.distance_m == 10000
    assert straight_routes == [(*DRIVER_AT, *DRIVER_DEST)]


@pytest.mark.parametrize(("args", "message"), [
    (("Smart Village", None, None, 30.0, 31.0), "choose your destination on the map"),
    (("Smart Village", 30.0, 31.12, None, None), "current location is needed"),
    (("Smart Village", 30.0, None, 30.0, 31.0), "both latitude and longitude"),
    (("Smart Village", 30.0, 31.12, 30.0, None), "both latitude and longitude"),
    (("Smart Village", 95.0, 31.12, 30.0, 31.0), "latitude must be"),
    (("Smart Village", 30.0, 31.12, 30.0, 999), "longitude must be"),
    (("", 30.0, 31.12, 30.0, 31.0), "Destination"),
])
def test_go_online_requires_valid_destination_and_current_coordinates(app, args, message):
    with pytest.raises(BusinessRuleError, match=message):
        instant_service.go_online(make_user(), *args)
    assert db.session.query(Ride).count() == 0


def test_go_online_rejects_identical_origin_and_destination(app):
    driver = make_user()
    with pytest.raises(BusinessRuleError, match="must be different"):
        instant_service.go_online(driver, "Smart Village", 30.0, 31.0, 30.0, 31.0)
    with pytest.raises(BusinessRuleError, match="must be different"):
        instant_service.go_online(driver, "Mall", 30.0, 31.12, 30.0, 31.0, origin_text="mall")


def test_go_online_rejects_a_second_open_instant_ride(app):
    driver = make_user()
    online(driver)

    with pytest.raises(BusinessRuleError, match="already online"):
        online(driver)
    assert db.session.query(Ride).count() == 1


def test_go_online_still_works_when_routing_fails(app, monkeypatch):
    def down(*args):
        raise BusinessRuleError(geo_service.UNAVAILABLE_MESSAGE)

    monkeypatch.setattr(geo_service, "get_route", down)

    ride = online(make_user())

    assert ride.mode == "instant" and ride.route_geometry is None


def test_scheduled_rules_unchanged_for_scheduled_rides(app):
    with pytest.raises(BusinessRuleError, match="in the future"):
        ride_service.create_ride(make_user(), "A", "B", START - timedelta(minutes=1))


# ---- update_location / go_offline ----------------------------------------------------------------


def test_update_location_only_while_online(app):
    driver = make_user()
    with pytest.raises(BusinessRuleError, match="You are not online."):
        instant_service.update_location(driver, 30.0, 31.0)


def test_update_location_validates_and_updates_timestamp(app, now):
    driver = make_user()
    ride = online(driver)
    now.advance(20)

    instant_service.update_location(driver, "30.0123456", "31.0234567")

    ride = reload(ride)
    assert (ride.current_lat, ride.current_lng) == (30.01235, 31.02346)
    assert ride.location_updated_at == START + timedelta(seconds=20)
    for lat, lng in ((95, 31), (30, None), ("x", "y")):
        with pytest.raises(BusinessRuleError):
            instant_service.update_location(driver, lat, lng)


def test_go_offline_cancels_ride_and_pending_requests(app):
    driver, passenger = make_user(), make_user()
    ride = online(driver)
    request = ride_now(passenger)

    instant_service.go_offline(driver)

    assert reload(ride).status == "cancelled"
    assert reload(request).status == "cancelled"
    with pytest.raises(BusinessRuleError, match="You are not online."):
        instant_service.go_offline(driver)


def test_go_offline_notifies_accepted_passenger(app):
    driver, passenger = make_user(), make_user()
    online(driver)
    request = ride_now(passenger)
    request_service.accept_request(request.id, driver)

    instant_service.go_offline(driver)

    types = [n.type for n in db.session.scalars(select(Notification).where(Notification.user_id == passenger.id))]
    assert "ride_cancelled" in types


# ---- find_candidates -----------------------------------------------------------------------------


def candidates(passenger):
    return instant_service.find_candidates(passenger, PICKUP[1:], DROPOFF[1:])


def test_find_candidates_excludes_stale_locations(app, now):
    driver, passenger = make_user(), make_user()
    online(driver)
    now.advance(61)

    assert candidates(passenger) == []


def test_find_candidates_excludes_drivers_beyond_radius(app):
    near, far, passenger = make_user(), make_user(), make_user()
    near_ride = online(near)
    online(far, at=FAR_AT, dest=FAR_DEST)

    assert candidates(passenger) == [near_ride]


def test_find_candidates_excludes_full_own_blocked_and_already_requested(app):
    passenger = make_user()
    full_driver, blocked_driver, blocker_driver, tried_driver, ok_driver = (make_user() for _ in range(5))
    full_ride = online(full_driver)
    make_request(full_ride, make_user(), status="accepted")
    online(blocked_driver)
    safety_service.block_user(passenger, blocked_driver.id)        # passenger blocked the driver
    online(blocker_driver)
    safety_service.block_user(blocker_driver, passenger.id)        # the driver blocked the passenger
    tried_ride = online(tried_driver)
    make_request(tried_ride, passenger, status="rejected")
    ok_ride = online(ok_driver)
    online(passenger)                                              # the passenger's own instant ride
    db.session.commit()

    assert candidates(passenger) == [ok_ride]


def test_find_candidates_excludes_wrong_direction(app):
    eastbound, westbound, passenger = make_user(), make_user(), make_user()
    east = online(eastbound)
    online(westbound, at=WEST_AT, dest=WEST_DEST)                  # close by but driving the other way

    assert candidates(passenger) == [east]


def test_find_candidates_ranks_by_matching_score(app):
    music = Interest(name="Music")
    db.session.add(music)
    passenger = make_user(conversation_preference="quiet")
    passenger.interests = [music]
    stranger = make_user(conversation_preference="talkative")
    friend = make_user(conversation_preference="quiet")
    friend.interests = [music]
    db.session.commit()
    stranger_ride = online(stranger)
    friend_ride = online(friend)

    assert candidates(passenger) == [friend_ride, stranger_ride]


def test_scheduled_search_and_find_a_ride_never_show_instant_rides(app, client_for):
    driver, viewer = make_user(), make_user()
    online(driver)
    scheduled = make_ride(make_user(), origin="Scheduled Origin", departure_time=START + timedelta(days=1))
    db.session.commit()

    # The mode filter itself: even an instant ride whose departure time lies in the future is excluded
    # (a normal instant ride is already hidden by "departure in the future", so test the mode on its own too).
    make_ride(make_user(), origin="Future Instant", mode="instant", departure_time=START + timedelta(hours=1))
    db.session.commit()

    assert ride_service.search_rides() == [scheduled]
    assert [r["ride"] for r in ride_service.find_matching_rides(viewer, MatchQuery())] == [scheduled]
    page = client_for(viewer).get("/rides").get_data(as_text=True)
    assert "Scheduled Origin" in page and "Smart Village" not in page and "Future Instant" not in page


# ---- request_now ---------------------------------------------------------------------------------


def test_request_now_creates_pending_instant_request_and_notifies_driver(app):
    driver, passenger = make_user(), make_user(name="Passenger Pat")
    ride = online(driver)

    request = ride_now(passenger)

    assert (request.ride_id, request.status, request.is_instant) == (ride.id, "pending", True)
    assert request.offer_expires_at == START + timedelta(seconds=30)
    assert (request.pickup_text, request.pickup_lat, request.dropoff_lng) == ("Downtown gate", PICKUP[1], DROPOFF[2])
    [notification] = db.session.scalars(select(Notification).where(Notification.user_id == driver.id)).all()
    assert notification.type == "instant_request" and notification.link == "/instant/drive"
    assert "Passenger Pat" in notification.text


def test_request_now_with_no_drivers_gives_friendly_error(app):
    with pytest.raises(BusinessRuleError, match="No drivers are available near you right now."):
        ride_now(make_user())


@pytest.mark.parametrize(("pickup", "dropoff"), [
    (("Gate", None, None), DROPOFF),
    (PICKUP, ("Gate", None, None)),
    (("Gate", 30.0, None), DROPOFF),
])
def test_request_now_requires_pickup_and_dropoff(app, pickup, dropoff):
    online(make_user())

    with pytest.raises(BusinessRuleError):
        ride_now(make_user(), pickup, dropoff)
    assert db.session.query(RideRequest).count() == 0


def test_second_active_instant_request_is_rejected(app):
    online(make_user())
    online(make_user())
    passenger = make_user()
    ride_now(passenger)

    with pytest.raises(BusinessRuleError, match="already have an active Ride now request"):
        ride_now(passenger)


# ---- advance_dispatch ----------------------------------------------------------------------------


@pytest.fixture
def two_drivers(app):
    """A preferred driver (shares the passenger's interest) and a second one."""
    shared = [Interest(name=n) for n in ("Music", "Travel", "Reading")]
    db.session.add_all(shared)
    passenger = make_user(conversation_preference="quiet")
    first = make_user(name="First Driver", conversation_preference="quiet")
    second = make_user(name="Second Driver", conversation_preference="talkative")
    passenger.interests = shared
    first.interests = shared            # three shared interests and the same conversation style: the better match
    db.session.commit()
    return passenger, online(first), online(second)


def test_expired_offer_moves_to_next_driver(two_drivers, now):
    passenger, first_ride, second_ride = two_drivers
    offer = ride_now(passenger)
    assert offer.ride_id == first_ride.id
    now.advance(31)

    current = instant_service.advance_dispatch(offer.id, passenger)

    assert current.ride_id == second_ride.id and current.status == "pending"
    assert current.offer_expires_at == START + timedelta(seconds=61)
    assert reload(offer).status == "cancelled"


def test_rejected_offer_moves_on(two_drivers):
    passenger, first_ride, second_ride = two_drivers
    offer = ride_now(passenger)
    request_service.reject_request(offer.id, first_ride.driver)

    current = instant_service.advance_dispatch(offer.id, passenger)

    assert current.ride_id == second_ride.id


def test_driver_going_offline_moves_on(two_drivers):
    passenger, first_ride, second_ride = two_drivers
    offer = ride_now(passenger)
    instant_service.go_offline(first_ride.driver)

    assert instant_service.advance_dispatch(offer.id, passenger).ride_id == second_ride.id


def test_passenger_cancel_never_resumes(two_drivers):
    passenger, first_ride, _ = two_drivers
    offer = ride_now(passenger)
    instant_service.cancel_instant(offer.id, passenger)
    instant_service.go_offline(first_ride.driver)  # even if the driver goes offline afterwards

    current = instant_service.advance_dispatch(offer.id, passenger)

    assert current.id == offer.id
    assert instant_service.get_instant_status(offer.id, passenger)["state"] == "cancelled"


def test_dispatch_is_idempotent(two_drivers, now):
    passenger, _, second_ride = two_drivers
    offer = ride_now(passenger)
    now.advance(31)

    first = instant_service.advance_dispatch(offer.id, passenger)
    again = instant_service.advance_dispatch(offer.id, passenger)
    newest = instant_service.advance_dispatch(first.id, passenger)

    assert first.id == again.id == newest.id
    assert db.session.query(RideRequest).filter_by(passenger_id=passenger.id).count() == 2


def test_dispatch_stops_at_attempt_limit(app, now):
    app.config["INSTANT_MAX_ATTEMPTS"] = 2
    passenger = make_user()
    for _ in range(3):
        online(make_user())
    offer = ride_now(passenger)
    now.advance(31)
    second = instant_service.advance_dispatch(offer.id, passenger)
    now.advance(31)

    last = instant_service.advance_dispatch(second.id, passenger)

    assert last.id == second.id  # no third offer
    assert db.session.query(RideRequest).filter_by(passenger_id=passenger.id).count() == 2
    assert instant_service.get_instant_status(offer.id, passenger)["state"] == "no_driver"


def test_dispatch_with_no_candidates_left_reports_no_driver(app, now):
    passenger = make_user()
    online(make_user())
    offer = ride_now(passenger)
    now.advance(31)

    status = instant_service.get_instant_status(offer.id, passenger)

    assert status["state"] == "no_driver" and status["seconds_left"] == 0
    assert reload(offer).status == "pending"  # kept as an expired offer; it can no longer be accepted


def test_dispatch_never_offers_the_same_driver_twice(app, now):
    passenger, driver = make_user(), make_user()
    online(driver)
    offer = ride_now(passenger)
    now.advance(31)
    instant_service.go_offline(driver)
    online(driver)  # back online with a NEW instant ride

    current = instant_service.advance_dispatch(offer.id, passenger)

    assert current.id == offer.id  # the same driver is not offered again in this search
    assert db.session.query(RideRequest).filter_by(passenger_id=passenger.id).count() == 1


# ---- accept / reject -----------------------------------------------------------------------------


def test_accepting_an_expired_offer_fails(app, now):
    driver, passenger = make_user(), make_user()
    online(driver)
    offer = ride_now(passenger)
    now.advance(30)

    with pytest.raises(BusinessRuleError, match="This offer has expired."):
        request_service.accept_request(offer.id, driver)
    assert reload(offer).status == "pending"


def test_accepting_a_valid_offer_auto_rejects_others_and_keeps_one_passenger(app, now):
    driver, first, second, third = make_user(), make_user(), make_user(), make_user()
    ride = online(driver)
    offer_1 = ride_now(first)
    offer_2 = ride_now(second)
    now.advance(10)

    request_service.accept_request(offer_1.id, driver)

    assert (reload(offer_1).status, reload(offer_2).status) == ("accepted", "rejected")
    with pytest.raises(BusinessRuleError, match="No drivers are available"):
        ride_now(third)  # the ride is full now
    with pytest.raises(BusinessRuleError, match="already full"):
        request_service.create_request(ride.id, third)


# ---- Privacy -------------------------------------------------------------------------------------


def test_live_location_only_for_the_accepted_passenger(app, now):
    driver, passenger, stranger = make_user(name="Driver Dina"), make_user(), make_user()
    online(driver)
    offer = ride_now(passenger)

    waiting = instant_service.get_instant_status(offer.id, passenger)
    assert waiting["state"] == "waiting" and waiting["seconds_left"] == 30
    assert waiting["driver_location"] is None and waiting["driver_name"] == "Driver Dina"

    request_service.accept_request(offer.id, driver)
    now.advance(5)
    instant_service.update_location(driver, 30.0, 31.01)
    accepted = instant_service.get_instant_status(offer.id, passenger)
    assert accepted["state"] == "accepted"
    assert accepted["driver_location"] == {"lat": 30.0, "lng": 31.01, "updated_at": "2030-03-01T08:00:05"}

    for intruder in (stranger, driver):
        with pytest.raises(InstantRequestNotFound):
            instant_service.get_instant_status(offer.id, intruder)

    start_trip(offer.ride_id, driver)  # en route, arrived, started with the PIN
    ride_service.complete_ride(offer.ride_id, driver)
    done = instant_service.get_instant_status(offer.id, passenger)
    assert done["state"] == "completed" and done["driver_location"] is None


def test_pickup_and_dropoff_stay_private(app):
    driver, passenger, stranger = make_user(), make_user(), make_user()
    online(driver)
    offer = ride_now(passenger)

    [incoming] = instant_service.list_incoming_instant(driver)
    assert incoming["request_id"] == offer.id and incoming["seconds_left"] == 30
    assert incoming["points"]["pickup"]["label"] == "Downtown gate"
    assert request_service.private_points(offer, stranger) is None
    assert instant_service.list_incoming_instant(stranger) == []


def test_incoming_hides_expired_offers(app, now):
    driver = make_user()
    online(driver)
    ride_now(make_user())
    now.advance(31)

    assert instant_service.list_incoming_instant(driver) == []


def test_user_cannot_read_status_of_or_cancel_another_users_request(app):
    driver, passenger, other = make_user(), make_user(), make_user()
    online(driver)
    offer = ride_now(passenger)

    with pytest.raises(InstantRequestNotFound):
        instant_service.get_instant_status(offer.id, other)
    with pytest.raises(InstantRequestNotFound):
        instant_service.cancel_instant(offer.id, other)
    assert reload(offer).status == "pending"


def test_scheduled_request_ids_are_not_instant_requests(app):
    passenger = make_user()
    scheduled = make_request(make_ride(make_user(), departure_time=START + timedelta(days=1)), passenger)
    db.session.commit()

    with pytest.raises(InstantRequestNotFound):
        instant_service.get_instant_status(scheduled.id, passenger)


# ---- End to end ----------------------------------------------------------------------------------


def test_chat_completion_and_reviews_work_for_an_instant_ride(app, now):
    driver, passenger = make_user(name="Driver Dina"), make_user(name="Passenger Pat")
    ride = online(driver)
    offer = ride_now(passenger)
    request_service.accept_request(offer.id, driver)

    chat_service.send_message(offer.id, passenger, "I'm at the gate.")
    chat_service.send_message(offer.id, driver, "Two minutes away.")
    assert [m.body for m in chat_service.list_messages(offer.id, driver)] == ["I'm at the gate.", "Two minutes away."]

    now.advance(15 * 60)
    start_trip(ride.id, driver)  # en route, arrived, started with the PIN
    ride_service.complete_ride(ride.id, driver)
    assert chat_service.is_chat_active(reload(offer)) is False

    review_service.create_review(ride.id, passenger, 5, "Smooth ride.")
    review_service.create_review(ride.id, driver, 4)
    assert review_service.get_rating_summary(driver).average == 5.0
    assert review_service.get_rating_summary(passenger).average == 4.0
