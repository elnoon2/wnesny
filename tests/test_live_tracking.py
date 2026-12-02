"""Regression: after acceptance the passenger sees the approaching driver (car with direction, road to the pickup,
remaining km and minutes), only the accepted passenger can see it, and stale GPS, routing failures and "Arrived" are
handled explicitly. GPS is SIMULATED here: positions are posted through the same endpoints the driver's browser uses.
"""

from datetime import datetime, timedelta

import pytest

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import RideRequest
from app.models.base import set_clock
from app.services import fare_service, geo_service, instant_service, request_service, trip_service, tracking_service as ts
from tests.factories import make_request, make_ride, make_user

START = datetime(2030, 3, 1, 8, 0, 0)
PICKUP = (30.05314, 31.2544)
DROPOFF = (30.06355, 31.3219)
CFG = {"min_interval_s": 10, "max_age_s": 60, "min_move_m": 75, "retry_s": 20}


class Clock:
    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock(app):
    c = Clock()
    set_clock(c)
    yield c
    set_clock(None)


@pytest.fixture
def router(app, monkeypatch):
    """Road routes: a straight line, 1.4 x the straight distance, at 30 km/h. Records every call."""
    state = {"calls": [], "down": False}
    app.config["TRACKING_ROUTE_ETA"] = True

    def route(o_lat, o_lng, d_lat, d_lng):
        state["calls"].append(((o_lat, o_lng), (d_lat, d_lng)))
        if state["down"]:
            raise BusinessRuleError(geo_service.UNAVAILABLE_MESSAGE)
        metres = ts.distance_m((o_lat, o_lng), (d_lat, d_lng)) * 1.4
        return {"points": [[o_lat, o_lng], [d_lat, d_lng]], "distance_m": int(metres), "duration_s": int(metres / 8.33)}

    monkeypatch.setattr(geo_service, "get_route", route)
    return state


@pytest.fixture
def booked(clock, router):
    """A "Ride now" trip: the passenger saw the fare, the driver accepted. Returns (driver, passenger, request)."""
    driver, passenger = make_user(), make_user()
    instant_service.go_online(driver, "Nasr City", 30.07327, 31.34587, 30.04439, 31.23575)      # Downtown, about 2 km from the pickup
    quote = fare_service.create_quote(passenger, None, "Gate", *PICKUP, "Badya", *DROPOFF, mode="instant")
    request = instant_service.request_now(passenger, "Gate", *PICKUP, "Badya", *DROPOFF, quote_id=quote.id)
    request_service.accept_request(request.id, driver)
    router["calls"].clear()
    return driver, passenger, db.session.get(RideRequest, request.id)


def tracking(passenger, request):
    return instant_service.get_instant_status(request.id, passenger)["tracking"]


# ---- Pure rules ------------------------------------------------------------------------------------------


def test_heading_uses_gps_only_while_moving_then_movement_then_keeps_it():
    assert ts.next_heading(None, (30.0, 31.0), (30.0, 31.0), gps_heading=45, gps_speed=5) == 45
    # Slow or stationary: the GPS heading is noise, so the movement decides, or the old direction stays.
    east = ts.next_heading(10, (30.0, 31.0), (30.0, 31.001), gps_heading=200, gps_speed=0.3)
    assert 89 <= east <= 91
    assert ts.next_heading(120, (30.0, 31.0), (30.00001, 31.0), gps_heading=None, gps_speed=None) == 120
    assert ts.next_heading(120, None, (30.0, 31.0), gps_heading="nan", gps_speed="fast") == 120


def test_eta_refresh_is_bounded():
    pos = (30.0, 31.01)
    assert ts.needs_eta_refresh(START, None, None, None, pos, CFG)
    five_s_ago = START - timedelta(seconds=5)
    assert not ts.needs_eta_refresh(START, five_s_ago, "ok", (30.0, 31.0), pos, CFG)       # too soon, even if moved
    twenty_s_ago = START - timedelta(seconds=20)
    assert not ts.needs_eta_refresh(START, twenty_s_ago, "ok", (30.0, 31.0099), pos, CFG)  # barely moved
    assert ts.needs_eta_refresh(START, twenty_s_ago, "ok", (30.0, 31.0), pos, CFG)          # moved about 1 km
    assert ts.needs_eta_refresh(START, START - timedelta(seconds=61), "ok", pos, pos, CFG)  # refreshed anyway
    assert ts.needs_eta_refresh(START, twenty_s_ago, "unavailable", pos, pos, CFG)         # failed: retried


# ---- The passenger's live view ------------------------------------------------------------------------------


def test_passenger_sees_car_route_and_eta_to_the_pickup(clock, router, booked):
    driver, passenger, request = booked
    t = tracking(passenger, request)
    assert t["location_status"] == "live" and t["pickup"]["lat"] == PICKUP[0]
    assert router["calls"] == [((30.04439, 31.23575), PICKUP)]                       # driver -> PICKUP, never the trip
    assert t["eta"]["status"] == "ok" and t["eta"]["route"][0] == [30.04439, 31.23575]
    assert t["eta"]["text"].startswith("Driver arriving in about ") and t["eta"]["text"].endswith(" km away.")
    first_km, first_s = t["eta"]["distance_m"], t["eta"]["duration_s"]

    # Simulated GPS: the driver moves about 1 km east, toward the pickup, 12 s later.
    clock.advance(12)
    instant_service.update_location(driver, 30.04439, 31.24575, heading=None, speed=None)
    t = tracking(passenger, request)
    assert 89 <= t["driver"]["heading"] <= 91                                # from the movement: facing east
    assert len(router["calls"]) == 2
    assert t["eta"]["distance_m"] < first_km and t["eta"]["duration_s"] < first_s

    # Polling again without meaningful movement does not call the routing service again.
    clock.advance(3)
    tracking(passenger, request)
    assert len(router["calls"]) == 2


def test_stationary_car_keeps_its_direction(clock, router, booked):
    driver, passenger, request = booked
    instant_service.update_location(driver, 30.04439, 31.24575)
    clock.advance(4)
    instant_service.update_location(driver, 30.04439, 31.24575, heading=270, speed=0.0)  # stopped: GPS heading ignored
    assert 89 <= tracking(passenger, request)["driver"]["heading"] <= 91


def test_stale_gps_says_when_the_driver_was_last_seen(clock, router, booked):
    _, passenger, request = booked
    clock.advance(61)
    t = tracking(passenger, request)
    assert t["location_status"] == "stale" and "Driver location unavailable." in t["message"]
    assert "Last update at 08:00" in t["message"] and t["eta"]["route"] is None


def test_routing_failure_says_eta_unavailable_and_retries_later(clock, router, booked):
    driver, passenger, request = booked
    router["down"] = True
    t = tracking(passenger, request)
    assert t["eta"]["status"] == "unavailable" and "unavailable" in t["eta"]["text"] and t["eta"]["distance_m"] is None
    assert t["driver"] is not None                                           # the car is still shown
    router["down"] = False
    clock.advance(5)
    assert tracking(passenger, request)["eta"]["status"] == "unavailable"     # not retried yet
    clock.advance(20)
    instant_service.update_location(driver, 30.04439, 31.23675)
    assert tracking(passenger, request)["eta"]["status"] == "ok"


def test_only_the_accepted_passenger_gets_the_live_position(clock, router, booked, client_for):
    driver, passenger, request = booked
    assert ts.tracking_view(request, make_user()) is None
    assert ts.tracking_view(request, driver) is None
    stranger = client_for(make_user())
    assert stranger.get(f"/api/instant/requests/{request.id}/status").status_code == 404
    assert stranger.get(f"/api/rides/{request.ride_id}/tracking").status_code == 404
    own = client_for(passenger).get(f"/api/instant/requests/{request.id}/status").get_json()
    assert own["tracking"]["driver"]["lat"] == 30.04439


def test_shared_ride_driver_shares_position_and_arrived_comes_from_the_ride_state(clock, router, client_for):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver, origin_lat=30.0, origin_lng=31.0, destination_lat=30.0, destination_lng=31.12)
    request = make_request(ride, passenger, status="accepted")
    request.pickup_text, request.pickup_lat, request.pickup_lng = "Gate", *PICKUP
    db.session.commit()
    d, p = client_for(driver), client_for(passenger)
    # Before any position: explicit "unavailable", never a guess.
    assert p.get(f"/api/rides/{ride.id}/tracking").get_json()["tracking"]["location_status"] == "none"
    sent = d.post(f"/api/rides/{ride.id}/location", json={"lat": 30.0, "lng": 31.0299, "heading": None, "speed": None},
                  headers={"X-CSRFToken": d.csrf_token})
    assert sent.status_code == 200
    t = p.get(f"/api/rides/{ride.id}/tracking").get_json()["tracking"]
    assert t["location_status"] == "live" and not t["arrived"]        # right next to the pickup, but not "Arrived"
    trip_service.mark_en_route(ride.id, driver)
    trip_service.mark_arrived(ride.id, driver)
    t = p.get(f"/api/rides/{ride.id}/tracking").get_json()["tracking"]
    assert t["arrived"] and t["message"] == "Your driver has arrived at the pickup."
    # Nobody else may send or read the position; after pickup the sharing stops.
    other = client_for(make_user())
    assert other.post(f"/api/rides/{ride.id}/location", json={"lat": 30.0, "lng": 31.0},
                      headers={"X-CSRFToken": other.csrf_token}).status_code == 400
    assert d.get(f"/api/rides/{ride.id}/tracking").status_code == 404
    trip_service.start_trip(ride.id, driver, db.session.get(RideRequest, request.id).pickup_pin)
    late = d.post(f"/api/rides/{ride.id}/location", json={"lat": 30.0, "lng": 31.0},
                  headers={"X-CSRFToken": d.csrf_token})
    assert late.status_code == 400 and "already in the car" in late.get_json()["error"]


def test_ride_page_shows_tracking_only_to_the_two_people(clock, router, client_for):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver, origin_lat=30.0, origin_lng=31.0, destination_lat=30.0, destination_lng=31.12)
    make_request(ride, passenger, status="accepted")
    db.session.commit()
    assert 'id="ride-tracking"' in client_for(passenger).get(f"/rides/{ride.id}").get_data(as_text=True)
    assert 'id="share-location"' in client_for(driver).get(f"/rides/{ride.id}").get_data(as_text=True)
    page = client_for(make_user()).get(f"/rides/{ride.id}").get_data(as_text=True)
    assert 'id="ride-tracking"' not in page and 'tracking-config' not in page
